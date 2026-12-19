# ADR 0005: Scoring v2 is a numpy logistic regression with exact per-factor reasons, not XGBoost + SHAP

- Status: **Accepted** (DECIDED by Tisha, 2026-12-19)
- Date: 2026-12-19
- Changes: SPEC "Stack" (xgboost/shap) and Phase 3 playbook P3.2 ("train a small XGBoost model v2 ... add SHAP reasons"). LangGraph stays as planned (Tisha chose to keep it).

## Problem (plain words)
XGBoost + SHAP is a 115 MB download (it pulls pandas, scipy and scikit-learn), measured 2026-12-19, and probably about 300 MB installed. Tisha wants the project small on disk. The model only needs to rank about 200 synthetic leads and explain each score.

## Options
1. **XGBoost + SHAP (SPEC).** Strong at non-linear patterns; SHAP gives per-lead reasons. Heavy, and the reasons are approximations of a black box.
2. **Logistic regression written with numpy (chosen).** About 12 MB (numpy, which Phase 4's statistics need anyway). For a linear model the contribution of each factor to one lead's score is exact: `coefficient × (value − average value)`. That is what SHAP computes for linear models, with no approximation.

## Decision: option 2
- `src/leadlift/intel/model.py` fits L2-regularised logistic regression by Newton's method (IRLS) on simulated history, and explains each score with exact contributions.
- v1 (the published points rubric) and v2 are compared on a held-out set (AUC computed in numpy) by `scripts/compare_scoring.py`.
- The CV line becomes "explainable lead scoring (logistic regression, exact per-factor attributions)" instead of "XGBoost + SHAP".

## What this means
- No pandas, scipy, scikit-learn, xgboost or shap in the project.
- Can't learn interactions between factors unless we add them as features by hand. That's acceptable at this data size, and it's easier to defend in an interview.
