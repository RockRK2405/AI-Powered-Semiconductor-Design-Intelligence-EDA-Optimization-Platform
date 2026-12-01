"""L1: first-run overhead in runtime labels (docs/experiments.md §18; TODO P11-09).

Usage (needs root, to drop the page cache, and Docker with the pinned ORFS image):
  python scripts/run_l1.py --work workspace/l1
  python scripts/run_l1.py --from-registry   # recompute experiments/l1.json from data/l1

The run:
1. Setup: one gcd run per platform fills the workspace's binary-liberty cache (not analysed).
2. Ten blocks, 2 replicates x 5 platforms. Each block runs gcd three times:
   COLD (page cache dropped), WARM (immediately after) and WARMED (cache dropped, then the
   W1 warm-up). Nothing else should run on the machine.
3. The registry is exported to ``data/l1/registry``, with ``data/l1/binary_libs_written.json``
   (from the logs) and ``data/l1/warmups.json``. The record is ``experiments/l1.json``, and
   ``--from-registry`` recomputes it from those files alone.
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from siliconai.data.exchange import export_jsonl
from siliconai.data.registry import Registry
from siliconai.eda.collect import execute_and_record, make_run_id, orfs_design_record
from siliconai.eda.host import host_fingerprint
from siliconai.eda.warmup import DROP_CACHES, drop_page_cache, run_warmup
from siliconai.label_quality import (
    CONDITIONS,
    binary_libs_written,
    evaluate_l1,
    flow_time,
    step_overheads,
)
from siliconai.reproduce import load_registry
from siliconai.sweep.runner import RUN_SUBDIRS, prune_artifacts

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "openroad/orfs@sha256:620c13d94b80290ccaa6d6d7fbaef9632bdb06ba7e6aedb88da845159b840c09"
PLATFORMS = ("nangate45", "sky130hd", "asap7", "ihp-sg13g2", "gf180")
REPLICATES = 2
TIMEOUT_S = 900
log = logging.getLogger("l1")


def repeat_index(replicate: int, condition: str) -> int:
    """Setup runs are r0; block (replicate r, condition c) is r(1 + 3(r-1) + c)."""
    return 1 + 3 * (replicate - 1) + CONDITIONS.index(condition)


def written_from_logs(steps: dict) -> dict[str, int | None]:
    """run_id -> liberty files converted, read from each run's write_binary_libs log."""
    out = {}
    for run_id, st in steps.items():
        path = st.get("write_binary_libs", {}).get("log_path")
        text = Path(path).read_text(errors="replace") if path and Path(path).is_file() else ""
        out[run_id] = binary_libs_written(text)
    return out


def run_view(runs: dict, steps: dict, written: dict, run_id: str) -> dict:
    """What the analysis needs from one run in an exported registry."""
    run = runs.get(run_id)
    if run is None:
        return {"status": "missing"}
    st = steps.get(run_id, {})
    return {
        "run_id": run_id,
        "status": run["status"],
        "started_at": run.get("started_at"),
        "T": flow_time([{"step": k, **v} for k, v in st.items()]),
        "binary_libs_written": written.get(run_id),
        "steps": {
            k: {"wall_s": v.get("wall_s"), "peak_rss_mb": v.get("peak_rss_mb")}
            for k, v in st.items()
        },
    }


