"""Offline tests for the receiver and the analysis script (no network, fake secret)."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from analyse import analyse, load
from signature import v3_signature

SECRET = "test-secret-not-real"
BASE = "https://example-tunnel.ngrok-free.dev"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HUBSPOT_APP_SECRET", SECRET)
    monkeypatch.setenv("PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("LEADLIFT_WEBHOOK_LOG_DIR", str(tmp_path))
    import app as app_module
    return TestClient(app_module.app), tmp_path


def post_signed(c, body: bytes, secret: str = SECRET):
    ts = str(int(time.time() * 1000))
    sig = v3_signature(secret, "POST", BASE + "/webhooks/hubspot", body, ts)
    return c.post("/webhooks/hubspot", content=body, headers={
        "Content-Type": "application/json",
        "X-HubSpot-Signature-v3": sig,
        "X-HubSpot-Request-Timestamp": ts,
    })


def test_valid_v3_request_is_logged_as_ok(client):
    c, d = client
    body = json.dumps([{"eventId": 1, "subscriptionType": "object.creation", "objectId": 5}]).encode()
    resp = post_signed(c, body)
    assert resp.status_code == 200
    rec = load(d / "webhooks.jsonl")[0]
    assert rec["signature_version"] == "v3" and rec["signature_ok"] is True
    assert rec["body"][0]["eventId"] == 1


def test_bad_signature_still_gets_200_but_is_logged_as_failed(client):
    c, d = client
    resp = post_signed(c, b"[]", secret="wrong-secret")
    assert resp.status_code == 200
    rec = load(d / "webhooks.jsonl")[0]
    assert rec["signature_ok"] is False


def test_secret_never_written_to_log(client):
    c, d = client
    post_signed(c, b"[]")
    assert SECRET not in (d / "webhooks.jsonl").read_text(encoding="utf-8")


def test_analyse_counts_events_and_finds_duplicate_event_ids():
    reqs = [
        {"received_ms": 1, "signature_version": "v3", "signature_ok": True, "signature_reason": "v3 ok",
         "body": [{"eventId": 10, "subscriptionType": "object.creation", "objectId": 1},
                  {"eventId": 11, "subscriptionType": "object.propertyChange", "objectId": 1}]},
        {"received_ms": 2, "signature_version": "v3", "signature_ok": True, "signature_reason": "v3 ok",
         "body": [{"eventId": 10, "subscriptionType": "object.creation", "objectId": 1}]},
    ]
    out = analyse(reqs)
    assert out["requests"] == 2 and out["events"] == 3
    assert out["events_per_request"] == [2, 1]
    assert out["duplicate_event_ids"] == [10]
    assert out["subscription_types"] == {"object.creation": 2, "object.propertyChange": 1}
