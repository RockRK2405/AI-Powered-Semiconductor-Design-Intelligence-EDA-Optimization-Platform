"""Simulated batch scheduler for resource requests (docs/experiments.md §15).

A run after synthesis has stages s = floorplan, place, cts, route, finish with wall times wₛ (h)
and peak memories pₛ (GB). A request (M, L) is attempted:

- **memory kill** if P = max pₛ > M, at the first stage s* with pₛ* > M, after the earlier
  stages plus half of s*;
- **time kill** if W = Σ wₛ > L, at L.

The earlier kill ends the attempt. Otherwise it ends at W. After a kill, the resource that ran
out is re-requested at 2 × max(previous request, per-platform training maximum), and the run is
retried until it completes. Cost = Σ Mₖ tₖ (GB·h reserved); the oracle requests (P, W).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MAX_ATTEMPTS = 64


@dataclass(frozen=True)
class RunNeeds:
    walls_h: tuple[float, ...]
    peaks_gb: tuple[float, ...]

    @property
    def peak(self) -> float:
        return max(self.peaks_gb)

    @property
    def wall(self) -> float:
        return float(sum(self.walls_h))


@dataclass(frozen=True)
class Outcome:
    cost_gbh: float
    turnaround_h: float
    kills: int
    oracle_gbh: float

    @property
    def log_regret(self) -> float:
        return float(np.log(self.cost_gbh / self.oracle_gbh))


def attempt(run: RunNeeds, mem: float, limit: float) -> tuple[float, str | None]:
    """(occupied hours, kill reason or None) for one attempt."""
    t_mem = np.inf
    if run.peak > mem:
        elapsed = 0.0
        for w, p in zip(run.walls_h, run.peaks_gb, strict=True):
            if p > mem:
                t_mem = elapsed + 0.5 * w
                break
            elapsed += w
    t_time = limit if run.wall > limit else np.inf
    if np.isinf(t_mem) and np.isinf(t_time):
        return run.wall, None
    return (t_mem, "memory") if t_mem <= t_time else (t_time, "time")


def simulate(run: RunNeeds, mem: float, limit: float, mem_max: float, limit_max: float) -> Outcome:
    if mem <= 0 or limit <= 0:
        raise ValueError("requests must be positive")
    cost = turnaround = 0.0
    for kills in range(MAX_ATTEMPTS):
        t, reason = attempt(run, mem, limit)
        cost += mem * t
        turnaround += t
        if reason is None:
            return Outcome(cost, turnaround, kills, run.peak * run.wall)
        if reason == "memory":
            mem = 2.0 * max(mem, mem_max)
        else:
            limit = 2.0 * max(limit, limit_max)
    raise RuntimeError("run did not complete within the attempt limit")
