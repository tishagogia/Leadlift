"""HubSpotAdapter: the real CRM client (httpx), built only on behaviour verified in Phase 0.

Endpoints and request shapes: docs/decisions.md, Spikes 1, 2, 3, 6 (2026-12-10).

Retry rules (ADR 0003):
- 429: wait (Retry-After header, else backoff) and retry, for every call. We ASSUME a 429 means
  nothing was written (UNVERIFIED).
- 5xx / network error on an idempotent call (read, PATCH "set X to Y", upsert by email, archive):
  retry with backoff.
- 5xx / network error on a create (task, note): do NOT retry; raise UnknownOutcome. The caller
  waits past the search-indexing delay and looks for the marker before creating again.

Throttle: at most `max_requests` per `window_s` (default 100 per 10 s, from the Phase 1 playbook;
HubSpot's exact limit for our app type is UNVERIFIED, so it is configurable).
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx

from leadlift.crm.base import (
    BODY_PROPERTY,
    BadRequest,
    CreatedObject,
    CRMRecord,
    HistoryEntry,
    NoteInput,
    NotFound,
    ObjectType,
    RateLimited,
    ServerError,
    TaskInput,
    UnknownOutcome,
    UpsertResult,
)

BASE_URL = "https://api.hubapi.com"
TASK_TO_CONTACT = 204  # HUBSPOT_DEFINED association type ids, verified in Spike 3
NOTE_TO_CONTACT = 202


class Throttle:
    """Sliding window: block until a request slot is free."""

    def __init__(
        self,
        max_requests: int = 100,
        window_s: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.max_requests, self.window_s = max_requests, window_s
        self._clock, self._sleep = clock, sleep
        self._sent: deque[float] = deque()

    def wait(self) -> None:
        now = self._clock()
        while self._sent and now - self._sent[0] >= self.window_s:
            self._sent.popleft()
        if len(self._sent) >= self.max_requests:
            self._sleep(self.window_s - (now - self._sent[0]))
            now = self._clock()
            self._sent.popleft()
        self._sent.append(now)


class HubSpotAdapter:
    def __init__(
        self,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        throttle: Throttle | None = None,
        max_retries: int = 3,
        backoff_s: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
        timeout_s: float = 10.0,
    ):
        if not token:
            raise ValueError("HubSpot token is empty")
        self._client = httpx.Client(
            base_url=BASE_URL,
            headers={"Authorization": f"Bearer {token}"},
            transport=transport,
            timeout=timeout_s,
        )
        self._throttle = throttle or Throttle(sleep=sleep)
        self._max_retries, self._backoff_s, self._sleep = max_retries, backoff_s, sleep

    def close(self) -> None:
        self._client.close()

    # ---- HTTP core -------------------------------------------------------------------
    def _request(self, method: str, path: str, *, idempotent: bool, **kw: Any) -> httpx.Response:
        op = f"{method} {path}"
        for attempt in range(self._max_retries + 1):
            last = attempt == self._max_retries
            self._throttle.wait()
            try:
                resp = self._client.request(method, path, **kw)
            except httpx.TransportError as exc:
                if not idempotent:
                    raise UnknownOutcome(f"{op}: {type(exc).__name__}") from None
                if last:
                    raise ServerError(f"{op}: {type(exc).__name__}") from None
                self._sleep(self._backoff_s * 2**attempt)
                continue

            if resp.status_code == 429:
                retry_after = _retry_after(resp)
                if last:
                    raise RateLimited(retry_after)
                self._sleep(
                    retry_after if retry_after is not None else self._backoff_s * 2**attempt
                )
                continue
            if resp.status_code >= 500:
                if not idempotent:
                    raise UnknownOutcome(f"{op}: HTTP {resp.status_code}")
                if last:
                    raise ServerError(f"{op}: HTTP {resp.status_code}")
                self._sleep(self._backoff_s * 2**attempt)
                continue
            if resp.status_code == 404:
                raise NotFound(op)
            if resp.status_code >= 400:
                raise BadRequest(resp.status_code, _short(resp))
            return resp
        raise AssertionError("unreachable")  # pragma: no cover

    # ---- CRMAdapter ------------------------------------------------------------------
    def get_record(self, object_type, record_id, properties):
        resp = self._request(
            "GET",
            f"/crm/v3/objects/{object_type}/{record_id}",
            idempotent=True,
            params={"properties": ",".join(properties)},
        )
        props = resp.json().get("properties", {})
        return CRMRecord(
            object_type=object_type,
            id=str(record_id),
            properties={p: props.get(p) for p in properties},
        )

    def upsert_contact(self, email, properties):
        email = email.strip().lower()
        body = {
            "inputs": [
                {"idProperty": "email", "id": email, "properties": {**properties, "email": email}}
            ]
        }
        resp = self._request(
            "POST", "/crm/v3/objects/contacts/batch/upsert", idempotent=True, json=body
        )
        data = resp.json()
        if data.get("errors"):
            raise BadRequest(resp.status_code, str(data["errors"])[:300])
        result = data["results"][0]
        return UpsertResult(id=str(result["id"]), created=bool(result.get("new", False)))

    def _create(self, object_type: ObjectType, props: dict, contact_id: str, assoc: int):
        body = {
            "properties": props,
            "associations": [
                {
                    "to": {"id": contact_id},
                    "types": [
                        {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": assoc}
                    ],
                }
            ],
        }
        resp = self._request("POST", f"/crm/v3/objects/{object_type}", idempotent=False, json=body)
        return CreatedObject(object_type=object_type, id=str(resp.json()["id"]))

    def create_task(self, task: TaskInput) -> CreatedObject:
        props = {
            "hs_timestamp": task.timestamp.isoformat(),
            "hs_task_subject": task.subject,
            "hs_task_body": task.body,
            "hs_task_status": "NOT_STARTED",
            "hs_task_type": "TODO",
        }
        return self._create("tasks", props, task.contact_id, TASK_TO_CONTACT)

    def create_note(self, note: NoteInput) -> CreatedObject:
        props = {"hs_timestamp": note.timestamp.isoformat(), "hs_note_body": note.body}
        return self._create("notes", props, note.contact_id, NOTE_TO_CONTACT)

    def update_properties(self, object_type, record_id, properties):
        resp = self._request(
            "PATCH",
            f"/crm/v3/objects/{object_type}/{record_id}",
            idempotent=True,
            json={"properties": properties},
        )
        props = resp.json().get("properties", {})
        return CRMRecord(
            object_type=object_type,
            id=str(record_id),
            properties={p: props.get(p) for p in properties},
        )

    def archive_object(self, object_type, record_id):
        self._request("DELETE", f"/crm/v3/objects/{object_type}/{record_id}", idempotent=True)

    def read_history(self, object_type, record_id, properties):
        resp = self._request(
            "GET",
            f"/crm/v3/objects/{object_type}/{record_id}",
            idempotent=True,
            params={"propertiesWithHistory": ",".join(properties)},
        )
        raw = resp.json().get("propertiesWithHistory", {})
        return {
            name: [
                HistoryEntry(
                    value=e.get("value"),
                    timestamp=datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")),
                    source_type=e.get("sourceType"),
                    source_id=e.get("sourceId"),
                )
                for e in raw.get(name, [])
            ]
            for name in properties
        }

    def find_by_marker(self, object_type, marker):
        # Spike 3: CONTAINS_TOKEN on hs_task_body / hs_note_body finds the full marker.
        prop = BODY_PROPERTY[object_type]
        body = {
            "filterGroups": [
                {"filters": [{"propertyName": prop, "operator": "CONTAINS_TOKEN", "value": marker}]}
            ],
            "properties": [prop],
            "limit": 10,
        }
        resp = self._request(
            "POST", f"/crm/v3/objects/{object_type}/search", idempotent=True, json=body
        )
        return [
            str(r["id"])
            for r in resp.json().get("results", [])
            if marker in (r.get("properties", {}).get(prop) or "")
        ]


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return float(resp.headers["Retry-After"])
    except (KeyError, ValueError):
        return None


def _short(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        return str(data.get("message") or data)[:300]
    except ValueError:
        return resp.text[:300]
