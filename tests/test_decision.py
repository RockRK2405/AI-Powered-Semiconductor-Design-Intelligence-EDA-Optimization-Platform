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


# ------------------------------------------------------------------ engine
def test_resource_advisor_recommends_within_support_and_abstains_outside():
    from siliconai.decision.engine import ResourceAdvisor

    adv = ResourceAdvisor(build_table(_d1()), dataset_hash="synthetic")
    recs = adv.recommend("nangate45", 10**3)
    assert [r.topic for r in recs] == ["memory_request", "time_limit"]
    assert all(r.status == "RECOMMENDED" and r.value >= r.interval[0] for r in recs)
    assert any(e.ref == "E9" for e in recs[0].evidence)
    unseen = adv.recommend("asap7", 10**3)
    too_big = adv.recommend("nangate45", 10**9)
    assert {r.status for r in unseen + too_big} == {"ABSTAIN"}
    assert "no training runs" in unseen[0].text and "outside" in too_big[0].text


def test_timing_rule_test_order_and_area_recommendations():
    from siliconai.decision.engine import area_estimate, test_order, timing_after_floorplan
    from siliconai.ppa_prediction.models import LogLinearSize

    bad = timing_after_floorplan(-0.05, 1.0)
    assert bad.status == "RECOMMENDED" and bad.value == "violation_expected"
    assert any(e.ref == "ADR-021" for e in bad.evidence)
    assert timing_after_floorplan(0.1, 1.0).value == "no_violation_expected"
    order = test_order(["a", "b", "c"], {"a": [0, 0], "b": [1, 1, 0], "c": [1]})
    assert order.value == "c, b, a"
    x = pd.DataFrame(
        {
            "g_cells": [100.0, 1000.0, 10000.0],
            **{f"plat__{p}": [0.0] * 3 for p in ("asap7", "gf180", "ihp-sg13g2", "sky130hd")},
            "plat__nangate45": [1.0] * 3,
        }
    )
    bl = LogLinearSize().fit(x, np.log([50.0, 500.0, 5000.0]))
    est = area_estimate(bl, "nangate45", 2000.0, "synthetic")
    assert est.status == "PREDICTED" and est.value == pytest.approx(1000.0, rel=1e-6)
    out = area_estimate(bl, "nangate45", 5.0, "synthetic", outside="5 cells is outside")
    assert out.status == "ABSTAIN" and out.value is None and "outside" in out.text


def test_diagnosis_wraps_rules_first_triage_with_log_evidence():
    from siliconai.decision.engine import diagnosis
    from siliconai.log_intelligence.logs import Line
    from siliconai.log_intelligence.triage import Triage

    clean = [
        [Line("console", 1, f"[INFO GPL-0002] Iteration {i} overflow 0.{i}")] for i in range(4)
    ]
    t = Triage(clean)
    rec = diagnosis(t, [Line("console", 7, "[ERROR GRT-0232] Routing congestion too high.")])
    assert rec.status == "OBSERVED" and rec.value == "routing_resources"
    assert rec.evidence[0].ref == "console:7"
    d = rec.to_dict()
    assert d["topic"] == "failure_diagnosis" and d["evidence"][0]["kind"] == "log"


def test_cli_advise_on_the_committed_d1(capsys):
    import json
    from pathlib import Path

    from siliconai.cli import main

    if not Path("data/d1/d1_v2.manifest.json").exists():
        pytest.skip("no committed D1 v2")
    rc = main(
        [
            "advise",
            "--platform",
            "nangate45",
            "--synth-cells",
            "5000",
            "--floorplan-wns",
            "-0.1",
            "--period",
            "1.0",
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and [r["topic"] for r in out] == ["memory_request", "time_limit", "timing_risk"]
    assert out[0]["status"] == "RECOMMENDED" and out[2]["value"] == "violation_expected"
