"""Yosys structural and generic-synthesis features (docs/rtl_features.md §2).

Two Yosys runs, both through :func:`siliconai.eda.runner.run_tool` (argument list, no shell,
timeout, memory limit, allowlisted environment), with the staged input directory as the
working directory:

1. **Structural**: read, ``hierarchy``, ``proc``, write the hierarchical netlist; ``flatten``,
   ``opt``, ``memory -nomap``, write the coarse netlist; ``fsm -nomap``, write again.
2. **Generic synthesis**: ``synth -flatten`` to Yosys's internal gate library, ``stat -json``.

The Yosys scripts are generated here. The only user-derived text in them is file names and the
top module name, which :mod:`siliconai.rtl_intelligence.inputs` has restricted to
``[A-Za-z0-9_.-]`` and ``[A-Za-z0-9_]`` respectively.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from siliconai.eda.runner import ToolResult, run_tool
from siliconai.rtl_intelligence.inputs import TOP_RE, StagedDesign

YOSYS = "yosys"
Y_FEATURES = (
    "instances",
    "hier_depth",
    "ff_bits",
    "latch_bits",
    "mem_bits",
    "rom_bits",
    "addsub",
    "mul",
    "divmod",
    "compare",
    "mux",
    "pmux",
    "shift",
    "cells",
    "fsm",
    "fsm_states",
)
G_FEATURES = ("cells", "ff_bits", "logic_cells", "depth")
_LTP_RE = re.compile(r"Longest topological path in \S+ \(length=(\d+)\)")

FF_TYPES = frozenset(
    ["$dff", "$dffe", "$adff", "$adffe", "$sdff", "$sdffe", "$sdffce"]
    + ["$dffsr", "$dffsre", "$aldff", "$aldffe"]
)
LATCH_TYPES = frozenset(["$dlatch", "$adlatch", "$dlatchsr"])
_GROUPS = {
    "addsub": {"$add", "$sub"},
    "mul": {"$mul"},
    "divmod": {"$div", "$mod", "$divfloor", "$modfloor"},
    "compare": {"$eq", "$ne", "$eqx", "$nex", "$lt", "$le", "$gt", "$ge"},
    "mux": {"$mux"},
    "pmux": {"$pmux"},
    "shift": {"$shl", "$shr", "$sshl", "$sshr", "$shift", "$shiftx"},
}
_GENERIC_FF_RE = re.compile(r"^\$_(DFF|DFFE|SDFF|SDFFE|SDFFCE|ALDFF|ALDFFE|DFFSR|DFFSRE)_")
_MAX_ERRORS = 20


def _param(v: Any) -> int:
    """Yosys JSON parameters are ints or binary strings."""
    if isinstance(v, int):
        return v
    s = str(v).strip()
    return int(s, 2) if s and set(s) <= {"0", "1"} else int(s)


def _read_cmds(staged: StagedDesign) -> list[str]:
    for name in staged.sources:
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
            raise ValueError(f"unsafe file name reached the Yosys script: {name!r}")
    return [f"read_verilog -sv -I. {name}" for name in staged.sources]


def structural_script(staged: StagedDesign, top: str) -> str:
    if not TOP_RE.match(top):
        raise ValueError(f"unsafe top name: {top!r}")
    return "\n".join(
        [
            *_read_cmds(staged),
            f"hierarchy -check -top {top}",
            "proc",
            "write_json sai_hier.json",
            "flatten",
            "opt_expr",
            "opt_clean",
            "opt -nodffe -nosdff",  # as in `synth`: fsm_detect skips enable/sync-reset flops
            "memory -nomap",
            "opt_clean",
            "write_json sai_coarse.json",
            "fsm_detect -ignore-self-reset",
            "fsm -nomap -nodetect",
            "write_json sai_fsm.json",
            "",
        ]
    )


def generic_script(staged: StagedDesign, top: str) -> str:
    if not TOP_RE.match(top):
        raise ValueError(f"unsafe top name: {top!r}")
    return "\n".join(
        [
            *_read_cmds(staged),
            f"synth -flatten -top {top}",
            "tee -q -o sai_gstat.json stat -json",
            "tee -q -o sai_ltp.txt ltp -noff",  # longest combinational path in cells (Phase 7)
            "",
        ]
    )


def hierarchy_features(netlist: dict[str, Any], top: str) -> tuple[int, int]:
    """(instances below top, depth) from a pre-flatten Yosys JSON netlist."""
    modules = netlist["modules"]
    top_key = next(
        (k for k, m in modules.items() if _param(m.get("attributes", {}).get("top", 0)) == 1),
        top,
    )

    def walk(name: str, depth: int, seen: tuple[str, ...]) -> tuple[int, int]:
        if name in seen:  # recursion guard; Yosys rejects recursive hierarchies anyway
            return 0, depth
        n, d = 0, depth
        for cell in modules[name].get("cells", {}).values():
            if cell["type"] in modules:
                cn, cd = walk(cell["type"], depth + 1, (*seen, name))
                n, d = n + 1 + cn, max(d, cd)
        return n, d

    return walk(top_key, 1, ())


def cell_features(netlist: dict[str, Any]) -> dict[str, int]:
    f: Counter[str] = Counter()
    for mod in netlist["modules"].values():
        for cell in mod.get("cells", {}).values():
            t, p = cell["type"], cell.get("parameters", {})
            f["cells"] += 1
            if t in FF_TYPES:
                f["ff_bits"] += _param(p["WIDTH"])
            elif t in LATCH_TYPES:
                f["latch_bits"] += _param(p["WIDTH"])
            elif t in ("$mem", "$mem_v2"):
                bits = _param(p["SIZE"]) * _param(p["WIDTH"])
                # A memory with no write port is a ROM that Yosys inferred from a case table
                # (proc_rom); it is not an array in the source, so it is counted separately.
                f["rom_bits" if _param(p.get("WR_PORTS", 1)) == 0 else "mem_bits"] += bits
            for group, types in _GROUPS.items():
                if t in types:
                    f[group] += 1
    return dict(f)


def fsm_features(netlist: dict[str, Any]) -> dict[str, int]:
    f = Counter()
    for mod in netlist["modules"].values():
        for cell in mod.get("cells", {}).values():
            if cell["type"] == "$fsm":
                f["fsm"] += 1
                f["fsm_states"] += _param(cell["parameters"]["STATE_NUM"])
    return dict(f)


def ltp_depth(text: str) -> int:
    """Length of the longest topological path from Yosys ``ltp -noff`` output (0 if absent)."""
    m = _LTP_RE.search(text)
    return int(m.group(1)) if m else 0


def generic_features(stat: dict[str, Any], top: str) -> dict[str, int]:
    mods = stat["modules"]
    mod = mods.get("\\" + top) or mods.get(top) or next(iter(mods.values()))
    by_type = mod.get("num_cells_by_type", {})
    ff = sum(n for t, n in by_type.items() if _GENERIC_FF_RE.match(t))
    cells = int(mod["num_cells"])
    return {"cells": cells, "ff_bits": int(ff), "logic_cells": cells - int(ff)}


def _errors(log_path: Path, strip: str) -> list[str]:
    try:
        text = log_path.read_text(errors="replace")
    except OSError:
        return []
    out = [ln.strip().replace(strip, "") for ln in text.splitlines() if "ERROR" in ln]
    return out[:_MAX_ERRORS]


def version() -> str | None:
    import subprocess

    try:
        p = subprocess.run([YOSYS, "-V"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() or None


def _run(staged: StagedDesign, work: Path, name: str, script: str, timeout_s: float, mem_mb: int):
    script_path = staged.root / f"sai_{name}.ys"  # inside cwd so Yosys reads it by bare name
    script_path.write_text(script)
    tr = run_tool(
        [YOSYS, "-q", "-s", script_path.name],
        cwd=staged.root,
        log_path=work / f"yosys_{name}.log",
        timeout_s=timeout_s,
        address_space_limit_mb=mem_mb,
    )
    return tr


def _fail(tr: ToolResult, staged: StagedDesign) -> dict[str, Any]:
    why = "timed out" if tr.timed_out else f"exited with code {tr.exit_code}"
    errs = _errors(tr.log_path, str(staged.root) + "/")
    return {"ok": False, "features": None, "errors": [f"yosys {why}", *errs], "wall_s": tr.wall_s}


def structural(
    staged: StagedDesign, top: str, work: Path, timeout_s: float = 300, mem_mb: int = 8192
) -> dict[str, Any]:
    tr = _run(staged, work, "struct", structural_script(staged, top), timeout_s, mem_mb)
    if not tr.ok:
        return _fail(tr, staged)
    hier = json.loads((staged.root / "sai_hier.json").read_text())
    coarse = json.loads((staged.root / "sai_coarse.json").read_text())
    fsm = json.loads((staged.root / "sai_fsm.json").read_text())
    f = Counter({k: 0 for k in Y_FEATURES})
    f.update(cell_features(coarse))
    f.update(fsm_features(fsm))
    f["instances"], f["hier_depth"] = hierarchy_features(hier, top)
    for p in ("sai_hier.json", "sai_coarse.json", "sai_fsm.json"):
        (staged.root / p).unlink(missing_ok=True)
    return {
        "ok": True,
        "features": {k: int(f[k]) for k in Y_FEATURES},
        "errors": [],
        "wall_s": tr.wall_s,
        "peak_rss_kb": tr.peak_rss_kb,
    }


def generic(
    staged: StagedDesign, top: str, work: Path, timeout_s: float = 600, mem_mb: int = 8192
) -> dict[str, Any]:
    tr = _run(staged, work, "generic", generic_script(staged, top), timeout_s, mem_mb)
    if not tr.ok:
        return _fail(tr, staged)
    stat = json.loads((staged.root / "sai_gstat.json").read_text())
    ltp = staged.root / "sai_ltp.txt"
    feats = generic_features(stat, top)
    feats["depth"] = ltp_depth(ltp.read_text(errors="replace")) if ltp.exists() else 0
    for p in (staged.root / "sai_gstat.json", ltp):
        p.unlink(missing_ok=True)
    return {
        "ok": True,
        "features": feats,
        "errors": [],
        "wall_s": tr.wall_s,
        "peak_rss_kb": tr.peak_rss_kb,
    }
