"""The E8 table: one row per successful D1 v2 run, with the signoff setup-violation label.

docs/experiments.md §14. The label is ``finish`` WNS < 0. Pre-run features come from D3 v2 and the
clock period T; post-floorplan and later features are WNS/TNS normalised by T.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from siliconai.physical_design_risk.clock import PS_PLATFORMS, split_design_id

LABEL_COL = "m__6_report__finish__timing__setup__ws"
STAGES = {
    "floorplan": "m__2_1_floorplan__floorplan__timing__setup",
    "place_gp": "m__3_3_place_gp__globalplace__timing__setup",
    "place_dp": "m__3_5_place_dp__detailedplace__timing__setup",
    "cts": "m__4_1_cts__cts__timing__setup",
    "grt": "m__5_1_grt__globalroute__timing__setup",
}
FMAX_FP = "m__2_1_floorplan__floorplan__timing__fmax"
EXCLUDE_PRE = {("riscv32i", "asap7")}  # ORFS top differs from the core in D3 (§14)
PERIOD_TOL = 0.01


def signed_log1p(x: np.ndarray) -> np.ndarray:
    return np.sign(x) * np.log1p(np.abs(x))


def build(
    d1: pd.DataFrame, d3: dict[str, dict], periods: dict[str, dict]
) -> tuple[pd.DataFrame, dict]:
    rows, bad_period = [], []
    for r in d1.itertuples(index=False):
        rd = r._asdict() if hasattr(r, "_asdict") else dict(r)
        design_id = rd["meta__design_id"]
        design, platform = split_design_id(design_id)
        per = periods[design_id]
        t = float(per["period"])
        scale = 1e12 if platform in PS_PLATFORMS else 1e9
        ws_fp, fmax = rd[STAGES["floorplan"] + "__ws"], rd[FMAX_FP]
        # ORFS's fmax comes from register-to-register paths; WNS also covers I/O paths (with
        # input/output delays). So 1/fmax + WNS <= T always, with equality when the worst path
        # is register-to-register (docs/experiments.md change log, E8 deviation).
        t_chk = scale / fmax + ws_fp if fmax and fmax > 0 else np.nan
        period_ok = bool(np.isfinite(t_chk) and 0 < t_chk <= t * (1 + PERIOD_TOL))
        exact = bool(period_ok and abs(t_chk - t) / t <= PERIOD_TOL)
        if not period_ok:
            bad_period.append({"run": rd["meta__run_id"], "period": t, "from_fmax": t_chk})
        row = {
            "run_id": rd["meta__run_id"],
            "design_id": design_id,
            "design": design,
            "group": rd["meta__design_group"],
            "platform": platform,
            "origin": rd["meta__origin"],
            "label": int(rd[LABEL_COL] < 0),
            "period": t,
            "ln_period": float(np.log(t)),
            "period_ok": period_ok,
            "period_exact": exact,
        }
        for stage, col in STAGES.items():
            row[f"{stage}_wns_n"] = rd[col + "__ws"] / t
            row[f"{stage}_tns_n"] = float(signed_log1p(np.array(rd[col + "__tns"] / t)))
        for p in ("asap7", "gf180", "ihp-sg13g2", "nangate45", "sky130hd"):
            row[f"plat__{p}"] = float(platform == p)
        for k, v in rd.items():
            if k.startswith("cfg__"):
                row[k] = v
        rec = d3.get(design)
        complete = bool(rec and rec.get("status") == "ok") and (design, platform) not in EXCLUDE_PRE
        row["pre_ok"] = complete
        if complete:
            f = rec["features"]
            row.update({k: float(v) for k, v in f.items()})
            row["ln_g_depth"] = float(np.log(max(f["g_depth"], 1)))
            row["ln_g_cells"] = float(np.log(max(f["g_cells"], 1)))
        rows.append(row)
    df = pd.DataFrame(rows)
    quality = {
        "n_runs": len(df),
        "n_groups": int(df["group"].nunique()),
        "positives": int(df["label"].sum()),
        "period_violations": bad_period,
        "period_exact_runs": int(df["period_exact"].sum()) if len(df) else 0,
        "n_pre_rows": int(df["pre_ok"].sum()),
        "n_pre_groups": int(df.loc[df["pre_ok"], "group"].nunique()),
    }
    return df, quality


def load_inputs(d1_manifest: Path, d3_manifest: Path, periods_path: Path):
    m1 = json.loads(Path(d1_manifest).read_text())
    m3 = json.loads(Path(d3_manifest).read_text())
    d1 = pd.read_parquet(Path(d1_manifest).parent / m1["file"])
    lines = (Path(d3_manifest).parent / m3["records"]).read_text().splitlines()
    d3 = {json.loads(x)["design"]: json.loads(x) for x in lines if x.strip()}
    periods = json.loads(Path(periods_path).read_text())["periods"]
    return d1, d3, periods, m1, m3
