"""Spike 7: does a free LLM return valid JSON for our Pydantic schema?

Run from the repo root:
    python spikes/spike_07_llm/run.py                 # Gemini, 5 leads x 4 = 20 calls
    python spikes/spike_07_llm/run.py --provider ollama --model <pulled-model>

For each call: send the prompt + JSON schema, validate the answer with
Pydantic, record latency. If the provider says "busy" or "rate limited"
(429/503), record it, wait as told (max 60 s) and retry that call once.
Results go to spikes/llm_results/ (git-ignored). Keys are never printed.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from leads import LEADS  # noqa: E402
from providers import LLMProvider, LLMResult, make_provider  # noqa: E402
from schema import FollowUpProposal, json_schema  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "spikes" / "llm_results"
RETRY_STATUSES = {429, 503}
MAX_WAIT_S = 60.0


def build_prompt(lead: dict) -> str:
    return (
        "You are a sales assistant. Propose exactly ONE follow-up action for this "
        "inbound lead. Allowed actions: create_task, create_note, or update_property "
        "(only jobtitle or lifecyclestage). Use only facts from the lead data; do not "
        "invent facts. Keep subject under 120 characters. confidence is 0 to 1. "
        "For create_task and create_note, set property_name and property_value to null.\n\n"
        f"Lead data (JSON):\n{json.dumps(lead, indent=2)}"
    )


def classify(result: LLMResult) -> tuple[str, str | None]:
    """Return (outcome, detail). outcome: valid | invalid_json | schema_error | http_error."""
    if result.status != 200 or result.text is None:
        return "http_error", result.error
    try:
        data = json.loads(result.text)
    except json.JSONDecodeError as exc:
        return "invalid_json", str(exc)[:200]
    try:
        FollowUpProposal.model_validate(data)
    except ValidationError as exc:
        return "schema_error", "; ".join(e["msg"] for e in exc.errors())[:300]
    return "valid", None


def run_call(provider: LLMProvider, lead: dict, schema: dict, sleep=time.sleep) -> dict:
    """One logical call, with at most one retry after a 429/503."""
    prompt = build_prompt(lead)
    attempts = []
    for attempt in range(2):
        result = provider.generate_json(prompt, schema)
        outcome, detail = classify(result)
        attempts.append({**asdict(result), "outcome": outcome, "detail": detail})
        if result.status in RETRY_STATUSES and attempt == 0:
            sleep(min(result.retry_after_s or 10.0, MAX_WAIT_S))
            continue
        break
    return {"lead_id": lead["id"], "attempts": attempts, "final": attempts[-1]["outcome"]}


def summarise(calls: list[dict]) -> dict:
    finals = [c["final"] for c in calls]
    answered = [c for c in calls if c["final"] != "http_error"]
    latencies = [a["latency_s"] for c in calls for a in c["attempts"] if a["status"] == 200]
    busy = [{"lead_id": c["lead_id"], "status": a["status"], "retry_after_s": a["retry_after_s"],
             "error": a["error"]}
            for c in calls for a in c["attempts"] if a["status"] in RETRY_STATUSES]
    valid = finals.count("valid")
    return {
        "calls": len(calls),
        "valid": valid,
        "invalid_json": finals.count("invalid_json"),
        "schema_error": finals.count("schema_error"),
        "http_error_after_retry": finals.count("http_error"),
        "valid_rate_of_answers": round(valid / len(answered), 3) if answered else None,
        "first_try_valid": sum(1 for c in calls if c["attempts"][0]["outcome"] == "valid"),
        "latency_s_mean": round(statistics.mean(latencies), 2) if latencies else None,
        "latency_s_median": round(statistics.median(latencies), 2) if latencies else None,
        "latency_s_max": round(max(latencies), 2) if latencies else None,
        "busy_or_rate_limited": busy,
        "pass_19_of_20": valid >= 19 and len(calls) == 20,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default="gemini")
    parser.add_argument("--model", default=None)
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between calls")
    args = parser.parse_args(argv)

    load_dotenv(REPO_ROOT / ".env")
    provider = make_provider(args.provider, args.model)
    schema = json_schema()
    calls = []
    for rep in range(args.repeats):
        for lead in LEADS:
            call = run_call(provider, lead, schema)
            calls.append(call)
            last = call["attempts"][-1]
            print(f"[{len(calls):2}] {lead['id']} rep{rep + 1}: {call['final']:<12} "
                  f"HTTP {last['status']} {last['latency_s']:.2f}s"
                  + (f"  ({len(call['attempts'])} attempts)" if len(call["attempts"]) > 1 else ""))
            if args.delay:
                time.sleep(args.delay)

    summary = summarise(calls)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = RESULTS_DIR / f"{provider.name}_{stamp}.json"
    out.write_text(json.dumps({"provider": provider.name, "model": provider.model,
                               "summary": summary, "calls": calls}, indent=2), encoding="utf-8")
    print(json.dumps({"provider": provider.name, "model": provider.model, **summary}, indent=2))
    print(f"saved: {out.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
