"""Copilot tools: deterministic read-only functions over SiliconAI's committed data (Phase 9).

Every tool returns a list of *facts*. Each fact has a stable ``id`` the answer must cite, a
``kind``:
- OBSERVED: read from a recorded run;
- RESULT: a number from a frozen experiment record;
- DECISION: an ADR;
- PREDICTED / RECOMMENDED: decision-engine output;

and a ``source`` (file and key path) that a reader can open. Nothing here calls a tool binary,
the network or a model. All inputs are validated, and unknown names return an error result
instead of raising.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

STAGES = ("synth", "floorplan", "place", "cts", "route", "finish")
METRICS = ("wall_s", "peak_mb")
PLATFORMS = ("asap7", "gf180", "ihp-sg13g2", "nangate45", "sky130hd")
SYNTH_CELLS = "m__1_synth__synth__design__instance__count"
RUN_FIELDS = {
    "synth_cells": SYNTH_CELLS,
    "synth_stdcell_area": "m__1_synth__synth__design__instance__area__stdcell",
    "floorplan_setup_wns": "m__2_1_floorplan__floorplan__timing__setup__ws",
    "finish_setup_wns": "m__6_report__finish__timing__setup__ws",
}
# Curated headline numbers per experiment: (fact key, label, key path in the JSON record).
EXPERIMENTS: dict[str, dict[str, Any]] = {
    "E1b": {
        "record": "experiments/e1b_3f601a94fdbaf60d.json",
        "report": "docs/results_d1_v2.md",
        "question": "Does the residual hybrid beat B1 on route/total runtime for new runs?",
        "facts": [
            ("supported", "H1b supported", "result.H1b_supported"),
            (
                "route.diff",
                "route: hybrid − B1 ΔMAE (ln)",
                "result.targets.y__route__ln_wall.hybrid_minus_b1_mae_new.diff",
            ),
            (
                "route.ci_lo",
                "route ΔMAE CI low",
                "result.targets.y__route__ln_wall.hybrid_minus_b1_mae_new.ci_lo",
            ),
            (
                "route.ci_hi",
                "route ΔMAE CI high",
                "result.targets.y__route__ln_wall.hybrid_minus_b1_mae_new.ci_hi",
            ),
        ],
    },
    "E5": {
        "record": "experiments/e5_3d6cb327b1ed3b5d.json",
        "report": "docs/results_d2.md",
        "question": "Does a template classifier beat keyword rules at diagnosing failed runs?",
        "facts": [
            ("H5a", "H5a supported", "result.H5a_supported"),
            (
                "P1.template_f1",
                "macro-F1 of the template classifier (unseen designs)",
                "result.P1_design_macro_f1_tpl_minus_kw.a",
            ),
            (
                "P1.keyword_f1",
                "macro-F1 of the keyword rules (unseen designs)",
                "result.P1_design_macro_f1_tpl_minus_kw.b",
            ),
            (
                "P1.diff",
                "template − keyword macro-F1",
                "result.P1_design_macro_f1_tpl_minus_kw.diff",
            ),
            (
                "anomaly_auroc",
                "template-novelty AUROC, failed vs clean",
                "result.S3a_anomaly_auroc_failed_vs_clean",
            ),
        ],
    },
    "E6": {
        "record": "experiments/e6_3f601a94fdbaf60d_d3dae5ee31e05ced.json",
        "report": "docs/results_ppa.md",
        "question": "Does a model using all RTL features beat the log-linear size baseline on "
        "area?",
        "facts": [
            ("H6", "H6 verdict", "primary.H6"),
            ("diff", "hybrid − BL ΔMAE on ln(area)", "primary.diff"),
            ("ci_lo", "ΔMAE CI low", "primary.ci_lo"),
            ("ci_hi", "ΔMAE CI high", "primary.ci_hi"),
            (
                "bl.mdape",
                "BL median absolute percentage error on area",
                "targets.t_area.metrics.bl.mdape",
            ),
        ],
    },
    "E7": {
        "record": "experiments/e7_5ea1a470fdf65ac2.json",
        "report": "docs/results_verification.md",
        "question": "Does a learned test ranker beat the coverage+history heuristic on APFD?",
        "facts": [
            ("H7", "H7 verdict", "H7"),
            ("diff", "HGB − CH ΔAPFD", "primary_logo.vs_CH.HGB.apfd.diff"),
            ("ci_lo", "ΔAPFD CI low", "primary_logo.vs_CH.HGB.apfd.ci_lo"),
            ("ci_hi", "ΔAPFD CI high", "primary_logo.vs_CH.HGB.apfd.ci_hi"),
            ("apfd.CH", "mean APFD of the coverage+history heuristic", "primary_logo.mean.CH.apfd"),
            ("apfd.HGB", "mean APFD of the learned ranker (HGB)", "primary_logo.mean.HGB.apfd"),
        ],
    },
    "E8": {
        "record": "experiments/e8_3f601a94fdbaf60d_4f335cdcc476bb58.json",
        "report": "docs/results_timing_risk.md",
        "question": "Can signoff setup violations be predicted before the run / after floorplan?",
        "facts": [
            ("H8a", "H8a verdict (before the run)", "H8a.verdict"),
            ("H8b", "H8b verdict (after floorplan)", "H8b.verdict"),
            ("rule.fn", "floorplan-WNS rule: missed violations", "H8b.rule_confusion.fn"),
            ("rule.fp", "floorplan-WNS rule: false alarms", "H8b.rule_confusion.fp"),
            ("rule.brier", "floorplan-WNS rule Brier score", "H8b.metrics.rule.brier"),
        ],
    },
    "E9": {
        "record": "experiments/e9_3f601a94fdbaf60d_4f335cdcc476bb58.json",
        "report": "docs/results_decision.md",
        "question": "Do calibrated resource requests beat a static per-platform policy?",
        "facts": [
            ("H9", "H9 verdict", "H9"),
            ("diff", "CONF − STATIC_Q90 Δ mean log-regret", "primary.vs_STATIC_Q90.CONF.diff"),
            ("ci_lo", "Δ CI low", "primary.vs_STATIC_Q90.CONF.ci_lo"),
            ("ci_hi", "Δ CI high", "primary.vs_STATIC_Q90.CONF.ci_hi"),
            ("conf.kill_rate", "CONF kill rate", "primary.policies.CONF.kill_rate"),
            ("conf95.kill_rate", "CONF_95 kill rate", "primary.policies.CONF_95.kill_rate"),
        ],
    },
}
_ADR_RE = re.compile(r"^## (ADR-\d{3}) — (.+)$", re.M)
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")


class ToolInputError(ValueError):
    """Invalid tool arguments; returned to the model as an error result."""


@dataclass(frozen=True)
class Fact:
    id: str
    kind: str  # OBSERVED | RESULT | DECISION | PREDICTED | RECOMMENDED
    text: str
    value: float | str | bool | None
    source: str


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 6) if np.isfinite(f) else None


def _get_path(obj: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(obj, dict) or part not in obj:
            raise KeyError(path)
        obj = obj[part]
    return obj


class CopilotData:
    """Loads the committed artefacts lazily. ``root`` is the repository root."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    @cached_property
    def d1_manifest(self) -> dict:
        return json.loads((self.root / "data/d1/d1_v2.manifest.json").read_text())

    @cached_property
    def runs(self) -> pd.DataFrame:
        return pd.read_parquet(self.root / "data/d1" / self.d1_manifest["file"])

    @cached_property
    def adrs(self) -> dict[str, tuple[str, str]]:
        text = (self.root / "DECISIONS.md").read_text()
        heads = list(_ADR_RE.finditer(text))
        out = {}
        for i, m in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            out[m.group(1)] = (m.group(2).strip(), text[m.end() : end].strip())
        return out

    @cached_property
    def advisor(self):
        from siliconai.decision.engine import ResourceAdvisor
        from siliconai.decision.experiment import build_table

        return ResourceAdvisor(build_table(self.runs), self.d1_manifest["content_hash"])


