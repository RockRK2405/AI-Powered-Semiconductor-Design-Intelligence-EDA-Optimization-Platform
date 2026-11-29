"""Clock periods (--periods) and E8 (docs/experiments.md §14).

Usage:
  python scripts/run_e8.py --periods --designs-dir <image flow/designs copy>
      writes data/d1/clock_periods.json (committed, so E8 needs no image)
  python scripts/run_e8.py
      runs E8 on D1 v2 x D3 v2, writes experiments/e8_<d1>_<d3>.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

import pandas as pd

from siliconai.physical_design_risk.clock import period_record
from siliconai.physical_design_risk.experiment import run_e8
from siliconai.physical_design_risk.table import build, load_inputs

D1M = Path("data/d1/d1_v2.manifest.json")
D3M = Path("data/d3/d3_v2.manifest.json")
PERIODS = Path("data/d1/clock_periods.json")
ORFS_IMAGE = "openroad/orfs@sha256:620c13d94b80290ccaa6d6d7fbaef9632bdb06ba7e6aedb88da845159b840c09"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--periods", action="store_true")
    ap.add_argument("--designs-dir", type=Path)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    if args.periods:
        m1 = json.loads(D1M.read_text())
        d1 = pd.read_parquet(D1M.parent / m1["file"], columns=["meta__design_id", "meta__origin"])
        recs = {
            r.meta__design_id: period_record(r.meta__design_id, r.meta__origin, args.designs_dir)
            for r in d1.drop_duplicates().itertuples()
        }
        out = {
            "description": "Clock period per D1 v2 design id, in the platform's SDC unit",
            "d1_hash": m1["content_hash"],
            "orfs_image": ORFS_IMAGE,
            "periods": dict(sorted(recs.items())),
        }
        PERIODS.write_text(json.dumps(out, indent=1) + "\n")
        print(f"wrote {len(recs)} periods to {PERIODS}")
        return
    d1, d3, periods, m1, m3 = load_inputs(D1M, D3M, PERIODS)
    df, quality = build(d1, d3, periods)
    t0 = time.monotonic()
    res = run_e8(df, seed=args.seed)
    sha = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    rec = {
        "experiment": "E8",
        "protocol": "docs/experiments.md §14",
        "d1_hash": m1["content_hash"],
        "d3_hash": m3["content_hash"],
        "git_sha": sha,
        "seed": args.seed,
        "data_quality": quality,
        "elapsed_s": round(time.monotonic() - t0, 1),
        **res,
    }
    out = Path("experiments") / f"e8_{m1['content_hash']}_{m3['content_hash']}.json"
    out.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps({"quality": quality, "H8a": res["H8a"]["verdict"], "H8b": res["H8b"]["verdict"]})
    )
    print("wrote", out)


if __name__ == "__main__":
    main()
