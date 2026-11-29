"""Freeze D4 (--freeze) or run E7 on the frozen D4 (docs/experiments.md §13).

Usage:
  python scripts/run_e7.py --freeze      # writes data/d4/d4_v1.manifest.json
  python scripts/run_e7.py               # runs E7, writes experiments/e7_<hash>.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from pathlib import Path

from siliconai.verification_intelligence.experiment import run_e7
from siliconai.verification_intelligence.rank import build_table, load_designs

D4 = Path("data/d4")


def digest(files: list[Path]) -> str:
    h = hashlib.sha256()
    for p in files:
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    files = sorted((D4 / "designs").glob("*.json"))
    man_path = D4 / "d4_v1.manifest.json"
    if args.freeze:
        recs = load_designs(D4 / "designs")
        ok = [r for r in recs if r["status"] == "ok"]
        man = {
            "name": "d4_v1",
            "history_origin": "simulated_mutation",
            "content_hash": digest(files)[:16],
            "files": [p.name for p in files],
            "designs_ok": [r["design"] for r in ok],
            "designs_excluded": {r["design"]: r["reason"] for r in recs if r["status"] != "ok"},
            "n_commits": sum(len(r["commits"]) for r in ok),
            "n_test_runs": sum(len(r["results"]) for r in ok),
            "built_by": "scripts/collect_d4.py",
            "frozen": time.strftime("%Y-%m-%d"),
        }
        man_path.write_text(json.dumps(man, indent=2) + "\n")
        print(json.dumps(man, indent=1))
        return
    man = json.loads(man_path.read_text())
    if digest(files)[:16] != man["content_hash"]:
        raise SystemExit("D4 files do not match the frozen manifest")
    recs = load_designs(D4 / "designs")
    df = build_table(recs)
    t0 = time.monotonic()
    res = run_e7(recs, df, seed=args.seed)
    sha = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    rec = {
        "experiment": "E7",
        "protocol": "docs/experiments.md §13",
        "d4_hash": man["content_hash"],
        "git_sha": sha,
        "seed": args.seed,
        "elapsed_s": round(time.monotonic() - t0, 1),
        **res,
    }
    out = Path("experiments") / f"e7_{man['content_hash']}.json"
    out.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
    print(rec["H7"], json.dumps(res["primary_logo"]["vs_CH"]["HGB"]["apfd"]))
    print("wrote", out)


if __name__ == "__main__":
    main()
