"""P2.6: rollback is compare-and-swap, never overwrites a human, and works in bulk."""

from __future__ import annotations

import pytest
from exec_helpers import World
from sqlalchemy import select

from leadlift.db.models import AgentRun, Execution, Lead, Rollback
from leadlift.execution.rollback import RollbackError, dry_run, request_rollback, rollback_run


@pytest.fixture
def w(session_factory):
    return World(session_factory)


def applied(w, cid, patch, **kw):
    pid = w.propose("update_properties", cid, patch, **kw)
    [out] = w.executor.run_once()
    assert out.result == "applied"
    return pid


def rollback(w, pid, actor="tisha", reason="wrong person"):
    with w.sf.begin() as s:
        return request_rollback(s, pid, actor=actor, reason=reason).id


def rollbacks(w):
    with w.sf() as s:
        return s.execute(select(Rollback).order_by(Rollback.created_at)).scalars().all()


def test_property_rollback_restores_old_value(w):
    cid = w.contact()
    pid = applied(w, cid, {"jobtitle": "CTO"})
    comp = rollback(w, pid)
    assert w.status(comp) == "approved"  # requester is the approver
    [out] = w.executor.run_once()
    assert out.result == "applied"
    assert w.value(cid, "jobtitle") == "Engineer"
    assert w.status(pid) == "rolled_back" and w.status(comp) == "applied"
    assert [r.status for r in rollbacks(w)] == ["applied"]


def test_human_edit_since_our_write_gives_conflict_and_no_overwrite(w):
    cid = w.contact()
    pid = applied(w, cid, {"jobtitle": "CTO"})
    w.crm.edit_as_human("contacts", cid, {"jobtitle": "Founder"})
    comp = rollback(w, pid)
    [out] = w.executor.run_once()
    assert out.result == "conflict"
    assert w.value(cid, "jobtitle") == "Founder"
    assert w.status(pid) == "applied" and w.status(comp) == "conflict"
    [rb] = rollbacks(w)
    assert rb.status == "conflict" and rb.conflict_fields == ["jobtitle"]


def test_lifecycle_rollback_clears_then_sets(w):
    """Spike 2: lifecycle can't move backwards directly; rollback must clear first."""
    cid = w.contact()
    pid = applied(w, cid, {"lifecyclestage": "marketingqualifiedlead"}, reason="filled demo form")
    rollback(w, pid)
    [out] = w.executor.run_once()
    assert out.result == "applied"
    assert w.value(cid, "lifecyclestage") == "lead"


def test_task_rollback_archives_when_marker_matches(w):
    cid = w.contact()
    pid = w.propose("create_task", cid, {"subject": "Call", "body": "Call them"})
    w.executor.run_once()
    rollback(w, pid)
    [out] = w.executor.run_once()
    assert out.result == "applied" and w.crm._objects["tasks"] == {}
    assert w.status(pid) == "rolled_back"


def test_task_rollback_refuses_if_marker_was_removed(w):
    cid = w.contact()
    pid = w.propose("create_task", cid, {"subject": "Call", "body": "Call them"})
    w.executor.run_once()
    with w.sf() as s:
        task_id = s.execute(select(Execution.hubspot_object_id)).scalar()
    w.crm.edit_as_human("tasks", task_id, {"hs_task_body": "Rewritten by a rep"})
    rollback(w, pid)
    [out] = w.executor.run_once()
    assert out.result == "conflict" and task_id in w.crm._objects["tasks"]


def test_no_rollback_of_a_rollback(w):
    cid = w.contact()
    pid = applied(w, cid, {"jobtitle": "CTO"})
    comp = rollback(w, pid)
    w.executor.run_once()
    with pytest.raises(RollbackError, match="rollback of a rollback"):
        rollback(w, comp)


def test_only_applied_proposals_and_one_rollback_at_a_time(w):
    cid = w.contact()
    pending = w.propose("update_properties", cid, {"jobtitle": "CTO"}, approve=False)
    with pytest.raises(RollbackError, match="only applied"):
        rollback(w, pending)
    pid = applied(w, w.contact("b@example.com"), {"jobtitle": "CTO"})
    rollback(w, pid)
    with pytest.raises(RollbackError, match="already in progress"):
        rollback(w, pid)


def test_rollback_needs_reason(w):
    pid = applied(w, w.contact(), {"jobtitle": "CTO"})
    with pytest.raises(RollbackError, match="reason"):
        rollback(w, pid, reason="  ")


def test_dry_run_changes_nothing_and_explains(w):
    cid = w.contact()
    pid = applied(w, cid, {"jobtitle": "CTO"})
    writes_before = w.crm.calls.count("update_properties")
    with w.sf.begin() as s:
        line = dry_run(s, w.crm, pid)
    assert line.ok
    assert "jobtitle: 'CTO' -> 'Engineer'" in line.text()
    assert w.crm.calls.count("update_properties") == writes_before
    assert w.value(cid, "jobtitle") == "CTO"
    assert [(r.mode, r.status) for r in rollbacks(w)] == [("dry_run", "ok")]


def test_bulk_rollback_by_run_in_chunks(w):
    """3 applied writes from one agent run; a human edited one of them. chunk=2 forces 2 chunks."""
    with w.sf.begin() as s:
        lead = Lead(email_hash="e" * 64, source="test", received_at=w.clock())
        s.add(lead)
        s.flush()
        run = AgentRun(lead_id=lead.id, graph_version="t", model="t", prompt_hash="p" * 64)
        s.add(run)
        s.flush()
        w.run_id = run.id
    cids = [w.contact(f"bulk{i}@example.com") for i in range(3)]
    pids = [applied(w, c, {"jobtitle": "CTO"}) for c in cids]
    w.crm.edit_as_human("contacts", cids[1], {"jobtitle": "Founder"})

    lines = rollback_run(w.sf, w.crm, w.run_id, actor="tisha", reason="bad run", chunk=2)
    assert len(lines) == 3
    assert sorted(ln.ok for ln in lines) == [False, True, True]
    assert sum(ln.text().startswith("CONFLICT") for ln in lines) == 1
    assert [w.value(c, "jobtitle") for c in cids] == ["CTO", "Founder", "CTO"]  # dry run

    queued = rollback_run(
        w.sf, w.crm, w.run_id, actor="tisha", reason="bad run", apply=True, chunk=2
    )
    assert len(queued) == 3
    w.executor.run_once()
    assert [w.value(c, "jobtitle") for c in cids] == ["Engineer", "Founder", "Engineer"]
    assert [w.status(p) for p in pids] == ["rolled_back", "applied", "rolled_back"]
