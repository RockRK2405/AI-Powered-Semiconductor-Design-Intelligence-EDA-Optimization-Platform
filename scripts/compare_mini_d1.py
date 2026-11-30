"""R2 criteria 1–3: compare regenerated runs with the D1 runs of the same configuration (§17).

Usage: python scripts/compare_mini_d1.py --new <exported registry> [--ref data/d1/registry]
                                          --out <comparison.json>
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from siliconai.reproduce import compare_runs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", type=Path, required=True)
    ap.add_argument("--ref", type=Path, default=Path("data/d1/registry"))
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    res = compare_runs(args.new, args.ref)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res["criteria"], indent=1))
    for r in res["runs"]:
        print(r["run_id"], r.get("error") or
              f"QoR diffs {r['n_qor_differences']} of {r['qor_metrics_compared']}, "
              f"flow ln ratio {r['flow_ln_wall']:+.3f}")  # fmt: skip


if __name__ == "__main__":
    main()
