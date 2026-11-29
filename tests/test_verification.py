"""Phase 6 machinery: mutation sites, testbench generation, prioritisation metrics, features."""

import shutil

import numpy as np
import pytest

from siliconai.verification_intelligence import mutate
from siliconai.verification_intelligence.rank import (
    apfd,
    apfdc,
    design_table,
    evaluate_orderings,
    first_fail_rank,
    scored_commits,
)
from siliconai.verification_intelligence.tbgen import Port, classify, suite
from siliconai.verification_intelligence.tbgen import testbench as make_testbench

SRC = """module m(input clk, input rst, input [3:0] a, b, output reg [3:0] q, output w);
  localparam [3:0] K = 4'd3;
  always @(posedge clk) if (rst) q <= 0; else if (a < b && !a[0]) q <= a + 4'd1; else q <= ~b;
  assign w = (a == b) ? 1'b1 : 1'b0;
endmodule
module unused(input x, output y); assign y = x & 1'b1; endmodule
"""


def test_sites_cover_operator_classes_and_skip_declarations_and_unused_modules():
    sites = mutate.find_sites("m.v", SRC, modules={"m"})
    ops = {s.op for s in sites}
    assert {"aor", "lor", "ror", "uoi", "cnd", "lit"} <= ops
    assert all(s.line in (3, 4) for s in sites)  # not the localparam (line 2) nor `unused`
    assert len(mutate.find_sites("m.v", SRC)) > len(sites)  # unused module has sites too


def test_apply_makes_exact_token_edits_and_rejects_overlaps():
    sites = {s.op + s.original: s for s in mutate.find_sites("m.v", SRC, {"m"})}
    out = mutate.apply({"m.v": SRC}, [sites["aor+"], sites["ror=="]])["m.v"]
    assert "a - 4'd1" in out and "(a != b)" in out and out.count("\n") == SRC.count("\n")
    cnd = next(s for s in sites.values() if s.op == "cnd" and s.original == "rst")
    assert "if (!(rst)) q <= 0" in mutate.apply({"m.v": SRC}, [cnd])["m.v"]
    with pytest.raises(ValueError):
        mutate.apply({"m.v": SRC}, [sites["aor+"], sites["aor+"]])


def test_suite_and_testbench_recognise_clock_reset_and_data_inputs():
    ports = [Port("clk", "in", 1), Port("rst_n", "in", 1), Port("a", "in", 8), Port("y", "out", 8)]
    clk, rst, data, outs = classify(ports)
    assert clk.name == "clk" and rst.name == "rst_n" and [p.name for p in data] == ["a"]
    names = [t.name for t in suite(ports)]
    assert names[:5] == ["smoke", "rand_s1", "rand_s2", "rand_s3", "long"]
    assert "reset_storm" in names and "hold_a" in names
    tb = make_testbench("m", ports)
    assert "m dut(.clk(clk), .rst_n(rst_n), .a(a), .y(y));" in tb
    assert "rst_n = 1'b0" in tb  # active-low reset asserted with 0
    with pytest.raises(ValueError):
        classify([Port("a", "in", 1), Port("y", "out", 1)])  # no clock


@pytest.mark.parametrize(
    ("fails", "expected"),
    [([1, 0, 0, 0], 1 - 1 / 4 + 1 / 8), ([0, 0, 0, 1], 1 - 4 / 4 + 1 / 8), ([1, 1, 0, 0], 0.75)],
)
def test_apfd_matches_the_formula(fails, expected):
    assert apfd(np.array(fails)) == pytest.approx(expected)


def test_apfdc_equals_apfd_with_unit_costs_and_rewards_cheap_early_failures():
    f = np.array([0, 1, 0, 0])
    assert apfdc(f, np.ones(4)) == pytest.approx(apfd(f))
    assert apfdc(f, np.array([1, 1, 10, 10])) > apfdc(f, np.array([10, 1, 10, 1]))
    assert first_fail_rank(f) == pytest.approx(0.5)


