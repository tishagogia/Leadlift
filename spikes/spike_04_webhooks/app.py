"""Spike 4/5: minimal webhook receiver.

Logs every request's headers + raw body + signature check to
spikes/captured_webhooks/webhooks.jsonl and answers 200 right away.

SPIKE ONLY: it answers 200 even when the signature fails, so we capture everything.
The real product must reject bad signatures (401).

Run (from repo root):
    python -m uvicorn app:app --app-dir spikes/spike_04_webhooks --port 8000
Env: HUBSPOT_APP_SECRET (from .env, never logged), PUBLIC_BASE_URL (optional).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request

from signature import verify_request

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")

DEFAULT_PUBLIC_BASE_URL = "https://fragrance-unthawed-uplifted.ngrok-free.dev"

app = FastAPI(title="Leadlift webhook spike")


def log_dir() -> Path:
    return Path(os.environ.get("LEADLIFT_WEBHOOK_LOG_DIR", REPO_ROOT / "spikes" / "captured_webhooks"))


@app.get("/")
def health() -> dict:
    return {"ok": True, "secret_configured": bool(os.environ.get("HUBSPOT_APP_SECRET"))}


@app.post("/webhooks/hubspot")
async def hubspot_webhook(request: Request) -> dict:
    received_ms = int(time.time() * 1000)
    body = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}

    # HubSpot signs the PUBLIC url, not the localhost url uvicorn sees behind ngrok.
    base = os.environ.get("PUBLIC_BASE_URL", DEFAULT_PUBLIC_BASE_URL).rstrip("/")
    uri = base + request.url.path + (f"?{request.url.query}" if request.url.query else "")
    secret = os.environ.get("HUBSPOT_APP_SECRET", "")
    ok, version, reason = verify_request(secret, request.method, uri, body, headers)

    try:
        parsed = json.loads(body)
    except ValueError:
        parsed = None

    record = {
        "received_ms": received_ms,
        "method": request.method,
        "signed_uri_used": uri,
        "headers": headers,
        "body_raw": body.decode("utf-8", errors="replace"),
        "body": parsed,
        "signature_version": version,
        "signature_ok": ok,
        "signature_reason": reason,
    }
    d = log_dir()
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "webhooks.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")

    n = len(parsed) if isinstance(parsed, list) else 1
    print(f"webhook: {n} event(s), signature {version}: {reason}")
    return {"received": True}
