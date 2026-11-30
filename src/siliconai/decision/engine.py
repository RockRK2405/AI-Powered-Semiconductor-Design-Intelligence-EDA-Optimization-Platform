"""Decision engine: evidence-tagged recommendations from the parts that held up (Phase 8).

Every recommendation says what it is and why it should be trusted:

- ``status``: OBSERVED (read from a run), PREDICTED (model output with an interval),
  RECOMMENDED (an action derived from a prediction), or ABSTAIN (insufficient evidence; a safe
  fallback is given instead).
- ``evidence``: the model or rule, the frozen dataset it was fitted on, and the experiment
  record that measured its error on unseen designs. The ADR is named too.

Only components that survived their pre-registered tests are used:

| Topic | Method | Validated by |
|---|---|---|
| memory request, time limit | B1 + one-sided group-OOF conformal bound | E9 (H9 supported), E3 |
| timing risk after floorplan | rule "floorplan WNS < 0" | E8 (7/354 errors; ADR-021) |
| area estimate | BL: ln area ~ ln g_cells + platform | E6 (median error ≈ 25%; ADR-019) |
| failed-run diagnosis | keyword rules, then template novelty | E5 + P3-15 (ADR-016/017) |
| regression test order | failure history (coverage first when available) | E7 (ADR-020) |

Nothing here runs a tool or reads untrusted input itself; callers pass in values.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from siliconai.decision.policies import conformal_upper, static_quantile
from siliconai.runtime_intelligence.models import SYNTH_CELLS

PLATFORMS = ("asap7", "gf180", "ihp-sg13g2", "nangate45", "sky130hd")
SIZE_MARGIN = 2.0  # abstain when the size is outside [min / 2, max * 2] of the platform's training
TIMING_RECORD = "E8: floorplan-WNS rule wrong on 7 of 354 runs (2 false alarms, 5 misses)"


@dataclass(frozen=True)
class Evidence:
    kind: str  # "model" | "rule" | "dataset" | "experiment" | "decision" | "log"
    ref: str
    detail: str = ""


@dataclass(frozen=True)
class Recommendation:
    topic: str
    status: str  # OBSERVED | PREDICTED | RECOMMENDED | ABSTAIN
    text: str
    value: float | str | None = None
    unit: str | None = None
    interval: tuple[float, float] | None = None
    evidence: tuple[Evidence, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        return {
            "topic": self.topic,
            "status": self.status,
            "text": self.text,
            "value": self.value,
            "unit": self.unit,
            "interval": list(self.interval) if self.interval else None,
            "evidence": [e.__dict__ for e in self.evidence],
        }


class ResourceAdvisor:
    """Memory and time-limit requests for the post-synthesis stages of a new run.

    Fitted on the E9 table (one row per D1 run). ``alpha`` is per resource. The default 0.05 aims
    at about 90% joint completion; in E9, CONF_95 killed 7.9% of runs and had the lowest total
    GB·h, against 16.1% kills at 0.10. That choice comes from E9's secondary results.
    """

    def __init__(
        self,
        table: pd.DataFrame,
        dataset_hash: str,
        alpha: float = 0.05,
        size_label: str = "synthesis cells",
        dataset_label: str | None = None,
    ) -> None:
        """``size_label`` names the size input in texts: "synthesis cells" after synthesis, or
        "generic cells" before any run, when the table's size column holds D3's ``g_cells``
        (the inputs of E9's CONF_PRE). ``dataset_label`` names the training data in the
        evidence; by default it is "D1 v2 <dataset_hash>"."""
        self.size_label = size_label
        self.dataset_label = dataset_label or f"D1 v2 {dataset_hash}"
        self.table = table.reset_index(drop=True)
        self.dataset_hash = dataset_hash
        self.alpha = alpha
        self.feats = [SYNTH_CELLS] + [f"plat__{p}" for p in PLATFORMS]
        self.size_range = self.table.groupby("platform")[SYNTH_CELLS].agg(["min", "max"])

    def _row(self, platform: str, synth_cells: float) -> pd.DataFrame:
        row = {SYNTH_CELLS: float(synth_cells), "platform": platform, "group": "_new"}
        row.update({f"plat__{p}": float(platform == p) for p in PLATFORMS})
        return pd.DataFrame([row])

    def support_reason(self, platform: str, synth_cells: float) -> str | None:
        """Why a design is outside the training support, or None if it is inside."""
        if platform not in self.size_range.index:
            return f"platform {platform!r} has no training runs"
        lo, hi = self.size_range.loc[platform]
        if not lo / SIZE_MARGIN <= synth_cells <= hi * SIZE_MARGIN:
            return (
                f"{synth_cells:.0f} {self.size_label} is outside the {platform} training range "
                f"({lo:.0f}-{hi:.0f}, x{SIZE_MARGIN:g} margin)"
            )
        return None

    def recommend(self, platform: str, synth_cells: float) -> list[Recommendation]:
        test = self._row(platform, synth_cells)
        common = (
            Evidence("dataset", self.dataset_label, f"{len(self.table)} runs"),
            Evidence("experiment", "E9", "docs/results_decision.md"),
        )
        reason = self.support_reason(platform, synth_cells)
        out = []
        for topic, col, unit in (
            ("memory_request", "ln_peak_gb", "GB"),
            ("time_limit", "ln_wall_h", "h"),
        ):
            if reason is not None:
                fallback = float(np.exp(static_quantile(self.table, test, col, 1.0))[0])
                out.append(
                    Recommendation(
                        topic,
                        "ABSTAIN",
                        f"Insufficient evidence ({reason}). Request the training maximum "
                        f"{fallback:.3g} {unit} instead.",
                        fallback,
                        unit,
                        None,
                        (Evidence("rule", "fallback: per-platform training maximum"), *common),
                    )
                )
                continue
            up, q = conformal_upper(self.table, test, col, self.feats, self.alpha)
            value = float(np.exp(up[0]))
            point = float(np.exp(up[0] - q))
            out.append(
                Recommendation(
                    topic,
                    "RECOMMENDED",
                    f"Request {value:.3g} {unit} (B1 point {point:.3g} {unit}; one-sided "
                    f"{100 * (1 - self.alpha):.0f}% upper bound for unseen designs).",
                    value,
                    unit,
                    (point, value),
                    (
                        Evidence("model", f"B1: ln y ~ ln({self.size_label}) + platform"),
                        Evidence(
                            "model", "one-sided group-out-of-fold conformal", f"alpha={self.alpha}"
                        ),
                        *common,
                    ),
                )
            )
        return out


def timing_after_floorplan(floorplan_wns: float, period: float) -> Recommendation:
    """ADR-021: the sign of floorplan WNS predicts a signoff setup violation."""
    margin = floorplan_wns / period
    ev = (
        Evidence("rule", "floorplan WNS < 0 -> signoff setup violation"),
        Evidence("experiment", "E8", TIMING_RECORD),
        Evidence("decision", "ADR-021"),
    )
    if floorplan_wns < 0:
        return Recommendation(
            "timing_risk",
            "RECOMMENDED",
            f"Floorplan slack is negative ({margin:+.1%} of the clock period). Expect a "
            "signoff setup violation; consider relaxing the clock or fixing the critical path "
            "before spending the remaining stages.",
            "violation_expected",
            None,
            None,
            ev,
        )
    return Recommendation(
        "timing_risk",
        "PREDICTED",
        f"Floorplan slack is non-negative ({margin:+.1%} of the clock period); a signoff "
        "violation is not expected.",
        "no_violation_expected",
        None,
        None,
        ev,
    )


def area_estimate(
    bl_model,
    platform: str,
    g_cells: float,
    dataset_hash: str,
    outside: str | None = None,
    dataset_label: str | None = None,
) -> Recommendation:
    """ADR-019: BL on the generic cell count, reported with its measured error.

    ``outside`` is the reason the design is outside the training support (from
    :meth:`ResourceAdvisor.support_reason`). Then the estimate abstains and gives no number:
    unlike a resource request, there is no safe fallback value for area.
    """
    common = (
        Evidence("model", "BL: ln area ~ ln g_cells + platform"),
        Evidence("dataset", dataset_label or f"D1 v2 x D3 {dataset_hash}"),
        Evidence("experiment", "E6", "docs/results_ppa.md"),
        Evidence("decision", "ADR-019"),
    )
    if outside is not None:
        return Recommendation(
            "area_estimate",
            "ABSTAIN",
            f"Insufficient evidence ({outside}). No area estimate: the model would extrapolate.",
            None,
            "um^2",
            None,
            (Evidence("rule", "abstain outside the training support"), *common),
        )
    row = pd.DataFrame(
        [{"g_cells": float(g_cells), **{f"plat__{p}": float(platform == p) for p in PLATFORMS}}]
    )
    area = float(np.exp(bl_model.predict(row)[0]))
    return Recommendation(
        "area_estimate",
        "PREDICTED",
        f"Post-synthesis standard-cell area about {area:.4g} (platform units); median error "
        "about 25% on unseen designs, larger for memory-heavy designs.",
        area,
        "um^2",
        None,
        common,
    )


def diagnosis(triage, lines: Sequence) -> Recommendation:
    """Rules first, then template novelty (P3-10). ``triage`` is a fitted ``Triage``."""
    d = triage.diagnose(lines)
    evidence = [Evidence("log", f"{ln.source}:{ln.no}", ln.text[:200]) for ln in d.evidence]
    status = "OBSERVED" if d.method == "rule" else "PREDICTED"
    return Recommendation(
        "failure_diagnosis",
        status,
        {
            "rule": f"Matched the '{d.verdict}' rule.",
            "novelty": f"No rule matched; verdict '{d.verdict}' (novelty {d.novelty:.3f} vs "
            f"threshold {d.threshold:.3f}).",
        }[d.method],
        d.verdict,
        None,
        None,
        (*evidence, Evidence("experiment", "E5 / P3-15", "docs/results_d2.md")),
    )


def test_order(tests: Sequence[str], fail_history: dict[str, list[int]]) -> Recommendation:
    """ADR-020: failure history first (ties broken by name)."""
    rate = {
        t: (float(np.mean(fail_history.get(t, []))) if fail_history.get(t) else 0.0) for t in tests
    }
    ordered = sorted(tests, key=lambda t: (-rate[t], t))
    return Recommendation(
        "test_order",
        "RECOMMENDED",
        "Run tests in descending historical failure rate.",
        ", ".join(ordered),
        None,
        None,
        (
            Evidence("rule", "history ordering (H)"),
            Evidence("experiment", "E7", "docs/results_verification.md"),
            Evidence("decision", "ADR-020"),
        ),
    )
