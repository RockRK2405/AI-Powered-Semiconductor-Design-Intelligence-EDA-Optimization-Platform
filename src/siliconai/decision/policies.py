"""Resource-request policies for E9 (docs/experiments.md §15). Everything is fitted on training
groups only; requests are in the target's natural units (GB, hours)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from siliconai.runtime_intelligence.models import make_model
from siliconai.uncertainty.conformal import conformal_quantile, group_oof_predictions

TARGETS = {"mem": "ln_peak_gb", "time": "ln_wall_h"}


def static_quantile(train: pd.DataFrame, test: pd.DataFrame, col: str, q: float) -> np.ndarray:
    """Per-platform quantile of the training target (global quantile for an unseen platform)."""
    by = train.groupby("platform")[col].quantile(q)
    glob = float(train[col].quantile(q))
    return test["platform"].map(by).fillna(glob).to_numpy(dtype=float)


def _b1_fit_predict(feats: list[str]):
    def fp(a, b, c):
        a, c = pd.DataFrame(a, columns=feats), pd.DataFrame(c, columns=feats)
        return make_model("b1").fit(a, b).predict(c)

    return fp


def b1_point(train: pd.DataFrame, test: pd.DataFrame, col: str, feats: list[str]) -> np.ndarray:
    return make_model("b1").fit(train[feats], train[col]).predict(test[feats])


def conformal_upper(
    train: pd.DataFrame, test: pd.DataFrame, col: str, feats: list[str], alpha: float
) -> tuple[np.ndarray, float]:
    """B1 point + one-sided (1 - alpha) conformal quantile of group-out-of-fold signed residuals
    (y - y_hat) on the training groups. Returns (upper bound on the ln scale, q)."""
    y = train[col].to_numpy(dtype=float)
    oof = group_oof_predictions(_b1_fit_predict(feats), train[feats], y, train["group"].to_numpy())
    q = conformal_quantile(y - oof, alpha)
    return b1_point(train, test, col, feats) + q, q
