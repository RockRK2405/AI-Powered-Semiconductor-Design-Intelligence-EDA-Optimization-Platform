"""P11-09: L1 analysis (docs/experiments.md §18), the W1 warm-up command and the boot id."""

from __future__ import annotations

import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from siliconai.eda.host import host_fingerprint
from siliconai.eda.warmup import (
    WARMUP_CODE,
    drop_page_cache,
    parse_warmup_log,
    run_warmup,
    warmup_argv,
)
from siliconai.label_quality import (
    binary_libs_written,
    evaluate_l1,
    evaluate_l2,
    evaluate_l4,
    flow_time,
    idle_flag,
    label_idle,
    slow_start,
    step_overheads,
)

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "openroad/orfs@sha256:620c13d94b80290ccaa6d6d7fbaef9632bdb06ba7e6aedb88da845159b840c09"


def test_flow_time_sums_only_the_label_stages():
    steps = [
        {"step": "write_binary_libs", "wall_s": 7.5},  # "other": outside every label
        {"step": "1_2_yosys", "wall_s": 2.0},
        {"step": "6_1_merge", "wall_s": 3.0},
        {"step": "5_2_route", "wall_s": None},
    ]
    assert flow_time(steps) == 5.0


def test_binary_libs_written_is_read_from_the_log_summary():
    assert binary_libs_written("...\nBinary liberty files: 5 written, 0 already cached\n") == 5
    assert binary_libs_written("Binary liberty files: 0 written, 1 already cached") == 0
    assert binary_libs_written("no summary") is None


@pytest.mark.parametrize(
    ("wall", "converted", "flag"),
    [
        (0.16, 0, False),  # L1's slowest run that converted nothing
        (8.18, 0, True),  # D1 aes on asap7
        (1.05, 5, False),  # D1 uart on asap7: 5 conversions
        (10.03, 5, True),  # D1 gcd on asap7
        (2.13, 10, False),
        (None, 0, False),
        (1.2, None, True),  # unknown conversions count as 0
    ],
)
def test_slow_start_rule(wall, converted, flag):
    assert slow_start(wall, converted) is flag


def _run(t: float, written: int = 0, status: str = "success") -> dict:
    return {"status": status, "T": t, "binary_libs_written": written,
            "steps": {"1_2_yosys": {"wall_s": t / 10, "peak_rss_mb": 100.0}}}  # fmt: skip


def _block(plat: str, rep: int, cold: float, warm: float, warmed: float, **kw) -> dict:
    runs = {"COLD": _run(cold), "WARM": _run(warm), "WARMED": _run(warmed)}
    for cond, run in kw.items():
        runs[cond] = run
    return {"platform": plat, "replicate": rep, "runs": runs}


def test_both_criteria_pass_when_cold_is_slower_and_the_warm_up_matches_warm():
    blocks = [_block(f"p{i}", 1, 36.0, 30.0, 30.3) for i in range(10)]
    r = evaluate_l1(blocks)
    assert r["L1a"]["supported"] and r["L1a"]["positive_blocks"] == 10
    assert r["L1a"]["median_ln_cold_over_warm"] == pytest.approx(math.log(1.2))
    assert r["L1b"]["supported"] and r["L1b"]["interpreted"]


def test_l1a_fails_without_an_overhead_and_l1b_is_then_not_interpreted():
    blocks = [_block(f"p{i}", 1, 30.6, 30.0, 30.0) for i in range(10)]  # +2%, below 0.05
    r = evaluate_l1(blocks)
    assert not r["L1a"]["supported"] and not r["L1b"]["interpreted"]
    assert not r["L1b"]["supported"]


def test_l1a_needs_nine_of_ten_positive_blocks():
    blocks = [_block(f"p{i}", 1, 40.0, 30.0, 30.0) for i in range(8)]
    blocks += [_block(f"q{i}", 1, 29.0, 30.0, 30.0) for i in range(2)]
    assert not evaluate_l1(blocks)["L1a"]["supported"]  # 8 of 10


def test_l1b_fails_if_one_block_stays_slow_after_the_warm_up():
    blocks = [_block(f"p{i}", 1, 36.0, 30.0, 30.0) for i in range(9)]
    blocks.append(_block("slow", 1, 36.0, 30.0, 34.0))  # ln 1.133 > 0.10
    r = evaluate_l1(blocks)
    assert r["L1a"]["supported"] and not r["L1b"]["supported"]


