# Progress log (Claude's memory; update after every task)

## Current status
- Project name: Leadlift (DECIDED 2026-12-03, see `docs/adr/0001-project-name.md`)
- Phase: 0 in progress; P0.1 done
- HubSpot app type: new-platform static-auth project app (ADR 0002, accepted 2026-12-08), because legacy private apps can no longer be created
- Next action: setup for P0.2 is complete (token works). Tisha commits, then says "Start Phase 0, task P0.2"

## Where we stopped (2026-12-08), in plain words
- **The goal:** Leadlift is a helper for sales teams. When a new lead arrives, an AI suggests a follow-up, a human approves it, the system writes it into HubSpot safely (it can be undone), and then we measure with real statistics whether it actually helped.
- **Done so far:** set up the project and GitHub; wrote the spike checklist (`spikes/README.md`, 7 questions); made a HubSpot account plus an empty test account; installed the HubSpot tool; built a tiny HubSpot app (old method was removed by HubSpot, see ADR 0002); got its key and confirmed it works (HTTP 200); got a free Gemini AI key.
- **Next session starts with:** "Start Phase 0, task P0.2". Claude shows a plan for spikes 1, 2, 3 and 6 (small scripts that test HubSpot with fake contacts) and waits for OK.
- **Lessons from today:** never paste keys in chat; in the editor terminal, pass keys with `$k = Get-Clipboard`; HubSpot's docs and screens change, so check before assuming.

## Completed tasks
| Date | Phase.Task | What was done | Tests | Suggested commit message |
|---|---|---|---|---|
| 2026-12-08 | P0.1 | Spike checklist `spikes/README.md` with 7 questions, pass rules, all PENDING; removed `spikes/.gitkeep` | No code, so no pytest; checked the file lists 7 spikes, all PENDING | `Add Phase 0 spike checklist` |
| 2026-12-03 | Step 0 setup | Read the docs, tested the git commit block, checked folders, added `spikes/.gitkeep` | `git commit` refused by permissions (PASS); no code, so no pytest | `Add project kit and Phase 0 spikes folder` |
| 2026-12-03 | Rename | Project renamed to Leadlift in all searchable files; HubSpot marker is now `[leadlift:<id>]`; ADR 0001 added | Old-name search: only ADR 0001 and the CLAUDE.md Naming line match (PASS; `.env.example` not searched) | `Rename project to Leadlift and add ADR 0001` |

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
