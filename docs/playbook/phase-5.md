> How to run this phase: tell Claude Code "Start Phase 5, task P5.1". It must do ONE task, then stop, explain in simple words what it did, update docs/PROGRESS.md, and suggest a commit message. It never runs git commit or git push; you commit.

# Phase 5: Data layer and polish (about 1 week)

**Goal:** a warehouse-style layer with dbt and a governed sync back into HubSpot.

**Prompts:**

**P5.1**
```
Add dbt-core with dbt-postgres. Create staging models for leads, assignments, proposals, executions, outcomes, and marts for funnel by arm, response-time distribution, and approval latency. Add dbt tests (unique, not null, relationships) and document the models.
```

**P5.2**
```
Implement a governed sync: one mart field (for example lead_priority_tier) is written to a HubSpot custom property only through the proposal, policy, approval, executor path. Test with a rollback.
```

**P5.3**
```
Build a small dashboard page in the React app: funnel by arm with confidence intervals, response-time distribution, approval latency, and a live fault-test status table. No heavy charting libraries; keep it readable.
```

**Done when:** `dbt test` passes; a mart field lands in HubSpot only after approval and can be rolled back.

**Phase report prompt:**
```
Write docs/phase-reports/phase-5.md in simple language: what dbt adds, how the governed sync works, and what Phase 6 packages. Add 4 interview questions with answers about reverse ETL and warehouse-first design.
```

**Next:** Phase 6 packages the project so strangers can run and judge it.
