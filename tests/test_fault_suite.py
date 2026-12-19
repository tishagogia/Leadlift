"""P2.7: the five fault-injection scenarios from SPEC section 4 (the demo centrepiece).

Run them with a readable table:  python scripts/fault_demo.py
Each test's docstring first line is the scenario name shown in that table.
"""

from __future__ import annotations

import json
import time

import pytest
from exec_helpers import World
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select, text

from leadlift.api.app import create_app
from leadlift.audit import append_audit, verify_chain
from leadlift.core.config import Settings
from leadlift.crm.sim import SimCRM
from leadlift.db.models import Lead, WebhookEvent
from leadlift.execution.executor import SimulatedCrash
from leadlift.ingest.signature import v3_signature

pytestmark = pytest.mark.fault


def test_1_worker_crash_between_intent_and_result(session_factory):
    """1. Worker crashes after the CRM write, before saving the result -> exactly one effect"""
    w = World(session_factory, crash_after_write=True)
    cid = w.contact()
    upd = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    task = w.propose("create_task", w.contact("t@example.com"), {"subject": "s", "body": "b"})
    with pytest.raises(SimulatedCrash):
        w.executor.run_once()  # dies after the first write
    with pytest.raises(SimulatedCrash):
        w.executor.run_once()  # ...and again after the second one (the task)
    w.executor.crash_after_write = False
    w.clock.advance(61)  # "restart" after the stale timeout; search has caught up
    w.executor.run_once()
    w.executor.run_once()
    assert w.status(upd) == "applied" and w.status(task) == "applied"
    assert w.crm.calls.count("update_properties") == 1
    assert w.crm.calls.count("create_tasks") == 1 and len(w.crm._objects["tasks"]) == 1


def test_2_same_webhook_replayed_10_times(session_factory, db_url):
    """2. The same webhook delivered 10 times -> one event row, one lead"""
    sim = SimCRM()
    contact = sim.upsert_contact("replay@example.com", {})
    app = create_app(
        settings=Settings(_env_file=None, database_url=db_url, hubspot_app_secret=SecretStr("k")),
        session_factory=session_factory,
        crm=sim,
    )
    client = TestClient(app)
    body = json.dumps(
        [
            {
                "eventId": 1,
                "subscriptionId": 9,
                "occurredAt": 1797515116628,
                "objectId": int(contact.id),
                "objectTypeId": "0-1",
                "subscriptionType": "object.creation",
            }
        ]
    ).encode()
    for _ in range(10):
        ts = str(int(time.time() * 1000))
        sig = v3_signature("k", "POST", "http://testserver/webhooks/hubspot", body, ts)
        r = client.post(
            "/webhooks/hubspot",
            content=body,
            headers={"X-HubSpot-Signature-v3": sig, "X-HubSpot-Request-Timestamp": ts},
        )
        assert r.status_code == 200
    with session_factory() as s:
        assert s.execute(select(func.count()).select_from(WebhookEvent)).scalar() == 1
        assert s.execute(select(func.count()).select_from(Lead)).scalar() == 1


def test_3_rate_limit_and_server_error_mid_batch(session_factory):
    """3. HTTP 429 and 5xx in the middle of a batch of 5 -> all applied, each exactly once"""
    w = World(session_factory)
    cids = [w.contact(f"b{i}@example.com") for i in range(5)]
    pids = [w.propose("update_properties", c, {"jobtitle": "CTO"}) for c in cids]
    w.crm.inject_on("update_properties", 2, "429")
    w.crm.inject_on("update_properties", 4, "500_after_apply")  # wrote, but the answer was lost
    first = [o.result for o in w.executor.run_once()]
    assert first.count("applied") == 3 and first.count("retry_later") == 2
    w.executor.run_once()
    assert [w.status(p) for p in pids] == ["applied"] * 5
    assert all(w.value(c, "jobtitle") == "CTO" for c in cids)
    # 5 successful writes + the one 500_after_apply that also landed; the retry saw
    # "already applied" and did not write again; the 429 wrote nothing.
    assert w.crm.calls.count("update_properties") == 6


def test_4_human_edit_between_approval_and_execution(session_factory):
    """4. A rep edits the field after approval -> conflict, the rep's value is kept"""
    w = World(session_factory)
    cid = w.contact()
    pid = w.propose("update_properties", cid, {"jobtitle": "CTO"})
    w.crm.edit_as_human("contacts", cid, {"jobtitle": "Head of Data"})
    [out] = w.executor.run_once()
    assert out.result == "conflict"
    assert w.status(pid) == "conflict"
    assert w.value(cid, "jobtitle") == "Head of Data"


def test_5_tampered_audit_row_is_detected(session):
    """5. Someone with DB owner rights edits an audit row -> the verifier fails loudly"""
    for i in range(3):
        append_audit(
            session,
            actor_type="system",
            actor_id="demo",
            event_type="demo",
            entity="lead",
            entity_id=str(i),
            payload={"n": i},
        )
    session.commit()
    assert verify_chain(session).ok
    session.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_append_only"))
    session.execute(text("UPDATE audit_log SET payload = '{\"n\": 42}' WHERE entity_id = '1'"))
    session.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_append_only"))
    session.commit()
    session.expire_all()
    result = verify_chain(session)
    assert not result.ok and result.first_bad_id is not None
