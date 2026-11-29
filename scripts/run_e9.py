"""Run E9 (docs/experiments.md §15) on D1 v2 (+ D3 v2 for the pre-run policy).

Usage: python scripts/run_e9.py [--seed 0]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

import pandas as pd

from siliconai.decision.experiment import build_table, run_e9

D1M = Path("data/d1/d1_v2.manifest.json")
D3M = Path("data/d3/d3_v2.manifest.json")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    m1, m3 = json.loads(D1M.read_text()), json.loads(D3M.read_text())
    d1 = pd.read_parquet(D1M.parent / m1["file"])
    lines = (D3M.parent / m3["records"]).read_text().splitlines()
    d3 = {json.loads(x)["design"]: json.loads(x) for x in lines if x.strip()}
    df = build_table(d1, d3)
    t0 = time.monotonic()
    res = run_e9(df, seed=args.seed)
    sha = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    rec = {
        "experiment": "E9",
        "protocol": "docs/experiments.md §15",
        "simulation": True,
        "d1_hash": m1["content_hash"],
        "d3_hash": m3["content_hash"],
        "git_sha": sha,
        "seed": args.seed,
        "n_runs": len(df),
        "n_groups": int(df["group"].nunique()),
        "elapsed_s": round(time.monotonic() - t0, 1),
        **res,
    }
    out = Path("experiments") / f"e9_{m1['content_hash']}_{m3['content_hash']}.json"
    out.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
    print(res["H9"], json.dumps(res["primary"]["vs_STATIC_Q90"]["CONF"]))
    print("wrote", out)


if __name__ == "__main__":
    main()
