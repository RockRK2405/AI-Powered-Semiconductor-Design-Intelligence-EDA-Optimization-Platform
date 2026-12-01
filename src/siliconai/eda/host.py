"""Host fingerprint recorded with every run.

Runtime labels are only comparable on the same hardware, so every run stores the machine
characteristics it ran on. Deliberately excludes hostname, user names and IP addresses.

``boot_id`` is the kernel's random identifier for the current boot (P11-09): the first runs
after a reboot can be slower because the tools are not yet in the page cache, and the boot id
lets later analyses find them.
"""

from __future__ import annotations

import os
import platform
from pathlib import Path


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def _mem_total_gb() -> float:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return round(int(line.split()[1]) / 1024 / 1024, 1)
    except (OSError, ValueError, IndexError):
        pass
    return 0.0


def _boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()[:64] or "unknown"
    except OSError:
        return "unknown"


def host_fingerprint() -> dict[str, str | int | float]:
    return {
        "cpu_model": _cpu_model(),
        "logical_cpus": os.cpu_count() or 0,
        "mem_total_gb": _mem_total_gb(),
        "kernel": platform.release(),
        "machine": platform.machine(),
        "boot_id": _boot_id(),
    }
