"""Offline tests for the spike helper (no network, no real token)."""

import httpx

from _hubspot import redact, show

FAKE = "pat-na1-fake-token-1234"


def test_redact_removes_every_copy_of_the_secret():
    text = f"token={FAKE} again {FAKE}"
    out = redact(text, [FAKE])
    assert FAKE not in out
    assert out.count("<REDACTED>") == 2


def test_redact_ignores_empty_secret():
    assert redact("hello", [""]) == "hello"


def test_show_never_prints_the_token(capsys):
    req = httpx.Request("GET", "https://api.hubapi.com/x", headers={"Authorization": f"Bearer {FAKE}"})
    resp = httpx.Response(401, json={"message": f"bad token {FAKE}"}, request=req)
    body = show("test", resp, FAKE)
    printed = capsys.readouterr().out
    assert FAKE not in printed
    assert "<REDACTED>" in printed
    assert body == {"message": f"bad token {FAKE}"}
