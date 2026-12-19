"""P2.1: the proposal state machine.

Property-based tests (Hypothesis): instead of a few hand-picked cases, Hypothesis generates
many random sequences of attempted moves and checks the rules hold for every one of them.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from leadlift.audit import verify_chain
from leadlift.db.models import PROPOSAL_STATUSES, AuditLog, Lead, Proposal
from leadlift.governance.states import (
    ALLOWED,
    TERMINAL,
    ConcurrentTransition,
    IllegalTransition,
    can_transition,
    check,
    transition,
)

statuses = st.sampled_from(PROPOSAL_STATUSES)

# The happy path and the spec's side exits, written out by hand as a second opinion.
EXPECTED_EDGES = {
    ("proposed", "approved"),
    ("proposed", "rejected"),
    ("proposed", "expired"),
    ("approved", "executing"),
    ("approved", "expired"),
    ("executing", "applied"),
    ("executing", "conflict"),
    ("executing", "failed"),
    ("applied", "rolled_back"),
}


def test_table_matches_spec_exactly():
    edges = {(a, b) for a, nxt in ALLOWED.items() for b in nxt}
    assert edges == EXPECTED_EDGES


def test_terminal_states():
    assert TERMINAL == {"rolled_back", "rejected", "expired", "conflict", "failed"}


@given(statuses, statuses)
def test_check_agrees_with_table(a, b):
    if (a, b) in EXPECTED_EDGES:
        check(a, b)
    else:
        with pytest.raises(IllegalTransition):
            check(a, b)


@given(st.lists(statuses, max_size=30))
@settings(max_examples=500)
def test_random_walks_never_take_an_illegal_step(attempts):
    """Try a random list of moves from 'proposed'; apply only those check() allows.
    Whatever happens, the path is legal, nothing leaves a terminal state, and
    rolled_back is only reachable through applied."""
    state, path = "proposed", ["proposed"]
    for target in attempts:
        try:
            check(state, target)
        except IllegalTransition:
            continue
        state = target
        path.append(state)
    for a, b in zip(path, path[1:], strict=False):
        assert (a, b) in EXPECTED_EDGES
    for s in path[:-1]:
        assert s not in TERMINAL, f"left terminal state {s}"
    if "rolled_back" in path:
        assert path[path.index("rolled_back") - 1] == "applied"
    if "applied" in path:
        assert "approved" in path and "executing" in path  # never applied without approval


@given(statuses)
def test_nothing_skips_approval(s):
    assert not can_transition("proposed", "executing")
    assert not can_transition("proposed", "applied")
    assert not can_transition(s, "proposed")  # no way back to the start


def test_unknown_status_is_illegal():
    with pytest.raises(IllegalTransition, match="unknown"):
        check("proposed", "done")


# ---- database behaviour --------------------------------------------------------------
@pytest.fixture
def proposal(session):
    lead = Lead(email_hash="b" * 64, source="test", received_at=datetime.now(UTC))
    session.add(lead)
    session.flush()
    p = Proposal(
        lead_id=lead.id,
        action_type="update_properties",
        target_object="contacts",
        target_id="1",
        patch={"jobtitle": "CTO"},
        diff_hash="d" * 64,
        risk_tier="R1",
        idempotency_key="i" * 64,
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    session.add(p)
    session.commit()
    return p


def test_full_happy_path_writes_one_audit_row_per_step(session, proposal):
    for new in ("approved", "executing", "applied", "rolled_back"):
        transition(session, proposal, new, actor_type="human", actor_id="tisha")
        session.commit()
    session.expire_all()
    assert session.get(Proposal, proposal.id).status == "rolled_back"
    events = session.execute(select(AuditLog.event_type).order_by(AuditLog.id)).scalars().all()
    assert events == [
        "proposal.approved",
        "proposal.executing",
        "proposal.applied",
        "proposal.rolled_back",
    ]
    assert verify_chain(session).ok


def test_illegal_move_changes_nothing_and_logs_nothing(session, proposal):
    with pytest.raises(IllegalTransition):
        transition(session, proposal, "applied", actor_type="system", actor_id="x")
    session.rollback()
    session.expire_all()
    assert session.get(Proposal, proposal.id).status == "proposed"
    assert session.execute(select(AuditLog)).first() is None


def test_reason_is_recorded(session, proposal):
    transition(session, proposal, "rejected", actor_type="human", actor_id="t", reason="wrong co")
    session.commit()
    row = session.execute(select(AuditLog)).scalar_one()
    assert row.payload == {
        "from": "proposed",
        "to": "rejected",
        "diff_hash": "d" * 64,
        "reason": "wrong co",
    }


def test_two_workers_cannot_both_move_the_same_proposal(session_factory, proposal):
    """Both load it as 'proposed'; the first approve wins, the second gets ConcurrentTransition."""
    with session_factory() as s1, session_factory() as s2:
        p1, p2 = s1.get(Proposal, proposal.id), s2.get(Proposal, proposal.id)
        transition(s1, p1, "approved", actor_type="human", actor_id="a")
        s1.commit()
        with pytest.raises(ConcurrentTransition):
            transition(s2, p2, "rejected", actor_type="human", actor_id="b")
        s2.rollback()
    with session_factory() as s:
        assert s.get(Proposal, proposal.id).status == "approved"
