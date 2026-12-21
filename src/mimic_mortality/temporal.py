"""Generated SQL for time-varying variables (vital signs and labs).

These queries repeat one block per variable (a UNION ALL over dozens of columns), so they are
built in Python rather than kept as static .sql files. Everything here is a pure function of
its arguments: it returns SQL strings and never touches BigQuery, which makes it unit-testable.

Statistics per variable and ICU stay, over the first `obs_hours`:
    n, mean, min, max, std            order-agnostic (Model A)
    first, last, delta, slope_per_hour order-dependent (Model B)
slope_per_hour = Cov(hours_since_icu, value) / Var(hours_since_icu).
"""

from __future__ import annotations

from typing import Callable

import pandas as pd

from .config import PipelineConfig
from .sql_templates import render_sql

NUMERIC_TYPES = ["INT64", "FLOAT64", "NUMERIC", "BIGNUMERIC"]

VITALS_JOIN = "s.subject_id = c.subject_id AND s.stay_id = c.stay_id"
LABS_JOIN = "s.subject_id = c.subject_id AND s.hadm_id = c.hadm_id"


# --- Schema helpers ------------------------------------------------------------------------


def table_columns_sql(dataset: str, table_name: str) -> str:
    return render_sql("exploration/table_columns.sql", dataset=dataset, table_name=table_name)


def numeric_feature_columns(
    read_sql: Callable[[str], pd.DataFrame],
    dataset: str,
    table_name: str,
    exclude_cols=None,
) -> list[str]:
    """Numeric columns of a table, in declaration order, minus `exclude_cols`."""
    exclude_cols = exclude_cols or []
    cols = read_sql(table_columns_sql(dataset, table_name))
    selected = cols[
        cols["data_type"].isin(NUMERIC_TYPES) & ~cols["column_name"].isin(exclude_cols)
    ]["column_name"].tolist()
    return selected


# --- Whole-window temporal features (Models A and B) ---------------------------------------


def value_expr(source_alias: str, var: str, plausible_ranges: dict | None = None) -> str:
    """SAFE_CAST the raw value; if a plausible range is known, values outside it become NULL."""
    raw = f"SAFE_CAST({source_alias}.{var} AS FLOAT64)"
    if plausible_ranges and var in plausible_ranges:
        lo, hi = plausible_ranges[var]
        return f"CASE WHEN {raw} BETWEEN {lo} AND {hi} THEN {raw} ELSE NULL END"
    return raw


def _long_union_sql(
    variables: list[str],
    time_col: str,
    join_condition: str,
    source_alias: str = "s",
    cohort_alias: str = "c",
    plausible_ranges: dict | None = None,
) -> str:
    """One SELECT per variable -> long format (stay_id, charttime, variable, valuenum, hours)."""
    pieces = []
    for var in variables:
        v_expr = value_expr(source_alias, var, plausible_ranges)
        pieces.append(f"""
        SELECT
            {cohort_alias}.stay_id,
            {source_alias}.{time_col} AS charttime,
            '{var}' AS variable,
            {v_expr} AS valuenum,
            DATETIME_DIFF({source_alias}.{time_col}, {cohort_alias}.icu_intime, MINUTE) / 60.0 AS hours_since_icu
        FROM {{SOURCE_TABLE}} {source_alias}
        INNER JOIN {{COHORT_TABLE}} {cohort_alias}
            ON {join_condition}
        WHERE {source_alias}.{time_col} >= {cohort_alias}.icu_intime
          AND {source_alias}.{time_col} < DATETIME_ADD({cohort_alias}.icu_intime, INTERVAL {{OBS_HOURS}} HOUR)
          AND {v_expr} IS NOT NULL
        """)
    return "\nUNION ALL\n".join(pieces)


