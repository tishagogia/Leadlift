# Phase 2 report: governed execution (2026-12-19)

**Goal of the phase:** nothing reaches the CRM without policy, approval, idempotency and a way back.

**Done-when check**
| Rule from the playbook | Status |
|---|---|
| All five fault tests pass in CI | PASS locally (`python scripts/fault_demo.py`: 5/5). **Open:** CI run after Tisha pushes |
| One live approved write appears in HubSpot and rolls back cleanly | **Open:** Tisha runs `scripts/live_demo.py` (steps 1-4) |
| A human edit causes a conflict instead of an overwrite | PASS in SimCRM (fault test 4, rollback tests). **Open:** live, `scripts/live_demo.py` steps 5-6 |

## What exists now

```
 proposal created ──> POLICY (policy.yaml) ──> R0: auto-approved      R3 / no-op: auto-rejected
                                         └──> R1 / R2: waits for a human
                                                   │
                     approval page /ui/approvals ──┤ approve/reject, bound to diff_hash,
                     (plain HTML, ADR 0004)        │ R2 + every rejection need a reason, 24 h expiry
                                                   v
 EXECUTOR: claim (SKIP LOCKED) -> check approval still matches diff -> OUTBOX row "sending" (commit)
           -> PREFLIGHT re-read (human edit = conflict) -> WRITE -> READ BACK -> record "applied"
           recovery: stale "sending" (crash) / "unknown" (lost answer) -> resume safely (ADR 0003)
                                                   │
 ROLLBACK: compensating proposal (policy R1, named human) -> executor CAS -> original rolled_back
           dry run, bulk by run_id in chunks of 100, lifecycle "clear then set", tasks archived by id+marker
                                                   │
 RECONCILE: our audit log vs HubSpot propertiesWithHistory -> "not landed" / "changed by someone else"
 every status change ──> audit_log (hash chain)
```

New code: `src/leadlift/governance/` (`states.py`, `policy.py` + `policy.yaml`, `proposals.py`), `src/leadlift/api/proposals.py` + `static/approvals.html`, `src/leadlift/execution/` (`executor.py`, `rollback.py`, `reconcile.py`), `scripts/fault_demo.py`, `scripts/live_demo.py`, `Makefile`. CRM adapter gained `find_by_marker` (SimCRM copies the ~7 s search delay). ADR 0004: the approval page is plain HTML.

## The proposal life cycle

| From | Allowed to | Who moves it |
|---|---|---|
| proposed | approved, rejected, expired | policy (R0 auto / R3 + no-op reject), human, expiry |
| approved | executing, expired | executor, expiry |
| executing | applied, conflict, failed | executor |
| applied | rolled_back | executor, when the compensating proposal is applied |
| rolled_back, rejected, expired, conflict, failed | (nothing) | terminal: a retry is a new proposal |

## What each test proves (147 pass; 8 live-only skipped by default; Phase 2 adds 88)

| File | Proves |
|---|---|
| `test_states.py` (10) | the table above exactly; 500 random move sequences never take an illegal step, never leave a terminal state, never reach "applied" without "approved"; two workers can't both move one proposal; one audit row per move |
| `test_policy.py` (26) | each tier; bypass attempts blocked: upper-case names, harmless + owner field mixed, unknown fields, identity fields, backwards / customer-stage / cleared lifecycle, oversized patch; no-op and empty patches rejected; every reason listed |
| `test_approvals.py` (18) | R0 auto-approved, R3 and no-op auto-rejected; stale diff refused; editing the patch after approval voids it; R2 and rejections need reasons; no double decisions; expiry (also for approved-but-never-run); page served without `innerHTML` |
| `test_executor.py` (13) | approved write applied and read back; unapproved never runs; human edit = conflict; HubSpot's silent no-op caught by read-back; 429 retried next run; gives up after 3 attempts; crash after write = exactly one write; lost create answer = waits, finds marker, no duplicate; expired approval not run; every step audited |
| `test_rollback.py` (10) | undo restores the old value; a human edit since = conflict, never overwritten; lifecycle undo clears then sets; tasks archived only if the marker is still there; no rollback of a rollback; one at a time; reason required; dry run writes nothing; bulk by run in chunks |
| `test_fault_suite.py` (5) | the 5 SPEC fault scenarios (table below) |
| `test_reconcile.py` (5) | clean = no findings; a rep's later edit is reported; a logged write that never landed is reported; earlier human edits are not flagged; deleted contacts are reported |
| `test_crm_contract.py` (+1 x 2) | marker search: SimCRM and **live HubSpot** both find the task (live run 2026-12-19: 16/16) |

**Fault demo output (2026-12-19):**
```
1. Worker crashes after the CRM write, before saving the result -> exactly one effect  PASS
2. The same webhook delivered 10 times -> one event row, one lead                      PASS
3. HTTP 429 and 5xx in the middle of a batch of 5 -> all applied, each exactly once    PASS
4. A rep edits the field after approval -> conflict, the rep's value is kept           PASS
5. Someone with DB owner rights edits an audit row -> the verifier fails loudly        PASS
```

## P2.4 [LEARN]: outbox, at-least-once and idempotency keys

**The story.** A worker must set a contact's job title to "CTO" in HubSpot and then note "done" in our database. These are two different systems, so no single transaction covers both.

- *Version 1: call first, record after.* The worker calls HubSpot (it works), then crashes before writing "done". After a restart, our database has no idea the call happened. Either we never retry (and lose track), or we retry blindly. For "set job title" a blind retry is harmless. For "create a task", the rep now has **two tasks**.
- *Version 2: the outbox.* **Before** calling HubSpot, the worker saves a row: "attempt 1 for proposal P: sending", and commits it. Now a crash at any point leaves a trace. On restart, the row says "I was in the middle of P", so the worker knows it must *find out* what happened instead of guessing.

