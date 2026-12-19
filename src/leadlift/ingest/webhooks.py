"""Webhook ingest: store raw events once (fast), then turn them into leads (later).

Step 1, inside the HTTP request (must answer HubSpot fast):
    store_events(): INSERT ... ON CONFLICT (dedup_key) DO NOTHING
    dedup_key = sha256(subscription_id, object_id, occurred_at, property, value)   (SPEC 3)
    Content-based on purpose: HubSpot's eventId is not guaranteed unique (decisions.md).
Step 2, after the answer was sent (background task):
    process_pending(): claim unprocessed rows (FOR UPDATE SKIP LOCKED, oldest occurredAt first),
    read the contact from the CRM, upsert the lead by email hash, write an audit row.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from leadlift.audit import append_audit
from leadlift.crm import CRMAdapter, CRMError, NotFound
from leadlift.db.models import Lead, WebhookEvent

log = logging.getLogger(__name__)
CONTACT_TYPE_ID = "0-1"  # objectTypeId of contacts (seen in the 2026-12-17 webhook spike)


class BadPayload(ValueError):
    pass


def dedup_key(event: dict[str, Any]) -> str:
    parts = [
        event.get("subscriptionId"),
        event.get("objectId"),
        event.get("occurredAt"),
        event.get("propertyName"),
        event.get("propertyValue"),
    ]
    # JSON list, so "a|b" + "c" can never collide with "a" + "b|c".
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()


def email_hash(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def parse_events(body: bytes) -> list[dict[str, Any]]:
    try:
        events = json.loads(body)
    except ValueError as exc:
        raise BadPayload("body is not JSON") from exc
    if not isinstance(events, list):
        raise BadPayload("body must be a JSON array of events")
    for e in events:
        if not isinstance(e, dict) or "objectId" not in e or "occurredAt" not in e:
            raise BadPayload("each event needs objectId and occurredAt")
    return events


def _row(event: dict[str, Any]) -> dict[str, Any]:
    value = event.get("propertyValue")
    return {
        "hubspot_event_id": event.get("eventId"),
        "subscription_id": event.get("subscriptionId"),
        "subscription_type": event.get("subscriptionType"),
        "object_id": int(event["objectId"]),
        "property_name": event.get("propertyName"),
        "property_value": None if value is None else str(value),
        "occurred_at": datetime.fromtimestamp(int(event["occurredAt"]) / 1000, tz=UTC),
        "raw": event,
        "dedup_key": dedup_key(event),
    }


def store_events(sf: sessionmaker[Session], events: list[dict[str, Any]]) -> int:
    """Insert new events, silently skip repeats. Returns how many were new."""
    if not events:
        return 0
    rows = {r["dedup_key"]: r for r in map(_row, events)}  # also dedupe inside one request
    stmt = (
        insert(WebhookEvent)
        .values(list(rows.values()))
        .on_conflict_do_nothing(index_elements=["dedup_key"])
        .returning(WebhookEvent.id)
    )
    with sf.begin() as s:
        return len(s.execute(stmt).all())


@dataclass
class ProcessStats:
    processed: int = 0
    leads_created: int = 0
    retry_later: int = 0


def _is_contact(ev: WebhookEvent) -> bool:
    raw = ev.raw or {}
    return raw.get("objectTypeId") == CONTACT_TYPE_ID or str(ev.subscription_type or "").startswith(
        "contact."
    )


def _upsert_lead(s: Session, ev: WebhookEvent, contact_id: str, email: str) -> bool:
    """Returns True if a NEW lead was created. Out-of-order safe: received_at keeps the earliest."""
    stmt = insert(Lead).values(
        email_hash=email_hash(email),
        source="hubspot",
        received_at=ev.occurred_at,
        hubspot_contact_id=contact_id,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["email_hash"],
        set_={
            "received_at": func.least(Lead.received_at, stmt.excluded.received_at),
            "hubspot_contact_id": func.coalesce(
                Lead.hubspot_contact_id, stmt.excluded.hubspot_contact_id
            ),
        },
    ).returning(Lead.id, literal_column("(xmax = 0)"))  # Postgres: xmax=0 means "inserted"
    lead_id, created = s.execute(stmt).one()
    if created:
        append_audit(
            s,
            actor_type="system",
            actor_id="ingest",
            event_type="lead.created",
            entity="lead",
            entity_id=str(lead_id),
            payload={"hubspot_contact_id": contact_id, "webhook_event_id": ev.id},
        )
    return created


def process_pending(sf: sessionmaker[Session], crm: CRMAdapter | None, limit: int = 100):
    """Turn stored events into leads. Safe to run many times and from several workers."""
    stats = ProcessStats()
    if crm is None:
        log.warning("no CRM configured; %s", "events stay pending")
        return stats
    with sf.begin() as s:
        events = (
            s.execute(
                select(WebhookEvent)
                .where(WebhookEvent.processed_at.is_(None))
                .order_by(WebhookEvent.occurred_at, WebhookEvent.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
            .scalars()
            .all()
        )
        for ev in events:
            status = _process_one(s, ev, crm, stats)
            if status is None:
                stats.retry_later += 1
                continue
            ev.processed_at = datetime.now(UTC)
            ev.process_status = status
            stats.processed += 1
    return stats


def _process_one(s: Session, ev: WebhookEvent, crm: CRMAdapter, stats: ProcessStats) -> str | None:
    if not _is_contact(ev):
        return "ignored_object_type"
    try:
        rec = crm.get_record("contacts", str(ev.object_id), ["email"])
    except NotFound:
        return "contact_not_found"
    except CRMError as exc:
        log.warning("CRM error for webhook event %s: %s", ev.id, type(exc).__name__)
        return None  # stays pending, next run retries
    email = rec.properties.get("email")
    if not email:
        return "no_email"
    with s.begin_nested():  # savepoint: one bad event cannot undo the others
        if _upsert_lead(s, ev, rec.id, email):
            stats.leads_created += 1
            return "lead_created"
    return "lead_updated"
