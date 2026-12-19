"""The live demo script tidies an unfinished earlier run (no HubSpot: SimCRM)."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

from leadlift.crm.sim import SimCRM
from leadlift.db.models import Lead, Proposal
from leadlift.governance.proposals import create_proposal

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "live_demo.py"


def _load():
    spec = importlib.util.spec_from_file_location("live_demo", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_unfinished_demo_is_closed_and_contact_archived(session_factory):
    demo = _load()
    crm = SimCRM()
    cid = crm.upsert_contact("demo@example.com", {"jobtitle": "Engineer"}).id
    with session_factory.begin() as s:
        lead = Lead(
            email_hash="f" * 64,
            source="demo",
            received_at=datetime.now(UTC),
            hubspot_contact_id=cid,
        )
        s.add(lead)
        s.flush()
        pid = create_proposal(
            s,
            lead_id=lead.id,
            action_type="update_properties",
            target_object="contacts",
            target_id=cid,
            patch={"jobtitle": "CTO"},
            before_image={"jobtitle": "Engineer"},
        ).id
    demo.tidy_unfinished_runs(session_factory, crm)
    with session_factory() as s:
        assert s.get(Proposal, pid).status == "rejected"
    assert cid not in crm._objects["contacts"]
    demo.tidy_unfinished_runs(session_factory, crm)  # second run: nothing left, no error