def test_blocks_with_a_failed_run_or_a_converted_library_are_excluded():
    blocks = [_block(f"p{i}", 1, 36.0, 30.0, 30.0) for i in range(8)]
    blocks.append(_block("conv", 1, 36.0, 30.0, 30.0, COLD=_run(36.0, written=1)))
    blocks.append(_block("fail", 1, 36.0, 30.0, 30.0, WARM=_run(30.0, status="failed")))
    r = evaluate_l1(blocks)
    assert r["n_used"] == 8 and {e["platform"] for e in r["excluded"]} == {"conv", "fail"}
    assert r["L1a"]["supported"]  # 8 of 8 positive


def test_step_overheads_report_extra_seconds_per_step():
    rows = step_overheads([_block("p", 1, 40.0, 30.0, 30.0)])
    assert rows == [{"step": "1_2_yosys", "stage": "synth", "n": 1, "median_extra_s": 1.0,
                     "median_ln_ratio": round(math.log(4 / 3), 4)}]  # fmt: skip


@pytest.mark.parametrize("bad", ["", "../etc", "asap7;rm -rf /", "Asap7", "a" * 40, "x y"])
def test_warmup_rejects_unsafe_platform_names(bad):
    with pytest.raises(ValueError, match="invalid platform"):
        warmup_argv(IMAGE, bad)


def test_warmup_command_has_no_shell_and_no_network():
    argv = warmup_argv(IMAGE, "ihp-sg13g2")
    assert argv[:2] == ["docker", "run"] and "--network" in argv
    assert argv[argv.index("--network") + 1] == "none"
    assert "bash" not in argv and "sh" not in argv
    i = argv.index("python3")
    assert argv[i + 1 : i + 3] == ["-c", WARMUP_CODE] and argv[-2:] == ["ihp-sg13g2", "full"]


def test_warmup_code_reads_files_and_reports(tmp_path):
    # run the constant code against a fake ORFS tree, with this interpreter
    root = tmp_path / "orfs"
    dirs = ("tools/install/x", "flow/scripts", "flow/util", "flow/platforms/p1")
    dirs += ("flow/platforms/p2",)
    for d in dirs:
        (root / d).mkdir(parents=True)
    (root / "tools/install/x/a.bin").write_bytes(b"x" * 1000)
    (root / "flow/platforms/p1/lib.lib").write_bytes(b"y" * 500)
    (root / "flow/platforms/p2/other.lib").write_bytes(b"z" * 300)
    out = subprocess.run([sys.executable, "-c", WARMUP_CODE, str(root), "p1"],
                         capture_output=True, text=True, check=True).stdout  # fmt: skip
    info = parse_warmup_log(out)
    assert info is not None and info["files"] >= 2
    assert info["bytes"] >= 1500  # p1's files and the tool tree (and the local stdlib)


def test_parse_warmup_log_takes_the_last_summary():
    text = 'noise\nSILICONAI_WARMUP {"files": 1, "bytes": 2, "read_s": 0.1}\n'
    assert parse_warmup_log(text) == {"files": 1, "bytes": 2, "read_s": 0.1}
    assert parse_warmup_log("SILICONAI_WARMUP {broken") is None


def test_drop_page_cache_writes_3(tmp_path):
    target = tmp_path / "drop_caches"
    drop_page_cache(target)
    assert target.read_text() == "3\n"


def test_host_fingerprint_records_the_boot_id():
    host = host_fingerprint()
    assert set(host) >= {"cpu_model", "kernel", "boot_id"} and host["boot_id"]


def test_l1_repeat_indices_are_distinct():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import run_l1
    finally:
        sys.path.pop(0)
    idx = [run_l1.repeat_index(r, c) for r in (1, 2) for c in ("COLD", "WARM", "WARMED")]
    assert sorted(idx) == list(range(1, 7))  # 0 is the setup run


def _orfs_image_present() -> bool:
    if not shutil.which("docker"):
        return False
    probe = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, check=False)
    return probe.returncode == 0


@pytest.mark.eda
@pytest.mark.skipif(not _orfs_image_present(), reason="needs Docker and the pinned ORFS image")
def test_warmup_runs_in_the_orfs_image(tmp_path):
    res = run_warmup(IMAGE, "nangate45", log_dir=tmp_path, timeout_s=600)
    assert res.ok and res.files > 1000 and res.bytes > 500 * 1024 * 1024


