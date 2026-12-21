"""Hourly trajectory grid, numeric part (Model D): long table -> tensor -> wide features.

Pure numpy/pandas, no dependency on the rest of the package, so notebook 03 (which does not
import the repository) can embed this file as it is. The SQL that produces the long table is
in `hourly.py`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

LONG_COLUMNS = ["stay_id", "variable", "bin", "mean", "n"]


def hourly_tensor(
    long_df: pd.DataFrame,
    stay_ids,
    base_vars: list[str],
    n_bins: int,
    value_col: str = "mean",
    fill: float = np.nan,
) -> np.ndarray:
    """float32 array (stays, bins, variables). Empty cells hold `fill` (NaN for values, 0 for n).

    Row order follows `stay_ids`; stays with no measurement at all are kept (all `fill`).
    Fails loudly on stays outside the cohort, unknown variables, out-of-range bins and
    duplicated (stay, variable, bin) rows.
    """
    stay_index = pd.Index(np.asarray(stay_ids, dtype="int64"))
    if not stay_index.is_unique:
        raise ValueError("stay_ids has duplicates.")
    var_index = pd.Index(base_vars)
    if not var_index.is_unique:
        raise ValueError("base_vars has duplicates.")

    rows = stay_index.get_indexer(long_df["stay_id"].to_numpy(dtype="int64"))
    cols = var_index.get_indexer(long_df["variable"])
    bins = long_df["bin"].to_numpy(dtype="int64")

    if (rows < 0).any():
        raise ValueError("long_df has stay_id values outside the cohort.")
    if (cols < 0).any():
        bad = sorted(set(long_df["variable"][cols < 0]))
        raise ValueError(f"long_df has variables not in base_vars: {bad[:5]}")
    if len(bins) and (bins.min() < 0 or bins.max() >= n_bins):
        raise ValueError(f"bin outside 0..{n_bins - 1}: a measurement outside the window.")
    if long_df.duplicated(["stay_id", "variable", "bin"]).any():
        raise ValueError("duplicated (stay_id, variable, bin) rows.")

    out = np.full((len(stay_index), n_bins, len(var_index)), fill, dtype=np.float32)
    out[rows, bins, cols] = long_df[value_col].to_numpy(dtype=np.float32)
    return out


def forward_fill(tensor: np.ndarray) -> np.ndarray:
    """Carry the last observed value forward along the bin axis (axis 1).

    Bins before a variable's first measurement stay NaN. Only past information is used.
    """
    observed = ~np.isnan(tensor)
    t = np.arange(tensor.shape[1])[None, :, None]
    last_idx = np.maximum.accumulate(np.where(observed, t, 0), axis=1)
    seen = np.maximum.accumulate(observed, axis=1)
    filled = np.take_along_axis(tensor, last_idx, axis=1)
    filled[~seen] = np.nan
    return filled


def flatten_hourly(
    tensor: np.ndarray,
    stay_ids,
    base_vars: list[str],
    suffix: str = "",
    prefix: str = "hr",
) -> pd.DataFrame:
    """Wide table: stay_id + `<prefix>_<variable>_h<bin><suffix>`, variable-major order."""
    n_stays, n_bins, n_vars = tensor.shape
    flat = tensor.transpose(0, 2, 1).reshape(n_stays, n_vars * n_bins)
    names = [f"{prefix}_{v}_h{b:02d}{suffix}" for v in base_vars for b in range(n_bins)]
    df = pd.DataFrame(flat, columns=names)
    df.insert(0, "stay_id", np.asarray(stay_ids, dtype="int64"))
    return df


def build_hourly_features(
    long_df: pd.DataFrame,
    stay_ids,
    base_vars: list[str],
    n_bins: int,
    representation: str = "locf",
    include_counts: bool = False,
) -> pd.DataFrame:
    """Model D feature table, one row per stay.

    representation:
      "raw"   bin mean as measured, NaN where nothing was measured;
      "locf"  last observation carried forward (the value known at the end of each bin),
              NaN before the first measurement.
    include_counts: also `<...>_n`, the number of measurements per bin (0 when none).
    """
    if representation not in {"raw", "locf"}:
        raise ValueError("representation must be 'raw' or 'locf'.")
    values = hourly_tensor(long_df, stay_ids, base_vars, n_bins, "mean")
    if representation == "locf":
        values = forward_fill(values)
    out = flatten_hourly(values, stay_ids, base_vars)
    if include_counts:
        counts = hourly_tensor(long_df, stay_ids, base_vars, n_bins, "n", fill=0.0)
        out = out.merge(flatten_hourly(counts, stay_ids, base_vars, suffix="_n"), on="stay_id")
    return out


def hourly_coverage(tensor: np.ndarray, base_vars: list[str]) -> pd.DataFrame:
    """Per variable: share of stays with any measurement and mean number of non-empty bins."""
    observed = ~np.isnan(tensor)
    return pd.DataFrame({
        "variable": base_vars,
        "pct_stays_with_any": observed.any(axis=1).mean(axis=0) * 100,
        "mean_nonempty_bins": observed.sum(axis=1).mean(axis=0),
        "n_bins": tensor.shape[1],
    }).sort_values("pct_stays_with_any", ascending=False, ignore_index=True)


# --- Controls: the same variables, summarised (Models A/B restricted) -----------------------


def summary_columns_for(base_vars: list[str], stats, available) -> tuple[list[str], list[str]]:
    """Columns `<base_var>_<stat>` of the whole-window catalog for the given variables.

    Used to build A22/B22 (Model A/B restricted to the hourly variables). Returns
    (found, missing); `missing` are columns pruned for sparsity or not in the catalog.
    """
    available = set(available)
    wanted = [f"{v}_{s}" for v in base_vars for s in stats]
    return [c for c in wanted if c in available], [c for c in wanted if c not in available]
