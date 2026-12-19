"""P1.4: webhook ingest. Replays, out-of-order events, bad signatures, CRM hiccups."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from leadlift.api.app import create_app
from leadlift.audit import verify_chain
from leadlift.core.config import Settings
from leadlift.crm.sim import SimCRM
from leadlift.db.models import AuditLog, Lead, WebhookEvent
from leadlift.ingest.signature import v3_signature
from leadlift.ingest.webhooks import dedup_key, email_hash, process_pending

SECRET = "test-client-secret"
URL = "http://testserver/webhooks/hubspot"


@pytest.fixture
def sim():
    return SimCRM()


@pytest.fixture
def client(session_factory, sim, db_url):
    settings = Settings(_env_file=None, database_url=db_url, hubspot_app_secret=SecretStr(SECRET))
    return TestClient(create_app(settings=settings, session_factory=session_factory, crm=sim))


def post(client, events, *, secret=SECRET, ts_ms=None, body=None):
    body = body if body is not None else json.dumps(events).encode()
    ts = str(ts_ms if ts_ms is not None else int(time.time() * 1000))
    headers = {
        "Content-Type": "application/json",
        "X-HubSpot-Signature-v3": v3_signature(secret, "POST", URL, body, ts),
        "X-HubSpot-Request-Timestamp": ts,
    }
    return client.post("/webhooks/hubspot", content=body, headers=headers)


def creation(contact_id, occurred_at=1797515116628, event_id=1):
    return {
        "eventId": event_id,
        "subscriptionId": 8945770,
        "occurredAt": occurred_at,
        "subscriptionType": "object.creation",
        "attemptNumber": 0,
        "objectId": int(contact_id),
        "objectTypeId": "0-1",
        "changeFlag": "CREATED",
    }


def change(contact_id, prop, value, occurred_at, event_id=2):
    return {
        "eventId": event_id,
        "subscriptionId": 8945769,
        "occurredAt": occurred_at,
        "subscriptionType": "object.propertyChange",
        "attemptNumber": 0,
        "objectId": int(contact_id),
        "objectTypeId": "0-1",
        "propertyName": prop,
        "propertyValue": value,
    }


def count(session, model):
    return session.execute(select(func.count()).select_from(model)).scalar()


def test_replay_same_payload_10_times_gives_one_row_and_one_lead(client, sim, session):
    contact = sim.upsert_contact("ada@example.com", {"firstname": "Ada"})
    payload = [creation(contact.id)]
    results = [post(client, payload) for _ in range(10)]
    assert all(r.status_code == 200 for r in results)
    assert [r.json()["new"] for r in results] == [1] + [0] * 9
    assert count(session, WebhookEvent) == 1
    assert count(session, Lead) == 1
    lead = session.execute(select(Lead)).scalar_one()
    assert lead.email_hash == email_hash("ADA@example.com ")
    assert lead.hubspot_contact_id == contact.id
    assert count(session, AuditLog) == 1 and verify_chain(session).ok


def test_redelivery_with_new_event_id_is_still_a_duplicate(client, sim, session):
    """eventId is not guaranteed unique, and a retry may differ only in attemptNumber."""
    contact = sim.upsert_contact("bo@example.com", {})
    first = creation(contact.id, event_id=111)
    retry = {**first, "eventId": 222, "attemptNumber": 1}
    assert dedup_key(first) == dedup_key(retry)
    post(client, [first])
    assert post(client, [retry]).json()["new"] == 0
    assert count(session, WebhookEvent) == 1


def test_out_of_order_events_give_one_lead_with_earliest_time(client, sim, session):
    contact = sim.upsert_contact("cy@example.com", {})
    t_create, t_change = 1797515116000, 1797515999000
    post(client, [change(contact.id, "jobtitle", "CTO", t_change)])  # arrives first
    post(client, [creation(contact.id, t_create)])  # arrives second, happened first
    assert count(session, Lead) == 1
    lead = session.execute(select(Lead)).scalar_one()
    assert int(lead.received_at.timestamp() * 1000) == t_create
    statuses = session.execute(select(WebhookEvent.process_status)).scalars().all()
    assert sorted(statuses) == ["lead_created", "lead_updated"]
    assert count(session, AuditLog) == 1


def test_one_request_with_several_events(client, sim, session):
    a = sim.upsert_contact("a@example.com", {})
    b = sim.upsert_contact("b@example.com", {})
    resp = post(client, [creation(a.id), creation(b.id), creation(a.id)])  # last one repeats
    assert resp.json() == {"received": 3, "new": 2}
    assert count(session, Lead) == 2


@pytest.mark.parametrize("kind", ["wrong_secret", "old_timestamp", "tampered_body", "no_headers"])
def test_invalid_signature_gives_401_and_stores_nothing(client, sim, session, kind):
    contact = sim.upsert_contact("d@example.com", {})
    events = [creation(contact.id)]
    if kind == "wrong_secret":
        resp = post(client, events, secret="not-the-secret")
    elif kind == "old_timestamp":
        resp = post(client, events, ts_ms=int(time.time() * 1000) - 6 * 60 * 1000)
    elif kind == "tampered_body":
        good = json.dumps(events).encode()
        ts = str(int(time.time() * 1000))
        sig = v3_signature(SECRET, "POST", URL, good, ts)
        resp = client.post(
            "/webhooks/hubspot",
            content=good.replace(b"8945770", b"8945771"),
            headers={"X-HubSpot-Signature-v3": sig, "X-HubSpot-Request-Timestamp": ts},
        )
    else:
        resp = client.post("/webhooks/hubspot", json=events)
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid signature"}
    assert count(session, WebhookEvent) == 0


@pytest.mark.parametrize("body", [b"not json", b'{"objectId": 1}', b'[{"objectId": 1}]'])
def test_malformed_body_gives_400(client, session, body):
    assert post(client, None, body=body).status_code == 400
    assert count(session, WebhookEvent) == 0


def test_contact_without_email_is_recorded_but_no_lead(client, sim, session):
    sim._objects["contacts"]["555"] = {"firstname": "NoEmail"}
    post(client, [creation(555)])
    assert count(session, Lead) == 0
    assert session.execute(select(WebhookEvent.process_status)).scalar() == "no_email"


def test_non_contact_event_is_ignored(client, session):
    ev = {**creation(1), "objectTypeId": "0-3"}  # a deal
    post(client, [ev])
    assert session.execute(select(WebhookEvent.process_status)).scalar() == "ignored_object_type"


def test_crm_rate_limit_leaves_event_pending_then_retry_works(
    client, sim, session, session_factory
):
    contact = sim.upsert_contact("e@example.com", {})
    sim.inject("429")
    post(client, [creation(contact.id)])
    ev = session.execute(select(WebhookEvent)).scalar_one()
    assert ev.processed_at is None and count(session, Lead) == 0
    stats = process_pending(session_factory, sim)  # e.g. the next background run
    assert stats.leads_created == 1
    session.expire_all()
    assert count(session, Lead) == 1


def test_signed_uri_uses_public_base_url(session_factory, sim, db_url, session):
    """Behind ngrok, HubSpot signs the public URL, not http://testserver."""
    public = "https://example.ngrok-free.dev"
    settings = Settings(
        _env_file=None,
        database_url=db_url,
        hubspot_app_secret=SecretStr(SECRET),
        public_base_url=public,
    )
    c = TestClient(create_app(settings=settings, session_factory=session_factory, crm=sim))
    contact = sim.upsert_contact("f@example.com", {})
    body = json.dumps([creation(contact.id)]).encode()
    ts = str(int(time.time() * 1000))
    sig = v3_signature(SECRET, "POST", public + "/webhooks/hubspot", body, ts)
    resp = c.post(
        "/webhooks/hubspot",
        content=body,
        headers={"X-HubSpot-Signature-v3": sig, "X-HubSpot-Request-Timestamp": ts},
    )
    assert resp.status_code == 200
