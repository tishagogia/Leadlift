> How to run this phase: tell Claude Code "Start Phase 4, task P4.1". It must do ONE task, then stop, explain in simple words what it did, update docs/PROGRESS.md, and suggest a commit message. It never runs git commit or git push; you commit.

# Phase 4: Measurement (about 2 weeks, the differentiator)

**Goal:** a simulator with known truth and estimators you wrote yourself, validated and honest about their limits.

**You will learn:** confounding, randomisation, instrumental variables, power, p-hacking.

**Prompts:**

**P4.1** **[LEARN]**
```
[LEARN] Teach me confounding using a hot-leads-get-faster-replies story, with a tiny table of numbers where the naive comparison is wrong. Then teach randomisation, ATE, and why a holdout is unbiased. Quiz me with 4 questions. Do NOT write code until I say "go".
```

**P4.2**
```
Plan only: the simulator described in docs/SPEC.md section 5. Latent intent (hidden), rep-on-shift instrument, heterogeneous treatment effect, potential outcomes stored in a separate sim schema that estimators cannot read, and computed true ATE and LATE. Show me the data model and wait.
```

**P4.3** *(you write the simulator DGP; Claude reviews)*
```
I have written the simulator in src/sim/dgp.py. Review it for bugs, check that hidden truth cannot leak into the estimator interface, and add tests that confirm the computed ATE matches a large-sample brute-force check.
```

**P4.4** **[LEARN]**
```
[LEARN] Teach me inverse probability weighting and the instrumental-variable (Wald) estimator, including the assumptions (relevance, independence, exclusion, monotonicity) and what LATE means. Use a numeric example. Quiz me. No code until I say "go".
```

**P4.5** *(you write the estimators; Claude reviews)*
```
I have written difference-in-means, adjusted, IPW, and IV/Wald estimators with bootstrap CIs in src/measure/estimators.py. Review them, then cross-check each against statsmodels or linearmodels and causalml on the same simulated data, and report any difference above 0.1 pp. Add unit tests with hand-computed answers.
```

**P4.6**
```
Implement assignment (deterministic hash with salt, logs propensity), a pre-registration guard that refuses to report an effect before the analysis plan's horizon, a sample-ratio-mismatch check, a balance table, a first-stage strength check, and a power calculator (per-arm sample size for given baseline and effect). Tests for each.
```

**P4.7** *(validation)*
```
Build the validation suite: 1,000 repeated simulations to check 95% coverage and bias; A/A placebo tests; adversarial simulators where assumptions break (weak instrument; instrument directly affecting conversion) and assert the report warns or fails. Produce a one-page results table and a chart comparing naive, adjusted, IV and randomised estimates against the truth.
```

**P4.8** *(optional external check)*
```
Plan only: validate my estimators on a public randomised uplift dataset (for example the Criteo uplift benchmark). Check the licence and download terms first, tell me the file size, and wait for my approval.
```

**Done when:** coverage is about 95%; the adversarial cases raise warnings; the results chart shows naive versus truth; your estimators match the library cross-checks.

**Phase report prompt:**
```
Write docs/phase-reports/phase-4.md in simple language: the confounding story, what each estimator does and assumes, the validation table, what the simulation cannot prove (it cannot show an LLM email persuades anyone), and what Phase 5 builds. Add 6 interview questions with answers including "why is your naive estimate wrong?" and "what if the instrument is invalid?"
```

**Next:** Phase 5 connects the measurement layer to the data layer and the CRM.
