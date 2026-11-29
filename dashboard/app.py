"""SiliconAI dashboard (minimal; TODO P2-09, P2-21, P3-10).

Run:  streamlit run dashboard/app.py
Data (all committed, read-only; no uploads, nothing executed; uploads arrive in Phase 10):
- runs and runtime prediction: the registry snapshot (data/d1/registry/*.jsonl), loaded into an
  in-memory SQLite registry;
- failure diagnosis: the frozen D2 v1 corpus (data/d2/d2_v1.manifest.json). Its log archives
  are checked against the manifest's SHA-256 digests and extracted with tarfile's "data" filter
  into a temporary directory. The 12 natural D1 failures (data/d2/natural/) come the same way.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

from siliconai.data.dataset import STAGES, build_table
from siliconai.data.exchange import import_jsonl
from siliconai.data.registry import Registry
from siliconai.log_intelligence.e5 import extract_archives, load_d2, load_natural
from siliconai.log_intelligence.rules import UNKNOWN
from siliconai.log_intelligence.triage import UNFAMILIAR, Triage
from siliconai.runtime_intelligence.predict import predict_unseen

DATA_DIR = Path(os.environ.get("SILICONAI_DASHBOARD_DATA", "data/d1/registry"))
D2_MANIFEST = Path(os.environ.get("SILICONAI_DASHBOARD_D2", "data/d2/d2_v1.manifest.json"))
# D2 design group of each natural failure's design, where D2 has one (as in
# scripts/exploratory_triage.py); the triage reference then leaves that group out.
NATURAL_GROUP = {"aes_": "aes", "sai_fsm_": "gen_fsm"}
AES_INCLUDE_ARTEFACT = "Can't open include file `timescale.v'"

st.set_page_config(page_title="SiliconAI", layout="wide")


@st.cache_data(show_spinner="Loading run registry…")
def load(data_dir: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    with tempfile.TemporaryDirectory() as tmp, Registry(Path(tmp) / "r.sqlite") as reg:
        import_jsonl(reg, Path(data_dir))
        runs = pd.DataFrame([dict(r) for r in reg.runs()])
        designs = pd.DataFrame([dict(d) for d in reg.designs()])
        stages = pd.DataFrame([dict(s) for s in reg.stage_summary()])
        table = build_table(reg)
    runs = runs.merge(designs, on="design_id")
    return runs, stages, table


@st.cache_data(show_spinner="Training on the other designs and calibrating…")
def cached_prediction(run_id: str, target: str, model: str, _table: pd.DataFrame) -> dict:
    return predict_unseen(_table, run_id, target, model=model)


class D2Corpus:
    """The frozen D2 v1 runs and natural failures, extracted once per server process."""

    def __init__(self, manifest: Path) -> None:
        man = json.loads(manifest.read_text())
        d2 = manifest.parent
        for name, digest in man["log_archives"].items():
            if hashlib.sha256((d2 / "logs" / name).read_bytes()).hexdigest() != digest:
                raise ValueError(f"{name} does not match the D2 manifest")
        self._tmp = tempfile.TemporaryDirectory(prefix="siliconai_d2_")  # removed on exit
        root = Path(self._tmp.name)
        logs = extract_archives(sorted((d2 / "logs").glob("*.tar.gz")), root / "d2")
        self.hash = man["content_hash"]
        self.runs = {r.run_id: r for r in load_d2(d2 / man["records"], logs)}
        nat = extract_archives([d2 / "natural" / "natural_logs.tar.gz"], root / "nat")
        self.natural = load_natural(d2 / "natural" / "natural_labels.yaml", nat)
        self.clean = [r for r in self.runs.values() if r.cls == "none" and r.status == "success"]
        # Known corpus defect (docs/results_d2.md §3, fixed for future corpora in P3-11): these
        # aes injections broke a relative `include, so the real failure is a missing include.
        self.include_artefacts = {
            r.run_id
            for r in self.runs.values()
            if r.group == "aes" and any(AES_INCLUDE_ARTEFACT in ln.text for ln in r.lines)
        }


@st.cache_resource(show_spinner="Verifying and extracting the D2 log corpus…")
def load_d2_corpus(manifest: str) -> D2Corpus:
    return D2Corpus(Path(manifest))


@st.cache_resource(show_spinner="Learning templates of the successful reference runs…")
def triage_without(group: str | None, manifest: str) -> Triage:
    corpus = load_d2_corpus(manifest)
    return Triage([r.lines for r in corpus.clean if r.group != group])


def natural_group(run_id: str) -> str | None:
    return next((g for p, g in NATURAL_GROUP.items() if run_id.startswith(p)), None)


def fmt_seconds(s: float) -> str:
    return f"{s:,.0f} s" if s < 600 else f"{s / 60:,.1f} min"


st.title("SiliconAI · open-flow run intelligence")
st.caption(
    "Real OpenROAD-flow-scripts runs on one 4-vCPU VM, pinned ORFS image. "
    "Prototype (Phases 2–3): every number comes from committed runs; no claims beyond them."
)
if not (DATA_DIR / "runs.jsonl").exists():
    st.error(f"No registry snapshot at {DATA_DIR}. Run `siliconai export --out {DATA_DIR}`.")
    st.stop()

runs, stages, table = load(str(DATA_DIR))
tab_runs, tab_predict, tab_diag = st.tabs(
    ["Runs", "Predict an unseen design", "Diagnose a failed run"]
)

with tab_runs:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Runs", len(runs))
    c2.metric("Successful", int((runs["status"] == "success").sum()))
    c3.metric("Designs", runs["design_id"].nunique())
    c4.metric("Design groups", runs["design_group"].nunique())

    plats = sorted(runs["platform"].unique())
    pick = st.multiselect("Platform", plats, default=plats)
    view = runs[runs["platform"].isin(pick)][
        ["run_id", "design_id", "platform", "origin", "design_group", "status", "wall_s"]
    ].sort_values("run_id")
    st.dataframe(view, hide_index=True)

    run_id = st.selectbox("Per-stage cost of run", view["run_id"].tolist())
    one = stages[stages["run_id"] == run_id].set_index("stage")
    one = one.reindex([s for s in (*STAGES, "other") if s in one.index])
    left, right = st.columns([3, 2])
    left.bar_chart(one["wall_s"], y_label="wall time (s)", x_label="stage")
    right.dataframe(
        one[["wall_s", "cpu_s", "peak_rss_mb"]]
        .round(1)
        .rename(columns={"wall_s": "wall s", "cpu_s": "CPU s", "peak_rss_mb": "peak MB"}),
    )


def predict_tab() -> None:
    st.write(
        "Pick a run. The model is trained **without that run's design group** (same RTL on any "
        "platform, or the same generator family), using only information available after "
        "synthesis. The 90% interval uses group-aware conformal calibration."
    )
    targets = {"Total flow wall time": "y__total__ln_wall", "Route wall time": "y__route__ln_wall"}
    label = st.radio("Target", list(targets), horizontal=True)
    target = targets[label]
    candidates = table.loc[table[target].notna(), "meta__run_id"].tolist()
    if table["meta__design_group"].nunique() < 3 or not candidates:
        st.info("Not enough design groups collected yet.")
        return
    run_choice = st.selectbox("Run", candidates)

    def show(res: dict) -> None:
        a, b, c = st.columns(3)
        a.metric("Predicted", fmt_seconds(res["point"]))
        b.metric("90% interval", f"{fmt_seconds(res['lo'])} – {fmt_seconds(res['hi'])}")
        c.metric(
            "Actual (measured)",
            fmt_seconds(res["actual"]),
            delta="inside interval" if res["covered"] else "outside interval",
            delta_color="off" if res["covered"] else "inverse",
        )

    try:
        ref = cached_prediction(run_choice, target, "b1", table)
    except ValueError as exc:
        st.warning(str(exc))
        return
    st.subheader("Reference: log-linear baseline (B1)")
    st.caption("ln(time) = a + b·ln(synthesis cells) + platform offset.")
    show(ref)
    with st.expander("Experimental: residual hybrid (B1 + gradient boosting on its residuals)"):
        st.caption(
            "Lowest error of the models tried on D1 v2's new rows (route MAE 0.537 vs B1 0.673), "
            "but the difference was not significant (9 design groups). Shown for comparison "
            "only; the reference prediction above is the one to use."
        )
        try:
            show(cached_prediction(run_choice, target, "hybrid", table))
        except ValueError as exc:
            st.warning(str(exc))
    st.caption(
        f"Held-out group: `{ref['held_out_group']}` · trained on {ref['train_groups']} other "
        "groups · horizon: after synthesis · intervals: group out-of-fold conformal "
        "calibration, for each model on its own errors. Coverage across all runs is evaluated "
        "in E3/E1b (docs/experiments.md); a single run inside or outside its interval says little."
    )
    st.info(
        "No runtime model has yet been shown to beat a simple log-linear baseline (cells + "
        "platform) on unseen designs: it won on D1 v1, and on D1 v2 no difference was "
        "significant. Group-aware 90% intervals stay close to their coverage. See "
        "docs/results_d1_v1.md and docs/results_d1_v2.md."
    )


def diagnose_tab() -> None:
    st.write(
        "Rules first, then novelty. If a keyword rule matches, its class is the diagnosis and "
        "the line that triggered it is the evidence. If none matches, nothing guesses a class: "
        "the run is compared with successful runs of **other** design groups and is marked "
        "*unfamiliar* if more of its lines are unlike them than for any of those runs."
    )
    if not D2_MANIFEST.exists():
        st.info(f"No D2 corpus at {D2_MANIFEST}.")
        return
    try:
        corpus = load_d2_corpus(str(D2_MANIFEST))
    except (OSError, ValueError, KeyError) as exc:
        st.error(f"Could not load the D2 corpus: {type(exc).__name__}.")
        return
    source = st.radio("Runs", ["Injected faults (D2 v1)", "Natural failures (D1)"], horizontal=True)
    if source.startswith("Injected"):
        failed = sorted(
            (r for r in corpus.runs.values() if r.status in ("failed", "timeout")),
            key=lambda r: (r.group, r.cls, r.variant),
        )
        labels = {f"{r.group} · {r.cls}/{r.variant}": r.run_id for r in failed}
        pick = st.selectbox("Run", list(labels))
        run = corpus.runs[labels[pick]]
        truth, group, lines = f"{run.cls} (injected: {run.variant})", run.group, run.lines
        if run.run_id in corpus.include_artefacts:
            st.warning(
                "Known corpus defect (docs/results_d2.md §3): this injection broke a relative "
                "`include` in aes, so the run really failed on a missing include before reaching "
                "the injected error. Here the diagnosis is right and the injected label is not."
            )
    else:
        pick = st.selectbox("Run", sorted(corpus.natural))
        label, lines = corpus.natural[pick]
        truth, group = f"{label} (read from the log)", natural_group(pick)
    d = triage_without(group, str(D2_MANIFEST)).diagnose(lines)

    a, b, c = st.columns(3)
    verdict_text = {UNFAMILIAR: "unfamiliar", UNKNOWN: "unknown"}.get(d.verdict, d.verdict)
    a.metric("Diagnosis", verdict_text, help="rule" if d.method == "rule" else "no rule matched")
    b.metric("Novelty", f"{d.novelty:.1%}", help="share of lines unlike any reference run")
    c.metric("Threshold", f"{d.threshold:.1%}", help="largest novelty of a reference run")
    st.caption(
        f"True label: {truth} · method: {d.method} · reference: {d.n_reference} successful D2 "
        f"runs" + (f", design group `{group}` left out" if group else "")
    )
    for note in d.notes:
        st.write(note)
    if d.evidence:
        st.write("**Evidence**")
        st.code("\n".join(f"{ln.source}:{ln.no}: {ln.text}" for ln in d.evidence), language=None)
    st.info(
        "Measured on D2 v1 (docs/results_d2.md): the keyword rules reach macro-F1 0.970 on "
        "unseen designs, and their trigger line names the root cause in 95% of runs; no "
        "learned classifier came close. Novelty separates failed from clean runs with AUROC "
        "0.81. The unfamiliar threshold and evidence rule were chosen after seeing D2 v1 and "
        "are not validated: on D2 v1 they flag all 7 runs the rules miss and 1 of 13 clean runs "
        "(scripts/exploratory_triage.py)."
    )


with tab_predict:
    predict_tab()

with tab_diag:
    diagnose_tab()