class CopilotTools:
    """The tool implementations. Each public method returns ``{"facts": [...]}`` or raises
    :class:`ToolInputError`."""

    def __init__(self, data: CopilotData) -> None:
        self.data = data

    # ------------------------------------------------------------------ helpers
    def _d1_source(self, key: str) -> str:
        return f"data/d1/{self.data.d1_manifest['file']}#{key}"

    @staticmethod
    def _check_choice(name: str, value: str | None, allowed) -> None:
        if value is not None and value not in allowed:
            raise ToolInputError(f"{name} must be one of {sorted(allowed)} or null, got {value!r}")

    # ------------------------------------------------------------------ tools
    def dataset_overview(self) -> dict:
        df = self.data.runs
        h = self.data.d1_manifest["content_hash"]
        facts = [
            Fact(
                "d1:n_runs",
                "OBSERVED",
                "successful runs in D1 v2",
                len(df),
                self._d1_source("rows"),
            ),
            Fact(
                "d1:n_groups",
                "OBSERVED",
                "design groups in D1 v2",
                int(df["meta__design_group"].nunique()),
                self._d1_source("meta__design_group"),
            ),
            Fact(
                "d1:platforms",
                "OBSERVED",
                "platforms in D1 v2",
                ", ".join(sorted(df["meta__platform"].unique())),
                self._d1_source("meta__platform"),
            ),
            Fact("d1:hash", "OBSERVED", "D1 v2 content hash", h, "data/d1/d1_v2.manifest.json"),
            Fact(
                "d1:design_groups",
                "OBSERVED",
                "design group names",
                ", ".join(sorted(df["meta__design_group"].unique())),
                self._d1_source("meta__design_group"),
            ),
        ]
        return {"facts": [asdict(f) for f in facts]}

    def find_runs(self, design_group: str | None, platform: str | None, limit: int) -> dict:
        df = self.data.runs
        self._check_choice("design_group", design_group, set(df["meta__design_group"]))
        self._check_choice("platform", platform, set(PLATFORMS))
        if not 1 <= limit <= 50:
            raise ToolInputError("limit must be between 1 and 50")
        sel = df
        if design_group:
            sel = sel[sel["meta__design_group"] == design_group]
        if platform:
            sel = sel[sel["meta__platform"] == platform]
        sel = sel.sort_values("meta__run_id").head(limit)
        facts = []
        for r in sel.itertuples(index=False):
            rid = r.meta__run_id
            total = sum(getattr(r, f"t__{s}__wall_s") for s in STAGES)
            facts.append(
                Fact(
                    f"run:{rid}:total_wall_s",
                    "OBSERVED",
                    f"run {rid} ({r.meta__design_group}, {r.meta__platform}): total wall time (s)",
                    _num(total),
                    self._d1_source(f"{rid}/t__*__wall_s"),
                )
            )
        return {"facts": [asdict(f) for f in facts], "matched": int(len(sel))}

    def get_run(self, run_id: str) -> dict:
        if not _SAFE_ID.match(run_id):
            raise ToolInputError("run_id has unexpected characters")
        df = self.data.runs
        row = df[df["meta__run_id"] == run_id]
        if row.empty:
            raise ToolInputError(f"no run {run_id!r} in D1 v2 (use find_runs)")
        r = row.iloc[0]
        facts = [
            Fact(
                f"run:{run_id}:design_group",
                "OBSERVED",
                "design group",
                r["meta__design_group"],
                self._d1_source(f"{run_id}/meta__design_group"),
            ),
            Fact(
                f"run:{run_id}:platform",
                "OBSERVED",
                "platform",
                r["meta__platform"],
                self._d1_source(f"{run_id}/meta__platform"),
            ),
            Fact(
                f"run:{run_id}:origin",
                "OBSERVED",
                "design origin",
                r["meta__origin"],
                self._d1_source(f"{run_id}/meta__origin"),
            ),
        ]
        for s in STAGES:
            for m in METRICS:
                col = f"t__{s}__{m}"
                unit = "s" if m == "wall_s" else "MB"
                label = "wall time" if m == "wall_s" else "peak memory"
                facts.append(
                    Fact(
                        f"run:{run_id}:{s}.{m}",
                        "OBSERVED",
                        f"{s} {label} ({unit})",
                        _num(r[col]),
                        self._d1_source(f"{run_id}/{col}"),
                    )
                )
        for name, col in RUN_FIELDS.items():
            facts.append(
                Fact(
                    f"run:{run_id}:{name}",
                    "OBSERVED",
                    name.replace("_", " "),
                    _num(r[col]),
                    self._d1_source(f"{run_id}/{col}"),
                )
            )
        return {"facts": [asdict(f) for f in facts]}

    def stage_stats(
        self, stage: str, metric: str, platform: str | None, design_group: str | None
    ) -> dict:
        self._check_choice("stage", stage, set(STAGES))
        self._check_choice("metric", metric, set(METRICS))
        df = self.data.runs
        self._check_choice("platform", platform, set(PLATFORMS))
        self._check_choice("design_group", design_group, set(df["meta__design_group"]))
        sel = df
        if platform:
            sel = sel[sel["meta__platform"] == platform]
        if design_group:
            sel = sel[sel["meta__design_group"] == design_group]
        if sel.empty:
            raise ToolInputError("no runs match")
        v = sel[f"t__{stage}__{metric}"].astype(float)
        key = f"stats:{stage}.{metric}:{platform or 'all'}:{design_group or 'all'}"
        unit = "s" if metric == "wall_s" else "MB"
        src = self._d1_source(f"t__{stage}__{metric}")
        where = f"platform={platform or 'all'}, group={design_group or 'all'}"
        scope = f"{stage} {metric} over {len(v)} runs ({where})"
        facts = [
            Fact(f"{key}:n", "OBSERVED", f"number of runs: {scope}", len(v), src),
            Fact(f"{key}:median", "OBSERVED", f"median ({unit}): {scope}", _num(v.median()), src),
            Fact(f"{key}:min", "OBSERVED", f"minimum ({unit}): {scope}", _num(v.min()), src),
            Fact(f"{key}:max", "OBSERVED", f"maximum ({unit}): {scope}", _num(v.max()), src),
        ]
        return {"facts": [asdict(f) for f in facts]}

    def experiment_result(self, experiment: str) -> dict:
        self._check_choice("experiment", experiment, set(EXPERIMENTS))
        spec = EXPERIMENTS[experiment]
        rec = json.loads((self.data.root / spec["record"]).read_text())
        facts = [
            Fact(
                f"exp:{experiment}:question",
                "RESULT",
                "what the experiment asked",
                spec["question"],
                "docs/experiments.md",
            ),
            Fact(
                f"exp:{experiment}:report",
                "RESULT",
                "report with the full results",
                spec["report"],
                spec["report"],
            ),
        ]
        for key, label, path in spec["facts"]:
            v = _get_path(rec, path)
            val = v if isinstance(v, (str, bool)) else _num(v)
            facts.append(
                Fact(f"exp:{experiment}:{key}", "RESULT", label, val, f"{spec['record']}#{path}")
            )
        return {"facts": [asdict(f) for f in facts]}

    def decision_record(self, adr: str) -> dict:
        if adr not in self.data.adrs:
            raise ToolInputError(f"unknown ADR {adr!r}; known: {sorted(self.data.adrs)}")
        title, body = self.data.adrs[adr]
        excerpt = body[:1500]
        return {
            "facts": [
                asdict(
                    Fact(f"adr:{adr}:title", "DECISION", "ADR title", title, f"DECISIONS.md#{adr}")
                ),
                asdict(
                    Fact(
                        f"adr:{adr}:text",
                        "DECISION",
                        "ADR text (excerpt)",
                        excerpt,
                        f"DECISIONS.md#{adr}",
                    )
                ),
            ]
        }

    def recommend_resources(self, platform: str, synth_cells: float) -> dict:
        if not (isinstance(synth_cells, (int, float)) and 1 <= synth_cells <= 1e9):
            raise ToolInputError("synth_cells must be a number between 1 and 1e9")
        if not isinstance(platform, str) or not re.fullmatch(r"[a-z0-9-]{1,32}", platform):
            raise ToolInputError("platform must be a short lowercase name")
        recs = self.data.advisor.recommend(platform, float(synth_cells))
        facts = []
        for r in recs:
            kind = "RECOMMENDED" if r.status == "RECOMMENDED" else "PREDICTED"
            facts.append(
                Fact(
                    f"rec:{r.topic}:value",
                    kind,
                    f"{r.topic} ({r.unit}); status {r.status}: {r.text}",
                    _num(r.value),
                    "src/siliconai/decision/engine.py (E9, ADR-022)",
                )
            )
            facts.append(
                Fact(
                    f"rec:{r.topic}:status",
                    kind,
                    f"{r.topic} status",
                    r.status,
                    "src/siliconai/decision/engine.py",
                )
            )
            if r.interval:
                facts.append(
                    Fact(
                        f"rec:{r.topic}:point",
                        "PREDICTED",
                        f"{r.topic} B1 point prediction ({r.unit})",
                        _num(r.interval[0]),
                        "src/siliconai/decision/engine.py",
                    )
                )
        return {"facts": [asdict(f) for f in facts]}

    def timing_risk(self, floorplan_wns: float, clock_period: float) -> dict:
        from siliconai.decision.engine import timing_after_floorplan

        if not isinstance(clock_period, (int, float)) or clock_period <= 0:
            raise ToolInputError("clock_period must be positive (same unit as floorplan_wns)")
        if not isinstance(floorplan_wns, (int, float)):
            raise ToolInputError("floorplan_wns must be a number")
        r = timing_after_floorplan(float(floorplan_wns), float(clock_period))
        return {
            "facts": [
                asdict(
                    Fact(
                        "rec:timing_risk:value",
                        "PREDICTED",
                        r.text,
                        r.value,
                        "src/siliconai/decision/engine.py (E8, ADR-021)",
                    )
                ),
                asdict(
                    Fact(
                        "rec:timing_risk:record",
                        "RESULT",
                        "rule record on unseen designs",
                        "7 errors in 354 runs (2 false alarms, 5 misses)",
                        "experiments/e8_3f601a94fdbaf60d_4f335cdcc476bb58.json#H8b.rule_confusion",
                    )
                ),
            ]
        }

    def call(self, name: str, args: dict) -> dict:
        """Dispatch a tool call by name with validated keyword arguments."""
        table = {
            "dataset_overview": (self.dataset_overview, []),
            "find_runs": (self.find_runs, ["design_group", "platform", "limit"]),
            "get_run": (self.get_run, ["run_id"]),
            "stage_stats": (self.stage_stats, ["stage", "metric", "platform", "design_group"]),
            "experiment_result": (self.experiment_result, ["experiment"]),
            "decision_record": (self.decision_record, ["adr"]),
            "recommend_resources": (self.recommend_resources, ["platform", "synth_cells"]),
            "timing_risk": (self.timing_risk, ["floorplan_wns", "clock_period"]),
        }
        if name not in table:
            raise ToolInputError(f"unknown tool {name!r}")
        fn, params = table[name]
        if not isinstance(args, dict) or set(args) != set(params):
            raise ToolInputError(f"{name} takes exactly {params}")
        return fn(**args)


