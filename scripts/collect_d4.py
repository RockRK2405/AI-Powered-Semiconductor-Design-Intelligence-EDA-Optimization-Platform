"""Collect D4: a simulated regression history per design (docs/experiments.md §13).

Writes one JSON per design to ``data/d4/designs/`` (status ``ok`` or ``excluded`` with the
reason). ORFS RTL is read from a copy of the pinned image's ``flow/designs/src`` and is not
written out. Records hold only file names, line numbers, operator tokens, coverage line numbers
and test outcomes.

Usage: python scripts/collect_d4.py --orfs-src <dir> [--only name ...]
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rtl_features_d1 import ORFS, orfs_inputs  # noqa: E402

from siliconai.rtlgen.generators import generate  # noqa: E402
from siliconai.verification_intelligence.history import DesignSpec, collect, save  # noqa: E402

N_BUGGY, N_CLEAN, SEED, MIN_SITES = 30, 8, 0, 8
GENERATED = {
    "gen_addtree": ("addtree", {"inputs": 8, "width": 8}),
    "gen_mac": ("mac", {"lanes": 2, "width": 8}),
    "gen_fifo": ("fifo", {"depth": 8, "width": 8}),
    "gen_fsm": ("fsm", {"states": 16, "inputs": 2, "outputs": 4, "seed": 2}),
    "gen_crc": ("crc", {"width": 8}),
    "gen_alu": ("alu", {"width": 16}),
    "gen_mult": ("mult", {"width": 8}),
}
HANDWRITTEN = {
    "counter": ["counter.sv"],
    "mac_pipe": ["mac_pipe.v"],
    "fsm_seq": ["fsm_seq.sv"],
    "regfile": ["regfile.v"],
    "tree_top": ["tree_top.sv"],
    "alu_case": ["alu_case.sv"],
    "gen_lanes": ["gen_lanes.sv"],
}
ORFS_DESIGNS = ["gcd", "spi", "uart", "aes", "picorv32", "riscv32i", "jpeg", "dynamic_node"]
RTL = Path(__file__).parent.parent / "tests" / "data" / "rtl"


def specs(orfs_src: Path) -> list[DesignSpec]:
    out = []
    for group, (fam, params) in GENERATED.items():
        g = generate(fam, params)
        out.append(DesignSpec(group, group, "generated", g.name, {f"{g.name}.v": g.verilog}))
    for name, files in HANDWRITTEN.items():
        out.append(
            DesignSpec(name, name, "handwritten", name, {f: (RTL / f).read_text() for f in files})
        )
    for name in ORFS_DESIGNS:
        key = name.replace("-", "_")
        files, inc = orfs_inputs(orfs_src, key)
        out.append(
            DesignSpec(
                name,
                name,
                "orfs",
                ORFS[key][0],
                {p.name: p.read_text() for p in files},
                {p.name: p.read_text() for p in inc},
            )
        )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--orfs-src", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("data/d4/designs"))
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for spec in specs(args.orfs_src):
        if args.only and spec.name not in args.only:
            continue
        t0 = time.monotonic()
        work = Path(tempfile.mkdtemp(prefix=f"sai_d4_{spec.name}_"))
        try:
            rec = collect(spec, work, N_BUGGY, N_CLEAN, SEED, MIN_SITES, args.workers)
        except Exception as exc:  # harness failure -> excluded by the pre-registered rule
            rec = {
                "design": spec.name,
                "group": spec.group,
                "origin": spec.origin,
                "status": "excluded",
                "reason": f"harness: {type(exc).__name__}: {str(exc)[:300]}",
                "trace": traceback.format_exc()[-1500:],
            }
        finally:
            shutil.rmtree(work, ignore_errors=True)
        rec["elapsed_s"] = round(time.monotonic() - t0, 1)
        save(rec, args.out / f"{spec.name}.json")
        n_commits = len(rec.get("commits", []))
        print(
            f"{spec.name:<14} {rec['status']:<9} {rec.get('reason', '')[:80]:<80} "
            f"tests={len(rec.get('tests', []))} sites={rec.get('n_sites_valid')} "
            f"commits={n_commits} {rec['elapsed_s']}s",
            flush=True,
        )


if __name__ == "__main__":
    main()
