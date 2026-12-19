"""P3.1 enrichment with provenance + P3.2 scoring and routing."""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pytest
from sqlalchemy import select

from leadlift.db.models import Lead, LeadFeatures
from leadlift.intel.enrichment import (
    enrich,
    load_fixtures,
    resolve,
    save_features,
    seniority,
    values,
)
from leadlift.intel.fixtures import generate
from leadlift.intel.history import simulate
from leadlift.intel.scoring import (
    LogisticModel,
    auc,
    feature_names,
    featurize,
    fit_logistic,
    load_model,
    route,
    score_v1,
)


# ---- fixtures + enrichment ---------------------------------------------------------------
def test_fixtures_are_deterministic_synthetic_and_complete():
    a, b = generate(), generate()
    assert a == b and len(a["leads"]) == 200
    assert all(lead["email"].endswith(".example.com") for lead in a["leads"])
    assert len({lead["domain"] for lead in a["leads"]}) == 200


def test_committed_fixture_files_match_generator():
    assert load_fixtures()["leads"] == generate()["leads"]


def test_every_field_has_provenance():
    fx = load_fixtures()
    e = enrich(fx["leads"][0], fx)
    for field in ("company_size", "industry", "title", "seniority", "source"):
        assert {"value", "source", "observed_at", "confidence", "rule"} <= set(e[field])


def test_fixtures_contain_conflicts_and_both_sides_can_win():
    fx = load_fixtures()
    winners = {
        e["company_size"]["source"]
        for e in (enrich(lead, fx) for lead in fx["leads"])
        if e["company_size"]["conflict"]
    }
    assert winners == {"form", "firmographic"}


def test_fresh_form_beats_stale_database_but_trusted_fresh_database_beats_form():
    now = "2026-12-10T00:00:00+00:00"
    stale = {
        "source": "firmographic",
        "value": 25,
        "observed_at": "2024-06-01T00:00:00+00:00",
        "confidence": 0.85,
        "effective_confidence": 0.85 * 0.5 ** (557 / 365),
    }
    fresh_db = {**stale, "value": 400, "observed_at": now, "effective_confidence": 0.85}
    form = {
        "source": "form",
        "value": 400,
        "observed_at": now,
        "confidence": 0.6,
        "effective_confidence": 0.6,
    }
    assert resolve([stale, form], ["firmographic", "form"])["source"] == "form"
    assert resolve([{**fresh_db, "value": 300}, form], ["firmographic", "form"])["value"] == 300
    r = resolve([stale, form], ["firmographic", "form"])
    assert r["conflict"] and len(r["candidates"]) == 2


@pytest.mark.parametrize(
    ("title", "level"),
    [
        ("Director of RevOps", "director"),
        ("CTO", "c_level"),
        ("Head of Data", "director"),
        ("VP Sales", "vp"),
        ("Intern", "student"),
        ("SDR", "individual"),
    ],
)
def test_seniority_matches_whole_words(title, level):
    assert seniority(title) == level


def test_features_are_saved_and_updated(session):
    fx = load_fixtures()
    lead = Lead(email_hash="9" * 64, source="fixture", received_at=datetime.now(UTC))
    session.add(lead)
    session.flush()
    e = enrich(fx["leads"][0], fx)
    save_features(session, lead.id, e)
    save_features(session, lead.id, e, score=42.0, score_version="rubric_v1", reasons=["x"])
    session.commit()
    row = session.execute(select(LeadFeatures)).scalar_one()
    assert (
        row.score == 42.0 and row.enrichment["company_size"]["value"] == e["company_size"]["value"]
    )


# ---- scoring -----------------------------------------------------------------------------
def test_rubric_points_and_reasons():
    v = {
        "source": "demo_request",
        "seniority": "vp",
        "company_size": 400,
        "industry": "software",
        "notes": "Asked about pricing for the team plan.",
    }
    s = score_v1(v)
    assert s.score == 30 + 18 + 15 + 10 + 10
    assert s.reasons[0] == "+30 source is demo_request"
    assert "+10 notes mention 'pricing'" in s.reasons


def test_rubric_is_clipped():
    student = {
        "source": "paid_social",
        "seniority": "student",
        "company_size": 5,
        "notes": "Working on a university project.",
    }
    assert score_v1(student).score == 0


def test_logistic_regression_recovers_known_weights():
    rng = np.random.default_rng(0)
    X = rng.integers(0, 2, size=(4000, 3)).astype(float)
    true = np.array([-1.0, 2.0, -1.5, 0.0])
    p = 1 / (1 + np.exp(-(true[0] + X @ true[1:])))
    y = (rng.random(4000) < p).astype(float)
    w = fit_logistic(X, y, l2=0.01)
    assert np.allclose(w, true, atol=0.2)


def test_contributions_explain_the_prediction_exactly():
    """Linear model: log-odds(x) = log-odds(average lead) + sum of contributions."""
    m = load_model()
    v = {
        "source": "pricing_page",
        "seniority": "vp",
        "company_size": 400,
        "industry": "fintech",
        "notes": "Wants a demo next week; current contract ends this quarter.",
    }
    x = featurize(v)
    logit = np.log(m.predict(x) / (1 - m.predict(x)))
    base = m.weights[0] + m.means @ m.weights[1:]
    assert logit == pytest.approx(base + m.contributions(x).sum())
    assert m.score(v).reasons  # readable reasons exist


def test_model_file_matches_feature_list():
    assert load_model().names == feature_names()
    with pytest.raises(ValueError):
        LogisticModel.from_json({**load_model().to_json(), "names": ["other"]})


def test_auc_simple_cases():
    assert auc(np.array([0.1, 0.4, 0.35, 0.8]), np.array([0, 0, 1, 1])) == 0.75
    assert auc(np.array([1.0, 1.0]), np.array([0, 1])) == 0.5  # ties count half


def test_v2_is_not_worse_than_v1_on_held_out_history():
    test, y = simulate(1500, seed=7)
    v1 = np.array([score_v1(v).score for v in test], dtype=float)
    v2 = np.array([load_model().score(v).score for v in test], dtype=float)
    assert auc(v2, y) >= auc(v1, y) - 0.01


# ---- routing -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({"score": 90, "company_size": 1200, "seniority": "vp"}, ("ae", 4)),
        ({"score": 90, "company_size": 60, "seniority": "vp"}, ("sdr", 4)),
        ({"score": 50, "company_size": 60, "seniority": "manager"}, ("sdr", 24)),
        ({"score": 10, "company_size": 60, "seniority": "manager"}, ("nurture", 72)),
        ({"score": 95, "company_size": 5000, "seniority": "student"}, ("nurture", 168)),
    ],
)
def test_routing_rules(facts, expected):
    r = route(facts)
    assert (r["route"], r["sla_hours"]) == expected and r["rule"]


def test_every_fixture_lead_gets_a_route():
    fx = load_fixtures()
    for lead in fx["leads"]:
        v = values(enrich(lead, fx))
        assert route({**v, "score": score_v1(v).score})["route"] in {"ae", "sdr", "nurture"}
