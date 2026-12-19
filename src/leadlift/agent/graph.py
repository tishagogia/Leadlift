"""The agent: a 3-node LangGraph workflow (P3.3).

    enrich  ->  score_route  ->  draft_propose

- enrich:        attach enrichment with provenance (P3.1)
- score_route:   rubric v1 score + reasons, v2 score as challenger, routing rules (P3.2)
- draft_propose: ask the LLM for 1-3 actions (Pydantic-validated); if the LLM is unavailable,
                 fall back to a plain template task so the lead is never stuck. With a contact id,
                 each action becomes a Phase 2 proposal (policy -> approval -> executor).
Each run is traced into agent_runs (node outputs, timings, prompt hash, cache hit, fallback).
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy.orm import Session, sessionmaker

from leadlift.agent.llm import LLM, LLMError
from leadlift.crm import CRMAdapter
from leadlift.db.models import AgentRun
from leadlift.governance.proposals import create_proposal
from leadlift.intel.enrichment import enrich, save_features, values
from leadlift.intel.scoring import load_model, route, score_v1

GRAPH_VERSION = "agent_v1"
PROMPTS = Path(__file__).with_name("prompts")
PROMPT_FACTS = [
    "first_name",
    "company",
    "title",
    "seniority",
    "company_size",
    "industry",
    "country",
    "source",
    "notes",
]
LEAD_STATUSES = ("OPEN", "IN_PROGRESS", "UNQUALIFIED", "BAD_TIMING")


class DraftAction(BaseModel):
    action: Literal["create_task", "add_note", "set_lead_status"]
    subject: str | None = Field(default=None, max_length=120)
    body: str | None = Field(default=None, max_length=1500)
    lead_status: Literal["OPEN", "IN_PROGRESS", "UNQUALIFIED", "BAD_TIMING"] | None = None

    @model_validator(mode="after")
    def _fields_for_action(self):
        if self.action == "create_task" and not (self.subject and self.body):
            raise ValueError("create_task needs subject and body")
        if self.action == "add_note" and not self.body:
            raise ValueError("add_note needs body")
        if self.action == "set_lead_status" and not self.lead_status:
            raise ValueError("set_lead_status needs lead_status")
        return self


class Draft(BaseModel):
    actions: list[DraftAction] = Field(min_length=1, max_length=3)
    facts_used: list[str] = Field(default_factory=list, max_length=12)
    rationale: str = Field(default="", max_length=400)


def draft_schema() -> dict:
    """Plain JSON schema for the LLM (kept small: Gemini rejects some advanced keywords)."""
    return {
        "type": "object",
        "properties": {
            "actions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["create_task", "add_note", "set_lead_status"],
                        },
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                        "lead_status": {"type": "string", "enum": list(LEAD_STATUSES)},
                    },
                    "required": ["action"],
                },
            },
            "facts_used": {"type": "array", "items": {"type": "string"}},
            "rationale": {"type": "string"},
        },
        "required": ["actions", "facts_used", "rationale"],
    }


def render_prompt(prompt_name: str, facts: dict[str, Any], scored: dict[str, Any]) -> str:
    template = (PROMPTS / f"{prompt_name}.md").read_text(encoding="utf-8")
    fact_lines = "\n".join(f"- {k}: {facts.get(k)}" for k in PROMPT_FACTS if facts.get(k))
    return template.format(
        facts=fact_lines,
        route=scored["route"],
        sla_hours=scored["sla_hours"],
        score=scored["score"],
        reasons="; ".join(scored["reasons"][:4]),
    )


def template_draft(facts: dict[str, Any], scored: dict[str, Any]) -> Draft:
    """No-LLM fallback: plain, factual, always valid."""
    name, company = facts.get("first_name") or "there", facts.get("company") or "their company"
    if scored["route"] in ("sdr", "ae"):
        return Draft(
            actions=[
                DraftAction(
                    action="create_task",
                    subject=f"Follow up with {name} at {company}",
                    body=f"Contact {name} at {company} within {scored['sla_hours']} hours. "
                    f"Lead source: {facts.get('source')}.",
                )
            ],
            facts_used=["first_name", "company", "source"],
            rationale="template fallback",
        )
    return Draft(
        actions=[
            DraftAction(
                action="add_note", body=f"Nurture: {name} at {company} ({facts.get('source')})."
            )
        ],
        facts_used=["first_name", "company", "source"],
        rationale="template fallback",
    )


class State(TypedDict, total=False):
    lead: dict[str, Any]
    fixtures: dict[str, Any]
    enrichment: dict[str, Any]
    facts: dict[str, Any]
    scored: dict[str, Any]
    draft: dict[str, Any]
    draft_source: str
    llm: dict[str, Any]
    trace: list[dict[str, Any]]


def build_graph(llm: LLM, prompt_name: str = "draft_v1"):
    def _timed(name, fn):
        def node(state: State) -> State:
            start = time.perf_counter()
            update = fn(state)
            trace = list(state.get("trace", []))
            trace.append(
                {
                    "node": name,
                    "ms": round((time.perf_counter() - start) * 1000, 1),
                    "output": {k: v for k, v in update.items() if k != "enrichment"},
                }
            )
            return {**update, "trace": trace}

        return node

    def n_enrich(state: State) -> State:
        e = state.get("enrichment") or enrich(state["lead"], state["fixtures"])
        return {"enrichment": e, "facts": values(e)}

    def n_score_route(state: State) -> State:
        facts = state["facts"]
        s1 = score_v1(facts)
        s2 = load_model().score(facts)
        r = route({**facts, "score": s1.score})
        return {
            "scored": {
                "score": s1.score,
                "score_version": s1.version,
                "reasons": s1.reasons,
                "challenger": {"score": s2.score, "version": s2.version, "reasons": s2.reasons},
                **r,
            }
        }

    def n_draft(state: State) -> State:
        prompt = render_prompt(prompt_name, state["facts"], state["scored"])
        try:
            answer = llm.generate_json(prompt, draft_schema())
            draft = Draft.model_validate(json.loads(answer.text))
            return {
                "draft": draft.model_dump(),
                "draft_source": "llm",
                "llm": {
                    "model": answer.model,
                    "prompt_hash": answer.prompt_hash,
                    "from_cache": answer.from_cache,
                    "prompt": prompt_name,
                },
            }
        except (LLMError, ValueError, ValidationError) as exc:  # json errors are ValueError
            draft = template_draft(state["facts"], state["scored"])
            return {
                "draft": draft.model_dump(),
                "draft_source": "template",
                "llm": {
                    "model": getattr(llm, "model", "?"),
                    "prompt": prompt_name,
                    "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                },
            }

    g = StateGraph(State)
    g.add_node("enrich", _timed("enrich", n_enrich))
    g.add_node("score_route", _timed("score_route", n_score_route))
    g.add_node("draft_propose", _timed("draft_propose", n_draft))
    g.add_edge(START, "enrich")
    g.add_edge("enrich", "score_route")
    g.add_edge("score_route", "draft_propose")
    g.add_edge("draft_propose", END)
    return g.compile()


def to_proposal_specs(draft: dict[str, Any], contact_id: str) -> list[dict[str, Any]]:
    """Map LLM actions onto the Phase 2 action types."""
    specs = []
    for a in draft["actions"]:
        if a["action"] == "create_task":
            specs.append(
                {
                    "action_type": "create_task",
                    "patch": {"subject": a["subject"], "body": a["body"]},
                }
            )
        elif a["action"] == "add_note":
            specs.append({"action_type": "create_note", "patch": {"body": a["body"]}})
        else:
            specs.append(
                {"action_type": "update_properties", "patch": {"hs_lead_status": a["lead_status"]}}
            )
    return [{**s, "target_object": "contacts", "target_id": contact_id} for s in specs]


def run_agent(
    sf: sessionmaker[Session],
    llm: LLM,
    lead_id: uuid.UUID,
    lead: dict[str, Any],
    fixtures: dict[str, Any] | None = None,
    *,
    crm: CRMAdapter | None = None,
    contact_id: str | None = None,
    prompt_name: str = "draft_v1",
) -> dict[str, Any]:
    """Run the graph for one lead, save features, trace into agent_runs, and (with a contact id)
    turn the draft into Phase 2 proposals. Returns the final state plus proposal ids."""
    run_id = uuid.uuid4()
    with sf.begin() as s:
        s.add(
            AgentRun(
                id=run_id,
                lead_id=lead_id,
                graph_version=GRAPH_VERSION,
                model=getattr(llm, "model", "?"),
                prompt_hash="pending",
                status="running",
            )
        )
    state: State = {"lead": lead, "fixtures": fixtures or {}, "trace": []}
    try:
        final = build_graph(llm, prompt_name).invoke(state)
    except Exception as exc:
        with sf.begin() as s:
            run = s.get(AgentRun, run_id)
            run.status, run.finished_at = "failed", datetime.now(UTC)
            run.trace = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        raise
    proposal_ids: list[str] = []
    with sf.begin() as s:
        scored = final["scored"]
        save_features(
            s,
            lead_id,
            final["enrichment"],
            score=float(scored["score"]),
            score_version=scored["score_version"],
            reasons=scored["reasons"],
        )
        if contact_id:
            evidence = [
                f"route {scored['route']} ({scored['rule']})",
                *scored["reasons"][:3],
                f"draft by {final['draft_source']}: {final['draft']['rationale']}",
            ]
            for spec in to_proposal_specs(final["draft"], contact_id):
                before = None
                if spec["action_type"] == "update_properties" and crm is not None:
                    before = crm.get_record("contacts", contact_id, list(spec["patch"])).properties
                p = create_proposal(
                    s,
                    lead_id=lead_id,
                    run_id=run_id,
                    before_image=before,
                    evidence=evidence,
                    **spec,
                )
                proposal_ids.append(str(p.id))
        run = s.get(AgentRun, run_id)
        run.prompt_hash = final.get("llm", {}).get("prompt_hash", "none")
        run.status = "done" if final["draft_source"] == "llm" else "done_fallback"
        run.finished_at = datetime.now(UTC)
        run.trace = {
            "nodes": final["trace"],
            "llm": final.get("llm"),
            "draft_source": final["draft_source"],
            "proposals": proposal_ids,
        }
    return {**final, "run_id": str(run_id), "proposal_ids": proposal_ids}
