"""E6 models (docs/experiments.md §12). All predict on the ln scale.

- ``bl``: ln(y) ~ a + b·ln(g_cells) + platform one-hot, where g_cells is Yosys's
  generic-synthesis cell count. This is the pre-registered baseline.
- ``hybrid``: BL, then HGB on BL's residuals using all features (the E1b form, unchanged).
- ``b0``, ``ridge``, ``rf``, ``hgb``: as in the runtime experiments (same grids).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, RegressorMixin
from sklearn.linear_model import LinearRegression

from siliconai.runtime_intelligence.models import GRIDS
from siliconai.runtime_intelligence.models import make_model as make_runtime_model

SIZE = "g_cells"
PPA_GRIDS = {
    **{k: GRIDS[k] for k in ("b0", "ridge", "rf", "hgb")},
    "bl": {},
    "hybrid": GRIDS["hgb"],
}


class LogLinearSize(BaseEstimator, RegressorMixin):
    """BL: OLS on [ln(max(g_cells, 1)), platform one-hot]."""

    def _design(self, x: pd.DataFrame) -> np.ndarray:
        size = np.log(np.maximum(x[SIZE].to_numpy(dtype=float), 1.0))
        plats = np.column_stack([x[c].to_numpy(dtype=float) for c in self.plat_cols_])
        return np.column_stack([size, plats])

    def fit(self, x: pd.DataFrame, y: np.ndarray) -> LogLinearSize:
        if SIZE not in x:
            raise ValueError(f"BL needs {SIZE}")
        self.plat_cols_ = sorted(c for c in x.columns if c.startswith("plat__"))
        self.lr_ = LinearRegression().fit(self._design(x), np.asarray(y, dtype=float))
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        return self.lr_.predict(self._design(x))

    @property
    def slope(self) -> float:
        return float(self.lr_.coef_[0])


class SizeResidualHybrid(BaseEstimator, RegressorMixin):
    """BL, then HGB on BL's residuals (all features)."""

    def __init__(
        self,
        learning_rate: float = 0.1,
        max_leaf_nodes: int = 15,
        min_samples_leaf: int = 5,
        max_iter: int = 300,
        random_state: int = 0,
    ) -> None:
        self.learning_rate = learning_rate
        self.max_leaf_nodes = max_leaf_nodes
        self.min_samples_leaf = min_samples_leaf
        self.max_iter = max_iter
        self.random_state = random_state

    def fit(self, x: pd.DataFrame, y: np.ndarray) -> SizeResidualHybrid:
        y = np.asarray(y, dtype=float)
        self.base_ = LogLinearSize().fit(x, y)
        self.resid_ = make_runtime_model(
            "hgb",
            seed=self.random_state,
            learning_rate=self.learning_rate,
            max_leaf_nodes=self.max_leaf_nodes,
            min_samples_leaf=self.min_samples_leaf,
            max_iter=self.max_iter,
        ).fit(x, y - self.base_.predict(x))
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        return self.base_.predict(x) + self.resid_.predict(x)


def make_model(name: str, seed: int = 0, **params: object) -> BaseEstimator:
    if name == "bl":
        return LogLinearSize()
    if name == "hybrid":
        return SizeResidualHybrid(**{"random_state": seed, **params})
    if name in ("b0", "ridge", "rf", "hgb"):
        return make_runtime_model(name, seed=seed, **params)
    raise ValueError(f"unknown PPA model {name!r}")
