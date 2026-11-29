# SiliconAI

**AI-Powered Semiconductor Design Intelligence & EDA Optimization Platform**

> **Project status: Phase 10 (unified app) built for local, single-user use. The Phase 9 copilot's evaluation is pre-registered but not run (no paid API calls approved). Awaiting review.**
> - Phase 1 delivered a hardened EDA runner, a digest-pinned ORFS Docker wrapper, parsers, a SQLite run registry and a measured pilot ([`data/pilot_phase1/`](data/pilot_phase1/)).
> - Phase 2 collected dataset D1 v1: 175 successful real ORFS runs, 16 design groups, 5 platforms.
> - Phase 2 then ran the pre-registered experiments E1–E4 ([`docs/experiments.md`](docs/experiments.md)). **Results ([`docs/results_d1_v1.md`](docs/results_d1_v1.md)):**
>   - On unseen designs a log-linear baseline beats gradient boosting for route and total runtime (H1 not supported).
>   - For a 90% target, group-aware conformal intervals reach 92–94% coverage on unseen designs, where naive conformal drops to 53–57% (H3 supported).
>   - H2 and H4 are not supported on this data.
> - A pre-registered follow-up (E1b) collected D1 v2, which adds 179 new runs and fills the platform × size gap. **Results ([`docs/results_d1_v2.md`](docs/results_d1_v2.md)):**
>   - On the new rows, a residual hybrid (B1 + gradient boosting on its residuals) has the lowest error. Against B1, ΔMAE is −0.135 on both endpoints, but the CIs include 0, so H1b is not supported.
>   - The D1 v1 ordering "B1 beats HGB" did not repeat either.
>   - So far no runtime model has been shown to beat the log-linear baseline on unseen design groups. The limiting factor is the number of design groups.
>
> **Phase 3: log diagnosis.**
> - Built fault injectors and a labelled corpus, D2: 333 real ORFS runs, 295 labelled failures in 8 classes, 13 design groups.
> - Ran the pre-registered experiment E5. **Results ([`docs/results_d2.md`](docs/results_d2.md)):**
>   - Keyword rules written from one development design reach macro-F1 0.970 on unseen designs.
>   - A Drain-template + logistic-regression classifier reaches 0.869 on unseen designs and 0.521 on unseen fault variants. Both differences are significant, so H5 is not supported, and reversed.
>   - The rules' trigger line names the root cause in 95% of runs.
>   - What the learned side does well is anomaly detection: template novelty separates failed from clean runs with AUROC 0.81.
>   - A post-hoc analysis shows why the classifier loses: it learned which stage a run reached, not what went wrong.
>
> **Consolidation round:** the prototype dashboard now
> - predicts runtime with the log-linear baseline as the reference, and shows the hybrid as experimental;
> - diagnoses failed runs rules first. Runs no rule explains are flagged *unfamiliar* instead of being given a guessed class.
>
> **Phase 4: RTL intelligence** ([`docs/results_rtl.md`](docs/results_rtl.md)).
> - The pipeline is a Verilator lint gate, then source-level features (pyslang), then hardware-level features (Yosys). Uploaded RTL is treated as untrusted.
> - **On 7 hand-checked designs, all 245 hand-counted values match.** The answer key was committed before the extractor existed.
> - On D1 v2 the extractor completes on 32 of 34 designs.
> - The technology-independent cell count tracks real ORFS synthesis results with Spearman 0.965.
> - On real designs the AST and Yosys counts disagree in documented ways: removed constant flops, inferred ROMs, arrays turned into registers. So both feature families are kept.
>
> **Phase 5: PPA baseline** ([`docs/results_ppa.md`](docs/results_ppa.md)).
> - Pre-registered E6: does a model using all RTL features beat a two-term log-linear baseline (Yosys generic cell count + platform) at predicting post-synthesis area on unseen designs? **No.** ΔMAE −0.022, CI [−0.167, +0.101].
> - The baseline alone has a median error of 25.5%. Pure tree models are significantly worse.
> - On real designs the baseline beats the learned hybrid outright.
> - The one lead is power, where structural features did help. It was a secondary target, so it needs its own pre-registered test.
>
> **Phase 6: verification intelligence** ([`docs/results_verification.md`](docs/results_verification.md)).
> - Built a mutation harness and a *simulated* regression history, D4: 16 designs, 528 commits, 6,161 Icarus test runs.
> - Pre-registered E7: does a learned ranker order failing tests earlier than a coverage+history heuristic? **No.** The heuristic is significantly better (ΔAPFD −0.013 [−0.024, −0.001]).
> - Failure history is the useful signal: +0.10 APFD over random overall, and about +0.25 where failures are sparse.
> - Most bugs fail most tests in this benchmark, which compresses all differences. That is documented as its main limitation.
>
> **Phase 7: physical-design risk** ([`docs/results_timing_risk.md`](docs/results_timing_risk.md)).
> - D1 supports only one risk label: signoff setup violation, in 115 of 354 runs. Hold and DRC violations and run failures are too rare to model.
> - Pre-registered E8:
>   - **Before the run**, a model on RTL depth and clock period beats the platform base rate. But the label turned out to follow design origin almost exactly (ORFS designs always fail, generated designs pass), so this says nothing about RTL-based timing prediction yet.
>   - **After floorplan**, the sign of the floorplan slack already predicts signoff violations correctly in 98% of runs, and calibrated models do not beat it.
>
> **Phase 8: decision engine** ([`docs/results_decision.md`](docs/results_decision.md)).
> - Pre-registered E9: a simulated batch scheduler on held-out designs. Requesting memory and time at calibrated upper bounds costs 1.74× the oracle, against 2.15× for a static per-platform policy (significant).
> - The engine (`siliconai advise`) turns only the validated parts into recommendations. Each one says whether it is observed, predicted, recommended or an abstention, and cites the model, the dataset and the experiment behind it.
>
> **Phase 9: copilot** ([`docs/copilot.md`](docs/copilot.md)).
> - A Claude tool-use agent (`claude-opus-5-5`) that answers only from SiliconAI's own data. Every sentence carries a tag and citations, which plain code then checks: the citations must exist, and the numbers must match.
> - It comes with a 44-question gold set generated from the data. It is tested end to end with a stub model.
> - The real evaluation (E10) is pre-registered and waiting for an API budget.
>
> **Phase 10: unified app** ([`docs/app.md`](docs/app.md)).
> - Upload Verilog, through the API (`siliconai serve`) or the dashboard. You get a lint verdict, features, and memory, time and area predictions with intervals and evidence before any flow runs, plus a stored HTML/JSON report.
> - Outside the training support, all three predictions abstain.
> - Uploads are treated as hostile: type, size and include checks; file-access system tasks refused; no execution; tools with timeouts and memory caps; generic errors; defences against cross-site and DNS-rebinding requests to the local server.
> - **Local-only:** there is no authentication, TLS or OS-level sandbox yet. These are listed as limitations.

