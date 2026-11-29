"""E6 machinery on synthetic data (no real targets are looked at here)."""

import numpy as np
import pandas as pd
import pytest

from siliconai.ppa_prediction.experiment import judge, run_target
from siliconai.ppa_prediction.models import LogLinearSize, make_model
from siliconai.ppa_prediction.table import TARGETS, build_units, feature_columns

TINY = {"ridge": [{"alpha": 1.0}], "rf": [{"min_samples_leaf": 3, "n_estimators": 20}]}
TINY |= {"hgb": [{"max_iter": 30, "min_samples_leaf": 3}]}
TINY |= {"hybrid": [{"max_iter": 30, "min_samples_leaf": 3}]}


def synthetic(n_designs=12, seed=0):
    rng = np.random.default_rng(seed)
    runs, d3 = [], {}
    plats = ["asap7", "nangate45", "sky130hd"]
    offset = {"asap7": -3.0, "nangate45": 0.0, "sky130hd": 1.5}
    for i in range(n_designs):
        name = f"des{i}"
        cells = float(rng.integers(50, 50_000))
        ffb = cells * rng.uniform(0.05, 0.3)
        d3[name] = {
            "design": name,
            "status": "ok",
            "features": {
                "g_cells": cells,
                "y_ff_bits": ffb,
                "ast_loc": cells / 10,
                "g_ff_bits": ffb,
            },
        }
        for p in plats:
            for rep in range(2):
                area = np.exp(offset[p] + 0.95 * np.log(cells) + 0.1 * np.log1p(ffb))
                runs.append(
                    {
                        "meta__design_id": f"{name}_{p}",
                        "meta__design_group": f"grp{i // 2}",
                        "meta__platform": p,
                        "meta__origin": "generated",
                        TARGETS["t_area"]: area * (1 + 0.001 * rep),
                        TARGETS["t_cells"]: cells * 1.1,
                        TARGETS["t_fmax"]: 1e9 / (1 + np.log(cells)),
                        TARGETS["t_power"]: 1e-4 * cells,
                        "m__6_report__finish__design__instance__area": 123.0,  # must not leak
                    }
                )
    d3["broken"] = {"design": "broken", "status": "partial", "features": {}}
    runs.append({**runs[0], "meta__design_id": "broken_asap7"})
    return pd.DataFrame(runs), d3


def test_units_are_design_by_platform_medians_and_only_rtl_features_are_features():
    d1, d3 = synthetic()
    units, q = build_units(d1, d3)
    assert len(units) == 12 * 3 and q["excluded_designs"] == ["broken"]
    feats = feature_columns(units)
    assert all(c.startswith(("ast_", "y_", "g_", "plat__")) for c in feats)
    assert not any(c.startswith("m__") or c.startswith("t_") for c in feats)
    assert q["within_unit_spread"]["t_area"]["max"] == pytest.approx(0.001, rel=1e-6)
    row = units.iloc[0]
    assert row["n_runs"] == 2 and np.isfinite(row["t_area"])


def test_pre_registered_unit_exclusion():
    d1, d3 = synthetic()
    d1.loc[d1.meta__design_id == "des0_asap7", "meta__design_id"] = "riscv32i_asap7"
    d3["riscv32i"] = d3.pop("des0")
    units, _ = build_units(d1, d3)
    assert not ((units.design == "riscv32i") & (units.platform == "asap7")).any()


def test_bl_is_log_linear_in_generic_cells_with_platform_intercepts():
    d1, d3 = synthetic()
    units, _ = build_units(d1, d3)
    x = units[feature_columns(units)]
    bl = LogLinearSize().fit(x, units["t_cells"])  # t_cells = ln(1.1 * g_cells): slope exactly 1
    assert bl.slope == pytest.approx(1.0, abs=1e-9)
    with pytest.raises(ValueError):
        LogLinearSize().fit(x.drop(columns=["g_cells"]), units["t_cells"])


def test_hybrid_starts_from_bl_and_reduces_training_error():
    d1, d3 = synthetic()
    units, _ = build_units(d1, d3)
    x, y = units[feature_columns(units)], units["t_area"].to_numpy()
    bl = make_model("bl").fit(x, y)
    hy = make_model("hybrid", max_iter=50, min_samples_leaf=3).fit(x, y)
    assert np.abs(hy.predict(x) - y).mean() <= np.abs(bl.predict(x) - y).mean() + 1e-12


def test_run_target_is_leave_one_group_out_and_reports_everything():
    d1, d3 = synthetic()
    units, _ = build_units(d1, d3)
    out = run_target(units, "t_area", grids=TINY, n_boot=50)
    assert out["n_groups"] == 6 and set(out["metrics"]) == {
        "b0",
        "bl",
        "hybrid",
        "ridge",
        "rf",
        "hgb",
    }
    assert set(out["ablation"]) == {"ast", "ast+yosys", "all"}
    assert set(out["chosen_params"]["hgb"]) == {f"grp{i}" for i in range(6)}  # one fit per group
    assert out["metrics"]["bl"]["mae_ln"] < out["metrics"]["b0"]["mae_ln"]


@pytest.mark.parametrize(
    ("lo", "hi", "verdict"),
    [
        (-0.2, -0.01, "supported"),
        (-0.1, 0.1, "not supported (CI includes 0)"),
        (0.01, 0.2, "not supported (baseline significantly better)"),
    ],
)
def test_judge(lo, hi, verdict):
    primary = {"hybrid_minus_bl": {"diff": (lo + hi) / 2, "ci_lo": lo, "ci_hi": hi, "n_groups": 16}}
    assert judge(primary)["H6"] == verdict


def test_shap_summary_ranks_features_for_both_tree_models():
    pytest.importorskip("shap")
    from siliconai.ppa_prediction.experiment import shap_summary

    d1, d3 = synthetic()
    units, _ = build_units(d1, d3)
    out = shap_summary(units, grids=TINY, top=3)
    assert set(out) == {"hybrid", "hgb"}
    assert len(out["hgb"]["mean_abs_shap_top"]) == 3 and "bl_slope_ln_gcells" in out["hybrid"]
