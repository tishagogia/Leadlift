"""Failure handling: SimCRM fault injection, and HubSpotAdapter retries/throttle against a fake
HTTP server (httpx.MockTransport), so no network and no token are needed."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from leadlift.crm import RateLimited, ServerError, TaskInput, UnknownOutcome
from leadlift.crm.hubspot import HubSpotAdapter, Throttle
from leadlift.crm.sim import SimCRM

NOW = datetime(2026, 12, 19, tzinfo=UTC)


def _task(contact_id="1"):
    return TaskInput(
        contact_id=contact_id, subject="s", body="b", marker="[leadlift:p1]", timestamp=NOW
    )


# ---- SimCRM faults -------------------------------------------------------------------
def test_sim_429_writes_nothing():
    sim = SimCRM()
    sim.inject("429")
    with pytest.raises(RateLimited):
        sim.upsert_contact("a@example.com", {})
    assert sim.upsert_contact("a@example.com", {}).created is True  # first one did not land


def test_sim_500_on_create_is_unknown_outcome():
    sim = SimCRM()
    contact = sim.upsert_contact("a@example.com", {})
    sim.inject("500")
    with pytest.raises(UnknownOutcome):
        sim.create_task(_task(contact.id))


def test_sim_500_after_apply_really_created_the_task():
    """The dangerous case from ADR 0003: the write happened, the answer was lost."""
    sim = SimCRM()
    contact = sim.upsert_contact("a@example.com", {})
    sim.inject("500_after_apply")
    with pytest.raises(UnknownOutcome):
        sim.create_task(_task(contact.id))
    assert len(sim._objects["tasks"]) == 1


def test_sim_500_on_update_is_server_error():
    sim = SimCRM()
    contact = sim.upsert_contact("a@example.com", {})
    sim.inject("500")
    with pytest.raises(ServerError):
        sim.update_properties("contacts", contact.id, {"jobtitle": "x"})


def test_sim_latency_sleeps():
    slept = []
    sim = SimCRM(latency_s=0.25, sleep=slept.append)
    sim.upsert_contact("a@example.com", {})
    assert slept == [0.25]


def test_task_marker_is_added_to_body():
    t = TaskInput(contact_id="1", subject="s", body="Call", marker="[leadlift:abc]", timestamp=NOW)
    assert t.body.endswith("[leadlift:abc]")


def test_bad_marker_is_rejected():
    with pytest.raises(ValueError):
        TaskInput(contact_id="1", subject="s", body="b", marker="leadlift:abc", timestamp=NOW)


# ---- HubSpotAdapter against a scripted fake server -----------------------------------
def _adapter(responses, slept=None):
    """responses: list of (status, json, headers) or an Exception, served in order."""
    calls = []

    def handler(request: httpx.Request):
        calls.append(request)
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        status, body, headers = item
        return httpx.Response(status, json=body, headers=headers)

    slept = slept if slept is not None else []
    a = HubSpotAdapter(
        "fake-token",
        transport=httpx.MockTransport(handler),
        sleep=slept.append,
        throttle=Throttle(max_requests=1000, sleep=slept.append),
    )
    return a, calls, slept


OK_CONTACT = (200, {"id": "7", "properties": {"email": "a@example.com"}}, {})


def test_get_retries_429_using_retry_after():
    a, calls, slept = _adapter([(429, {}, {"Retry-After": "2"}), OK_CONTACT])
    rec = a.get_record("contacts", "7", ["email"])
    assert rec.properties["email"] == "a@example.com"
    assert len(calls) == 2 and slept == [2.0]
    assert calls[0].headers["Authorization"] == "Bearer fake-token"


def test_get_retries_5xx_with_backoff_then_gives_up():
    a, calls, slept = _adapter([(503, {}, {})] * 4)
    with pytest.raises(ServerError):
        a.get_record("contacts", "7", ["email"])
    assert len(calls) == 4 and slept == [0.5, 1.0, 2.0]


def test_429_exhausted_raises_rate_limited():
    a, _, _ = _adapter([(429, {}, {})] * 4)
    with pytest.raises(RateLimited):
        a.get_record("contacts", "7", ["email"])


def test_create_task_5xx_is_not_retried():
    a, calls, _ = _adapter([(502, {}, {}), (201, {"id": "9"}, {})])
    with pytest.raises(UnknownOutcome):
        a.create_task(_task())
    assert len(calls) == 1  # never a blind second create


def test_create_task_network_error_is_unknown_outcome():
    a, calls, _ = _adapter([httpx.ReadTimeout("slow")])
    with pytest.raises(UnknownOutcome):
        a.create_task(_task())
    assert len(calls) == 1


def test_create_task_429_is_retried():
    a, calls, _ = _adapter([(429, {}, {"Retry-After": "1"}), (201, {"id": "9"}, {})])
    assert a.create_task(_task()).id == "9"
    assert len(calls) == 2


def test_create_task_sends_verified_shape():
    a, calls, _ = _adapter([(201, {"id": "9"}, {})])
    a.create_task(_task("55"))
    import json

    body = json.loads(calls[0].content)
    assert body["properties"]["hs_task_status"] == "NOT_STARTED"
    assert body["associations"][0]["to"] == {"id": "55"}
    assert body["associations"][0]["types"][0]["associationTypeId"] == 204


def test_error_messages_never_contain_token():
    a, _, _ = _adapter([(400, {"message": "bad"}, {})])
    with pytest.raises(Exception) as exc:
        a.get_record("contacts", "7", ["email"])
    assert "fake-token" not in str(exc.value)


def test_throttle_blocks_when_window_full():
    t_now = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        t_now[0] += s

    th = Throttle(max_requests=3, window_s=10, clock=lambda: t_now[0], sleep=sleep)
    for _ in range(3):
        th.wait()
    t_now[0] = 4.0
    th.wait()  # 4th request inside the same 10 s window must wait until t=10
    assert slept == [6.0]
