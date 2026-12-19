"""Proposal state machine (SPEC section 3, "Exact workflow").

    proposed -> approved -> executing -> applied -> rolled_back
    side states: rejected, expired, conflict, failed

This is the ONLY place that changes proposals.status. Every change:
  1. is checked against ALLOWED (illegal -> IllegalTransition, nothing changes)
  2. is a guarded UPDATE ... WHERE status = <old>, so two workers cannot both move it
  3. appends one audit_log row in the same transaction
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from leadlift.audit import append_audit
from leadlift.db.models import PROPOSAL_STATUSES, Proposal

ALLOWED: dict[str, frozenset[str]] = {
    "proposed": frozenset({"approved", "rejected", "expired"}),
    # approved but not yet picked up: may still expire, or the executor claims it
    "approved": frozenset({"executing", "expired"}),
    # preflight found a human edit -> conflict; error -> failed; success -> applied
    "executing": frozenset({"applied", "conflict", "failed"}),
    "applied": frozenset({"rolled_back"}),
    # terminal: a new attempt is a NEW proposal (keeps history simple and auditable)
    "rolled_back": frozenset(),  # no rollback of a rollback (SPEC 4)
    "rejected": frozenset(),
    "expired": frozenset(),
    "conflict": frozenset(),
    "failed": frozenset(),
}
TERMINAL = frozenset(s for s, nxt in ALLOWED.items() if not nxt)
assert set(ALLOWED) == set(PROPOSAL_STATUSES), "state table and DB CHECK must match"


class IllegalTransition(Exception):
    pass


class ConcurrentTransition(Exception):
    """Someone else changed the status between our read and our write."""


def can_transition(current: str, new: str) -> bool:
    return new in ALLOWED.get(current, frozenset())


def check(current: str, new: str) -> None:
    if current not in ALLOWED or new not in ALLOWED:
        raise IllegalTransition(f"unknown status: {current!r} -> {new!r}")
    if not can_transition(current, new):
        raise IllegalTransition(f"{current} -> {new} is not allowed")


def transition(
    session: Session,
    proposal: Proposal,
    new: str,
    *,
    actor_type: str,
    actor_id: str,
    reason: str | None = None,
    extra: dict[str, Any] | None = None,
) -> Proposal:
    """Move a proposal to `new`. Caller commits (audit row and status change land together)."""
    old = proposal.status
    check(old, new)
    result = session.execute(
        update(Proposal)
        .where(Proposal.id == proposal.id, Proposal.status == old)
        .values(status=new)
        .returning(Proposal.id)
    )
    if result.first() is None:
        raise ConcurrentTransition(f"proposal {proposal.id} is no longer {old}")
    payload: dict[str, Any] = {"from": old, "to": new, "diff_hash": proposal.diff_hash}
    if reason:
        payload["reason"] = reason
    if extra:
        payload.update(extra)
    append_audit(
        session,
        actor_type=actor_type,
        actor_id=actor_id,
        event_type=f"proposal.{new}",
        entity="proposal",
        entity_id=str(proposal.id),
        payload=payload,
    )
    proposal.status = new
    return proposal
