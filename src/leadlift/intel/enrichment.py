"""Enrichment with provenance (P3.1).

For every field we keep: the chosen value, which source it came from, when that source saw it,
how much we trust it, the other candidates, and the rule that picked the winner.
Conflict rule (enrichment.yaml): newest-and-most-trusted wins; trust halves every year.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from leadlift.db.models import LeadFeatures

RULES = Path(__file__).with_name("enrichment.yaml")
RULE_TEXT = "highest effective confidence (trust x 0.5^(age/365d)), then newest, then source order"
FIXTURES = Path(__file__).resolve().parents[3] / "data" / "fixtures"

SENIORITY = [  # first match wins; derived field, provenance = the title it came from
    ("student", ("student", "intern")),
    ("c_level", ("chief", "ceo", "cto", "coo", "cfo")),
    ("vp", ("vp", "vice president")),
    ("director", ("director", "head of")),
    ("manager", ("manager",)),
]


@lru_cache
def load_rules(path: Path = RULES) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@lru_cache
def load_fixtures(folder: Path = FIXTURES) -> dict[str, Any]:
    return {
        name: json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("leads", "firmographic", "people")
    }


def seniority(title: str | None) -> str:
    """Whole words only: "Director" must not match "cto"."""
    t = " " + " ".join(re.findall(r"[a-z]+", (title or "").lower())) + " "
    for level, words in SENIORITY:
        if any(f" {w} " in t for w in words):
            return level
    return "individual"


def _effective(base: float, observed_at: datetime, now: datetime, half_life: float) -> float:
    age_days = max(0.0, (now - observed_at).total_seconds() / 86400)
    return round(base * 0.5 ** (age_days / half_life), 4)


def resolve(candidates: list[dict[str, Any]], order: list[str]) -> dict[str, Any]:
    """Pick the winner. Each candidate: source, value, observed_at, confidence,
    effective_confidence."""
    ranked = sorted(
        candidates,
        key=lambda c: (
            -c["effective_confidence"],
            -datetime.fromisoformat(c["observed_at"]).timestamp(),
            order.index(c["source"]),
        ),
    )
    win = ranked[0]
    conflict = len({json.dumps(c["value"]) for c in candidates}) > 1
    return {
        "value": win["value"],
        "source": win["source"],
        "observed_at": win["observed_at"],
        "confidence": win["effective_confidence"],
        "conflict": conflict,
        "rule": RULE_TEXT,
        "candidates": candidates,
    }


def enrich(lead: dict[str, Any], fixtures: dict[str, Any], now: datetime | None = None) -> dict:
    """Return lead_features.enrichment for one fixture lead."""
    rules = load_rules()
    now = now or datetime.fromisoformat(lead["created_at"])
    half_life = float(rules["half_life_days"])
    observed = {
        "form": lead.get("form", {}),
        "firmographic": fixtures["firmographic"].get(lead["domain"], {}),
        "people": fixtures["people"].get(lead["email"], {}),
    }
    if "company" not in observed["form"]:
        observed["form"] = {**observed["form"], "company": lead.get("company")}
    out: dict[str, Any] = {}
    for field, order in rules["fields"].items():
        cands = []
        for src in order:
            data = observed[src]
            if data.get(field) in (None, ""):
                continue
            ts = datetime.fromisoformat(data["observed_at"])
            base = float(rules["sources"][src])
            cands.append(
                {
                    "source": src,
                    "value": data[field],
                    "observed_at": ts.isoformat(),
                    "confidence": base,
                    "effective_confidence": _effective(base, ts, now, half_life),
                }
            )
        if cands:
            out[field] = resolve(cands, order)
    title = out.get("title", {}).get("value")
    out["seniority"] = {
        "value": seniority(title),
        "source": "derived:title",
        "observed_at": out.get("title", {}).get("observed_at"),
        "confidence": out.get("title", {}).get("confidence", 0.0),
        "conflict": False,
        "rule": "keyword match on title",
        "candidates": [],
    }
    for field in ("source", "notes"):  # facts about the lead itself, from our own form/CRM
        out[field] = {
            "value": lead.get(field, ""),
            "source": "lead",
            "observed_at": lead["created_at"],
            "confidence": 1.0,
            "conflict": False,
            "rule": "own record",
            "candidates": [],
        }
    out["first_name"] = {
        "value": lead.get("first_name"),
        "source": "lead",
        "observed_at": lead["created_at"],
        "confidence": 1.0,
        "conflict": False,
        "rule": "own record",
        "candidates": [],
    }
    return out


def values(enrichment: dict[str, Any]) -> dict[str, Any]:
    """Just {field: chosen value}, for scoring and prompts."""
    return {k: v["value"] for k, v in enrichment.items()}


def save_features(session: Session, lead_id, enrichment: dict[str, Any], **extra) -> None:
    """Upsert lead_features for a lead (enrichment + optional score fields). Caller commits."""
    row = {"lead_id": lead_id, "enrichment": enrichment, "updated_at": datetime.now(UTC), **extra}
    stmt = insert(LeadFeatures).values(**row)
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=["lead_id"], set_={k: stmt.excluded[k] for k in row if k != "lead_id"}
        )
    )