def analyse(data_dir: Path, meta: dict) -> dict:
    runs_list, steps = load_registry(data_dir / "registry")
    runs = {r["run_id"]: r for r in runs_list}
    written = json.loads((data_dir / "binary_libs_written.json").read_text())
    warmups = json.loads((data_dir / "warmups.json").read_text())
    blocks = []
    for rep in range(1, REPLICATES + 1):
        for plat in PLATFORMS:
            rv = {
                c: run_view(
                    runs, steps, written, make_run_id(f"gcd_{plat}", {}, repeat_index(rep, c))
                )
                for c in CONDITIONS
            }
            blocks.append({"platform": plat, "replicate": rep, "runs": rv})
    result = evaluate_l1(blocks)
    used = [b for b in blocks if not any(
        e["platform"] == b["platform"] and e["replicate"] == b["replicate"]
        for e in result["excluded"])]  # fmt: skip
    by_platform = {}
    for plat in PLATFORMS:
        rows = [r for r in result["per_block"] if r["platform"] == plat]
        by_platform[plat] = {
            "T_WARM": [r["T_WARM"] for r in rows],
            "extra_s_cold": [round(r["T_COLD"] - r["T_WARM"], 2) for r in rows],
            "ln_cold_over_warm": [r["ln_cold_over_warm"] for r in rows],
            "ln_warmed_over_warm": [r["ln_warmed_over_warm"] for r in rows],
        }
    peak = {
        c: [max((s["peak_rss_mb"] or 0) for s in b["runs"][c]["steps"].values()) for b in used]
        for c in CONDITIONS
    }
    return {
        "experiment": "l1",
        "protocol": "docs/experiments.md §18",
        **meta,
        "result": result,
        "by_platform": by_platform,
        "steps_cold": step_overheads(used, "COLD"),
        "steps_warmed": step_overheads(used, "WARMED"),
        "peak_mb_max_step": peak,
        "warmups": warmups,
        "blocks": [
            {
                "platform": b["platform"],
                "replicate": b["replicate"],
                "runs": {
                    c: {k: v for k, v in r.items() if k != "steps"} for c, r in b["runs"].items()
                },
            }
            for b in blocks
        ],  # fmt: skip
    }


def run(work: Path, data_dir: Path) -> None:
    if not DROP_CACHES.exists() or not DROP_CACHES.stat().st_mode & 0o200:
        sys.exit(f"{DROP_CACHES} is not writable: L1 needs root")
    work.mkdir(parents=True, exist_ok=True)
    work_dir, warm_logs = work / "runs", work / "warmup_logs"
    warmups: dict[str, list] = {p: [] for p in PLATFORMS}
    with Registry(work / "registry.sqlite") as reg:

        def gcd(plat: str, k: int) -> None:
            cfg = f"./designs/{plat}/gcd/config.mk"
            rid = make_run_id(f"gcd_{plat}", {}, k)
            prune_artifacts(work_dir, plat, rid, RUN_SUBDIRS)  # a clean attempt
            rec = execute_and_record(
                reg, orfs_design_record(cfg), cfg, {}, work_dir=work_dir, image=IMAGE,
                timeout_s=TIMEOUT_S, repeat_index=k, skip_existing=False,
            )  # fmt: skip
            prune_artifacts(work_dir, plat, rid)  # keep logs, drop results/objects
            log.info("%s: %s in %.1f s", rid, rec.status, rec.wall_s or 0)

        for plat in PLATFORMS:  # setup: fill the binary-liberty cache
            gcd(plat, 0)
        for rep in range(1, REPLICATES + 1):
            for plat in PLATFORMS:
                drop_page_cache()
                gcd(plat, repeat_index(rep, "COLD"))
                gcd(plat, repeat_index(rep, "WARM"))
                drop_page_cache()
                w = run_warmup(IMAGE, plat, log_dir=warm_logs)
                warmups[plat].append(w.__dict__)
                log.info("warm-up %s: %s", plat, w)
                gcd(plat, repeat_index(rep, "WARMED"))
        export_jsonl(reg, data_dir / "registry")
    _, steps = load_registry(data_dir / "registry")
    (data_dir / "binary_libs_written.json").write_text(
        json.dumps(written_from_logs(steps), indent=1, sort_keys=True) + "\n"
    )
    (data_dir / "warmups.json").write_text(json.dumps(warmups, indent=1) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, default=ROOT / "workspace/l1")
    ap.add_argument("--data", type=Path, default=ROOT / "data/l1")
    ap.add_argument("--from-registry", action="store_true", help="only recompute the record")
    ap.add_argument("--out", type=Path, default=ROOT / "experiments/l1.json")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    t0 = time.monotonic()
    if not args.from_registry:
        run(args.work, args.data)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                         text=True, check=False).stdout.strip()  # fmt: skip
    meta = {
        "image": IMAGE,
        "design": "gcd, default configuration (44136fa3)",
        "host": host_fingerprint(),
        "git_sha": sha or None,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "elapsed_s": round(time.monotonic() - t0, 1),
    }
    rec = analyse(args.data, meta)
    args.out.write_text(json.dumps(rec, indent=1, default=str) + "\n")
    r = rec["result"]
    print(json.dumps({"L1a": r["L1a"], "L1b": r["L1b"], "n_used": r["n_used"],
                      "excluded": r["excluded"]}, indent=1))  # fmt: skip


if __name__ == "__main__":
    main()
