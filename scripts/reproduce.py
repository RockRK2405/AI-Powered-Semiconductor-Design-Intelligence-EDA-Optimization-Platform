"""R1: re-run the primary experiments and compare with the committed records (§17).

Usage:
  python scripts/reproduce.py [--only e7,e8,e9] [--out-dir reproduction] [--timeout-min 240]

Jobs: e1-e4, e1b, e5, e6, e7, e8, e9 (see ``siliconai.reproduce.JOBS``). The full set takes
3–4 hours on 4 vCPUs; e7, e8 and e9 take under a minute together.

For each job:
- the committed records are set aside;
- the original command runs from the repository root;
- the new records are compared leaf by leaf, then the committed ones are put back.

Results go to ``<out-dir>/summary.json``, together with the environment and the new records. The
exit code is 0 only if every requested job passes.

``--known-differences FILE`` accepts documented alternative values (for example, results that
depend on the CPU's math kernels). CI's cross-machine check uses it; R1 does not.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

import siliconai
from siliconai.reproduce import JOBS, run_job

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("numpy", "scipy", "scikit-learn", "pandas", "pyarrow", "shap", "pyslang")


def cpu_model() -> str | None:
    """The CPU model: floating-point results can depend on it through the kernels below."""
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def math_kernels() -> list[dict]:
    """The BLAS and OpenMP libraries loaded by numpy, scipy and scikit-learn, and the CPU kernel
    each selected (OpenBLAS picks one at load time, for example SkylakeX or Haswell)."""
    try:
        import scipy.linalg  # noqa: F401  (loads scipy's BLAS)
        import sklearn.ensemble  # noqa: F401  (loads the OpenMP runtime)
        from threadpoolctl import threadpool_info
    except ImportError:
        return []
    keys = ("internal_api", "version", "architecture", "num_threads", "prefix")
    return [{k: i.get(k) for k in keys if i.get(k) is not None} for i in threadpool_info()]


def environment() -> dict:
    def version(p: str) -> str | None:
        try:
            return metadata.version(p)
        except metadata.PackageNotFoundError:
            return None

    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False
    ).stdout.strip()
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpus": os.cpu_count(),
        "cpu_model": cpu_model(),
        "math_kernels": math_kernels(),
        "git_head": head or None,
        "siliconai_from": str(Path(siliconai.__file__).resolve().parent),
        "packages": {p: version(p) for p in PACKAGES},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=",".join(j.name for j in JOBS))
    ap.add_argument("--out-dir", type=Path, default=ROOT / "reproduction")
    ap.add_argument("--timeout-min", type=float, default=240)  # per job; E1–E4 took 110 min
    ap.add_argument(
        "--known-differences",
        type=Path,
        help="JSON of documented alternative values (CI's cross-machine check only; not R1)",
    )
    args = ap.parse_args()
    known = {}
    if args.known_differences:
        known = json.loads(args.known_differences.read_text())
        known = {k: v for k, v in known.items() if not k.startswith("_")}
    wanted = args.only.split(",")
    unknown = set(wanted) - {j.name for j in JOBS}
    if unknown:
        sys.exit(f"unknown jobs: {sorted(unknown)}")
    env = environment()
    print(json.dumps(env, indent=1))
    results = []
    for job in (j for j in JOBS if j.name in wanted):
        res = run_job(job, ROOT, args.out_dir, args.timeout_min * 60, known)
        results.append(res)
        summary = {
            r: (
                "pass" if v["passed"] else "FAIL",
                v.get("n_close", 0),
                v.get("n_different", 0),
                v.get("n_structural", 0),
            )
            for r, v in res["records"].items()
        }
        print(f"{job.name}: exit {res['exit_code']} in {res['wall_s']} s; (status, close, "
              f"different, structural) per record: {summary}", flush=True)  # fmt: skip
        for record, v in res["records"].items():
            for kind in ("different", "structural", "known"):
                for leaf in v.get(kind, [])[:10]:
                    print(f"  {record}: {kind}: {leaf}", flush=True)
    out = {
        "protocol": "docs/experiments.md §17 (R1)",
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "environment": env,
        "known_differences": str(args.known_differences) if args.known_differences else None,
        "jobs": results,
        "passed": all(r["passed"] for r in results),
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "summary.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    print("R1", "PASSED" if out["passed"] else "FAILED", "for", ",".join(wanted))
    sys.exit(0 if out["passed"] else 1)


if __name__ == "__main__":
    main()
