"""Run E6 (docs/experiments.md §12) on frozen D1 v2 × D3 v1 and write experiments/e6_<hashes>.json.

Usage: python scripts/run_e6.py [--seed 0]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

import pandas as pd

from siliconai.ppa_prediction.experiment import run_e6
from siliconai.ppa_prediction.table import build_units, load_d3


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--d1-manifest", type=Path, default=Path("data/d1/d1_v2.manifest.json"))
    ap.add_argument("--d3-manifest", type=Path, default=Path("data/d3/d3_v1.manifest.json"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out-dir", type=Path, default=Path("experiments"))
    args = ap.parse_args()
    m1 = json.loads(args.d1_manifest.read_text())
    m3 = json.loads(args.d3_manifest.read_text())
    d1 = pd.read_parquet(args.d1_manifest.parent / m1["file"])
    d3 = load_d3(args.d3_manifest.parent / m3["records"])
    units, quality = build_units(d1, d3)
    t0 = time.monotonic()
    res = run_e6(units, seed=args.seed)
    sha = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    record = {
        "experiment": "E6",
        "protocol": "docs/experiments.md §12",
        "d1_hash": m1["content_hash"],
        "d3_hash": m3["content_hash"],
        "git_sha": sha,
        "seed": args.seed,
        "data_quality": quality,
        "elapsed_s": round(time.monotonic() - t0, 1),
        **res,
    }
    path = args.out_dir / f"e6_{m1['content_hash']}_{m3['content_hash']}.json"
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"primary": record["primary"], "quality": quality}, indent=1))
    print("wrote", path)


if __name__ == "__main__":
    main()
