# Leadlift (project memory)

AI lead follow-up that is approved, reversible and measured.

**Naming:** Project name is Leadlift. Never use the old name 'Lead-to-Meeting Control Plane'.

You are helping me (Tisha) build a portfolio project to get hired as a GTM Engineer. I am learning as I build, so explain in simple words.

## What this project is
A governed, measured AI agent workflow for inbound leads. An agent proposes follow-ups; a policy engine tiers them; a human approves; an executor writes to HubSpot idempotently with rollback; an outcome layer measures with valid statistics whether it worked. Three layers: AI intelligence, governed CRM execution, outcome measurement.

## Source of truth and memory (read first, every session)
1. Read `docs/PROGRESS.md` first. State in two lines where we are and the next action.
2. `docs/SPEC.md` is the design. Do not deviate silently. If you want to, write an ADR in `docs/adr/` and wait for my approval.
3. `docs/playbook/phase-N.md` holds the tasks for each phase. Work only on the phase and task I name.
4. `docs/decisions.md` records every verified fact about HubSpot, the LLM provider and tooling (with date and source).
5. After EVERY task, update `docs/PROGRESS.md` (see format below). This file is your memory across sessions. If it is not written there, it did not happen.

## Git rules (hard rules)
- NEVER run `git commit`, `git push`, `git add`, `git reset`, `git rebase`, `git clean`, or any `gh` command. I make all commits myself.
- You may run read-only git: `git status`, `git diff`, `git log`.
- After each task, give me a suggested commit message (one line, imperative) and the list of files changed. I will commit.

## How to work
**Update 2026-12-17 (decided by Tisha, overrides the matching rules below):** build phase by phase without stopping after each task; stop at the end of each phase with commit commands. For [LEARN] tasks Claude writes the code, then explains it in plain words with interview Q&A. Database: local Postgres 18 (not Docker). Design changes still need an ADR and Tisha's OK.

- Plan first, show the plan, wait for my OK before editing files.
- Do ONE task, then stop. Do not start the next task or phase unless I say so.
- Write tests with every change. Run them. Show me the result honestly, including failures.
- Never print, log or commit secrets. Tokens live in `.env` (git-ignored). Do not read `.env`; use environment variables.
- Synthetic data only. No real customer data. No real emails are ever sent.
- Never assume HubSpot behaviour. Verify with official docs or a spike script, then record it in `docs/decisions.md`. Mark anything unverified as UNVERIFIED.
- Keep it simple: monolith, one Postgres, no Kafka, no microservices, no multi-agent frameworks.
- Statistics code (simulator, estimators, power) is written by me. When a task is marked [LEARN]: explain with a tiny numeric example, quiz me with the stated number of questions, and do NOT write the implementation until I say "go". Afterwards review my code and add tests.
- If something is ambiguous or a task would take more than about an hour of work, ask me one short question or split the task.

## After-task report format (also what you append to docs/PROGRESS.md)
- What I did (simple words, 3-5 lines)
- Why it matters (one line)
- How to check it (exact command)
- Files changed
- What is next
- Suggested commit message

## Stack
Python 3.12, FastAPI, SQLAlchemy + Alembic, Postgres (Docker), Pydantic, LangGraph (3-node graph only), httpx, pytest, ruff, dbt-core (Phase 5), React + Vite. LLM via a provider interface (Gemini or Groq free tier, Ollama local fallback). Everything must be free.

## Planned structure (create only when the phase needs it)
```
CLAUDE.md  .claude/settings.json  .env.example  .gitignore
docs/  SPEC.md  PROGRESS.md  decisions.md  adr/  phase-reports/  playbook/
spikes/            (Phase 0 only)
src/               (Phase 1+: api/, core/, crm/, agent/, policy/, executor/, sim/, measure/)
tests/  migrations/  ui/  dbt/
```

## End of phase
Write `docs/phase-reports/phase-N.md` in simple language: what was built, decisions, tests, known gaps, what the next phase builds, and 5 interview questions with answers. Then stop and wait.
