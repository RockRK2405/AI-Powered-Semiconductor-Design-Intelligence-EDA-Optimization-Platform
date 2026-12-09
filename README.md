# SiliconAI

**AI-Powered Semiconductor Design Intelligence & EDA Optimization Platform**

SiliconAI is a machine-learning layer on top of an open-source RTL-to-GDS flow
([OpenROAD-flow-scripts](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts), Yosys,
Verilator, Icarus). Before a run, it predicts how much memory and time the run will need and what
area the design will take, with calibrated intervals and with abstention outside its evidence.
After a run, it diagnoses failures from the logs and points to the lines that support each
diagnosis. Every model was tested on design families it had never seen, against a simple baseline,
under a protocol written before the data existed.

**Project site (results and documentation, read-only):** https://siliconai.vercel.app

> **Status: complete through Phase 11 (deployment and validation).**
> - The app runs locally in a hardened container.
> - Reproduction from a fresh clone passed:
>   - R1: all 10 experiment records regenerated with every value identical.
>   - R2: six real flow runs regenerated with identical results.
>
>   See [`docs/results_reproduction.md`](docs/results_reproduction.md).
> - The copilot's evaluation (E10) is pre-registered but not run, because no API budget has been
>   approved.

![Analyse RTL: lint pass, memory and time requests with intervals, area estimate, notes and an HTML report download](docs/img/dashboard_analyse.png)

## Results at a glance

All data comes from real tool runs on one 4-vCPU VM type, with the ORFS image pinned by digest.
"Unseen designs" means leave-one-design-group-out: no variant of a test design was seen in
training. Negative results are reported as such.

| Experiment (protocol) | Question | Result |
|---|---|---|
| **E1** / H1 ([results](docs/results_d1_v1.md)) | Does gradient boosting beat a log-linear baseline at predicting stage runtime on unseen designs? (D1 v1: 175 runs, 16 groups, 5 platforms) | **No.** The two-term baseline is better for route and total time |
| **E2** / H2 | Does observing more flow stages improve the prediction of the rest? | **No** |
| **E3** / H3 | Are conformal intervals valid on unseen designs? | **Yes.** Group-aware calibration gives 92–94% coverage for a 90% target, where naive conformal gives 53–57% |
| **E4** / H4 | Does abstaining on out-of-distribution inputs avoid large errors? | **No** |
| **E1b** / H1b ([results](docs/results_d1_v2.md)) | Does a residual hybrid beat the baseline on 179 new runs? | **Not significant:** lowest error (ΔMAE −0.135), but the CI includes 0 |
| **E5** / H5 ([results](docs/results_d2.md)) | Does a learned log classifier beat keyword rules? (D2: 295 injected failures, 8 classes) | **No, reversed:** rules 0.970 vs 0.869 macro-F1. Template novelty flags failed runs with AUROC 0.81 |
| RTL features ([results](docs/results_rtl.md)) | Is the pyslang + Yosys feature extractor right? | All **245/245** hand-counted values match. The answer key was committed before the code |
| **E6** / H6 ([results](docs/results_ppa.md)) | Do RTL features beat a cell-count baseline for post-synthesis area? | **No:** ΔMAE −0.022 [−0.167, +0.101]. The baseline's median error is 25.5% |
| **E7** / H7 ([results](docs/results_verification.md)) | Does a learned test ranker beat coverage + history? (D4, simulated) | **No:** the heuristic is better, ΔAPFD −0.013 [−0.024, −0.001] |
| **E8** / H8 ([results](docs/results_timing_risk.md)) | Can signoff timing failure be predicted before the run, or after floorplan? | **Before the run:** passes, but the label follows design origin, so it is not evidence. **After floorplan:** the slack sign alone is right 98% of the time; models don't beat it |
| **E9** / H9 ([results](docs/results_decision.md)) | Do calibrated resource requests beat a static policy in a simulated scheduler? | **Yes:** 1.74× the oracle's cost vs 2.15×, on 18 held-out groups |
| **E10** / H10 ([protocol](docs/copilot.md)) | Does the evidence-tagged copilot answer a 44-question gold set accurately and with grounding? | **Not run** (needs an approved API budget) |
| **R1, R2** ([results](docs/results_reproduction.md)) | Do the records regenerate from a fresh clone? Do D1 runs regenerate? | **R2 passes:** 6 regenerated flow runs have identical results (0 differences in 5,302 values), with runtime labels 6% off (median). **R1 passes:** all 10 records regenerate with every value identical (19,057 values). On CPUs without AVX-512, one secondary E8 value differs in the 5th decimal |
| **L1–L4** ([results](docs/results_label_quality.md)) | Why were a few runtime labels up to 2× too large, and does it change any result? | **Not a cold page cache** (L1, not supported). **A slow first read after a VM boot:** the first run's unwarmed steps took +5.5 s and +5.1 s on two boots (L2a, L3a). **A warm-up removes it** for the tools it reads, +0.3 s (L3b), so sweeps now warm up by default. **A flag based on idle time** (wall − CPU) finds affected runs at any step, validated on unseen runs (L4): 4 of 372 D1 runs. Removing them changes neither pre-registered hypothesis (H1, H1b); one secondary target at the boundary flips, which shows how fragile such verdicts are |

