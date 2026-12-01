"""Flag D1 runs whose tools started slowly (P11-09; docs/experiments.md §18, D1 impact).

Usage:
  python scripts/flag_slow_starts.py [--registry data/d1/registry]
                                     [--out data/l1/d1_slow_starts.json] [--filtered-dir DIR]

``--filtered-dir`` also writes D1 v1 and v2 without the flagged rows (with a manifest for v1, which
E1b's ``--seen`` needs): the inputs of the exploratory E1/E1b sensitivity.

A run is flagged if its ``write_binary_libs`` step (outside every label; the first OpenROAD step
of a run) took more than 1.0 s + 0.5 s per liberty file it converted
(``siliconai.label_quality.slow_start``). The number converted comes from the step's log when
it is on disk (the counts are saved with the output, so the flags can be recomputed without the
logs); otherwise it counts as 0.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from siliconai.label_quality import (
    SLOW_START_BASE_S,
    SLOW_START_PER_LIBRARY_S,
    binary_libs_written,
    slow_start,
)
from siliconai.reproduce import load_registry

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", type=Path, default=ROOT / "data/d1/registry")
    ap.add_argument("--out", type=Path, default=ROOT / "data/l1/d1_slow_starts.json")
    ap.add_argument("--filtered-dir", type=Path)
    args = ap.parse_args()
    prev = json.loads(args.out.read_text()) if args.out.exists() else {}
    known = prev.get("converted", {})
    runs, steps = load_registry(args.registry)
    converted, flagged = {}, []
    for run in sorted(runs, key=lambda r: r["run_id"]):
        step = steps.get(run["run_id"], {}).get("write_binary_libs")
        if step is None:
            continue
        rid = run["run_id"]
        path = step.get("log_path")
        if path and Path(path).is_file():
            converted[rid] = binary_libs_written(Path(path).read_text(errors="replace"))
        else:
            converted[rid] = known.get(rid)
        if slow_start(step.get("wall_s"), converted[rid]):
            flagged.append(
                {
                    "run_id": rid,
                    "status": run["status"],
                    "write_binary_libs_s": step["wall_s"],
                    "converted": converted[rid],
                }
            )
    out = {
        "rule": f"write_binary_libs > {SLOW_START_BASE_S} s + {SLOW_START_PER_LIBRARY_S} s "
        "per converted liberty file",
        "n_runs_checked": len(converted),
        "n_converted_unknown": sum(v is None for v in converted.values()),
        "flagged": flagged,
        "converted": converted,
    }
    args.out.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "converted"}, indent=1))
    if args.filtered_dir:
        write_filtered({f["run_id"] for f in flagged}, args.filtered_dir)


def write_filtered(flagged: set[str], out_dir: Path) -> None:
    import pandas as pd

    from siliconai.data.dataset import content_hash

    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("d1_v1", "d1_v2"):
        df = pd.read_parquet(ROOT / f"data/d1/{name}.parquet")
        kept = df[~df["meta__run_id"].isin(flagged)]
        kept.to_parquet(out_dir / f"{name}_noslow.parquet", index=False)
        manifest = {
            "content_hash": content_hash(kept),
            "file": f"{name}_noslow.parquet",
            "rows": len(kept),
            "removed": sorted(set(df["meta__run_id"]) & flagged),
        }
        (out_dir / f"{name}_noslow.manifest.json").write_text(json.dumps(manifest, indent=1))
        print(name, len(df), "->", len(kept), "rows, hash", manifest["content_hash"])


if __name__ == "__main__":
    main()
