"""L1: first-run overhead in runtime labels (P11-09; protocol in docs/experiments.md §18).

Each L1 block runs ``gcd`` on one platform three times:
- COLD: after the page cache was dropped;
- WARM: immediately afterwards;
- WARMED: after another drop and the W1 warm-up (:mod:`siliconai.eda.warmup`).

T is the sum of a run's step wall times in the label stages (synth to finish), the input of
``y__total__ln_wall``. The criteria below are the pre-registered ones. Do not tune them.
"""

from __future__ import annotations

import math
import re
import statistics
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from siliconai.eda.orfs_parse import stage_of

LABEL_STAGES = ("synth", "floorplan", "place", "cts", "route", "finish")
CONDITIONS = ("COLD", "WARM", "WARMED")

L1A_MIN_MEDIAN_LN = 0.05  # median ln(T_COLD / T_WARM)
L1A_MIN_POSITIVE_SHARE = 0.9  # 9 of 10 blocks
L1B_MAX_MEDIAN_LN = 0.03  # median ln(T_WARMED / T_WARM)
L1B_MAX_BLOCK_LN = 0.10  # every block

# D1 slow-start flag (exploratory; fixed in docs/experiments.md §18 after L1's results and before
# any sensitivity analysis). write_binary_libs is outside every label and takes <= 0.16 s in L1
# when it converts nothing; converting costs up to about 0.4 s per liberty file.
SLOW_START_BASE_S = 1.0
SLOW_START_PER_LIBRARY_S = 0.5

# L2 (docs/experiments.md §19): steps whose tool W1p warms, and steps whose tool it does not.
L2_WARMED_STEPS = ("write_binary_libs", "1_2_yosys")  # OpenROAD, Yosys
L2_UNWARMED_STEPS = ("6_1_merge", "4_rsz_lec")  # Python with KLayout, kepler-formal
L2A_MIN_UNWARMED_EXTRA_S = 1.5
L2B_MAX_WARMED_EXTRA_S = 0.5

# L4 (docs/experiments.md §21): a slow-start flag from idle time (wall - CPU) in the label steps.
L4_MIN_IDLE_S = 0.5
L4_MIN_LABEL_INFLATION = 0.05  # r = ln(T / (T - I))
L4_SENSITIVITY_G = 0.10  # FIRST runs at least this inflated must be flagged
L4_SPECIFICITY_G = 0.02  # FIRST runs less inflated than this must not be

_BINARY_LIBS_RE = re.compile(r"Binary liberty files: (\d+) written, (\d+) already cached")


def flow_time(steps: Iterable[Mapping[str, Any]]) -> float:
    """T: the summed wall time of the steps in the label stages (``stage_of`` the step name)."""
    return sum(
        s["wall_s"]
        for s in steps
        if s.get("wall_s") is not None and stage_of(s["step"]) in LABEL_STAGES
    )


def binary_libs_written(log_text: str) -> int | None:
    """How many liberty files ``write_binary_libs`` converted (None if the log has no summary)."""
    m = _BINARY_LIBS_RE.search(log_text)
    return int(m.group(1)) if m else None


def slow_start(write_binary_libs_s: float | None, converted: int | None) -> bool:
    """True if a run's ``write_binary_libs`` step was slow for the libraries it converted."""
    if write_binary_libs_s is None:
        return False
    limit = SLOW_START_BASE_S + SLOW_START_PER_LIBRARY_S * (converted or 0)
    return write_binary_libs_s > limit


