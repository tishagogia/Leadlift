# Leadlift: Technical Scope and Phased Plan

AI lead follow-up that is approved, reversible and measured.

Status: scope draft for approval. No project code has been written. The only code run so far is a throwaway methodology check (`sim.py`), whose results are quoted in section 5.

---

## 1. The smallest MVP that still shows all three layers

**One sentence:** an inbound lead arrives, an agent proposes a follow-up, a human approves a governed write into HubSpot, and the system measures, with a statistically valid method, whether that follow-up changed meeting rate.

**The slice (one lead, one agent, one approved write, one measured outcome):**

1. Lead arrives (HubSpot webhook in live mode, simulator in sim mode).
2. Lead is assigned to an experiment arm *before* the agent runs (control or treatment).
3. Enrichment, score and route (rules plus one small model).
4. Treatment arm only: the agent drafts a first-touch email and proposes CRM changes (create task, set lead status, add note).
5. Policy engine tiers each proposed change; a human approves in a small UI.
6. Executor writes to the CRM with idempotency, read-back verification and a stored before-image.
7. Outcome (meeting booked) is recorded.
8. Analysis job reports the effect with a confidence interval and diagnostics.

**The three layers in the slice**

| Layer | Minimum that counts |
|---|---|
| AI intelligence | enrichment, score with reasons, route, one structured-output agent with a golden-set regression gate |
| Governed CRM execution | proposal state machine, risk tiers, diff-bound approval, hash-chained audit log, idempotent execute, compare-and-swap rollback |
| Outcome measurement | randomised holdout, simulator with known truth, 3 estimators plus diagnostics, power calculator |

**Two modes, one code path.** A `CRMAdapter` interface has two implementations: `SimCRM` (thousands of synthetic leads, used for statistics) and `HubSpotAdapter` (about 50 synthetic contacts in a developer test account, used for the live demo). This is what lets you run real-looking governance and statistically meaningful measurement at zero cost.

**Do not send real emails.** The "follow-up" is a drafted email stored as a note plus a task in HubSpot. This avoids cost, compliance and deliverability issues, and the demo loses nothing.

---

## 2. HubSpot verification (official documentation)

| Item | What the docs say | Impact |
|---|---|---|
| Cost | Developer test accounts are free, up to 10 per account, with a 90-day trial of many Enterprise features. They expire after 90 days with no API calls; renew by making an API call. <https://developers.hubspot.com/docs/getting-started/account-types> | Zero cost. Set a weekly keep-alive call. |
| Rate limits | Private apps on Free/Starter: 100 requests per 10 seconds per app, 250,000 per day per account. Developer test accounts are not mentioned on that page. <https://developers.hubspot.com/docs/developer-tooling/platform/usage-guidelines> | Fine for ~50 live contacts. Throttle anyway. |
| Batch size | Batch operations are limited to 100 records per request. <https://developers.hubspot.com/docs/api-reference/latest/crm/objects/contacts/guide> | Chunk bulk rollback in 100s. |
| Webhooks | Target URL must be public HTTPS. Failed deliveries are retried up to 10 times over 24 hours. Events can arrive in any order and duplicates are possible. `eventId` is documented as not guaranteed unique. Up to 1,000 subscriptions per app. <https://developers.hubspot.com/docs/api-reference/latest/webhooks/guide> | You must dedupe and order-tolerate yourself. Needs a free tunnel (not verified; check terms) or a polling fallback. |
| Webhook creation noise | Community reports that creating a contact fires a creation event plus propertyChange events for each populated property. | Dedupe by object plus content, not by event type. |
| Private-app webhooks | Legacy private apps manage subscriptions in settings only, not via API, and project-built legacy private apps do not support webhook subscriptions. <https://developers.hubspot.com/docs/apps/legacy-apps/private-apps/create-and-edit-webhook-subscriptions-in-private-apps> | A page in the new-platform docs shows webhook config for project apps. **Phase 0 spike must settle which path works on your account.** |
| Signature | Header `X-HubSpot-Signature` is a SHA-256 of app secret plus raw body. The page gives no replay-window guidance. | I did **not** verify the v3 signature scheme. Read the request-validation article in Phase 0. |
| Idempotency | The usage-guidelines page does not address idempotency or duplicates. Contacts can be upserted by `idProperty` (email or a unique custom property). `hs_object_id` cannot be used for upsert. | HubSpot gives you no idempotency keys. You build them. |
| History | `propertiesWithHistory` returns prior property values. | Use for audit reconciliation, not as your rollback source. |
| Write tracing | The batch upsert reference shows an `objectWriteTraceId` field. | Semantics unverified. Test in Phase 0. |
| Native governance | HubSpot added approval review for AI writes (March 2026 release, per a third-party write-up). A practitioner post says HubSpot restores changes for 14 days and property restrictions do not apply to API writes. | Your layer is not "approvals exist." It is cross-system diffing, tiered policy, drift-safe rollback and measurement. |

