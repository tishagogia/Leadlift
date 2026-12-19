# Phase 1 report: skeleton, ingest and audit (2026-12-17 to 2026-12-19)

**Goal of the phase:** a running system that safely receives leads and keeps a tamper-evident record. No AI agent yet.

**Done-when check**
| Rule from the playbook | Status |
|---|---|
| Replaying a webhook 10 times creates one lead | PASS (`test_replay_same_payload_10_times_gives_one_row_and_one_lead`) |
| Editing an audit row is blocked | PASS (`test_audit_log_update_is_blocked`, `..._delete_is_blocked`) |
| A verifier detects a tampered row | PASS (3 tampering tests in `tests/test_audit_chain.py`) |
| CI is green | **Open:** check the GitHub Actions run after Tisha pushes the Phase 1 commits |

## What exists now

```
HubSpot (test account)                         SimCRM (in memory, for tests)
     | webhook POST /webhooks/hubspot                ^
     v                                               | same CRMAdapter interface
 [1] check signature v3 (401 if bad)                 |
 [2] store raw events, ON CONFLICT DO NOTHING  --> webhook_events
 [3] answer 200 at once {"received", "new"}
     |
     v  background task (after the answer)
 [4] claim pending events (oldest first, FOR UPDATE SKIP LOCKED)
 [5] CRMAdapter.get_record(contact) -> email
 [6] upsert lead by email hash               --> leads
 [7] append "lead.created" to the hash chain  --> audit_log (UPDATE/DELETE blocked)
```

Code: `src/leadlift/` with `api/` (FastAPI), `db/` (models), `crm/` (adapter, SimCRM, HubSpot), `ingest/` (signature, webhooks), `audit/` (hash chain). Migration: `migrations/versions/0001_initial_schema.py`; the SQL it runs is saved in `docs/schema-0001.sql`.

## The schema in one table

| Table | What it holds | Rule the database enforces |
|---|---|---|
| `webhook_events` | every raw HubSpot event, once | `dedup_key` UNIQUE (hash of subscription, object, time, property, value) |
| `leads` | one row per person | `email_hash` UNIQUE, `hubspot_contact_id` UNIQUE |
| `lead_features` | enrichment + score (Phase 3) | one row per lead (primary key = lead_id) |
| `experiments` | A/B test definitions (Phase 4) | name UNIQUE, holdout between 0 and 1 |
| `assignments` | which arm each lead got | UNIQUE(experiment, lead); propensity in (0, 1] |
| `agent_runs` | one AI run per lead (Phase 3) | foreign key to leads |
| `proposals` | what the AI wants to change | `idempotency_key` UNIQUE; risk tier R0-R3 only; status only the 9 SPEC states |
| `approvals` | human yes/no, bound to `diff_hash` | decision only approved/rejected |
| `executions` | outbox row before each CRM call (ADR 0003: `marker`, `hubspot_object_id`, `unknown` status) | UNIQUE(proposal, attempt); 5 known statuses |
| `rollbacks` | undo attempts | mode only dry_run/apply |
| `audit_log` | hash-chained history | `hash` UNIQUE; **trigger blocks UPDATE and DELETE** |
| `outcomes` | meeting_booked / sql / won (Phase 4) | event only those 3 |

Ids are `uuidv7()` (built into Postgres 18): unique and sorted by creation time.

## What each test proves (59 pass, incl. 2 health tests from P1.1; 7 live-only skipped by default)

| File | Proves |
|---|---|
| `test_db_constraints.py` (12) | every UNIQUE and CHECK rule above really fires; audit rows cannot be updated or deleted; the real migration builds all 12 tables |
| `test_crm_contract.py` (7 x 2) | SimCRM and real HubSpot behave the same for everything we rely on. Ran live once on 2026-12-19: **14/14 pass** |
| `test_crm_faults.py` (16) | 429 is retried using `Retry-After`; 5xx on reads is retried with backoff (0.5, 1, 2 s) then gives up; **a 5xx on a create is never blindly retried** (UnknownOutcome, ADR 0003); throttle waits when the window is full; tokens never appear in errors |
| `test_ingest.py` (15) | 10 replays = 1 row, 1 lead, 1 audit row; a redelivery with a different `eventId` is still a duplicate; out-of-order events give one lead with the earliest time; bad secret, old timestamp, edited body, missing headers = 401 and nothing stored; bad JSON = 400; CRM rate limit leaves the event pending and the next run finishes it |
| `test_audit_chain.py` (7) | the chain links correctly; edits, edits with a recomputed hash, and deletions are all caught |

## P1.5 [LEARN]: the hash chain in plain words

**Tiny numeric example.** Use a toy "hash": `h = (prev × 31 + value) mod 1000`, start with prev = 0.

| Row | value | prev | hash |
|---|---|---|---|
| 1 | 5 | 0 | (0×31 + 5) mod 1000 = **5** |
| 2 | 7 | 5 | (5×31 + 7) = 162 → **162** |
| 3 | 2 | 162 | (162×31 + 2) = 5024 → **24** |

Someone changes row 2's value from 7 to 9. Its hash would now be 5×31 + 9 = **164**, but row 2 still stores 162, so the verifier sees "content does not match its hash". If they also overwrite row 2's hash with 164, row 3 still says its prev is **162**, so the link breaks at row 3. To hide the edit they must recompute **every later row**: row 3 becomes (164×31 + 2) mod 1000 = **86**.

