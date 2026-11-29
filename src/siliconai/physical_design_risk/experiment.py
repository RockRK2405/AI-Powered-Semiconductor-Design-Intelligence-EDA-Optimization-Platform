"""E8: signoff setup-violation risk on unseen design groups (docs/experiments.md §14)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from siliconai.runtime_intelligence.evaluate import group_bootstrap_diff

PRE_LR = ["ln_g_depth", "ln_period", "ln_g_cells"]
FP_LR = ["floorplan_wns_n", "floorplan_tns_n"]
PLATS = ["plat__asap7", "plat__gf180", "plat__ihp-sg13g2", "plat__nangate45", "plat__sky130hd"]
N_BINS = 10


def _lr():
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    return make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=5000))


def _hgb(seed: int):
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.pipeline import make_pipeline

    from siliconai.runtime_intelligence.models import DropAllMissing

    # DropAllMissing: scikit-learn 1.9.1's HGB crashes on a column that is entirely missing in
    # the training rows (as in E1; docs/experiments.md change log). Such a column carries no
    # information, so the model is unchanged in substance.
    return make_pipeline(DropAllMissing(), HistGradientBoostingClassifier(random_state=seed))


def logo_proba(df: pd.DataFrame, feats: list[str], kind: str, seed: int = 0) -> np.ndarray:
    """Out-of-group P(violation) for every row (LOGO over ``group``)."""
    p = np.zeros(len(df))
    y = df["label"].to_numpy()
    for g in sorted(df["group"].unique()):
        te = (df["group"] == g).to_numpy()
        tr_y = y[~te]
        if tr_y.min() == tr_y.max():
            p[te] = float(tr_y[0])
            continue
        model = _lr() if kind == "lr" else _hgb(seed)
        model.fit(df.loc[~te, feats], tr_y)
        p[te] = model.predict_proba(df.loc[te, feats])[:, 1]
    return p


def logo_prevalence(df: pd.DataFrame) -> np.ndarray:
    """B0: training-fold prevalence per platform (global prevalence for an unseen platform)."""
    p = np.zeros(len(df))
    for g in sorted(df["group"].unique()):
        te = (df["group"] == g).to_numpy()
        train = df[~te]
        rate = train.groupby("platform")["label"].mean()
        glob = float(train["label"].mean())
        p[te] = df.loc[te, "platform"].map(rate).fillna(glob).to_numpy()
    return p


def ece(y: np.ndarray, p: np.ndarray, n_bins: int = N_BINS) -> float:
    bins = np.minimum((p * n_bins).astype(int), n_bins - 1)
    total = 0.0
    for b in range(n_bins):
        m = bins == b
        if m.any():
            total += m.mean() * abs(p[m].mean() - y[m].mean())
    return float(total)


def reliability(y: np.ndarray, p: np.ndarray, n_bins: int = N_BINS) -> list[dict]:
    bins = np.minimum((p * n_bins).astype(int), n_bins - 1)
    out = []
    for b in range(n_bins):
        m = bins == b
        if m.any():
            out.append(
                {
                    "bin": f"[{b / n_bins:.1f},{(b + 1) / n_bins:.1f})",
                    "n": int(m.sum()),
                    "mean_p": round(float(p[m].mean()), 4),
                    "observed": round(float(y[m].mean()), 4),
                }
            )
    return out


def metrics(y: np.ndarray, p: np.ndarray) -> dict:
    from sklearn.metrics import average_precision_score

    return {
        "brier": float(np.mean((p - y) ** 2)),
        "pr_auc": float(average_precision_score(y, p)) if 0 < y.sum() < len(y) else None,
        "ece": ece(y, p),
        "n": int(len(y)),
        "positives": int(y.sum()),
    }


def _by(df: pd.DataFrame, col: str, y, preds: dict) -> dict:
    out = {}
    for key in sorted(df[col].unique()):
        m = (df[col] == key).to_numpy()
        out[str(key)] = {k: round(float(np.mean((v[m] - y[m]) ** 2)), 4) for k, v in preds.items()}
    return out


def _compare(a: np.ndarray, b: np.ndarray, y: np.ndarray, g: np.ndarray, n_boot, seed) -> dict:
    return group_bootstrap_diff((a - y) ** 2, (b - y) ** 2, g, n_boot=n_boot, seed=seed)


def judge(d: dict) -> str:
    if d["ci_hi"] < 0:
        return "supported"
    if d["ci_lo"] > 0:
        return "not supported (baseline significantly better)"
    return "not supported (CI includes 0)"


def run_e8(df: pd.DataFrame, seed: int = 0, n_boot: int = 2000) -> dict:
    out: dict = {}
    # ---------------------------------------------------------------- H8a: before the run
    pre = df[df["pre_ok"] & df["period_ok"]].reset_index(drop=True)
    y, g = pre["label"].to_numpy(), pre["group"].to_numpy()
    cfg = [c for c in pre.columns if c.startswith("cfg__")]
    d3_cols = [c for c in pre.columns if c.startswith(("ast_", "y_", "g_"))]
    preds = {
        "B0": logo_prevalence(pre),
        "LRa": logo_proba(pre, PRE_LR + PLATS, "lr", seed),
        "HGBa": logo_proba(pre, d3_cols + ["ln_period"] + PLATS + cfg, "hgb", seed),
    }
    h8a = _compare(preds["LRa"], preds["B0"], y, g, n_boot, seed)
    out["H8a"] = {
        "verdict": judge(h8a),
        "LRa_minus_B0_brier": h8a,
        "HGBa_minus_B0_brier": _compare(preds["HGBa"], preds["B0"], y, g, n_boot, seed),
        "metrics": {k: metrics(y, v) for k, v in preds.items()},
        "reliability_LRa": reliability(y, preds["LRa"]),
        "by_origin_brier": _by(pre, "origin", y, preds),
        "by_platform_brier": _by(pre, "platform", y, preds),
        "n_groups": int(len(np.unique(g))),
    }
    # ---------------------------------------------------------------- H8b: after floorplan
    fp = df[df["period_ok"]].reset_index(drop=True)
    y, g = fp["label"].to_numpy(), fp["group"].to_numpy()
    fp_metrics = [c for c in fp.columns if c.startswith("floorplan_")]
    preds_b = {
        "rule": (fp["floorplan_wns_n"].to_numpy() < 0).astype(float),
        "B0": logo_prevalence(fp),
        "LRb": logo_proba(fp, FP_LR + PLATS, "lr", seed),
        "HGBb": logo_proba(fp, sorted(set(FP_LR + fp_metrics)) + PLATS, "hgb", seed),
    }
    h8b = _compare(preds_b["LRb"], preds_b["rule"], y, g, n_boot, seed)
    out["H8b"] = {
        "verdict": judge(h8b),
        "LRb_minus_rule_brier": h8b,
        "HGBb_minus_rule_brier": _compare(preds_b["HGBb"], preds_b["rule"], y, g, n_boot, seed),
        "metrics": {k: metrics(y, v) for k, v in preds_b.items()},
        "reliability_LRb": reliability(y, preds_b["LRb"]),
        "rule_confusion": {
            "tp": int(((preds_b["rule"] == 1) & (y == 1)).sum()),
            "fp": int(((preds_b["rule"] == 1) & (y == 0)).sum()),
            "fn": int(((preds_b["rule"] == 0) & (y == 1)).sum()),
            "tn": int(((preds_b["rule"] == 0) & (y == 0)).sum()),
        },
        "by_origin_brier": _by(fp, "origin", y, preds_b),
        "by_platform_brier": _by(fp, "platform", y, preds_b),
        "n_groups": int(len(np.unique(g))),
    }
    # ---------------------------------------------------------------- progressive risk
    prog = {}
    for stage in ("floorplan", "place_gp", "place_dp", "cts", "grt"):
        cols = [f"{stage}_wns_n", f"{stage}_tns_n"]
        sub = fp.dropna(subset=cols).reset_index(drop=True)
        ys = sub["label"].to_numpy()
        p = logo_proba(sub, cols + PLATS, "lr", seed)
        rule = (sub[f"{stage}_wns_n"].to_numpy() < 0).astype(float)
        prog[stage] = {"LR": metrics(ys, p), "rule": metrics(ys, rule)}
    out["progressive"] = prog
    out["per_row"] = {
        "pre": pre[["run_id", "group", "label"]]
        .assign(**{k: v for k, v in preds.items()})
        .round(5)
        .to_dict(orient="records"),
        "floorplan": fp[["run_id", "group", "label"]]
        .assign(**{k: v for k, v in preds_b.items()})
        .round(5)
        .to_dict(orient="records"),
    }
    return out
