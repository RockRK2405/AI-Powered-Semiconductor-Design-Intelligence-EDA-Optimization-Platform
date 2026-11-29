"""Exploratory follow-up to E8 (NOT pre-registered; docs/experiments.md §9).

After E8 ran, the per-group labels showed that setup violation is almost a function of design
*origin*: every ORFS group always fails and every generated group passes (bar 1 run). The
pre-registered baseline B0 (platform prevalence) does not know the origin. This script asks:

1. How good is an origin-only predictor (training-fold prevalence per origin, LOGO)?
2. Does LRa (ln depth, ln period, ln cells, platform) beat it?
3. Within each origin, is there any label variation for a pre-run model to learn?
4. LRa's standardised coefficients when fitted on all rows (descriptive).

Usage: python scripts/exploratory_e8.py
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from siliconai.physical_design_risk.experiment import PLATS, PRE_LR, _lr
from siliconai.physical_design_risk.table import build, load_inputs
from siliconai.runtime_intelligence.evaluate import group_bootstrap_diff


def main() -> None:
    d1, d3, periods, m1, m3 = load_inputs(
        Path("data/d1/d1_v2.manifest.json"),
        Path("data/d3/d3_v2.manifest.json"),
        Path("data/d1/clock_periods.json"),
    )
    df, _ = build(d1, d3, periods)
    rec = json.loads(
        Path(f"experiments/e8_{m1['content_hash']}_{m3['content_hash']}.json").read_text()
    )
    rows = {r["run_id"]: r for r in rec["per_row"]["pre"]}
    pre = df[df["pre_ok"] & df["period_ok"]].reset_index(drop=True)
    y = pre["label"].to_numpy()
    g = pre["group"].to_numpy()
    lra = np.array([rows[r]["LRa"] for r in pre["run_id"]])
    origin_p = np.zeros(len(pre))
    for grp in sorted(pre["group"].unique()):
        te = (pre["group"] == grp).to_numpy()
        rate = pre[~te].groupby("origin")["label"].mean()
        origin_p[te] = pre.loc[te, "origin"].map(rate).fillna(pre.loc[~te, "label"].mean())
    model = _lr().fit(pre[PRE_LR + PLATS], y)
    out = {
        "exploratory": True,
        "d1_hash": m1["content_hash"],
        "d3_hash": m3["content_hash"],
        "label_rate_by_group": pre.groupby("group")["label"].mean().round(3).to_dict(),
        "label_rate_by_origin": pre.groupby("origin")["label"].mean().round(3).to_dict(),
        "brier": {
            "origin_only": float(np.mean((origin_p - y) ** 2)),
            "LRa": float(np.mean((lra - y) ** 2)),
        },
        "LRa_minus_origin_only": group_bootstrap_diff(
            (lra - y) ** 2, (origin_p - y) ** 2, g, seed=0
        ),
        "LRa_coefficients_standardised": dict(
            zip(PRE_LR + PLATS, np.round(model[-1].coef_[0], 3).tolist(), strict=True)
        ),
        "period_overlap_nangate45_ns": {
            o: sorted(
                pre[(pre["platform"] == "nangate45") & (pre["origin"] == o)]["period"].unique()
            )
            for o in ("generated", "orfs")
        },
    }
    path = Path("experiments") / f"exploratory_e8_{m1['content_hash']}_{m3['content_hash']}.json"
    path.write_text(json.dumps(out, indent=2, sort_keys=True, default=float) + "\n")
    print(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    main()
