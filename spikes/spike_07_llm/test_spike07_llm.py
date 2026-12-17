"""Offline tests for spike 7 (no network, fake keys)."""

import json

import httpx
import pytest
from pydantic import ValidationError

from leads import LEADS
from providers import GeminiProvider, GroqProvider, LLMResult, OllamaProvider
from run import build_prompt, classify, run_call, summarise
from schema import FollowUpProposal, json_schema

FAKE_KEY = "fake-key-not-real"
GOOD = {"action_type": "create_task", "subject": "Call Ada about integration",
        "body": "Book a 20 minute call to discuss HubSpot integration timelines.",
        "reason": "She asked about integration timelines on the demo form.",
        "confidence": 0.8, "property_name": None, "property_value": None}


# ---- schema ---------------------------------------------------------------

def test_schema_accepts_good_task():
    assert FollowUpProposal.model_validate(GOOD).action_type == "create_task"


def test_schema_accepts_property_update():
    data = {**GOOD, "action_type": "update_property",
            "property_name": "lifecyclestage", "property_value": "marketingqualifiedlead"}
    assert FollowUpProposal.model_validate(data).property_name == "lifecyclestage"


@pytest.mark.parametrize("change", [
    {"action_type": "delete_contact"},                       # not an allowed action
    {"confidence": 1.5},                                     # out of range
    {"subject": "x" * 200},                                  # too long
    {"extra_field": "nope"},                                 # extra keys forbidden
    {"action_type": "update_property"},                      # missing property fields
    {"property_name": "jobtitle", "property_value": "CTO"},  # property on a task
    {"action_type": "update_property", "property_name": "hs_lead_status",
     "property_value": "OPEN"},                              # property not allowed
])
def test_schema_rejects_bad(change):
    with pytest.raises(ValidationError):
        FollowUpProposal.model_validate({**GOOD, **change})


def test_json_schema_has_enum_and_forbids_extra():
    s = json_schema()
    assert s["additionalProperties"] is False
    assert set(s["properties"]["action_type"]["enum"]) == {
        "create_task", "create_note", "update_property"}


def test_leads_are_synthetic():
    assert len(LEADS) == 5
    assert all(lead["email"].endswith("@example.com") for lead in LEADS)


# ---- providers (fake network) --------------------------------------------

def fake_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_gemini_request_and_parse():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"steps": [
            {"type": "thought", "signature": "x"},
            {"type": "model_output", "content": [{"type": "text", "text": json.dumps(GOOD)}]},
        ]})

    p = GeminiProvider(FAKE_KEY, client=fake_client(handler))
    r = p.generate_json("hi", json_schema())
    assert seen["url"].endswith("/v1beta/interactions")
    assert seen["headers"]["x-goog-api-key"] == FAKE_KEY
    assert seen["body"]["response_format"]["mime_type"] == "application/json"
    assert seen["body"]["model"] == "gemini-3.5-flash-lite"
    assert r.status == 200 and json.loads(r.text) == GOOD


def test_gemini_busy_keeps_retry_after_and_hides_key():
    def handler(request):
        return httpx.Response(503, headers={"retry-after": "30"},
                              json={"error": {"message": "high demand", "code": "service_unavailable"}})

    r = GeminiProvider(FAKE_KEY, client=fake_client(handler)).generate_json("hi", {})
    assert (r.status, r.retry_after_s, r.text) == (503, 30.0, None)
    assert "high demand" in r.error and FAKE_KEY not in r.error


def test_network_error_is_recorded_not_raised():
    def handler(request):
        raise httpx.ConnectError("boom")

    r = GeminiProvider(FAKE_KEY, client=fake_client(handler)).generate_json("hi", {})
    assert r.status is None and r.error.startswith("network error")


def test_groq_request_and_parse():
    def handler(request):
        body = json.loads(request.content)
        assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
        assert body["response_format"]["type"] == "json_schema"
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(GOOD)}}]})

    r = GroqProvider(FAKE_KEY, "some-model", client=fake_client(handler)).generate_json("hi", {})
    assert json.loads(r.text) == GOOD


def test_ollama_request_and_parse():
    def handler(request):
        body = json.loads(request.content)
        assert str(request.url) == "http://localhost:11434/api/chat"
        assert body["format"] == {"type": "object"} and body["stream"] is False
        return httpx.Response(200, json={"message": {"content": json.dumps(GOOD)}})

    r = OllamaProvider("tiny", client=fake_client(handler)).generate_json("hi", {"type": "object"})
    assert json.loads(r.text) == GOOD


# ---- runner ----------------------------------------------------------------

def result(status=200, text=None, retry=None):
    return LLMResult("fake", "m", status, 1.0, text, None if status == 200 else "err", retry)


@pytest.mark.parametrize("res,outcome", [
    (result(text=json.dumps(GOOD)), "valid"),
    (result(text="not json"), "invalid_json"),
    (result(text=json.dumps({**GOOD, "confidence": 7})), "schema_error"),
    (result(status=429), "http_error"),
])
def test_classify(res, outcome):
    assert classify(res)[0] == outcome


class ScriptedProvider:
    name, model = "fake", "m"

    def __init__(self, results):
        self.results = list(results)

    def generate_json(self, prompt, schema):
        return self.results.pop(0)


def test_run_call_retries_once_after_busy_and_waits_capped():
    waits = []
    p = ScriptedProvider([result(503, retry=999), result(text=json.dumps(GOOD))])
    call = run_call(p, LEADS[0], {}, sleep=waits.append)
    assert call["final"] == "valid" and len(call["attempts"]) == 2 and waits == [60.0]


def test_run_call_does_not_retry_bad_json():
    p = ScriptedProvider([result(text="nope")])
    assert len(run_call(p, LEADS[0], {}, sleep=lambda s: None)["attempts"]) == 1


def test_summarise_counts():
    good = {"lead_id": "a", "final": "valid", "attempts": [
        {"status": 200, "latency_s": 2.0, "outcome": "valid", "retry_after_s": None, "error": None}]}
    busy_then_good = {"lead_id": "b", "final": "valid", "attempts": [
        {"status": 503, "latency_s": 0.5, "outcome": "http_error", "retry_after_s": 30, "error": "busy"},
        {"status": 200, "latency_s": 4.0, "outcome": "valid", "retry_after_s": None, "error": None}]}
    bad = {"lead_id": "c", "final": "schema_error", "attempts": [
        {"status": 200, "latency_s": 3.0, "outcome": "schema_error", "retry_after_s": None, "error": None}]}
    s = summarise([good] * 18 + [busy_then_good, bad])
    assert (s["calls"], s["valid"], s["schema_error"], s["first_try_valid"]) == (20, 19, 1, 18)
    assert s["pass_19_of_20"] is True
    assert len(s["busy_or_rate_limited"]) == 1
    assert s["latency_s_max"] == 4.0  # busy answers are not counted as latency


def test_prompt_contains_lead_and_rules():
    p = build_prompt(LEADS[0])
    assert "ada.testwell@example.com" in p
    assert "do not invent facts" in p
