"""Hourly trajectory grid (Model D): the whole 0-24h course of each variable, not a summary.

Two steps, kept apart on purpose:

* SQL (BigQuery): one row per (stay, variable, bin) with the mean and the number of
  measurements inside the bin. Only non-empty bins are returned (long format, small).
* Python (pandas/numpy): pivot to a (stays, bins, variables) tensor, optional forward fill,
  and flatten to the wide table a tree model reads. Lives in `hourly_features.py`
  (no repository imports, so notebook 03 can embed it) and is re-exported here.

Same cohort, same observation window and same time origin (icu_intime) as Models A/B/C, so
no measurement at or after hour `obs_hours` can enter. The cohort is the landmark cohort
(ICU stay >= obs_hours), hence every stay has the full grid in front of it.
"""

from __future__ import annotations

from .config import PipelineConfig
from .hourly_features import (  # noqa: F401  (re-exported: notebooks use `hourly.<name>`)
    LONG_COLUMNS,
    build_hourly_features,
    flatten_hourly,
    forward_fill,
    hourly_coverage,
    hourly_tensor,
    summary_columns_for,
)
from .temporal import resolve_window_source, value_expr


# --- SQL -----------------------------------------------------------------------------------


def n_hourly_bins(cfg: PipelineConfig) -> int:
    if cfg.obs_hours % cfg.hourly_bin_hours != 0:
        raise ValueError(
            f"obs_hours ({cfg.obs_hours}) must be a multiple of hourly_bin_hours "
            f"({cfg.hourly_bin_hours})."
        )
    return cfg.obs_hours // cfg.hourly_bin_hours


def hourly_plan(cfg: PipelineConfig):
    """Group cfg.hourly_vars by source table (same resolution rules as Model C).

    Returns (plan, unresolved). Each plan step has source_table, variables_and_cols,
    join_condition and plausible_ranges (None unless cfg.hourly_apply_plausibility).
    """
    resolved = [(bv,) + resolve_window_source(bv, cfg) for bv in cfg.hourly_vars]
    unresolved = [r[0] for r in resolved if r[1] is None]
    resolved = [r for r in resolved if r[1] is not None]

    plan = []
    for source_table in sorted({r[1] for r in resolved}):
        rows = [r for r in resolved if r[1] == source_table]
        plan.append({
            "source_table": source_table,
            "variables_and_cols": [(r[0], r[2]) for r in rows],
            "join_condition": rows[0][3],
            "plausible_ranges": rows[0][4] if cfg.hourly_apply_plausibility else None,
        })
    return plan, unresolved


def hourly_long_sql(
    cfg: PipelineConfig,
    cohort_table: str,
    source_table: str,
    variables_and_cols: list[tuple[str, str]],
    join_condition: str,
    plausible_ranges: dict | None = None,
    time_col: str = "charttime",
) -> str:
    """(stay_id, variable, bin, mean, n) for one source table, non-empty bins only.

    bin = floor(hours since ICU admission / hourly_bin_hours), in 0..n_bins-1.
    Time is taken in seconds so that the bin and the window filter agree exactly (a
    minute-level DATETIME_DIFF counts boundaries crossed and can disagree by one bin
    for a record within a minute of the edge).
    """
    n_bins = n_hourly_bins(cfg)
    source_ref = f"`{cfg.derived}.{source_table}`"

    pieces = []
    for base_var, raw_col in variables_and_cols:
        v_expr = value_expr("s", raw_col, plausible_ranges)
        pieces.append(f"""
        SELECT
            c.stay_id,
            '{base_var}' AS variable,
            {v_expr} AS valuenum,
            DATETIME_DIFF(s.{time_col}, c.icu_intime, SECOND) / 3600.0 AS hours_since_icu
        FROM {source_ref} s
        INNER JOIN {cohort_table} c ON {join_condition}
        WHERE s.{time_col} >= c.icu_intime
          AND s.{time_col} < DATETIME_ADD(c.icu_intime, INTERVAL {cfg.obs_hours} HOUR)
          AND {v_expr} IS NOT NULL
        """)
    long_sql = "\nUNION ALL\n".join(pieces)

    return f"""
    WITH long AS (
        {long_sql}
    ),
    binned AS (
        SELECT
            stay_id,
            variable,
            valuenum,
            CAST(FLOOR(hours_since_icu / {cfg.hourly_bin_hours}) AS INT64) AS bin
        FROM long
    )
    SELECT
        stay_id,
        variable,
        bin,
        AVG(valuenum) AS mean,
        COUNT(*) AS n
    FROM binned
    WHERE bin BETWEEN 0 AND {n_bins - 1}
    GROUP BY stay_id, variable, bin
    """


def hourly_union_sql(table_refs: list[str]) -> str:
    """Stack the per-source tables into one long table."""
    cols = ", ".join(LONG_COLUMNS)
    return "\nUNION ALL\n".join(f"SELECT {cols} FROM {t}" for t in table_refs)
