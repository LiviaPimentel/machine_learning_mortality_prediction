"""Feature catalogs: joins, prediction-safe column selection and feature metadata."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import PipelineConfig
from .sql_templates import render_sql

# --- Catalog SQL ---------------------------------------------------------------------------


def _tables(names, table_ref):
    return [{"name": n, "ref": table_ref(n)} for n in names]


def windowed_catalog_sql(cfg: PipelineConfig, table_ref, windowed_tables: list[str]) -> str:
    return render_sql(
        "catalog/windowed_catalog.sql",
        **cfg.template_params(),
        cohort_table=table_ref("cohort_labeled"),
        feature_tables=_tables(windowed_tables, table_ref),
    )


def full_catalog_sql(cfg: PipelineConfig, table_ref, feature_tables: list[str]) -> str:
    return render_sql(
        "catalog/full_catalog.sql",
        cohort_table=table_ref("cohort_labeled"),
        feature_tables=_tables(feature_tables, table_ref),
    )


def prediction_safe_sql(cfg: PipelineConfig, source_table: str, feature_cols: list[str]) -> str:
    columns = ["subject_id", "hadm_id", "stay_id", cfg.main_label] + list(feature_cols)
    return render_sql(
        "catalog/prediction_safe.sql",
        **cfg.template_params(),
        source_table=source_table,
        columns=columns,
    )


# --- Prediction-safe column selection ------------------------------------------------------


@dataclass
class PredictionSafeColumns:
    all_columns: list[str]
    posthoc_cols: list[str]
    score_cols: list[str]
    safe: list[str]             # leakage-safe, includes severity scores
    safe_no_scores: list[str]   # recommended default for the A/B/C experiments

    def summary(self) -> dict[str, int]:
        return {
            "Total columns": len(self.all_columns),
            "Safe feature columns (with severity scores)": len(self.safe),
            "Safe feature columns (no_scores, recommended default)": len(self.safe_no_scores),
            "Excluded posthoc columns": len(self.posthoc_cols),
            "Severity-score columns kept only in the scored variant": len(self.score_cols),
        }


def is_score_col(col: str) -> bool:
    return col.startswith("score_") or col == "sepsis3_flag"


def prediction_safe_columns(cfg: PipelineConfig, all_columns: list[str]) -> PredictionSafeColumns:
    """Drop identifiers, labels, leakage/future fields, de-identification artifacts,
    analysis-only columns and post-hoc columns; optionally severity scores."""
    posthoc_cols = [c for c in all_columns if c.startswith("posthoc_")]
    score_cols = [c for c in all_columns if is_score_col(c)]
    excluded = set(cfg.id_cols + cfg.label_cols + cfg.non_predictor_cols + posthoc_cols)
    safe = [c for c in all_columns if c not in excluded]
    safe_no_scores = [c for c in safe if c not in score_cols]
    return PredictionSafeColumns(all_columns, posthoc_cols, score_cols, safe, safe_no_scores)


# --- Missingness ---------------------------------------------------------------------------


def missing_report(df: pd.DataFrame, exclude_cols=("subject_id", "hadm_id", "stay_id")):
    report = (
        df.drop(columns=[c for c in exclude_cols if c in df.columns])
        .isna()
        .mean()
        .sort_values(ascending=False)
        .reset_index()
    )
    report.columns = ["column", "missing_rate"]
    return report


# --- Feature metadata ----------------------------------------------------------------------


def infer_feature_group(col: str, cfg: PipelineConfig) -> str:
    if col in cfg.id_cols:
        return "identifier"
    if col in cfg.label_cols or col == cfg.main_label:
        return "label"
    if col.startswith("win_"):
        return "windowed_model_c"
    if col.startswith("vital_"):
        return "temporal_vitals"
    if col.startswith("lab_"):
        return "temporal_labs"
    if col.startswith(("inputevents_", "outputevents_", "procedureevents_")):
        return "raw_icu_events"
    if col.startswith(("ventilation_", "ventilator_", "oxygen_", "o2_")):
        return "respiratory_support"
    if any(col.startswith(v + "_") for v in cfg.vaso_tables) or col.startswith(
        "norepinephrine_equivalent"
    ):
        return "vasoactive"
    if col.startswith(("prescriptions_", "emar_", "microbiology_", "poe_")):
        return "raw_hosp_events"
    if col.startswith(("urine_", "rrt_", "dialysis_", "kdigo_", "aki_")):
        return "kidney_urine_rrt"
    if is_score_col(col):
        return "severity_scores"
    if col.startswith("posthoc_"):
        return "posthoc_coded"
    if col in cfg.leakage_or_future_cols:
        return "leakage_or_future_metadata"
    if col in cfg.deidentification_cols:
        return "deidentification_artifact"
    if col in cfg.timestamp_cols:
        return "timestamp_metadata"
    if col in cfg.analysis_only_cols:
        return "analysis_only"
    return "cohort_or_admin"


ORDER_DEPENDENT_SUFFIXES = ("_first", "_last", "_delta", "_slope_per_hour")
ORDER_AGNOSTIC_SUFFIXES = ("_mean", "_min", "_max", "_std", "_n")


def infer_representation(col: str, cfg: PipelineConfig) -> str:
    """Tag each column for the Model A (static) / B (temporal) / C (windowed) comparison."""
    if col.startswith("win_"):
        return "windowed_model_c"
    is_temporal = col.startswith("vital_") or col.startswith("lab_")
    if is_temporal and col.endswith(ORDER_DEPENDENT_SUFFIXES):
        return "order_dependent_model_b"
    if is_temporal and col.endswith(ORDER_AGNOSTIC_SUFFIXES):
        return "order_agnostic_model_a"
    if is_score_col(col):
        return "severity_score_reference"
    if col.startswith("posthoc_"):
        return "posthoc_reference"
    if col in cfg.id_cols or col in cfg.label_cols or col == cfg.main_label:
        return "identifier_or_label"
    if col in cfg.non_predictor_cols:
        return "excluded_non_predictor"
    return "static_admin_or_event_count"


def feature_metadata(
    cfg: PipelineConfig,
    full_columns,
    safe_no_scores_columns,
    windowed_columns,
) -> pd.DataFrame:
    meta = pd.DataFrame({"column": list(full_columns)})
    meta["feature_group"] = meta["column"].apply(lambda c: infer_feature_group(c, cfg))
    meta["representation"] = meta["column"].apply(lambda c: infer_representation(c, cfg))
    meta["in_prediction_safe_no_scores"] = meta["column"].isin(list(safe_no_scores_columns))
    meta["in_windowed_catalog"] = meta["column"].isin(list(windowed_columns))
    meta["is_label"] = meta["column"].isin(cfg.label_cols + [cfg.main_label])
    meta["is_identifier"] = meta["column"].isin(cfg.id_cols)
    meta["is_posthoc"] = meta["column"].str.startswith("posthoc_")
    meta["is_near_leakage_score"] = meta["column"].isin(cfg.near_leakage_score_cols)
    return meta