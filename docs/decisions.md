# Verified decisions and facts (date, source, result)

Format: `YYYY-MM-DD | topic | result | source/spike | VERIFIED or UNVERIFIED`

## Facts (from official docs; still to confirm on my account in spikes)
- 2026-12-08 | HubSpot legacy private apps | "As of October 26, 2026, legacy private apps can no longer be created." Existing ones keep working. The SPEC's legacy-private-app path is not available to us. | https://developers.hubspot.com/docs/apps/legacy-apps/private-apps/overview | VERIFIED (docs)
- 2026-12-08 | HubSpot replacement path | New developer platform: a project app with `"distribution": "private"` and `"auth": {"type": "static"}` in `app-hsmeta.json`, built with the HubSpot CLI (`hs project create`, `hs project upload`), installed in a test account via Development > Projects > app > Distribution > Test installs. Exact click path to the access token not found in docs. | https://developers.hubspot.com/docs/apps/developer-platform/build-apps/create-an-app | VERIFIED (docs); token location UNVERIFIED
- 2026-12-08 | HubSpot webhooks (new platform) | Configured in `src/app/webhooks/webhook-hsmeta.json`; target URL must be publicly available. Whether static-auth apps support webhooks: not stated. | https://developers.hubspot.com/docs/apps/developer-platform/add-features/configure-webhooks | UNVERIFIED for static auth
- 2026-12-08 | HubSpot signature | Latest scheme is `X-HubSpot-Signature-v3` (HMAC SHA-256, reject requests older than 5 minutes); v1/v2 still exist. Which one our app receives: unknown. | https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/request-validation | UNVERIFIED for our app (Spike 5)
- 2026-12-08 | HubSpot scopes | Contacts: `crm.objects.contacts.read`, `crm.objects.contacts.write`. Tasks/notes scopes not shown in the fetched docs; do not assume contacts scopes cover them. | https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/scopes | contacts VERIFIED (docs); tasks/notes UNVERIFIED
- 2026-12-08 | HubSpot accounts | Sign up: https://app.hubspot.com/signup-hubspot/crm?intent=developer . Test account: Development > Testing > Test Accounts > Create developer test account. Max 10 per account; expires after 90 days with no API calls. | https://developers.hubspot.com/docs/getting-started/account-types | VERIFIED (docs)
- 2026-12-08 | HubSpot CLI | `npm install -g @hubspot/cli`, then `hs account auth`. Needs Node.js 20+. This laptop has Node v20.15.0; CLI not installed yet. | https://developers.hubspot.com/docs/developer-tooling/local-development/hubspot-cli/install-the-cli | VERIFIED (docs + local check)

- 2026-12-08 | HubSpot static-auth app works | CLI 8.20.0 `hs project create --project-base app --distribution private --auth static` made the app; `hs project upload` to the DEVELOPER_TEST account built and deployed it; installed via Distribution tab > Install now > Connect app; token shown on the Distribution tab. GET /crm/v3/objects/contacts?limit=1 with the token returned HTTP 200. | own test + https://developers.hubspot.com/docs/apps/developer-platform/build-apps/manage-apps-in-hubspot | VERIFIED

## Items to verify in Phase 0
- Which webhook path works on my HubSpot account (legacy private app vs developer-platform project app)
- Webhook signature scheme (v1 vs v3) and replay window
- Whether tasks/notes can be found by an embedded marker string
- Whether objectWriteTraceId is useful
- Whether propertiesWithHistory returns prior values
- Free tunnel terms; free LLM current limits and data-use terms
- Whether dev test account API limits match the documented Free-tier figures
