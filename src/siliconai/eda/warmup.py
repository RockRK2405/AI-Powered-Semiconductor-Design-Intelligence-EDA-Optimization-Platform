"""Page-cache warm-up before timed ORFS runs (P11-09; docs/experiments.md §18, "W1").

The first ORFS run after a reboot, or after a long pause, can spend several extra seconds
reading the image's tools and platform files from disk. That time ends up in the runtime
labels. The warm-up reads those files once, in a throwaway container from the same image, so
that the timed runs start with them in the page cache. No flow step runs.

What is read (W1, fixed by the L1 protocol):
- ``tools/install`` (OpenROAD, Yosys, kepler-formal);
- ``/opt/orfs-python`` (the Python environment that runs KLayout for ``6_1_merge``);
- the Python standard library, and the shared libraries that ``openroad``, ``yosys``,
  ``kepler-formal`` and ``python3`` link against;
- ``flow/scripts``, ``flow/util`` and ``flow/platforms/<platform>``.

W1p (L2, docs/experiments.md §19) reads only OpenROAD's and Yosys's installations, their linked
libraries, ``flow/scripts``, ``flow/util`` and the platform: mode ``openroad_yosys``. The reading
code runs in Python, so W1p also reads the interpreter and the few standard modules it imports.

The command has no shell: the reading code is a constant passed to ``python3 -c``, and the
platform name and mode are validated before they become arguments. The container has no network.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from siliconai.eda.orfs import ORFS_PATH, ORFS_ROOT
from siliconai.eda.runner import run_tool

PLATFORM_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
MODES = ("full", "openroad_yosys")  # W1 and W1p
DROP_CACHES = Path("/proc/sys/vm/drop_caches")

# Runs inside the ORFS container as `python3 -c WARMUP_CODE <orfs root> <platform> [<mode>]`.
WARMUP_CODE = """\
import json, os, subprocess, sys, sysconfig, time
root, plat = sys.argv[1], sys.argv[2]
mode = sys.argv[3] if len(sys.argv) > 3 else "full"
t0 = time.monotonic()
tools = root + "/tools/install"
flow = [root + "/flow/scripts", root + "/flow/util", root + "/flow/platforms/" + plat]
if mode == "full":
    bins = [tools + "/OpenROAD/bin/openroad", tools + "/yosys/bin/yosys",
            tools + "/kepler-formal/bin/kepler-formal", sys.executable]
    dirs = [tools, "/opt/orfs-python", sysconfig.get_paths()["stdlib"]] + flow
else:
    bins = [tools + "/OpenROAD/bin/openroad", tools + "/yosys/bin/yosys"]
    dirs = [tools + "/OpenROAD", tools + "/yosys"] + flow
files = set()
for b in bins:
    out = subprocess.run(["ldd", b], capture_output=True, text=True).stdout
    for line in out.splitlines():
        right = line.split("=>")[-1].strip()
        if right.startswith("/"):
            files.add(os.path.realpath(right.split()[0]))
for d in dirs:
    for base, _, names in os.walk(d):
        for n in names:
            files.add(os.path.realpath(os.path.join(base, n)))
n = size = 0
for p in sorted(files):
    if not os.path.isfile(p):
        continue
    try:
        with open(p, "rb") as f:
            while chunk := f.read(1 << 20):
                size += len(chunk)
        n += 1
    except OSError:
        pass
print("SILICONAI_WARMUP " + json.dumps({"files": n, "bytes": size, "mode": mode,
      "read_s": round(time.monotonic() - t0, 2)}))
"""


@dataclass(frozen=True)
class WarmupResult:
    platform: str
    ok: bool
    wall_s: float  # including container start-up
    files: int | None = None
    bytes: int | None = None
    read_s: float | None = None  # inside the container


def warmup_argv(image: str, platform: str, mode: str = "full") -> list[str]:
    if not PLATFORM_RE.fullmatch(platform):
        raise ValueError(f"invalid platform name: {platform!r}")
    if mode not in MODES:
        raise ValueError(f"invalid warm-up mode: {mode!r}")
    return [
        "docker",
        "run",
        "--rm",
        "--init",
        "--network",
        "none",
        "-e",
        f"PATH={ORFS_PATH}",
        image,
        "python3",
        "-c",
        WARMUP_CODE,
        ORFS_ROOT,
        platform,
        mode,
    ]


def parse_warmup_log(text: str) -> dict | None:
    for line in reversed(text.splitlines()):
        if line.startswith("SILICONAI_WARMUP "):
            try:
                return json.loads(line.split(" ", 1)[1])
            except json.JSONDecodeError:
                return None
    return None


def run_warmup(
    image: str, platform: str, *, log_dir: Path, timeout_s: int = 900, mode: str = "full"
) -> WarmupResult:
    """Read the tool and platform files of ``image`` into the page cache (W1, or W1p)."""
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    res = run_tool(
        warmup_argv(image, platform, mode),
        cwd=log_dir,
        log_path=log_dir / f"warmup_{platform}_{mode}.log",
        timeout_s=timeout_s,
        measure=False,
    )
    info = parse_warmup_log(res.log_path.read_text(errors="replace")) if res.ok else None
    return WarmupResult(
        platform=platform,
        ok=res.ok and info is not None,
        wall_s=round(res.wall_s, 2),
        files=info.get("files") if info else None,
        bytes=info.get("bytes") if info else None,
        read_s=info.get("read_s") if info else None,
    )


def drop_page_cache(path: Path = DROP_CACHES) -> None:
    """Empty the kernel's page cache (needs root). Used only by the L1 experiment."""
    os.sync()
    Path(path).write_text("3\n")
