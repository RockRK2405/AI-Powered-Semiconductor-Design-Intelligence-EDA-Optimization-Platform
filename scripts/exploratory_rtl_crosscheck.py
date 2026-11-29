"""AST vs Yosys agreement, and generic cell count vs real synthesis, on D1 v2 designs (P4-07).

Descriptive only (not pre-registered; docs/experiments.md §9). Two questions:

1. On real and generated designs, how often do the AST and Yosys features that measure the same
   hardware (docs/rtl_features.md §3) agree exactly? Disagreements are listed so that they can
   be explained, not hidden.
2. Is the technology-independent generic cell count ``g_cells`` a sensible size measure? It is
   compared (Spearman rank correlation, log-log Pearson) with the real post-synthesis standard
   cell count that ORFS reported for the same design on each platform in D1 v2.

Usage: python scripts/exploratory_rtl_crosscheck.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import pearsonr, spearmanr

PAIRS = ("ff_bits", "mem_bits", "mul", "addsub", "divmod", "instances", "hier_depth")
AST_NAME = {"mul": "op_mul", "addsub": "op_addsub", "divmod": "op_divmod"}
SYNTH_CELLS = "m__1_synth__synth__design__instance__count__stdcell"
PLATFORMS = ("asap7", "gf180", "ihp-sg13g2", "nangate45", "sky130hd")


def strip_platform(design_id: str) -> str:
    for p in PLATFORMS:
        if design_id.endswith("_" + p):
            return design_id[: -len(p) - 1]
    return design_id


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", type=Path, default=Path("data/d3/rtl_features_d1v2.jsonl"))
    ap.add_argument("--d1", type=Path, default=Path("data/d1/d1_v2.parquet"))
    ap.add_argument("--out", type=Path, default=Path("experiments/exploratory_rtl_crosscheck.json"))
    args = ap.parse_args()

    rows = [json.loads(line) for line in args.features.read_text().splitlines()]
    both = [r for r in rows if r.get("stage_ok", {}).get("ast") and r["stage_ok"].get("yosys")]
    agreement, disagreements = {}, []
    for f in PAIRS:
        a_key, y_key = "ast_" + AST_NAME.get(f, f), "y_" + f
        same = [r["features"][a_key] == r["features"][y_key] for r in both]
        agreement[f] = {"agree": int(sum(same)), "n": len(same)}
        for r, ok in zip(both, same, strict=True):
            if not ok:
                disagreements.append(
                    {
                        "design": r["design"],
                        "feature": f,
                        "ast": r["features"][a_key],
                        "yosys": r["features"][y_key],
                    }
                )

    # generic cells vs real synthesized standard cells (one point per design x platform run)
    d1 = pd.read_parquet(args.d1, columns=["meta__design_id", "meta__platform", SYNTH_CELLS])
    d1["design"] = d1.meta__design_id.map(strip_platform)
    g = pd.DataFrame(
        [{"design": r["design"], "g_cells": r["features"].get("g_cells")} for r in rows]
    ).dropna()
    m = (
        d1.dropna(subset=[SYNTH_CELLS])
        .groupby(["design", "meta__platform"], as_index=False)[SYNTH_CELLS]
        .median()
        .merge(g, on="design")
    )
    per_platform = {}
    for plat, sub in m.groupby("meta__platform"):
        if len(sub) >= 5:
            per_platform[plat] = {
                "n_designs": len(sub),
                "spearman": round(float(spearmanr(sub.g_cells, sub[SYNTH_CELLS])[0]), 3),
            }
    lx, ly = np.log10(m.g_cells.astype(float)), np.log10(m[SYNTH_CELLS].astype(float))
    out = {
        "exploratory": True,
        "n_designs": len(rows),
        "n_with_ast_and_yosys": len(both),
        "agreement": agreement,
        "disagreements": disagreements,
        "g_cells_vs_synth_stdcells": {
            "n_points": len(m),
            "n_designs": int(m.design.nunique()),
            "spearman_all": round(float(spearmanr(m.g_cells, m[SYNTH_CELLS])[0]), 3),
            "pearson_log10_all": round(float(pearsonr(lx, ly)[0]), 3),
            "per_platform": per_platform,
        },
    }
    args.out.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "disagreements"}, indent=1))
    for d in disagreements:
        print(d)


if __name__ == "__main__":
    main()
