"""L2 and L3: a partial warm-up in a fresh boot (docs/experiments.md §19, §20; P11-10, P11-11).

Run it once, right after the VM boots, before anything else reads the ORFS image:
  python scripts/run_l2.py --experiment l3
  python scripts/run_l2.py --experiment l2 --from-registry   # recompute experiments/l2.json

L2 and L3 differ only in the warmed steps they judge (L2 named a Yosys step that asap7 does not
run) and in the repeat indices of their runs.

Sequence (§19):
1. read the L1 workspace's binary-liberty cache on the host (not a confound);
2. W1p for asap7: OpenROAD, Yosys and the asap7 platform only;
3. gcd on asap7 twice (FIRST, SECOND), then gcd on gf180 twice (descriptive);
4. drop the page cache, then W1p for asap7 again (its read time once everything was read).
Runs use the L1 workspace (every platform's libraries are already converted) and their own
registry. Outputs: data/l2/ (registry export, warm-ups, boot) and experiments/l2.json.
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from siliconai.data.exchange import export_jsonl
from siliconai.data.registry import Registry
from siliconai.eda.collect import execute_and_record, make_run_id, orfs_design_record
from siliconai.eda.host import host_fingerprint
from siliconai.eda.warmup import drop_page_cache, run_warmup
from siliconai.label_quality import (
    L2_UNWARMED_STEPS,
    L2_WARMED_STEPS,
    evaluate_l2,
    flow_time,
    slow_start,
)
from siliconai.reproduce import load_registry
from siliconai.sweep.runner import RUN_SUBDIRS, prune_artifacts

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "openroad/orfs@sha256:620c13d94b80290ccaa6d6d7fbaef9632bdb06ba7e6aedb88da845159b840c09"
# repeat indices of FIRST and SECOND (L1 used 0-6 in the same work directory), warmed steps
EXPERIMENTS = {
    "l2": {"runs": (11, 12), "warmed": L2_WARMED_STEPS, "protocol": "docs/experiments.md §19"},
    "l3": {"runs": (21, 22), "warmed": ("write_binary_libs", "1_synth"),
           "protocol": "docs/experiments.md §20"},
}  # fmt: skip
FIRST, SECOND = EXPERIMENTS["l2"]["runs"]  # L2's, kept for its tests
TIMEOUT_S = 900
log = logging.getLogger("l2")


def read_tree(path: Path) -> dict:
    """Read every file under ``path`` once (host side), returning counts and the time taken."""
    t0, n, size = time.monotonic(), 0, 0
    for p in sorted(Path(path).rglob("*")):
        if p.is_file() and not p.is_symlink():
            with p.open("rb") as f:
                while chunk := f.read(1 << 20):
                    size += len(chunk)
            n += 1
    return {"files": n, "bytes": size, "read_s": round(time.monotonic() - t0, 2)}


def boot_info() -> dict:
    up = float(Path("/proc/uptime").read_text().split()[0])
    return {"uptime_s_at_start": round(up, 1), "boot_id": host_fingerprint()["boot_id"]}


def run(work: Path, data_dir: Path, first: int, second: int) -> None:
    work_dir = work / "runs"
    data_dir.mkdir(parents=True, exist_ok=True)
    boot = boot_info()
    boot["binary_libs_preread"] = read_tree(work_dir / "objects/binary_libs")
    log.info("boot %s; binary libs read: %s", boot["boot_id"], boot["binary_libs_preread"])
    warmups = {"first": run_warmup(IMAGE, "asap7", log_dir=work / "l2_warmup",
                                   mode="openroad_yosys").__dict__}  # fmt: skip
    log.info("W1p: %s", warmups["first"])
    with Registry(work / "l2_registry.sqlite") as reg:
        for plat in ("asap7", "gf180"):
            cfg = f"./designs/{plat}/gcd/config.mk"
            for k in (first, second):
                rid = make_run_id(f"gcd_{plat}", {}, k)
                prune_artifacts(work_dir, plat, rid, RUN_SUBDIRS)
                rec = execute_and_record(
                    reg, orfs_design_record(cfg), cfg, {}, work_dir=work_dir, image=IMAGE,
                    timeout_s=TIMEOUT_S, repeat_index=k, skip_existing=False,
                )  # fmt: skip
                prune_artifacts(work_dir, plat, rid)
                log.info("%s: %s in %.1f s", rid, rec.status, rec.wall_s or 0)
        drop_page_cache()
        warmups["second"] = run_warmup(
            IMAGE, "asap7", log_dir=work / "l2_warmup", mode="openroad_yosys"
        ).__dict__
        log.info("W1p again: %s", warmups["second"])
        export_jsonl(reg, data_dir / "registry")
    (data_dir / "warmups.json").write_text(json.dumps(warmups, indent=1) + "\n")
    (data_dir / "boot.json").write_text(json.dumps(boot, indent=1) + "\n")


def walls(steps: dict, run_id: str) -> dict:
    return {k: v.get("wall_s") for k, v in steps.get(run_id, {}).items()}


def analyse(data_dir: Path, meta: dict, experiment: str = "l2") -> dict:
    cfg = EXPERIMENTS[experiment]
    first_k, second_k = cfg["runs"]
    runs, steps = load_registry(data_dir / "registry")
    status = {r["run_id"]: r["status"] for r in runs}
    pairs = {}
    for plat in ("asap7", "gf180"):
        f, s = (make_run_id(f"gcd_{plat}", {}, k) for k in (first_k, second_k))
        wf, ws = walls(steps, f), walls(steps, s)
        pairs[plat] = {
            "status": [status.get(f), status.get(s)],
            "T_first": round(flow_time([{"step": k, "wall_s": v} for k, v in wf.items()]), 2),
            "T_second": round(flow_time([{"step": k, "wall_s": v} for k, v in ws.items()]), 2),
            "first_is_slow_start": slow_start(wf.get("write_binary_libs"), 0),
            "evaluation": evaluate_l2(wf, ws, warmed=cfg["warmed"]),
        }
        if experiment == "l2":  # the steps asap7 actually runs; chosen after seeing L2
            pairs[plat]["post_hoc_not_preregistered"] = evaluate_l2(
                wf, ws, warmed=("write_binary_libs", "1_synth")
            )["L2b"]
    asap7 = pairs["asap7"]
    ok = asap7["status"] == ["success", "success"]
    return {
        "experiment": experiment,
        "protocol": cfg["protocol"],
        **meta,
        "boot": json.loads((data_dir / "boot.json").read_text()),
        "warmed_steps": list(cfg["warmed"]),
        "unwarmed_steps": list(L2_UNWARMED_STEPS),
        "result": asap7["evaluation"] if ok else {"error": f"runs: {asap7['status']}"},
        "pairs": pairs,
        "warmups": json.loads((data_dir / "warmups.json").read_text()),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--experiment", choices=sorted(EXPERIMENTS), default="l2")
    ap.add_argument("--work", type=Path, default=ROOT / "workspace/l1")
    ap.add_argument("--data", type=Path, help="default: data/<experiment>")
    ap.add_argument("--from-registry", action="store_true", help="only recompute the record")
    ap.add_argument("--out", type=Path, help="default: experiments/<experiment>.json")
    args = ap.parse_args()
    args.data = args.data or ROOT / "data" / args.experiment
    args.out = args.out or ROOT / "experiments" / f"{args.experiment}.json"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    t0 = time.monotonic()
    if not args.from_registry:
        run(args.work, args.data, *EXPERIMENTS[args.experiment]["runs"])
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                         text=True, check=False).stdout.strip()  # fmt: skip
    meta = {
        "image": IMAGE,
        "host": host_fingerprint(),
        "git_sha": sha or None,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "elapsed_s": round(time.monotonic() - t0, 1),
    }
    rec = analyse(args.data, meta, args.experiment)
    args.out.write_text(json.dumps(rec, indent=1, default=str) + "\n")
    print(json.dumps({"result": rec["result"], "warmups": rec["warmups"]}, indent=1))


if __name__ == "__main__":
    main()
