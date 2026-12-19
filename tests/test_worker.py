"""The worker loop: webhook event -> lead -> agent -> proposals -> executor (all with SimCRM)."""

from __future__ import annotations

from exec_helpers import World
from sqlalchemy import select
from test_agent import GOOD, FakeLLM

from leadlift.db.models import AgentRun, Proposal
from leadlift.ingest.webhooks import store_events
from leadlift.worker import run_once


def test_one_pass_turns_a_webhook_into_executed_and_pending_proposals(session_factory):
    w = World(session_factory)
    cid = w.crm.upsert_contact(
        "hana@example.com", {"firstname": "Hana", "company": "Bluefern", "jobtitle": "VP Sales"}
    ).id
    store_events(
        session_factory,
        [
            {
                "subscriptionId": 1,
                "objectId": int(cid),
                "occurredAt": 1797515116628,
                "objectTypeId": "0-1",
                "subscriptionType": "object.creation",
            }
        ],
    )
    summary = run_once(session_factory, w.crm, FakeLLM(GOOD), w.executor)
    assert summary["events"] == 1 and summary["agent_runs"] == 1
    assert summary["executed"] == ["applied"]  # the R0 task ran at once
    with session_factory() as s:
        statuses = {p.action_type: p.status for p in s.execute(select(Proposal)).scalars()}
        assert statuses == {"create_task": "applied", "update_properties": "proposed"}
        assert s.execute(select(AgentRun.status)).scalar_one() == "done"
    assert len(w.crm._objects["tasks"]) == 1
    # a second pass does not run the agent again for the same lead
    assert run_once(session_factory, w.crm, FakeLLM(GOOD), w.executor)["agent_runs"] == 0
