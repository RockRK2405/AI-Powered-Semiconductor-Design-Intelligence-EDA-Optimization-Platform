"""Add the label-quality columns (P11-14) to a frozen dataset, as a new dataset version.

Usage:
  python scripts/annotate_dataset.py --base data/d1/d1_v1.parquet --out data/d1/d1_v1_1.parquet
  python scripts/annotate_dataset.py --base data/d1/d1_v2.parquet --out data/d1/d1_v2_1.parquet

The columns are those ``build_table`` now adds when a dataset is frozen: ``meta__label_idle_s``,
``meta__label_inflation`` and ``meta__slow_start`` (docs/experiments.md §21). They come from the
steps in the registry export. Frozen datasets keep their hashes, so the result is a new file
with its own manifest. Every other column is copied unchanged.

The script refuses to write unless:
- the base dataset matches its manifest's hash;
- every row's run has steps in the registry, and their label time agrees with the row's
  ``y__total__ln_wall`` (the same steps the label was built from);
- dropping the new columns gives back the base dataset's hash.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import pandas as pd

from siliconai.data.dataset import content_hash
from siliconai.label_quality import (
    L4_MIN_IDLE_S,
    L4_MIN_LABEL_INFLATION,
    LABEL_QUALITY_COLUMNS,
    label_idle,
    label_quality_columns,
)
from siliconai.reproduce import load_registry

ROOT = Path(__file__).resolve().parents[1]
LABEL_TOLERANCE = 2e-3  # ln units; label_idle rounds T to 1 ms


def annotate(base: pd.DataFrame, steps: dict[str, dict]) -> pd.DataFrame:
    """``base`` with the label-quality columns, after checking the steps match its labels."""
    present = [c for c in LABEL_QUALITY_COLUMNS if c in base.columns]
    if present:
        raise ValueError(f"already annotated: {present}")
    rows, problems = [], []
    for rid, y_total in zip(base["meta__run_id"], base["y__total__ln_wall"], strict=True):
        if rid not in steps:
            problems.append(f"{rid}: no steps in the registry")
            continue
        t = label_idle(steps[rid])["T"]
        if t <= 0 or abs(math.log(t) - y_total) > LABEL_TOLERANCE:
            problems.append(f"{rid}: label time {t} s in the registry, {math.exp(y_total):.3f} s")
        rows.append(label_quality_columns(steps[rid]))
    if problems:
        raise ValueError("registry does not match the dataset: " + "; ".join(problems[:5]))
    return pd.concat([base, pd.DataFrame(rows, index=base.index)], axis=1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--registry", type=Path, default=ROOT / "data/d1/registry")
    args = ap.parse_args()
    base = pd.read_parquet(args.base)
    base_manifest = json.loads(args.base.with_suffix(".manifest.json").read_text())
    if content_hash(base) != base_manifest["content_hash"]:
        raise SystemExit("base dataset does not match its manifest hash: refusing")
    _, steps = load_registry(args.registry)
    out = annotate(base, steps)
    if content_hash(out.drop(columns=list(LABEL_QUALITY_COLUMNS))) != base_manifest["content_hash"]:
        raise SystemExit("annotation changed existing columns: refusing")
    out.to_parquet(args.out, index=False)
    flagged = sorted(out.loc[out["meta__slow_start"], "meta__run_id"])
    manifest = {
        **base_manifest,
        "file": args.out.name,
        "content_hash": content_hash(out),
        "columns": out.shape[1],
        "base": {"file": args.base.name, "content_hash": base_manifest["content_hash"]},
        "added_columns": list(LABEL_QUALITY_COLUMNS),
        "slow_start_rule": f"label-step idle time >= {L4_MIN_IDLE_S} s and ln(T / (T - idle)) "
        f">= {L4_MIN_LABEL_INFLATION} (docs/experiments.md §21)",
        "slow_starts": flagged,
    }
    manifest_path = args.out.with_suffix(".manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: manifest[k] for k in ("file", "content_hash", "rows", "slow_starts")}))


if __name__ == "__main__":
    main()
