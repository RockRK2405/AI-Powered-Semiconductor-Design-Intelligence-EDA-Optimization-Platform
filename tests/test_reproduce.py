"""Phase 11: the reproduction checks' comparison rules (docs/experiments.md §17)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from siliconai.reproduce import Job, _is_number, accept_known, compare, compare_runs, run_job

ROOT = Path(__file__).resolve().parents[1]


def test_identical_records_pass_and_volatile_top_level_fields_are_ignored():
    old = {"git_sha": "a", "elapsed_s": 1.0, "result": {"x": 1, "v": "supported"}}
    new = {"git_sha": "b", "elapsed_s": 9.0, "result": {"x": 1, "v": "supported"}}
    c = compare(old, new)
    assert c.passed and c.leaves == 2 and c.identical == 2


def test_volatile_names_are_compared_when_nested():
    c = compare({"result": {"runtime_s": 1.0}}, {"result": {"runtime_s": 2.0}})
    assert not c.passed and c.different[0][0] == "result.runtime_s"


@pytest.mark.parametrize(
    ("a", "b", "outcome"),
    [
        (0.1 + 0.2, 0.3, "identical"),  # rounding
        (1.0, 1.0 + 1e-7, "close"),
        (1.0, 1.001, "different"),
        (0.0, 1e-13, "identical"),
        (0.0, 1e-10, "close"),
        (float("nan"), float("nan"), "identical"),
        (float("nan"), 1.0, "different"),
        (3, 3.0, "identical"),
    ],
)
def test_float_rules(a, b, outcome):
    c = compare({"v": a}, {"v": b})
    got = "identical" if c.identical else ("close" if c.close else "different")
    assert got == outcome
    assert c.passed == (outcome != "different")


@pytest.mark.parametrize(
    ("old", "new", "what"),
    [
        ({"v": True}, {"v": 1}, "type"),
        ({"v": None}, {"v": 0.0}, "type"),
        ({"v": [1, 2]}, {"v": [1, 2, 3]}, "length"),
        ({"v": 1, "w": 2}, {"v": 1}, "missing"),
        ({"v": 1}, {"v": 1, "w": 2}, "extra"),
    ],
)
def test_structural_differences_fail(old, new, what):
    c = compare(old, new)
    assert not c.passed and what in c.structural[0][1]


def test_string_and_verdict_changes_fail():
    c = compare({"H": "supported"}, {"H": "not supported"})
    assert not c.passed and c.different == [("H", "supported", "not supported")]


def _repo(tmp_path: Path, record: dict) -> Path:
    (tmp_path / "experiments").mkdir()
    (tmp_path / "experiments/r.json").write_text(json.dumps(record))
    return tmp_path


def _script(tmp_path: Path, body: str) -> str:
    (tmp_path / "s.py").write_text(body)
    return "s.py"


def test_run_job_passes_when_the_record_regenerates_and_restores_the_committed_file(tmp_path):
    repo = _repo(tmp_path, {"elapsed_s": 1, "x": 0.5})
    committed = (repo / "experiments/r.json").read_bytes()
    s = _script(
        repo, "import json; json.dump({'elapsed_s': 7, 'x': 0.5}, open('experiments/r.json', 'w'))"
    )
    res = run_job(Job("t", (s,), ("experiments/r.json",)), repo, tmp_path / "out", 60)
    assert res["passed"] and res["exit_code"] == 0
    assert (repo / "experiments/r.json").read_bytes() == committed  # put back
    assert json.loads((tmp_path / "out/new/r.json").read_text())["elapsed_s"] == 7


def test_run_job_fails_on_a_changed_value_or_a_missing_record(tmp_path):
    repo = _repo(tmp_path, {"x": 0.5})
    s = _script(repo, "import json; json.dump({'x': 0.6}, open('experiments/r.json', 'w'))")
    res = run_job(Job("t", (s,), ("experiments/r.json",)), repo, tmp_path / "out", 60)
    assert not res["passed"] and res["records"]["experiments/r.json"]["n_different"] == 1
    s2 = _script(repo, "raise SystemExit(3)")
    res = run_job(Job("t", (s2,), ("experiments/r.json",)), repo, tmp_path / "out2", 60)
    assert not res["passed"] and res["exit_code"] == 3
    assert res["records"]["experiments/r.json"]["error"] == "record not written"
    assert json.loads((repo / "experiments/r.json").read_text()) == {"x": 0.5}


def test_known_alternatives_accept_only_the_documented_value():
    alt = {"m.auc": {"values": [0.95718], "cause": "BLAS kernel"}}
    c = accept_known(compare({"m": {"auc": 0.95717}}, {"m": {"auc": 0.95718}}), alt)
    assert c.passed and c.known == [("m.auc", 0.95717, 0.95718, "BLAS kernel")]
    c = accept_known(compare({"m": {"auc": 0.95717}}, {"m": {"auc": 0.95719}}), alt)
    assert not c.passed and not c.known  # any other value is still different
    c = accept_known(compare({"x": 0.95717}, {"x": 0.95718}), alt)
    assert not c.passed  # the alternative is tied to its leaf


def test_run_job_applies_known_alternatives_per_record(tmp_path):
    repo = _repo(tmp_path, {"x": 0.5})
    s = _script(repo, "import json; json.dump({'x': 0.6}, open('experiments/r.json', 'w'))")
    known = {"experiments/r.json": {"x": {"values": [0.6], "cause": "test"}}}
    res = run_job(Job("t", (s,), ("experiments/r.json",)), repo, tmp_path / "out", 60, known)
    rec = res["records"]["experiments/r.json"]
    assert res["passed"] and rec["n_known"] == 1 and rec["n_different"] == 0


def test_the_committed_known_differences_name_existing_leaves():
    known = json.loads((ROOT / "experiments/reproduction/known_differences.json").read_text())
    for rec, leaves in ((k, v) for k, v in known.items() if not k.startswith("_")):
        data = json.loads((ROOT / rec).read_text())
        for path, alt in leaves.items():
            node = data
            for part in path.split("."):
                node = node[part]
            assert _is_number(node) and alt["cause"]
            assert all(not math.isclose(node, v, rel_tol=1e-9) for v in alt["values"])


def _registry(path: Path, runs: list[dict], steps: list[dict]) -> Path:
    path.mkdir(parents=True)
    (path / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in runs))
    (path / "steps.jsonl").write_text("".join(json.dumps(s) + "\n" for s in steps))
    return path


def _run(rid: str) -> dict:
    return {"run_id": rid, "design_id": "gcd_x", "config_hash": "c", "status": "success",
            "injected_fault": None}  # fmt: skip


def _step(rid: str, step: str, wall: float, mem: float, area: float, t: float) -> dict:
    return {"run_id": rid, "step": step, "wall_s": wall, "peak_rss_mb": mem,
            "metrics": {"design__area": area, "dpl__runtime": t, "route_s": t}}  # fmt: skip


def test_compare_runs_identical_results_and_label_ratios(tmp_path):
    ref = _registry(
        tmp_path / "ref",
        [_run("r0"), _run("r1")],
        [
            _step("r0", "1_synth", 10.0, 100.0, 5.0, 0.1),
            _step("r1", "1_synth", 10.0, 100.0, 5.0, 0.2),
        ],
    )
    new = _registry(tmp_path / "new", [_run("n0")], [_step("n0", "1_synth", 10.5, 101.0, 5.0, 0.3)])
    res = compare_runs(new, ref)
    c = res["criteria"]
    assert c["1_results_identical"]  # timing metrics differ but are excluded
    assert c["2_wall_median_abs_ln"] == pytest.approx(math.log(1.05)) and c["2_wall_pass"]
    assert c["3_mem_median_abs_ln"] == pytest.approx(math.log(1.01)) and c["3_mem_pass"]


def test_compare_runs_flags_result_changes_and_unmatched_runs(tmp_path):
    ref = _registry(tmp_path / "ref", [_run("r0")], [_step("r0", "1_synth", 10.0, 100.0, 5.0, 0.1)])
    new = _registry(
        tmp_path / "new",
        [_run("n0"), {**_run("n1"), "design_id": "other"}],
        [_step("n0", "1_synth", 20.0, 100.0, 5.5, 0.1), _step("n1", "1_synth", 1.0, 1.0, 1.0, 0.1)],
    )
    res = compare_runs(new, ref)
    assert not res["criteria"]["1_results_identical"]
    assert not res["criteria"]["2_wall_pass"]  # ln 2 > 0.10
    by = {r["run_id"]: r for r in res["runs"]}
    assert by["n0"]["n_qor_differences"] == 1 and by["n1"]["error"] == "no D1 run with this config"


@pytest.mark.skipif(
    not (ROOT / "data/d1/registry/runs.jsonl").exists(), reason="no committed registry snapshot"
)
def test_every_mini_d1_design_has_default_config_runs_in_d1():
    from siliconai.sweep.spec import load_spec

    spec = load_spec(ROOT / "sweeps/d1_mini.yaml")
    runs = [json.loads(x) for x in (ROOT / "data/d1/registry/runs.jsonl").read_text().splitlines()]
    default = {r["design_id"] for r in runs if r["config"] == {} and r["status"] == "success"}
    assert len(spec.designs) == 6 and len({d.group for d in spec.designs}) == 5
    assert all(d.n_configs == 1 for d in spec.designs)
    assert {d.design_id for d in spec.designs} <= default
