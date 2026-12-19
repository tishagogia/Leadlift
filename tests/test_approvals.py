"""P2.3: approvals are bound to the diff, expire after 24 h, and follow the policy."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, update

from leadlift.api.app import create_app
from leadlift.audit import verify_chain
from leadlift.core.config import Settings
from leadlift.crm.sim import SimCRM
from leadlift.db.models import Approval, AuditLog, Lead, Proposal
from leadlift.governance.proposals import (
    approval_still_valid,
    create_proposal,
    expire_due,
)

BEFORE = {"jobtitle": "Engineer", "lifecyclestage": "lead", "hubspot_owner_id": "11"}


@pytest.fixture
def lead(session):
    lead = Lead(email_hash="c" * 64, source="test", received_at=datetime.now(UTC))
    session.add(lead)
    session.commit()
    return lead


@pytest.fixture
def make(session, lead):
    def _make(action="update_properties", patch=None, before=BEFORE, **kw):
        p = create_proposal(
            session,
            lead_id=lead.id,
            action_type=action,
            target_object="contacts",
            target_id="101",
            patch={"jobtitle": "CTO"} if patch is None else patch,
            before_image=before,
            evidence=["LinkedIn title changed (fixture)"],
            **kw,
        )
        session.commit()
        return p

    return _make


@pytest.fixture
def client(session_factory, db_url):
    settings = Settings(_env_file=None, database_url=db_url, hubspot_app_secret=SecretStr("x"))
    return TestClient(create_app(settings=settings, session_factory=session_factory, crm=SimCRM()))


def approve(client, p, actor="tisha", reason=None, diff_hash=None, kind="approve"):
    return client.post(
        f"/proposals/{p.id}/{kind}",
        json={"actor": actor, "diff_hash": diff_hash or p.diff_hash, "reason": reason},
    )


# ---- policy outcome at creation ------------------------------------------------------
def test_r1_waits_for_a_human(make):
    p = make()
    assert p.risk_tier == "R1" and p.status == "proposed"


def test_r0_is_auto_approved_and_audited(make, session):
    p = make(action="create_note", patch={"hs_note_body": "hi"}, before=None)
    assert p.status == "approved"
    a = session.execute(select(Approval)).scalar_one()
    assert a.actor == "policy.yaml@v1" and a.diff_hash == p.diff_hash
    events = session.execute(select(AuditLog.event_type).order_by(AuditLog.id)).scalars().all()
    assert events == ["proposal.created", "proposal.approved"]


@pytest.mark.parametrize(
    ("action", "patch"),
    [
        ("archive", {}),
        ("update_properties", {"email": "x@example.com"}),
        ("update_properties", {"jobtitle": "Engineer"}),
    ],  # last one is a no-op
)
def test_blocked_and_no_op_are_auto_rejected(make, action, patch):
    assert make(action=action, patch=patch).status == "rejected"


# ---- the API -------------------------------------------------------------------------
def test_list_shows_before_after_reasons_and_evidence(client, make):
    p = make()
    make(action="create_note", patch={"hs_note_body": "x"}, before=None)  # auto-approved
    data = client.get("/proposals").json()
    assert [d["id"] for d in data] == [str(p.id)]
    assert data[0]["changes"] == [{"property": "jobtitle", "before": "Engineer", "after": "CTO"}]
    assert "'jobtitle' is R1" in data[0]["reasons"]
    assert data[0]["evidence"] == ["LinkedIn title changed (fixture)"]


def test_approve_happy_path(client, make, session):
    p = make()
    r = approve(client, p)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    session.expire_all()
    assert approval_still_valid(session, session.get(Proposal, p.id))
    assert verify_chain(session).ok


def test_stale_diff_is_refused(client, make, session):
    """The approver reviewed an older version of the change: refuse."""
    p = make()
    r = approve(client, p, diff_hash="0" * 64)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "stale_diff"
    session.expire_all()
    assert session.get(Proposal, p.id).status == "proposed"
    assert session.execute(select(Approval)).first() is None


def test_changing_the_diff_after_approval_voids_it(client, make, session):
    """Someone edits the patch in the database after approval: the executor must not trust it."""
    p = make()
    approve(client, p)
    session.execute(update(Proposal).where(Proposal.id == p.id).values(patch={"jobtitle": "CEO"}))
    session.commit()
    session.expire_all()
    assert not approval_still_valid(session, session.get(Proposal, p.id))


def test_r2_needs_a_reason(client, make):
    p = make(patch={"hubspot_owner_id": "22"})
    assert p.risk_tier == "R2"
    r = approve(client, p)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "reason_required"
    assert approve(client, p, reason="Territory moved to Sam").status_code == 200


def test_reject_needs_a_reason(client, make):
    p = make()
    r = approve(client, p, kind="reject")
    assert r.status_code == 422
    r = approve(client, p, kind="reject", reason="Wrong person")
    assert r.status_code == 200 and r.json()["status"] == "rejected"


def test_cannot_decide_twice(client, make):
    p = make()
    approve(client, p)
    r = approve(client, p, kind="reject", reason="changed my mind")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_pending"


def test_blank_actor_is_refused(client, make):
    p = make()
    assert approve(client, p, actor="   ").status_code == 422


def test_unknown_proposal_is_404(client):
    import uuid

    r = client.post(
        f"/proposals/{uuid.uuid4()}/approve", json={"actor": "t", "diff_hash": "a" * 64}
    )
    assert r.status_code == 404


# ---- expiry --------------------------------------------------------------------------
def test_expired_proposal_cannot_be_approved(client, make, session):
    p = make(now=datetime.now(UTC) - timedelta(hours=25))
    r = approve(client, p)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "expired"
    session.expire_all()
    assert session.get(Proposal, p.id).status == "expired"  # the expiry itself was saved


def test_expire_due_handles_proposed_and_approved(make, session):
    old = datetime.now(UTC) - timedelta(hours=25)
    a = make(now=old)
    b = make(action="create_task", patch={}, before=None, now=old)  # auto-approved, never run
    c = make()  # fresh
    assert expire_due(session) == 2
    session.commit()
    session.expire_all()
    assert [session.get(Proposal, x.id).status for x in (a, b, c)] == [
        "expired",
        "expired",
        "proposed",
    ]


def test_list_hides_expired(client, make):
    make(now=datetime.now(UTC) - timedelta(hours=25))
    assert client.get("/proposals").json() == []


# ---- the page ------------------------------------------------------------------------
def test_page_is_served_and_never_uses_inner_html(client):
    r = client.get("/ui/approvals")
    assert r.status_code == 200 and "Leadlift approvals" in r.text
    assert ".innerHTML" not in r.text and "insertAdjacentHTML" not in r.text  # XSS guard


def test_home_opens_the_approval_page(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/ui/approvals"
    assert "setInterval" in client.get("/ui/approvals").text  # page refreshes itself
