"""Sensitivity analysis of the observation window (how many hours of data the model sees).

All windows are compared on the SAME patients (those still alive and in the ICU at the longest
window), so differences come from the amount of information, not from a different population.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import cross_val_predict
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from . import catalog, temporal
from .cohort import cohort_sql
from .config import PipelineConfig
from .features import feature_block_sql
from .sql_templates import render_sql
from .tuning import make_folds

# Feature blocks used as predictors (severity scores and post-hoc fields stay out).
PREDICTOR_BLOCKS = [
    "features_raw_icu_events", "features_respiratory_support", "features_vasoactive",
    "features_raw_hosp_events", "features_kidney_urine_rrt",
]


def attrition_sql(cfg: PipelineConfig, windows: list[int]) -> str:
    return render_sql("exploration/window_attrition.sql", **cfg.template_params(), windows=windows)


def window_config(base: PipelineConfig, window_hours: int, landmark_hours: int) -> PipelineConfig:
    """Features from the first `window_hours`; cohort fixed at `landmark_hours`; own dataset, so
    the main pipeline's work tables are never overwritten."""
    if window_hours > landmark_hours:
        raise ValueError("window_hours cannot exceed the common landmark (that would leak).")
    return replace(
        base, obs_hours=window_hours, min_icu_los_hours_for_inclusion=landmark_hours,
        work_dataset=f"{base.work_dataset}_sens_w{window_hours}h",
    )


def build_window_dataset(cfg: PipelineConfig, runner) -> pd.DataFrame:
    """Materialize cohort + predictors for one window and return the prediction-safe table."""
    runner.create_work_dataset()
    runner.materialize("cohort_labeled", cohort_sql(cfg))
    cohort = runner.table_ref("cohort_labeled")

    tables = []
    sources = [("vitalsign", "vital", temporal.VITALS_JOIN, cfg.vitals_exclude)] + [
        (name, f"lab_{name}", temporal.LABS_JOIN, exclude)
        for name, exclude in cfg.lab_table_excludes.items()
    ]
    for source, prefix, join, exclude in sources:
        variables = temporal.numeric_feature_columns(runner.read_sql, cfg.derived, source, exclude)
        # Same choice as notebook 01 (no plausibility filter for whole-window features).
        sql = temporal.temporal_feature_sql(
            cfg, cohort, source_dataset=cfg.derived, source_table_name=source,
            variables=variables, time_col="charttime", join_condition=join, output_prefix=prefix,
        )
        name = f"features_temporal_{source}"
        runner.materialize(name, sql)
        tables.append(name)

    for block in PREDICTOR_BLOCKS:
        runner.materialize(block, feature_block_sql(block, cfg, cohort))
        tables.append(block)

    runner.materialize(
        "final_feature_catalog_full", catalog.full_catalog_sql(cfg, runner.table_ref, tables))
    return runner.read_sql(f"SELECT * FROM {runner.table_ref('final_feature_catalog_full')}")


def feature_columns(cfg: PipelineConfig, df: pd.DataFrame, model: str) -> list[str]:
    """Predictors of Model 'A_static' or 'B_temporal' present in df."""
    wanted = {"static_admin_or_event_count", "order_agnostic_model_a"}
    if model == "B_temporal":
        wanted.add("order_dependent_model_b")
    # Same leakage filter as the main pipeline: df is the FULL catalog, with outcome and
    # discharge fields that must never reach the model.
    safe = catalog.prediction_safe_columns(cfg, list(df.columns)).safe_no_scores
    return [c for c in safe if catalog.infer_representation(c, cfg) in wanted]


def make_pipeline(X: pd.DataFrame, estimator, scale: bool) -> Pipeline:
    numeric = X.select_dtypes(include=["number", "bool"]).columns.tolist()
    categorical = [c for c in X.columns if c not in numeric]
    num_steps = [("impute", SimpleImputer(strategy="median", add_indicator=True,
                                          keep_empty_features=True))]
    if scale:
        num_steps.append(("scale", StandardScaler()))
    cat = Pipeline([("impute", SimpleImputer(strategy="most_frequent")),
                    ("onehot", OneHotEncoder(handle_unknown="ignore"))])
    return Pipeline([
        ("prep", ColumnTransformer(
            [("num", Pipeline(num_steps), numeric), ("cat", cat, categorical)],
            sparse_threshold=0.0)),
        ("clf", estimator),
    ])