**Other free-tier facts**
- LLM: Gemini and Groq both have free tiers without a card, but limits change often, and Google's free tier may use prompts for training. Never send real customer data. Ollama is the offline fallback.
- Langfuse is MIT-licensed and free to self-host with Docker Compose, but Compose has no HA or backups and runs ClickHouse, Redis and MinIO. It is heavy for a laptop; make it optional.
- GitHub Actions is free for public repositories (not re-verified here).

---

## 3. Architecture

```
HubSpot dev test account / SimCRM
        | webhook (HTTPS)
        v
 FastAPI ingest --> webhook_events (dedupe) --> leads
        |
        v
 Assignment service (deterministic hash, logs propensity)
        |
        v
 Pipeline (LangGraph, 3 nodes): enrich -> score/route -> draft+propose
        |
        v
 Policy engine --> proposals (tiered) --> Approval UI (React)
        |
        v
 Executor (outbox, idempotency, preflight drift check, read-back)
        |                       |
        v                       v
   CRMAdapter             audit_log (hash chain)
        |
 Outcomes ingest --> outcomes
        |
 dbt marts (Postgres) --> Analysis (estimators + diagnostics) --> report/UI
```

**Stack (all free):** Python 3.12, FastAPI, SQLAlchemy + Alembic, Postgres in Docker, LangGraph, Pydantic, dbt-core (dbt-postgres), numpy/scipy, xgboost/shap, React + Vite, pytest, Docker Compose, GitHub Actions (public repo).

**Deliberately a monolith.** One FastAPI app, one worker process, one Postgres. No Kafka, no microservices.

### Database schema (Postgres)

| Table | Key columns |
|---|---|
| `webhook_events` | id, hubspot_event_id, subscription_id, object_id, occurred_at, received_at, raw jsonb, **dedup_key UNIQUE** (sha256 of subscription, object, occurred_at, property, value), processed_at |
| `leads` | id, external_id, email_hash UNIQUE, source, received_at, hubspot_contact_id, status |
| `lead_features` | lead_id, enrichment jsonb (with provenance per field), score, score_version, reasons jsonb |
| `experiments` | id, name, hypothesis, unit, arms jsonb, assignment_salt, holdout_pct, analysis_plan jsonb, preregistered_at, status |
| `assignments` | experiment_id, lead_id, arm, propensity, assigned_at; UNIQUE(experiment_id, lead_id) |
| `agent_runs` | id, lead_id, graph_version, model, prompt_hash, status, trace jsonb, tokens, started/finished |
| `proposals` | id, run_id, lead_id, action_type, target_object, target_id, patch jsonb, before_image jsonb, diff_hash, risk_tier, status, **idempotency_key UNIQUE**, expires_at, policy_decision jsonb |
| `approvals` | id, proposal_id, actor, decision, reason, diff_hash, decided_at |
| `executions` | id, proposal_id, attempt, request_hash, response jsonb, http_status, status, trace_id, started/finished |
| `rollbacks` | id, execution_id, mode (dry_run/apply), status, conflict_fields jsonb |
| `audit_log` | id bigserial, ts, actor_type, actor_id, event_type, entity, entity_id, payload jsonb, prev_hash, hash. Append-only (trigger blocks UPDATE/DELETE). |
| `outcomes` | lead_id, event (meeting_booked, sql, won), occurred_at, source |
| `sim.*` (separate schema) | sim_runs, sim_leads including **hidden true effect columns** that estimators cannot read |

