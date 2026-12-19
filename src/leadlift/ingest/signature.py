"""HubSpot webhook signature v3 check (moved from spikes/spike_04_webhooks/signature.py).

Verified 2026-12-17 (docs/decisions.md): HubSpot sends X-HubSpot-Signature-v3 and
X-HubSpot-Request-Timestamp to our app. Algorithm (docs, request-validation page):
  1. reject if the timestamp (ms) is older than 5 minutes
  2. source = METHOD + uri + raw_body + timestamp   (uri = full public URL, listed %-codes decoded)
  3. base64(HMAC-SHA256(client_secret, source)), constant-time compare
Only v3 is accepted: it is what our app receives, and v1 has no replay protection.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time

MAX_AGE_MS = 300_000

_DECODE = {
    "%3A": ":",
    "%2F": "/",
    "%3F": "?",
    "%40": "@",
    "%21": "!",
    "%24": "$",
    "%27": "'",
    "%28": "(",
    "%29": ")",
    "%2A": "*",
    "%2C": ",",
    "%3B": ";",
}


def normalise_uri(uri: str) -> str:
    uri = uri.split("#", 1)[0]
    if "?" not in uri:
        return uri
    base, query = uri.split("?", 1)
    for code, char in _DECODE.items():
        query = query.replace(code, char).replace(code.lower(), char)
    return f"{base}?{query}"


def v3_signature(secret: str, method: str, uri: str, body: bytes, timestamp: str) -> str:
    source = method.upper().encode() + normalise_uri(uri).encode() + body + timestamp.encode()
    return base64.b64encode(hmac.new(secret.encode(), source, hashlib.sha256).digest()).decode()


def verify_v3(
    secret: str,
    method: str,
    uri: str,
    body: bytes,
    headers: dict[str, str],
    now_ms: int | None = None,
) -> tuple[bool, str]:
    """headers must have lower-case keys. Returns (ok, reason); reason is for logs only."""
    if not secret:
        return False, "no secret configured"
    signature = headers.get("x-hubspot-signature-v3")
    timestamp = headers.get("x-hubspot-request-timestamp", "")
    if not signature:
        return False, "missing v3 signature header"
    try:
        ts = int(timestamp)
    except ValueError:
        return False, "missing or bad timestamp"
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if abs(now_ms - ts) > MAX_AGE_MS:
        return False, "timestamp outside 5-minute window"
    expected = v3_signature(secret, method, uri, body, timestamp)
    if hmac.compare_digest(expected, signature):
        return True, "ok"
    return False, "signature mismatch"
