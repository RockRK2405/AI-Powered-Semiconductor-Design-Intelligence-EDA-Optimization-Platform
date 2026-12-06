"""L4: validate the idle-time slow-start flag on unseen runs (docs/experiments.md §21; P11-13).

Run it once, right after the VM boots, before anything else reads the ORFS image:
  python scripts/run_l4.py
  python scripts/run_l4.py --from-registry   # recompute experiments/l4.json from data/l3, data/l4

New runs (no warm-up): gcd on asap7 twice, then gcd on nangate45 twice, in the L1 workspace
(libraries already converted; its binary-liberty cache is read first, as in §19). Validation
pairs: those two and L3's two (data/l3).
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
from siliconai.label_quality import evaluate_l4, slow_start
from siliconai.reproduce import load_registry
from siliconai.sweep.runner import RUN_SUBDIRS, prune_artifacts

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_l2 import boot_info, read_tree  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "openroad/orfs@sha256:620c13d94b80290ccaa6d6d7fbaef9632bdb06ba7e6aedb88da845159b840c09"
NEW = (("asap7", 31, 32), ("nangate45", 31, 32))  # platform, FIRST and SECOND repeat indices
L3 = (("asap7", 21, 22), ("gf180", 21, 22))
TIMEOUT_S = 900
log = logging.getLogger("l4")


def run(work: Path, data_dir: Path) -> None:
    work_dir = work / "runs"
    data_dir.mkdir(parents=True, exist_ok=True)
    boot = boot_info()
    boot["binary_libs_preread"] = read_tree(work_dir / "objects/binary_libs")
    log.info("boot %s", boot)
    with Registry(work / "l4_registry.sqlite") as reg:
        for plat, *ks in NEW:
            cfg = f"./designs/{plat}/gcd/config.mk"
            for k in ks:
                rid = make_run_id(f"gcd_{plat}", {}, k)
                prune_artifacts(work_dir, plat, rid, RUN_SUBDIRS)
                rec = execute_and_record(
                    reg, orfs_design_record(cfg), cfg, {}, work_dir=work_dir, image=IMAGE,
                    timeout_s=TIMEOUT_S, repeat_index=k, skip_existing=False,
                )  # fmt: skip
                prune_artifacts(work_dir, plat, rid)
                log.info("%s: %s in %.1f s", rid, rec.status, rec.wall_s or 0)
        export_jsonl(reg, data_dir / "registry")
    (data_dir / "boot.json").write_text(json.dumps(boot, indent=1) + "\n")


def pairs_from(data_dir: Path, spec: tuple, tag: str) -> tuple[list[dict], dict]:
    runs, steps = load_registry(data_dir / "registry")
    status = {r["run_id"]: r["status"] for r in runs}
    pairs, old_rule = [], {}
    for plat, kf, ks in spec:
        f, s = (make_run_id(f"gcd_{plat}", {}, k) for k in (kf, ks))
        if status.get(f) != "success" or status.get(s) != "success":
            raise SystemExit(f"{tag} {plat}: runs not successful: {status.get(f)}, {status.get(s)}")
        pairs.append({"name": f"{tag} {plat}", "first": steps[f], "second": steps[s]})
        for rid in (f, s):  # the §18 rule; these workspaces convert no libraries
            wbl = steps[rid].get("write_binary_libs", {}).get("wall_s")
            old_rule[rid] = slow_start(wbl, 0)
    return pairs, old_rule


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, default=ROOT / "workspace/l1")
    ap.add_argument("--from-registry", action="store_true", help="only recompute the record")
    ap.add_argument("--out", type=Path, default=ROOT / "experiments/l4.json")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    t0 = time.monotonic()
    if not args.from_registry:
        run(args.work, ROOT / "data/l4")
    p3, old3 = pairs_from(ROOT / "data/l3", L3, "L3")
    p4, old4 = pairs_from(ROOT / "data/l4", NEW, "L4")
    result = evaluate_l4(p3 + p4)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                         text=True, check=False).stdout.strip()  # fmt: skip
    rec = {
        "experiment": "l4",
        "protocol": "docs/experiments.md §21",
        "image": IMAGE,
        "host": host_fingerprint(),
        "boot": json.loads((ROOT / "data/l4/boot.json").read_text()),
        "git_sha": sha or None,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "elapsed_s": round(time.monotonic() - t0, 1),
        "result": result,
        "section18_rule_flags": {**old3, **old4},
    }
    args.out.write_text(json.dumps(rec, indent=1, default=str) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
