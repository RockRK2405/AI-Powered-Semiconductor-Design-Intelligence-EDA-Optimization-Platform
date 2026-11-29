"""E9: simulated scheduling of resource requests on held-out design groups (§15)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from siliconai.decision.policies import b1_point, conformal_upper, static_quantile
from siliconai.decision.simulate import RunNeeds, simulate
from siliconai.runtime_intelligence.evaluate import group_bootstrap_diff
from siliconai.runtime_intelligence.models import SYNTH_CELLS

STAGES = ("floorplan", "place", "cts", "route", "finish")
PLATFORMS = ("asap7", "gf180", "ihp-sg13g2", "nangate45", "sky130hd")
EXCLUDE_PRE = {("riscv32i", "asap7")}
POLICIES = ("STATIC_Q90", "STATIC_MAX", "POINT_1.5", "CONF", "CONF_80", "CONF_95")


def build_table(d1: pd.DataFrame, d3: dict[str, dict] | None = None) -> pd.DataFrame:
    rows = []
    for r in d1.to_dict(orient="records"):
        walls = tuple(r[f"t__{s}__wall_s"] / 3600.0 for s in STAGES)
        peaks = tuple(r[f"t__{s}__peak_mb"] / 1024.0 for s in STAGES)
        plat = r["meta__platform"]
        design = r["meta__design_id"][: -len(plat) - 1]
        row = {
            "run_id": r["meta__run_id"],
            "design": design,
            "group": r["meta__design_group"],
            "platform": plat,
            "origin": r["meta__origin"],
            SYNTH_CELLS: r[SYNTH_CELLS],
            "walls_h": walls,
            "peaks_gb": peaks,
            "ln_peak_gb": float(np.log(max(peaks))),
            "ln_wall_h": float(np.log(sum(walls))),
            "floorplan_wns": r["m__2_1_floorplan__floorplan__timing__setup__ws"],
            "violates": int(r["m__6_report__finish__timing__setup__ws"] < 0),
            **{f"plat__{p}": float(plat == p) for p in PLATFORMS},
        }
        rec = (d3 or {}).get(design)
        ok = bool(rec and rec.get("status") == "ok") and (design, plat) not in EXCLUDE_PRE
        row["g_cells"] = float(rec["features"]["g_cells"]) if ok else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def _feats(df: pd.DataFrame) -> list[str]:
    return [SYNTH_CELLS] + [c for c in df.columns if c.startswith("plat__")]


def _requests(train: pd.DataFrame, test: pd.DataFrame) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """ln-scale (mem, time) requests per policy for the test rows."""
    feats = _feats(train)
    out = {}
    out["STATIC_Q90"] = tuple(
        static_quantile(train, test, c, 0.9) for c in ("ln_peak_gb", "ln_wall_h")
    )
    out["STATIC_MAX"] = tuple(
        static_quantile(train, test, c, 1.0) for c in ("ln_peak_gb", "ln_wall_h")
    )
    out["POINT_1.5"] = tuple(
        b1_point(train, test, c, feats) + np.log(1.5) for c in ("ln_peak_gb", "ln_wall_h")
    )
    for name, alpha in (("CONF", 0.10), ("CONF_80", 0.20), ("CONF_95", 0.05)):
        out[name] = tuple(
            conformal_upper(train, test, c, feats, alpha)[0] for c in ("ln_peak_gb", "ln_wall_h")
        )
    return out


def _simulate_fold(test: pd.DataFrame, requests, mem_max, lim_max) -> dict[str, list]:
    res: dict[str, list] = {}
    for name, (lm, lt) in requests.items():
        outs = []
        for i, r in enumerate(test.itertuples()):
            run = RunNeeds(r.walls_h, r.peaks_gb)
            outs.append(
                simulate(run, float(np.exp(lm[i])), float(np.exp(lt[i])), mem_max[i], lim_max[i])
            )
        res[name] = outs
    return res


def _summaries(df: pd.DataFrame, outcomes: dict[str, list], n_boot: int, seed: int) -> dict:
    g = df["group"].to_numpy()
    lr = {k: np.array([o.log_regret for o in v]) for k, v in outcomes.items()}
    summary = {}
    for k, v in outcomes.items():
        summary[k] = {
            "mean_log_regret": float(lr[k].mean()),
            "kill_rate": float(np.mean([o.kills > 0 for o in v])),
            "mean_turnaround_ratio": float(
                np.mean([o.turnaround_h / sum(w) for o, w in zip(v, df["walls_h"], strict=True)])
            ),
            "total_gbh": float(sum(o.cost_gbh for o in v)),
            "oracle_gbh": float(sum(o.oracle_gbh for o in v)),
        }
    vs = {
        k: group_bootstrap_diff(lr[k], lr["STATIC_Q90"], g, n_boot=n_boot, seed=seed)
        for k in outcomes
        if k != "STATIC_Q90"
    }
    by = {}
    for col in ("platform", "origin"):
        by[col] = {
            str(v): {k: round(float(lr[k][(df[col] == v).to_numpy()].mean()), 4) for k in lr}
            for v in sorted(df[col].unique())
        }
    return {"policies": summary, "vs_STATIC_Q90": vs, "mean_log_regret_by": by}


def run_e9(df: pd.DataFrame, seed: int = 0, n_boot: int = 2000) -> dict:
    df = df.reset_index(drop=True)
    outcomes: dict[str, list] = {k: [None] * len(df) for k in POLICIES}
    pre_mask = df["g_cells"].notna().to_numpy()
    pre_outcomes: list = [None] * len(df)
    for grp in sorted(df["group"].unique()):
        te = (df["group"] == grp).to_numpy()
        train, test = df[~te], df[te].reset_index(drop=True)
        mem_max = np.exp(static_quantile(train, test, "ln_peak_gb", 1.0))
        lim_max = np.exp(static_quantile(train, test, "ln_wall_h", 1.0))
        fold = _simulate_fold(test, _requests(train, test), mem_max, lim_max)
        idx = np.flatnonzero(te)
        for k, outs in fold.items():
            for j, o in zip(idx, outs, strict=True):
                outcomes[k][j] = o
        # CONF_PRE: g_cells (D3, before any run) in place of the synthesis cell count
        te_pre = te & pre_mask
        if te_pre.any():
            tr_pre = df[(~te) & pre_mask].assign(**{SYNTH_CELLS: lambda d: d["g_cells"]})
            ts_pre = (
                df[te_pre].assign(**{SYNTH_CELLS: lambda d: d["g_cells"]}).reset_index(drop=True)
            )
            feats = _feats(tr_pre)
            lm = conformal_upper(tr_pre, ts_pre, "ln_peak_gb", feats, 0.10)[0]
            lt = conformal_upper(tr_pre, ts_pre, "ln_wall_h", feats, 0.10)[0]
            mm = np.exp(static_quantile(tr_pre, ts_pre, "ln_peak_gb", 1.0))
            ll = np.exp(static_quantile(tr_pre, ts_pre, "ln_wall_h", 1.0))
            for j, r in zip(np.flatnonzero(te_pre), ts_pre.itertuples(), strict=True):
                i = r.Index
                pre_outcomes[j] = simulate(
                    RunNeeds(r.walls_h, r.peaks_gb),
                    float(np.exp(lm[i])),
                    float(np.exp(lt[i])),
                    mm[i],
                    ll[i],
                )
    primary = _summaries(df, outcomes, n_boot, seed)
    d = primary["vs_STATIC_Q90"]["CONF"]
    if d["ci_hi"] < 0:
        verdict = "supported"
    elif d["ci_lo"] > 0:
        verdict = "not supported (STATIC_Q90 significantly better)"
    else:
        verdict = "not supported (CI includes 0)"
    pre_df = df[pre_mask].reset_index(drop=True)
    pre_out = {
        "CONF_PRE": [pre_outcomes[i] for i in np.flatnonzero(pre_mask)],
        "CONF": [outcomes["CONF"][i] for i in np.flatnonzero(pre_mask)],
        "STATIC_Q90": [outcomes["STATIC_Q90"][i] for i in np.flatnonzero(pre_mask)],
    }
    # early abort with the ADR-021 rule (descriptive)
    flag = (df["floorplan_wns"] < 0).to_numpy()
    after_fp = np.array([sum(w[1:]) for w in df["walls_h"]])
    viol = df["violates"].to_numpy().astype(bool)
    abort = {
        "flagged_runs": int(flag.sum()),
        "hours_saved_on_violating_runs": float(after_fp[flag & viol].sum()),
        "share_of_violating_runs_hours_saved": float(
            after_fp[flag & viol].sum() / max(after_fp[viol].sum(), 1e-12)
        ),
        "wrongly_stopped_runs": int((flag & ~viol).sum()),
        "missed_violating_runs": int((~flag & viol).sum()),
        "total_post_floorplan_hours": float(after_fp.sum()),
    }
    return {
        "H9": verdict,
        "primary": primary,
        "pre_run": (_summaries(pre_df, pre_out, n_boot, seed) if pre_mask.any() else {})
        | {"n_runs": int(pre_mask.sum())},
        "early_abort": abort,
        "per_run": [
            {
                "run_id": r,
                **{k: round(outcomes[k][i].log_regret, 5) for k in POLICIES},
                **{f"kills_{k}": outcomes[k][i].kills for k in POLICIES},
            }
            for i, r in enumerate(df["run_id"])
        ],
    }
