"""Train scoring v2 on simulated history and compare it with the v1 rubric (P3.2).

python scripts/train_scoring.py     -> writes src/leadlift/intel/model_v2.json, prints a table
"""

from __future__ import annotations

import json

import numpy as np

from leadlift.intel.history import simulate
from leadlift.intel.scoring import (
    MODEL_FILE,
    LogisticModel,
    auc,
    feature_names,
    featurize,
    fit_logistic,
    score_v1,
)


def main() -> None:
    train, y_train = simulate(3000, seed=1)
    test, y_test = simulate(2000, seed=2)  # held out: never seen in training
    X = np.array([featurize(v) for v in train])
    model = LogisticModel(fit_logistic(X, y_train, l2=1.0), X.mean(axis=0), feature_names())
    MODEL_FILE.write_text(json.dumps(model.to_json(), indent=1) + "\n", encoding="utf-8")

    v1 = np.array([score_v1(v).score for v in test], dtype=float)
    v2 = np.array([model.score(v).score for v in test], dtype=float)
    base = y_test.mean()
    top = lambda s: y_test[np.argsort(-s)[: len(s) // 5]].mean()  # noqa: E731
    print(f"held-out simulated leads: {len(test)}, meeting rate {base:.1%}")
    print(f"{'scorer':<12} {'AUC':>6} {'meeting rate in top 20%':>26}")
    print(f"{'rubric_v1':<12} {auc(v1, y_test):>6.3f} {top(v1):>26.1%}")
    print(f"{'logreg_v2':<12} {auc(v2, y_test):>6.3f} {top(v2):>26.1%}")
    oracle = np.array([v["_p_true"] for v in test])
    print(
        f"{'ceiling':<12} {auc(oracle, y_test):>6.3f} {top(oracle):>26.1%}"
        "   (knows the hidden true model; no real scorer can beat this)"
    )
    print(f"wrote {MODEL_FILE.name}")


if __name__ == "__main__":
    main()