def evaluate_l2(
    first: Mapping[str, float | None],
    second: Mapping[str, float | None],
    warmed: tuple[str, ...] = L2_WARMED_STEPS,
    unwarmed: tuple[str, ...] = L2_UNWARMED_STEPS,
) -> dict:
    """Apply the §19 criteria to the FIRST and SECOND runs' step wall times (step -> seconds).

    L2a uses only the unwarmed steps. L2b uses only the warmed steps, and is interpreted only if
    L2a passes. A criterion whose steps are missing from the runs cannot be evaluated.
    """
    extra = {
        s: round(first[s] - second[s], 3)
        for s in first
        if s in second and first[s] is not None and second[s] is not None
    }
    miss_u = [s for s in unwarmed if s not in extra]
    miss_w = [s for s in warmed if s not in extra]
    unwarmed_extra = sum(extra.get(s, 0.0) for s in unwarmed)
    warmed_extra = sum(extra.get(s, 0.0) for s in warmed)
    l2a = not miss_u and unwarmed_extra >= L2A_MIN_UNWARMED_EXTRA_S
    return {
        "L2a": {
            "steps": list(unwarmed),
            "missing_steps": miss_u,
            "unwarmed_extra_s": round(unwarmed_extra, 3),
            "supported": l2a,
        },
        "L2b": {
            "steps": list(warmed),
            "missing_steps": miss_w,
            "evaluable": not miss_w,
            "warmed_extra_s": None if miss_w else round(warmed_extra, 3),
            "interpreted": l2a,
            "supported": l2a and not miss_w and warmed_extra <= L2B_MAX_WARMED_EXTRA_S,
        },
        "extra_s": dict(sorted(extra.items(), key=lambda kv: -kv[1])),
    }


def label_idle(steps: Mapping[str, Mapping[str, Any]]) -> dict:
    """T, I and r (§21) of one run, from its steps (step -> {wall_s, cpu_user_s, cpu_sys_s})."""
    t = idle = 0.0
    for step, s in steps.items():
        if stage_of(step) not in LABEL_STAGES or s.get("wall_s") is None:
            continue
        t += s["wall_s"]
        if s.get("cpu_user_s") is not None:
            idle += max(0.0, s["wall_s"] - s["cpu_user_s"] - (s.get("cpu_sys_s") or 0.0))
    r = math.log(t / (t - idle)) if t > idle else math.inf
    return {"T": round(t, 3), "I": round(idle, 3), "r": round(r, 4)}


def idle_flag(m: Mapping[str, float]) -> bool:
    """The §21 slow-start flag: I >= 0.5 s and r >= 0.05."""
    return m["I"] >= L4_MIN_IDLE_S and m["r"] >= L4_MIN_LABEL_INFLATION


# Dataset columns (P11-14). They are derived from the labels' own steps, so they are meta__
# columns: never features (siliconai.data.dataset.column_stage).
LABEL_QUALITY_COLUMNS = ("meta__label_idle_s", "meta__label_inflation", "meta__slow_start")


def label_quality_columns(steps: Mapping[str, Mapping[str, Any]]) -> dict:
    """The §21 idle time, its estimated label inflation r (NaN without label time) and flag."""
    m = label_idle(steps)
    r = m["r"] if math.isfinite(m["r"]) else math.nan
    return dict(zip(LABEL_QUALITY_COLUMNS, (m["I"], r, idle_flag(m)), strict=True))


def evaluate_l4(pairs: list[dict]) -> dict:
    """§21 criteria. Each pair is {"name", "first": steps, "second": steps}."""
    rows = []
    for p in pairs:
        f, s = label_idle(p["first"]), label_idle(p["second"])
        g = math.log(f["T"] / s["T"])
        rows.append({"name": p["name"], "g": round(g, 4), "first": {**f, "flag": idle_flag(f)},
                     "second": {**s, "flag": idle_flag(s)}})  # fmt: skip
    v1 = all(r["first"]["flag"] for r in rows if r["g"] >= L4_SENSITIVITY_G)
    v2 = not any(r["second"]["flag"] for r in rows) and not any(
        r["first"]["flag"] for r in rows if r["g"] < L4_SPECIFICITY_G
    )
    grey = [r["name"] for r in rows if L4_SPECIFICITY_G <= r["g"] < L4_SENSITIVITY_G]
    return {"V1_sensitivity": v1, "V2_specificity": v2, "passed": bool(rows) and v1 and v2,
            "grey_zone": grey, "pairs": rows}  # fmt: skip


