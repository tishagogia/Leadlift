> How to run this phase: tell Claude Code "Start Phase 6, task P6.1". It must do ONE task, then stop, explain in simple words what it did, update docs/PROGRESS.md, and suggest a commit message. It never runs git commit or git push; you commit.

# Phase 6: Packaging and pitch (about 1 week)

**Goal:** a project a recruiter can understand in two minutes and a stranger can run in five.

**Prompts:**

**P6.1**
```
Make the project runnable with one docker compose up: Postgres, API, worker, UI, and a seed script that loads synthetic leads and runs the simulator. Add a make demo target that runs the fault-injection table and the confounding chart. Test from a clean clone.
```

**P6.2**
```
Write the README: one-paragraph problem statement, architecture diagram (Mermaid), the three layers, the confounding result with the chart, the fault-test table, quick start, limitations (be explicit that the simulator tests the statistics, not LLM persuasiveness), and links to ADRs. Keep it under 2 pages.
```

**P6.3**
```
Consolidate the decisions into docs/adr/ (one per major choice with context, decision, consequences). Generate docs/job-mapping.md that maps each feature to the job-posting requirements in docs/SPEC.md section 8 with the file and test that proves it.
```

**P6.4**
```
Draft a 2-minute demo script with exact screen steps: lead arrives, agent proposes, I approve, write lands in HubSpot, kill the worker mid-write and recover, rollback, then the confounding chart. Also draft a 150-word pitch message for a hiring manager and a one-page interview cheat sheet from the phase reports.
```

**Done when:** a clean clone runs with one command; the README fits two pages; the demo script fits two minutes.

**Phase report prompt:**
```
Write docs/phase-reports/phase-6.md: final status, honest limitations, what I would build next, and how to explain the project in 30 seconds, 2 minutes, and 10 minutes.
```

---

## How to track progress

After each phase, ask: "Update docs/PROGRESS.md with one line per completed phase and the next phase's first prompt." That gives you a running log of what is done and what is next.

## If you get stuck

- Claude Code is changing code you did not ask about: stop it, say "revert the last change and re-plan," and restate the single goal.
- Something HubSpot-specific fails: run the relevant spike again and check `docs/decisions.md` before changing the design.
- Scope is growing: write an ADR for the new feature and push it to "postponed."
