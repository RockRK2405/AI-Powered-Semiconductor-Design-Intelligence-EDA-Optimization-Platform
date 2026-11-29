"""E7: learned test prioritisation vs the coverage+history heuristic (docs/experiments.md §13)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from siliconai.runtime_intelligence.evaluate import group_bootstrap_diff
from siliconai.verification_intelligence.rank import (
    COV_FEATURES,
    FEATURES,
    HIST_FEATURES,
    evaluate_orderings,
    fit_predict,
    scored_commits,
)

ORDERINGS = ("R", "S", "H", "CH", "HGB", "LR")


def _boot_higher(a: np.ndarray, b: np.ndarray, groups: np.ndarray, n_boot: int, seed: int):
    # group_bootstrap_diff works on errors (lower is better); APFD is higher-is-better, so the
    # difference a - b is passed through unchanged as "error" means: diff = mean(a) - mean(b).
    return group_bootstrap_diff(a, b, groups, n_boot=n_boot, seed=seed)


def _scores_logo(df: pd.DataFrame, scored: pd.DataFrame, features, seed: int) -> dict:
    out = {"HGB": np.zeros(len(scored)), "LR": np.zeros(len(scored))}
    for d in sorted(df["design"].unique()):
        train = df[df["design"] != d]
        mask = (scored["design"] == d).to_numpy()
        for name in out:
            out[name][mask] = fit_predict(train, scored[mask], name, features, seed)
    return out


def _summary(per_commit: pd.DataFrame, n_boot: int, seed: int) -> dict:
    g = per_commit["design"].to_numpy()
    res = {
        "n_commits": len(per_commit),
        "n_designs": int(per_commit["design"].nunique()),
        "mean": {
            m: {k: float(per_commit[f"{k}_{m}"].mean()) for k in ("apfd", "apfdc", "first")}
            for m in ORDERINGS
            if f"apfd_{m}" in per_commit
        },
    }
    res["vs_CH"] = {
        m: {
            k: _boot_higher(
                per_commit[f"{k}_{m}"].to_numpy(), per_commit[f"{k}_CH"].to_numpy(), g, n_boot, seed
            )
            for k in ("apfd", "apfdc")
        }
        for m in ORDERINGS
        if m != "CH" and f"apfd_{m}" in per_commit
    }
    res["vs_R"] = {
        m: _boot_higher(
            per_commit[f"apfd_{m}"].to_numpy(), per_commit["apfd_R"].to_numpy(), g, n_boot, seed
        )
        for m in ORDERINGS
        if m != "R" and f"apfd_{m}" in per_commit
    }
    res["per_design_apfd"] = {
        m: per_commit.groupby("design")[f"apfd_{m}"].mean().round(4).to_dict()
        for m in ORDERINGS
        if f"apfd_{m}" in per_commit
    }
    return res


def judge(primary: dict) -> str:
    d = primary["vs_CH"]["HGB"]["apfd"]
    if d["ci_lo"] > 0:
        return "supported"
    if d["ci_hi"] < 0:
        return "not supported (CH significantly better)"
    return "not supported (CI includes 0)"


def mutation_score(records: list[dict], df: pd.DataFrame) -> dict:
    per_design = {}
    per_op: dict[str, list[int]] = {}
    for rec in records:
        if rec["status"] != "ok":
            continue
        d = df[(df["design"] == rec["design"]) & (df["kind"] == "buggy")]
        det = d.groupby("commit")["fail"].max()
        per_design[rec["design"]] = {"buggy_built": len(det), "detected": int(det.sum())}
        ops = {s["id"]: s["op"] for s in rec["sites"]}
        for c in rec["commits"]:
            if c["kind"] == "buggy" and len(c["sites"]) == 1 and c["index"] in det.index:
                per_op.setdefault(ops[c["sites"][0]], []).append(int(det[c["index"]]))
    return {
        "per_design": per_design,
        "per_operator_single_site": {
            k: {"n": len(v), "detected_rate": round(float(np.mean(v)), 4)}
            for k, v in per_op.items()
        },
    }


def run_e7(records: list[dict], df: pd.DataFrame, seed: int = 0, n_boot: int = 2000) -> dict:
    scored = scored_commits(df)
    # primary: leave-one-design-out
    per = evaluate_orderings(scored, _scores_logo(df, scored, FEATURES, seed), seed=seed)
    primary = _summary(per, n_boot, seed)
    # temporal split: train on first halves of every design, score second halves
    half = df.groupby("design")["commit"].transform(lambda c: c.max() / 2)
    early, late = df[df["commit"] <= half], df[df["commit"] > half]
    scored_late = scored_commits(late)
    temporal_scores = {n: fit_predict(early, scored_late, n, FEATURES, seed) for n in ("HGB", "LR")}
    temporal = _summary(evaluate_orderings(scored_late, temporal_scores, seed=seed), n_boot, seed)
    # ablations (LOGO, HGB only)
    ablation = {}
    for label, drop in (("no_coverage", COV_FEATURES), ("no_history", HIST_FEATURES)):
        feats = [f for f in FEATURES if f not in drop]
        s = np.zeros(len(scored))
        for d in sorted(df["design"].unique()):
            m = (scored["design"] == d).to_numpy()
            s[m] = fit_predict(df[df["design"] != d], scored[m], "HGB", feats, seed)
        p = evaluate_orderings(scored, {"HGB": s}, seed=seed)
        ablation[label] = {
            "apfd_HGB": float(p["apfd_HGB"].mean()),
            "vs_CH": _boot_higher(
                p["apfd_HGB"].to_numpy(),
                p["apfd_CH"].to_numpy(),
                p["design"].to_numpy(),
                n_boot,
                seed,
            ),
        }
    return {
        "H7": judge(primary),
        "primary_logo": primary,
        "temporal": temporal,
        "ablation": ablation,
        "mutation_score": mutation_score(records, df),
        "per_commit": per.round(5).to_dict(orient="records"),
    }