## What this project is

SiliconAI is a planned intelligence layer on top of an **open-source RTL-to-GDS flow**
(Yosys, OpenROAD/OpenSTA, Icarus/Verilator). It aims to:

- predict **per-stage runtime and peak memory** of EDA runs *before* they run, with
  **calibrated uncertainty** and the option to abstain;
- predict outcome risk (timing failure, DRC violations, run failure);
- diagnose failed runs from their logs, linking each diagnosis to the log lines that
  support it;
- extract RTL features and provide a reproducible PPA baseline;
- prioritize verification regression tests;
- combine all of this into evidence-grounded recommendations and, eventually, a copilot.

## Research contribution (approved direction; first results in)

*Uncertainty-aware, cross-stage prediction of open-flow cost and risk, evaluated on unseen
designs*, plus a **fault-injected, labelled corpus of open-EDA failure logs**. See
[`research/04_novelty_analysis.md`](research/04_novelty_analysis.md) for the hypotheses
(H1–H5) and for what would falsify them. We do not claim this is "first": a systematic
literature check is still in progress.

## RTL features (Phase 4)

```bash
pip install -e ".[rtl]"            # pyslang; Yosys and Verilator from your package manager
siliconai rtl tests/data/rtl/alu_case.sv --top alu_case
```

The command prints one JSON report with four parts:
- the lint verdict and messages;
- the `ast_*` features (pyslang);
- the `y_*` features (Yosys coarse cells, flip-flops, RAM/ROM, FSMs, hierarchy);
- the `g_*` features (generic-synthesis size).

Feature definitions: [`docs/rtl_features.md`](docs/rtl_features.md).

## Recommendations (Phase 8)

```bash
siliconai advise --platform sky130hd --synth-cells 20000 --floorplan-wns -0.2 --period 4.0
```

The command prints JSON recommendations: a memory request, a time limit, and the timing risk
after floorplan. Each comes with its status and evidence. See
[`docs/results_decision.md`](docs/results_decision.md).

## App: API and dashboard (Phase 10)

The analysis needs Yosys and Verilator on `PATH`.

```bash
pip install -e ".[rtl,app,dashboard]"
```

Start the HTTP API on 127.0.0.1:8000 (`/docs` for the interactive API):

```bash
siliconai serve
```

Start the dashboard on 127.0.0.1:8501:

```bash
streamlit run dashboard/app.py
```

The dashboard has five tabs:

- **Runs**, **Predict an unseen design** and **Diagnose a failed run** read the committed data:
  the D1 registry snapshot and the frozen D2 v1 corpus.
- **Analyse RTL** and **History** share the API's service: upload RTL, get predictions and a
  report, and reopen past analyses.

Endpoints, report format, configuration, security measures and **security limitations** are in
[`docs/app.md`](docs/app.md).

![Analyse RTL: lint pass, memory and time requests with intervals, area estimate, notes and an HTML report download](docs/img/dashboard_analyse.png)

| Predict an unseen design | Diagnose a failed run |
|---|---|
| ![Runtime prediction: B1 reference with a 90% interval, hybrid as experimental](docs/img/dashboard_predict.png) | ![Diagnosis of an injected syntax error on the SYN frontend: no rule matched, flagged unfamiliar, with the compiler error line as evidence](docs/img/dashboard_diagnose.png) |

