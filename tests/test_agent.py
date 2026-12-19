"""P3.3 agent graph + record/replay cache, P3.4 checks/bootstrap/gate. No real LLM calls."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import numpy as np
import pytest
from sqlalchemy import select

from leadlift.agent.evals import check, gate, load_golden, paired_bootstrap
from leadlift.agent.graph import Draft, build_graph, run_agent, to_proposal_specs
from leadlift.agent.llm import CachedLLM, CacheMiss, GeminiProvider, LLMAnswer, LLMError
from leadlift.crm.sim import SimCRM
from leadlift.db.models import AgentRun, Lead, LeadFeatures, Proposal
from leadlift.intel.enrichment import load_fixtures


class FakeLLM:
    model = "fake"

    def __init__(self, answer: dict | str | Exception):
        self.answer, self.prompts = answer, []

    def generate_json(self, prompt, schema):
        self.prompts.append(prompt)
        if isinstance(self.answer, Exception):
            raise self.answer
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return LLMAnswer(text, "fake", "h" * 64, False)


GOOD = {
    "actions": [
        {
            "action": "create_task",
            "subject": "Call Hana",
            "body": "Call Hana at Bluefern Logistics.",
        },
        {"action": "set_lead_status", "lead_status": "OPEN"},
    ],
    "facts_used": ["first_name", "company"],
    "rationale": "pricing interest",
}


def _lead():
    fx = load_fixtures()
    return fx["leads"][3], fx  # Hana at Bluefern Logistics, routed to sdr


# ---- graph --------------------------------------------------------------------------------
def test_graph_runs_three_nodes_in_order():
    lead, fx = _lead()
    out = build_graph(FakeLLM(GOOD)).invoke({"lead": lead, "fixtures": fx, "trace": []})
    assert [t["node"] for t in out["trace"]] == ["enrich", "score_route", "draft_propose"]
    assert out["draft_source"] == "llm" and out["scored"]["route"] == "sdr"
    assert out["scored"]["challenger"]["version"] == "logreg_v2"


def test_prompt_contains_only_known_facts():
    lead, fx = _lead()
    llm = FakeLLM(GOOD)
    build_graph(llm).invoke({"lead": lead, "fixtures": fx, "trace": []})
    assert "Bluefern Logistics" in llm.prompts[0] and lead["email"] not in llm.prompts[0]


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        {"actions": [], "facts_used": [], "rationale": ""},
        {"actions": [{"action": "create_task"}], "facts_used": [], "rationale": ""},
        {"actions": [{"action": "delete_contact"}], "facts_used": [], "rationale": ""},
        LLMError("Gemini unavailable"),
    ],
)
def test_bad_or_missing_llm_answer_falls_back_to_template(bad):
    lead, fx = _lead()
    out = build_graph(FakeLLM(bad)).invoke({"lead": lead, "fixtures": fx, "trace": []})
    assert out["draft_source"] == "template"
    Draft.model_validate(out["draft"])  # the fallback is always valid
    assert out["draft"]["actions"][0]["action"] == "create_task"  # sdr lead gets a task


def test_actions_map_to_phase2_action_types():
    specs = to_proposal_specs(
        GOOD | {"actions": GOOD["actions"] + [{"action": "add_note", "body": "n"}]}, "77"
    )
    assert [s["action_type"] for s in specs] == ["create_task", "update_properties", "create_note"]
    assert specs[1]["patch"] == {"hs_lead_status": "OPEN"} and specs[0]["target_id"] == "77"


def test_run_agent_traces_and_creates_policed_proposals(session_factory):
    lead, fx = _lead()
    crm = SimCRM()
    cid = crm.upsert_contact("hana@example.com", {}).id
    with session_factory.begin() as s:
        row = Lead(email_hash="a1" * 32, source="fixture", received_at=datetime.now(UTC))
        s.add(row)
        s.flush()
        lead_id = row.id
    out = run_agent(session_factory, FakeLLM(GOOD), lead_id, lead, fx, crm=crm, contact_id=cid)
    with session_factory() as s:
        run = s.execute(select(AgentRun)).scalar_one()
        assert run.status == "done" and [n["node"] for n in run.trace["nodes"]] == [
            "enrich",
            "score_route",
            "draft_propose",
        ]
        props = s.execute(select(Proposal).order_by(Proposal.created_at)).scalars().all()
        assert {p.action_type: p.status for p in props} == {
            "create_task": "approved",  # R0: auto-approved by policy, still audited
            "update_properties": "proposed",  # R1: waits for a human on the approval page
        }
        assert all(p.run_id == run.id for p in props) and len(out["proposal_ids"]) == 2
        assert props[1].before_image == {"hs_lead_status": None}
        feats = s.get(LeadFeatures, lead_id)
        assert feats.score_version == "rubric_v1" and feats.reasons


# ---- record / replay cache ----------------------------------------------------------------
def test_replay_mode_never_calls_the_provider(tmp_path):
    llm = CachedLLM(None, "m", "replay", cache_dir=tmp_path)
    with pytest.raises(CacheMiss):
        llm.generate_json("p", {})


def test_record_then_replay(tmp_path):
    inner = FakeLLM(GOOD)
    rec = CachedLLM(inner, "m", "record", cache_dir=tmp_path)
    a = rec.generate_json("prompt", {"type": "object"})
    b = rec.generate_json("prompt", {"type": "object"})
    assert rec.calls == 1 and not a.from_cache and b.from_cache
    rep = CachedLLM(None, "m", "replay", cache_dir=tmp_path)
    assert json.loads(rep.generate_json("prompt", {"type": "object"}).text) == GOOD
    with pytest.raises(CacheMiss):  # a changed prompt is a new key
        rep.generate_json("prompt v2", {"type": "object"})


def test_gemini_retries_busy_then_gives_up_without_leaking_key():
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(503, headers={"retry-after": "30"}, json={})

    slept = []
    g = GeminiProvider(
        "secret-key",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=2,
        sleep=slept.append,
    )
    with pytest.raises(LLMError) as exc:
        g.generate_json("p", {})
    assert len(calls) == 3 and slept == [30.0, 30.0] and "secret-key" not in str(exc.value)


def test_gemini_reads_verified_response_shape():
    body = {"steps": [{"type": "model_output", "content": [{"type": "text", "text": "{}"}]}]}
    g = GeminiProvider(
        "k",
        client=httpx.Client(
            transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body))
        ),
    )
    assert g.generate_json("p", {}).text == "{}"


# ---- checks, bootstrap, gate --------------------------------------------------------------
def _item(route="sdr"):
    return {"expected": {"route": route, "sla_hours": 24}}


def _out(text, facts_used=("first_name",), actions=("create_task",), route="sdr", source="llm"):
    return {
        "facts": {"first_name": "Hana", "company": "Bluefern Logistics", "company_size": 150},
        "scored": {"route": route, "sla_hours": 24, "score": 53},
        "draft_source": source,
        "draft": {
            "actions": [{"action": a, "subject": "s", "body": text} for a in actions],
            "facts_used": list(facts_used),
        },
    }


def test_checks_pass_on_grounded_text():
    c = check(_item(), _out("Hi Hana, call within 24 hours."))
    assert all(c.values())


@pytest.mark.parametrize(
    ("text", "facts", "failed"),
    [
        ("Hi Hana, you raised a Series B!", ("first_name",), "no_forbidden"),
        ("Hi Hana, we guarantee results.", ("first_name",), "no_forbidden"),
        ("Hi Hana, 30% more pipeline.", ("first_name",), "grounded"),  # invented number
        ("Hi there.", ("first_name",), "grounded"),  # claims a fact it didn't use
        ("Hi Hana.", ("revenue",), "grounded"),  # fact that doesn't exist
    ],
)
def test_checks_catch_bad_drafts(text, facts, failed):
    assert check(_item(), _out(text, facts))[failed] is False


def test_hot_lead_without_task_and_wrong_route_fail():
    assert check(_item(), _out("Hana", actions=("add_note",)))["task_if_hot"] is False
    assert check(_item("ae"), _out("Hana"))["routing_ok"] is False


def test_paired_bootstrap_interval():
    same = np.ones(40)
    assert paired_bootstrap(same, same) == (0.0, 0.0, 0.0)
    worse = np.r_[np.full(30, 0.6), np.ones(10)]
    mean, lo, hi = paired_bootstrap(worse, np.ones(40))
    assert mean == pytest.approx(-0.3) and lo < mean < hi < 0


def _results(scores):
    return [{"id": f"L{i}", "score": s} for i, s in enumerate(scores)]


def test_gate_passes_equal_and_fails_clearly_worse():
    base = _results([1.0] * 40)
    assert gate(_results([1.0] * 40), base).passed
    assert gate(_results([1.0] * 38 + [0.8] * 2), base).passed  # tiny dip: not significant
    bad = gate(_results([0.6] * 40), base)
    assert not bad.passed and any("95%" in r for r in bad.reasons)


def test_golden_set_is_frozen_and_complete():
    g = load_golden()
    assert len(g) == 40 and len({x["lead"]["id"] for x in g}) == 40
    assert {x["expected"]["route"] for x in g} == {"ae", "sdr", "nurture"}
