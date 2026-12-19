# Progress log (Claude's memory; update after every task)

## Current status
- Project name: Leadlift (DECIDED 2026-12-03, see `docs/adr/0001-project-name.md`)
- Phase: 0 in progress; P0.1-P0.3 done; **P0.4 done 2026-12-17 (spike 7 PARTIAL)**. All 7 spikes now have a recorded answer.
- HubSpot app type: new-platform static-auth project app (ADR 0002, accepted 2026-12-08), because legacy private apps can no longer be created
- Spike 7 decision (2026-12-17): **accept PARTIAL**. Format is proven; the 503 "busy" failures become a design rule (async LLM calls, retry, fallback provider, lead processing never waits on the AI). Groq stays an optional later add-on.
- Client secret tab: Tisha does not remember; not recorded. It works (v3 signatures verified), so this item is closed.
- ADR 0003 (DB-first idempotency) **Accepted** by Tisha 2026-12-17.
- **Phase 0 DONE 2026-12-17**; report: `docs/phase-reports/phase-0.md`.
- Working mode changed 2026-12-17 (see CLAUDE.md "Update" line): build phase by phase, Claude writes [LEARN] code and explains after, local Postgres 18.
- **Phase 1 DONE 2026-12-19** (P1.1-P1.5); report: `docs/phase-reports/phase-1.md`. Open: CI green check after Tisha pushes. Phase 1 committed + pushed by Tisha 2026-12-19.
- **Phase 2 code DONE 2026-12-19 (P2.1-P2.8)**; report: `docs/phase-reports/phase-2.md`. Approval UI = plain HTML (ADR 0004, accepted). Live demo 2026-12-19: approved write to HubSpot VERIFIED (sourceId 65796773); demo stopped after rollback dry run, so **still open: live rollback + live conflict** (Tisha reruns `scripts/live_demo.py`; step 0 now offers her the undo of leftover contact 627395566273, with her name as approver; Claude must not approve on her behalf). CI green check also open. **Phase 3 started 2026-12-19 at Tisha's request** while these stay open. Tisha chose (2026-12-19): numpy logistic regression instead of XGBoost+SHAP (ADR 0005, accepted) and to keep LangGraph. numpy + LangGraph grew .venv 136 -> 225 MB (numpy 56, langgraph stack ~33). **Phase 3 code DONE 2026-12-19 (P3.1-P3.4)**; report: `docs/phase-reports/phase-3.md`. Eval gate: baseline 0.995 PASS, degraded prompt 0.700 FAIL (paired diff -0.295, CI -0.330..-0.260). Next: Tisha commits Phase 3, reruns live demo (rollback + conflict), checks CI; then Phase 4 (measurement).
- ~~BLOCKER 2026-12-17: database not set up~~ CLOSED 2026-12-19 (see next lines). Local Postgres 18 service runs, but the `postgres` admin password is unknown (psql: "password authentication failed"; shared laptop, maybe installed by someone else). Note: psql hides typing, that is normal. Options given to Tisha: (a) get the `postgres` password and run the 3 `psql` commands (create role `leadlift` + databases `leadlift`, `leadlift_test`), then add `DATABASE_URL` and `TEST_DATABASE_URL` to `.env`; (b) **switch to Docker Postgres on port 5433** (Claude's recommendation if the password is unknown): Tisha opens Docker Desktop, Claude writes `docker-compose.yml` and env lines. Option (b) would undo the "local Postgres" choice: update CLAUDE.md line + memory.
- Phase 0 + P1.1 commits: DONE and pushed by 2026-12-19 (P1.1 files landed inside `ca691ff`).
- **2026-12-19: option (c) chosen, keep local Postgres 18.** Tisha's Windows user is an admin, so no password is needed: a one-off admin script backs up `pg_hba.conf`, adds a temporary `trust` line for `postgres` on localhost only, creates role `leadlift` (random password, CREATEDB) + databases `leadlift` and `leadlift_test`, restores `pg_hba.conf` (in a `finally` block), writes `DATABASE_URL` / `TEST_DATABASE_URL` into `.env` without printing them, then checks the login. The `postgres` password is unchanged. **DONE 2026-12-19**: Tisha ran it in an admin window; both login checks OK. Claude verified: app settings connect as `leadlift` to `leadlift` (server 18.4), and `pg_hba.conf` has no active `trust` line. **Blocker closed.** Backup copy left at `C:\Program Files\PostgreSQL\18\data\pg_hba.conf.leadlift-backup` (same as the original, harmless). Gotcha: a normal PowerShell is not admin; use `Start-Process powershell -Verb RunAs ...`.

## P0.3 history (paused 2026-12-10, finished 2026-12-17)
Done:
- Code written, 17 offline tests PASS (`python -m pytest spikes -q`): `spikes/spike_04_webhooks/signature.py` (v3 + v1; v1 test matches the HubSpot docs example hash), `app.py` (logs to `spikes/captured_webhooks/webhooks.jsonl`, always answers 200 in this spike), `analyse.py`, `test_signature.py`, `test_app.py`.
- `hubspot-app/src/app/webhooks/webhook-hsmeta.json` (contact creation + propertyChange on lifecyclestage and jobtitle, target `https://fragrance-unthawed-uplifted.ngrok-free.dev/webhooks/hubspot`). `hs project validate` OK; Tisha uploaded; **build #2 SUCCESS and deployed** (so HubSpot accepted a webhooks component on a static-auth app).
- ngrok (v3.39.11, already installed): free account, free static domain `fragrance-unthawed-uplifted.ngrok-free.dev` (auto-given on signup). Authtoken saved. Gotcha: the laptop first had an older ngrok account's token -> ERR_NGROK_320 "domain reserved for another account"; fixed by re-running `ngrok config add-authtoken` with the new account's token.
- `HUBSPOT_APP_SECRET` added to `.env` by Tisha. Still to record: where exactly she found it (Auth tab?).
- Checked: local server and public tunnel both returned `{"ok":true,"secret_configured":true}`.

To resume (steps left):
1. Terminal 1: `python -m uvicorn app:app --app-dir spikes/spike_04_webhooks --port 8000` (from repo root)
2. Terminal 2: `ngrok http 8000 --url https://fragrance-unthawed-uplifted.ngrok-free.dev`
3. Step 4c: in the test account create contact `test+webhook1@example.com` (Webhook Test), then change Job title -> `Tester` and Lifecycle stage -> MQL; wait ~1 min.
4. Claude runs `python spikes/spike_04_webhooks/analyse.py`, then records in decisions.md + spikes/README.md (spikes 4 and 5): signature version actually sent, events count/order, eventId repeats, events per request; static-auth webhook support; where the secret lives; ngrok free-tier limits (Claude looks these up).
5. Archive the test contact afterwards.

## Where we stopped (2026-12-10), in plain words
- **The goal:** Leadlift is a helper for sales teams. When a new lead arrives, an AI suggests a follow-up, a human approves it, the system writes it into HubSpot safely (it can be undone), and then we measure with real statistics whether it actually helped.
- **Done so far:** project setup, spike checklist, HubSpot test account and static-auth app with a working token, Gemini key, and now the 4 CRM spikes (1, 2, 3, 6), which all ran against the test account.
- **Big lessons from P0.2:** (1) HubSpot can return HTTP 200 and silently ignore a change (moving lifecyclestage backwards), so always re-read after a write; (2) search needs ~7 s before a new task/note is findable, so our own database must remember what we created; (3) partial batch failures return HTTP 207, and `objectWriteTraceId` tells us which item failed.
- **Next session starts with:** "Start Phase 0, task P0.3" (webhooks). Before that, install a tunnel (cloudflared or ngrok) and find the app's client secret.
- **For the Phase 0 report / an ADR:** SPEC section on idempotency says "look for the marker before retrying". Spike 3 shows that check alone is not safe because of the indexing delay. Needs an ADR (DB-first idempotency, marker as backup) once Tisha agrees. Rollback design must handle "clear then set" for lifecyclestage.

## Completed tasks
| Date | Phase.Task | What was done | Tests | Suggested commit message |
|---|---|---|---|---|
| 2026-12-19 | P2.3-P2.8 | Approval API + plain-HTML page (ADR 0004); executor (outbox, preflight CAS, read-back, ADR 0003 recovery); rollback as compensating proposal (dry run, bulk by run, lifecycle clear-then-set); 5-scenario fault suite + `scripts/fault_demo.py`; audit reconciliation; `find_by_marker` in CRM adapter; live demo script; Phase 2 report | 147 pytest PASS, 8 live skipped; live contract 16/16; fault demo 5/5; ruff clean | see Phase 2 commit list |
| 2026-12-19 | P2.1-P2.2 | Proposal state machine (one module, guarded UPDATE, audit row per move); policy engine with rules in YAML (R0-R3, deny by default, value rules for lifecycle, no-op reject, explain/dry-run); added PyYAML + Hypothesis (+6 MB in .venv) | 95 pytest PASS (36 new, incl. Hypothesis), 7 live skipped; ruff clean | `Add proposal state machine with property-based tests`; `Add YAML policy engine with risk tiers` |
| 2026-12-19 | P1.2-P1.5 | 12-table schema + Alembic migration with audit trigger; CRMAdapter, SimCRM (fault injection), HubSpotAdapter (retry/throttle, no blind create retry); webhook ingest (v3 signature, content dedup, background processing into leads); hash-chained audit log; Phase 1 report | 59 pytest PASS, 7 live skipped; live HubSpot contract 14/14 PASS; 41 spike PASS; ruff clean | see Phase 1 commits |
| 2026-12-17 | P1.1 | Project skeleton: pyproject (deps, ruff, pytest), `src/leadlift` with FastAPI `/health` and settings (secrets as SecretStr), `.venv`, pre-commit (ruff + gitleaks), GitHub Actions CI (lint, tests with Postgres 18 service, gitleaks). Local Postgres 18 instead of docker-compose (Tisha's choice) | 2 new pytest PASS, 41 spike PASS, ruff clean, all pre-commit hooks PASS | several small commits |
| 2026-12-17 | P0 end | Phase 0 report, ADR 0003 accepted, working-mode update in CLAUDE.md | docs only | several small commits |
| 2026-12-17 | P0.4 | Spike 7: provider interface (Gemini/Groq/Ollama), Pydantic proposal schema, 5 fake leads, 20-call runner; results in decisions.md and spikes/README.md | 41 offline pytest PASS (24 new); live: 14/14 answers valid, 6/20 calls lost to HTTP 503 -> PARTIAL | `Add LLM structured-output spike 7 with provider interface` |
| 2026-12-17 | P0.3 | Webhook spikes 4 and 5 run live; results, v3 algorithm and ngrok free limits in decisions.md and spikes/README.md | 17 offline pytest PASS; live run: 3 requests / 4 events, 3/3 v3 signatures valid | `Record HubSpot webhook spike 4 and 5 results` |
| 2026-12-10 | P0.2 | CRM spikes 1, 2, 3, 6 scripts + helper; results in decisions.md and spikes/README.md | 3 offline pytest PASS; spikes 1, 2, 6 PASS, 3 PARTIAL (indexing delay) | `Add HubSpot CRM spikes 1, 2, 3 and 6 with results` |
| 2026-12-08 | P0.1 | Spike checklist `spikes/README.md` with 7 questions, pass rules, all PENDING; removed `spikes/.gitkeep` | No code, so no pytest; checked the file lists 7 spikes, all PENDING | `Add Phase 0 spike checklist` |
| 2026-12-03 | Step 0 setup | Read the docs, tested the git commit block, checked folders, added `spikes/.gitkeep` | `git commit` refused by permissions (PASS); no code, so no pytest | `Add project kit and Phase 0 spikes folder` |
| 2026-12-03 | Rename | Project renamed to Leadlift in all searchable files; HubSpot marker is now `[leadlift:<id>]`; ADR 0001 added | Old-name search: only ADR 0001 and the CLAUDE.md Naming line match (PASS; `.env.example` not searched) | `Rename project to Leadlift and add ADR 0001` |

### 2026-12-19: Live demo, first try + fixes
- What happened: Tisha ran `scripts/live_demo.py`. It created test contact 627560295105 and proposal 8e9ff116, but the approval page had been opened before the proposal existed (it showed "nothing waiting"), and later visits went to `http://127.0.0.1:8000/` (404). No approve click reached the server, so the script stopped.
- Fixes: `/` now redirects to the approval page; the page refreshes itself every 5 s (not while a reason is being typed); the script waits and re-asks instead of stopping; a new step 0 closes an unfinished earlier demo (rejects its open proposals, archives its fake contact), so 627560295105 is archived on the next run.
- Tests: 149 pass (2 new: redirect + auto-refresh, demo tidy-up with SimCRM).
- Note: Phase 2 commits landed as 3 commits (the approval/executor/rollback files are inside `404d1e7`), and they are pushed.
- Files changed: `scripts/live_demo.py`, `src/leadlift/api/proposals.py`, `src/leadlift/api/static/approvals.html`, `tests/test_approvals.py`, `tests/test_live_demo_tidy.py`, `docs/PROGRESS.md`
- Suggested commit message: `Make approval page refresh itself and live demo wait for approval`

### 2026-12-19: P2.3 to P2.8 (rest of Phase 2)
- What I did: Tisha chose a plain-HTML approval page (ADR 0004). Built the approval API + page (diff-bound, 24 h expiry, reasons for R2 and rejections); the executor (outbox row before every CRM call, re-check HubSpot before writing, read back after, safe recovery after crashes or lost answers); rollback as a compensating proposal that never overwrites a human edit (plus dry run and bulk by run); the five fault-injection scenarios with a printable table; and reconciliation of our audit log against HubSpot history. P2.4 [LEARN] explanation + quiz are in the phase report.
- Why it matters: this is the "approved, reversible" part of Leadlift's promise, proven by failure tests.
- How to check it: `.venv\Scripts\python -m pytest` (147 pass) and `.venv\Scripts\python scripts/fault_demo.py` (5/5)
- Files changed: `docs/adr/0004-plain-html-approval-ui.md`, `src/leadlift/governance/proposals.py`, `policy.py`/`policy.yaml` (rollback action), `src/leadlift/api/proposals.py`, `src/leadlift/api/static/approvals.html`, `src/leadlift/api/app.py`, `src/leadlift/execution/` (`__init__`, `executor.py`, `rollback.py`, `reconcile.py`), `src/leadlift/crm/` (`base.py`, `sim.py`, `hubspot.py`: marker search, nth-call faults), `tests/` (`exec_helpers.py`, `test_approvals.py`, `test_executor.py`, `test_rollback.py`, `test_fault_suite.py`, `test_reconcile.py`, `test_crm_contract.py`), `scripts/fault_demo.py`, `scripts/live_demo.py`, `Makefile`, `pyproject.toml`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `docs/decisions.md`, `docs/phase-reports/phase-2.md`, `docs/PROGRESS.md`
- What is next: Tisha commits + pushes, runs the live demo, checks CI; then Phase 3.

### 2026-12-19: P2.1 state machine + P2.2 policy engine
- What I did: (P2.1) `src/leadlift/governance/states.py` is now the only code that changes a proposal's status. It allows only the 9 SPEC moves (e.g. proposed->approved->executing->applied->rolled_back), refuses everything else, uses `UPDATE ... WHERE status = old` so two workers can't both move one proposal, and writes an audit row for every move. (P2.2) `policy.yaml` + `policy.py`: every proposed change gets R0-R3 with reasons; unknown actions/properties are blocked (deny by default); upper-case names, mixing a harmless field with an owner change, backwards or customer-stage lifecycle moves, clearing lifecycle, and too-big patches can't sneak through; a patch that changes nothing is rejected.
- Why it matters: the AI can only suggest; these two modules decide what is even allowed to happen.
- How to check it: `.venv\Scripts\python -m pytest tests/test_states.py tests/test_policy.py`
- Files changed: `src/leadlift/governance/` (`__init__.py`, `states.py`, `policy.py`, `policy.yaml`), `tests/test_states.py`, `tests/test_policy.py`, `pyproject.toml` (pyyaml, hypothesis, package data), `.gitignore` (`.hypothesis/`), `docs/PROGRESS.md`
- Space: PyYAML + Hypothesis added 6 MB to `.venv` (128 -> 134 MB). Both free.
- What is next: Tisha picks the approval-UI option, then P2.3.
- Suggested commit messages: `Add proposal state machine with property-based tests`; `Add YAML policy engine with risk tiers`

### 2026-12-19: Phase 1, P1.2 to P1.5 (built in one go, per the 2026-12-17 working mode)
- What I did: (P1.2) the 12 tables from SPEC as SQLAlchemy models plus the first Alembic migration; the database itself enforces the UNIQUE keys and allowed values, and a trigger blocks UPDATE/DELETE on `audit_log`. (P1.3) one CRM interface with two versions: SimCRM (in memory, copies HubSpot quirks, can fake 429/5xx/slow answers) and HubSpotAdapter (real API, retries, throttle, never blindly retries a create). The same contract tests passed on both, including live on the test account. (P1.4) `POST /webhooks/hubspot`: checks the v3 signature, stores each event once, answers fast, then turns events into leads in the background. (P1.5) the hash-chained audit log with a verifier; Claude wrote it (working-mode rule), explanation + quiz in the phase report.
- Why it matters: Leadlift can now safely receive leads (no duplicates, no fakes) and keep a history nobody can secretly edit.
- How to check it: `.venv\Scripts\python -m pytest` (59 pass, 7 skipped); live: `$env:LEADLIFT_LIVE_HUBSPOT="1"; .venv\Scripts\python -m pytest tests/test_crm_contract.py`
- Files changed: `alembic.ini`, `migrations/` (env, template, `0001_initial_schema.py`), `docs/schema-0001.sql`, `src/leadlift/db/`, `src/leadlift/crm/`, `src/leadlift/ingest/`, `src/leadlift/audit/`, `src/leadlift/api/app.py`, `src/leadlift/core/config.py`, `tests/conftest.py`, `tests/test_db_constraints.py`, `tests/test_crm_contract.py`, `tests/test_crm_faults.py`, `tests/test_ingest.py`, `tests/test_audit_chain.py`, `pyproject.toml`, `docs/decisions.md`, `docs/phase-reports/phase-1.md`, `docs/PROGRESS.md`
- Lessons: Postgres 18 has `uuidv7()` built in; HubSpot behaviour matched SimCRM in all 7 contract tests; a commit run while other files are staged takes all of them (Tisha's "Ignore egg-info" commit also holds the P1.1 skeleton, pre-commit and CI files; fine, just not split).
- Known gaps: see the phase report (no sweeper for pending events, CRM call inside a DB transaction, SimCRM not Postgres-backed yet, plain SHA-256 email hash, audit tail/TRUNCATE).
- What is next: Tisha commits + pushes, checks CI is green; then "Start Phase 2, task P2.1".
- Suggested commit messages: see the end-of-phase command list.

### 2026-12-17: P0.4 LLM spike (7)
- What I did: built a small "provider interface" (one function, three plug-ins: Gemini, Groq, Ollama), a Pydantic schema for one follow-up proposal, and 5 fake leads. Called Gemini's free model 20 times. Every answer that came back was valid, but 6 calls failed because Gemini was "busy" (HTTP 503), even after waiting 30 s and retrying. Gemini's API had changed (new "Interactions" endpoint), so I checked the docs and made one probe call first.
- Why it matters: the AI layer can be trusted on format, but not on being available, and not on making CRM-safe choices (it suggested a backwards lifecycle move).
- How to check it: `python -m pytest spikes -q` (offline); live: `python spikes/spike_07_llm/run.py`
- Files changed: `spikes/spike_07_llm/schema.py`, `leads.py`, `providers.py`, `run.py`, `test_spike07_llm.py` (all new), `.gitignore`, `docs/decisions.md`, `spikes/README.md`, `docs/PROGRESS.md`
- Lessons: Gemini does not enforce string lengths (Pydantic must); free tier can be "busy" for minutes, so LLM calls must be async with retries and a fallback; policy must check property values, not only names; free-tier prompts may be used by Google, so synthetic data only. Groq/Ollama not run live (no key; no disk space for a model).
- What is next: Tisha decides on spike 7, then Phase 0 report
- Suggested commit message: `Add LLM structured-output spike 7 with provider interface`

### 2026-12-17: P0.3 Webhook spikes (4 and 5)
- What I did: started the receiver and the ngrok tunnel; Tisha created a test contact and changed its job title and lifecycle stage in HubSpot. HubSpot sent 3 requests with 4 events to the laptop, all signed with v3, and our code verified every signature. I recorded the results, the v3 algorithm, what the docs say (and do not say) about duplicates and retries, and ngrok's free-plan limits. Test contact archived by Tisha.
- Why it matters: Leadlift can now hear about new leads and changes in real time, and can reject fake requests.
- How to check it: `python -m pytest spikes -q` (offline); live rerun steps are in `spikes/README.md` under Spike 4.
- Files changed: `docs/decisions.md`, `spikes/README.md`, `docs/PROGRESS.md`
- Lessons: `eventId` is not guaranteed unique (docs), so dedupe on several fields; one request can carry several events; HubSpot adds its own `lifecyclestage=lead` event on create; retry/order guarantees are UNVERIFIED (docs page behind login); ngrok free = 20k requests/month, fine for dev only.
- What is next: P0.4 (spike 7, LLM JSON)
- Suggested commit message: `Record HubSpot webhook spike 4 and 5 results`

### 2026-12-10: P0.2 CRM spikes
- What I did: wrote a small helper (`spikes/_hubspot.py`) that reads the token from `.env` and blanks it out of everything printed, plus 4 scripts that talk to the HubSpot test account with fake contacts and clean up afterwards. Spike 1 (create/read/batch update) PASS. Spike 2 (history) PASS, but found that moving lifecyclestage backwards is silently ignored (fix: clear, then set). Spike 3 (task/note marker) PARTIAL: works with only contacts scopes, but search needs ~7 s to find new items. Spike 6 (objectWriteTraceId) PASS: it labels each result and error in a batch, but is not saved on the record.
- Why it matters: rollback and "never create duplicates" now rest on tested facts instead of guesses.
- How to check it: `python -m pytest spikes -q` (offline), then `python spikes/spike_01_contacts.py` (and 02, 03, 06) for the live runs.
- Files changed: `spikes/_hubspot.py`, `spikes/test_hubspot_helper.py`, `spikes/spike_01_contacts.py`, `spikes/spike_02_history.py`, `spikes/spike_03_marker.py`, `spikes/spike_06_trace_id.py` (all new), `spikes/README.md`, `docs/decisions.md`, `docs/PROGRESS.md`
- What is next: P0.3 webhooks (spikes 4 and 5)
- Suggested commit message: `Add HubSpot CRM spikes 1, 2, 3 and 6 with results`

### 2026-12-08: P0.1 Spike checklist
- What I did: wrote `spikes/README.md`, a checklist of the 7 Phase 0 questions. Each has a plain-words question, what "pass" means, which task builds it (P0.2/P0.3/P0.4), a planned script name, and empty notes. All results start as PENDING. Removed `spikes/.gitkeep` because the README now keeps the folder in git. Tisha asked Claude to choose the spike 7 pass mark: 19 of 20 valid JSON answers (95%).
- Why it matters: we agree on what "works" means before testing, so results are honest.
- How to check it: open `spikes/README.md`; the summary table has 7 rows, all PENDING.
- Files changed: `spikes/README.md` (new), `spikes/.gitkeep` (deleted), `docs/PROGRESS.md`
- What is next: manual steps (HubSpot accounts, private app token, tunnel, LLM key, `.env`), then P0.2
- Suggested commit message: `Add Phase 0 spike checklist`

### 2026-12-03: Rename to Leadlift
- What I did: changed the titles in CLAUDE.md and SPEC.md, added the tagline and Naming line, changed the HubSpot marker in SPEC.md and the Phase 0 playbook, and wrote ADR 0001. Tisha approved the plan and the marker change, and created the GitHub repo `Leadlift`.
- Why it matters: one consistent name before any code, database or HubSpot record uses it.
- How to check it: search for the old name in CLAUDE.md, docs, .claude, .gitignore and spikes; only ADR 0001 and the CLAUDE.md Naming line should match.
- Files changed: `CLAUDE.md`, `docs/SPEC.md`, `docs/playbook/phase-0.md`, `docs/adr/0001-project-name.md`, `docs/PROGRESS.md`
- What is next: rename the folder, `git init`, first commit, manual steps, then P0.1
- Suggested commit message: `Rename project to Leadlift and add ADR 0001`

### 2026-12-03: Step 0 setup
- What I did: tried `git commit --allow-empty -m test` once through the Bash tool; the permission system refused it. Confirmed the Phase 0 folders exist (`docs/adr`, `docs/phase-reports`, `docs/playbook`, `spikes`). Added `spikes/.gitkeep` because git does not track empty folders. Phase 1+ folders were deliberately not created.
- Why it matters: only Tisha makes commits, and the folder is ready for the spikes.
- How to check it: `ls -A spikes` (shows `.gitkeep`)
- Files changed: `spikes/.gitkeep`, `docs/PROGRESS.md`
- What is next: manual steps below, then P0.1
- Suggested commit message: `Add project kit and Phase 0 spikes folder`

## Open questions / blockers
- The deny rules in `.claude/settings.json` name only the Bash tool. Commits through other tools (for example PowerShell) or other spellings (for example `git -C . commit`) are UNVERIFIED. CLAUDE.md still forbids them.
- `.env.example` exists, but a read that included it was denied and the rule `Read(./.env.*)` covers it, so Claude has not checked its contents.

## Things I must do by hand
- [x] Create the GitHub repo `Leadlift`
- [x] Rename the local folder to `leadlift`
- [ ] Check `.env.example` for the old name (Claude cannot read it)
- [x] `git init`, first commit and push (2026-12-04)
- [x] HubSpot account + developer test account `leadlift-test` (2026-12-08, active)
- [x] HubSpot CLI 8.20.0 installed and logged in to the test account (name `leadlifttest`, type DEVELOPER_TEST, default) on 2026-12-08. Login is stored in `~/.hscli/config.yml`, outside the repo. Tip: in an editor terminal the hidden key prompt garbles pasted keys; use `$k = Get-Clipboard` then `hs account auth --personal-access-key $k`. Two personal access keys were exposed in chat during setup and were regenerated.
- [x] HubSpot app project created in `hubspot-app/` (platform 2026.09, private, static auth, scopes: oauth + contacts read/write), validated, uploaded and deployed to `leadlifttest` on 2026-12-08 (build 1, deploy 1). Uploading straight to the DEVELOPER_TEST account worked.
- [x] App installed in `leadlifttest`; access token in `.env` as `HUBSPOT_TOKEN` (2026-12-08). Token is on the app's **Distribution** tab after "Install now" (not an Auth tab). Check: GET /crm/v3/objects/contacts?limit=1 returned HTTP 200.
- [x] Client secret into `.env` as `HUBSPOT_APP_SECRET` (done; verified 2026-12-17 by valid v3 signatures). Still to note: which tab it was on.
- [x] Tunnel tool: ngrok free, static domain `fragrance-unthawed-uplifted.ngrok-free.dev` (2026-12-10)
- [x] Gemini API key in `.env` (2026-12-08; Claude confirmed `.env` exists and is git-ignored, did not read it)
- [ ] ~~Legacy private app~~ NOT POSSIBLE since 2026-10-26 (see decisions.md). Instead: install HubSpot CLI and build a static-auth project app with Claude's help; needs an ADR because SPEC assumed a legacy private app
- [x] Install a tunnel and read its free-tier limits (ngrok; limits in decisions.md 2026-12-17; terms of service not read)
- [x] Free Gemini or Groq key (Gemini)
- [ ] Copy `.env.example` to `.env` and fill it in (never commit or paste it)

## Postponed ideas (do not build yet)
- Salesforce / multi-CRM, real email, Clay, multi-tenant auth, RAG, bandits, Snowflake, Kubernetes.

### Phase 3 (P3.1-P3.4) - 2026-12-19
- What I did: Built 200 synthetic leads with conflicting sources and enrichment that records where each value came from. Added a points rubric (v1), a small numpy model (v2) and YAML routing. Built a 3-step LangGraph agent whose drafts become normal Phase 2 proposals (template fallback if Gemini fails), with a record/replay LLM cache, and a worker loop. Added a frozen 40-lead golden set, 5 checks, a paired-bootstrap gate in CI, and a degraded prompt that the gate blocks.
- Why it matters: the AI layer proposes but never acts alone, and a worse prompt cannot get through CI unnoticed.
- How to check it: `pytest` (198 passed, 8 skipped) and `python scripts/eval_gate.py` (PASS), then `python scripts/eval_gate.py --prompt draft_degraded` (FAIL, exit code 1).
- Files changed: `src/leadlift/intel/*`, `src/leadlift/agent/*`, `src/leadlift/worker.py`, `scripts/{make_fixtures,train_scoring,eval_gate}.py`, `data/{fixtures,golden,evals,llm_cache}/`, `tests/test_{intel,agent,worker}.py`, `docs/{rubric.md,adr/0005-numpy-logistic-scoring.md,phase-reports/phase-3.md,decisions.md,PROGRESS.md}`, `pyproject.toml`, `.github/workflows/ci.yml`, plus the uncommitted Phase 2 demo fixes.
- What is next: Tisha commits; live demo rollback + conflict; CI green; Phase 4.
- Suggested commit message: Add Phase 3 AI layer: enrichment, scoring, LangGraph agent and eval gate