def _median(xs: list[float]) -> float | None:
    return statistics.median(xs) if xs else None


def evaluate_l1(blocks: list[dict]) -> dict:
    """Apply the §18 criteria.

    Each block is ``{"platform", "replicate", "runs": {condition: run}}``, where a run has
    ``status``, ``T``, ``binary_libs_written`` and ``steps`` (step -> {wall_s, peak_rss_mb}).
    A block is used only if all three runs succeeded and none converted a liberty file.
    """
    used, excluded = [], []
    for b in blocks:
        runs = b["runs"]
        problems = [
            f"{c}: {r.get('status')}, {r.get('binary_libs_written')} libraries converted"
            for c, r in ((c, runs.get(c) or {}) for c in CONDITIONS)
            if r.get("status") != "success" or r.get("binary_libs_written") != 0 or not r.get("T")
        ]
        (excluded if problems else used).append({**b, "problems": problems})

    ln_cold = [math.log(b["runs"]["COLD"]["T"] / b["runs"]["WARM"]["T"]) for b in used]
    ln_warmed = [math.log(b["runs"]["WARMED"]["T"] / b["runs"]["WARM"]["T"]) for b in used]
    med_cold, med_warmed = _median(ln_cold), _median(ln_warmed)
    positive = sum(x > 0 for x in ln_cold)
    l1a = (
        bool(used)
        and med_cold >= L1A_MIN_MEDIAN_LN
        and positive >= math.ceil(L1A_MIN_POSITIVE_SHARE * len(used))
    )
    l1b = bool(used) and med_warmed <= L1B_MAX_MEDIAN_LN and max(ln_warmed) <= L1B_MAX_BLOCK_LN
    return {
        "n_blocks": len(blocks),
        "n_used": len(used),
        "excluded": [
            {"platform": b["platform"], "replicate": b["replicate"], "problems": b["problems"]}
            for b in excluded
        ],
        "L1a": {
            "median_ln_cold_over_warm": med_cold,
            "positive_blocks": positive,
            "supported": l1a,
        },
        "L1b": {
            "median_ln_warmed_over_warm": med_warmed,
            "max_ln_warmed_over_warm": max(ln_warmed) if ln_warmed else None,
            "interpreted": l1a,
            "supported": l1a and l1b,
        },
        "per_block": [
            {
                "platform": b["platform"],
                "replicate": b["replicate"],
                **{f"T_{c}": round(b["runs"][c]["T"], 2) for c in CONDITIONS},
                "ln_cold_over_warm": round(x, 4),
                "ln_warmed_over_warm": round(y, 4),
            }
            for b, x, y in zip(used, ln_cold, ln_warmed, strict=True)
        ],
    }


def step_overheads(blocks: list[dict], condition: str = "COLD") -> list[dict]:
    """Descriptive: per step, the median extra seconds and median ln ratio vs WARM."""
    extra: dict[str, list[float]] = defaultdict(list)
    ratio: dict[str, list[float]] = defaultdict(list)
    for b in blocks:
        a, w = b["runs"].get(condition, {}), b["runs"].get("WARM", {})
        for step, s in (a.get("steps") or {}).items():
            ws = (w.get("steps") or {}).get(step)
            if not ws or s.get("wall_s") is None or ws.get("wall_s") is None:
                continue
            extra[step].append(s["wall_s"] - ws["wall_s"])
            if s["wall_s"] > 0 and ws["wall_s"] > 0:
                ratio[step].append(math.log(s["wall_s"] / ws["wall_s"]))
    rows = [
        {
            "step": step,
            "stage": stage_of(step),
            "n": len(xs),
            "median_extra_s": round(statistics.median(xs), 3),
            "median_ln_ratio": round(statistics.median(ratio[step]), 4) if ratio[step] else None,
        }
        for step, xs in extra.items()
    ]
    return sorted(rows, key=lambda r: -r["median_extra_s"])