### Exact workflow (state machine)

`proposed -> approved -> executing -> applied -> (rolled_back)`, with side states `rejected`, `expired`, `conflict`, `failed`.

1. **Ingest.** Verify signature, insert raw event with `ON CONFLICT DO NOTHING` on `dedup_key`, return 200 within the 5-second window, process asynchronously.
2. **Assign.** `arm = f(hash(salt, lead_id))`, stored with its propensity, **before** any agent action.
3. **Enrich/score/route.** Fixtures and free public sources; every field carries provenance.
4. **Draft/propose.** Treatment arm only. Agent output must pass a Pydantic schema.
5. **Policy.** R0 low-risk reversible (create note or task): auto-apply, still audited. R1 property writes: approval. R2 owner or lifecycle changes: approval plus written reason. R3 deletes, merges, customer-stage changes: blocked.
6. **Approve.** Approval is bound to `diff_hash`; any change to the diff voids it. Proposals expire after 24 hours.
7. **Execute.** Preflight re-read; compare current values with `before_image`; mismatch gives `conflict` and a re-proposal. Write; read back; assert post-condition; record.
8. **Outcome and analysis** as above.

---

## 4. Approval, audit, idempotency, rollback

**Approval.** Actor identity on every decision; diff-bound; expiring; rejection reasons are stored and later used as eval data.

**Audit.** Hash chain: `hash = sha256(prev_hash || canonical_json(row))`. A verifier job recomputes the chain and fails loudly on tampering. A second job reconciles your log against HubSpot `propertiesWithHistory` and flags writes you did not log (third-party edits) or logged writes that never landed.

**Idempotency, three layers**
1. *Inbound:* content-based `dedup_key`, because `eventId` is not guaranteed unique and delivery order is arbitrary.
2. *Internal:* `proposals.idempotency_key = sha256(proposal_id, diff_hash)` UNIQUE; workers claim rows with `SELECT ... FOR UPDATE SKIP LOCKED`; a transactional **outbox** records intent before any outbound call.
3. *Outbound:* prefer desired-state writes ("set X to Y") which are naturally idempotent; contact upserts by unique property; for non-idempotent creates (tasks, notes), embed a marker such as `[leadlift:<proposal_id>]` and look for it before retrying. **Spike this in Phase 0**, since I did not verify that HubSpot can search task bodies for a marker.

**Rollback**
- Before-image is captured at proposal time and re-captured at preflight.
- Property rollback is a **compensating proposal** (goes through policy and audit). It applies only if the current value equals the value we wrote (compare-and-swap). If a human edited the field since, status becomes `conflict` and the system never overwrites.
- Created objects are archived only if the marker matches.
- Bulk rollback by `run_id` or time window, in chunks of 100, with a dry-run mode that prints exactly what would change.
- No rollback of a rollback (keeps the model simple and explainable).

**Fault-injection tests (these are your demo and your credibility)**
- Kill the worker between "intent recorded" and "response stored", restart, assert exactly-once effect.
- Replay the same webhook 10 times.
- Return HTTP 429 and 5xx mid-batch.
- Edit a field in HubSpot between approval and execution; assert `conflict`.
- Tamper with an audit row; assert the verifier fails.

---

## 5. Statistically defensible simulation and evaluation

**Honest framing.** The simulator tests the statistical machinery. It cannot prove that an LLM-written email persuades anyone. Say this in the README.

**Design**
- Data-generating process with a **latent intent** variable that is not visible to estimators. Intent raises both conversion and the chance of a fast reply (the confounder).
- **Rep availability** (on shift or not) shifts reply speed but not conversion (the instrument).
- Treatment effect is heterogeneous; true ATE and complier effect (LATE) are computed from potential outcomes.
- Primary evidence: **randomised holdout** on a fraction of leads. Secondary: observational data analysed with an **instrumental-variable** estimator, shown next to naive and covariate-adjusted estimates.

