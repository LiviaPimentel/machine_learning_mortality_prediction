"""Generated SQL for the temporal (Models A/B) and windowed (Model C) features."""

import pandas as pd

from mimic_mortality import PipelineConfig
from mimic_mortality import temporal

CFG = PipelineConfig(project_id="test-project")
COHORT = "`test-project.work.cohort_labeled`"


def test_value_expr_applies_plausible_range_only_when_known():
    ranges = {"heart_rate": (20, 250)}
    assert temporal.value_expr("s", "heart_rate", ranges) == (
        "CASE WHEN SAFE_CAST(s.heart_rate AS FLOAT64) BETWEEN 20 AND 250 "
        "THEN SAFE_CAST(s.heart_rate AS FLOAT64) ELSE NULL END"
    )
    assert temporal.value_expr("s", "sodium", ranges) == "SAFE_CAST(s.sodium AS FLOAT64)"
    assert temporal.value_expr("s", "heart_rate") == "SAFE_CAST(s.heart_rate AS FLOAT64)"


def test_numeric_feature_columns_filters_types_and_exclusions():
    def fake_read_sql(_query):
        return pd.DataFrame({
            "column_name": ["subject_id", "charttime", "heart_rate", "temperature_site", "sbp"],
            "data_type": ["INT64", "DATETIME", "FLOAT64", "STRING", "NUMERIC"],
        })

    cols = temporal.numeric_feature_columns(
        fake_read_sql, CFG.derived, "vitalsign", exclude_cols=CFG.vitals_exclude)
    assert cols == ["heart_rate", "sbp"]


def test_temporal_sql_is_limited_to_the_observation_window():
    sql = temporal.temporal_feature_sql(
        CFG, COHORT,
        source_dataset=CFG.derived, source_table_name="vitalsign",
        variables=["heart_rate", "sbp"], time_col="charttime",
        join_condition=temporal.VITALS_JOIN, output_prefix="vital",
    )
    assert f"INTERVAL {CFG.obs_hours} HOUR" in sql
    assert ">= c.icu_intime" in sql
    for var in ["heart_rate", "sbp"]:
        for stat in CFG.temporal_stats:
            assert f"vital_{var}_{stat}" in sql


def test_resolve_window_source():
    table, col, join, ranges = temporal.resolve_window_source("vital_heart_rate", CFG)
    assert (table, col, join) == ("vitalsign", "heart_rate", temporal.VITALS_JOIN)
    assert ranges is CFG.plausible_ranges_vitals

    # Longest table name wins: "complete_blood_count" must not be split at a shorter prefix.
    table, col, join, _ = temporal.resolve_window_source("lab_complete_blood_count_wbc", CFG)
    assert (table, col, join) == ("complete_blood_count", "wbc", temporal.LABS_JOIN)

    assert temporal.resolve_window_source("unknown_var", CFG) == (None, None, None, None)


def test_windowed_plan_covers_every_base_variable():
    plan, unresolved = temporal.windowed_plan(CFG)
    assert unresolved == []
    planned = [bv for step in plan for bv, _ in step["variables_and_cols"]]
    assert sorted(planned) == sorted(CFG.window_base_vars)


def test_time_bins_match_the_config():
    case = temporal.time_bin_case_sql(CFG.window_bins)
    for start, end, label in CFG.window_bins:
        assert f">= {start} AND hours_since_icu < {end} THEN '{label}'" in case


def test_windowed_sql_applies_plausibility_and_names_columns():
    plan, _ = temporal.windowed_plan(CFG)
    step = next(s for s in plan if s["source_table"] == "vitalsign")
    sql = temporal.windowed_feature_sql(
        CFG, COHORT,
        source_table=step["source_table"], variables_and_cols=step["variables_and_cols"],
        time_col="charttime", join_condition=step["join_condition"],
        output_prefix="win", plausible_ranges=step["plausible_ranges"],
    )
    assert "BETWEEN 20 AND 250" in sql          # heart_rate plausible range
    _, _, label = CFG.window_bins[0]
    assert f"win_vital_heart_rate_{label}_mean" in sql
