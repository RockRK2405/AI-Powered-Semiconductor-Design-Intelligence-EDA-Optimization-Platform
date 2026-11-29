"""Run the RTL feature extractor on every design in D1 v2 (TODO P4-07; smoke run, D3 v0).

Generated designs are regenerated from their names (siliconai.rtlgen). ORFS designs are read from
a copy of ``flow/designs/src`` taken from the pinned ORFS image (pass it with ``--orfs-src``);
their RTL is not committed (it has its own licences). Only the derived features and a digest of
the exact input files are written.

The file lists and tops below follow each design's ORFS ``config.mk`` (named in ``config``).
Where platforms differ (riscv32i: ``riscv_top`` with memory macros on asap7, ``riscv`` elsewhere)
the core without macros is used.

Usage:
  python scripts/rtl_features_d1.py --orfs-src <dir> [--out data/d3/rtl_features_d1v2.jsonl]
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import pandas as pd

from siliconai.rtl_intelligence.extract import analyse_files, analyse_paths
from siliconai.rtl_intelligence.inputs import Limits, RtlInputError
from siliconai.rtlgen.generators import FAMILIES, generate

# ORFS reference designs are trusted inputs from the pinned image; mock-alu has a 3.9 MB
# generated multiplier, above the 1 MiB upload limit. All other checks still apply.
TRUSTED_LIMITS = Limits(files=64, file_bytes=8 * 1024 * 1024, total_bytes=32 * 1024 * 1024)
PLATFORMS = ("asap7", "gf180", "ihp-sg13g2", "nangate45", "sky130hd")

# design -> (top, source globs (relative to src/), include-only files, config used)
ORFS = {
    "aes": ("aes_cipher_top", ["aes/*.v"], [], "nangate45/aes"),
    "dynamic_node": (
        "dynamic_node_top_wrap",
        ["dynamic_node/dynamic_node.pickle.v"],
        [],
        "nangate45/dynamic_node",
    ),
    "ethmac": ("ethmac", ["ethmac/*.v"], [], "asap7/ethmac"),
    "gcd": ("gcd", ["gcd/*.v"], [], "nangate45/gcd"),
    "ibex": (
        "ibex_core",
        ["ibex_sv/ibex_pkg.sv", "ibex_sv/*.sv", "ibex_sv/syn/rtl/prim_clock_gating.v"],
        [
            "ibex_sv/vendor/lowrisc_ip/prim/rtl/prim_assert.sv",
            "ibex_sv/vendor/lowrisc_ip/prim/rtl/prim_assert_dummy_macros.svh",
        ],
        "nangate45/ibex",
    ),
    "jpeg": ("jpeg_encoder", ["jpeg/*.v"], ["jpeg/include/dct_cos_table.v"], "nangate45/jpeg"),
    "mock_alu": ("MockAlu", ["mock-alu/*.v"], [], "asap7/mock-alu"),
    "picorv32": ("picorv32", ["picorv32/*.sv"], [], "nangate45/picorv32"),
    "riscv32i": ("riscv", ["riscv32i/*.v"], [], "sky130hd/riscv32i"),
    "spi": ("spi", ["spi/spi.v"], [], "ihp-sg13g2/spi"),
    "uart": ("uart", ["uart/*.v"], [], "asap7/uart"),
}


def strip_platform(design_id: str) -> str:
    for p in PLATFORMS:
        if design_id.endswith("_" + p):
            return design_id[: -len(p) - 1]
    return design_id


def generated_params(name: str) -> tuple[str, dict[str, int]]:
    """Invert rtlgen's ``_name``: sai_<family>_<k0><v0>_<k1><v1>... with keys sorted."""
    _, family, *tokens = name.split("_")
    keys = sorted(FAMILIES[family][1])
    if len(tokens) != len(keys):
        raise ValueError(f"cannot parse generated design name {name!r}")
    params = {k: int(t[1:]) for k, t in zip(keys, tokens, strict=True)}
    return family, params


def orfs_inputs(src: Path, design: str) -> tuple[list[Path], list[Path]]:
    _, globs, inc, _ = ORFS[design]
    files: list[Path] = []
    for g in globs:
        for p in sorted(src.glob(g)):
            if p not in files:
                files.append(p)
    return files, [src / i for i in inc]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--orfs-src", type=Path, required=True)
    ap.add_argument("--d1", type=Path, default=Path("data/d1/d1_v2.parquet"))
    ap.add_argument("--out", type=Path, default=Path("data/d3/rtl_features_d1v2.jsonl"))
    args = ap.parse_args()

    df = pd.read_parquet(args.d1, columns=["meta__design_id", "meta__design_group", "meta__origin"])
    designs = (
        df.assign(design=df.meta__design_id.map(strip_platform))
        .drop_duplicates("design")
        .sort_values(["meta__design_group", "design"])
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for d in designs.itertuples():
        t0 = time.monotonic()
        row = {"design": d.design, "design_group": d.meta__design_group, "origin": d.meta__origin}
        try:
            if d.meta__origin == "generated":
                family, params = generated_params(d.design)
                g = generate(family, params)
                row["source"] = {"family": family, "params": params}
                rep = analyse_files({f"{g.name}.v": g.verilog.encode()}, g.name)
            else:
                key = d.design.replace("-", "_")
                files, inc = orfs_inputs(args.orfs_src, key)
                row["source"] = {"orfs_config": ORFS[key][3]}
                rep = analyse_paths(
                    files + inc,
                    ORFS[key][0],
                    include_only={p.name for p in inc},
                    limits=TRUSTED_LIMITS,
                )
        except RtlInputError as exc:
            row.update(status="refused", reason=str(exc))
        else:
            r = rep.to_dict()
            row.update(
                status="ok" if rep.ok else "partial",
                top=r["top"],
                digest=r["digest"],
                n_files=len(r["files"]),
                lint=r["lint"]["verdict"],
                lint_codes=sorted({m["code"] or "syntax" for m in r["lint"]["messages"]}),
                stage_ok={s: (r[s] or {}).get("ok") for s in ("ast", "yosys", "generic")},
                errors={s: (r[s] or {}).get("errors", [])[:3] for s in ("ast", "yosys", "generic")},
                wall_s={s: round((r[s] or {}).get("wall_s") or 0, 2) for s in ("yosys", "generic")},
                features=r["features"],
                versions=r["versions"],
            )
        row["elapsed_s"] = round(time.monotonic() - t0, 1)
        rows.append(row)
        print(
            f"{row['design']:<28} {row['status']:<8} {row.get('lint', ''):<5} "
            f"{row.get('stage_ok', row.get('reason', ''))} {row['elapsed_s']}s",
            flush=True,
        )
    args.out.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    print(f"wrote {len(rows)} rows to {args.out}")


if __name__ == "__main__":
    main()
