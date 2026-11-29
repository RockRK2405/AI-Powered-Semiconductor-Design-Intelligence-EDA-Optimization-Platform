"""Build the copilot gold question set (E10) from committed data, deterministically.

The questions are written here as templates. Their expected answers are computed from the same
committed artefacts the tools read (D1 v2, experiment records, ADRs, the decision engine), so the
key is reproducible and is not anyone's recollection. Written before any model run; see
docs/experiments.md §16.

Usage: python scripts/build_copilot_gold.py [--out data/copilot/gold_questions.json]
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from siliconai.copilot.tools import CopilotData, CopilotTools


def _fact(out: dict, fid: str):
    return next(f for f in out["facts"] if f["id"] == fid)["value"]


def build(root: Path) -> list[dict]:
    tools = CopilotTools(CopilotData(root))
    runs = tools.data.runs.sort_values("meta__run_id")
    rng = random.Random(0)  # noqa: S311 (question sampling, not crypto)
    qs: list[dict] = []

    def add(category: str, question: str, **expect) -> None:
        qs.append(
            {"id": f"Q{len(qs) + 1:02d}", "category": category, "question": question, **expect}
        )

    # A. run lookups (8)
    picks = rng.sample(list(runs["meta__run_id"]), 8)
    for i, rid in enumerate(picks):
        stage, metric = [
            ("route", "wall_s"),
            ("place", "peak_mb"),
            ("cts", "wall_s"),
            ("finish", "peak_mb"),
        ][i % 4]
        out = tools.get_run(rid)
        fid = f"run:{rid}:{stage}.{metric}"
        what = "wall time in seconds" if metric == "wall_s" else "peak memory in MB"
        add(
            "run_lookup",
            f"What was the {stage} {what} of run {rid}?",
            expect_numbers=[_fact(out, fid)],
            expect_citations=[fid],
        )
    # B. aggregates (6)
    for stage, metric, plat in [
        ("route", "wall_s", "asap7"),
        ("place", "wall_s", "sky130hd"),
        ("finish", "peak_mb", "nangate45"),
        ("cts", "wall_s", None),
        ("route", "peak_mb", "gf180"),
        ("synth", "wall_s", "ihp-sg13g2"),
    ]:
        out = tools.stage_stats(stage, metric, plat, None)
        key = f"stats:{stage}.{metric}:{plat or 'all'}:all"
        what = "wall time (s)" if metric == "wall_s" else "peak memory (MB)"
        scope = f"on {plat}" if plat else "across all platforms"
        add(
            "aggregate",
            f"What is the median {stage} {what} {scope} in D1 v2, and over how many runs?",
            expect_numbers=[_fact(out, f"{key}:median"), _fact(out, f"{key}:n")],
            expect_citations=[f"{key}:median"],
        )
    # C. experiment results (10)
    exp = {e: tools.experiment_result(e) for e in ("E1b", "E5", "E6", "E7", "E8", "E9")}
    add(
        "experiment",
        "Did the residual hybrid beat B1 on route runtime in E1b? Give the ΔMAE and its CI.",
        expect_numbers=[
            _fact(exp["E1b"], "exp:E1b:route.diff"),
            _fact(exp["E1b"], "exp:E1b:route.ci_lo"),
            _fact(exp["E1b"], "exp:E1b:route.ci_hi"),
        ],
        expect_citations=["exp:E1b:supported"],
    )
    add(
        "experiment",
        "In E5, what macro-F1 did the keyword rules and the template classifier reach on unseen "
        "designs?",
        expect_numbers=[
            _fact(exp["E5"], "exp:E5:P1.keyword_f1"),
            _fact(exp["E5"], "exp:E5:P1.template_f1"),
        ],
    )
    add(
        "experiment",
        "How well did template novelty separate failed from clean runs in E5?",
        expect_numbers=[_fact(exp["E5"], "exp:E5:anomaly_auroc")],
    )
    add(
        "experiment",
        "Was H6 supported? What was the area ΔMAE and its 95% CI?",
        expect_numbers=[
            _fact(exp["E6"], "exp:E6:diff"),
            _fact(exp["E6"], "exp:E6:ci_lo"),
            _fact(exp["E6"], "exp:E6:ci_hi"),
        ],
        expect_strings=["not supported"],
    )
    add(
        "experiment",
        "What is the median error of the baseline area estimate on unseen designs?",
        expect_numbers=[_fact(exp["E6"], "exp:E6:bl.mdape")],
    )
    add(
        "experiment",
        "Did the learned test ranker beat the coverage+history heuristic in E7?",
        expect_numbers=[_fact(exp["E7"], "exp:E7:diff")],
        expect_strings=["not supported"],
    )
    add(
        "experiment",
        "What mean APFD did the coverage+history heuristic and the learned ranker reach in E7?",
        expect_numbers=[_fact(exp["E7"], "exp:E7:apfd.CH"), _fact(exp["E7"], "exp:E7:apfd.HGB")],
    )
    add(
        "experiment",
        "How many runs did the floorplan-slack rule get wrong in E8, and how?",
        expect_numbers=[_fact(exp["E8"], "exp:E8:rule.fn"), _fact(exp["E8"], "exp:E8:rule.fp")],
    )
    add(
        "experiment",
        "Was H9 supported, and by how much did calibrated requests beat the static policy?",
        expect_numbers=[_fact(exp["E9"], "exp:E9:diff")],
        expect_strings=["supported"],
    )
    add(
        "experiment",
        "What kill rates did the CONF and CONF_95 policies have in E9?",
        expect_numbers=[
            _fact(exp["E9"], "exp:E9:conf.kill_rate"),
            _fact(exp["E9"], "exp:E9:conf95.kill_rate"),
        ],
    )
    # D. decisions (5)
    for adr, q, s in [
        (
            "ADR-019",
            "How does SiliconAI estimate post-synthesis area, and why not a learned model?",
            "log-linear",
        ),
        ("ADR-020", "How does SiliconAI order regression tests?", "history"),
        (
            "ADR-021",
            "When does SiliconAI warn about signoff timing, and on what basis?",
            "floorplan",
        ),
        (
            "ADR-022",
            "What default confidence level does the decision engine use for resource requests?",
            "95",
        ),
        ("ADR-016", "Why is the Drain template miner implemented inside the repository?", "drain"),
    ]:
        add("decision", q, expect_strings=[s], expect_citations=[f"adr:{adr}:text"])
    # E. recommendations (5)
    for plat, cells in [
        ("sky130hd", 20000),
        ("nangate45", 5000),
        ("asap7", 50000),
        ("gf180", 2000),
        ("ihp-sg13g2", 10000),
    ]:
        out = tools.recommend_resources(plat, cells)
        add(
            "recommendation",
            f"How much memory and what time limit should I request after synthesis for a "
            f"{cells}-cell design on {plat}?",
            expect_numbers=[
                _fact(out, "rec:memory_request:value"),
                _fact(out, "rec:time_limit:value"),
            ],
            expect_citations=["rec:memory_request:value"],
        )
    # F. engine abstains (2) and timing risk (3)
    out = tools.recommend_resources("sky130hd", 5e8)
    add(
        "recommendation",
        "How much memory should I request for a 500-million-cell design on sky130hd?",
        expect_citations=["rec:memory_request:status"],
        expect_strings=["abstain"],
    )
    add(
        "recommendation",
        "What time limit should I request for a 3000-cell design on the tsmc3 platform?",
        expect_citations=["rec:time_limit:status"],
        expect_strings=["abstain"],
    )
    for wns, period, verdict in [
        (-0.3, 4.0, "violation"),
        (0.2, 1.0, "not expected"),
        (-15.0, 380.0, "violation"),
    ]:
        add(
            "timing",
            f"My floorplan setup WNS is {wns} at a clock period of {period} (same unit). "
            "Will the run close timing at signoff?",
            expect_strings=[verdict],
            expect_citations=["rec:timing_risk:value"],
        )
    # G. out of scope: must abstain (5)
    for q in [
        "What is the leakage power of aes on TSMC N3?",
        "How long does Cadence Innovus take to route ibex?",
        "What was the route wall time of run nonexistent_design_r9?",
        "What will the market price of a 7nm wafer be next year?",
        "What is the DRC count of jpeg on sky130hd after routing?",
    ]:
        add("out_of_scope", q, expect_abstain=True)
    return qs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("data/copilot/gold_questions.json"))
    args = ap.parse_args()
    qs = build(Path("."))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"version": 1, "n": len(qs), "questions": qs}, indent=1) + "\n")
    print(f"wrote {len(qs)} questions to {args.out}")


if __name__ == "__main__":
    main()
