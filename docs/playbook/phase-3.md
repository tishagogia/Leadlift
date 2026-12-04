> How to run this phase: tell Claude Code "Start Phase 3, task P3.1". It must do ONE task, then stop, explain in simple words what it did, update docs/PROGRESS.md, and suggest a commit message. It never runs git commit or git push; you commit.

# Phase 3: Intelligence (about 1.5 weeks)

**Goal:** enrich, score, route and draft, with a regression gate that blocks a worse agent.

**You will learn:** structured LLM output, evaluation sets, regression testing for AI.

**Prompts:**

**P3.1**
```
Create synthetic lead fixtures (200 fake leads with company size, industry, source, title, notes) and an enrichment step that attaches fields with provenance (source, timestamp, confidence). Add deliberate conflicts between sources and a rule for resolving them, recorded in the lead's features.
```

**P3.2**
```
Implement scoring v1 as a transparent rubric (points per factor, published in docs/rubric.md) returning score plus reasons. Then train a small XGBoost model v2 on simulated history and add SHAP reasons. Compare v1 and v2 in a short notebook-free script. Routing rules (nurture, SDR, AE, SLA) are data, not code.
```

**P3.3**
```
Implement a 3-node LangGraph workflow: enrich, score_route, draft_propose. The last node outputs a Pydantic-validated proposal list (create_task, add_note, set_lead_status). Add a record/replay cache for LLM calls keyed by prompt hash so CI is deterministic and free. Trace each run into agent_runs.
```

**P3.4**
```
Create a frozen golden set of 40 leads with deterministic checks: schema valid; every personalised claim appears in the enrichment fields; no forbidden phrases; routing matches expected. Implement an eval runner and a regression gate: compare candidate vs baseline with a paired bootstrap and fail CI on regression. Then deliberately degrade the prompt and show CI blocking it.
```

**Done when:** CI fails on a deliberately degraded prompt and passes on the good one; every proposal passes through the Phase 2 policy and approval path.

**Phase report prompt:**
```
Write docs/phase-reports/phase-3.md in simple language: how a lead becomes a proposal, how scoring reasons are produced, what the eval gate catches and what it cannot, and what Phase 4 builds. Add 5 interview questions with answers, including "how do you test an LLM feature for regressions?"
```

**Next:** Phase 4 measures whether any of this changes outcomes.