Protocols for all of these: [`docs/experiments.md`](docs/experiments.md).

## Try it

The only requirement is Docker with compose. Both servers listen on 127.0.0.1 only.

```bash
docker compose up -d --build
```

- Dashboard: <http://127.0.0.1:8501>.
- API: <http://127.0.0.1:8000/docs>.

`scripts/demo.sh` starts the same stack and runs a short demo: an analysis, an abstention and two
refused attacks. It is walked through in [`docs/demo.md`](docs/demo.md).

```bash
scripts/demo.sh
```

The image is described in [`docs/deploy.md`](docs/deploy.md): the pinned toolchain, the hardening
and the remaining limitations.

| Predict an unseen design | Diagnose a failed run |
|---|---|
| ![Runtime prediction: B1 reference with a 90% interval, hybrid as experimental](docs/img/dashboard_predict.png) | ![Diagnosis of an injected syntax error on the SYN frontend: no rule matched, flagged unfamiliar, with the compiler error line as evidence](docs/img/dashboard_diagnose.png) |

### Without Docker

You need Python ≥ 3.11, plus Yosys and Verilator on `PATH` (Ubuntu 24.04:
`apt-get install yosys verilator`).

```bash
pip install -e ".[rtl,app,dashboard]"
```

| Command | What it does |
|---|---|
| `siliconai serve` | HTTP API on 127.0.0.1:8000 ([`docs/app.md`](docs/app.md)) |
| `streamlit run dashboard/app.py` | the dashboard on 127.0.0.1:8501 |
| `siliconai rtl design.sv --top top` | lint gate and RTL features as JSON ([`docs/rtl_features.md`](docs/rtl_features.md)) |
| `siliconai advise --platform sky130hd --synth-cells 20000 --floorplan-wns -0.2 --period 4.0` | evidence-tagged resource and timing recommendations |
| `siliconai ask "…"` | the copilot. **It calls a paid API** ([`docs/copilot.md`](docs/copilot.md)) |

Generating new data needs Docker and the ORFS image `openroad/orfs@sha256:620c13d9…`
(`siliconai doctor`, `siliconai sweep`; see [`sweeps/`](sweeps/)). Before each platform's first
run, `siliconai sweep` reads that platform's tool and platform files. This keeps the first run
after a reboot from inflating its runtime labels
([`docs/results_label_quality.md`](docs/results_label_quality.md)).

## Reproduce the results

Every number above comes from a JSON record in [`experiments/`](experiments/), written by a script
from a frozen, hash-checked dataset in [`data/`](data/). `scripts/reproduce.py` re-runs each
experiment and compares its new record with the committed one, leaf by leaf.

E7, E8 and E9 take under a minute, and CI runs them on every push:

```bash
docker run --rm -v "$PWD:/work" -w /work -e PYTHONPATH=/work/src -e HOME=/tmp --user "$(id -u):$(id -g)" siliconai:local python scripts/reproduce.py --only e7,e8,e9
```

The full set takes 3–4 hours on 4 vCPUs (3.7 h in R1): leave out `--only`. On a CPU without AVX-512, one E8 value
differs in the 5th decimal because of CPU-dependent floating-point code paths. To accept the
documented values, add `--known-differences experiments/reproduction/known_differences.json`.

Regenerating six real D1 runs with the pinned ORFS image and re-running E1 on them takes one
command:

```bash
scripts/reproduce_mini_d1.sh
```

Procedure and results: [`docs/deploy.md`](docs/deploy.md) and
[`docs/results_reproduction.md`](docs/results_reproduction.md).

## How it is built

