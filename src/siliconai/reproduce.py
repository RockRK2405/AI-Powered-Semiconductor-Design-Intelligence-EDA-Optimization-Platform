"""Reproduction checks R1 and R2 (Phase 11; protocol in docs/experiments.md §17).

R1 re-runs each primary experiment with its original command and compares the new record with
the committed one, leaf by leaf (:func:`compare`, :func:`run_job`).

R2 compares freshly regenerated ORFS runs with the D1 runs of the same configuration
(:func:`compare_runs`):
- non-timing ORFS metrics must be identical;
- runtime and memory labels are compared as log ratios.

The comparison rules and thresholds below are the pre-registered ones. Do not tune them.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# --- R1: record comparison -------------------------------------------------------------------

VOLATILE = frozenset({"git_sha", "finished_at", "runtime_s", "elapsed_s"})  # top level only
REL_IDENTICAL, ABS_IDENTICAL = 1e-9, 1e-12
REL_CLOSE, ABS_CLOSE = 1e-6, 1e-9


@dataclass
class Comparison:
    leaves: int = 0
    identical: int = 0
    close: list[tuple[str, Any, Any]] = field(default_factory=list)
    different: list[tuple[str, Any, Any]] = field(default_factory=list)
    structural: list[tuple[str, str]] = field(default_factory=list)
    # Different values that equal a documented alternative (CI's cross-machine check only).
    known: list[tuple[str, Any, Any, str]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.different and not self.structural

    def to_dict(self, limit: int = 50) -> dict:
        return {
            "passed": self.passed,
            "leaves": self.leaves,
            "identical": self.identical,
            "n_close": len(self.close),
            "n_different": len(self.different),
            "n_structural": len(self.structural),
            "close": [list(x) for x in self.close[:limit]],
            "different": [list(x) for x in self.different[:limit]],
            "structural": [list(x) for x in self.structural[:limit]],
            "n_known": len(self.known),
            "known": [list(x) for x in self.known[:limit]],
        }


def _is_number(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool)


def _numbers(path: str, a: float, b: float, out: Comparison) -> None:
    if a == b or (
        isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b)
    ):
        out.identical += 1
    elif not (math.isfinite(a) and math.isfinite(b)):
        out.different.append((path, a, b))
    elif math.isclose(a, b, rel_tol=REL_IDENTICAL, abs_tol=ABS_IDENTICAL):
        out.identical += 1
    elif math.isclose(a, b, rel_tol=REL_CLOSE, abs_tol=ABS_CLOSE):
        out.close.append((path, a, b))
    else:
        out.different.append((path, a, b))


def _walk(path: str, a: Any, b: Any, out: Comparison) -> None:
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) ^ set(b)):
            out.structural.append((f"{path}.{k}", "missing" if k in a else "extra"))
        for k in sorted(set(a) & set(b)):
            _walk(f"{path}.{k}" if path else str(k), a[k], b[k], out)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.structural.append((path, f"length {len(a)} != {len(b)}"))
            return
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            _walk(f"{path}[{i}]", x, y, out)
    elif _is_number(a) and _is_number(b):
        out.leaves += 1
        _numbers(path, a, b, out)
    elif type(a) is not type(b):
        out.structural.append((path, f"type {type(a).__name__} != {type(b).__name__}"))
    else:
        out.leaves += 1
        if a == b:
            out.identical += 1
        else:
            out.different.append((path, a, b))


def compare(old: dict, new: dict) -> Comparison:
    """Compare two experiment records under the §17 rules (volatile top-level keys ignored)."""
    out = Comparison()
    _walk("", {k: v for k, v in old.items() if k not in VOLATILE},
          {k: v for k, v in new.items() if k not in VOLATILE}, out)  # fmt: skip
    return out


def _same(a: Any, b: Any) -> bool:
    if _is_number(a) and _is_number(b):
        return math.isclose(a, b, rel_tol=REL_IDENTICAL, abs_tol=ABS_IDENTICAL)
    return type(a) is type(b) and a == b


def accept_known(c: Comparison, alternatives: dict[str, dict]) -> Comparison:
    """Move each *different* leaf whose new value is a documented alternative to ``known``.

    ``alternatives`` maps a leaf path to ``{"values": [...], "cause": "..."}``. The new value
    must equal one of the values under the "identical" rule; any other value stays different.
    This is for CI's cross-machine check (``experiments/reproduction/known_differences.json``);
    the pre-registered R1 comparison uses no alternatives.
    """
    keep = []
    for path, a, b in c.different:
        alt = alternatives.get(path)
        if alt and any(_same(b, v) for v in alt["values"]):
            c.known.append((path, a, b, alt.get("cause", "")))
        else:
            keep.append((path, a, b))
    c.different = keep
    return c


@dataclass(frozen=True)
class Job:
    """One original experiment command and the committed records it writes."""

    name: str
    argv: tuple[str, ...]  # script and arguments; "{scratch}" is replaced by a temporary dir
    records: tuple[str, ...]


D1V1, D1V2 = "ee0aebdd56278380", "3f601a94fdbaf60d"
JOBS: tuple[Job, ...] = (
    Job(
        "e1-e4",
        ("scripts/run_experiments.py", "--data", "data/d1/d1_v1.parquet", "--only", "e1,e2,e3,e4"),
        tuple(f"experiments/{e}_{D1V1}.json" for e in ("e1", "e2", "e3", "e4")),
    ),
    Job(
        "e1b",
        (
            "scripts/run_experiments.py",
            "--data",
            "data/d1/d1_v2.parquet",
            "--only",
            "e1b",
            "--seen",
            "data/d1/d1_v1.parquet",
        ),  # fmt: skip
        (f"experiments/e1b_{D1V2}.json",),
    ),
    Job(
        "e5",
        (
            "scripts/run_e5.py",
            "--manifest",
            "data/d2/d2_v1.manifest.json",
            "--scratch",
            "{scratch}",
        ),
        ("experiments/e5_3d6cb327b1ed3b5d.json",),
    ),
    Job("e6", ("scripts/run_e6.py",), (f"experiments/e6_{D1V2}_d3dae5ee31e05ced.json",)),
    Job("e7", ("scripts/run_e7.py",), ("experiments/e7_5ea1a470fdf65ac2.json",)),
    Job("e8", ("scripts/run_e8.py",), (f"experiments/e8_{D1V2}_4f335cdcc476bb58.json",)),
    Job("e9", ("scripts/run_e9.py",), (f"experiments/e9_{D1V2}_4f335cdcc476bb58.json",)),
)


def run_job(
    job: Job, root: Path, out_dir: Path, timeout_s: float, known: dict | None = None
) -> dict:
    """Run one job in ``root`` and compare its records with the committed ones.

    ``known`` (record path → leaf path → alternatives) is passed to :func:`accept_known`.

    The committed records are held in memory and removed before the run, so a record that the
    run does not write is reported as missing. They are written back afterwards, whatever
    happens, so the working tree ends as it started; the new records go to ``out_dir/new``.
    """
    root, out_dir = Path(root), Path(out_dir)
    (out_dir / "new").mkdir(parents=True, exist_ok=True)
    committed = {rec: (root / rec).read_bytes() for rec in job.records}
    scratch = Path(tempfile.mkdtemp(prefix=f"repro_{job.name}_"))
    argv = [sys.executable, *(a.replace("{scratch}", str(scratch)) for a in job.argv)]
    log_path = out_dir / f"{job.name}.log"
    t0 = time.monotonic()
    try:
        for rec in job.records:
            (root / rec).unlink()
        with log_path.open("w") as log:
            try:
                proc = subprocess.run(
                    argv, cwd=root, stdout=log, stderr=subprocess.STDOUT, timeout=timeout_s
                )
                exit_code: int | None = proc.returncode
            except subprocess.TimeoutExpired:
                exit_code = None
        produced = {}
        for rec in job.records:
            path = root / rec
            if path.exists():
                produced[rec] = json.loads(path.read_text())
                shutil.copyfile(path, out_dir / "new" / Path(rec).name)
    finally:
        for rec, data in committed.items():
            (root / rec).write_bytes(data)
        shutil.rmtree(scratch, ignore_errors=True)
    wall = time.monotonic() - t0
    records = {}
    for rec in job.records:
        if rec not in produced:
            records[rec] = {"passed": False, "error": "record not written"}
        else:
            c = compare(json.loads(committed[rec]), produced[rec])
            records[rec] = accept_known(c, (known or {}).get(rec, {})).to_dict()
    return {
        "job": job.name,
        "argv": list(job.argv),
        "exit_code": exit_code,
        "timed_out": exit_code is None,
        "wall_s": round(wall, 1),
        "records": records,
        "passed": exit_code == 0 and all(r["passed"] for r in records.values()),
    }


# --- R2: regenerated ORFS runs vs D1 ---------------------------------------------------------

TIMING_METRIC_RE = re.compile(r"runtime|_s$|elapsed|cpu|memory")
MIN_STEP_WALL_S = 0.5
MAX_MEDIAN_ABS_LN_WALL = 0.10
MAX_MEDIAN_ABS_LN_MEM = 0.05


def load_registry(directory: Path) -> tuple[list[dict], dict[str, dict[str, dict]]]:
    """Runs and steps (run_id -> step -> record) from an exported registry (JSONL)."""
    directory = Path(directory)
    runs = [json.loads(x) for x in (directory / "runs.jsonl").read_text().splitlines() if x]
    steps: dict[str, dict[str, dict]] = defaultdict(dict)
    for line in (directory / "steps.jsonl").read_text().splitlines():
        if line:
            s = json.loads(line)
            steps[s["run_id"]][s["step"]] = s
    return runs, steps


def _good(run: dict) -> bool:
    return run["status"] == "success" and run.get("injected_fault") is None


def _qor(step: dict) -> dict[str, Any]:
    return {k: v for k, v in (step.get("metrics") or {}).items() if not TIMING_METRIC_RE.search(k)}


def _wall(step: dict) -> float | None:
    w = step.get("wall_s")
    return w if w is not None and w >= MIN_STEP_WALL_S else None


def _geomean(xs: list[float]) -> float:
    return math.exp(sum(math.log(x) for x in xs) / len(xs))


def compare_runs(new_dir: Path, ref_dir: Path) -> dict:
    """R2 criteria 1–3: each new run against the D1 runs with the same design and config."""
    new_runs, new_steps = load_registry(new_dir)
    ref_runs, ref_steps = load_registry(ref_dir)
    refs: dict[tuple[str, str], list[str]] = defaultdict(list)
    for r in ref_runs:
        if _good(r):
            refs[(r["design_id"], r["config_hash"])].append(r["run_id"])
    per_run, ln_wall, ln_mem, qor_diffs = [], [], [], []
    for run in sorted(new_runs, key=lambda r: r["run_id"]):
        key = (run["design_id"], run["config_hash"])
        entry: dict[str, Any] = {"run_id": run["run_id"], "status": run["status"]}
        if not _good(run) or not refs.get(key):
            entry["error"] = "run failed" if not _good(run) else "no D1 run with this config"
            per_run.append(entry)
            qor_diffs.append((run["run_id"], "*", entry["error"]))
            continue
        ns, rs = new_steps[run["run_id"]], [ref_steps[i] for i in refs[key]]
        n_metrics, diffs = 0, []
        for ref in rs:
            if set(ref) != set(ns):
                diffs.append(("steps", sorted(set(ref) ^ set(ns))))
            for step in sorted(set(ref) & set(ns)):
                a, b = _qor(ref[step]), _qor(ns[step])
                n_metrics += len(b)
                diffs += [
                    (f"{step}.{k}", a.get(k), b.get(k))
                    for k in sorted(set(a) | set(b))
                    if a.get(k) != b.get(k)
                ]
        steps_out = []
        for step in sorted(ns):
            w_new, w_ref = _wall(ns[step]), [_wall(ref.get(step, {})) for ref in rs]
            if w_new is None or any(w is None for w in w_ref):
                continue
            lw = math.log(w_new / _geomean(w_ref))
            m_new = ns[step].get("peak_rss_mb")
            m_ref = [ref[step].get("peak_rss_mb") for ref in rs]
            lm = (
                math.log(m_new / _geomean(m_ref))
                if m_new and all(m and m > 0 for m in m_ref)
                else None
            )
            ln_wall.append(lw)
            if lm is not None:
                ln_mem.append(lm)
            steps_out.append({"step": step, "ln_wall": round(lw, 4),
                              "ln_mem": None if lm is None else round(lm, 4)})  # fmt: skip
        flow_new = sum(s.get("wall_s") or 0 for s in ns.values())
        flow_ref = _geomean([sum(s.get("wall_s") or 0 for s in ref.values()) for ref in rs])
        entry.update(
            reference_runs=refs[key],
            qor_metrics_compared=n_metrics,
            qor_differences=[list(d) for d in diffs[:20]],
            n_qor_differences=len(diffs),
            flow_ln_wall=round(math.log(flow_new / flow_ref), 4),
            steps=steps_out,
        )
        qor_diffs += [(run["run_id"], *d) for d in diffs]
        per_run.append(entry)
    med_w = statistics.median(abs(x) for x in ln_wall) if ln_wall else None
    med_m = statistics.median(abs(x) for x in ln_mem) if ln_mem else None
    largest = max(
        ((r["run_id"], s["step"], s["ln_wall"]) for r in per_run for s in r.get("steps", [])),
        key=lambda t: abs(t[2]),
        default=None,
    )
    return {
        "n_new_runs": len(new_runs),
        "criteria": {
            "1_results_identical": not qor_diffs and bool(new_runs),
            "2_wall_median_abs_ln": med_w,
            "2_wall_pass": med_w is not None and med_w <= MAX_MEDIAN_ABS_LN_WALL,
            "3_mem_median_abs_ln": med_m,
            "3_mem_pass": med_m is not None and med_m <= MAX_MEDIAN_ABS_LN_MEM,
        },
        "n_steps_compared": len(ln_wall),
        "largest_step_deviation": largest,
        "runs": per_run,
    }
