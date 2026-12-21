"""Cohort definition: inclusion filters and the rendered cohort SQL (no BigQuery needed)."""

from mimic_mortality import PipelineConfig
from mimic_mortality.cohort import cohort_filters, cohort_sql, exclusion_funnel_sql


def test_default_filters_follow_the_landmark_design():
    filters = cohort_filters(PipelineConfig())
    assert filters[0] == "admission_age >= 18"
    assert "patient_icu_stay_seq = 1" in filters
    # Minimum stay measured in elapsed minutes (24 h), not in hour boundaries.
    assert "DATETIME_DIFF(icu_outtime, icu_intime, MINUTE) >= 1440" in filters
    assert any("deathtime IS NULL OR deathtime >=" in f for f in filters)


def test_filters_can_be_relaxed():
    cfg = PipelineConfig(first_icu_stay_only=False, min_icu_los_hours_for_inclusion=None)
    assert cohort_filters(cfg) == ["admission_age >= 18"]


def test_death_filter_only_applies_with_a_landmark():
    cfg = PipelineConfig(exclude_death_before_landmark=False)
    assert not any("deathtime" in f for f in cohort_filters(cfg))


def test_cohort_sql_uses_configured_sources_and_filters():
    cfg = PipelineConfig(project_id="test-project")
    sql = cohort_sql(cfg)
    assert cfg.icu in sql and cfg.hosp in sql
    for f in cohort_filters(cfg):
        assert f in sql


def test_exclusion_funnel_renders():
    sql = exclusion_funnel_sql(PipelineConfig(project_id="test-project"))
    assert "SELECT" in sql.upper()
