"""Fixed-SQL feature blocks: one template in sql/features/ -> one work table."""

from __future__ import annotations

from .config import PipelineConfig
from .sql_templates import render_sql

# work table name -> template. Order matches the notebook sections.
FEATURE_BLOCKS: dict[str, str] = {
    "features_raw_icu_events": "features/icu_events.sql",
    "features_respiratory_support": "features/respiratory_support.sql",
    "features_vasoactive": "features/vasoactive.sql",
    "features_raw_hosp_events": "features/hosp_events.sql",
    "features_kidney_urine_rrt": "features/kidney_urine_rrt.sql",
    "features_scores_benchmarks": "features/scores_benchmarks.sql",
    "features_posthoc_coded": "features/posthoc_coded.sql",
}


def feature_block_sql(table_name: str, cfg: PipelineConfig, cohort_table: str) -> str:
    """Render the SQL for one feature block.

    Args:
        table_name: a key of FEATURE_BLOCKS.
        cohort_table: backtick-quoted reference to the labeled cohort table.
    """
    return render_sql(
        FEATURE_BLOCKS[table_name],
        **cfg.template_params(),
        cohort_table=cohort_table,
        vaso_tables=cfg.vaso_tables,
    )