**At-least-once.** With an outbox, the rule becomes "every action is attempted *at least* once; it may be attempted twice". Exactly-once delivery across two systems isn't possible. What we can build is an exactly-once **effect**: make the second attempt harmless.

**How we make the second attempt harmless (idempotency):**
- *Desired-state writes:* "set jobtitle = CTO" twice ends the same as once. The preflight even notices "already CTO" and skips the write. Fault test 1 shows it: 1 write, not 2.
- *Creates (tasks, notes) can't be repeated safely,* so each carries a marker `[leadlift:<proposal id>]`. After an unclear answer we wait past HubSpot's ~7 s search delay (60 s), search for the marker, and only create again if it's truly missing (ADR 0003).
- *Idempotency key:* `proposals.idempotency_key = sha256(proposal_id, diff_hash)` is UNIQUE, and `executions` is UNIQUE per (proposal, attempt), so two workers can't record the same attempt twice.

**Tiny numeric example.** A batch of 5 writes. Write #2 gets a 429 (nothing written). Write #4 is written, but the answer is lost (500). First run: 3 applied, 2 "retry later". Second run: #2 is written now. #4's preflight sees "already CTO" and skips the write. HubSpot write calls: 5 successful + 1 lost answer = **6 calls, 5 contacts changed once each**. This is fault test 3.

**Quiz (answers at the end)**
1. Why must the outbox row be committed *before* the CRM call, not in the same transaction as the result?
2. Our executor finds an execution row stuck in `sending` from 10 seconds ago. Why doesn't it resume it straight away?
3. Why is retrying "set job title" safe, but retrying "create task" not, and what do we do instead?

## Decisions made in this phase
- **ADR 0004 (accepted by Tisha):** plain-HTML approval page instead of React + Vite (0 MB extra).
- **Rollback is a compensating proposal** of action `rollback` (policy R1). The named human who asks for it is recorded as its approver. Its `before_image` is "what we wrote", so the executor's normal preflight *is* the compare-and-swap.
- A proposal's `evidence` (why the agent suggests it) is stored inside `policy_decision`, so the approver sees evidence and policy reasons together. There is no new column.
- R0 auto-approvals are recorded as an `approvals` row with actor `policy.yaml@v1`, so every applied change has an approval row.
- Retryable errors (429, 5xx on reads/updates) keep the proposal in `executing` and try again on the next run, max 3 attempts. `NotFound` / `BadRequest` fail at once.
- New libraries: PyYAML (rules) and Hypothesis (tests), +6 MB in `.venv`. Project without `.venv`: 2.5 MB.

## Known gaps (honest list)
1. **No worker process yet.** `Executor.run_once()` is called by tests and `scripts/live_demo.py`. A small loop (`while True: run_once(); sleep(5)`) plus `process_pending` from Phase 1 belongs in Phase 3, when proposals start arriving automatically.
2. **No login.** The approver types a name (ADR 0004). Anyone who can open the page can approve.
3. **Retries have no backoff between runs.** The next `run_once` retries immediately; fine with a loop that sleeps.
4. **One CRM write per proposal is not atomic in HubSpot.** A rollback of several fields can partly apply if HubSpot fails mid-way. The next attempt finishes it, because preflight treats fields that are already restored as done.
5. **Reconciliation matches by value + our sourceId.** If we wrote the same value twice it can't tell which write an entry belongs to. It only covers contact properties, not tasks/notes.
6. **UNVERIFIED:** our app's HubSpot `sourceId` (65796773 seen in Spike 2; the live demo prints the current one), and that a 429 never writes.

## What Phase 3 builds and why it matters
Intelligence: enrichment from fixtures, a score with reasons, routing, and the 3-node agent that writes proposals into this pipeline, plus a golden set and a regression gate that blocks a worse prompt in CI. Phase 2 makes sure that whatever the agent suggests is policed, approved, safely executed and reversible.

## 5 interview questions this phase prepares you for
1. **"How do you let an AI agent write to a CRM safely?"** It never writes directly. It proposes; a policy engine tiers the change (deny by default, value checks); a human approves the exact diff (hash-bound, expiring); an executor re-checks the CRM, writes idempotently, reads back, and audits every step. Everything can be rolled back unless a human has edited it since.
2. **"What is the outbox pattern and why use it?"** Record the intent in your own database, committed, before calling the external system. A crash then leaves a trace to recover from instead of an unknown. Combine with idempotent writes for an exactly-once *effect*.
3. **"How do you avoid overwriting a salesperson's change?"** Compare-and-swap: capture the before-image, re-read just before writing (and before rolling back), and refuse with `conflict` if the value moved.
4. **"How do you test failure handling you can't trigger in production?"** A simulator with fault injection (429, 5xx, "wrote but answer lost", a crash between write and record, search lag, human edits) and a named suite of scenarios that runs in CI.
5. **"What happens if two workers pick up the same job?"** Claim with `SELECT ... FOR UPDATE SKIP LOCKED`, move state with a guarded `UPDATE ... WHERE status = old` (only one wins), and keep a UNIQUE (proposal, attempt) on the outbox rows.

## Quiz answers
1. If the intent and the CRM call shared one transaction, a crash would roll the intent back, leaving no trace that a call may have happened. Committing first means the "sending" row survives any crash.
2. It may belong to a worker that is still alive and waiting for HubSpot. Only after `stale_after_s` (60 s) do we treat it as crashed. For creates we also wait past the search delay before checking the marker.
3. Setting a value twice gives the same end state (idempotent). Creating twice makes two tasks. So creates carry a marker, and after an unclear answer we search for it (after waiting past the indexing delay) before creating again.
