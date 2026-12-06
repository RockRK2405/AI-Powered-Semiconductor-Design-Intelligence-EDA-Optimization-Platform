"""Flag D1 runs whose runtime labels were inflated by slow tool starts (P11-09, P11-13).

Usage:
  python scripts/flag_slow_starts.py [--rule idle|wbl] [--registry data/d1/registry]
                                     [--out FILE] [--filtered-dir DIR]

Two rules:
- ``idle`` (the default; docs/experiments.md §21, validated in L4): a run is flagged if the idle
  time of its label steps (wall - user - sys CPU, counting only positive values) is I >= 0.5 s
  and would shrink its total-time label by r = ln(T / (T - I)) >= 0.05. It catches a cold tool
  at any step (``siliconai.label_quality.label_idle``, ``idle_flag``). Output by default:
  ``data/l4/d1_slow_starts.json``.
- ``wbl`` (§18, kept for comparison): ``write_binary_libs`` took more than 1.0 s + 0.5 s per
  liberty file it converted. The number converted comes from the step's log when it is on disk
  (the counts are saved with the output, so the flags can be recomputed without the logs).
  Output by default: ``data/l1/d1_slow_starts.json``.

``--filtered-dir`` also writes D1 v1 and v2 without the flagged rows (with a manifest for v1,
which E1b's ``--seen`` needs): the inputs of the exploratory E1/E1b sensitivity.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from siliconai.label_quality import (
    L4_MIN_IDLE_S,
    L4_MIN_LABEL_INFLATION,
    SLOW_START_BASE_S,
    SLOW_START_PER_LIBRARY_S,
    binary_libs_written,
    idle_flag,
    label_idle,
    slow_start,
)
from siliconai.reproduce import load_registry

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = {"idle": "data/l4/d1_slow_starts.json", "wbl": "data/l1/d1_slow_starts.json"}


def flag_wbl(runs: list[dict], steps: dict, known: dict) -> tuple[list[dict], dict]:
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
        "converted": converted,
    }
    return flagged, out


def flag_idle(runs: list[dict], steps: dict) -> tuple[list[dict], dict]:
    flagged, checked = [], 0
    for run in sorted(runs, key=lambda r: r["run_id"]):
        if run["run_id"] not in steps:
            continue
        checked += 1
        m = label_idle(steps[run["run_id"]])
        if idle_flag(m):
            flagged.append({"run_id": run["run_id"], "status": run["status"], **m})
    out = {
        "rule": f"label-step idle time I >= {L4_MIN_IDLE_S} s and r = ln(T / (T - I)) >= "
        f"{L4_MIN_LABEL_INFLATION} (docs/experiments.md §21)",
        "n_runs_checked": checked,
    }
    return flagged, out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rule", choices=("idle", "wbl"), default="idle")
    ap.add_argument("--registry", type=Path, default=ROOT / "data/d1/registry")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--filtered-dir", type=Path)
    args = ap.parse_args()
    args.out = args.out or ROOT / DEFAULT_OUT[args.rule]
    runs, steps = load_registry(args.registry)
    if args.rule == "wbl":
        prev = json.loads(args.out.read_text()) if args.out.exists() else {}
        flagged, out = flag_wbl(runs, steps, prev.get("converted", {}))
    else:
        flagged, out = flag_idle(runs, steps)
    out["flagged"] = flagged
    args.out.parent.mkdir(parents=True, exist_ok=True)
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