def test_run_l1_analyse_recomputes_the_record_from_exported_files(tmp_path):
    import json

    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import run_l1
    finally:
        sys.path.pop(0)
    from siliconai.eda.collect import make_run_id

    runs, steps, written = [], [], {}
    for plat in run_l1.PLATFORMS:
        for k in range(7):
            rid = make_run_id(f"gcd_{plat}", {}, k)
            cond = None if k == 0 else run_l1.CONDITIONS[(k - 1) % 3]
            t = {"COLD": 12.0, "WARM": 10.0, "WARMED": 10.1}.get(cond, 20.0)
            runs.append({"run_id": rid, "design_id": f"gcd_{plat}", "config_hash": "c",
                         "status": "success", "injected_fault": None})  # fmt: skip
            steps += [
                {"run_id": rid, "step": "1_2_yosys", "wall_s": t / 2, "peak_rss_mb": 50.0},
                {"run_id": rid, "step": "6_1_merge", "wall_s": t / 2, "peak_rss_mb": 80.0},
                {"run_id": rid, "step": "write_binary_libs", "wall_s": 5.0, "peak_rss_mb": 1.0},
            ]
            written[rid] = 1 if k == 0 else 0
    data = tmp_path / "l1"
    (data / "registry").mkdir(parents=True)
    (data / "registry/runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in runs))
    (data / "registry/steps.jsonl").write_text("".join(json.dumps(s) + "\n" for s in steps))
    (data / "binary_libs_written.json").write_text(json.dumps(written))
    (data / "warmups.json").write_text(json.dumps({"nangate45": [{"wall_s": 4.0}]}))
    rec = run_l1.analyse(data, {"git_sha": "x"})
    r = rec["result"]
    assert r["n_used"] == 10 and r["L1a"]["supported"] and r["L1b"]["supported"]
    assert rec["by_platform"]["asap7"]["extra_s_cold"] == [2.0, 2.0]
    assert rec["steps_cold"][0]["median_extra_s"] == 1.0  # both label steps +1 s
    assert rec["peak_mb_max_step"]["COLD"] == [80.0] * 10


def test_warmup_mode_is_validated_and_passed_as_an_argument():
    assert warmup_argv(IMAGE, "asap7")[-1] == "full"
    assert warmup_argv(IMAGE, "asap7", "openroad_yosys")[-2:] == ["asap7", "openroad_yosys"]
    with pytest.raises(ValueError, match="invalid warm-up mode"):
        warmup_argv(IMAGE, "asap7", "everything; rm -rf /")


def test_partial_warmup_reads_only_openroad_yosys_and_the_platform(tmp_path):
    root = tmp_path / "orfs"
    files = {
        "tools/install/OpenROAD/bin/a": 1000,
        "tools/install/yosys/bin/b": 1000,
        "tools/install/kepler-formal/bin/k": 50_000_000,  # must not be read in W1p
        "flow/scripts/s.tcl": 10,
        "flow/util/u.py": 10,
        "flow/platforms/asap7/l.lib": 500,
    }
    for rel, size in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"x" * size)
    out = subprocess.run([sys.executable, "-c", WARMUP_CODE, str(root), "asap7", "openroad_yosys"],
                         capture_output=True, text=True, check=True).stdout  # fmt: skip
    info = parse_warmup_log(out)
    assert info["mode"] == "openroad_yosys" and info["files"] == 5
    assert info["bytes"] == 2520  # kepler-formal and the Python stdlib were not read


def test_l2_criteria():
    second = {"write_binary_libs": 0.1, "1_2_yosys": 2.4, "6_1_merge": 0.5, "4_rsz_lec": 0.9,
              "5_2_route": 6.0}  # fmt: skip
    cold_unwarmed = {**second, "6_1_merge": 3.5, "4_rsz_lec": 2.0, "write_binary_libs": 0.2}
    r = evaluate_l2(cold_unwarmed, second)
    assert r["L2a"]["supported"] and r["L2b"]["supported"]  # +4.1 s unwarmed, +0.1 s warmed
    r = evaluate_l2({**cold_unwarmed, "write_binary_libs": 7.5}, second)
    assert r["L2a"]["supported"] and not r["L2b"]["supported"]
    r = evaluate_l2(second, second)  # no cold state at all
    assert not r["L2a"]["supported"] and not r["L2b"]["interpreted"]
    r = evaluate_l2({k: v for k, v in cold_unwarmed.items() if k != "4_rsz_lec"}, second)
    assert r["L2a"]["missing_steps"] == ["4_rsz_lec"] and not r["L2a"]["supported"]
    # a missing warmed step leaves L2a alone and makes L2b not evaluable (asap7 has no Yosys step)
    no_yosys = {k: v for k, v in cold_unwarmed.items() if k != "1_2_yosys"}
    r = evaluate_l2(no_yosys, {k: v for k, v in second.items() if k != "1_2_yosys"})
    assert r["L2a"]["supported"] and not r["L2b"]["evaluable"] and not r["L2b"]["supported"]
    r = evaluate_l2(no_yosys, second, warmed=("write_binary_libs",))
    assert r["L2b"]["evaluable"] and r["L2b"]["supported"]


