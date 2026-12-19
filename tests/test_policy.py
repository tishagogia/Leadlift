"""P2.2: policy tiers, value rules, and attempts to sneak past the policy."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from leadlift.governance.policy import evaluate, load_rules

CONTACT = {"jobtitle": "Engineer", "lifecyclestage": "lead", "hubspot_owner_id": "11"}


# ---- one test per tier ---------------------------------------------------------------
@pytest.mark.parametrize("action", ["create_note", "create_task"])
def test_r0_notes_and_tasks_auto_apply(action):
    d = evaluate(action)
    assert d.tier == "R0" and d.auto_apply and not d.needs_approval


def test_r1_plain_property_needs_approval():
    d = evaluate("update_properties", {"jobtitle": "CTO"}, CONTACT)
    assert d.tier == "R1" and d.needs_approval and not d.needs_reason


def test_r2_owner_change_needs_reason():
    d = evaluate("update_properties", {"hubspot_owner_id": "22"}, CONTACT)
    assert d.tier == "R2" and d.needs_approval and d.needs_reason


def test_r2_lifecycle_forward():
    d = evaluate("update_properties", {"lifecyclestage": "marketingqualifiedlead"}, CONTACT)
    assert d.tier == "R2"


@pytest.mark.parametrize("action", ["delete", "archive", "merge"])
def test_r3_destructive_actions_blocked(action):
    d = evaluate(action)
    assert d.tier == "R3" and d.blocked and not d.auto_apply and not d.needs_approval


# ---- bypass attempts -----------------------------------------------------------------
def test_low_risk_field_does_not_hide_owner_change():
    """Mixing a harmless field with a sensitive one: highest tier wins."""
    d = evaluate("update_properties", {"jobtitle": "CTO", "hubspot_owner_id": "22"}, CONTACT)
    assert d.tier == "R2"


@pytest.mark.parametrize("name", ["HubSpot_Owner_ID", "LIFECYCLESTAGE"])
def test_upper_case_property_names_do_not_bypass(name):
    value = "22" if "owner" in name.lower() else "marketingqualifiedlead"
    d = evaluate("update_properties", {name: value}, CONTACT)
    assert d.tier == "R2"


def test_unknown_property_is_blocked():
    d = evaluate("update_properties", {"hs_secret_field": "x"}, CONTACT)
    assert d.blocked and "allow list" in d.explain()


def test_identity_fields_are_blocked():
    assert evaluate("update_properties", {"email": "new@example.com"}, CONTACT).blocked


def test_unknown_action_is_blocked():
    assert evaluate("send_email").blocked


def test_lifecycle_backwards_is_blocked():
    d = evaluate("update_properties", {"lifecyclestage": "subscriber"}, {"lifecyclestage": "lead"})
    assert d.blocked and "backwards" in d.explain()


@pytest.mark.parametrize(("old", "new"), [("opportunity", "customer"), ("customer", "lead")])
def test_customer_stage_change_is_blocked(old, new):
    d = evaluate("update_properties", {"lifecyclestage": new}, {"lifecyclestage": old})
    assert d.blocked and "customer stage" in d.explain()


def test_clearing_lifecycle_is_blocked():
    assert evaluate("update_properties", {"lifecyclestage": ""}, {"lifecyclestage": "lead"}).blocked


def test_unknown_lifecycle_value_is_blocked():
    assert evaluate("update_properties", {"lifecyclestage": "vip"}, CONTACT).blocked


def test_note_with_property_patch_is_fine_but_archive_with_patch_still_r3():
    assert evaluate("create_note", {"hs_note_body": "x"}).tier == "R0"
    assert evaluate("archive", {"jobtitle": "x"}).blocked


def test_too_many_properties_is_blocked():
    patch = {p: "x" for p in ["jobtitle", "company", "phone", "website", "city", "state"]}
    assert evaluate("update_properties", patch, CONTACT).blocked


def test_no_op_patch_is_rejected():
    d = evaluate("update_properties", {"jobtitle": "Engineer "}, CONTACT)
    assert d.rejected and not d.needs_approval and "no-op" in d.explain()


def test_empty_patch_is_rejected():
    assert evaluate("update_properties", {}, CONTACT).rejected


# ---- dry run / explanation -----------------------------------------------------------
def test_explain_lists_every_reason():
    d = evaluate("update_properties", {"jobtitle": "CTO", "hubspot_owner_id": "22"}, CONTACT)
    text = d.explain()
    assert text.startswith("R2: ")
    assert "'jobtitle' is R1" in text and "'hubspot_owner_id' is R2" in text
    assert d.as_json()["tier"] == "R2"


def test_policy_file_loads_and_is_valid():
    rules = load_rules()
    assert rules["actions"]["create_note"] == "R0"


# ---- property-based: no patch is ever LOWER than its riskiest field ------------------
known = st.sampled_from(["jobtitle", "company", "hubspot_owner_id", "lifecyclestage", "email"])
anyname = st.one_of(known, st.text(min_size=1, max_size=12))


@given(st.dictionaries(anyname, st.text(max_size=10), min_size=1, max_size=5))
def test_tier_is_at_least_riskiest_property(patch):
    d = evaluate("update_properties", patch, CONTACT)
    lowered = {k.lower() for k in patch}
    if lowered & {"email"} or not lowered <= {
        "jobtitle",
        "company",
        "hubspot_owner_id",
        "lifecyclestage",
    }:
        assert d.tier == "R3"
    elif lowered & {"hubspot_owner_id", "lifecyclestage"}:
        assert d.tier in ("R2", "R3")
    assert d.tier != "R0"  # a property write is never auto-applied
