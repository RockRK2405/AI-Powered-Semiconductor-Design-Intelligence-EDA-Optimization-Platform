"""Verilator lint gate (docs/rtl_features.md §4).

``verilator --lint-only -Wall -Wno-fatal`` through :func:`siliconai.eda.runner.run_tool`, with
the staged input directory as the working directory. The output is parsed into structured
messages; the verdict is ``fail`` on any error, ``warn`` on warnings only, else ``pass``.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from siliconai.eda.runner import run_tool
from siliconai.rtl_intelligence.inputs import TOP_RE, StagedDesign

VERILATOR = "verilator"
_MSG_RE = re.compile(
    r"^%(?P<sev>Warning|Error)(?:-(?P<code>[A-Z0-9_]+))?:\s*"
    r"(?:(?P<file>[^:\s]+):(?P<line>\d+):(?:(?P<col>\d+):)?\s*)?(?P<msg>.*)$"
)
_MAX_MESSAGES = 200
# Verilator 5.020 makes an unknown `/*verilator ...*/` metacomment a hard error (and it cannot be
# waived). Such comments are directives for other Verilator versions and mean nothing to the
# other tools, so they are reported as warnings with our own code. Lint is then incomplete:
# Verilator stops after the parse, which the result records as ``complete: False``.
_METACOMMENT = "Unknown verilator comment"
METACOMMENT_CODE = "SAI_UNKNOWN_METACOMMENT"


@dataclass(frozen=True)
class LintMessage:
    severity: str  # "error" | "warning"
    code: str | None
    file: str | None
    line: int | None
    message: str


def parse_output(text: str, strip: str = "") -> list[LintMessage]:
    out = []
    for raw in text.splitlines():
        m = _MSG_RE.match(raw.strip())
        if not m or "Exiting due to" in m.group("msg"):
            continue
        file = m.group("file")
        if file and strip and file.startswith(strip):
            file = file[len(strip) :]
        severity = "error" if m.group("sev") == "Error" else "warning"
        code = m.group("code")
        if m.group("msg").startswith(_METACOMMENT):
            severity, code = "warning", METACOMMENT_CODE
        out.append(
            LintMessage(
                severity,
                code,
                file,
                int(m.group("line")) if m.group("line") else None,
                m.group("msg").replace(strip, "")[:500],
            )
        )
        if len(out) >= _MAX_MESSAGES:
            break
    return out


def verdict(messages: list[LintMessage], exit_code: int | None) -> str:
    if any(m.severity == "error" for m in messages):
        return "fail"
    if exit_code != 0 and not any(m.code == METACOMMENT_CODE for m in messages):
        return "fail"  # non-zero exit that no parsed message explains
    return "warn" if messages else "pass"


def lint(
    staged: StagedDesign,
    work: Path,
    top: str | None = None,
    timeout_s: float = 60,
    memory_mb: int = 4096,
):
    # Synthesis view, as for the other tools: SYNTHESIS defined, delays (#1) ignored.
    argv = [VERILATOR, "--lint-only", "-Wall", "-Wno-fatal", "--no-timing", "-DSYNTHESIS", "-I."]
    if top:
        if not TOP_RE.match(top):
            raise ValueError(f"unsafe top name: {top!r}")
        argv += ["--top-module", top]
    argv += list(staged.sources)
    tr = run_tool(
        argv,
        cwd=staged.root,
        log_path=Path(work) / "lint.log",
        timeout_s=timeout_s,
        measure=False,
        address_space_limit_mb=memory_mb,
    )
    text = tr.log_path.read_text(errors="replace")
    msgs = parse_output(text, strip=str(staged.root) + "/")
    if tr.timed_out:
        return {"verdict": "fail", "messages": [], "errors": ["verilator timed out"]}
    if tr.exit_code is None:
        return {"verdict": "unavailable", "messages": [], "errors": ["verilator not found"]}
    return {
        "verdict": verdict(msgs, tr.exit_code),
        "complete": tr.exit_code == 0,
        "messages": [asdict(m) for m in msgs],
        "errors": [],
    }


def version() -> str | None:
    try:
        p = subprocess.run(
            [VERILATOR, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() or None


def summary(result: dict[str, Any]) -> str:
    n_err = sum(1 for m in result["messages"] if m["severity"] == "error")
    n_warn = sum(1 for m in result["messages"] if m["severity"] == "warning")
    return f"{result['verdict']} ({n_err} errors, {n_warn} warnings)"
