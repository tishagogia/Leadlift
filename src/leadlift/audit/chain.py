"""Tamper-evident audit log: a hash chain over audit_log rows (SPEC section 4).

    hash_n = sha256( hash_{n-1} || canonical_json(row_n) )      hash_0's prev = "0" * 64

Changing ANY old row changes its hash, which no longer matches the prev_hash stored in the next
row, so verify_chain() finds the first broken row. Tamper-EVIDENT, not tamper-proof: someone
with owner rights can disable the trigger, edit, and recompute every later hash. Defences for
that (later): publish the latest hash somewhere we don't control, or use a separate DB role.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from leadlift.db.models import AuditLog

GENESIS = "0" * 64
# Any fixed number: all writers take this lock, so two appends never read the same prev_hash.
_LOCK_KEY = 7_265_301


def canonical_json(data: Any) -> str:
    """Same data -> same bytes: sorted keys, no spaces, UTF-8 kept as is."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def row_content(
    ts: datetime,
    actor_type: str,
    actor_id: str,
    event_type: str,
    entity: str,
    entity_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    return {
        "ts": ts.astimezone(UTC).isoformat(timespec="microseconds"),
        "actor_type": actor_type,
        "actor_id": actor_id,
        "event_type": event_type,
        "entity": entity,
        "entity_id": entity_id,
        "payload": payload,
    }


def compute_hash(prev_hash: str, content: dict[str, Any]) -> str:
    return hashlib.sha256((prev_hash + canonical_json(content)).encode("utf-8")).hexdigest()


def append_audit(
    session: Session,
    *,
    actor_type: str,
    actor_id: str,
    event_type: str,
    entity: str,
    entity_id: str,
    payload: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> AuditLog:
    """Add one row at the end of the chain. Runs inside the caller's transaction (caller commits),
    so the audit row and the change it describes are saved together or not at all."""
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    prev = session.execute(select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1)).scalar()
    prev_hash = prev or GENESIS
    ts = (now or datetime.now(UTC)).astimezone(UTC)
    payload = payload or {}
    content = row_content(ts, actor_type, actor_id, event_type, entity, entity_id, payload)
    row = AuditLog(
        ts=ts,
        actor_type=actor_type,
        actor_id=actor_id,
        event_type=event_type,
        entity=entity,
        entity_id=entity_id,
        payload=payload,
        prev_hash=prev_hash,
        hash=compute_hash(prev_hash, content),
    )
    session.add(row)
    session.flush()
    return row


@dataclass
class ChainResult:
    ok: bool
    checked: int
    first_bad_id: int | None = None
    reason: str = ""


def verify_chain(session: Session) -> ChainResult:
    """Recompute every hash from the start. Stops at the first broken row."""
    expected_prev = GENESIS
    checked = 0
    rows = session.execute(select(AuditLog).order_by(AuditLog.id)).scalars()
    for row in rows:
        if row.prev_hash != expected_prev:
            return ChainResult(False, checked, row.id, "prev_hash does not match previous row")
        content = row_content(
            row.ts,
            row.actor_type,
            row.actor_id,
            row.event_type,
            row.entity,
            row.entity_id,
            row.payload,
        )
        if compute_hash(row.prev_hash, content) != row.hash:
            return ChainResult(False, checked, row.id, "row content does not match its hash")
        expected_prev = row.hash
        checked += 1
    return ChainResult(True, checked)