**Results of the methodology check I ran** (400,000 simulated leads, baseline meeting rate 4.1%, seed 7; script: `sim.py`):

| Estimator | Estimate | Truth |
|---|---|---|
| Naive difference in means | +3.54 pp | ATE +1.51 pp |
| Adjusted for observed covariates | +3.23 pp | ATE +1.51 pp |
| IV (rep on shift), 95% CI | +1.26 pp [+0.87, +1.71] | LATE +1.22 pp |
| Randomised holdout, n=60,000 | +1.42 pp [+1.11, +1.73] | ATE +1.51 pp |
| Randomised holdout, n=3,000 | +1.24 pp [-0.17, +2.66] | ATE +1.51 pp |
| Randomised holdout, n=750 | +0.95 pp [-1.72, +3.63] | ATE +1.51 pp |

Reading it: the naive and adjusted estimates overstate the effect by more than 2x. IV and randomisation recover it. Small samples cannot detect a 1.5 pp effect.

**Power (two-sided alpha 0.05, 80% power, per arm):**

| Baseline | Detect +1 pp | +2 pp | +3 pp |
|---|---|---|---|
| 5% | 8,158 | 2,213 | 1,059 |
| 8% | 12,208 | 3,213 | 1,499 |

**Peeking:** in 3,000 A/A simulations, one look gave a 5.0% false-positive rate; ten looks gave 19.3%. The system must pre-register the analysis plan (fixed horizon, or an alpha-spending rule) and refuse to report an effect before the horizon.

**Required validation suite**
- Bias and coverage: 1,000 repeated simulations; 95% intervals must cover truth about 95% of the time.
- Placebo (A/A) test: no effect should be found.
- Sample-ratio-mismatch check on assignments.
- Balance table and overlap check for any weighting estimator.
- Instrument diagnostics: first-stage strength; report a warning when weak.
- **Adversarial DGPs where assumptions break** (weak instrument; rep availability directly affects conversion). The report must show the estimator failing or warning. This answers "of course it works on your own simulation."
- Cross-check estimators against an independent library (statsmodels or linearmodels, causalml).
- Optional external check on a public randomised dataset (the Criteo uplift benchmark of about 14 million rows from a real randomised test), in Phase 5. I have not downloaded or checked its terms.

**Agent-quality evaluation (separate from causal estimation)**
- Frozen golden set of leads; deterministic checks (schema valid, no claims absent from enrichment, no forbidden phrases).
- Record/replay cache for LLM outputs so CI runs are deterministic and free.
- Candidate-versus-baseline comparison with a paired bootstrap; CI fails if the candidate regresses.
- In simulation, map "agent quality" to the treatment effect and show the gate blocking a degraded agent.

---

## 6. Build from scratch versus use existing

| Build yourself (this is the portfolio) | Use existing |
|---|---|
| Proposal/approval state machine and policy engine | FastAPI, SQLAlchemy, Alembic, Pydantic |
| Hash-chained audit log plus verifier plus HubSpot reconciliation | LangGraph (keep to a 3-node graph) |
| Outbox, idempotency, preflight drift check, CAS rollback | dbt-core |
| Assignment service with logged propensity | xgboost, shap |
| Simulator with hidden truth and adversarial modes | statsmodels/linearmodels, causalml (cross-checks only) |
| Estimators (difference in means, IPW, IV) written by hand, then cross-checked | React/Vite, pytest, Docker Compose |
| Power calculator and pre-registration guard | Langfuse (optional) |
| Eval regression gate | HubSpot API via httpx (check whether the official client fits) |

Rule (from your learning plan): learn the concept, implement the core statistics by hand, verify against a library, then scaffold boilerplate with Claude Code.

---

## 7. Phased plan (estimates assume substantial daily time; they are my estimates, not measured)

