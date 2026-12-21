"""Cohort definition: inclusion filters, labeled cohort and exclusion funnel."""

from __future__ import annotations

from .config import PipelineConfig
from .sql_templates import render_sql


def cohort_filters(cfg: PipelineConfig) -> list[str]:
    """Inclusion criteria applied to the labeled cohort, in order, as SQL predicates."""
    filters = [f"admission_age >= {cfg.min_age}"]
    if cfg.first_icu_stay_only:
        filters.append("patient_icu_stay_seq = 1")
    landmark = cfg.min_icu_los_hours_for_inclusion
    if landmark is not None:
        # Elapsed minutes, not DATETIME_DIFF(..., HOUR), which counts hour boundaries and would
        # let a stay of 23h05 pass as 24h.
        filters.append(f"DATETIME_DIFF(icu_outtime, icu_intime, MINUTE) >= {landmark * 60}")
        if cfg.exclude_death_before_landmark:
            filters.append(
                f"(deathtime IS NULL OR deathtime >= DATETIME_ADD(icu_intime, INTERVAL {landmark} HOUR))"
            )
    return filters


def cohort_sql(cfg: PipelineConfig) -> str:
    return render_sql(
        "cohort/cohort_labeled.sql", **cfg.template_params(), filters=cohort_filters(cfg)
    )


def exclusion_funnel_sql(cfg: PipelineConfig) -> str:
    # With no minimum LOS the last step reports the count unchanged (stays are flagged, not
    # excluded).
    landmark = cfg.min_icu_los_hours_for_inclusion
    return render_sql(
        "cohort/exclusion_funnel.sql",
        **cfg.template_params(),
        los_threshold=landmark if landmark is not None else -1,
        death_landmark=landmark if cfg.exclude_death_before_landmark else None,
    )
