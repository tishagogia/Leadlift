# ADR 0003: Our database is the main "did we already do this?" record

- Status: **Accepted** (DECIDED by Tisha, 2026-12-17)
- Date: 2026-12-17
- Changes: SPEC section 4, "Idempotency" layer 3 (outbound) and the rollback line "Created objects are archived only if the marker matches". Nothing else in SPEC changes.

## Words used here
- **Idempotent:** doing something twice has the same effect as doing it once. "Set job title to CTO" is idempotent. "Create a task" is not: run it twice and you get two tasks.
- **Marker:** the text `[leadlift:<proposal_id>]` we put inside every task/note body we create, so we can recognise our own items in HubSpot.
- **Outbox row:** a row we save in our database *before* calling HubSpot that says "I am about to do X". If we crash, the row tells us what we were in the middle of.

## Problem (plain words)
SPEC says: before retrying a task/note create, **search HubSpot for the marker**; if it is there, don't create it again.

Spike 3 (2026-12-10) showed HubSpot search needs about **7 seconds** before a new task or note can be found. So this can happen:

1. We create a task. HubSpot makes it, but our connection drops before we see the answer.
2. We retry 2 seconds later and search for the marker. Search finds nothing (not indexed yet).
3. We create the task again. **The salesperson now has two identical tasks.**

The marker check alone cannot protect a fast retry. That is the exact "never create duplicates" promise this project is built on.

Evidence: `docs/decisions.md`, "Marker search" row (2026-12-10). The 7 s is one sample, so the real delay can be longer.

## Options
1. **Keep SPEC as is (marker search before every retry).** Simple, but unsafe for fast retries, as shown above.
2. **Marker search, but always wait a fixed time before searching.** Safer, but every retry gets slow, and we still guess the delay from one sample.
3. **Database first, marker as backup (recommended).** Our database remembers what we sent and what HubSpot answered. We only use the marker search in the one case the database cannot answer (crash or timeout mid-request), and only after waiting well past the indexing delay.

## Decision (proposed): option 3

### Normal path (no crash)
1. **Before** calling HubSpot, save an outbox row in `executions`: proposal id, attempt number, the marker, status `sending`.
2. Call HubSpot. Send `objectWriteTraceId` = our execution id (Spike 6: HubSpot echoes it, so we can match each result in a batch).
3. On success, save HubSpot's new object id in that row and set status `applied`.
4. Read the object back **by id** (`GET .../tasks/{id}`). Reading by id is instant; only *search* is delayed (Spike 1 read-after-create worked straight away).

### When we don't know what happened
"Unknown" means we may have sent the request but never got a clear answer: timeout, network error, HTTP 5xx, or the worker crashed while the row said `sending`.

- **Known failure → safe to retry now.** HTTP 4xx such as 429 (rate limited) or 400 (bad input) means HubSpot did not create anything. *(UNVERIFIED for 429: we assume a rate-limited request does nothing; a fault-injection test will check our handling, not HubSpot's.)*
- **Unknown → do not retry immediately.** Mark the row `unknown` and wait until at least **60 seconds** have passed since the request started (more than 8x the delay we measured; configurable). Then:
  - search for the marker. **Found:** save that object id, status `applied`, no new create.
  - **Not found:** retry the create with the **same** marker.
- Only one worker may handle a row at a time (`SELECT ... FOR UPDATE SKIP LOCKED`, already in SPEC).

### Backup check (reconciliation)
A periodic job searches HubSpot for all `[leadlift:` markers and compares with our database:
- an item in HubSpot that our database doesn't know about → **orphan**, flagged for a human
- an item our database says exists but HubSpot doesn't have → **missing**, flagged

This catches whatever the rules above miss.

### Rollback of created tasks/notes
Use the HubSpot id stored in our database, **read it by id**, check the marker is in the body, then archive. No search is needed. This replaces SPEC's "archived only if the marker matches" with "found by stored id, and the marker matches".

## What this means
- `executions` needs: `hubspot_object_id`, the `unknown` status, and `marker`. Phase 1 adds these in the first migration.
- Retries of task/note creates can take about 60 s in the rare "unknown" case. That's fine for follow-ups; nobody needs a task within a minute.
- New fault-injection tests (SPEC already plans "kill the worker between intent recorded and response stored"):
  1. Fake HubSpot creates the task, then the connection drops → after the wait, exactly one task exists.
  2. Fake HubSpot whose search only finds items after N seconds → no duplicate even when retrying at 1 s.
  3. Reconciliation finds a planted orphan.
- Property writes are not affected; they are already idempotent ("set X to Y"). Spike 2's rule stays: always re-read after writing, because HubSpot can answer 200 and change nothing.

## Still UNVERIFIED
- The real range of the search delay (one sample of ~7 s). The 60 s wait is a safety margin, not a measured number. Phase 2 can log real delays to tune it.
- Whether HubSpot ever creates an object and still answers 5xx. We assume it can, which is the safe assumption.
