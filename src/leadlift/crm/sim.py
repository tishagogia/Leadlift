"""SimCRM: an in-memory CRM that copies the HubSpot behaviour we VERIFIED in Phase 0.

Copied behaviour (see docs/decisions.md):
- new contacts get lifecyclestage "lead" automatically (Spike 1)
- moving lifecyclestage backwards is a silent no-op; clearing to "" then setting works (Spike 2)
- property history is kept, newest first (Spike 2)
- archived objects are gone for reads (404)

Fault injection, for testing how the rest of Leadlift copes:
    sim.inject("429")              next call fails with RateLimited, nothing written
    sim.inject("500", times=2)     next 2 calls fail BEFORE writing
    sim.inject("500_after_apply")  next call WRITES, then fails (the "lost answer" case, ADR 0003)
    sim.inject_on("update_properties", 2, "429")   only the 2nd update from now fails
    SimCRM(latency_s=0.2)          every call sleeps first
A 5xx on a create raises UnknownOutcome (we cannot know if it was created), on anything else
ServerError, exactly like HubSpotAdapter.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Literal

from leadlift.crm.base import (
    BODY_PROPERTY,
    LIFECYCLE_ORDER,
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

Fault = Literal["429", "500", "500_after_apply"]
SIM_SOURCE_ID = "leadlift-sim"


class SimCRM:
    def __init__(
        self,
        latency_s: float = 0.0,
        search_lag_s: float = 7.0,
        now: Callable[[], datetime] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.latency_s = latency_s
        self.search_lag_s = search_lag_s  # Spike 3: search finds new objects after ~7 s
        self._created_at: dict[tuple[str, str], datetime] = {}
        self._now = now or (lambda: datetime.now(UTC))
        self._sleep = sleep
        self._ids = itertools.count(1001)
        self._tick = itertools.count()
        self._objects: dict[ObjectType, dict[str, dict[str, str | None]]] = {
            "contacts": {},
            "tasks": {},
            "notes": {},
        }
        self._history: dict[tuple[str, str], dict[str, list[HistoryEntry]]] = {}
        self._associations: dict[tuple[str, str], str] = {}
        self._faults: list[Fault] = []
        self._faults_on: dict[tuple[str, int], Fault] = {}
        self.calls: list[str] = []  # every call, for tests

    # ---- fault injection -------------------------------------------------------------
    def inject(self, fault: Fault, times: int = 1) -> None:
        self._faults.extend([fault] * times)

    def inject_on(self, op: str, nth: int, fault: Fault) -> None:
        """Fail the nth call (1-based, counted from now) of operation `op`, e.g. the 2nd
        update_properties of a batch."""
        self._faults_on[(op, self.calls.count(op) + nth)] = fault

    def _enter(self, op: str, create: bool) -> Fault | None:
        self.calls.append(op)
        if self.latency_s:
            self._sleep(self.latency_s)
        fault = self._faults_on.pop((op, self.calls.count(op)), None)
        if fault is None and self._faults:
            fault = self._faults.pop(0)
        if fault == "429":
            raise RateLimited(retry_after=1.0)
        if fault == "500":
            raise self._server_error(op, create)
        return fault

    @staticmethod
    def _server_error(op: str, create: bool) -> Exception:
        return UnknownOutcome(op) if create else ServerError(op)

    # ---- helpers ---------------------------------------------------------------------
    def _stamp(self) -> datetime:
        # Strictly increasing, so "newest first" ordering is well defined.
        return self._now() + timedelta(microseconds=next(self._tick))

    def _get(self, object_type: ObjectType, record_id: str) -> dict[str, str | None]:
        obj = self._objects[object_type].get(record_id)
        if obj is None:
            raise NotFound(f"{object_type}/{record_id}")
        return obj

    def _set(self, object_type: ObjectType, record_id: str, props: dict[str, str]) -> None:
        obj = self._objects[object_type][record_id]
        hist = self._history.setdefault((object_type, record_id), {})
        for name, value in props.items():
            if name == "lifecyclestage" and _is_backwards(obj.get(name), value):
                continue  # HubSpot: HTTP 200, value unchanged (Spike 2)
            if obj.get(name) == value and name in hist:
                continue
            obj[name] = value
            entry = HistoryEntry(
                value=value,
                timestamp=self._stamp(),
                source_type="INTEGRATION",
                source_id=SIM_SOURCE_ID,
            )
            hist.setdefault(name, []).insert(0, entry)

    def _new(self, object_type: ObjectType, props: dict[str, str]) -> str:
        record_id = str(next(self._ids))
        self._objects[object_type][record_id] = {}
        self._created_at[(object_type, record_id)] = self._now()
        self._set(object_type, record_id, props)
        return record_id

    def _record(self, object_type: ObjectType, record_id: str, names: list[str]) -> CRMRecord:
        obj = self._get(object_type, record_id)
        return CRMRecord(
            object_type=object_type, id=record_id, properties={n: obj.get(n) for n in names}
        )

    # ---- CRMAdapter ------------------------------------------------------------------
    def get_record(self, object_type, record_id, properties):
        self._enter("get_record", create=False)
        return self._record(object_type, record_id, properties)

    def upsert_contact(self, email, properties):
        fault = self._enter("upsert_contact", create=False)
        email = email.strip().lower()
        existing = next(
            (cid for cid, o in self._objects["contacts"].items() if o.get("email") == email), None
        )
        props = {**properties, "email": email}
        if existing:
            self._set("contacts", existing, props)
            result = UpsertResult(id=existing, created=False)
        else:
            props.setdefault("lifecyclestage", "lead")  # Spike 1
            result = UpsertResult(id=self._new("contacts", props), created=True)
        if fault == "500_after_apply":
            raise ServerError("upsert_contact")
        return result

    def _create_engagement(self, object_type: ObjectType, props, contact_id: str):
        fault = self._enter(f"create_{object_type}", create=True)
        self._get("contacts", contact_id)
        record_id = self._new(object_type, props)
        self._associations[(object_type, record_id)] = contact_id
        if fault == "500_after_apply":
            raise UnknownOutcome(f"create_{object_type}")
        return CreatedObject(object_type=object_type, id=record_id)

    def create_task(self, task: TaskInput) -> CreatedObject:
        props = {
            "hs_timestamp": task.timestamp.isoformat(),
            "hs_task_subject": task.subject,
            "hs_task_body": task.body,
            "hs_task_status": "NOT_STARTED",
            "hs_task_type": "TODO",
        }
        return self._create_engagement("tasks", props, task.contact_id)

    def create_note(self, note: NoteInput) -> CreatedObject:
        props = {"hs_timestamp": note.timestamp.isoformat(), "hs_note_body": note.body}
        return self._create_engagement("notes", props, note.contact_id)

    def update_properties(self, object_type, record_id, properties):
        fault = self._enter("update_properties", create=False)
        self._get(object_type, record_id)
        self._set(object_type, record_id, properties)
        if fault == "500_after_apply":
            raise ServerError("update_properties")
        return self._record(object_type, record_id, list(properties))

    def archive_object(self, object_type, record_id):
        self._enter("archive_object", create=False)
        self._get(object_type, record_id)
        del self._objects[object_type][record_id]

    def read_history(self, object_type, record_id, properties):
        self._enter("read_history", create=False)
        self._get(object_type, record_id)
        hist = self._history.get((object_type, record_id), {})
        return {name: list(hist.get(name, [])) for name in properties}

    def find_by_marker(self, object_type, marker):
        self._enter("find_by_marker", create=False)
        prop = BODY_PROPERTY[object_type]
        visible_before = self._now() - timedelta(seconds=self.search_lag_s)
        return [
            rid
            for rid, obj in self._objects[object_type].items()
            if marker in (obj.get(prop) or "")
            and self._created_at[(object_type, rid)] <= visible_before
        ]

    # ---- test helpers (not part of the protocol) -------------------------------------
    def edit_as_human(self, object_type: ObjectType, record_id: str, props: dict[str, str]):
        """Simulate a salesperson editing a record in the CRM UI (no faults, no call log)."""
        obj = self._get(object_type, record_id)
        hist = self._history.setdefault((object_type, record_id), {})
        for name, value in props.items():
            obj[name] = value
            entry = HistoryEntry(
                value=value, timestamp=self._stamp(), source_type="CRM_UI", source_id="human"
            )
            hist.setdefault(name, []).insert(0, entry)


def _is_backwards(current: str | None, new: str) -> bool:
    if not current or not new or current not in LIFECYCLE_ORDER or new not in LIFECYCLE_ORDER:
        return False
    return LIFECYCLE_ORDER.index(new) < LIFECYCLE_ORDER.index(current)
