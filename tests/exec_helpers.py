"""Shared helpers for executor / rollback / fault tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from leadlift.crm.sim import SimCRM
from leadlift.db.models import Lead, Proposal
from leadlift.execution.executor import Executor
from leadlift.governance.proposals import create_proposal, decide


class Clock:
    def __init__(self):
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class World:
    """A SimCRM, a fake clock and an executor sharing them."""

    def __init__(self, session_factory, **executor_kw):
        self.sf = session_factory
        self.clock = Clock()
        self.crm = SimCRM(now=self.clock)
        self.executor = Executor(session_factory, self.crm, clock=self.clock, **executor_kw)
        self.run_id = None

    def contact(self, email="lead@example.com", **props):
        return self.crm.upsert_contact(email, {"jobtitle": "Engineer", **props}).id

    def propose(self, action, contact_id, patch, approve=True, actor="tisha", reason=None):
        with self.sf.begin() as s:
            lead = Lead(email_hash=uuid.uuid4().hex * 2, source="test", received_at=self.clock())
            s.add(lead)
            s.flush()
            before = None
            if action == "update_properties":
                before = self.crm.get_record("contacts", contact_id, list(patch)).properties
            p = create_proposal(
                s,
                lead_id=lead.id,
                action_type=action,
                target_object="contacts",
                target_id=contact_id,
                patch=patch,
                before_image=before,
                run_id=self.run_id,
                now=self.clock(),
            )
            if approve and p.status == "proposed":
                decide(
                    s,
                    p.id,
                    approve=True,
                    actor=actor,
                    diff_hash=p.diff_hash,
                    reason=reason,
                    now=self.clock(),
                )
            return p.id

    def status(self, pid) -> str:
        with self.sf() as s:
            return s.get(Proposal, pid).status

    def value(self, contact_id, prop):
        return self.crm.get_record("contacts", contact_id, [prop]).properties[prop]
