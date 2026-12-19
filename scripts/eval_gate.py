"""Evaluate the agent on the golden set and gate against the baseline (P3.4).

    python scripts/eval_gate.py                       # CI: replay cached LLM answers, compare
    python scripts/eval_gate.py --prompt draft_degraded
    python scripts/eval_gate.py --write-baseline      # store current results as the baseline
    python scripts/eval_gate.py --freeze-golden       # (re)build data/golden/leads.json
Record missing LLM answers (uses Gemini quota):  set LEADLIFT_LLM_MODE=record first.
Exit code 1 = the gate failed (CI turns red).
"""

from __future__ import annotations

import argparse
import json
import sys

from leadlift.agent.evals import (
    BASELINE,
    CHECKS,
    GOLDEN,
    active_prompt,
    build_golden,
    gate,
    load_golden,
    pass_rates,
    run_eval,
)
from leadlift.agent.llm import default_llm
from leadlift.core.config import get_settings


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", default=None, help="prompt name (default: prompts/active.txt)")
    ap.add_argument("--write-baseline", action="store_true")
    ap.add_argument("--freeze-golden", action="store_true")
    args = ap.parse_args()

    if args.freeze_golden:
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(json.dumps(build_golden(), indent=1) + "\n", encoding="utf-8")
        print(f"froze {len(load_golden())} golden leads -> {GOLDEN}")
        return 0

    prompt = args.prompt or active_prompt()
    llm = default_llm(get_settings().gemini_api_key.get_secret_value())
    results = run_eval(llm, prompt)
    if llm.calls:
        print(f"(made {llm.calls} real Gemini calls; answers saved to data/llm_cache)")
    if args.write_baseline:
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(
            json.dumps({"prompt": prompt, "results": results}, indent=1) + "\n", encoding="utf-8"
        )
        print(f"baseline written for prompt '{prompt}' ({len(results)} leads)")
        return 0

    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    g = gate(results, baseline["results"])
    cand, base = pass_rates(results), pass_rates(baseline["results"])
    print(
        f"\nEVAL GATE: candidate prompt '{prompt}' vs baseline '{baseline['prompt']}'"
        f" on {len(results)} golden leads"
    )
    print(f"{'check':<14} {'baseline':>9} {'candidate':>10}")
    for k in CHECKS:
        print(f"{k:<14} {base[k]:>9.0%} {cand[k]:>10.0%}")
    print(f"{'mean score':<14} {g.baseline_mean:>9.3f} {g.candidate_mean:>10.3f}")
    print(f"paired diff {g.mean_diff:+.3f}, 95% CI {g.ci[0]:+.3f} .. {g.ci[1]:+.3f}")
    failing = [r for r in results if r["score"] < 1][:5]
    for r in failing:
        bad = [k for k, ok in r["checks"].items() if not ok]
        print(f"  {r['id']}: failed {', '.join(bad)}" + (f" ({r['error']})" if r["error"] else ""))
    print("RESULT:", "PASS" if g.passed else "FAIL - " + "; ".join(g.reasons))
    return 0 if g.passed else 1


if __name__ == "__main__":
    sys.exit(main())