def _nullable(t: str, **extra) -> dict:
    return {"type": [t, "null"], **extra}


TOOL_SCHEMAS: list[dict] = [
    {
        "name": "dataset_overview",
        "description": "Size, platforms, design groups and content hash of the D1 v2 run dataset.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "find_runs",
        "description": "List recorded D1 v2 runs (id and total wall time), optionally filtered by "
        "design group and platform. Use null for no filter.",
        "input_schema": {
            "type": "object",
            "properties": {
                "design_group": _nullable("string"),
                "platform": _nullable("string", enum=[*PLATFORMS, None]),
                "limit": {"type": "integer"},
            },
            "required": ["design_group", "platform", "limit"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_run",
        "description": "Per-stage wall time and peak memory, synthesis size and area, and setup "
        "slack of one recorded run.",
        "input_schema": {
            "type": "object",
            "properties": {"run_id": {"type": "string"}},
            "required": ["run_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "stage_stats",
        "description": "Median, min, max and count of a stage's wall time (s) or peak memory (MB) "
        "over recorded runs, optionally filtered by platform and design group (null = all).",
        "input_schema": {
            "type": "object",
            "properties": {
                "stage": {"type": "string", "enum": list(STAGES)},
                "metric": {"type": "string", "enum": list(METRICS)},
                "platform": _nullable("string", enum=[*PLATFORMS, None]),
                "design_group": _nullable("string"),
            },
            "required": ["stage", "metric", "platform", "design_group"],
            "additionalProperties": False,
        },
    },
    {
        "name": "experiment_result",
        "description": "Headline numbers and verdict of a pre-registered experiment "
        "(E1b runtime, E5 log diagnosis, E6 PPA, E7 test ordering, E8 timing risk, E9 scheduling).",
        "input_schema": {
            "type": "object",
            "properties": {"experiment": {"type": "string", "enum": list(EXPERIMENTS)}},
            "required": ["experiment"],
            "additionalProperties": False,
        },
    },
    {
        "name": "decision_record",
        "description": "Title and text of an architecture decision record, e.g. ADR-019.",
        "input_schema": {
            "type": "object",
            "properties": {"adr": {"type": "string"}},
            "required": ["adr"],
            "additionalProperties": False,
        },
    },
    {
        "name": "recommend_resources",
        "description": "Decision-engine memory request (GB) and time limit (h) for the "
        "post-synthesis stages of a new run, given platform and synthesis cell count. May abstain.",
        "input_schema": {
            "type": "object",
            "properties": {"platform": {"type": "string"}, "synth_cells": {"type": "number"}},
            "required": ["platform", "synth_cells"],
            "additionalProperties": False,
        },
    },
    {
        "name": "timing_risk",
        "description": "Signoff setup-violation risk from the floorplan setup WNS and the clock "
        "period (same time unit).",
        "input_schema": {
            "type": "object",
            "properties": {"floorplan_wns": {"type": "number"}, "clock_period": {"type": "number"}},
            "required": ["floorplan_wns", "clock_period"],
            "additionalProperties": False,
        },
    },
]
ANSWER_TOOL: dict = {
    "name": "submit_answer",
    "description": "Submit the final answer as tagged, cited sentences. Call it once, last.",
    "input_schema": {
        "type": "object",
        "properties": {
            "sentences": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "tag": {
                            "type": "string",
                            "enum": [
                                "OBSERVED",
                                "RESULT",
                                "DECISION",
                                "PREDICTED",
                                "RECOMMENDED",
                                "INFERRED",
                                "ABSTAIN",
                            ],
                        },
                        "citations": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["text", "tag", "citations"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["sentences"],
        "additionalProperties": False,
    },
}