## Quickstart (Phase 1)

Requirements: Linux, Python ≥ 3.11, Docker with a running daemon, GNU `time`.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
docker pull openroad/orfs@sha256:620c13d94b80290ccaa6d6d7fbaef9632bdb06ba7e6aedb88da845159b840c09
siliconai doctor                     # check toolchain
siliconai orfs-run --design-config ./designs/nangate45/gcd/config.mk   # ~1 min
siliconai runs                       # per-stage wall time / CPU / peak memory
pytest -q                            # unit + (if image present) end-to-end tests
```

Set `SILICONAI_ORFS_IMAGE` to the digest above to reproduce our tool versions exactly
(see `.env.example`).

## Repository map (current)

| File | Contents |
|---|---|
| [`PLAN.md`](PLAN.md) | Master plan: vision, strategy, roadmap, risks |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Proposed architecture, data model, security model |
| [`DECISIONS.md`](DECISIONS.md) | Architecture decision records |
| [`PROGRESS.md`](PROGRESS.md) / [`TODO.md`](TODO.md) | Progress log and backlog |
| [`research/`](research/) | Literature review, existing solutions, gaps, novelty, datasets, toolchain, feasibility, references |
| [`src/siliconai/`](src/siliconai/) | Package: `eda/` (runner, ORFS wrapper, parsers), `data/` (registry, JSONL exchange, dataset), `sweep/`, `rtlgen/`, `uncertainty/`, `runtime_intelligence/`, `log_intelligence/` (fault injection, Drain, diagnosis, E5), `rtl_intelligence/` (input staging, lint gate, pyslang and Yosys features), `ppa_prediction/` (E6), `verification_intelligence/` (mutation harness, D4, E7), `physical_design_risk/` (E8), `decision/` (scheduler simulation, E9, recommendation engine), `copilot/` (tools, agent loop, citation verifier), `app/` (shared service, FastAPI API, history), `cli.py` |
| [`tests/`](tests/) | Unit tests + EDA integration tests (marker `eda`); `tests/data/rtl/` holds the hand-checked RTL designs and their answer key |
| [`sweeps/`](sweeps/) | Sweep specs for datasets D1 and D2 |
| [`docs/experiments.md`](docs/experiments.md) | Pre-registered protocols for E1–E5 |
| [`docs/results_d2.md`](docs/results_d2.md) | E5 (log diagnosis) results on D2 v1 |
| [`docs/rtl_features.md`](docs/rtl_features.md) / [`docs/results_rtl.md`](docs/results_rtl.md) | RTL feature definitions; Phase 4 validation results |
| [`docs/results_ppa.md`](docs/results_ppa.md) | E6 (PPA from RTL features) results |
| [`docs/results_verification.md`](docs/results_verification.md) | E7 (test prioritisation on the simulated history D4) results |
| [`docs/results_timing_risk.md`](docs/results_timing_risk.md) | E8 (signoff timing risk) results |
| [`docs/results_decision.md`](docs/results_decision.md) | E9 (simulated scheduling) and the decision engine |
| [`docs/copilot.md`](docs/copilot.md) | The copilot: design, how to run it, E10 status |
| [`docs/app.md`](docs/app.md) | The app: running it, endpoints, reports, configuration, security measures and limitations |
| [`dashboard/`](dashboard/), [`.streamlit/`](.streamlit/) | Streamlit dashboard and its secure defaults (localhost, upload cap) |
| [`docs/results_d1_v1.md`](docs/results_d1_v1.md) / [`experiments/`](experiments/) | E1–E4 results on D1 v1 and the raw experiment records |
| [`data/d1/`](data/d1/) | D1 run registry (JSONL), per-chunk logs, frozen `d1_v1.parquet` + manifest, `corrections.jsonl` |
| [`data/d3/`](data/d3/) | RTL feature table for the D1 v2 designs, frozen as D3 v1 (`d3_v1.manifest.json`; ORFS RTL itself is not committed) |
| [`data/copilot/`](data/copilot/) | Copilot gold question set (generated from committed data) |
| [`data/d4/`](data/d4/) | D4 v1: simulated mutation-based regression history per design (frozen manifest; ORFS RTL not committed) |
| [`data/d2/`](data/d2/) | D2 fault-injection corpus: run records, per-chunk logs, frozen manifest; dev-design probes; natural D1 failures with labels |
| [`scripts/`](scripts/) | Pilot, probe, chunk runner, dataset freeze, experiment runner |
| [`data/pilot_phase1/`](data/pilot_phase1/) | Measured pilot results (CSV + report), regenerable with `scripts/pilot_report.py` |
| [`interview_prep/`](interview_prep/) | Explanations grounded in what is actually built |

## Principles

Real tool outputs over synthetic labels · baselines and group-aware splits ·
calibrated uncertainty · evidence-linked diagnostics · honest limitations.

## License

MIT. See [`LICENSE`](LICENSE). ORFS designs and PDKs used in experiments keep their own licenses
(tracked per design, TODO P0-R4).
