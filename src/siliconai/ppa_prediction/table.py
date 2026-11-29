"""The E6 table: one row per design × platform, RTL features joined with ORFS PPA targets.

docs/experiments.md §12. Features come only from the D3 RTL feature table (``ast_*``, ``y_*``,
``g_*``) plus the platform one-hot. ORFS metrics appear only as targets (``t_*``), as medians over
the unit's runs.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

PLATFORMS = ("asap7", "gf180", "ihp-sg13g2", "nangate45", "sky130hd")
FEATURE_PREFIXES = ("ast_", "y_", "g_", "plat__")
TARGETS = {
    "t_area": "m__1_synth__synth__design__instance__area__stdcell",
    "t_cells": "m__1_synth__synth__design__instance__count__stdcell",
    "t_fmax": "m__2_1_floorplan__floorplan__timing__fmax",
    "t_power": "m__2_1_floorplan__floorplan__power__total",
}
PRIMARY = "t_area"
# Pre-registered exclusions (§12): on this platform the ORFS top is not the RTL the features
# describe.
EXCLUDE_UNITS = {("riscv32i", "asap7")}


def strip_platform(design_id: str) -> str:
    for p in PLATFORMS:
        if design_id.endswith("_" + p):
            return design_id[: -len(p) - 1]
    return design_id


def load_d3(path: Path) -> dict[str, dict]:
    rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    return {r["design"]: r for r in rows}


def feature_columns(df: pd.DataFrame, prefixes: tuple[str, ...] = FEATURE_PREFIXES) -> list[str]:
    return [c for c in df.columns if c.startswith(prefixes)]


def build_units(d1: pd.DataFrame, d3: dict[str, dict]) -> tuple[pd.DataFrame, dict]:
    """Return (units table, data-quality report)."""
    df = d1.copy()
    df["design"] = df["meta__design_id"].map(strip_platform)
    complete = {k for k, r in d3.items() if r.get("status") == "ok"}
    excluded = sorted(set(df["design"]) - complete)
    df = df[df["design"].isin(complete)]
    pairs = list(zip(df["design"], df["meta__platform"], strict=True))
    df = df[[p not in EXCLUDE_UNITS for p in pairs]]

    rows, spread = [], {t: [] for t in TARGETS}
    for (design, plat), g in df.groupby(["design", "meta__platform"], sort=True):
        row = {
            "design": design,
            "design_group": g["meta__design_group"].iloc[0],
            "platform": plat,
            "origin": g["meta__origin"].iloc[0],
            "n_runs": len(g),
        }
        for t, col in TARGETS.items():
            v = g[col].to_numpy(dtype=float)
            v = v[np.isfinite(v) & (v > 0)]
            row[t] = float(np.log(np.median(v))) if v.size else np.nan
            if v.size > 1:
                spread[t].append(float(v.max() / v.min() - 1.0))
        for p in PLATFORMS:
            row[f"plat__{p}"] = float(plat == p)
        feats = d3[design]["features"]
        row.update({k: float(v) for k, v in feats.items()})
        rows.append(row)
    units = pd.DataFrame(rows)
    quality = {
        "n_units": len(units),
        "n_designs": int(units["design"].nunique()),
        "n_groups": int(units["design_group"].nunique()),
        "excluded_designs": excluded,
        "excluded_units": sorted(map(list, EXCLUDE_UNITS)),
        "missing_targets": {t: int(units[t].isna().sum()) for t in TARGETS},
        "within_unit_spread": {
            t: {
                "units_with_repeats": len(v),
                "median": float(np.median(v)) if v else None,
                "max": float(np.max(v)) if v else None,
            }
            for t, v in spread.items()
        },
    }
    return units, quality
