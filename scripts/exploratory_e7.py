"""Exploratory follow-up to E7 (NOT pre-registered; docs/experiments.md §9).

Questions asked after seeing the E7 result:
1. How dense are failures? With golden-trace tests most tests may fail on every bug, and when
   all n tests fail, APFD = 0.5 for every ordering.
2. Do the orderings differ more on commits where failures are sparse (≤ half the tests fail)?
3. Which tests fail most often, and how does the coverage feature relate to failure?

Usage: python scripts/exploratory_e7.py
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from siliconai.runtime_intelligence.evaluate import group_bootstrap_diff
from siliconai.verification_intelligence.rank import build_table, load_designs


def main() -> None:
    man = json.loads(Path("data/d4/d4_v1.manifest.json").read_text())
    rec = json.loads(Path(f"experiments/e7_{man['content_hash']}.json").read_text())
    pc = pd.DataFrame(rec["per_commit"])
    pc["frac"] = pc["n_fail"] / pc["n_tests"]
    bins = pd.cut(pc["frac"], [0, 0.25, 0.5, 0.75, 0.999, 1.0])
    out = {
        "exploratory": True,
        "d4_hash": man["content_hash"],
        "fail_fraction": {
            "median": float(pc["frac"].median()),
            "mean": float(pc["frac"].mean()),
            "all_tests_fail_commits": int((pc["frac"] == 1).sum()),
            "histogram": {str(k): int(v) for k, v in bins.value_counts().sort_index().items()},
            "median_by_design": pc.groupby("design")["frac"].median().round(3).to_dict(),
        },
    }
    sparse = pc[pc["frac"] <= 0.5]
    g = sparse["design"].to_numpy()
    out["sparse_commits"] = {
        "n_commits": len(sparse),
        "n_designs": int(sparse["design"].nunique()),
        "mean_apfd": {
            m: float(sparse[f"apfd_{m}"].mean()) for m in ("R", "S", "H", "CH", "HGB", "LR")
        },
        "HGB_minus_CH": group_bootstrap_diff(
            sparse["apfd_HGB"].to_numpy(), sparse["apfd_CH"].to_numpy(), g, seed=0
        ),
        "LR_minus_CH": group_bootstrap_diff(
            sparse["apfd_LR"].to_numpy(), sparse["apfd_CH"].to_numpy(), g, seed=0
        ),
    }
    df = build_table(load_designs(Path("data/d4/designs")))
    b = df[df["kind"] == "buggy"]
    kind = b["test"].str.replace(r"^hold_.*", "hold_*", regex=True)
    out["fail_rate_by_test_kind"] = b.groupby(kind)["fail"].mean().round(3).to_dict()
    out["cov_changed_mean_by_outcome"] = {
        "pass": float(b.loc[b["fail"] == 0, "cov_changed"].mean()),
        "fail": float(b.loc[b["fail"] == 1, "cov_changed"].mean()),
    }
    out["share_rows_cov_changed_1"] = float((b["cov_changed"] == 1).mean())
    path = Path("experiments") / f"exploratory_e7_{man['content_hash']}.json"
    path.write_text(json.dumps(out, indent=2, sort_keys=True, default=float) + "\n")
    print(
        json.dumps(
            {k: out[k] for k in ("fail_fraction", "sparse_commits")}, indent=1, default=float
        )
    )


if __name__ == "__main__":
    main()
