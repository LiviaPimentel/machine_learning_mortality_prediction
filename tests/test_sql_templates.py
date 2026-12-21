"""Every SQL template renders, and missing parameters fail loudly."""

import pytest
from jinja2 import UndefinedError

from mimic_mortality import PipelineConfig
from mimic_mortality.features import feature_block_sql
from mimic_mortality.sql_templates import list_templates, render_sql

CFG = PipelineConfig(project_id="test-project")
COHORT = "`test-project.work.cohort_labeled`"

FEATURE_BLOCKS = [
    "features_raw_icu_events",
    "features_respiratory_support",
    "features_vasoactive",
    "features_raw_hosp_events",
    "features_kidney_urine_rrt",
    "features_scores_benchmarks",
    "features_posthoc_coded",
]


def test_templates_are_shipped():
    templates = list_templates()
    assert "cohort/cohort_labeled.sql" in templates
    assert len([t for t in templates if t.startswith("features/")]) == len(FEATURE_BLOCKS)


@pytest.mark.parametrize("block", FEATURE_BLOCKS)
def test_feature_blocks_render(block):
    sql = feature_block_sql(block, CFG, COHORT)
    assert COHORT in sql
    assert "{{" not in sql and "{%" not in sql


def test_missing_parameter_raises():
    with pytest.raises(UndefinedError):
        render_sql("exploration/schema_inventory.sql")
