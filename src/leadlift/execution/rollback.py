"""Rollback (SPEC section 4): undo one of OUR applied writes, never a human's.

- A rollback is a COMPENSATING PROPOSAL (action "rollback"): it goes through the policy (R1),
  is approved by the named human who asked for it, is executed by the normal executor, and is
  audited like any other change.
- Compare-and-swap: the compensating proposal's before_image is "what we wrote". The executor's
  preflight only writes if the CRM still holds exactly that; if a human edited the field since,
  the result is `conflict` and nothing is overwritten.
- Lifecycle stage: going back is a silent no-op in HubSpot (Spike 2), so we clear it first.
- Created tasks/notes: read by the stored id, check our marker is in the body, then archive.
- No rollback of a rollback.
- Bulk: by agent run id, in chunks of 100, with a dry run that changes nothing.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from leadlift.audit import append_audit
from leadlift.crm import CRMAdapter, NotFound
from leadlift.crm.base import BODY_PROPERTY
from leadlift.db.models import Execution, Proposal, Rollback
from leadlift.governance.proposals import create_proposal, decide
from leadlift.governance.states import transition

CHUNK = 100


class RollbackError(Exception):
    pass


def _applied_execution(s: Session, pid: uuid.UUID) -> Execution:
    ex = s.execute(
        select(Execution)
        .where(Execution.proposal_id == pid, Execution.status == "applied")
        .order_by(Execution.attempt.desc())
        .limit(1)
    ).scalar()
    if ex is None:
        raise RollbackError("no applied execution to roll back")
    return ex


def _plan_inputs(s: Session, orig: Proposal) -> dict[str, Any]:
    if orig.action_type == "rollback":
        raise RollbackError("no rollback of a rollback")
    if orig.status != "applied":
        raise RollbackError(
            f"only applied proposals can be rolled back (this one is {orig.status})"
        )
    ex = _applied_execution(s, orig.id)
    if orig.action_type == "update_properties":
        before = orig.before_image or {}
        return {
            "kind": "properties",
            "execution": ex,
            "target_object": orig.target_object,
            "target_id": orig.target_id,
            "patch": {k: before.get(k) if before.get(k) is not None else "" for k in orig.patch},
            "before_image": dict(orig.patch),  # CAS: must still be what we wrote
        }
    if orig.action_type in ("create_task", "create_note"):
        return {
            "kind": "archive",
            "execution": ex,
            "target_object": "tasks" if orig.action_type == "create_task" else "notes",
            "target_id": ex.hubspot_object_id,
            "patch": {},
            "before_image": {"marker": ex.marker},
        }
    raise RollbackError(f"cannot roll back '{orig.action_type}'")


def request_rollback(
    session: Session, original_id: uuid.UUID, *, actor: str, reason: str
) -> Proposal:
    """Create + approve the compensating proposal. The executor runs it. Caller commits."""
    orig = session.get(Proposal, original_id, with_for_update=True)
    if orig is None:
        raise RollbackError("no such proposal")
    if not (reason or "").strip():
        raise RollbackError("a rollback needs a reason")
    open_comp = session.execute(
        select(Proposal.id).where(
            Proposal.action_type == "rollback",
            Proposal.status.in_(("proposed", "approved", "executing")),
            Proposal.policy_decision["compensates"].astext == str(orig.id),
        )
    ).first()
    if open_comp:
        raise RollbackError("a rollback for this proposal is already in progress")
    plan = _plan_inputs(session, orig)
    rb = Rollback(execution_id=plan["execution"].id, mode="apply", status="pending")
    session.add(rb)
    session.flush()
    comp = create_proposal(
        session,
        lead_id=orig.lead_id,
        run_id=orig.run_id,
        action_type="rollback",
        target_object=plan["target_object"],
        target_id=plan["target_id"],
        patch=plan["patch"],
        before_image=plan["before_image"],
        evidence=[f"rollback of {orig.id}: {reason}"],
    )
    comp.policy_decision = {
        **comp.policy_decision,
        "compensates": str(orig.id),
        "rollback_kind": plan["kind"],
        "rollback_id": str(rb.id),
    }
    session.flush()
    decide(session, comp.id, approve=True, actor=actor, diff_hash=comp.diff_hash, reason=reason)
    return comp


def perform_rollback(executor, snap) -> dict[str, Any]:
    """Called by the executor (outside any DB transaction)."""
    kind = snap.policy_decision.get("rollback_kind")
    if kind == "properties":
        return executor._update(
            snap, snap.patch, snap.before_image or {}, clear_first={"lifecyclestage"}
        )
    if kind == "archive":
        crm: CRMAdapter = executor.crm
        prop = BODY_PROPERTY[snap.target_object]
        marker = (snap.before_image or {}).get("marker") or ""
        try:
            rec = crm.get_record(snap.target_object, snap.target_id, [prop])
        except NotFound:
            return {"status": "applied", "object_id": snap.target_id, "already_archived": True}
        if not marker or marker not in (rec.properties.get(prop) or ""):
            return {"status": "conflict", "conflict_fields": ["marker"]}
        crm.archive_object(snap.target_object, snap.target_id)
        try:
            crm.get_record(snap.target_object, snap.target_id, [prop])
        except NotFound:
            return {"status": "applied", "object_id": snap.target_id, "archived": True}
        return {"status": "failed", "detail": "post-condition failed: object still readable"}
    return {"status": "failed", "detail": f"unknown rollback kind {kind!r}"}


def _rollback_row(s: Session, comp: Proposal) -> Rollback | None:
    rid = (comp.policy_decision or {}).get("rollback_id")
    return s.get(Rollback, uuid.UUID(rid)) if rid else None


def mark_original_rolled_back(s: Session, comp: Proposal, ex: Execution) -> None:
    orig = s.get(Proposal, uuid.UUID(comp.policy_decision["compensates"]), with_for_update=True)
    transition(
        s,
        orig,
        "rolled_back",
        actor_type="system",
        actor_id="executor",
        extra={"compensating_proposal": str(comp.id), "execution_id": str(ex.id)},
    )
    rb = _rollback_row(s, comp)
    if rb:
        rb.status = "applied"


def mark_rollback_conflict(s: Session, comp: Proposal, fields: list[str]) -> None:
    rb = _rollback_row(s, comp)
    if rb:
        rb.status, rb.conflict_fields = "conflict", fields


# ---- dry run and bulk -------------------------------------------------------------------
@dataclass
class PlanLine:
    proposal_id: str
    kind: str
    target: str
    ok: bool
    changes: list[dict[str, Any]] = field(default_factory=list)
    note: str = ""

    def text(self) -> str:
        head = f"{'OK      ' if self.ok else 'CONFLICT'} {self.proposal_id[:8]} {self.target}"
        if self.kind == "archive":
            return f"{head}: archive ({self.note})"
        parts = [
            f"{c['property']}: '{c['current']}' -> '{c['restore_to']}'"
            + ("" if c["ok"] else f" (we wrote '{c['we_wrote']}', someone changed it)")
            for c in self.changes
        ]
        return f"{head}: " + "; ".join(parts) + (f" {self.note}" if self.note else "")


def dry_run(session: Session, crm: CRMAdapter, original_id: uuid.UUID) -> PlanLine:
    """Read the CRM and say exactly what a rollback would do. Writes nothing to the CRM;
    records a dry_run row in `rollbacks` and an audit row."""
    orig = session.get(Proposal, original_id)
    if orig is None:
        raise RollbackError("no such proposal")
    plan = _plan_inputs(session, orig)
    target = f"{plan['target_object']}/{plan['target_id']}"
    if plan["kind"] == "properties":
        keys = list(plan["patch"])
        current = crm.get_record(plan["target_object"], plan["target_id"], keys).properties
        changes = []
        for k in keys:
            cur, wrote = current.get(k), plan["before_image"][k]
            ok = str(cur or "").strip() == str(wrote or "").strip()
            changes.append(
                {
                    "property": k,
                    "current": cur,
                    "we_wrote": wrote,
                    "restore_to": plan["patch"][k],
                    "ok": ok,
                }
            )
        line = PlanLine(str(orig.id), "properties", target, all(c["ok"] for c in changes), changes)
    else:
        prop = BODY_PROPERTY[plan["target_object"]]
        try:
            body = crm.get_record(plan["target_object"], plan["target_id"], [prop])
            ok = plan["before_image"]["marker"] in (body.properties.get(prop) or "")
            note = "marker matches" if ok else "marker NOT found in body"
        except NotFound:
            ok, note = True, "already archived"
        line = PlanLine(str(orig.id), "archive", target, ok, note=note)
    conflicts = [c["property"] for c in line.changes if not c["ok"]] or (
        [] if line.ok else ["marker"]
    )
    session.add(
        Rollback(
            execution_id=plan["execution"].id,
            mode="dry_run",
            status="ok" if line.ok else "conflict",
            conflict_fields=conflicts,
        )
    )
    append_audit(
        session,
        actor_type="system",
        actor_id="rollback",
        event_type="rollback.dry_run",
        entity="proposal",
        entity_id=str(orig.id),
        payload={"ok": line.ok, "conflict_fields": conflicts},
    )
    return line


def rollback_run(
    sf: sessionmaker[Session],
    crm: CRMAdapter,
    run_id: uuid.UUID,
    *,
    actor: str,
    reason: str,
    apply: bool = False,
    chunk: int = CHUNK,
) -> list[PlanLine | str]:
    """Bulk rollback of every applied proposal from one agent run, `chunk` at a time.
    apply=False (default) is the dry run. apply=True creates approved compensating proposals;
    run the executor afterwards to carry them out."""
    out: list[PlanLine | str] = []
    after = None
    while True:
        with sf.begin() as s:
            q = (
                select(Proposal)
                .where(
                    Proposal.run_id == run_id,
                    Proposal.status == "applied",
                    Proposal.action_type != "rollback",
                )
                .order_by(Proposal.id)
                .limit(chunk)
            )
            if after is not None:
                q = q.where(Proposal.id > after)
            batch = s.execute(q).scalars().all()
            for p in batch:
                if apply:
                    try:
                        comp = request_rollback(s, p.id, actor=actor, reason=reason)
                        out.append(f"queued rollback {comp.id} for {p.id}")
                    except RollbackError as exc:
                        out.append(f"skipped {p.id}: {exc}")
                else:
                    out.append(dry_run(s, crm, p.id))
        if len(batch) < chunk:
            return out
        after = batch[-1].id
