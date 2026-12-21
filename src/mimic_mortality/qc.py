"""Data-quality checks run against BigQuery."""

from __future__ import annotations

from typing import Callable

import pandas as pd

from .sql_templates import render_sql


def plausibility_check_sql(dataset: str, table_name: str, var: str, lo, hi) -> str:
    return render_sql(
        "exploration/plausibility_check.sql",
        dataset=dataset, table_name=table_name, var=var, lo=lo, hi=hi,
    )


def preview_plausibility_impact(
    read_sql: Callable[[str], pd.DataFrame], dataset: str, table_name: str, ranges: dict
) -> pd.DataFrame:
    """How many raw measurements each plausible range would set to NULL."""
    rows = []
    for var, (lo, hi) in ranges.items():
        try:
            r = read_sql(plausibility_check_sql(dataset, table_name, var, lo, hi))
            rows.append({
                "variable": var,
                "table": table_name,
                "n_total": int(r["n_total"][0]),
                "n_out_of_range": int(r["n_out_of_range"][0]),
            })
        except Exception as e:  # a column missing from this MIMIC version should not stop the run
            print(f"[skip] {table_name}.{var}: {e}")
    out = pd.DataFrame(rows)
    if not out.empty:
        out["pct_out_of_range"] = out["n_out_of_range"] / out["n_total"] * 100
    return out
