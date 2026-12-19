"""P2.8: reconciliation finds writes that never landed and changes we did not make."""

from __future__ import annotations

import pytest
from exec_helpers import World

from leadlift.audit import append_audit
from leadlift.crm.sim import SIM_SOURCE_ID
from leadlift.execution.reconcile import reconcile

OURS = {SIM_SOURCE_ID}


@pytest.fixture
def w(session_factory):
    return World(session_factory)


def run(w):
    with w.sf() as s:
        return reconcile(s, w.crm, OURS)


def test_clean_state_has_no_findings(w):
    for i in range(2):
        w.propose("update_properties", w.contact(f"c{i}@example.com"), {"jobtitle": "CTO"})
    w.executor.run_once()
    r = run(w)
    assert r.ok and r.checked_writes == 2
    assert "all match HubSpot" in r.text()


def test_human_edit_after_our_write_is_reported(w):
    cid = w.contact()
    w.propose("update_properties", cid, {"jobtitle": "CTO"})
    w.executor.run_once()
    w.crm.edit_as_human("contacts", cid, {"jobtitle": "Chief Scientist"})
    r = run(w)
    [f] = r.findings
    assert f.kind == "external_change" and f.property == "jobtitle"
    assert "'CTO' -> 'Chief Scientist' by CRM_UI" in f.text()


def test_logged_write_that_never_landed_is_reported(w):
    cid = w.contact()
    with w.sf.begin() as s:  # an audit row claiming a write HubSpot never saw
        append_audit(
            s,
            actor_type="system",
            actor_id="executor",
            event_type="proposal.applied",
            entity="proposal",
            entity_id="x",
            payload={"target": ["contacts", cid], "written": {"jobtitle": "Ghost"}},
        )
    r = run(w)
    [f] = r.findings
    assert f.kind == "not_landed" and "Ghost" in f.detail


def test_human_edit_before_our_write_is_not_flagged(w):
    cid = w.contact()
    w.crm.edit_as_human("contacts", cid, {"jobtitle": "Manager"})
    w.propose("update_properties", cid, {"jobtitle": "CTO"})
    w.executor.run_once()
    assert run(w).ok


def test_deleted_contact_is_reported(w):
    cid = w.contact()
    w.propose("update_properties", cid, {"jobtitle": "CTO"})
    w.executor.run_once()
    w.crm.archive_object("contacts", cid)
    [f] = run(w).findings
    assert f.kind == "record_missing"