def default_estimators(params: dict | None = None, seed: int = 42) -> dict:
    """name -> (estimator, scale). `params` overrides hyperparameters per name."""
    from xgboost import XGBClassifier

    params = params or {}
    lr = LogisticRegression(max_iter=3000, C=0.01, random_state=seed)
    xgb = XGBClassifier(n_estimators=500, max_depth=4, learning_rate=0.05, subsample=0.8,
                        colsample_bytree=0.8, eval_metric="logloss", random_state=seed, n_jobs=-1)
    lr.set_params(**params.get("logistic_regression", {}))
    xgb.set_params(**params.get("xgboost", {}))
    return {"logistic_regression": (lr, True), "xgboost": (xgb, False)}


def out_of_fold_predictions(
    cfg: PipelineConfig, datasets: dict[int, pd.DataFrame], exclude_subjects=(),
    models=("A_static", "B_temporal"), estimators: dict | None = None,
    n_splits: int = 5, seed: int = 42,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Cross-validated predictions for every window, on identical patients and folds.

    Returns (metrics, predictions); predictions is indexed by stay_id with the outcome,
    subject_id and one column per (window, model, classifier).
    """
    estimators = estimators or default_estimators(seed=seed)
    label = cfg.main_label
    common = set.intersection(*(set(d["stay_id"]) for d in datasets.values()))
    exclude_subjects = set(exclude_subjects)

    prepared = {}
    for hours, df in datasets.items():
        keep = df["stay_id"].isin(common) & ~df["subject_id"].isin(exclude_subjects)
        prepared[hours] = df[keep].sort_values("stay_id").reset_index(drop=True)

    first = next(iter(prepared.values()))
    y = first[label].astype(int)
    folds = make_folds(y, first["subject_id"], n_splits=n_splits, seed=seed)
    predictions = first[["stay_id", "subject_id", label]].set_index("stay_id")

    rows = []
    for hours, df in sorted(prepared.items()):
        if not (df["stay_id"].values == first["stay_id"].values).all():
            raise ValueError("windows do not share the same stays")
        for model in models:
            X = df[feature_columns(cfg, df, model)].copy()
            # BigQuery nullable dtypes -> numpy dtypes with NaN
            for col in X.columns:
                if pd.api.types.is_numeric_dtype(X[col]):
                    X[col] = X[col].astype("float64")
                else:
                    X[col] = X[col].astype(object).where(X[col].notna(), np.nan)
            for name, (estimator, scale) in estimators.items():
                print(f"window {hours}h | {model} | {name} | {X.shape[1]} columns")
                proba = cross_val_predict(
                    make_pipeline(X, estimator, scale), X, y, cv=folds,
                    method="predict_proba")[:, 1]
                predictions[(hours, model, name)] = proba
                fold_auprc = [average_precision_score(y.iloc[t], proba[t]) for _, t in folds]
                rows.append({
                    "window_hours": hours, "model": model, "classifier": name,
                    "n_stays": len(y), "prevalence": y.mean(),
                    "auprc": np.mean(fold_auprc), "auprc_sd": np.std(fold_auprc, ddof=1),
                    "auroc": np.mean([roc_auc_score(y.iloc[t], proba[t]) for _, t in folds]),
                    "brier": brier_score_loss(y, proba),
                })
    return pd.DataFrame(rows), predictions


def paired_differences(
    predictions: pd.DataFrame, label: str, reference_hours: int = 24,
    n_boot: int = 1000, seed: int = 42,
) -> pd.DataFrame:
    """AUPRC(window) - AUPRC(reference), with a paired bootstrap 95% CI. One row per patient is
    assumed (first_icu_stay_only=True), so resampling rows resamples patients."""
    y = predictions[label].to_numpy().astype(int)
    columns = [c for c in predictions.columns if isinstance(c, tuple)]
    rng = np.random.default_rng(seed)
    samples = [rng.integers(0, len(y), len(y)) for _ in range(n_boot)]
    out = []
    for hours, model, clf in columns:
        if hours == reference_hours:
            continue
        a = predictions[(hours, model, clf)].to_numpy()
        b = predictions[(reference_hours, model, clf)].to_numpy()
        diffs = [average_precision_score(y[i], a[i]) - average_precision_score(y[i], b[i])
                 for i in samples]
        out.append({
            "window_hours": hours, "reference_hours": reference_hours, "model": model,
            "classifier": clf,
            "delta_auprc": average_precision_score(y, a) - average_precision_score(y, b),
            "ci_lower": np.percentile(diffs, 2.5), "ci_upper": np.percentile(diffs, 97.5),
        })
    return pd.DataFrame(out)
