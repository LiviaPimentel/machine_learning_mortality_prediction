"""Model interpretation: SHAP values, grouped permutation importance and native importances.

Every function returns AGGREGATED results (per feature or per variable, never per patient id).
These describe what the fitted model relies on; they are not evidence of causal effects.

Features derived from the same measurement (mean, max, last, ... of heart rate) are strongly
correlated, so importance is also reported per clinical variable: SHAP values are additive and
are summed within the variable; permutation shuffles all of its columns together.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

STATS = ("slope_per_hour", "first", "last", "delta", "mean", "min", "max", "std", "n")
_STAT_RE = re.compile(rf"^(?P<var>.+)_(?P<stat>{'|'.join(STATS)})$")
_WINDOW_RE = re.compile(r"^win_(?P<var>.+)_(?P<window>\d+_\d+h)_(?P<stat>[a-z_]+)$")
_TEMPORAL_PREFIXES = ("vital_", "lab_")


def parse_feature(column: str) -> dict:
    """variable / statistic / window encoded in a column name (None when not applicable)."""
    window = _WINDOW_RE.match(column)
    if window:
        return {"variable": window["var"], "statistic": window["stat"], "window": window["window"]}
    stat = _STAT_RE.match(column)
    if stat and column.startswith(_TEMPORAL_PREFIXES):
        return {"variable": stat["var"], "statistic": stat["stat"], "window": None}
    return {"variable": column, "statistic": None, "window": None}


def variable_groups(columns) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for column in columns:
        groups.setdefault(parse_feature(column)["variable"], []).append(column)
    return groups


# --- Names of the columns that reach the classifier ------------------------------------------


def transformed_feature_names(preprocessor) -> pd.DataFrame:
    """One row per column produced by the fitted ColumnTransformer: its name and source column."""
    rows = []
    for name, transformer, columns in preprocessor.transformers_:
        columns = list(columns)
        if name == "num":
            rows += _numeric_names(transformer, columns)
        elif name == "cat" and columns:
            encoder = transformer.named_steps["onehot"]
            for column, categories in zip(columns, encoder.categories_):
                rows += [(f"{column}={value}", column) for value in categories]
    return pd.DataFrame(rows, columns=["feature", "source"])


def _numeric_names(pipeline, columns) -> list[tuple[str, str]]:
    names = [(c, c) for c in columns]
    for step_name, step in pipeline.steps:
        if step == "passthrough" or step_name in ("outliers", "scale"):
            continue
        if step_name == "impute":
            kept = names
            statistics = getattr(step, "statistics_", None)
            if statistics is not None and not getattr(step, "keep_empty_features", False):
                kept = [n for n, s in zip(names, statistics) if not pd.isna(s)]
            indicator = getattr(step, "indicator_", None)
            if indicator is not None:
                kept = kept + [(f"{names[i][0]} (ausente)", names[i][1]) for i in indicator.features_]
            names = kept
        elif hasattr(step, "keep_idx_"):
            names = [names[i] for i in step.keep_idx_]
        elif hasattr(step, "get_support"):
            names = [n for n, keep in zip(names, step.get_support()) if keep]
    return names


# --- SHAP ------------------------------------------------------------------------------------


def shap_contributions(pipeline, X: pd.DataFrame, background: pd.DataFrame | None = None):
    """SHAP values of a fitted ('prep', 'clf') pipeline.

    Returns (values, transformed_data, names, units), both frames with one column per
    transformed feature. Units are log-odds, except Random Forest (probability).
    XGBoost uses its own exact TreeSHAP; logistic regression uses coef * (x - background mean).
    """
    prep, clf = pipeline.named_steps["prep"], pipeline.named_steps["clf"]
    names = transformed_feature_names(prep)
    Xt = np.asarray(prep.transform(X), dtype=float)
    if Xt.shape[1] != len(names):
        raise ValueError(f"{Xt.shape[1]} transformed columns but {len(names)} names")
    kind = type(clf).__name__
    units = "log-odds"
    if kind == "XGBClassifier":
        import xgboost as xgb

        values = clf.get_booster().predict(xgb.DMatrix(Xt), pred_contribs=True)[:, :-1]
    elif kind == "LogisticRegression":
        reference = Xt if background is None else np.asarray(prep.transform(background), float)
        values = (Xt - reference.mean(axis=0)) * clf.coef_[0]
    else:
        import shap

        values = shap.TreeExplainer(clf).shap_values(Xt, check_additivity=False)
        if isinstance(values, list):            # one array per class
            values = values[1]
        values = np.asarray(values)
        if values.ndim == 3:                    # (rows, features, classes)
            values = values[:, :, 1]
        if kind == "RandomForestClassifier":
            units = "probabilidade"
    frame = pd.DataFrame(values, columns=names["feature"], index=X.index)
    data = pd.DataFrame(Xt, columns=names["feature"], index=X.index)
    return frame, data, names, units


def shap_importance(values: pd.DataFrame, names: pd.DataFrame, level: str = "variable") -> pd.DataFrame:
    """Mean |SHAP| per `level`: 'feature', 'column' (original column) or 'variable'.

    Contributions are summed per patient inside each group before taking the absolute value.
    """
    sources = names["source"].tolist()
    if level == "feature":
        keys = names["feature"].tolist()
    elif level == "column":
        keys = sources
    elif level == "variable":
        keys = [parse_feature(s)["variable"] for s in sources]
    else:
        raise ValueError(level)
    grouped = values.T.groupby(np.asarray(keys), sort=False).sum().T
    out = grouped.abs().mean().sort_values(ascending=False)
    return pd.DataFrame({level: out.index, "mean_abs_shap": out.values,
                         "share": out.values / out.values.sum()})


def shap_share(values: pd.DataFrame, names: pd.DataFrame, by: str) -> pd.DataFrame:
    """Share of total mean |SHAP| by 'statistic' (mean, last, slope, ...) or by 'window'.

    Columns without that attribute (demographics, event counts) are grouped as 'outros'.
    """
    per_feature = values.abs().mean().to_numpy()
    keys = [parse_feature(s)[by] or "outros" for s in names["source"]]
    out = pd.Series(per_feature).groupby(np.asarray(keys)).sum().sort_values(ascending=False)
    return pd.DataFrame({by: out.index, "share": out.values / out.values.sum()})


# --- Permutation and native importances ------------------------------------------------------


def grouped_permutation_importance(
    pipeline, X: pd.DataFrame, y, groups: dict[str, list[str]], n_repeats: int = 5,
    seed: int = 42, metric=average_precision_score,
) -> pd.DataFrame:
    """Drop in `metric` when all columns of a variable are shuffled together."""
    y = np.asarray(y)
    rng = np.random.default_rng(seed)
    baseline = metric(y, pipeline.predict_proba(X)[:, 1])
    permutations = [rng.permutation(len(X)) for _ in range(n_repeats)]
    rows = []
    work = X.copy()
    for variable, columns in groups.items():
        drops = []
        for order in permutations:
            work[columns] = X[columns].iloc[order].set_axis(X.index)
            drops.append(baseline - metric(y, pipeline.predict_proba(work)[:, 1]))
        work[columns] = X[columns]
        rows.append((variable, len(columns), np.mean(drops), np.std(drops)))
    out = pd.DataFrame(rows, columns=["variable", "n_columns", "importance_mean", "importance_std"])
    return out.sort_values("importance_mean", ascending=False).reset_index(drop=True)


def native_importance(pipeline) -> pd.DataFrame | None:
    """The classifier's own importance: coefficients (LR), gain (XGBoost), impurity (RF).

    Returns None for HistGradientBoosting, which has none. Coefficients refer to standardized
    inputs. Impurity and gain are computed on training data and favor high-cardinality columns.
    """
    prep, clf = pipeline.named_steps["prep"], pipeline.named_steps["clf"]
    names = transformed_feature_names(prep)
    if hasattr(clf, "coef_"):
        out = names.assign(importance=np.abs(clf.coef_[0]), coefficient=clf.coef_[0],
                           kind="coeficiente")
    elif hasattr(clf, "feature_importances_"):
        out = names.assign(importance=clf.feature_importances_,
                           kind="ganho" if type(clf).__name__ == "XGBClassifier" else "impureza")
    else:
        return None
    return out.sort_values("importance", ascending=False).reset_index(drop=True)
