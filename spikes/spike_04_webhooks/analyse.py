"""Analyse captured webhooks: counts, order, unique fields, duplicate eventIds, signature versions.

Run (from repo root):  python spikes/spike_04_webhooks/analyse.py [path/to/webhooks.jsonl]
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[1] / "captured_webhooks" / "webhooks.jsonl"


def load(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def analyse(requests: list[dict]) -> dict:
    events = []
    for i, req in enumerate(requests):
        body = req.get("body")
        for ev in body if isinstance(body, list) else [body] if isinstance(body, dict) else []:
            events.append({**ev, "_request": i, "_received_ms": req["received_ms"]})

    event_ids = [e.get("eventId") for e in events]
    dup_ids = sorted(k for k, v in Counter(event_ids).items() if v > 1 and k is not None)
    field_values: dict[str, set] = {}
    for e in events:
        for k, v in e.items():
            if not k.startswith("_"):
                field_values.setdefault(k, set()).add(json.dumps(v))
    return {
        "requests": len(requests),
        "events": len(events),
        "events_per_request": [len(r["body"]) if isinstance(r.get("body"), list) else 1 for r in requests],
        "signature_versions": dict(Counter(r.get("signature_version") for r in requests)),
        "signature_ok": dict(Counter(str(r.get("signature_ok")) for r in requests)),
        "signature_reasons": dict(Counter(r.get("signature_reason") for r in requests)),
        "subscription_types": dict(Counter(e.get("subscriptionType") for e in events)),
        "duplicate_event_ids": dup_ids,
        "fields_unique_per_event": sorted(k for k, s in field_values.items() if len(s) == len(events) > 1),
        "fields_seen": sorted(field_values),
        "order": [
            {k: e.get(k) for k in ("_request", "occurredAt", "subscriptionType", "objectId",
                                   "propertyName", "propertyValue", "eventId", "attemptNumber",
                                   "changeSource")}
            for e in events
        ],
    }


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    if not path.exists():
        raise SystemExit(f"No log yet at {path}")
    print(json.dumps(analyse(load(path)), indent=2))
