"""Proposals: create (with policy), approve, reject, expire.

Rules (SPEC section 3 step 6 and section 4):
- diff_hash = sha256(canonical_json(action, target, patch, before_image)): a fingerprint of
  exactly what would change. An approval stores the diff_hash the human SAW; if it is not the
  proposal's current diff_hash, the approval is refused (stale diff).
- R0 is auto-approved by the policy (still audited); R3 and no-op patches are auto-rejected.
- R1/R2 wait for a human. R2 needs a written reason. Rejections always need a reason.
- Proposals expire 24 h after creation if nobody acted (or if approved but never executed).
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from leadlift.audit import append_audit
from leadlift.audit.chain import canonical_json
from leadlift.db.models import Approval, Proposal
from leadlift.governance.policy import evaluate
from leadlift.governance.states import transition

EXPIRY = timedelta(hours=24)
POLICY_ACTOR = ("policy", "policy.yaml@v1")


def compute_diff_hash(
    action_type: str,
    target_object: str,
    target_id: str | None,
    patch: dict[str, Any],
    before_image: dict[str, Any] | None,
) -> str:
    data = {
        "action_type": action_type,
        "target_object": target_object,
        "target_id": target_id,
        "patch": patch,
        "before_image": before_image,
    }
    return hashlib.sha256(canonical_json(data).encode()).hexdigest()


def compute_idempotency_key(proposal_id: uuid.UUID, diff_hash: str) -> str:
    return hashlib.sha256(f"{proposal_id}:{diff_hash}".encode()).hexdigest()


def create_proposal(
    session: Session,
    *,
    lead_id: uuid.UUID,
    action_type: str,
    target_object: str,
    target_id: str | None,
    patch: dict[str, Any],
    before_image: dict[str, Any] | None = None,
    run_id: uuid.UUID | None = None,
    evidence: list[str] | None = None,
    now: datetime | None = None,
) -> Proposal:
    """Insert a proposal, run the policy, and apply the automatic outcome. Caller commits."""
    now = now or datetime.now(UTC)
    decision = evaluate(action_type, patch, before_image)
    diff_hash = compute_diff_hash(action_type, target_object, target_id, patch, before_image)
    pid = uuid.uuid4()
    p = Proposal(
        id=pid,
        run_id=run_id,
        lead_id=lead_id,
        action_type=action_type,
        target_object=target_object,
        target_id=target_id,
        patch=patch,
        before_image=before_image,
        diff_hash=diff_hash,
        risk_tier=decision.tier,
        status="proposed",
        idempotency_key=compute_idempotency_key(pid, diff_hash),
        expires_at=now + EXPIRY,
        # evidence = why the agent suggests it (shown to the approver); stored with the policy
        # decision so the approver sees both together.
        policy_decision={**decision.as_json(), "evidence": evidence or []},
        created_at=now,
    )
    session.add(p)
    session.flush()
    append_audit(
        session,
        actor_type="system",
        actor_id="proposals",
        event_type="proposal.created",
        entity="proposal",
        entity_id=str(pid),
        payload={"tier": decision.tier, "diff_hash": diff_hash, "lead_id": str(lead_id)},
    )
    if decision.rejected or decision.blocked:
        transition(
            session,
            p,
            "rejected",
            actor_type=POLICY_ACTOR[0],
            actor_id=POLICY_ACTOR[1],
            reason=decision.explain(),
        )
    elif decision.auto_apply:
        session.add(
            Approval(
                proposal_id=pid,
                actor=POLICY_ACTOR[1],
                decision="approved",
                reason="R0 auto-apply",
                diff_hash=diff_hash,
            )
        )
        transition(
            session,
            p,
            "approved",
            actor_type=POLICY_ACTOR[0],
            actor_id=POLICY_ACTOR[1],
            reason="R0 auto-apply",
        )
    return p


class ApprovalError(Exception):
    """code: not_found, not_pending, stale_diff, expired, reason_required, blocked, bad_actor."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class DecisionResult:
    proposal: Proposal
    approval: Approval | None


def expire_due(session: Session, now: datetime | None = None) -> int:
    """Move every proposed/approved proposal past its expiry to 'expired'. Caller commits."""
    now = now or datetime.now(UTC)
    due = (
        session.execute(
            select(Proposal)
            .where(Proposal.status.in_(("proposed", "approved")), Proposal.expires_at <= now)
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    for p in due:
        transition(
            session,
            p,
            "expired",
            actor_type="system",
            actor_id="expiry",
            reason="24 h passed without action",
        )
    return len(due)


def decide(
    session: Session,
    proposal_id: uuid.UUID,
    *,
    approve: bool,
    actor: str,
    diff_hash: str,
    reason: str | None = None,
    now: datetime | None = None,
) -> DecisionResult:
    """A human approves or rejects. Raises ApprovalError; on 'expired' the expiry is still
    recorded, so the caller should COMMIT before turning the error into an HTTP answer."""
    now = now or datetime.now(UTC)
    actor = (actor or "").strip()
    reason = (reason or "").strip() or None
    if not actor:
        raise ApprovalError("bad_actor", "an approver name is required")
    p = session.get(Proposal, proposal_id, with_for_update=True)
    if p is None:
        raise ApprovalError("not_found", "no such proposal")
    if p.status == "proposed" and p.expires_at <= now:
        transition(
            session,
            p,
            "expired",
            actor_type="system",
            actor_id="expiry",
            reason="24 h passed without action",
        )
        raise ApprovalError("expired", "this proposal expired")
    if p.status != "proposed":
        raise ApprovalError("not_pending", f"proposal is {p.status}, not waiting for a decision")
    if diff_hash != p.diff_hash:
        raise ApprovalError(
            "stale_diff", "the change is not the one you reviewed; reload and review again"
        )
    if approve and p.risk_tier == "R3":
        raise ApprovalError("blocked", "R3 changes can never be approved")
    if approve and p.risk_tier == "R2" and not reason:
        raise ApprovalError("reason_required", "R2 changes need a written reason")
    if not approve and not reason:
        raise ApprovalError("reason_required", "a rejection needs a reason")

    approval = Approval(
        proposal_id=p.id,
        actor=actor,
        decision="approved" if approve else "rejected",
        reason=reason,
        diff_hash=diff_hash,
        decided_at=now,
    )
    session.add(approval)
    transition(
        session,
        p,
        "approved" if approve else "rejected",
        actor_type="human",
        actor_id=actor,
        reason=reason,
    )
    return DecisionResult(p, approval)


def approval_still_valid(session: Session, p: Proposal) -> bool:
    """For the executor (P2.5): the latest approval must match the proposal's diff AS STORED NOW,
    recomputed from the patch, so an edit made directly in the database also voids it."""
    latest = session.execute(
        select(Approval)
        .where(Approval.proposal_id == p.id, Approval.decision == "approved")
        .order_by(Approval.decided_at.desc())
        .limit(1)
    ).scalar()
    if latest is None:
        return False
    current = compute_diff_hash(
        p.action_type, p.target_object, p.target_id, p.patch, p.before_image
    )
    return latest.diff_hash == p.diff_hash == current
