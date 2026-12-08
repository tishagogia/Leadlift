# ADR 0002: HubSpot app type (legacy private app is gone)

- Status: Accepted (DECIDED by Tisha, 2026-12-08)
- Date: 2026-12-08
- Condition from Tisha: everything must stay free. Stop and ask before any step that asks for a card, a paid plan or a trial upgrade.

## Problem (plain words)
The plan (SPEC and the Phase 0 playbook) says: create a **legacy private app** in HubSpot and copy its token.
HubSpot's docs now say: "As of October 26, 2026, legacy private apps can no longer be created."
So that step is impossible for a new account like ours.
Source: <https://developers.hubspot.com/docs/apps/legacy-apps/private-apps/overview>

## Options
1. **New-platform project app with static auth (recommended).** Build a tiny app with the HubSpot CLI (`hs project create`, `hs project upload`), set `"distribution": "private"` and `"auth": {"type": "static"}`, install it in `leadlift-test`, and use its access token exactly like the old private-app token (`Authorization: Bearer <token>`). Free.
   Source: <https://developers.hubspot.com/docs/apps/developer-platform/build-apps/create-an-app>
2. **Public OAuth app.** Works too, but needs a login/redirect flow and refresh tokens. More moving parts for no benefit to a one-account demo.
3. **Find an old account that already has a legacy private app.** We don't have one, and it would not show a hiring manager the current platform.

## Decision
Option 1. Our code does not change: it still reads `HUBSPOT_TOKEN` from `.env` and sends it as a Bearer token. Only the way we get the token changes.

## What this means
- New manual step: install the HubSpot CLI (`npm install -g @hubspot/cli`, needs Node 20+; this laptop has v20.15.0), then `hs account auth`.
- The app's config files live in a new folder `hubspot-app/` in this repo (no secrets in it; the token stays in `.env`).
- `HUBSPOT_APP_SECRET` in `.env` becomes the new app's client secret, used for webhook signatures.
- Phase 0 playbook manual step 2 and SPEC's "Private-app webhooks" row are read through this ADR.

## Still UNVERIFIED (spikes will settle)
- Where exactly the access token is shown in the app settings (docs did not say).
- Whether static-auth apps can have webhook subscriptions (Spike 4). If not, fallback: polling HubSpot for changes, recorded in a new ADR.
- Required scopes for tasks and notes (docs page did not render them). We will add scopes when the API tells us one is missing.
- Which signature version (v1/v2/v3) this app sends (Spike 5).
