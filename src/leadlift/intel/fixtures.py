"""Synthetic lead fixtures (P3.1). Fake people, fake companies, example.com emails only.

Three "sources" describe each lead, and they sometimes disagree on purpose:
  form          what the lead typed in (fresh, but self-reported)
  firmographic  a company database (trusted, but can be out of date)
  people        a people database (job title; can be out of date when someone changes role)
Run `python scripts/make_fixtures.py` to (re)write data/fixtures/*.json. Same seed -> same files.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

SEED = 2026
BASE = datetime(2026, 12, 1, tzinfo=UTC)

FIRST = [
    "Ada",
    "Ben",
    "Chen",
    "Dara",
    "Eli",
    "Fatima",
    "Goran",
    "Hana",
    "Ivo",
    "Jun",
    "Kai",
    "Lena",
    "Mateo",
    "Nia",
    "Omar",
    "Priya",
    "Quinn",
    "Rosa",
    "Sam",
    "Tomas",
    "Uma",
    "Vik",
    "Wen",
    "Yara",
    "Zane",
]
LAST = [
    "Abbott",
    "Barros",
    "Cole",
    "Dvorak",
    "Eze",
    "Fischer",
    "Gupta",
    "Haas",
    "Ito",
    "Jensen",
    "Khan",
    "Larsen",
    "Moreau",
    "Novak",
    "Okafor",
    "Petrov",
    "Quist",
    "Rossi",
    "Sato",
    "Tan",
]
PART1 = [
    "Bright",
    "North",
    "Quiet",
    "Silver",
    "Blue",
    "Iron",
    "Lumen",
    "Cedar",
    "Nova",
    "Pixel",
    "Harbor",
    "Atlas",
    "Vector",
    "Maple",
    "Orbit",
]
PART2 = ["fern", "stack", "loop", "field", "wave", "forge", "grid", "path", "mint", "leaf"]
SUFFIX = ["Analytics", "Labs", "Logistics", "Health", "Systems", "Retail", "Finance", "Works"]
INDUSTRIES = [
    "software",
    "fintech",
    "healthcare",
    "logistics",
    "retail",
    "manufacturing",
    "education",
    "media",
]
COUNTRIES = ["US", "GB", "DE", "IN", "NL", "CA", "AU", "SG"]
SOURCES = ["demo_request", "pricing_page", "webinar", "content_download", "referral", "paid_social"]
TITLES = {
    "c_level": ["CEO", "CTO", "COO", "Chief Revenue Officer"],
    "vp": ["VP Sales", "VP Marketing", "VP Engineering", "VP Operations"],
    "director": ["Director of Sales", "Director of RevOps", "Head of Growth", "Head of Data"],
    "manager": ["Sales Manager", "Marketing Manager", "RevOps Manager", "Engineering Manager"],
    "individual": ["Account Executive", "Data Analyst", "Software Engineer", "SDR"],
    "student": ["Student", "Intern"],
}
NOTES = {
    "pricing": "Asked about pricing for the team plan.",
    "timeline": "Wants a demo next week; current contract ends this quarter.",
    "research": "Just researching options for now.",
    "competitor": "Currently evaluating another vendor.",
    "integration": "Needs a HubSpot integration before buying.",
    "student": "Working on a university project.",
    "none": "",
}


def _size_bucket_value(rng: np.random.Generator) -> int:
    return int(
        rng.choice([8, 25, 60, 150, 400, 1200, 5000], p=[0.12, 0.18, 0.2, 0.2, 0.15, 0.1, 0.05])
    )


def generate(n: int = 200, seed: int = SEED) -> dict[str, Any]:
    """Return {"leads": [...], "firmographic": {domain: {...}}, "people": {email: {...}}}."""
    rng = np.random.default_rng(seed)
    leads, firmo, people = [], {}, {}
    used_domains: set[str] = set()
    if n > len(PART1) * len(PART2) * len(SUFFIX):
        raise ValueError("not enough distinct company names for n leads")
    for i in range(1, n + 1):
        first, last = str(rng.choice(FIRST)), str(rng.choice(LAST))
        while True:
            name = f"{rng.choice(PART1)}{rng.choice(PART2)} {rng.choice(SUFFIX)}"
            domain = name.replace(" ", "").lower() + ".example.com"  # 15*10*8 = 1200 names
            if domain not in used_domains:
                used_domains.add(domain)
                break
        level = str(rng.choice(list(TITLES), p=[0.08, 0.14, 0.2, 0.25, 0.28, 0.05]))
        title = str(rng.choice(TITLES[level]))
        true_size = _size_bucket_value(rng)
        industry = str(rng.choice(INDUSTRIES))
        country = str(rng.choice(COUNTRIES))
        source = str(rng.choice(SOURCES, p=[0.15, 0.12, 0.2, 0.25, 0.1, 0.18]))
        note_key = (
            "student"
            if level == "student"
            else str(
                rng.choice(
                    ["pricing", "timeline", "research", "competitor", "integration", "none"],
                    p=[0.18, 0.12, 0.25, 0.12, 0.13, 0.2],
                )
            )
        )
        created = BASE + timedelta(hours=int(rng.integers(0, 24 * 14)))
        email = f"{first.lower()}.{last.lower()}.{i:04d}@{domain}"

        # --- deliberate conflicts -------------------------------------------------------
        form_size, form_industry, form_title = true_size, industry, title
        r = rng.random()
        if r < 0.15:  # lead rounds their company size badly on the form
            form_size = int(true_size * float(rng.choice([0.2, 0.5, 3, 10])))
        firmo_size, firmo_age_days = true_size, int(rng.integers(10, 200))
        if rng.random() < 0.15:  # company database is stale: company grew since
            firmo_size = max(3, true_size // 4)
            firmo_age_days = int(rng.integers(500, 1100))
        if rng.random() < 0.08:  # wrong industry in the form
            form_industry = str(rng.choice([x for x in INDUSTRIES if x != industry]))
        people_title, people_age = title, int(rng.integers(5, 120))
        if rng.random() < 0.10:  # person changed role; people DB still has the old title
            people_title = str(rng.choice(TITLES["individual"] + TITLES["manager"]))
            people_age = int(rng.integers(400, 900))

        leads.append(
            {
                "id": f"L{i:04d}",
                "first_name": first,
                "last_name": last,
                "email": email,
                "company": name,
                "domain": domain,
                "country": country,
                "source": source,
                "notes": NOTES[note_key],
                "created_at": created.isoformat(),
                "form": {
                    "company_size": form_size,
                    "industry": form_industry,
                    "title": form_title,
                    "observed_at": created.isoformat(),
                },
            }
        )
        firmo[domain] = {
            "company": name,
            "company_size": firmo_size,
            "industry": industry,
            "country": country,
            "observed_at": (created - timedelta(days=firmo_age_days)).isoformat(),
        }
        people[email] = {
            "title": people_title,
            "observed_at": (created - timedelta(days=people_age)).isoformat(),
        }
    return {"leads": leads, "firmographic": firmo, "people": people}
