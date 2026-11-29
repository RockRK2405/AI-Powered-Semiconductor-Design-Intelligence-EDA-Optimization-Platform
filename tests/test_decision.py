"""Decision engine: scheduler simulator, request policies and E9 (synthetic data only)."""

import numpy as np
import pandas as pd
import pytest

from siliconai.decision.experiment import STAGES, build_table, run_e9
from siliconai.decision.policies import conformal_upper, static_quantile
from siliconai.decision.simulate import RunNeeds, attempt, simulate
from siliconai.runtime_intelligence.models import SYNTH_CELLS

RUN = RunNeeds(walls_h=(1.0, 2.0, 1.0, 4.0, 2.0), peaks_gb=(1.0, 3.0, 2.0, 5.0, 2.0))


def test_oracle_request_completes_with_zero_regret():
    o = simulate(RUN, RUN.peak, RUN.wall, 8.0, 20.0)
    assert o.kills == 0 and o.cost_gbh == pytest.approx(5.0 * 10.0) and o.log_regret == 0


def test_memory_kill_happens_halfway_through_the_first_stage_over_the_request():
    t, why = attempt(RUN, mem=2.5, limit=100.0)
    assert why == "memory" and t == pytest.approx(1.0 + 0.5 * 2.0)  # place peaks at 3 GB


def test_time_kill_and_the_earlier_kill_wins():
    assert attempt(RUN, mem=10.0, limit=4.0) == (4.0, "time")
    t, why = attempt(RUN, mem=2.5, limit=1.5)  # time kill at 1.5 h before memory kill at 2.0 h
    assert (t, why) == (1.5, "time")


def test_retry_doubles_the_exhausted_resource_from_the_platform_maximum():
    o = simulate(RUN, mem=2.5, limit=100.0, mem_max=4.0, limit_max=50.0)
    # attempt 1: 2.5 GB x 2 h (memory kill); attempt 2: 8 GB (2 x max(2.5, 4)) x 10 h
    assert o.kills == 1 and o.cost_gbh == pytest.approx(2.5 * 2.0 + 8.0 * 10.0)
    assert o.turnaround_h == pytest.approx(12.0)
    with pytest.raises(ValueError):
        simulate(RUN, 0.0, 1.0, 1.0, 1.0)


def _d1(n_groups=6, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for gi in range(n_groups):
        for plat in ("nangate45", "sky130hd"):
            cells = 10 ** (2 + gi * 0.5)
            for rep in range(4):
                noise = rng.normal(0, 0.05)
                r = {
                    "meta__run_id": f"d{gi}_{plat}_r{rep}",
                    "meta__design_id": f"d{gi}_{plat}",
                    "meta__design_group": f"g{gi}",
                    "meta__platform": plat,
                    "meta__origin": "generated",
                    SYNTH_CELLS: cells,
                    "m__2_1_floorplan__floorplan__timing__setup__ws": 0.1 - 0.05 * gi,
                    "m__6_report__finish__timing__setup__ws": 0.08 - 0.05 * gi,
                }
                for s in STAGES:
                    r[f"t__{s}__wall_s"] = 3.0 * cells**0.8 * np.exp(noise)
                    r[f"t__{s}__peak_mb"] = 50.0 * cells**0.5 * np.exp(noise)
                rows.append(r)
    return pd.DataFrame(rows)


def test_policies_static_quantile_and_one_sided_conformal():
    df = build_table(_d1())
    train, test = df[df.group != "g0"], df[df.group == "g0"]
    q90 = static_quantile(train, test, "ln_peak_gb", 0.9)
    assert np.allclose(q90, train.groupby("platform")["ln_peak_gb"].quantile(0.9)[test.platform])
    feats = [SYNTH_CELLS, "plat__nangate45", "plat__sky130hd"]
    up90, q = conformal_upper(train, test, "ln_peak_gb", feats, 0.10)
    up95, _ = conformal_upper(train, test, "ln_peak_gb", feats, 0.05)
    assert (up95 >= up90).all() and np.isfinite(q)


def test_run_e9_scores_every_run_once_and_reports_all_policies():
    df = build_table(_d1())
    out = run_e9(df, n_boot=50)
    assert len(out["per_run"]) == len(df)
    pol = out["primary"]["policies"]
    assert set(pol) == {"STATIC_Q90", "STATIC_MAX", "POINT_1.5", "CONF", "CONF_80", "CONF_95"}
    assert all(v["mean_log_regret"] >= 0 for v in pol.values())  # no policy beats the oracle
    assert out["H9"].startswith(("supported", "not supported"))
    assert out["early_abort"]["flagged_runs"] == int((df["floorplan_wns"] < 0).sum())
    assert out["pre_run"]["n_runs"] == 0  # no D3 rows given
