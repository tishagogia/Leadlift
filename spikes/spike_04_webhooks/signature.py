"""HubSpot webhook signature checks (spikes 4 and 5).

Source: https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/request-validation
(read 2026-12-10).

v3 (latest): header X-HubSpot-Signature-v3 + X-HubSpot-Request-Timestamp.
  1. Reject if the timestamp is older than 5 minutes (300000 ms).
  2. source = method + uri + body + timestamp   (utf-8), where uri is the full public URL
     (https://host/path?query) with certain %-codes in the query decoded.
  3. HMAC SHA-256 of source, key = app client secret; base64-encode; constant-time compare.
v1 (legacy): header X-HubSpot-Signature with X-HubSpot-Signature-Version: v1.
  sha256_hex(client_secret + body).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time

MAX_AGE_MS = 300_000  # 5 minutes, per the docs

# Only these %-codes are decoded in the query string, per the docs.
_DECODE = {
    "%3A": ":", "%2F": "/", "%3F": "?", "%40": "@", "%21": "!", "%24": "$",
    "%27": "'", "%28": "(", "%29": ")", "%2A": "*", "%2C": ",", "%3B": ";",
}


def normalise_uri(uri: str) -> str:
    """Drop any #fragment and decode the listed %-codes in the query part only."""
    uri = uri.split("#", 1)[0]
    if "?" not in uri:
        return uri
    base, query = uri.split("?", 1)
    for code, char in _DECODE.items():
        query = query.replace(code, char).replace(code.lower(), char)
    return f"{base}?{query}"


def v3_signature(secret: str, method: str, uri: str, body: bytes, timestamp: str) -> str:
    source = method.upper().encode() + normalise_uri(uri).encode() + body + timestamp.encode()
    digest = hmac.new(secret.encode(), source, hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def verify_v3(secret: str, method: str, uri: str, body: bytes, timestamp: str,
              signature: str, now_ms: int | None = None) -> tuple[bool, str]:
    """Return (ok, reason)."""
    if not secret:
        return False, "no secret configured"
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False, "missing or bad timestamp"
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if now_ms - ts > MAX_AGE_MS:
        return False, f"timestamp too old ({(now_ms - ts) / 1000:.0f} s)"
    expected = v3_signature(secret, method, uri, body, timestamp)
    if hmac.compare_digest(expected, signature or ""):
        return True, "v3 ok"
    return False, "v3 signature mismatch"


def v1_signature(secret: str, body: bytes) -> str:
    return hashlib.sha256(secret.encode() + body).hexdigest()


def verify_v1(secret: str, body: bytes, signature: str) -> tuple[bool, str]:
    if not secret:
        return False, "no secret configured"
    if hmac.compare_digest(v1_signature(secret, body), signature or ""):
        return True, "v1 ok"
    return False, "v1 signature mismatch"


def verify_request(secret: str, method: str, uri: str, body: bytes,
                   headers: dict[str, str]) -> tuple[bool, str, str]:
    """Pick the scheme from the headers. Returns (ok, version, reason).

    headers must have lower-case keys.
    """
    if "x-hubspot-signature-v3" in headers:
        ok, reason = verify_v3(secret, method, uri, body,
                               headers.get("x-hubspot-request-timestamp", ""),
                               headers["x-hubspot-signature-v3"])
        return ok, "v3", reason
    version = headers.get("x-hubspot-signature-version", "").lower()
    if version == "v1" and "x-hubspot-signature" in headers:
        ok, reason = verify_v1(secret, body, headers["x-hubspot-signature"])
        return ok, "v1", reason
    if version:
        return False, version, f"scheme {version} not implemented in this spike"
    return False, "none", "no HubSpot signature headers"
