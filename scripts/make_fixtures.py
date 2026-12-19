"""Write the synthetic fixtures to data/fixtures/ (deterministic: same seed, same files)."""

from __future__ import annotations

import json
from pathlib import Path

from leadlift.intel.fixtures import generate

OUT = Path(__file__).resolve().parents[1] / "data" / "fixtures"

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    data = generate()
    for name, content in data.items():
        (OUT / f"{name}.json").write_text(json.dumps(content, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(data['leads'])} leads to {OUT}")
