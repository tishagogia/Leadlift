> How to run this phase: tell Claude Code "Start Phase 2, task P2.1". It must do ONE task, then stop, explain in simple words what it did, update docs/PROGRESS.md, and suggest a commit message. It never runs git commit or git push; you commit.

# Phase 2: Governed execution (about 2 weeks)

**Goal:** nothing reaches the CRM without policy, approval, idempotency and a way back.

**You will learn:** state machines, the outbox pattern, compare-and-swap, failure testing.

**Prompts:**

**P2.1**
```
Plan, then implement the proposal state machine: proposed, approved, executing, applied, rolled_back, rejected, expired, conflict, failed. Enforce legal transitions in one module and write property-based tests (Hypothesis) proving no illegal transition is possible. Every transition appends to audit_log.
```

**P2.2**
```
Implement the policy engine with risk tiers R0 to R3 from docs/SPEC.md. Rules are data (YAML), not code. Add dry-run mode that explains why each proposal got its tier. Tests: each tier, plus attempts to bypass (patch touching owner, lifecycle stage, delete).
```

**P2.3**
```
Implement the approval API and a minimal React UI: list pending proposals, show a before/after diff with the evidence, approve or reject with a reason. Approvals must bind to diff_hash; changing the diff voids the approval; proposals expire after 24h. Tests for stale-diff approval.
```

**P2.4** **[LEARN]**
```
[LEARN] Explain the outbox pattern, at-least-once delivery, and idempotency keys, with a short story of a worker crashing between "call the CRM" and "record the result". Quiz me. Do NOT write code until I say "go".
```

**P2.5**
```
Implement the executor: claim work with SELECT ... FOR UPDATE SKIP LOCKED, record intent in the outbox before any outbound call, preflight re-read comparing current values with before_image (mismatch gives conflict), write using desired-state updates or upsert, read back and assert the post-condition, record the response. Use the marker approach verified in Phase 0 for non-idempotent creates.
```

**P2.6**
```
Implement rollback: property rollback is a compensating proposal applied only if the current value equals the value we wrote (compare-and-swap); otherwise status conflict and never overwrite. Created objects are archived only if the marker matches. Add bulk rollback by run_id in chunks of 100 with a dry-run mode that prints exactly what would change.
```

**P2.7** *(fault injection, the demo centerpiece)*
```
Write the fault-injection test suite against SimCRM:
1. kill the worker between "intent recorded" and "response stored", restart, assert exactly-once effect;
2. replay the same webhook 10 times;
3. return 429 and 5xx mid-batch;
4. change a field between approval and execution, assert conflict;
5. tamper with an audit row, assert the verifier fails.
Add a make target that runs these and prints a readable pass/fail table I can show in a demo video.
```

**P2.8** *(audit reconciliation)*
```
Implement an audit reconciliation job that compares our audit_log writes with HubSpot propertiesWithHistory and reports: writes we logged that never landed, and changes we did not make. Test with a manual edit made in the HubSpot UI.
```

**Done when:** all five fault tests pass in CI; one live approved write appears in HubSpot and rolls back cleanly; a human edit causes a conflict instead of an overwrite.

**Phase report prompt:**
```
Write docs/phase-reports/phase-2.md in simple language: the life of one proposal from creation to rollback (step by step), what each fault test proves, what is still unsafe, and what Phase 3 builds. Add 5 interview questions with answers, including "how do you make a CRM write exactly-once when the API has no idempotency keys?"
```

**Next:** Phase 3 adds the intelligence that creates proposals.
