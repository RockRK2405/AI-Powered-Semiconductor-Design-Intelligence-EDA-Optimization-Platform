"""Predict a run's cost as if its design had never been seen, with a conformal interval.

Used by the dashboard: for a chosen run, the model is trained on every *other* design group,
and the interval uses group out-of-fold calibration on those groups (E3 method ii). So what
the page shows is an honest unseen-design prediction, not a fit to data it has seen.

The default model is B1 (log-linear in synthesis cells + platform), the reference predictor
recommended by E1/E1b (docs/results_d1_v2.md §4): no learned model has been shown to beat it
on unseen design groups. ``model="hybrid"`` (B1 + HGB on its residuals, best point estimate in
both evaluations but not significantly) is offered as experimental; ``"hgb"`` is still accepted.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from siliconai.data.dataset import feature_columns
from siliconai.runtime_intelligence.models import make_model
from siliconai.uncertainty.conformal import conformal_quantile, group_oof_predictions

DEFAULT_PARAMS = {"learning_rate": 0.1, "max_leaf_nodes": 15, "min_samples_leaf": 5}
MODELS = ("b1", "hybrid", "hgb")


def predict_unseen(
    df: pd.DataFrame,
    run_id: str,
    target: str,
    horizon: str = "h_synth",
    alpha: float = 0.1,
    params: dict | None = None,
    model: str = "b1",
) -> dict:
    """Point prediction and (1 - alpha) interval for ``run_id``, in seconds (or MB)."""
    if model not in MODELS:
        raise ValueError(f"model must be one of {MODELS}")
    if model == "b1":
        params = {}
    elif params is None:
        params = DEFAULT_PARAMS
    rows = df[df[target].notna()]
    if run_id not in set(rows["meta__run_id"]):
        raise ValueError(f"{run_id} has no value for {target}")
    group = rows.loc[rows["meta__run_id"] == run_id, "meta__design_group"].iloc[0]
    train = rows[rows["meta__design_group"] != group]
    if train["meta__design_group"].nunique() < 2:
        raise ValueError("need at least two other design groups to train and calibrate")
    feats = feature_columns(train, horizon)
    x, y, g = train[feats], train[target].to_numpy(float), train["meta__design_group"].to_numpy()

    def fit_predict(a, b, c):  # group_oof_predictions passes arrays; B1 needs column names
        a, c = pd.DataFrame(a, columns=feats), pd.DataFrame(c, columns=feats)
        return make_model(model, **params).fit(a, b).predict(c)

    scores = np.abs(group_oof_predictions(fit_predict, x, y, g) - y)
    q = conformal_quantile(scores, alpha)
    row = rows[rows["meta__run_id"] == run_id]
    point = float(make_model(model, **params).fit(x, y).predict(row[feats])[0])
    actual = float(row[target].iloc[0])
    return {
        "run_id": run_id,
        "model": model,
        "target": target,
        "horizon": horizon,
        "held_out_group": group,
        "train_groups": int(train["meta__design_group"].nunique()),
        "point": math.exp(point),
        "lo": math.exp(point - q),
        "hi": math.exp(point + q) if math.isfinite(q) else float("inf"),
        "actual": math.exp(actual),
        "covered": abs(point - actual) <= q,
        "alpha": alpha,
    }
