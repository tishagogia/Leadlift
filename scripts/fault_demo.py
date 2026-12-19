"""Run the five fault-injection scenarios and print a pass/fail table (for the demo video).

    python scripts/fault_demo.py          (or: make faults)

Needs TEST_DATABASE_URL (the leadlift_test database). Writes nothing to HubSpot: SimCRM only.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


class Collector:
    def __init__(self):
        self.rows: list[tuple[str, str, float]] = []

    def pytest_runtest_logreport(self, report):
        if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
            self.rows.append((report.nodeid, report.outcome.upper(), report.duration))


def main() -> int:
    c = Collector()
    start = time.monotonic()
    code = pytest.main(
        [
            str(ROOT / "tests" / "test_fault_suite.py"),
            "-q",
            "-p",
            "no:warnings",
            "-o",
            "addopts=",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        plugins=[c],
    )
    import importlib.util

    spec = importlib.util.spec_from_file_location("suite", ROOT / "tests" / "test_fault_suite.py")
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
    suite = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(suite)
    title = {
        n: (getattr(suite, n).__doc__ or n).strip().splitlines()[0]
        for n in dir(suite)
        if n.startswith("test_")
    }
    width = max(len(t) for t in title.values())
    print()
    print("LEADLIFT FAULT-INJECTION SUITE (SimCRM, no real CRM calls)")
    print("-" * (width + 22))
    print(f"{'Scenario':<{width}}  {'Result':<8}  Time")
    print("-" * (width + 22))
    for nodeid, outcome, dur in c.rows:
        name = nodeid.split("::")[-1]
        mark = "PASS" if outcome == "PASSED" else "FAIL"
        print(f"{title.get(name, name):<{width}}  {mark:<8}  {dur:4.2f}s")
    print("-" * (width + 22))
    passed = sum(o == "PASSED" for _, o, _ in c.rows)
    print(f"{passed}/{len(c.rows)} passed in {time.monotonic() - start:.1f}s")
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
