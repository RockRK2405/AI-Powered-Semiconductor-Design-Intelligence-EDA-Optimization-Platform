"""Test prioritisation on D4: features, orderings, APFD/APFDc (docs/experiments.md §13)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

MODES = ("random", "zeros", "ones", "sparse", "onehot", "storm")
COV_FEATURES = ("cov_changed", "cov_any")
HIST_FEATURES = ("hist_rate", "hist_n", "last_fail", "fails_last5", "cofail", "cofail_n")
STATIC_FEATURES = ("cost", "is_hold") + tuple(f"mode_{m}" for m in MODES)
FEATURES = STATIC_FEATURES + COV_FEATURES + HIST_FEATURES
NEAR_LINES = 2


def load_designs(directory: Path) -> list[dict]:
    recs = [json.loads(p.read_text()) for p in sorted(Path(directory).glob("*.json"))]
    return recs


def _covers(cov: dict[str, list[int]], points: dict[str, list[int]], file: str, line: int) -> bool:
    if line not in set(points.get(file, [])):
        return True  # no coverage point on this line (e.g. continuous assignment): always run
    return line in set(cov.get(file, []))


def design_table(rec: dict) -> pd.DataFrame:
    """One row per (commit, test), features from earlier commits only."""
    tests = rec["tests"]
    commits = sorted(rec["commits"], key=lambda c: c["index"])
    outcome = {(r["commit"], r["test"]): r["outcome"] for r in rec["results"]}
    built = {
        c["index"]: not all(outcome[(c["index"], t["name"])] == "build_error" for t in tests)
        for c in commits
    }
    points = rec["coverage_points"]
    rows = []
    history: dict[str, list[int]] = {t["name"]: [] for t in tests}
    past_buggy: list[tuple[list, dict[str, int]]] = []
    for c in commits:
        changed = c["changed"]
        for t in tests:
            name = t["name"]
            h = history[name]
            cov = rec["coverage"][name]
            covered = [_covers(cov, points, f, ln) for f, ln in changed]
            near = [
                fails
                for ch, fails in past_buggy
                if any(
                    f == f2 and abs(ln - ln2) <= NEAR_LINES for f, ln in changed for f2, ln2 in ch
                )
            ]
            row = {
                "design": rec["design"],
                "commit": c["index"],
                "kind": c["kind"] if built[c["index"]] else "build_error",
                "test": name,
                "cycles": t["cycles"],
                "cost": float(np.log(t["cycles"])),
                "is_hold": float(t["hold"] >= 0),
                **{f"mode_{m}": float(t["mode"] == m) for m in MODES},
                "cov_changed": float(np.mean(covered)) if covered else 0.0,
                "cov_any": float(any(covered)),
                "hist_rate": float(np.mean(h)) if h else 0.0,
                "hist_n": float(len(h)),
                "last_fail": float(h[-1]) if h else 0.0,
                "fails_last5": float(sum(h[-5:])),
                "cofail": float(np.mean([f[name] for f in near])) if near else 0.0,
                "cofail_n": float(len(near)),
                "fail": int(outcome[(c["index"], name)] != "pass"),
            }
            rows.append(row)
        fails = {t["name"]: int(outcome[(c["index"], t["name"])] != "pass") for t in tests}
        for name, f in fails.items():
            history[name].append(f)
        if c["kind"] == "buggy" and built[c["index"]]:
            past_buggy.append((changed, fails))
    return pd.DataFrame(rows)


def build_table(records: list[dict]) -> pd.DataFrame:
    return pd.concat([design_table(r) for r in records if r["status"] == "ok"], ignore_index=True)


def scored_commits(df: pd.DataFrame) -> pd.DataFrame:
    """Buggy commits that built and have at least one failing test."""
    g = df[df["kind"] == "buggy"].groupby(["design", "commit"])["fail"].sum()
    keep = g[g > 0].index
    return df.set_index(["design", "commit"]).loc[keep].reset_index()


def order(
    group: pd.DataFrame, score: np.ndarray | None, keys: list[tuple[str, bool]]
) -> np.ndarray:
    """Order rows by descending ``score`` (if given), then ``keys`` [(col, ascending)], then
    cost ascending and test name. Returns row positions."""
    frame = group.assign(_score=-score if score is not None else 0.0)
    cols = ["_score"] + [k for k, _ in keys] + ["cost", "test"]
    asc = [True] + [a for _, a in keys] + [True, True]
    return (
        frame.reset_index(drop=True)
        .sort_values(cols, ascending=asc, kind="mergesort")
        .index.to_numpy()
    )


def apfd(fails_in_order: np.ndarray) -> float:
    f = np.asarray(fails_in_order, dtype=bool)
    n, m = f.size, int(f.sum())
    pos = np.flatnonzero(f) + 1
    return float(1 - pos.sum() / (n * m) + 1 / (2 * n))


def apfdc(fails_in_order: np.ndarray, costs_in_order: np.ndarray) -> float:
    f = np.asarray(fails_in_order, dtype=bool)
    c = np.asarray(costs_in_order, dtype=float)
    m = int(f.sum())
    tail = np.cumsum(c[::-1])[::-1]  # sum of costs from position j to the end
    num = sum(tail[j] - c[j] / 2 for j in np.flatnonzero(f))
    return float(num / (c.sum() * m))


def first_fail_rank(fails_in_order: np.ndarray) -> float:
    f = np.asarray(fails_in_order, dtype=bool)
    return float((np.argmax(f) + 1) / f.size)


HEURISTICS: dict[str, list[tuple[str, bool]]] = {
    "S": [("cycles", True)],
    "H": [("hist_rate", False)],
    "CH": [("cov_changed", False), ("hist_rate", False)],
}


def evaluate_orderings(
    scored: pd.DataFrame,
    model_scores: dict[str, np.ndarray],
    n_random: int = 200,
    seed: int = 0,
) -> pd.DataFrame:
    """Per scored commit: APFD, APFDc and first-fail rank for every ordering.

    ``model_scores[name]`` aligns with ``scored`` rows (P(fail) per row).
    """
    rng = np.random.default_rng(seed)
    out = []
    for (design, commit), g in scored.groupby(["design", "commit"], sort=True):
        idx = g.index.to_numpy()
        g = g.reset_index(drop=True)
        fails = g["fail"].to_numpy()
        cyc = g["cycles"].to_numpy(dtype=float)
        row = {"design": design, "commit": commit, "n_tests": len(g), "n_fail": int(fails.sum())}
        perms = [rng.permutation(len(g)) for _ in range(n_random)]
        row["apfd_R"] = float(np.mean([apfd(fails[p]) for p in perms]))
        row["apfdc_R"] = float(np.mean([apfdc(fails[p], cyc[p]) for p in perms]))
        row["first_R"] = float(np.mean([first_fail_rank(fails[p]) for p in perms]))
        orderings: dict[str, np.ndarray] = {k: order(g, None, v) for k, v in HEURISTICS.items()}
        for name, s in model_scores.items():
            orderings[name] = order(g, np.asarray(s)[idx], [])
        for name, o in orderings.items():
            row[f"apfd_{name}"] = apfd(fails[o])
            row[f"apfdc_{name}"] = apfdc(fails[o], cyc[o])
            row[f"first_{name}"] = first_fail_rank(fails[o])
        out.append(row)
    return pd.DataFrame(out)


def make_classifier(name: str, seed: int = 0) -> Callable:
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    if name == "HGB":
        return HistGradientBoostingClassifier(max_iter=200, learning_rate=0.1, random_state=seed)
    if name == "LR":
        return make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=2000))
    raise ValueError(name)


def fit_predict(train: pd.DataFrame, test: pd.DataFrame, name: str, features, seed=0):
    y = train["fail"].to_numpy()
    if y.min() == y.max():
        return np.full(len(test), float(y[0]))
    clf = make_classifier(name, seed).fit(train[list(features)], y)
    return clf.predict_proba(test[list(features)])[:, 1]
