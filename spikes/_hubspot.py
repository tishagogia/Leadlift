"""Shared helper for the Phase 0 HubSpot spikes (throwaway code, not product code).

- Reads HUBSPOT_TOKEN from the environment (python-dotenv loads the repo's .env).
- Never prints the token: everything printed goes through redact().
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import httpx
from dotenv import load_dotenv

BASE_URL = "https://api.hubapi.com"
REPO_ROOT = Path(__file__).resolve().parent.parent


def get_token() -> str:
    load_dotenv(REPO_ROOT / ".env")
    token = os.environ.get("HUBSPOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("HUBSPOT_TOKEN is not set (put it in .env). Stopping.")
    return token


def redact(text: str, secrets: list[str]) -> str:
    """Replace every occurrence of each secret with a placeholder."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<REDACTED>")
    return text


def client(token: str) -> httpx.Client:
    return httpx.Client(
        base_url=BASE_URL,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        timeout=30.0,
    )


def show(label: str, resp: httpx.Response, token: str) -> dict | list | None:
    """Print status + body (redacted). Return parsed JSON if any."""
    try:
        body = resp.json()
        text = json.dumps(body, indent=2)
    except ValueError:
        body = None
        text = resp.text or "<empty body>"
    print(f"\n=== {label}: {resp.request.method} {resp.request.url.path} -> HTTP {resp.status_code}")
    print(redact(text, [token]))
    return body


def run_id() -> str:
    """Short random id so each run uses fresh synthetic records."""
    return uuid.uuid4().hex[:8]


def archive_contacts(c: httpx.Client, token: str, ids: list[str]) -> None:
    """Clean up: archive (soft-delete) the synthetic contacts this run created."""
    if not ids:
        return
    resp = c.post(
        "/crm/v3/objects/contacts/batch/archive",
        json={"inputs": [{"id": i} for i in ids]},
    )
    show("cleanup: archive contacts", resp, token)