def temporal_feature_sql(
    cfg: PipelineConfig,
    cohort_table: str,
    source_dataset: str,
    source_table_name: str,
    variables: list[str],
    time_col: str,
    join_condition: str,
    output_prefix: str,
    plausible_ranges: dict | None = None,
    min_n_for_trajectory: int | None = None,
) -> str:
    """Wide table: one row per stay, `<prefix>_<variable>_<stat>` for every temporal stat.

    delta and slope_per_hour are NULL when a stay has fewer than `min_n_for_trajectory`
    measurements of that variable.
    """
    if min_n_for_trajectory is None:
        min_n_for_trajectory = cfg.min_n_for_trajectory

    source_ref = f"`{source_dataset}.{source_table_name}`"

    long_sql = _long_union_sql(
        variables=variables,
        time_col=time_col,
        join_condition=join_condition,
        plausible_ranges=plausible_ranges,
    )
    long_sql = long_sql.replace("{SOURCE_TABLE}", source_ref)
    long_sql = long_sql.replace("{COHORT_TABLE}", cohort_table)
    long_sql = long_sql.replace("{OBS_HOURS}", str(cfg.obs_hours))

    select_expressions = []
    for var in variables:
        safe_var = var.lower().replace(" ", "_").replace("-", "_").replace("/", "_")
        for stat in cfg.temporal_stats:
            select_expressions.append(
                f"MAX(IF(variable = '{var}', {stat}, NULL)) AS {output_prefix}_{safe_var}_{stat}"
            )
    select_sql = ",\n        ".join(select_expressions)

    return f"""
    WITH long AS (
        {long_sql}
    ),

    agg AS (
        SELECT
            stay_id,
            variable,
            COUNT(*) AS n,
            AVG(valuenum) AS mean,
            MIN(valuenum) AS min,
            MAX(valuenum) AS max,
            STDDEV_POP(valuenum) AS std,
            ARRAY_AGG(valuenum ORDER BY charttime ASC LIMIT 1)[SAFE_OFFSET(0)] AS first,
            ARRAY_AGG(valuenum ORDER BY charttime DESC LIMIT 1)[SAFE_OFFSET(0)] AS last,
            -- delta/slope are only trusted when there are enough measurements; below
            -- the threshold they are masked to NULL instead of a misleadingly precise number.
            CASE WHEN COUNT(*) >= {min_n_for_trajectory} THEN
                ARRAY_AGG(valuenum ORDER BY charttime DESC LIMIT 1)[SAFE_OFFSET(0)]
                  - ARRAY_AGG(valuenum ORDER BY charttime ASC LIMIT 1)[SAFE_OFFSET(0)]
            ELSE NULL END AS delta,
            CASE WHEN COUNT(*) >= {min_n_for_trajectory} THEN
                SAFE_DIVIDE(
                    COVAR_POP(hours_since_icu, valuenum),
                    VAR_POP(hours_since_icu)
                )
            ELSE NULL END AS slope_per_hour
        FROM long
        GROUP BY stay_id, variable
    )

    SELECT
        stay_id,
        {select_sql}
    FROM agg
    GROUP BY stay_id
    """


# --- Sub-window features (Model C) ---------------------------------------------------------


def resolve_window_source(base_var: str, cfg: PipelineConfig):
    """Map 'vital_heart_rate' / 'lab_chemistry_creatinine' to
    (source_table, raw_column, join_condition, plausible_ranges). Unknown -> all None."""
    if base_var.startswith("vital_"):
        return "vitalsign", base_var[len("vital_"):], VITALS_JOIN, cfg.plausible_ranges_vitals

    if base_var.startswith("lab_"):
        remainder = base_var[len("lab_"):]
        # longest table names first, so "complete_blood_count" wins over shorter prefixes
        for table_name in sorted(cfg.lab_tables, key=len, reverse=True):
            prefix = table_name + "_"
            if remainder.startswith(prefix):
                return table_name, remainder[len(prefix):], LABS_JOIN, cfg.plausible_ranges_labs

    return None, None, None, None