def _record():
    tests = [
        {"name": "t_short", "mode": "random", "seed": 1, "cycles": 16, "hold": -1},
        {"name": "t_long", "mode": "random", "seed": 2, "cycles": 2000, "hold": -1},
        {"name": "t_zero", "mode": "zeros", "seed": 3, "cycles": 200, "hold": -1},
    ]
    commits = [
        {"index": 0, "kind": "buggy", "sites": ["s1"], "changed": [["m.v", 10]]},
        {"index": 1, "kind": "clean", "sites": [], "changed": [["m.v", 20]]},
        {"index": 2, "kind": "buggy", "sites": ["s2"], "changed": [["m.v", 11]]},
        {"index": 3, "kind": "buggy", "sites": ["s3"], "changed": [["m.v", 30]]},
    ]
    fail = {(0, "t_long"), (2, "t_long"), (2, "t_zero")}
    results = [
        {
            "commit": c["index"],
            "test": t["name"],
            "outcome": "build_error"
            if c["index"] == 3
            else ("fail" if (c["index"], t["name"]) in fail else "pass"),
            "wall_s": 0.01,
        }
        for c in commits
        for t in tests
    ]
    return {
        "design": "d",
        "status": "ok",
        "tests": tests,
        "commits": commits,
        "results": results,
        "coverage": {
            "t_short": {"m.v": [20]},
            "t_long": {"m.v": [10, 11, 20]},
            "t_zero": {"m.v": []},
        },
        "coverage_points": {"m.v": [10, 11, 20]},
        "sites": [],
    }


def test_features_use_only_earlier_commits():
    df = design_table(_record())
    c0 = df[df.commit == 0].set_index("test")
    assert (c0["hist_n"] == 0).all() and (c0["cofail_n"] == 0).all()
    c2 = df[df.commit == 2].set_index("test")
    assert c2.loc["t_long", "hist_rate"] == pytest.approx(0.5)  # failed 1 of 2 earlier commits
    assert c2.loc["t_long", "last_fail"] == 0  # commit 1 (clean) passed
    assert c2.loc["t_long", "cofail"] == 1.0 and c2.loc["t_long", "cofail_n"] == 1  # line 10 ~ 11
    assert c2.loc["t_zero", "cov_changed"] == 0 and c2.loc["t_long", "cov_changed"] == 1
    assert c2.loc["t_short", "cov_changed"] == 0  # line 11 has a point it does not hit
    c1 = df[df.commit == 1].set_index("test")
    assert c1.loc["t_zero", "cov_changed"] == 0
    assert df[df.commit == 3]["kind"].unique().tolist() == ["build_error"]


def test_only_built_buggy_commits_with_a_failure_are_scored():
    df = design_table(_record())
    scored = scored_commits(df)
    assert sorted(scored["commit"].unique()) == [0, 2]
    per = evaluate_orderings(scored, {"HGB": scored["fail"].to_numpy() * 1.0}, n_random=20)
    assert (per["apfd_HGB"] >= per["apfd_CH"]).all()  # an oracle cannot lose
    assert set(per.columns) >= {"apfd_R", "apfd_S", "apfd_H", "apfd_CH", "apfdc_HGB"}


@pytest.mark.skipif(
    not (shutil.which("iverilog") and shutil.which("verilator")), reason="needs iverilog+verilator"
)
def test_history_end_to_end_on_a_tiny_design(tmp_path):
    from siliconai.verification_intelligence.history import DesignSpec, collect

    spec = DesignSpec("m", "m", "handwritten", "m", {"m.v": SRC})
    rec = collect(spec, tmp_path, n_buggy=4, n_clean=1, seed=0, min_sites=1, workers=1)
    assert rec["status"] == "ok" and rec["history_origin"] == "simulated_mutation"
    assert rec["modules"] == ["m"] and len(rec["commits"]) == 5
    assert {r["outcome"] for r in rec["results"]} <= {
        "pass",
        "fail",
        "timeout",
        "error",
        "build_error",
    }
    assert len(rec["results"]) == 5 * len(rec["tests"])
