"""Simulated sales history for training/comparing scorers (P3.2). Synthetic, seeded.

Each simulated lead gets features like the fixtures, and an outcome (did they book a meeting?)
drawn from a HIDDEN true model. The hidden truth deliberately differs from the hand-made rubric
(for example VPs book more meetings than CEOs, and "integration" questions matter less than the
rubric thinks), so we can see whether a learned model finds what the rubric misses.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from leadlift.intel.fixtures import INDUSTRIES, NOTES, SOURCES, TITLES

TRUE_LOGIT = {
    "intercept": -2.6,
    "source": {
        "demo_request": 1.6,
        "pricing_page": 1.3,
        "referral": 1.1,
        "webinar": 0.3,
        "content_download": -0.1,
        "paid_social": 0.0,
    },
    "seniority": {
        "c_level": 0.4,
        "vp": 0.9,
        "director": 0.8,
        "manager": 0.4,
        "individual": 0.0,
        "student": -2.2,
    },
    "size": {1: 0.0, 10: 0.2, 50: 0.5, 200: 0.8, 1000: 0.6},
    "industry": {"software": 0.5, "fintech": 0.5, "healthcare": 0.2, "logistics": 0.2},
    "notes": {
        "pricing": 0.6,
        "timeline": 1.0,
        "research": -0.6,
        "competitor": 0.3,
        "integration": 0.1,
        "student": 0.0,
        "none": 0.0,
    },
}
_SIZES = [8, 25, 60, 150, 400, 1200, 5000]
_SIZE_P = [0.12, 0.18, 0.2, 0.2, 0.15, 0.1, 0.05]


def _band(size: int) -> int:
    return max(b for b in (1, 10, 50, 200, 1000) if size >= b)


def simulate(n: int, seed: int) -> tuple[list[dict[str, Any]], np.ndarray]:
    rng = np.random.default_rng(seed)
    rows, ys = [], []
    for _ in range(n):
        level = str(rng.choice(list(TITLES), p=[0.08, 0.14, 0.2, 0.25, 0.28, 0.05]))
        note = (
            "student"
            if level == "student"
            else str(
                rng.choice(
                    ["pricing", "timeline", "research", "competitor", "integration", "none"],
                    p=[0.18, 0.12, 0.25, 0.12, 0.13, 0.2],
                )
            )
        )
        v = {
            "source": str(rng.choice(SOURCES, p=[0.15, 0.12, 0.2, 0.25, 0.1, 0.18])),
            "seniority": level,
            "company_size": int(rng.choice(_SIZES, p=_SIZE_P)),
            "industry": str(rng.choice(INDUSTRIES)),
            "notes": NOTES[note],
        }
        t = TRUE_LOGIT
        logit = (
            t["intercept"]
            + t["source"][v["source"]]
            + t["seniority"][level]
            + t["size"][_band(v["company_size"])]
            + t["industry"].get(v["industry"], 0.0)
            + t["notes"][note]
        )
        p_true = 1 / (1 + np.exp(-logit))
        ys.append(int(rng.random() < p_true))
        rows.append({**v, "_p_true": float(p_true)})  # hidden: only for the ceiling
    return rows, np.array(ys)