def time_bin_case_sql(window_bins, hours_col: str = "hours_since_icu") -> str:
    branches = [
        f"WHEN {hours_col} >= {s} AND {hours_col} < {e} THEN '{lbl}'" for s, e, lbl in window_bins
    ]
    return "CASE " + " ".join(branches) + " END"


def windowed_feature_sql(
    cfg: PipelineConfig,
    cohort_table: str,
    source_table: str,
    variables_and_cols: list[tuple[str, str]],
    time_col: str,
    join_condition: str,
    output_prefix: str,
    plausible_ranges: dict | None = None,
) -> str:
    """Model C statistics recomputed inside each sub-window.

    Args:
        variables_and_cols: list of (base_var_name, raw_column_name).
    """
    source_ref = f"`{cfg.derived}.{source_table}`"

    pieces = []
    for base_var, raw_col in variables_and_cols:
        v_expr = value_expr("s", raw_col, plausible_ranges)
        pieces.append(f"""
        SELECT
            c.stay_id,
            '{base_var}' AS variable,
            {v_expr} AS valuenum,
            DATETIME_DIFF(s.{time_col}, c.icu_intime, MINUTE) / 60.0 AS hours_since_icu,
            s.{time_col} AS charttime
        FROM {source_ref} s
        INNER JOIN {cohort_table} c ON {join_condition}
        WHERE s.{time_col} >= c.icu_intime
          AND s.{time_col} < DATETIME_ADD(c.icu_intime, INTERVAL {cfg.obs_hours} HOUR)
          AND {v_expr} IS NOT NULL
        """)
    long_sql = "\nUNION ALL\n".join(pieces)

    select_expressions = []
    for base_var, _ in variables_and_cols:
        for _, _, lbl in cfg.window_bins:
            for stat in cfg.window_stats:
                select_expressions.append(
                    f"MAX(IF(variable = '{base_var}' AND time_bin = '{lbl}', {stat}, NULL)) "
                    f"AS {output_prefix}_{base_var}_{lbl}_{stat}"
                )
    select_sql = ",\n        ".join(select_expressions)

    return f"""
    WITH long AS (
        {long_sql}
    ),
    binned AS (
        SELECT *, {time_bin_case_sql(cfg.window_bins)} AS time_bin
        FROM long
        WHERE hours_since_icu >= 0 AND hours_since_icu < {cfg.obs_hours}
    ),
    agg AS (
        SELECT
            stay_id,
            variable,
            time_bin,
            COUNT(*) AS n,
            AVG(valuenum) AS mean,
            MIN(valuenum) AS min,
            MAX(valuenum) AS max,
            ARRAY_AGG(valuenum ORDER BY charttime DESC LIMIT 1)[SAFE_OFFSET(0)] AS last
        FROM binned
        WHERE time_bin IS NOT NULL
        GROUP BY stay_id, variable, time_bin
    )
    SELECT stay_id, {select_sql}
    FROM agg
    GROUP BY stay_id
    """


def windowed_plan(cfg: PipelineConfig):
    """Group cfg.window_base_vars by source table.

    Returns (plan, unresolved) where plan is a list of dicts with keys source_table,
    variables_and_cols, join_condition, plausible_ranges, sorted by source table name.
    """
    resolved = [(bv,) + resolve_window_source(bv, cfg) for bv in cfg.window_base_vars]
    unresolved = [bv for bv, tbl, *_ in resolved if tbl is None]
    resolved = [r for r in resolved if r[1] is not None]

    plan = []
    for source_table in sorted({tbl for _, tbl, *_ in resolved}):
        rows = [r for r in resolved if r[1] == source_table]
        plan.append({
            "source_table": source_table,
            "variables_and_cols": [(bv, col) for bv, _, col, _, _ in rows],
            "join_condition": rows[0][3],
            "plausible_ranges": rows[0][4],
        })
    return plan, unresolved
