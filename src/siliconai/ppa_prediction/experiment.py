"""E6: PPA from RTL features on unseen design groups (docs/experiments.md §12)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from siliconai.ppa_prediction.models import PPA_GRIDS, make_model
from siliconai.ppa_prediction.table import FEATURE_PREFIXES, PRIMARY, TARGETS, feature_columns
from siliconai.runtime_intelligence.evaluate import (
    _select_params,
    group_bootstrap_diff,
    logo_oof,
    point_metrics,
)
from siliconai.runtime_intelligence.models import grid_points

MODELS = ("b0", "bl", "hybrid", "ridge", "rf", "hgb")
FEATURE_SETS = {
    "ast": ("ast_", "plat__"),
    "ast+yosys": ("ast_", "y_", "plat__"),
    "all": FEATURE_PREFIXES,
}
ABLATION_MODELS = ("ridge", "hgb")


def _grid(name: str, grids: dict | None) -> list[dict]:
    if grids is not None and name in grids:
        return grids[name]
    keys = sorted(PPA_GRIDS[name])
    if not keys:
        return [{}]
    import itertools

    vals = itertools.product(*(PPA_GRIDS[name][k] for k in keys))
    return [dict(zip(keys, v, strict=True)) for v in vals]


def _oof(name, x, y, g, seed, grids):
    return logo_oof(name, x, y, g, seed=seed, grid=_grid(name, grids), factory=make_model)


def _by(units: pd.DataFrame, col: str, y: np.ndarray, pred: np.ndarray) -> dict:
    out = {}
    for key in sorted(units[col].unique()):
        m = (units[col] == key).to_numpy()
        out[str(key)] = point_metrics(y[m], pred[m]) if m.sum() > 1 else None
    return out


def run_target(
    units: pd.DataFrame, target: str, seed: int = 0, grids: dict | None = None, n_boot: int = 2000
) -> dict:
    u = units[units[target].notna()].reset_index(drop=True)
    x = u[feature_columns(u)]
    y = u[target].to_numpy(dtype=float)
    g = u["design_group"].to_numpy()
    preds, chosen = {}, {}
    for name in MODELS:
        res = _oof(name, x, y, g, seed, grids)
        preds[name], chosen[name] = res.pred, res.chosen
    err = {k: np.abs(v - y) for k, v in preds.items()}
    out = {
        "n_units": len(u),
        "n_groups": int(len(np.unique(g))),
        "metrics": {k: point_metrics(y, v) for k, v in preds.items()},
        "by_origin": {k: _by(u, "origin", y, v) for k, v in preds.items()},
        "by_platform": {k: _by(u, "platform", y, v) for k, v in preds.items()},
        "hybrid_minus_bl": group_bootstrap_diff(err["hybrid"], err["bl"], g, n_boot, seed),
        "secondary_minus_bl": {
            k: group_bootstrap_diff(err[k], err["bl"], g, n_boot, seed)
            for k in ("ridge", "rf", "hgb", "b0")
        },
        "per_group_mae": {
            k: {str(grp): float(err[k][g == grp].mean()) for grp in np.unique(g)}
            for k in ("bl", "hybrid", "hgb")
        },
        "chosen_params": chosen,
    }
    ablation = {}
    for set_name, prefixes in FEATURE_SETS.items():
        xs = u[feature_columns(u, prefixes)]
        ablation[set_name] = {
            m: point_metrics(y, _oof(m, xs, y, g, seed, grids).pred) for m in ABLATION_MODELS
        }
    out["ablation"] = ablation
    return out


def judge(primary: dict) -> dict:
    d = primary["hybrid_minus_bl"]
    if d["ci_hi"] < 0:
        verdict = "supported"
    elif d["ci_lo"] > 0:
        verdict = "not supported (baseline significantly better)"
    else:
        verdict = "not supported (CI includes 0)"
    return {"H6": verdict, **d}


def shap_summary(
    units: pd.DataFrame, target: str = PRIMARY, seed: int = 0, top: int = 15, grids=None
) -> dict:
    """Mean |SHAP| for the hybrid's residual HGB and for plain HGB, fitted on all units.

    Hyperparameters are chosen by inner GroupKFold on all units, as for an outer fold.
    """
    import shap

    u = units[units[target].notna()].reset_index(drop=True)
    x = u[feature_columns(u)]
    y = u[target].to_numpy(dtype=float)
    g = u["design_group"].to_numpy()
    out = {}
    for name in ("hybrid", "hgb"):
        points = _grid(name, grids) if grids else list(grid_points(name))
        params = _select_params(name, x, y, g, seed, points, make_model)
        model = make_model(name, seed=seed, **params).fit(x, y)
        pipe = model.resid_ if name == "hybrid" else model
        drop, hgb = pipe[0], pipe[-1]
        xt = drop.transform(x)
        values = shap.TreeExplainer(hgb).shap_values(xt.to_numpy(dtype=float))
        imp = pd.Series(np.abs(values).mean(axis=0), index=xt.columns).sort_values(ascending=False)
        out[name] = {
            "params": params,
            "mean_abs_shap_top": {k: round(float(v), 5) for k, v in imp.head(top).items()},
            "n_features": int(xt.shape[1]),
        }
        if name == "hybrid":
            out[name]["bl_slope_ln_gcells"] = model.base_.slope
    return out


def run_e6(units: pd.DataFrame, seed: int = 0, grids: dict | None = None, n_boot: int = 2000):
    targets = {t: run_target(units, t, seed, grids, n_boot) for t in TARGETS}
    return {
        "primary": {"target": PRIMARY, **judge(targets[PRIMARY])},
        "targets": targets,
        "shap": shap_summary(units, PRIMARY, seed, grids=grids),
    }
