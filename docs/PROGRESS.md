# Progress log (Claude's memory; update after every task)

## Current status
- Project name: Leadlift (DECIDED 2026-12-03, see `docs/adr/0001-project-name.md`)
- Phase: 0 in progress; P0.1 and P0.2 done; **P0.3 half done (paused 2026-12-10)**
- HubSpot app type: new-platform static-auth project app (ADR 0002, accepted 2026-12-08), because legacy private apps can no longer be created
- Next action: resume P0.3 at **step 4c** (see "P0.3 paused" below). Tisha says "Continue P0.3".

## P0.3 paused (2026-12-10): exactly where we are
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
| 2026-12-10 | P0.2 | CRM spikes 1, 2, 3, 6 scripts + helper; results in decisions.md and spikes/README.md | 3 offline pytest PASS; spikes 1, 2, 6 PASS, 3 PARTIAL (indexing delay) | `Add HubSpot CRM spikes 1, 2, 3 and 6 with results` |
| 2026-12-08 | P0.1 | Spike checklist `spikes/README.md` with 7 questions, pass rules, all PENDING; removed `spikes/.gitkeep` | No code, so no pytest; checked the file lists 7 spikes, all PENDING | `Add Phase 0 spike checklist` |
| 2026-12-03 | Step 0 setup | Read the docs, tested the git commit block, checked folders, added `spikes/.gitkeep` | `git commit` refused by permissions (PASS); no code, so no pytest | `Add project kit and Phase 0 spikes folder` |
| 2026-12-03 | Rename | Project renamed to Leadlift in all searchable files; HubSpot marker is now `[leadlift:<id>]`; ADR 0001 added | Old-name search: only ADR 0001 and the CLAUDE.md Naming line match (PASS; `.env.example` not searched) | `Rename project to Leadlift and add ADR 0001` |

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
- [ ] Client secret into `.env` as `HUBSPOT_APP_SECRET` (needed only for P0.3 webhooks; docs say Auth tab > Client credentials, UNVERIFIED for static apps)
- [ ] Tunnel tool (needed only for P0.3)
- [x] Gemini API key in `.env` (2026-12-08; Claude confirmed `.env` exists and is git-ignored, did not read it)
- [ ] ~~Legacy private app~~ NOT POSSIBLE since 2026-10-26 (see decisions.md). Instead: install HubSpot CLI and build a static-auth project app with Claude's help; needs an ADR because SPEC assumed a legacy private app
- [ ] Install a tunnel (cloudflared or ngrok) and read its free-tier terms
- [x] Free Gemini or Groq key (Gemini)
- [ ] Copy `.env.example` to `.env` and fill it in (never commit or paste it)

## Postponed ideas (do not build yet)
- Salesforce / multi-CRM, real email, Clay, multi-tenant auth, RAG, bandits, Snowflake, Kubernetes.
