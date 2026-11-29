"""E8 machinery on synthetic data (no D1 label is looked at here)."""

import numpy as np
import pandas as pd
import pytest

from siliconai.physical_design_risk.clock import (
    generated_period,
    parse_period,
    split_design_id,
)
from siliconai.physical_design_risk.experiment import (
    ece,
    judge,
    logo_prevalence,
    logo_proba,
    metrics,
    reliability,
    run_e8,
)
from siliconai.physical_design_risk.table import FMAX_FP, LABEL_COL, STAGES, build


def test_period_parsing_and_generator_periods():
    assert parse_period("set clk_name core_clock\nset clk_period 0.82\n") == 0.82
    assert parse_period("create_clock -name clk -period 2.0 [get_ports {clk}]") == 2.0
    with pytest.raises(ValueError):
        parse_period("no clock here")
    assert split_design_id("sai_alu_w32_ihp-sg13g2") == ("sai_alu_w32", "ihp-sg13g2")
    # alu: 1.5 ns on nangate45, scaled by the gcd-period ratio elsewhere (asap7 in ps)
    assert generated_period("sai_alu_w32", "nangate45") == 1.5
    assert generated_period("sai_alu_w32", "asap7") == pytest.approx(1860.0)


def _synthetic(n_groups=8, seed=0):
    rng = np.random.default_rng(seed)
    rows, d3, periods = [], {}, {}
    for gi in range(n_groups):
        design = f"sai_alu_w{8 * (gi + 1)}"
        depth = 5 + 6 * gi
        d3[design] = {
            "design": design,
            "status": "ok",
            "features": {"g_depth": depth, "g_cells": 100 * (gi + 1), "y_ff_bits": 10.0},
        }
        for plat in ("nangate45", "sky130hd"):
            did = f"{design}_{plat}"
            t = 1.0 if plat == "nangate45" else 4.4
            periods[did] = {"period": t, "unit": "ns"}
            for rep in range(3):
                ws_fp = t * (0.6 - 0.12 * gi) + rng.normal(0, 0.01)
                rows.append(
                    {
                        "meta__run_id": f"{did}_r{rep}",
                        "meta__design_id": did,
                        "meta__design_group": f"g{gi}",
                        "meta__origin": "generated",
                        "cfg__CORE_UTILIZATION": 40.0,
                        LABEL_COL: ws_fp - 0.05 * t,
                        FMAX_FP: 1e9 / (t - ws_fp),  # register-to-register worst path
                        **{f"{c}__ws": ws_fp for c in STAGES.values()},
                        **{f"{c}__tns": min(ws_fp, 0) * 10 for c in STAGES.values()},
                    }
                )
    return pd.DataFrame(rows), d3, periods


def test_table_labels_normalised_slack_and_period_check():
    d1, d3, periods = _synthetic()
    df, q = build(d1, d3, periods)
    assert q["n_runs"] == 48 and q["period_violations"] == [] and q["period_exact_runs"] == 48
    assert df["pre_ok"].all() and {"ln_g_depth", "ln_period", "floorplan_wns_n"} <= set(df)
    assert (df["label"] == (d1[LABEL_COL] < 0).astype(int)).all()
    # an I/O-limited run: 1/fmax + WNS < T is still valid; > T is a violation
    d1b = d1.copy()
    d1b.loc[0, FMAX_FP] = 1e9 / 0.2
    d1b.loc[1, FMAX_FP] = 1e9 / 5.0
    _, q2 = build(d1b, d3, periods)
    assert [v["run"] for v in q2["period_violations"]] == [d1b.loc[1, "meta__run_id"]]
    assert q2["period_exact_runs"] == 46


def test_logo_models_and_baselines_hold_out_whole_groups():
    d1, d3, periods = _synthetic()
    df, _ = build(d1, d3, periods)
    p = logo_proba(df, ["floorplan_wns_n"], "lr")
    assert p.shape == (len(df),) and ((p >= 0) & (p <= 1)).all()
    b0 = logo_prevalence(df)
    g0 = (df["group"] == "g0").to_numpy()
    expected = df.loc[~g0].groupby("platform")["label"].mean()
    assert np.allclose(b0[g0], df.loc[g0, "platform"].map(expected))


def test_metrics_ece_reliability_and_judge():
    y = np.array([0, 0, 1, 1])
    perfect = metrics(y, y.astype(float))
    assert perfect["brier"] == 0 and perfect["pr_auc"] == 1 and perfect["ece"] == 0
    assert ece(y, np.full(4, 0.5)) == pytest.approx(0.0)  # mean p = observed rate in one bin
    assert ece(np.array([1, 1]), np.array([0.25, 0.25])) == pytest.approx(0.75)
    assert sum(b["n"] for b in reliability(y, np.array([0.1, 0.2, 0.8, 0.9]))) == 4
    assert judge({"ci_lo": -0.1, "ci_hi": -0.01}) == "supported"
    assert judge({"ci_lo": 0.01, "ci_hi": 0.1}).startswith("not supported (baseline")
    assert judge({"ci_lo": -0.1, "ci_hi": 0.1}) == "not supported (CI includes 0)"


def test_run_e8_end_to_end_on_synthetic_data():
    d1, d3, periods = _synthetic()
    df, _ = build(d1, d3, periods)
    out = run_e8(df, n_boot=50)
    assert set(out) >= {"H8a", "H8b", "progressive", "per_row"}
    assert set(out["H8b"]["metrics"]) == {"rule", "B0", "LRb", "HGBb"}
    assert set(out["progressive"]) == {"floorplan", "place_gp", "place_dp", "cts", "grt"}
    c = out["H8b"]["rule_confusion"]
    assert sum(c.values()) == len(df)
