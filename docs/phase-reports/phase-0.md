# Phase 0 report: spikes (2026-12-03 to 2026-12-17)

**Goal of the phase:** before building anything, test every assumption in the plan against the real HubSpot account and a real free LLM. No product code was written; everything lives in `spikes/`.

## What each spike tested and what we learned

| # | Question | Result | What we learned (plain words) |
|---|---|---|---|
| 1 | Can our token create, read and batch-update contacts? | PASS | Yes. But batch answers come back in a **different order** than we sent, so always match by id. HubSpot sets `lifecyclestage=lead` on new contacts by itself. |
| 2 | Does HubSpot remember old values (`propertiesWithHistory`)? | PASS | Yes, newest first, and it tells us which app made each change. **Surprise:** moving lifecycle stage backwards returns HTTP 200 but changes nothing. Fix: clear it, then set it. Rule: always read back after a write. |
| 3 | Can we find our own tasks/notes by a marker `[leadlift:<id>]`? | PARTIAL | Yes, but HubSpot search needs **about 7 seconds** to see new items. So the marker cannot stop a fast duplicate retry. Led to ADR 0003. |
| 4 | Can HubSpot send webhooks to the laptop? | PASS | Yes, on the new static-auth app type (an open question until we tried it). One request can carry several events. |
| 5 | How do we prove a webhook came from HubSpot? | PASS | HubSpot uses signature **v3** (HMAC SHA-256 of method + URL + body + timestamp, 5-minute window). All real requests verified. |
| 6 | Does `objectWriteTraceId` help trace writes? | PASS | Yes, within one request: each result and error in a batch carries our id back. Partial batch failure = HTTP 207. Not stored on the record. |
| 7 | Does a free LLM return valid JSON for our schema? | PARTIAL | Format: **14 of 14 answers valid**. But **6 of 20 calls failed** because Gemini's free tier was "busy" (HTTP 503). The model also proposed a backwards lifecycle move. |

Every fact has a date and a source in `docs/decisions.md`.

## What changed in the plan
1. **ADR 0002:** HubSpot no longer allows "legacy private apps" (since 2026-10-26). We use a new-platform project app with a static token instead. Our code didn't change.
2. **ADR 0003:** our own database is now the main "did we already create this?" record. The HubSpot marker search is only a backup, used after a 60-second wait (because of spike 3's indexing delay).
3. **Design rules from the spikes** (no ADR needed; they follow the SPEC's intent):
   - Always re-read after writing to HubSpot; a 200 is not proof.
   - Match batch results by id or trace id, never by position.
   - Dedupe webhooks by content, not by `eventId` (docs: not guaranteed unique).
   - LLM calls run in the background with retry and a fallback; a new lead never waits on the AI.
   - The policy engine checks property **values** (allowed values, no backwards lifecycle moves, no no-op changes), not just the schema.
   - Free-tier prompts may be used by Google: synthetic data only.

## What remains uncertain
- HubSpot's webhook retry policy and ordering guarantees (the docs page needs a login). Our design assumes repeats and any order.
- Real range of the search indexing delay (one sample). The 60 s wait is a safety margin.
- Gemini free-tier numeric rate limits (only on the logged-in AI Studio page). No 429 was seen in 20 calls.
- Groq and Ollama providers: written and tested offline, never run live.

## What Phase 1 builds and why
A running skeleton that **receives leads safely and keeps a tamper-evident record**, with no AI yet:
- project structure, FastAPI app, lint, tests, CI on GitHub, and secret scanning
- the database tables from the SPEC (with ADR 0003's extra columns) on local Postgres
- one interface for "talk to a CRM", with a fake CRM for tests and the real HubSpot one
- the webhook endpoint: verify signature, store each event once, turn events into leads
- the audit log, where each row is chained to the previous by a hash, so edits are detected

Why first: everything later (AI proposals, approvals, measurement) needs trustworthy input and a trustworthy log.

## 5 interview questions this phase prepares you for

1. **"How did you de-risk the project before building?"**
   I listed every assumption about HubSpot and the LLM, wrote a tiny script for each, and recorded the results with dates and sources. Two assumptions were wrong (legacy private apps, marker search as an idempotency check), and I changed the design through ADRs before writing product code.

2. **"How do you avoid creating duplicate records in a CRM when retrying?"**
   Our database records intent before the call and the CRM's id after it. Only when the outcome is unknown (timeout, crash) do we search the CRM for our marker, and only after waiting past the measured indexing delay of about 7 s. A reconciliation job catches anything left.

3. **"Can you trust an HTTP 200 from a CRM API?"**
   No. In HubSpot, moving lifecycle stage backwards returned 200 and silently did nothing. So the executor always reads back and compares, and rollback clears the field before setting the old value.

4. **"How do you verify a webhook really came from HubSpot?"**
   Signature v3: HMAC SHA-256 over method + full URL + raw body + timestamp, keyed with the app secret, base64, compared in constant time, and requests older than 5 minutes are rejected to stop replays.

5. **"Would you put an LLM on the critical path of lead intake?"**
   No. In testing, the free Gemini tier gave perfectly formatted answers but was unavailable for 30% of calls, and it once proposed an unsafe CRM change. So intake never waits on the AI; AI output is validated by a schema *and* by policy rules, and a human approves risky changes.
