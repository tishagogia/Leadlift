"""Policy engine: gives each proposed CRM change a risk tier R0-R3, with reasons.

Rules live in policy.yaml (data, not code). evaluate() never trusts the agent: it looks at the
action, every property name (case-insensitive, deny by default) and the VALUES being written.
The "dry run" is the same call: Decision.explain() says why each tier was chosen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

TIERS = ("R0", "R1", "R2", "R3")
DEFAULT_RULES = Path(__file__).with_name("policy.yaml")


@dataclass
class Decision:
    tier: str
    reasons: list[str] = field(default_factory=list)
    rejected: bool = False  # e.g. a no-op patch: not tiered, simply refused

    @property
    def blocked(self) -> bool:
        return self.tier == "R3"

    @property
    def auto_apply(self) -> bool:
        return self.tier == "R0" and not self.rejected

    @property
    def needs_approval(self) -> bool:
        return self.tier in ("R1", "R2") and not self.rejected

    @property
    def needs_reason(self) -> bool:
        return self.tier == "R2"

    def explain(self) -> str:
        head = "REJECTED" if self.rejected else self.tier
        return head + ": " + "; ".join(self.reasons)

    def as_json(self) -> dict[str, Any]:
        return {"tier": self.tier, "rejected": self.rejected, "reasons": self.reasons}


@lru_cache
def load_rules(path: Path = DEFAULT_RULES) -> dict[str, Any]:
    rules = yaml.safe_load(path.read_text(encoding="utf-8"))
    if rules.get("version") != 1:
        raise ValueError("unsupported policy version")
    for tier in list(rules["actions"].values()) + list(rules["properties"]):
        if tier not in TIERS:
            raise ValueError(f"bad tier in policy: {tier}")
    return rules


def _max(a: str, b: str) -> str:
    return a if TIERS.index(a) >= TIERS.index(b) else b


def evaluate(
    action_type: str,
    patch: dict[str, Any] | None = None,
    before: dict[str, Any] | None = None,
    rules: dict[str, Any] | None = None,
) -> Decision:
    """action_type: e.g. update_properties. patch: {property: new value}.
    before: current CRM values (the before_image), needed for value rules and no-op checks."""
    rules = rules or load_rules()
    patch = patch or {}
    before = {k.lower(): v for k, v in (before or {}).items()}

    tier = rules["actions"].get(action_type)
    if tier is None:
        return Decision("R3", [f"action '{action_type}' is not in the policy (deny by default)"])
    d = Decision(tier, [f"action '{action_type}' is {tier}"])
    if action_type == "rollback":
        # Restores the before-image of one of OUR applied writes; value rules (e.g. "backwards")
        # don't apply, because going back is the whole point. CAS in the executor protects humans.
        d.reasons.append("restores our own earlier write; guarded by compare-and-swap")
        return d

    if action_type != "update_properties":
        if patch and action_type not in ("create_note", "create_task"):
            d.tier = "R3"
            d.reasons.append("unexpected patch on a non-update action")
        return d

    if not patch:
        return Decision(tier, ["empty patch"], rejected=True)
    if len(patch) > rules.get("max_properties_per_patch", 5):
        d.tier = "R3"
        d.reasons.append(
            f"patch touches {len(patch)} properties (max {rules['max_properties_per_patch']})"
        )

    by_prop = {p.lower(): t for t, props in rules["properties"].items() for p in props}
    changed = 0
    for raw_name, value in patch.items():
        name = raw_name.lower()
        if name != raw_name:
            d.reasons.append(f"'{raw_name}' treated as '{name}'")
        p_tier = by_prop.get(name)
        if p_tier is None:
            d.tier = "R3"
            d.reasons.append(f"'{name}' is not on the allow list (deny by default)")
            continue
        d.tier = _max(d.tier, p_tier)
        d.reasons.append(f"'{name}' is {p_tier}")

        new, old = _norm(value), _norm(before.get(name))
        if new != old:
            changed += 1
        vr = rules.get("value_rules", {}).get(name)
        if vr:
            _value_rule(d, name, old, new, vr)

    if rules.get("reject_no_op") and before and changed == 0:
        d.rejected = True
        d.reasons.append("no-op: every value already equals the current CRM value")
    return d


def _value_rule(d: Decision, name: str, old: str, new: str, vr: dict[str, Any]) -> None:
    order = vr.get("order", [])
    customer = set(vr.get("customer_stage", []))
    if new and order and new not in order:
        d.tier = "R3"
        d.reasons.append(f"{name} value '{new}' is not a known stage")
        return
    if (old in customer or new in customer) and old != new:
        t = vr.get("customer_stage_change", "R3")
        d.tier = _max(d.tier, t)
        d.reasons.append(
            f"{name} {old or '(empty)'} -> {new or '(empty)'} touches a customer stage: {t}"
        )
    if old in order and new in order and order.index(new) < order.index(old):
        t = vr.get("backwards", "R3")
        d.tier = _max(d.tier, t)
        d.reasons.append(f"{name} moves backwards {old} -> {new}: {t}")
    if old and not new:
        t = vr.get("backwards", "R3")
        d.tier = _max(d.tier, t)
        d.reasons.append(f"{name} would be cleared: {t}")


def _norm(v: Any) -> str:
    return "" if v is None else str(v).strip()
