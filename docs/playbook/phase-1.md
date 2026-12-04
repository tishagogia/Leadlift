> How to run this phase: tell Claude Code "Start Phase 1, task P1.1". It must do ONE task, then stop, explain in simple words what it did, update docs/PROGRESS.md, and suggest a commit message. It never runs git commit or git push; you commit.

# Phase 1: Skeleton, ingest and audit (about 1.5 weeks)

**Goal:** a running system that safely receives leads and keeps a tamper-evident record. No agent yet.

**You will learn:** database design, idempotent ingestion, hash chains.

**Prompts:**

**P1.1**
```
Plan, then implement: repo structure (src/, tests/, migrations/), docker-compose with Postgres, FastAPI app skeleton with a /health endpoint, ruff, pytest, pre-commit, and a GitHub Actions workflow that runs lint and tests. Add gitleaks secret scanning to pre-commit and CI. Keep it minimal.
```

**P1.2**
```
Using the schema in docs/SPEC.md section 3, write SQLAlchemy models and an Alembic migration for: webhook_events, leads, lead_features, experiments, assignments, agent_runs, proposals, approvals, executions, rollbacks, audit_log, outcomes. Show me the migration SQL before applying. Add database constraints: the UNIQUE keys in the spec, and a trigger that blocks UPDATE and DELETE on audit_log. Write tests that prove the constraints fire.
```

**P1.3** *(adapter interface)*
```
Define a CRMAdapter protocol (get_record, upsert_contact, create_task, create_note, update_properties, archive_object, read_history) with typed Pydantic inputs and outputs. Implement SimCRM (in-memory plus Postgres-backed, with a fault-injection switch for 429, 5xx, and latency) and a HubSpotAdapter using httpx with retry and rate-limit throttling (100 requests/10 s). Write contract tests that run the same suite against SimCRM, and against HubSpotAdapter only when an env flag is set.
```

**P1.4** *(ingest)*
```
Implement the webhook ingest endpoint: verify signature using the scheme recorded in docs/decisions.md, compute dedup_key = sha256(subscription_id, object_id, occurred_at, property, value), insert with ON CONFLICT DO NOTHING, return 200 fast, and process asynchronously into leads (dedupe by email hash). Write tests: replay the same payload 10 times gives one row; out-of-order events are handled; invalid signature gives 401.
```

**P1.5** **[LEARN]** *(audit chain)*
```
[LEARN] Explain a hash chain with a 3-row numeric example and why it is tamper-evident but not tamper-proof. Quiz me with 3 questions. Do NOT write code until I say "go". Then I will write append_audit() and verify_chain() myself; you will review them and add tests including a tampering test.
```

**Done when:** replaying a webhook 10 times creates one lead; editing an audit row is blocked; a verifier detects a tampered row; CI is green.

**Phase report prompt:**
```
Write docs/phase-reports/phase-1.md in simple language: what exists now (diagram in text), the schema in one table, what each test proves, known gaps, and what Phase 2 will build and why it matters. List 5 interview questions this phase prepares me for, with short answers.
```

**Next:** Phase 2 makes writes to the CRM safe.
