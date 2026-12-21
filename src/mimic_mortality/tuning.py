"""Hyperparameter selection by patient-grouped, stratified cross-validation.

Design:
  * only the development set (train + validation) is used; the test set is never passed here;
  * folds are grouped by patient and stratified by outcome, and are the same for every
    candidate, classifier and feature representation, so scores are comparable pairwise;
  * preprocessing is inside the pipeline, so it is refitted within each training fold;
  * candidates are the starting configuration plus a random sample of each space;
  * the choice uses mean AUPRC with the one-standard-error rule: the simplest candidate
    within one standard error of the best.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.model_selection import ParameterSampler, StratifiedGroupKFold, cross_validate

SCORING = {
    "auprc": "average_precision",
    "auroc": "roc_auc",
    "brier": "neg_brier_score",
}


def make_folds(y, groups, n_splits: int = 5, seed: int = 42) -> list[tuple[np.ndarray, np.ndarray]]:
    cv = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    return list(cv.split(np.zeros(len(y)), y, groups))


# --- Search spaces ---------------------------------------------------------------------------
# Keys are pipeline parameter names ("clf__..." = classifier, "prep__..." = preprocessing).
# The ranges are deliberately bounded around usual values for ~40k rows and ~900 features.


def search_space(classifier: str, preprocessing_choices: dict | None = None) -> dict:
    """Space for one classifier. `preprocessing_choices` adds pipeline-step alternatives."""
    spaces = {
        "logistic_regression": {
            "clf__C": [0.0003, 0.001, 0.003, 0.01, 0.03, 0.1, 0.3, 1.0],
            "clf__class_weight": [None, "balanced"],
        },
        "random_forest": {
            "clf__n_estimators": [200, 400, 600],
            "clf__max_depth": [8, 12, 16, None],
            "clf__min_samples_leaf": [5, 20, 50],
            "clf__max_features": ["sqrt", 0.1, 0.2],
            "clf__class_weight": [None, "balanced_subsample"],
        },
        "gradient_boosting": {
            "clf__learning_rate": [0.02, 0.05, 0.1],
            "clf__max_iter": [150, 300, 500],
            "clf__max_leaf_nodes": [15, 31, 63],
            "clf__min_samples_leaf": [20, 50, 100],
            "clf__l2_regularization": [0.0, 1.0, 10.0],
        },
        "xgboost": {
            "clf__n_estimators": [200, 400, 600, 900],
            "clf__max_depth": [3, 4, 6],
            "clf__learning_rate": [0.01, 0.03, 0.05, 0.1],
            "clf__min_child_weight": [1, 5, 20],
            "clf__subsample": [0.7, 0.85, 1.0],
            "clf__colsample_bytree": [0.5, 0.8, 1.0],
            "clf__reg_lambda": [1.0, 5.0, 20.0],
        },
    }
    space = dict(spaces[classifier])
    space.update(preprocessing_choices or {})
    return space


def build_candidates(space: dict, defaults: dict, n_iter: int, seed: int = 42) -> list[dict]:
    """The default configuration first, then up to `n_iter` distinct random configurations."""
    candidates = [dict(defaults)]
    seen = {_key(candidates[0])}
    total = int(np.prod([len(v) for v in space.values()]))
    sampled = ParameterSampler(space, n_iter=min(n_iter, total), random_state=seed)
    for params in sampled:
        merged = {**defaults, **params}
        if _key(merged) not in seen:
            seen.add(_key(merged))
            candidates.append(merged)
    return candidates


def _key(params: dict) -> str:
    return json.dumps({k: repr(v) for k, v in sorted(params.items())})


# --- Complexity (for the one-standard-error rule) --------------------------------------------


def complexity(classifier: str, params: dict) -> tuple:
    """Sort key: smaller means a simpler model. Unset (None) values use the library default."""
    p = {k.split("__")[-1]: v for k, v in params.items()}

    def get(name, default):
        return default if p.get(name) is None else p[name]

    if classifier == "logistic_regression":
        return (get("C", 1.0),)
    if classifier == "random_forest":
        return (get("max_depth", 10**6), -get("min_samples_leaf", 1), get("n_estimators", 100))
    if classifier == "gradient_boosting":
        return (get("max_iter", 100) * get("max_leaf_nodes", 31), -get("min_samples_leaf", 20))
    if classifier == "xgboost":
        return (get("n_estimators", 100) * 2 ** get("max_depth", 6), -get("min_child_weight", 1))
    raise ValueError(classifier)


def select_candidate(results: pd.DataFrame, classifier: str, rule: str = "one_se") -> int:
    """Row position of the selected candidate. rule: 'best' or 'one_se'."""
    best = results["mean_auprc"].idxmax()
    if rule == "best":
        return int(best)
    threshold = results.loc[best, "mean_auprc"] - results.loc[best, "se_auprc"]
    eligible = results[results["mean_auprc"] >= threshold]
    return int(min(eligible.index, key=lambda i: complexity(classifier, results.loc[i, "params"])))


# --- Running the search ----------------------------------------------------------------------


def _fingerprint(candidates, folds, X, y) -> str:
    h = hashlib.sha256()
    for c in candidates:
        h.update(_key(c).encode())
    for _, test in folds:
        h.update(np.asarray(test).tobytes())
    h.update("|".join(map(str, X.columns)).encode())
    h.update(np.asarray(y).tobytes())
    h.update(pd.util.hash_pandas_object(X, index=False).values.tobytes())
    return h.hexdigest()[:16]


def cross_validate_candidates(
    pipeline, candidates: list[dict], X: pd.DataFrame, y, folds,
    checkpoint: str | Path | None = None, n_jobs: int = 1, verbose: int = 1,
) -> pd.DataFrame:
    """One row per candidate: params, per-fold AUPRC, mean / sd / se and AUROC, Brier.

    With `checkpoint`, each finished candidate is saved at once and reused on the next run if
    the data, folds and candidates are unchanged, so an interrupted search resumes.
    """
    n_splits = len(folds)
    fingerprint = _fingerprint(candidates, folds, X, y)
    path = Path(checkpoint) if checkpoint else None
    rows = []
    if path and path.exists():
        saved = json.loads(path.read_text())
        if saved["fingerprint"] == fingerprint:
            rows = saved["rows"]
            print(f"  reused {len(rows)}/{len(candidates)} candidates from {path.name}")

    for i in range(len(rows), len(candidates)):
        params = {k: clone(v, safe=False) for k, v in candidates[i].items()}
        res = cross_validate(
            clone(pipeline).set_params(**params), X, y, scoring=SCORING, cv=folds,
            n_jobs=n_jobs, error_score="raise",
        )
        auprc = [float(v) for v in res["test_auprc"]]
        row = {f"fold{k}_auprc": v for k, v in enumerate(auprc)}
        row.update({
            "mean_auprc": float(np.mean(auprc)),
            "sd_auprc": float(np.std(auprc, ddof=1)),
            "se_auprc": float(np.std(auprc, ddof=1) / np.sqrt(n_splits)),
            "mean_auroc": float(np.mean(res["test_auroc"])),
            "mean_brier": float(-np.mean(res["test_brier"])),
            "fit_seconds": float(np.mean(res["fit_time"])),
            "is_default": i == 0,
        })
        rows.append(row)
        if verbose:
            seconds = float(np.sum(res["fit_time"]) + np.sum(res["score_time"]))
            print(f"  candidate {i + 1}/{len(candidates)}: AUPRC {row['mean_auprc']:.4f} "
                  f"({seconds:.0f} s)", flush=True)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"fingerprint": fingerprint, "rows": rows}))
            temporary.replace(path)     # never leaves a half-written checkpoint

    frame = pd.DataFrame(rows)
    frame["params"] = candidates
    return frame


def parameter_effects(results: pd.DataFrame) -> pd.DataFrame:
    """For each hyperparameter value: best and median AUPRC among candidates using it."""
    out = []
    for name in sorted({k for p in results["params"] for k in p}):
        values = results["params"].map(lambda p: repr(p.get(name)))
        for value, group in results.groupby(values):
            out.append({
                "parameter": name, "value": value, "n_candidates": len(group),
                "best_auprc": group["mean_auprc"].max(),
                "median_auprc": group["mean_auprc"].median(),
            })
    return pd.DataFrame(out)


def params_to_text(params: dict) -> str:
    return "; ".join(f"{k.split('__')[-1]}={v!r}" for k, v in sorted(params.items()))
