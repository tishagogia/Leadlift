"""Prove the database itself refuses bad data (P1.2). Each test breaks one rule on purpose."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from leadlift.db.models import (
    Assignment,
    AuditLog,
    Execution,
    Experiment,
    Lead,
    Proposal,
    WebhookEvent,
)

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def _lead(session, email_hash="a" * 64) -> Lead:
    lead = Lead(email_hash=email_hash, source="test", received_at=NOW)
    session.add(lead)
    session.commit()
    return lead


def _proposal(lead, key="k" * 64, **kw) -> Proposal:
    data = dict(
        lead_id=lead.id,
        action_type="create_task",
        target_object="tasks",
        patch={"subject": "Call"},
        diff_hash="d" * 64,
        risk_tier="R0",
        idempotency_key=key,
        expires_at=NOW + timedelta(hours=24),
    )
    data.update(kw)
    return Proposal(**data)


def _audit(prev="0" * 64, h="1" * 64) -> AuditLog:
    return AuditLog(
        ts=NOW,
        actor_type="system",
        actor_id="test",
        event_type="test",
        entity="lead",
        entity_id="1",
        payload={},
        prev_hash=prev,
        hash=h,
    )


def test_all_tables_exist(session):
    names = set(
        session.execute(text("select tablename from pg_tables where schemaname='public'")).scalars()
    )
    expected = {
        "webhook_events",
        "leads",
        "lead_features",
        "experiments",
        "assignments",
        "agent_runs",
        "proposals",
        "approvals",
        "executions",
        "rollbacks",
        "audit_log",
        "outcomes",
    }
    assert expected <= names


def test_webhook_dedup_key_is_unique(session):
    def ev():
        return WebhookEvent(object_id=1, occurred_at=NOW, raw={}, dedup_key="x" * 64)

    session.add(ev())
    session.commit()
    session.add(ev())
    with pytest.raises(IntegrityError, match="uq_webhook_events_dedup_key"):
        session.commit()


def test_lead_email_hash_is_unique(session):
    _lead(session)
    session.add(Lead(email_hash="a" * 64, source="test", received_at=NOW))
    with pytest.raises(IntegrityError, match="uq_leads_email_hash"):
        session.commit()


def test_assignment_once_per_experiment_and_lead(session):
    lead = _lead(session)
    exp = Experiment(
        name="e1", hypothesis="h", arms=["control", "agent"], assignment_salt="s", holdout_pct=0.2
    )
    session.add(exp)
    session.commit()
    session.add(Assignment(experiment_id=exp.id, lead_id=lead.id, arm="agent", propensity=0.5))
    session.commit()
    session.add(Assignment(experiment_id=exp.id, lead_id=lead.id, arm="control", propensity=0.5))
    with pytest.raises(IntegrityError, match="uq_assignments_experiment_id_lead_id"):
        session.commit()


def test_proposal_idempotency_key_is_unique(session):
    lead = _lead(session)
    session.add(_proposal(lead))
    session.commit()
    session.add(_proposal(lead))
    with pytest.raises(IntegrityError, match="uq_proposals_idempotency_key"):
        session.commit()


@pytest.mark.parametrize(
    ("field", "value", "constraint"),
    [("risk_tier", "R9", "ck_proposals_risk_tier"), ("status", "done", "ck_proposals_status")],
)
def test_proposal_rejects_unknown_values(session, field, value, constraint):
    lead = _lead(session)
    session.add(_proposal(lead, **{field: value}))
    with pytest.raises(IntegrityError, match=constraint):
        session.commit()


def test_execution_attempt_is_unique_per_proposal(session):
    lead = _lead(session)
    p = _proposal(lead)
    session.add(p)
    session.commit()
    for _ in range(2):
        session.add(Execution(proposal_id=p.id, attempt=1, request_hash="r" * 64))
    with pytest.raises(IntegrityError, match="uq_executions_proposal_id_attempt"):
        session.commit()


def test_execution_accepts_adr3_unknown_status(session):
    lead = _lead(session)
    p = _proposal(lead)
    session.add(p)
    session.commit()
    session.add(
        Execution(
            proposal_id=p.id,
            attempt=1,
            request_hash="r" * 64,
            status="unknown",
            marker=f"[leadlift:{p.id}]",
        )
    )
    session.commit()


def test_audit_log_update_is_blocked(session):
    session.add(_audit())
    session.commit()
    with pytest.raises(DBAPIError, match="append-only: UPDATE"):
        session.execute(text("UPDATE audit_log SET actor_id = 'mallory'"))
    session.rollback()


def test_audit_log_delete_is_blocked(session):
    session.add(_audit())
    session.commit()
    with pytest.raises(DBAPIError, match="append-only: DELETE"):
        session.execute(text("DELETE FROM audit_log"))
    session.rollback()
    assert session.execute(text("select count(*) from audit_log")).scalar() == 1


def test_uuid_ids_are_generated_by_postgres(session):
    lead = _lead(session)
    assert lead.id is not None and lead.id.version == 7
