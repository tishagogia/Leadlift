"""The executor: turns APPROVED proposals into CRM writes, safely (SPEC 3 step 7, ADR 0003).

One attempt, in order:
  1. CLAIM    lock the proposal (FOR UPDATE SKIP LOCKED), check the approval still matches the
              diff, move approved -> executing.
  2. OUTBOX   insert an `executions` row (status "sending") and COMMIT, before any CRM call.
              If we crash after this, the row tells the next run what we were doing.
  3. PREFLIGHT re-read the CRM. Each field must still equal before_image (we may write) or
              already equal our new value (an earlier attempt landed). Anything else = a human
              changed it -> conflict, never overwrite.
  4. WRITE    desired-state "set X to Y" (safe to repeat); creates carry the marker.
  5. READ BACK by id, and check the post-condition (Spike 2: HubSpot can answer 200 and change
              nothing).
  6. RECORD   execution "applied" + proposal "applied" + audit row, in one transaction.

Recovery (same loop, later runs): an attempt whose row is still "sending" after `stale_after_s`
(crash) or "unknown" (timeout/5xx on create) is resumed. Property writes simply run again (they
are idempotent and preflight sees "already applied"). Creates first wait `marker_wait_s` past the
search delay, then search the marker: found -> record it, not found -> create again (same marker).

Payload conventions (proposals.patch):
  update_properties: target=contacts/<id>, patch={prop: new}, before_image={prop: old}
  create_task:       target=contacts/<contact id>, patch={"subject": .., "body": ..}
  create_note:       target=contacts/<contact id>, patch={"body": ..}
  rollback:          see leadlift.execution.rollback
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from leadlift.audit import append_audit
from leadlift.audit.chain import canonical_json
from leadlift.crm import (
    BadRequest,
    CRMAdapter,
    CRMError,
    NoteInput,
    NotFound,
    RateLimited,
    ServerError,
    TaskInput,
    UnknownOutcome,
)
from leadlift.crm.base import BODY_PROPERTY
from leadlift.db.models import Execution, Proposal
from leadlift.governance.proposals import approval_still_valid, expire_due
from leadlift.governance.states import transition

log = logging.getLogger(__name__)
CREATES = {"create_task": "tasks", "create_note": "notes"}
ACTOR = ("system", "executor")


class SimulatedCrash(Exception):
    """Test hook: the worker 'dies' right after the CRM write, before recording the result."""


@dataclass
class Outcome:
    proposal_id: uuid.UUID
    result: str  # applied | conflict | failed | retry_later | skipped
    detail: str = ""
    conflict_fields: list[str] = field(default_factory=list)


def marker_for(proposal_id: uuid.UUID) -> str:
    return f"[leadlift:{proposal_id}]"


def _norm(v: Any) -> str:
    return "" if v is None else str(v).strip()


class Executor:
    def __init__(
        self,
        sf: sessionmaker[Session],
        crm: CRMAdapter,
        *,
        clock: Callable[[], datetime] | None = None,
        marker_wait_s: float = 60.0,  # ADR 0003: well past the ~7 s search delay
        stale_after_s: float = 60.0,  # a "sending" row older than this = the worker died
        max_attempts: int = 3,
        crash_after_write: bool = False,  # test hook only
    ):
        self.sf, self.crm = sf, crm
        self.clock = clock or (lambda: datetime.now(UTC))
        self.marker_wait = timedelta(seconds=marker_wait_s)
        self.stale_after = timedelta(seconds=stale_after_s)
        self.max_attempts = max_attempts
        self.crash_after_write = crash_after_write

    # ---- loop ------------------------------------------------------------------------
    def run_once(self, limit: int = 50) -> list[Outcome]:
        with self.sf.begin() as s:
            expire_due(s, self.clock())
        outcomes = self._claim_new(limit)
        ids = [o.proposal_id for o in outcomes if o.result == "claimed"]
        outcomes = [o for o in outcomes if o.result != "claimed"]
        ids += [i for i in self._resumable(limit) if i not in ids]
        for pid in ids:
            outcomes.append(self._attempt(pid))
        return outcomes

    def _claim_new(self, limit: int) -> list[Outcome]:
        out: list[Outcome] = []
        with self.sf.begin() as s:
            rows = (
                s.execute(
                    select(Proposal)
                    .where(Proposal.status == "approved")
                    .order_by(Proposal.created_at)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                )
                .scalars()
                .all()
            )
            for p in rows:
                transition(s, p, "executing", actor_type=ACTOR[0], actor_id=ACTOR[1])
                if not approval_still_valid(s, p):
                    transition(
                        s,
                        p,
                        "failed",
                        actor_type=ACTOR[0],
                        actor_id=ACTOR[1],
                        reason="approval does not match the current diff",
                    )
                    out.append(Outcome(p.id, "failed", "approval no longer matches diff"))
                else:
                    out.append(Outcome(p.id, "claimed"))
        return out

    def _resumable(self, limit: int) -> list[uuid.UUID]:
        now = self.clock()
        with self.sf() as s:
            rows = (
                s.execute(select(Proposal.id).where(Proposal.status == "executing").limit(limit))
                .scalars()
                .all()
            )
            return [pid for pid in rows if self._needs_attempt(s, pid, now)]

    def _latest(self, s: Session, pid: uuid.UUID) -> Execution | None:
        return s.execute(
            select(Execution)
            .where(Execution.proposal_id == pid)
            .order_by(Execution.attempt.desc())
            .limit(1)
        ).scalar()

    def _needs_attempt(self, s: Session, pid: uuid.UUID, now: datetime) -> bool:
        last = self._latest(s, pid)
        if last is None or last.status == "failed":
            return True
        if last.status == "sending":
            return last.started_at <= now - self.stale_after
        if last.status == "unknown":
            return True  # the marker wait is checked inside the attempt
        return False

    # ---- one attempt -----------------------------------------------------------------
    def _attempt(self, pid: uuid.UUID) -> Outcome:
        now = self.clock()
        with self.sf.begin() as s:
            p = s.get(Proposal, pid, with_for_update=True, populate_existing=True)
            if p is None or p.status != "executing" or not self._needs_attempt(s, pid, now):
                return Outcome(pid, "skipped", "nothing to do")
            last = self._latest(s, pid)
            previous_unknown = last is not None and last.status in ("sending", "unknown")
            if (
                previous_unknown
                and p.action_type in CREATES
                and last.started_at > now - self.marker_wait
            ):
                return Outcome(pid, "retry_later", "waiting past the search delay")
            attempt = (last.attempt if last else 0) + 1
            if attempt > self.max_attempts:
                self._finish(s, p, None, "failed", f"gave up after {self.max_attempts} attempts")
                return Outcome(pid, "failed", "too many attempts")
            request = {
                "action": p.action_type,
                "target": [p.target_object, p.target_id],
                "patch": p.patch,
            }
            ex = Execution(
                id=uuid.uuid4(),
                proposal_id=pid,
                attempt=attempt,
                request_hash=hashlib.sha256(canonical_json(request).encode()).hexdigest(),
                status="sending",
                marker=marker_for(pid) if p.action_type in CREATES else None,
                started_at=now,
            )
            ex.trace_id = str(ex.id)
            s.add(ex)
            snapshot = _Snapshot.of(p)
        # --- outbox committed; now talk to the CRM, outside any transaction ---
        try:
            result = self._perform(snapshot, ex, previous_unknown)
        except SimulatedCrash:
            raise
        except UnknownOutcome as exc:
            return self._record_error(pid, ex.id, "unknown", str(exc), terminal=False)
        except (RateLimited, ServerError) as exc:
            return self._record_error(pid, ex.id, "failed", type(exc).__name__, terminal=False)
        except (NotFound, BadRequest) as exc:
            return self._record_error(
                pid, ex.id, "failed", f"{type(exc).__name__}: {exc}", terminal=True
            )
        except CRMError as exc:  # pragma: no cover - any other adapter error
            return self._record_error(pid, ex.id, "failed", type(exc).__name__, terminal=False)
        return self._record_result(pid, ex.id, result)

    def _perform(self, p: _Snapshot, ex: Execution, previous_unknown: bool) -> dict[str, Any]:
        if p.action_type == "update_properties":
            return self._update(p, p.patch, p.before_image or {})
        if p.action_type in CREATES:
            return self._create(p, ex, previous_unknown)
        if p.action_type == "rollback":
            from leadlift.execution.rollback import perform_rollback

            return perform_rollback(self, p)
        return {"status": "failed", "detail": f"executor cannot run '{p.action_type}'"}

    def _update(self, p: _Snapshot, patch: dict, before: dict, clear_first: set[str] = frozenset()):
        keys = list(patch)
        current = self.crm.get_record(p.target_object, p.target_id, keys).properties
        todo, conflicts = {}, []
        for k in keys:
            cur, want, old = _norm(current.get(k)), _norm(patch[k]), _norm(before.get(k))
            if cur == want:
                continue  # already applied (maybe by an earlier attempt that crashed)
            if cur == old or (k in clear_first and cur == ""):
                # (a blank value is our own half-done "clear then set" from a crashed attempt)
                todo[k] = patch[k]
            else:
                conflicts.append(k)
        if conflicts:
            return {
                "status": "conflict",
                "conflict_fields": conflicts,
                "current": {k: current.get(k) for k in conflicts},
            }
        if todo:
            for k in clear_first & set(todo):
                self.crm.update_properties(p.target_object, p.target_id, {k: ""})
            self.crm.update_properties(p.target_object, p.target_id, todo)
            if self.crash_after_write:
                raise SimulatedCrash()
        after = self.crm.get_record(p.target_object, p.target_id, keys).properties
        wrong = [k for k in keys if _norm(after.get(k)) != _norm(patch[k])]
        if wrong:
            return {
                "status": "failed",
                "detail": "post-condition failed: CRM kept other values",
                "fields": wrong,
                "after": {k: after.get(k) for k in wrong},
            }
        return {
            "status": "applied",
            "object_id": p.target_id,
            "written": todo,
            "already_applied": sorted(set(keys) - set(todo)),
        }

    def _create(self, p: _Snapshot, ex: Execution, previous_unknown: bool) -> dict[str, Any]:
        object_type = CREATES[p.action_type]
        marker = ex.marker or marker_for(p.id)
        if previous_unknown:
            found = self.crm.find_by_marker(object_type, marker)
            if found:
                return {"status": "applied", "object_id": found[0], "found_by_marker": True}
        now = self.clock()
        if object_type == "tasks":
            created = self.crm.create_task(
                TaskInput(
                    contact_id=p.target_id,
                    subject=p.patch["subject"],
                    body=p.patch["body"],
                    marker=marker,
                    timestamp=now,
                )
            )
        else:
            created = self.crm.create_note(
                NoteInput(
                    contact_id=p.target_id, body=p.patch["body"], marker=marker, timestamp=now
                )
            )
        if self.crash_after_write:
            raise SimulatedCrash()
        body = self.crm.get_record(object_type, created.id, [BODY_PROPERTY[object_type]])
        if marker not in (body.properties.get(BODY_PROPERTY[object_type]) or ""):
            return {
                "status": "failed",
                "detail": "post-condition failed: marker missing",
                "object_id": created.id,
            }
        return {"status": "applied", "object_id": created.id}

    # ---- recording -------------------------------------------------------------------
    def _record_result(self, pid: uuid.UUID, ex_id: uuid.UUID, result: dict) -> Outcome:
        with self.sf.begin() as s:
            p = s.get(Proposal, pid, with_for_update=True, populate_existing=True)
            ex = s.get(Execution, ex_id)
            ex.response = result
            ex.finished_at = self.clock()
            status = result["status"]
            if status == "applied":
                ex.status = "applied"
                ex.hubspot_object_id = result.get("object_id")
                extra = {
                    "execution_id": str(ex.id),
                    "target": [p.target_object, p.target_id],
                    "object_id": result.get("object_id"),
                    "written": result.get("written"),
                    "found_by_marker": result.get("found_by_marker", False),
                }
                transition(s, p, "applied", actor_type=ACTOR[0], actor_id=ACTOR[1], extra=extra)
                if p.action_type == "rollback":
                    from leadlift.execution.rollback import mark_original_rolled_back

                    mark_original_rolled_back(s, p, ex)
                return Outcome(pid, "applied")
            if status == "conflict":
                ex.status = "conflict"
                transition(
                    s,
                    p,
                    "conflict",
                    actor_type=ACTOR[0],
                    actor_id=ACTOR[1],
                    reason="CRM changed since approval",
                    extra={"conflict_fields": result["conflict_fields"]},
                )
                if p.action_type == "rollback":
                    from leadlift.execution.rollback import mark_rollback_conflict

                    mark_rollback_conflict(s, p, result["conflict_fields"])
                return Outcome(pid, "conflict", conflict_fields=result["conflict_fields"])
            ex.status = "failed"
            self._finish(s, p, None, "failed", result.get("detail", "failed"))
            return Outcome(pid, "failed", result.get("detail", ""))

    def _record_error(self, pid, ex_id, status: str, detail: str, terminal: bool) -> Outcome:
        with self.sf.begin() as s:
            p = s.get(Proposal, pid, with_for_update=True, populate_existing=True)
            ex = s.get(Execution, ex_id)
            ex.status, ex.finished_at = status, self.clock()
            ex.response = {"error": detail}
            append_audit(
                s,
                actor_type=ACTOR[0],
                actor_id=ACTOR[1],
                event_type=f"execution.{status}",
                entity="proposal",
                entity_id=str(pid),
                payload={"attempt": ex.attempt, "detail": detail},
            )
            if terminal or (status == "failed" and ex.attempt >= self.max_attempts):
                self._finish(s, p, None, "failed", detail)
                return Outcome(pid, "failed", detail)
        return Outcome(pid, "retry_later", detail)

    def _finish(self, s: Session, p: Proposal, _ex, status: str, reason: str) -> None:
        if p.status == "executing":
            transition(s, p, status, actor_type=ACTOR[0], actor_id=ACTOR[1], reason=reason)


@dataclass
class _Snapshot:
    """Plain copy of the proposal fields the CRM step needs (no DB session across CRM calls)."""

    id: uuid.UUID
    action_type: str
    target_object: str
    target_id: str
    patch: dict[str, Any]
    before_image: dict[str, Any] | None
    policy_decision: dict[str, Any]

    @classmethod
    def of(cls, p: Proposal) -> _Snapshot:
        return cls(
            p.id,
            p.action_type,
            p.target_object,
            p.target_id or "",
            dict(p.patch),
            dict(p.before_image) if p.before_image else None,
            dict(p.policy_decision),
        )