**Tamper-evident, not tamper-proof.** Rewriting the whole tail is possible for someone with owner rights. Our test does exactly that: it switches the trigger off. So the chain doesn't *prevent* changes. It makes them *visible*, as long as you remember one recent hash somewhere the attacker can't reach. If we had written "the last hash is 24" in a separate place, the rewritten 86 gives the attacker away. Real code uses SHA-256 instead of the toy formula, so nobody can make a fake row that happens to hit the same hash.

**Two details in the code (`src/leadlift/audit/chain.py`):**
- *Canonical JSON:* keys sorted, no spaces, so the same data always gives the same bytes, and the same hash.
- *Advisory lock:* two writers appending at the same moment would both read the same "last hash" and fork the chain. `pg_advisory_xact_lock` makes them take turns.

**Quiz (answers at the end of this file)**
1. Row 2 of 3 is deleted. Which row does `verify_chain` report, and why?
2. Why must the audit row be written in the *same* database transaction as the change it describes?
3. Our trigger blocks UPDATE and DELETE. Name one way the table owner can still change history, and how we would notice.

## Decisions made in this phase
- Local Postgres 18 kept (no Docker). The unknown `postgres` password was worked around with a temporary `trust` line (decisions.md 2026-12-19).
- Dedup key is exactly SPEC's content hash (not `eventId`), encoded as a JSON list so field boundaries can't blur.
- Only signature v3 is accepted: it's what HubSpot sends us, and v1 has no replay protection.
- Leads are deduped by a hash of the lower-cased, trimmed email. The email itself is not stored in our database.
- Small additions inside SPEC's intent: `webhook_events.process_status` (why an event was skipped), `lead_features.updated_at`, created_at columns.

## Known gaps (honest list)
1. **No sweeper yet.** Pending events are processed by a background task after each webhook. If the server stops between "stored" and "processed", those events wait for the next webhook. Phase 2's worker loop should also run `process_pending` on a timer.
2. **CRM call inside the DB transaction.** Processing holds row locks while it calls HubSpot. Fine at our volume; the Phase 2 outbox moves CRM calls out of transactions.
3. **SimCRM is in memory only.** The playbook also asked for a Postgres-backed version. Deferred to the Phase 4 simulator, which needs its own `sim` schema anyway.
4. **Email hash is plain SHA-256.** Someone with a list of emails could check them against it. Better later: HMAC with a secret key.
5. **Audit chain limits:** TRUNCATE is not blocked; the owner can disable the trigger; cutting off the newest rows is not detected. Fix later: anchor the latest hash outside the database, and run the app as a role without owner rights.
6. **UNVERIFIED:** HubSpot rate limit for our app (throttle 100/10 s is from the playbook), "429 means nothing written", case-insensitive emails. All recorded in decisions.md.
7. **Not yet run end-to-end with real HubSpot webhooks through the new endpoint.** The spike did it with the spike app. To repeat: run `uvicorn leadlift.api.app:app --port 8000`, start ngrok as in `spikes/README.md`, set `PUBLIC_BASE_URL` in `.env`, then create a contact.

## What Phase 2 builds and why it matters
Governed execution: the policy engine (R0-R3), approvals bound to the diff, the outbox executor with ADR 0003's "unknown" handling, preflight drift check, read-back after every write, and compare-and-swap rollback. This is the "nothing reaches the CRM without permission and a way back" promise. The adapter and fault injection built here are what Phase 2's failure tests run on.

## 5 interview questions this phase prepares you for
1. **"How do you make a webhook receiver idempotent?"** Store each event under a content-based unique key and insert with `ON CONFLICT DO NOTHING`. The database, not the code, guarantees "once". We don't trust the provider's event id, because HubSpot's docs say it isn't guaranteed unique.
2. **"Why answer the webhook before processing it?"** The sender has a short timeout and retries on failure. Slow processing would cause retries and duplicates. So: verify, store, answer 200, then process in the background.
3. **"How do you verify a webhook is genuine?"** HubSpot v3: HMAC-SHA256 over method + public URL + raw body + timestamp, with the app secret. Compare in constant time, and reject timestamps older than 5 minutes to stop replays. Use the raw bytes, not re-serialised JSON.
4. **"What's the difference between tamper-evident and tamper-proof?"** A hash chain makes any edit detectable, because every later link breaks. But someone with full access could rewrite the whole tail. Anchoring the latest hash outside the system closes that gap.
5. **"How do you test code that talks to a third-party API?"** A contract test suite that runs against a simulator on every commit, and against the real sandbox when switched on. Both passing proves the simulator is honest. Fault injection (429, 5xx, "wrote but answer lost") tests the unhappy paths you can't trigger on demand in the real system.

## Quiz answers
1. Row 3. Its `prev_hash` still points at the deleted row's hash, which no longer comes before it.
2. So both are saved or neither is. A change without an audit row, or an audit row for a change that rolled back, would make the log lie.
3. `ALTER TABLE ... DISABLE TRIGGER`, `TRUNCATE`, or rewriting every later hash. We'd notice by comparing with a copy of the latest hash kept outside the database. Without that anchor, a full rewrite isn't detectable.