def test_run_l2_analyse_on_exported_files(tmp_path):
    import json

    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import run_l2
    finally:
        sys.path.pop(0)
    from siliconai.eda.collect import make_run_id

    base = {"write_binary_libs": 0.1, "1_2_yosys": 2.4, "6_1_merge": 0.5, "4_rsz_lec": 0.9}
    runs, steps = [], []
    for plat in ("asap7", "gf180"):
        for k in (run_l2.FIRST, run_l2.SECOND):
            rid = make_run_id(f"gcd_{plat}", {}, k)
            runs.append({"run_id": rid, "design_id": f"gcd_{plat}", "config_hash": "c",
                         "status": "success", "injected_fault": None})  # fmt: skip
            w = dict(base)
            if k == run_l2.FIRST and plat == "asap7":
                w.update({"6_1_merge": 3.0, "4_rsz_lec": 2.0})
            steps += [{"run_id": rid, "step": s, "wall_s": v, "peak_rss_mb": 1.0}
                      for s, v in w.items()]  # fmt: skip
    data = tmp_path / "l2"
    (data / "registry").mkdir(parents=True)
    (data / "registry/runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in runs))
    (data / "registry/steps.jsonl").write_text("".join(json.dumps(s) + "\n" for s in steps))
    (data / "warmups.json").write_text(json.dumps({"first": {"read_s": 20.0}}))
    (data / "boot.json").write_text(json.dumps({"uptime_s_at_start": 300.0}))
    rec = run_l2.analyse(data, {"git_sha": "x"})
    assert rec["result"]["L2a"]["supported"] and rec["result"]["L2b"]["supported"]
    assert rec["pairs"]["asap7"]["T_first"] == 7.4 and rec["pairs"]["gf180"]["T_first"] == 3.8
    assert not rec["pairs"]["asap7"]["first_is_slow_start"]


def test_read_tree_counts_files(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import run_l2
    finally:
        sys.path.pop(0)
    (tmp_path / "a").mkdir()
    (tmp_path / "a/x.blib").write_bytes(b"1" * 10)
    (tmp_path / "y.blib").write_bytes(b"2" * 5)
    info = run_l2.read_tree(tmp_path)
    assert info["files"] == 2 and info["bytes"] == 15


def _st(wall: float, cpu: float) -> dict:
    return {"wall_s": wall, "cpu_user_s": cpu, "cpu_sys_s": 0.0}


def test_label_idle_counts_only_positive_idle_in_the_label_steps():
    steps = {
        "write_binary_libs": _st(8.0, 0.1),  # outside the labels: ignored
        "6_1_merge": _st(4.0, 0.2),  # 3.8 s waiting
        "5_2_route": _st(6.0, 20.0),  # multithreaded: negative idle counts as 0
        "1_synth": _st(10.0, 10.0),
    }
    m = label_idle(steps)
    assert m["T"] == 20.0 and m["I"] == 3.8
    assert m["r"] == round(math.log(20.0 / 16.2), 4) and idle_flag(m)
    assert not idle_flag({"T": 300.0, "I": 7.7, "r": 0.023})  # large design: small label effect
    assert not idle_flag({"T": 5.0, "I": 0.4, "r": 0.08})  # below the 0.5 s floor


def test_l4_criteria():
    warm = {"6_1_merge": _st(0.2, 0.2), "1_synth": _st(29.0, 29.0)}
    cold = {"6_1_merge": _st(4.0, 0.2), "1_synth": _st(29.0, 29.0)}  # g = ln(32.9/29.2)
    r = evaluate_l4([{"name": "cold", "first": cold, "second": warm},
                     {"name": "same", "first": warm, "second": warm}])  # fmt: skip
    assert r["passed"] and r["V1_sensitivity"] and r["V2_specificity"]
    r = evaluate_l4([{"name": "missed", "first": {**cold, "6_1_merge": _st(4.0, 4.0)},
                      "second": warm}])  # fmt: skip
    assert not r["V1_sensitivity"]  # inflated but no idle time: not detected
    r = evaluate_l4([{"name": "false alarm", "first": cold, "second": cold}])  # g = 0
    assert not r["V2_specificity"]


def test_flag_slow_starts_idle_rule_on_a_registry(tmp_path):
    import json

    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import flag_slow_starts
    finally:
        sys.path.pop(0)
    runs = [{"run_id": r, "status": "success"} for r in ("cold", "warm", "big")]
    steps = {
        "cold": {"6_1_merge": _st(4.0, 0.2), "1_synth": _st(26.0, 26.0)},
        "warm": {"6_1_merge": _st(0.2, 0.2), "1_synth": _st(26.0, 26.0)},
        "big": {"6_1_merge": _st(4.0, 0.2), "5_2_route": _st(300.0, 900.0)},  # r = 0.013
    }
    flagged, out = flag_slow_starts.flag_idle(runs, steps)
    assert [f["run_id"] for f in flagged] == ["cold"] and out["n_runs_checked"] == 3
    assert json.dumps(out)  # serialisable


def _script(name: str):
    import importlib

    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        return importlib.import_module(name)
    finally:
        sys.path.pop(0)


def test_label_quality_columns():
    from siliconai.label_quality import LABEL_QUALITY_COLUMNS, label_quality_columns

    cols = label_quality_columns({"6_1_merge": _st(4.0, 0.2), "1_synth": _st(26.0, 26.0)})
    assert tuple(cols) == LABEL_QUALITY_COLUMNS
    assert cols["meta__label_idle_s"] == pytest.approx(3.8)
    assert cols["meta__label_inflation"] == pytest.approx(math.log(30.0 / 26.2), abs=1e-4)
    assert cols["meta__slow_start"] is True
    empty = label_quality_columns({"write_binary_libs": _st(5.0, 0.1)})  # no label step
    assert empty["meta__label_idle_s"] == 0 and math.isnan(empty["meta__label_inflation"])
    assert empty["meta__slow_start"] is False


def test_annotate_dataset_checks_the_registry_against_the_labels():
    import pandas as pd

    annotate = _script("annotate_dataset").annotate
    steps = {"a": {"6_1_merge": _st(4.0, 0.2), "1_synth": _st(26.0, 26.0)}}
    base = pd.DataFrame({"meta__run_id": ["a"], "y__total__ln_wall": [math.log(30.0)]})
    out = annotate(base, steps)
    assert bool(out.loc[0, "meta__slow_start"]) and list(out.columns[:2]) == list(base.columns)
    with pytest.raises(ValueError, match="already annotated"):
        annotate(out, steps)
    with pytest.raises(ValueError, match="no steps"):
        annotate(base.assign(meta__run_id=["b"]), steps)
    with pytest.raises(ValueError, match="label time"):  # steps of another run, or a stale label
        annotate(base.assign(y__total__ln_wall=[math.log(31.0)]), steps)


@pytest.mark.parametrize(
    ("version", "base_hash", "without_flagged_hash", "flagged"),
    [
        ("1", "ee0aebdd56278380", "4759fb035caa2c52", 3),
        ("2", "3f601a94fdbaf60d", "48352c7b8cce9463", 4),
    ],
)
def test_annotated_d1_versions(version, base_hash, without_flagged_hash, flagged):
    """D1 v1.1/v2.1 = the frozen version + the label-quality columns, and nothing else.

    Dropping the flagged rows gives exactly the inputs of the exploratory L4 sensitivity
    (experiments/exploratory_l4_*.json), so ``--exclude-slow-starts`` reproduces it.
    """
    import json

    import pandas as pd

    from siliconai.data.dataset import content_hash
    from siliconai.label_quality import LABEL_QUALITY_COLUMNS

    path = ROOT / f"data/d1/d1_v{version}_1.parquet"
    manifest = json.loads(path.with_suffix(".manifest.json").read_text())
    df = pd.read_parquet(path)
    assert content_hash(df) == manifest["content_hash"]
    assert manifest["base"]["content_hash"] == base_hash
    assert content_hash(df.drop(columns=list(LABEL_QUALITY_COLUMNS))) == base_hash
    kept, dropped = _script("run_experiments").drop_slow_starts(df)
    assert dropped == manifest["slow_starts"] and len(dropped) == flagged
    assert content_hash(kept.drop(columns=list(LABEL_QUALITY_COLUMNS))) == without_flagged_hash
    l4 = json.loads((ROOT / "data/l4/d1_slow_starts.json").read_text())
    assert set(dropped) <= {f["run_id"] for f in l4["flagged"]}


def test_exclude_slow_starts_needs_the_column():
    import pandas as pd

    drop = _script("run_experiments").drop_slow_starts
    with pytest.raises(SystemExit, match="meta__slow_start"):
        drop(pd.DataFrame({"meta__run_id": ["a"]}))
