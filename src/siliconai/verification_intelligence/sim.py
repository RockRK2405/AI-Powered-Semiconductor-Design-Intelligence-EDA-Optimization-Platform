"""Icarus simulation and Verilator line coverage, through the hardened runner (Phase 6)."""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from siliconai.eda.runner import run_tool
from siliconai.verification_intelligence.tbgen import TestSpec

TB_FILE = "sai_tb.v"
_FINISH_RE = re.compile(r"\$finish called at|: \$finish|VCD info")
_METACOMMENT_RE = re.compile(r"/\*\s*verilator[^*]*\*/")


@dataclass(frozen=True)
class SimResult:
    outcome: str  # "pass" | "fail" | "timeout" | "error"
    wall_s: float
    digest: str | None


def trace_digest(text: str) -> str:
    lines = [ln for ln in text.splitlines() if not _FINISH_RE.search(ln)]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def compile_icarus(work: Path, sources: list[str], timeout_s: float = 120) -> bool:
    argv = ["iverilog", "-g2012", "-o", "sim.vvp", "-s", "sai_tb", "-I.", TB_FILE, *sources]
    tr = run_tool(argv, cwd=work, log_path=work / "compile.log", timeout_s=timeout_s, measure=False)
    return tr.ok and (work / "sim.vvp").exists()


def run_test(work: Path, test: TestSpec, golden: str | None, timeout_s: float) -> SimResult:
    log = work / f"run_{test.name}.log"
    argv = ["vvp", "-n", "sim.vvp", *test.plusargs()]
    tr = run_tool(argv, cwd=work, log_path=log, timeout_s=timeout_s, measure=False)
    text = log.read_text(errors="replace")
    log.unlink(missing_ok=True)
    if tr.timed_out:
        return SimResult("timeout", tr.wall_s, None)
    if tr.exit_code != 0:
        return SimResult("error", tr.wall_s, None)
    d = trace_digest(text)
    if golden is None:
        return SimResult("pass", tr.wall_s, d)
    return SimResult("pass" if d == golden else "fail", tr.wall_s, d)


def parse_coverage(text: str, design_files: set[str]) -> dict[str, dict[int, int]]:
    """Verilator coverage.dat -> {file: {line: hits}} for the line and branch points of the
    design files (a branch point without a line range counts on its own line)."""
    out: dict[str, dict[int, int]] = {}
    for raw in text.splitlines():
        if not raw.startswith("C '"):
            continue
        key, _, count = raw[3:].rpartition("' ")
        fields = dict(
            f.split("\x02", 1) for f in key.split("\x01") if f and "\x02" in f
        )
        f = Path(fields.get("f", "")).name
        if f not in design_files or not fields.get("page", "").startswith(("v_line", "v_branch")):
            continue
        lines: list[int] = []
        for part in fields.get("S", fields.get("l", "")).split(","):
            if "-" in part:
                a, b = part.split("-")
                lines.extend(range(int(a), int(b) + 1))
            elif part.isdigit():
                lines.append(int(part))
        for ln in lines:
            out.setdefault(f, {})
            out[f][ln] = out[f].get(ln, 0) + int(count)
    return out


def coverage_points(text: str, design_files: set[str]) -> dict[str, set[int]]:
    """Every line that has a line-coverage point (hit or not)."""
    return {f: set(v) for f, v in parse_coverage(text, design_files).items()}


def build_coverage(work: Path, sources: list[str], timeout_s: float = 600) -> bool:
    """Verilator binary with line coverage. Unknown /*verilator*/ metacomments are stripped
    from the copies (Verilator 5.020 rejects some, see docs/rtl_features.md §4)."""
    for s in sources:
        p = work / s
        p.write_text(_METACOMMENT_RE.sub("", p.read_text()))
    argv = ["verilator", "--binary", "--timing", "--coverage-line", "-Wno-fatal", "-Wno-lint"]
    argv += ["-Wno-style", "--top-module", "sai_tb", "-I.", "-o", "simv", TB_FILE, *sources]
    tr = run_tool(argv, cwd=work, log_path=work / "vbuild.log", timeout_s=timeout_s, measure=False)
    return tr.ok and (work / "obj_dir" / "simv").exists()


def run_coverage(work: Path, test: TestSpec, design_files: set[str], timeout_s: float = 300):
    run_dir = work / f"cov_{test.name}"
    run_dir.mkdir(exist_ok=True)
    simv = (work / "obj_dir" / "simv").resolve()
    tr = run_tool(
        [str(simv), *test.plusargs()],
        cwd=run_dir,
        log_path=run_dir / "out.log",
        timeout_s=timeout_s,
        measure=False,
    )
    dat = run_dir / "cov.dat"
    if not tr.ok or not dat.exists():
        return None
    res = parse_coverage(dat.read_text(errors="replace"), design_files)
    shutil.rmtree(run_dir, ignore_errors=True)
    return res