- **Data engine:**
  - a hardened subprocess runner (no shell, timeouts, rlimits);
  - a digest-pinned ORFS Docker wrapper, METRICS2.1 parsers and a SQLite run registry;
  - resumable sweeps and RTL generators.
  - Datasets: D1 (354 runs, 18 design groups, 5 platforms), D2 (fault-injected failure logs),
    D3 (RTL features) and D4 (simulated regressions). Each is frozen with a content hash.
- **Models:**
  - log-linear baselines, gradient boosting and residual hybrids;
  - group-aware split-conformal intervals;
  - Drain log templates, keyword rules and a novelty score;
  - each evaluated with leave-one-design-group-out and group bootstrap CIs.
- **Decision engine:** only validated components become recommendations. Each is tagged
  OBSERVED, PREDICTED, RECOMMENDED or ABSTAIN, and cites its model, dataset hash, experiment and
  ADR.
- **App:** one service behind a FastAPI API and a Streamlit dashboard. It takes untrusted RTL and
  returns lint, features and predictions. [`docs/app.md`](docs/app.md) lists its security
  measures and limitations.
- **Copilot:** a Claude tool-use loop over read-only tools. Its citations and numbers are checked
  by code.

Details: [`ARCHITECTURE.md`](ARCHITECTURE.md) and the decision records in
[`DECISIONS.md`](DECISIONS.md) (ADR-001…026).

## Security in one paragraph

**Uploaded RTL is treated as hostile.** The checks run before any tool:
- types, names and sizes are restricted;
- `` `include `` is limited to bare file names;
- file-access system tasks are refused twice, lexically and after preprocessing.

Nothing uploaded is executed. Each tool runs without a shell, in a private directory, with a
timeout, a memory cap and an allowlisted environment.

The API:
- returns generic errors;
- serves HTML reports under a strict CSP;
- refuses cross-site POSTs, unknown Host headers (DNS rebinding) and uploads without a declared
  length;
- caps concurrent analyses.

The container runs as a non-root user, on a read-only root filesystem, without capabilities.

**There is no authentication, TLS, rate limiting or network sandbox for the tools.** So
everything binds to 127.0.0.1. See the limitations in [`docs/app.md`](docs/app.md) and
[`docs/deploy.md`](docs/deploy.md).

## Repository map

| Path | Contents |
|---|---|
| [`PLAN.md`](PLAN.md), [`ARCHITECTURE.md`](ARCHITECTURE.md), [`DECISIONS.md`](DECISIONS.md) | Plan, architecture, decision records |
| [`PROGRESS.md`](PROGRESS.md), [`TODO.md`](TODO.md) | Progress log per phase; backlog with stable IDs |
| [`research/`](research/) | Literature review, gaps, novelty, datasets, toolchain, references |
| [`src/siliconai/`](src/siliconai/) | `eda/`, `data/`, `sweep/`, `rtlgen/`, `uncertainty/`, `runtime_intelligence/`, `log_intelligence/`, `rtl_intelligence/`, `ppa_prediction/`, `verification_intelligence/`, `physical_design_risk/`, `decision/`, `copilot/`, `app/`, `reproduce.py`, `label_quality.py`, `cli.py` |
| [`dashboard/`](dashboard/), [`.streamlit/`](.streamlit/) | Streamlit dashboard and its secure defaults |
| [`docs/`](docs/) | Protocols (`experiments.md`), one results file per experiment, `app.md`, `deploy.md`, `demo.md`, `copilot.md`, `rtl_features.md` |
| [`experiments/`](experiments/) | The JSON record behind every reported number |
| [`data/`](data/) | D1 registry snapshot and frozen tables, D2 corpus, D3 features, D4 histories, the copilot gold set |
| [`sweeps/`](sweeps/), [`scripts/`](scripts/) | Sweep specs; collection, freezing, experiment, reproduction and demo scripts |
| [`tests/`](tests/) | Unit, integration (`eda` marker) and security tests; hand-checked RTL with its answer key |
| `Dockerfile`, `compose.yaml`, `requirements.lock` | The pinned image and its hardened local deployment |
| [`interview_prep/`](interview_prep/) | Explanations grounded in what is actually built |

## Principles

Real tool outputs over synthetic labels · baselines and group-aware splits · pre-registered
protocols · calibrated uncertainty and abstention · evidence-linked outputs · honest limitations.

## License

MIT. See [`LICENSE`](LICENSE). ORFS designs and PDKs used in experiments keep their own licenses
(tracked per design, TODO P0-R4).
