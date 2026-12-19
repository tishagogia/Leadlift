"""P1.5: the audit hash chain detects tampering."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import text

from leadlift.audit import append_audit, verify_chain
from leadlift.audit.chain import GENESIS, canonical_json, compute_hash, row_content

T0 = datetime(2026, 12, 19, 12, 0, 0, 123456, tzinfo=UTC)


def _add(session, i, payload=None):
    row = append_audit(
        session,
        actor_type="system",
        actor_id="test",
        event_type="lead.created",
        entity="lead",
        entity_id=str(i),
        payload=payload if payload is not None else {"n": i},
        now=T0,
    )
    session.commit()
    return row


def _bypass_trigger(session, sql):
    """What an attacker with owner rights could do: switch the guard off, edit, switch it on."""
    session.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_append_only"))
    session.execute(text(sql))
    session.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_append_only"))
    session.commit()
    session.expire_all()


def test_canonical_json_ignores_key_order():
    assert canonical_json({"b": 1, "a": [1, "é"]}) == canonical_json({"a": [1, "é"], "b": 1})
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_first_row_links_to_genesis_and_rows_link_to_each_other(session):
    r1, r2 = _add(session, 1), _add(session, 2)
    assert r1.prev_hash == GENESIS
    assert r2.prev_hash == r1.hash
    content = row_content(T0, "system", "test", "lead.created", "lead", "1", {"n": 1})
    assert r1.hash == compute_hash(GENESIS, content)


def test_empty_and_intact_chain_verify(session):
    assert verify_chain(session).ok
    for i in range(5):
        _add(session, i, {"n": i, "nested": {"z": 1, "a": [1.5, None, "é"]}})
    result = verify_chain(session)
    assert result.ok and result.checked == 5


def test_edited_payload_is_detected(session):
    rows = [_add(session, i) for i in range(3)]
    _bypass_trigger(
        session, f"UPDATE audit_log SET payload = '{{\"n\": 99}}' WHERE id = {rows[1].id}"
    )
    result = verify_chain(session)
    assert not result.ok
    assert result.first_bad_id == rows[1].id
    assert "content" in result.reason


def test_edit_with_recomputed_hash_breaks_the_next_link(session):
    rows = [_add(session, i) for i in range(3)]
    fake = compute_hash(
        rows[0].hash, row_content(T0, "system", "test", "lead.created", "lead", "1", {"n": 99})
    )
    _bypass_trigger(
        session,
        f"UPDATE audit_log SET payload = '{{\"n\": 99}}', hash = '{fake}' WHERE id = {rows[1].id}",
    )
    result = verify_chain(session)
    assert not result.ok and result.first_bad_id == rows[2].id
    assert "prev_hash" in result.reason


def test_deleted_middle_row_is_detected(session):
    rows = [_add(session, i) for i in range(3)]
    _bypass_trigger(session, f"DELETE FROM audit_log WHERE id = {rows[1].id}")
    result = verify_chain(session)
    assert not result.ok and result.first_bad_id == rows[2].id


def test_trigger_still_on_after_bypass(session):
    """Sanity: the test helper re-enables the guard."""
    import pytest
    from sqlalchemy.exc import DBAPIError

    _add(session, 1)
    _bypass_trigger(session, "SELECT 1")
    with pytest.raises(DBAPIError, match="append-only"):
        session.execute(text("DELETE FROM audit_log"))
    session.rollback()
