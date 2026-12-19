"""P2.5: the executor (outbox, preflight, write, read-back, record) and ADR 0003 recovery."""

from __future__ import annotations

import pytest
from exec_helpers import World
from sqlalchemy import select, update

from leadlift.audit import verify_chain
from leadlift.db.models import AuditLog, Execution, Proposal
from leadlift.execution.executor import SimulatedCrash, marker_for


@pytest.fixture
def w(session_factory):
    return World(session_factory)


def executions(w, pid):
    with w.sf() as s:
        return (
            s.execute(
                select(Execution).where(Execution.proposal_id == pid).order_by(Execution.attempt)
            )
            .scalars()
            .all()
        )


def test_approved_property_write_is_applied_and_read_back(w):
    cid = w.contact()
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    [out] = w.executor.run_once()
    assert out.result == "applied"
    assert w.value(cid, "jobtitle") == "CTO"
    assert w.status(pid) == "applied"
    [ex] = executions(w, pid)
    assert (
        ex.status == "applied" and ex.attempt == 1 and ex.response["written"] == {"jobtitle": "CTO"}
    )
    with w.sf() as s:
        assert verify_chain(s).ok


def test_unapproved_proposal_is_never_executed(w):
    cid = w.contact()
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"}, approve=False)
    assert w.executor.run_once() == []
    assert w.value(cid, "jobtitle") == "Engineer" and w.status(pid) == "proposed"
    assert "update_properties" not in w.crm.calls


def test_r0_task_is_created_with_marker(w):
    cid = w.contact()
    pid = w.propose("create_task", cid, {"subject": "Call", "body": "Call about pricing"})
    [out] = w.executor.run_once()
    assert out.result == "applied"
    [ex] = executions(w, pid)
    body = w.crm.get_record("tasks", ex.hubspot_object_id, ["hs_task_body"]).properties
    assert marker_for(pid) in body["hs_task_body"]


def test_human_edit_between_approval_and_execution_gives_conflict(w):
    cid = w.contact()
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    w.crm.edit_as_human("contacts", cid, {"jobtitle": "VP Engineering"})
    [out] = w.executor.run_once()
    assert out.result == "conflict" and out.conflict_fields == ["jobtitle"]
    assert w.value(cid, "jobtitle") == "VP Engineering"  # the human's value survives
    assert w.status(pid) == "conflict"


def test_silent_noop_in_crm_is_caught_by_read_back(w):
    """Spike 2: HubSpot answers 200 but keeps the value. Read-back must catch it."""
    cid = w.contact(lifecyclestage="opportunity")
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    # Fake a CRM that "accepts" the write but changes nothing:
    w.crm.update_properties = lambda *a, **k: None
    [out] = w.executor.run_once()
    assert out.result == "failed" and "post-condition" in out.detail
    assert w.status(pid) == "failed"


def test_db_edit_after_approval_is_refused(w):
    cid = w.contact()
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    with w.sf.begin() as s:
        s.execute(update(Proposal).where(Proposal.id == pid).values(patch={"jobtitle": "CEO"}))
    [out] = w.executor.run_once()
    assert out.result == "failed" and "approval" in out.detail
    assert w.value(cid, "jobtitle") == "Engineer"


def test_rate_limit_then_retry_next_run(w):
    cid = w.contact()
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    w.crm.inject("429")
    [out] = w.executor.run_once()
    assert out.result == "retry_later" and w.status(pid) == "executing"
    [out] = w.executor.run_once()
    assert out.result == "applied" and [e.status for e in executions(w, pid)] == [
        "failed",
        "applied",
    ]


def test_gives_up_after_max_attempts(w):
    cid = w.contact()
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    w.crm.inject("500", times=10)
    for _ in range(4):
        w.executor.run_once()
    assert w.status(pid) == "failed"
    assert len(executions(w, pid)) == 3


def test_crash_after_write_then_restart_applies_exactly_once(session_factory):
    w = World(session_factory, crash_after_write=True)
    cid = w.contact()
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    with pytest.raises(SimulatedCrash):
        w.executor.run_once()
    assert [e.status for e in executions(w, pid)] == ["sending"]  # intent recorded, no result
    w.executor.crash_after_write = False
    assert w.executor.run_once() == []  # too early: the row might belong to a live worker
    w.clock.advance(61)
    [out] = w.executor.run_once()
    assert out.result == "applied"
    [_, ex2] = executions(w, pid)
    assert ex2.response["already_applied"] == ["jobtitle"] and ex2.response["written"] == {}
    assert w.crm.calls.count("update_properties") == 1  # exactly one CRM write


def test_create_with_lost_answer_waits_then_finds_marker_no_duplicate(w):
    """ADR 0003: task created but the answer was lost. No blind retry; after the wait, the
    marker search finds it and we record it instead of creating a second task."""
    cid = w.contact()
    pid = w.propose("create_task", cid, {"subject": "Call", "body": "Call them"})
    w.crm.inject("500_after_apply")
    [out] = w.executor.run_once()
    assert out.result == "retry_later"
    assert [e.status for e in executions(w, pid)] == ["unknown"]
    w.clock.advance(5)
    [out] = w.executor.run_once()
    assert out.result == "retry_later" and "search delay" in out.detail
    w.clock.advance(60)
    [out] = w.executor.run_once()
    assert out.result == "applied"
    assert len(w.crm._objects["tasks"]) == 1
    assert executions(w, pid)[-1].response["found_by_marker"] is True


def test_create_that_never_landed_is_created_again_once(w):
    cid = w.contact()
    w.propose("create_note", cid, {"body": "Met at event"})
    w.crm.inject("500")  # failed BEFORE creating anything
    w.executor.run_once()
    w.clock.advance(61)
    [out] = w.executor.run_once()
    assert out.result == "applied" and len(w.crm._objects["notes"]) == 1


def test_expired_approval_is_not_executed(w):
    cid = w.contact()
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    w.clock.advance(25 * 3600)
    assert w.executor.run_once() == []
    assert w.status(pid) == "expired" and w.value(cid, "jobtitle") == "Engineer"


def test_every_step_is_audited(w):
    cid = w.contact()
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    w.executor.run_once()
    with w.sf() as s:
        events = (
            s.execute(
                select(AuditLog.event_type)
                .where(AuditLog.entity_id == str(pid))
                .order_by(AuditLog.id)
            )
            .scalars()
            .all()
        )
    assert events == [
        "proposal.created",
        "proposal.approved",
        "proposal.executing",
        "proposal.applied",
    ]
