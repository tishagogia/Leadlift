"""Scoring v1 (points rubric), scoring v2 (logistic regression, ADR 0005) and routing (P3.2).

Every score comes with reasons a salesperson can read:
  v1: "+30 source is demo_request"
  v2: "source is demo_request: raises the odds x2.3" (exact contribution, linear model)
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import yaml

HERE = Path(__file__).parent
SOURCES = ["demo_request", "pricing_page", "referral", "webinar", "content_download", "paid_social"]
SENIORITIES = ["c_level", "vp", "director", "manager", "individual", "student"]
SIZE_BANDS = [1, 10, 50, 200, 1000]
INDUSTRY_GROUPS = {"software": "high", "fintech": "high", "healthcare": "mid", "logistics": "mid"}
NOTE_FLAGS = {  # flag -> phrase in notes
    "pricing": "pricing",
    "timeline": "demo next week",
    "research": "just researching",
    "competitor": "another vendor",
    "integration": "integration",
    "student": "university",
}


@dataclass
class Score:
    score: int
    version: str
    reasons: list[str] = field(default_factory=list)


# ---- v1: rubric --------------------------------------------------------------------------
@lru_cache
def load_rubric(path: Path = HERE / "rubric.yaml") -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _band(size: int | None) -> int:
    size = int(size or 0)
    return max([b for b in SIZE_BANDS if size >= b], default=1)


def score_v1(v: dict[str, Any], rubric: dict[str, Any] | None = None) -> Score:
    """v: plain enrichment values (enrichment.values())."""
    r = rubric or load_rubric()
    parts: list[tuple[int, str]] = []
    if (pts := r["source"].get(v.get("source"))) is not None:
        parts.append((pts, f"source is {v.get('source')}"))
    if (pts := r["seniority"].get(v.get("seniority"))) is not None:
        parts.append((pts, f"seniority is {v.get('seniority')}"))
    band = _band(v.get("company_size"))
    parts.append((r["company_size"][band], f"company size {v.get('company_size')} (band {band}+)"))
    if (pts := r["industry"].get(v.get("industry"))) is not None:
        parts.append((pts, f"industry is {v.get('industry')}"))
    notes = (v.get("notes") or "").lower()
    for phrase, pts in r["notes"].items():
        if phrase in notes:
            parts.append((pts, f"notes mention '{phrase}'"))
    total = max(0, min(100, sum(p for p, _ in parts)))
    reasons = [f"{p:+d} {why}" for p, why in sorted(parts, key=lambda x: -abs(x[0])) if p]
    return Score(total, r["version"], reasons)


# ---- v2: logistic regression -------------------------------------------------------------
def feature_names() -> list[str]:
    return (
        [f"source={s}" for s in SOURCES[1:]]  # first level of each group is the baseline
        + [f"seniority={s}" for s in SENIORITIES[1:]]
        + [f"size>={b}" for b in SIZE_BANDS[1:]]
        + ["industry=high", "industry=mid"]
        + [f"notes:{f}" for f in NOTE_FLAGS]
    )


def featurize(v: dict[str, Any]) -> np.ndarray:
    notes = (v.get("notes") or "").lower()
    band = _band(v.get("company_size"))
    on = {
        f"source={v.get('source')}",
        f"seniority={v.get('seniority')}",
        f"size>={band}",
        f"industry={INDUSTRY_GROUPS.get(v.get('industry'), 'low')}",
        *[f"notes:{f}" for f, phrase in NOTE_FLAGS.items() if phrase in notes],
    }
    return np.array([1.0 if n in on else 0.0 for n in feature_names()])


def fit_logistic(X: np.ndarray, y: np.ndarray, l2: float = 1.0, iters: int = 50) -> np.ndarray:
    """Newton's method (IRLS) with an L2 penalty; intercept (column 0) is not penalised.
    Returns weights w with P(y=1|x) = sigmoid(w0 + x.w[1:])."""
    Xb = np.hstack([np.ones((len(X), 1)), X])
    w = np.zeros(Xb.shape[1])
    pen = np.full(Xb.shape[1], l2)
    pen[0] = 0.0
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(Xb @ w)))
        grad = Xb.T @ (p - y) + pen * w
        hess = (Xb * (p * (1 - p))[:, None]).T @ Xb + np.diag(pen)
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.max(np.abs(step)) < 1e-8:
            break
    return w


@dataclass
class LogisticModel:
    weights: np.ndarray  # [intercept, w1..wk]
    means: np.ndarray  # feature means in the training data (the "average lead")
    names: list[str]
    version: str = "logreg_v2"

    def predict(self, x: np.ndarray) -> float:
        return float(1 / (1 + math.exp(-(self.weights[0] + x @ self.weights[1:]))))

    def contributions(self, x: np.ndarray) -> np.ndarray:
        """Exact for a linear model (equals SHAP): w_j * (x_j - mean_j), in log-odds."""
        return self.weights[1:] * (x - self.means)

    def score(self, v: dict[str, Any], top: int = 4) -> Score:
        x = featurize(v)
        c = self.contributions(x)
        order = np.argsort(-np.abs(c))[:top]
        reasons = []
        for j in order:
            if abs(c[j]) > 0.05:
                direction = "raises" if c[j] > 0 else "lowers"
                reasons.append(f"{self.names[j]}: {direction} the odds x{math.exp(abs(c[j])):.1f}")
        return Score(round(100 * self.predict(x)), self.version, reasons)

    def to_json(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "names": self.names,
            "weights": [round(float(w), 6) for w in self.weights],
            "means": [round(float(m), 6) for m in self.means],
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> LogisticModel:
        if d["names"] != feature_names():
            raise ValueError("model was trained on different features")
        return cls(np.array(d["weights"]), np.array(d["means"]), d["names"], d["version"])


MODEL_FILE = HERE / "model_v2.json"


@lru_cache
def load_model(path: Path = MODEL_FILE) -> LogisticModel:
    return LogisticModel.from_json(json.loads(path.read_text(encoding="utf-8")))


def auc(scores: np.ndarray, labels: np.ndarray) -> float:
    """Area under the ROC curve = P(a random positive scores higher than a random negative).
    Rank formula (Mann-Whitney), ties get the average rank."""
    order = np.argsort(scores, kind="mergesort")
    ranks = np.empty(len(scores))
    s = scores[order]
    i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1] == s[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2 + 1
        i = j + 1
    pos = labels == 1
    n_pos, n_neg = pos.sum(), (~pos).sum()
    return float((ranks[pos].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


# ---- routing -----------------------------------------------------------------------------
@lru_cache
def load_routing(path: Path = HERE / "routing.yaml") -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


_OPS = {
    "eq": lambda a, b: a == b,
    "in": lambda a, b: a in b,
    "gte": lambda a, b: a is not None and a >= b,
    "lt": lambda a, b: a is not None and a < b,
}


def route(facts: dict[str, Any], rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """facts: score, company_size, seniority, source. Returns route, sla_hours, rule name."""
    rules = rules or load_routing()
    for rule in rules["rules"]:
        if all(
            _OPS[op](facts.get(f), val)
            for f, cond in rule["when"].items()
            for op, val in cond.items()
        ):
            return {
                "route": rule["route"],
                "sla_hours": rule["sla_hours"],
                "rule": rule["name"],
                "version": rules["version"],
            }
    raise ValueError("no routing rule matched; the last rule must have an empty 'when'")
