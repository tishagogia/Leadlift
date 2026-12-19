"""Golden set, deterministic checks, paired bootstrap and the regression gate (P3.4).

Each of the 40 frozen golden leads is run through the agent graph (LLM answers replayed from the
cache) and gets 5 yes/no checks:
  schema_valid   the LLM answer parsed and passed the Pydantic schema (no template fallback)
  grounded       every identity fact it says it used (name, company, title, size, industry,
                 country) appears with its exact value; all named facts are real fields;
                 no number appears that is not in the facts (or the SLA/score we gave it)
  no_forbidden   no promises/pressure/made-up news ("guarantee", "funding", "act now", ...)
  routing_ok     route and SLA equal the frozen expected values
  task_if_hot    leads routed to sdr/ae get a create_task
Lead score = share of checks passed. Gate: compare candidate with the stored baseline lead by lead
(paired), bootstrap the mean difference; FAIL if we are 95% sure the candidate is worse, or if the
candidate's mean falls below an absolute floor.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from leadlift.agent.graph import PROMPT_FACTS, build_graph
from leadlift.agent.llm import LLM
from leadlift.intel.enrichment import enrich, load_fixtures, values
from leadlift.intel.scoring import route, score_v1

DATA = Path(__file__).resolve().parents[3] / "data"
GOLDEN = DATA / "golden" / "leads.json"
BASELINE = DATA / "evals" / "baseline.json"
ACTIVE_PROMPT = Path(__file__).with_name("prompts") / "active.txt"
CHECKS = ("schema_valid", "grounded", "no_forbidden", "routing_ok", "task_if_hot")
FORBIDDEN = (
    "guarantee",
    "risk-free",
    "risk free",
    "100%",
    "act now",
    "limited time",
    "funding",
    "raised",
    "series a",
    "series b",
    "promise",
    "skyrocket",
)
FLOOR = 0.85
# Identity facts must appear exactly as enriched; source/seniority/notes may be paraphrased.
EXACT_FACTS = ("first_name", "company", "title", "company_size", "industry", "country")


def active_prompt() -> str:
    return ACTIVE_PROMPT.read_text(encoding="utf-8").strip()


# ---- golden set --------------------------------------------------------------------------
def build_golden(n: int = 40) -> list[dict[str, Any]]:
    """Pick leads from the fixtures, spread over routes, and FREEZE their enrichment and the
    expected route, so later changes to fixtures/rules show up as differences."""
    fx = load_fixtures()
    by_route: dict[str, list[dict[str, Any]]] = {}
    for lead in fx["leads"]:
        e = enrich(lead, fx)
        v = values(e)
        r = route({**v, "score": score_v1(v).score})
        by_route.setdefault(r["route"], []).append(
            {
                "lead": lead,
                "enrichment": e,
                "expected": {"route": r["route"], "sla_hours": r["sla_hours"]},
            }
        )
    quota = {"ae": 8, "sdr": 18, "nurture": 14}
    golden: list[dict[str, Any]] = []
    for name, k in quota.items():
        golden += by_route.get(name, [])[:k]
    rest = [x for xs in by_route.values() for x in xs if x not in golden]
    golden += rest[: n - len(golden)]
    return golden[:n]


def load_golden() -> list[dict[str, Any]]:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


# ---- checks ------------------------------------------------------------------------------
def _texts(draft: dict[str, Any]) -> str:
    return " ".join(
        f"{a.get('subject') or ''} {a.get('body') or ''}" for a in draft.get("actions", [])
    )


def check(item: dict[str, Any], out: dict[str, Any]) -> dict[str, bool]:
    facts = out["facts"]
    draft, scored = out["draft"], out["scored"]
    text = _texts(draft)
    low = text.lower()
    allowed_numbers = {n for k in PROMPT_FACTS for n in re.findall(r"\d+", str(facts.get(k) or ""))}
    allowed_numbers |= {str(scored["sla_hours"]), str(scored["score"])}
    used = draft.get("facts_used", [])
    grounded = (
        all(f in PROMPT_FACTS and facts.get(f) not in (None, "") for f in used)
        and all(str(facts[f]).lower() in low for f in used if f in EXACT_FACTS)
        and set(re.findall(r"\d+", text)) <= allowed_numbers
    )
    actions = {a["action"] for a in draft.get("actions", [])}
    exp = item["expected"]
    return {
        "schema_valid": out["draft_source"] == "llm",
        "grounded": out["draft_source"] == "llm" and grounded,
        "no_forbidden": not any(w in low for w in FORBIDDEN),
        "routing_ok": scored["route"] == exp["route"] and scored["sla_hours"] == exp["sla_hours"],
        "task_if_hot": exp["route"] == "nurture" or "create_task" in actions,
    }


def run_eval(llm: LLM, prompt_name: str, golden: list[dict[str, Any]] | None = None):
    golden = golden or load_golden()
    graph = build_graph(llm, prompt_name)
    results = []
    for item in golden:
        out = graph.invoke({"lead": item["lead"], "enrichment": item["enrichment"], "trace": []})
        c = check(item, out)
        results.append(
            {
                "id": item["lead"]["id"],
                "checks": c,
                "score": sum(c.values()) / len(c),
                "draft_source": out["draft_source"],
                "error": out.get("llm", {}).get("error"),
            }
        )
    return results


# ---- statistics --------------------------------------------------------------------------
def paired_bootstrap(cand: np.ndarray, base: np.ndarray, b: int = 10_000, seed: int = 0):
    """Mean of (candidate - baseline) per lead, with a 95% bootstrap interval. Paired: the
    same lead is compared with itself, so lead difficulty cancels out."""
    diffs = np.asarray(cand, float) - np.asarray(base, float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(diffs), size=(b, len(diffs)))
    means = diffs[idx].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(diffs.mean()), float(lo), float(hi)


@dataclass
class GateResult:
    passed: bool
    mean_diff: float
    ci: tuple[float, float]
    candidate_mean: float
    baseline_mean: float
    reasons: list[str]


def gate(candidate: list[dict], baseline: list[dict], floor: float = FLOOR) -> GateResult:
    base = {r["id"]: r["score"] for r in baseline}
    ids = [r["id"] for r in candidate if r["id"] in base]
    if len(ids) != len(baseline):
        return GateResult(False, 0.0, (0.0, 0.0), 0.0, 0.0, ["candidate and baseline leads differ"])
    c = np.array([r["score"] for r in candidate if r["id"] in base])
    bl = np.array([base[i] for i in ids])
    mean, lo, hi = paired_bootstrap(c, bl)
    reasons = []
    if hi < 0:
        reasons.append(
            f"worse than baseline with 95% confidence (diff {mean:+.3f}, CI {lo:+.3f}..{hi:+.3f})"
        )
    if c.mean() < floor:
        reasons.append(f"candidate mean {c.mean():.3f} below floor {floor}")
    return GateResult(not reasons, mean, (lo, hi), float(c.mean()), float(bl.mean()), reasons)


def pass_rates(results: list[dict]) -> dict[str, float]:
    return {k: sum(r["checks"][k] for r in results) / len(results) for k in CHECKS}
