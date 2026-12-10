"""Offline tests for the webhook signature checks."""

import base64
import hashlib
import hmac

from signature import normalise_uri, v3_signature, verify_request, verify_v1, verify_v3

SECRET = "test-secret-not-real"
URI = "https://fragrance-unthawed-uplifted.ngrok-free.dev/webhooks/hubspot"
BODY = b'[{"eventId":1,"subscriptionType":"object.creation"}]'
NOW = 1_765_000_000_000  # fixed "now" in ms
TS = str(NOW - 1_000)    # sent 1 second ago


# --- v1: known answer from the HubSpot request-validation docs ---
def test_v1_matches_the_docs_example():
    secret = "yyyyyyyy-yyyy-yyyy-yyyy-yyyyyyyyyyyy"
    body = (b'[{"eventId":1,"subscriptionId":12345,"portalId":62515,"occurredAt":1564113600000,'
            b'"subscriptionType":"contact.creation","attemptNumber":0,"objectId":123,'
            b'"changeSource":"CRM","changeFlag":"NEW","appId":54321}]')
    expected = "232db2615f3d666fe21a8ec971ac7b5402d33b9a925784df3ca654d05f4817de"
    assert verify_v1(secret, body, expected) == (True, "v1 ok")
    assert verify_v1("wrong", body, expected)[0] is False


# --- v3 ---
def test_v3_signature_is_hmac_of_method_uri_body_timestamp():
    manual = base64.b64encode(hmac.new(
        SECRET.encode(), b"POST" + URI.encode() + BODY + TS.encode(), hashlib.sha256
    ).digest()).decode()
    assert v3_signature(SECRET, "POST", URI, BODY, TS) == manual


def test_v3_accepts_a_correct_signature():
    sig = v3_signature(SECRET, "POST", URI, BODY, TS)
    assert verify_v3(SECRET, "POST", URI, BODY, TS, sig, now_ms=NOW) == (True, "v3 ok")


def test_v3_rejects_wrong_secret():
    sig = v3_signature("other-secret", "POST", URI, BODY, TS)
    assert verify_v3(SECRET, "POST", URI, BODY, TS, sig, now_ms=NOW)[0] is False


def test_v3_rejects_changed_body():
    sig = v3_signature(SECRET, "POST", URI, BODY, TS)
    assert verify_v3(SECRET, "POST", URI, BODY + b" ", TS, sig, now_ms=NOW)[0] is False


def test_v3_rejects_old_timestamp_even_if_signature_is_right():
    old_ts = str(NOW - 300_001)  # 1 ms past the 5-minute window
    sig = v3_signature(SECRET, "POST", URI, BODY, old_ts)
    ok, reason = verify_v3(SECRET, "POST", URI, BODY, old_ts, sig, now_ms=NOW)
    assert ok is False and "too old" in reason


def test_v3_accepts_timestamp_exactly_at_the_limit():
    edge_ts = str(NOW - 300_000)
    sig = v3_signature(SECRET, "POST", URI, BODY, edge_ts)
    assert verify_v3(SECRET, "POST", URI, BODY, edge_ts, sig, now_ms=NOW)[0] is True


def test_v3_rejects_missing_secret_and_bad_timestamp():
    assert verify_v3("", "POST", URI, BODY, TS, "x", now_ms=NOW)[0] is False
    assert verify_v3(SECRET, "POST", URI, BODY, "abc", "x", now_ms=NOW)[0] is False


def test_normalise_uri_decodes_listed_codes_in_query_only_and_drops_fragment():
    raw = "https://h.dev/a%3Ab?x=1%3A2&y=%40me%2Cyou#frag"
    assert normalise_uri(raw) == "https://h.dev/a%3Ab?x=1:2&y=@me,you"
    assert normalise_uri("https://h.dev/p") == "https://h.dev/p"


# --- picking the scheme from headers ---
def test_verify_request_picks_v3_then_v1():
    sig3 = v3_signature(SECRET, "POST", URI, BODY, str(NOW))
    ok, version, _ = verify_request(SECRET, "POST", URI, BODY, {
        "x-hubspot-signature-v3": sig3, "x-hubspot-request-timestamp": str(NOW)})
    # verify_request uses the real clock, so a fixed NOW from the past is "too old":
    assert version == "v3" and ok is False

    sig1 = hashlib.sha256(SECRET.encode() + BODY).hexdigest()
    ok, version, _ = verify_request(SECRET, "POST", URI, BODY, {
        "x-hubspot-signature-version": "v1", "x-hubspot-signature": sig1})
    assert (ok, version) == (True, "v1")

    assert verify_request(SECRET, "POST", URI, BODY, {})[1] == "none"