| Phase | Duration | Deliverable | Exit criterion |
|---|---|---|---|
| 0. Spikes | 3-5 days | HubSpot account, token, webhook via tunnel, task-marker lookup, batch update, `propertiesWithHistory`, free-LLM structured-output test, v3 signature check | A short decisions doc settling every "verify" item above |
| 1. Skeleton | ~1.5 wks | Schema and migrations, `CRMAdapter` with Sim and HubSpot, ingest with dedupe, hash-chained audit | Replay 10 duplicate webhooks, one lead row |
| 2. Governed execution | ~2 wks | State machine, policy, approval API and UI, executor, rollback, fault-injection suite | All five fault tests pass in CI |
| 3. Intelligence | ~1.5 wks | Enrichment fixtures, score plus reasons, routing, 3-node agent, golden set, regression gate | CI blocks a deliberately degraded prompt |
| 4. Measurement | ~2 wks | Simulator, assignment, estimators, diagnostics, power tool, report | Coverage ~95%; adversarial cases flagged |
| 5. Data layer and polish | ~1 wk | dbt marts, governed sync of a mart field into HubSpot, small dashboards | One mart field written via the approval path |
| 6. Packaging | ~1 wk | README, architecture diagram, ADRs, benchmark numbers, 2-minute demo video, short write-up | A stranger can run it with one `docker compose up` |

**Postpone:** Salesforce/multi-CRM, sending real email, LinkedIn or Clay integration, multi-tenant auth, OAuth marketplace app, RAG/vector DB, bandits in production, Snowflake, Kubernetes, retraining pipelines, voice, fancy dashboards, sequential testing beyond a simple alpha-spending rule, Langfuse (until the core works).

**Unnecessary complexity to avoid:** multi-agent frameworks, event buses, microservices, live bandit learning, a generic "platform" abstraction before the HubSpot path works.

---

## 8. Mapping to the job requirements we researched

| Requirement (posting) | Where it lives |
|---|---|
| "Approval gates and handoffs that keep reps in control"; evals that catch regressions (Toast) | Policy tiers, approval UI, regression gate |
| Evaluation harness measuring pipeline outcomes, not "whether the agent ran"; governance with audit trails and rollback (Finite State) | Outcome layer plus hash-chained audit plus CAS rollback |
| Evaluation frameworks, guardrails, experimentation, "prove impact with data" (LaunchDarkly) | Assignment, estimators, power tool, regression gate |
| Lead response time and routing accuracy as measures (Anthropic) | Response-time metrics; routing accuracy in the sim |
| Enrichment, scoring and routing "in code" with a rubric sales trusts (Perplexity) | Enrich/score/route nodes, published rubric plus reasons |
| Warehouse, dbt, reverse ETL (Finite State, Perplexity, Airtable, Carrot) | dbt marts and the governed sync |
| Working code, not just no-code (Eubrics) | Everything above |
| Structured experiments (Zone & Co, Perplexity) | Experiment registry with pre-registration |

---

## 9. Technical risks

| Risk | Mitigation |
|---|---|
| Simulation circularity (you wrote the DGP) | Adversarial DGPs, cross-library checks, optional public randomised dataset |
| IV assumption (exclusion restriction) may be wrong in real life | Report as an assumption; show the failure case; make randomisation the primary method |
| HubSpot docs inconsistent (legacy vs new platform, signature versions) | Phase 0 spikes; record outcomes as ADRs |
| Test account expiry | Weekly keep-alive API call; keep seed data scripted |
| Free LLM limits or terms change | Provider abstraction, local Ollama fallback, record/replay cache |
| Free-tier prompts may be used for training | Synthetic data only |
| Scope creep | Hold the Phase 0-4 line; everything else is a later ADR |
| Audience may see it as "just an agent" | Lead the demo with fault injection and the confounding result, not the email draft |

## 10. What makes it stand out

1. A live demo of kill-the-worker-mid-write recovering to exactly-once.
2. The confounding chart: the naive method says +3.5 pp, the truth is +1.5 pp.
3. An audit log that reconciles against HubSpot's own history.
4. A public repo with ADRs, CI, benchmark numbers and a 2-minute video.

## 11. Open items I could not verify
- v3 webhook signature details; whether project-built private apps can receive webhooks on your account.
- Whether HubSpot task or note search by marker works as assumed.
- Free tunnel terms; free-tier LLM current limits.
- Whether the dev test account's API limits match the Free-tier figures.
