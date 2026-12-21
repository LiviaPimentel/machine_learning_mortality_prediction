"""Prediction-safe column selection and the Model A/B/C representation tags."""

import pandas as pd
import pytest

from mimic_mortality import PipelineConfig
from mimic_mortality import catalog

CFG = PipelineConfig(project_id="test-project")

COLUMNS = [
    "subject_id", "hadm_id", "stay_id",
    "label_hospital_mortality", "label_icu_mortality",
    "admission_age", "gender", "first_careunit", "last_careunit",
    "deathtime", "dischtime", "icu_los_hours", "icu_intime", "anchor_age",
    "vital_heart_rate_mean", "vital_heart_rate_slope_per_hour",
    "lab_chemistry_bun_last", "win_vital_heart_rate_0_6h_mean",
    "score_sapsii", "score_sapsii_prob", "sepsis3_flag",
    "posthoc_charlson_age_score",
]


@pytest.fixture
def safe():
    return catalog.prediction_safe_columns(CFG, COLUMNS)


def test_identifiers_labels_and_future_fields_are_never_predictors(safe):
    forbidden = (CFG.id_cols + CFG.label_cols + CFG.leakage_or_future_cols
                 + CFG.timestamp_cols + CFG.deidentification_cols)
    for col in forbidden:
        assert col not in safe.safe
        assert col not in safe.safe_no_scores


def test_posthoc_columns_are_excluded(safe):
    assert safe.posthoc_cols == ["posthoc_charlson_age_score"]
    assert "posthoc_charlson_age_score" not in safe.safe


def test_scores_only_in_the_scored_variant(safe):
    for col in ["score_sapsii", "score_sapsii_prob", "sepsis3_flag"]:
        assert col in safe.safe
        assert col not in safe.safe_no_scores


def test_clinical_features_are_kept(safe):
    for col in ["admission_age", "gender", "first_careunit", "vital_heart_rate_mean",
                "lab_chemistry_bun_last", "win_vital_heart_rate_0_6h_mean"]:
        assert col in safe.safe_no_scores


@pytest.mark.parametrize("col, expected", [
    ("vital_heart_rate_mean", "order_agnostic_model_a"),
    ("vital_heart_rate_n", "order_agnostic_model_a"),
    ("vital_heart_rate_slope_per_hour", "order_dependent_model_b"),
    ("lab_chemistry_bun_last", "order_dependent_model_b"),
    ("lab_chemistry_bun_delta", "order_dependent_model_b"),
    ("win_vital_heart_rate_0_6h_mean", "windowed_model_c"),
    ("score_sapsii_prob", "severity_score_reference"),
    ("posthoc_charlson_age_score", "posthoc_reference"),
    ("stay_id", "identifier_or_label"),
    ("label_hospital_mortality", "identifier_or_label"),
    ("last_careunit", "excluded_non_predictor"),
    ("admission_age", "static_admin_or_event_count"),
])
def test_representation_tags(col, expected):
    assert catalog.infer_representation(col, CFG) == expected


def test_missing_report_ignores_identifiers():
    df = pd.DataFrame({"stay_id": [1, 2], "a": [1.0, None], "b": [None, None]})
    report = catalog.missing_report(df)
    assert list(report["column"]) == ["b", "a"]
    assert list(report["missing_rate"]) == [1.0, 0.5]


def test_feature_metadata_flags():
    meta = catalog.feature_metadata(
        CFG, full_columns=COLUMNS,
        safe_no_scores_columns=catalog.prediction_safe_columns(CFG, COLUMNS).safe_no_scores,
        windowed_columns=["stay_id", "win_vital_heart_rate_0_6h_mean"],
    ).set_index("column")
    assert meta.loc["score_sapsii_prob", "is_near_leakage_score"]
    assert not meta.loc["score_sapsii_prob", "in_prediction_safe_no_scores"]
    assert meta.loc["win_vital_heart_rate_0_6h_mean", "in_windowed_catalog"]
    assert meta.loc["stay_id", "is_identifier"]
