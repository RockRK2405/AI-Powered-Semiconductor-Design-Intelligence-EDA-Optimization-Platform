# SiliconAI — Architecture (proposed)

**Status:** implemented through Phase 11; §6 lists the packages and the phase that built each, and §7 the deployment.
Components are created in the phase that needs them (no empty placeholder folders). Where the
built system differs from this design, the ADRs record why. In particular, the app (ADR-024) is a
single service behind FastAPI and the dashboard, built for local use only.

## 1. Principles

1. **Modular monolith.** One Python package, with clear internal boundaries. Split into services
   only for a measured reason.
2. **Data engine first.** Every model is downstream of a reproducible run registry.
3. **Leakage-safe by construction.** Every feature is tagged with the stage at which it becomes
   available. Models declare a horizon.
4. **Predictions carry uncertainty.** Every prediction object includes an interval (or
   a probability) and an `abstain` flag.
5. **Evidence is a first-class type.** Diagnostics and recommendations reference run IDs,
   metric rows or log line numbers.
6. **Untrusted inputs.** RTL and logs are data. We never execute uploaded scripts. Tools run
   through a hardened subprocess wrapper.

## 2. System context

```mermaid
flowchart LR
    U[Engineer] -->|RTL, configs, logs, test results| APP[SiliconAI]
    APP -->|scripted runs| EDA[(Open EDA tools<br/>Yosys · OpenROAD/ORFS · OpenSTA<br/>Icarus · Verilator)]
    EDA -->|metrics JSON, logs, reports| APP
    APP -->|predictions ± intervals,<br/>diagnoses, rankings, recommendations| U
```

## 3. Layered component view

```mermaid
flowchart TB
    subgraph Ingest["1 · Ingestion & validation"]
        RUN[flow_runner<br/>safe subprocess, timeouts,<br/>time -v, versions]
        PARSE[parsers<br/>METRICS2.1 JSON · Yosys stat ·<br/>OpenSTA reports · logs]
        VAL[pydantic schemas]
    end
    subgraph Store["2 · Storage"]
        DB[(SQLite run registry<br/>designs · runs · stages · artifacts)]
        PQ[(Parquet datasets<br/>content-hashed + manifest)]
        RAW[(Raw artifacts<br/>logs · reports · RTL)]
    end
    subgraph Feat["3 · Features"]
        RTLF[rtl_intelligence<br/>pyslang AST + Yosys stats]
        STAGEF[stage features<br/>tagged by availability horizon]
        LOGF[log features<br/>Drain templates · TF-IDF]
    end
    subgraph ML["4 · Model services"]
        RT[runtime_intelligence<br/>runtime/memory · progressive]
        UQ[uncertainty<br/>conformal · OOD · abstain]
        LOG[log_intelligence<br/>classifier · anomaly · evidence]
        PPA[ppa_prediction]
        VER[verification_intelligence]
        PDR[physical_design_risk]
        REG[(model registry<br/>files + metadata JSON)]
    end
    subgraph Dec["5 · Decision engine"]
        RISK[risk aggregation]
        REC[recommendations<br/>with evidence refs]
    end
    subgraph UI["6 · Interfaces"]
        API[FastAPI]
        DASH[Streamlit dashboard]
        COP[copilot<br/>tool-calling over DB]
    end
    RUN --> RAW --> PARSE --> VAL --> DB
    DB --> PQ
    PQ --> RTLF & STAGEF & LOGF
    RTLF & STAGEF --> RT & PPA & PDR
    LOGF --> LOG
    RT & PPA & PDR & LOG & VER --> UQ
    UQ --> RISK --> REC
    ML --- REG
    REC --> API --> DASH
    API --> COP
    COP -->|queries| DB
```

## 4. Core data model (SQLite, implemented in Phase 1: `src/siliconai/data/registry.py`)

| Table | Key columns |
|---|---|
| `designs` | design_id, name, platform, origin (`orfs`/`generated`/`external`), source, design_group, license |
| `runs` | run_id, design_id, config_json, config_hash, tool_image (digest), host_json, concurrency, repeat_index, injected_fault (nullable), status, exit_code, wall_s, started_at |
| `steps` | run_id, step (ORFS step, e.g. `3_3_place_gp`), stage (`synth`/`floorplan`/`place`/`cts`/`route`/`finish`/`other`), wall_s, cpu_user_s, cpu_sys_s, peak_rss_mb, metrics_json (METRICS2.1 keys), log_path |
| `log_events` | run_id, stage, line_no, template_id, severity, text_hash |
| `predictions` | pred_id, model_id, run_id, target, horizon, point, lo, hi, abstain, created_at |
| `models` | model_id, task, algo, params_json, dataset_hash, git_sha, metrics_json |

## 5. ML workflow

```mermaid
flowchart LR
    A[Run registry] --> B[Dataset build<br/>horizon-tagged features<br/>content hash]
    B --> C[Splits<br/>GroupKFold by design_group]
    C --> D[Baselines]
    C --> E[Candidate models]
    D & E --> F[Conformal calibration<br/>on held-out fold]
    F --> G[Evaluation<br/>error · coverage · width ·<br/>bootstrap CIs · error analysis]
    G --> H[Experiment record JSON<br/>params · data hash · git SHA]
    H --> I[Model registry]
```

## 6. Proposed package layout (grows phase by phase)

```
src/siliconai/
  config.py, logging_utils.py, cli.py          # Phase 1 (built)
  eda/        runner.py, orfs.py, orfs_parse.py, collect.py, host.py   # Phase 1 (built)
              warmup.py (W1 page-cache warm-up; P11-09)
  data/       registry.py, schemas.py, exchange.py (JSONL), dataset.py # Phase 1–2 (built)
  sweep/      spec.py, preflight.py, runner.py                         # Phase 2 (built)
  rtlgen/     generators.py, orfs_design.py                            # Phase 2 (built)
  uncertainty/ conformal.py                    # Phase 2 (built); ood.py folded into experiments
  runtime_intelligence/ models.py, evaluate.py, experiments.py         # Phase 2 (built)
  log_intelligence/ faults.py, corpus.py, logs.py, drain.py, rules.py, diagnose.py, triage.py, e5.py  # Phase 3 (built)
  rtl_intelligence/ inputs.py, lint.py, ast_features.py, yosys_features.py, extract.py  # Phase 4 (built)
  ppa_prediction/ table.py, models.py, experiment.py   # Phase 5 (built)
  verification_intelligence/ mutate.py, tbgen.py, sim.py, history.py, rank.py, experiment.py  # Phase 6 (built)
  physical_design_risk/ clock.py, table.py, experiment.py   # Phase 7 (built)
  decision/ simulate.py, policies.py, experiment.py, engine.py   # Phase 8 (built)
  copilot/ tools.py, agent.py, verify.py, evaluate.py   # Phase 9 (built; E10 not run)
  app/ service.py (validation, analysis, predictions, history), api.py (FastAPI)  # Phase 10 (built)
  reproduce.py (R1 record comparison, R2 run comparison)                         # Phase 11 (built)
  label_quality.py (L1 analysis, slow-start flag)                               # P11-09 (built)
dashboard/app.py (Streamlit; Analyse RTL and History tabs use app/service.py)    # Phases 2–10
sweeps/ (YAML specs)  data/ (committed results)  experiments/ (JSON records)
scripts/  tests/  docs/  research/  interview_prep/
```

This differs from the brainstorm layout in a few places. Those changes are recorded as ADRs: the shared
`eda/`, `data/` and `uncertainty/` packages replace per-module duplication.

## 7. Security model

As built (details, tests and limitations: [`docs/app.md`](docs/app.md)):

- **Uploads:**
  - RTL only (`.v`, `.sv`, `.vh`, `.svh`): bare names, UTF-8, size caps (64 files, 1 MiB each,
    8 MiB in all);
  - `` `include `` of bare names only; file-access and process system tasks refused twice;
  - never executed. Contents are not stored, only a digest. Log, report and CSV uploads were in
    the original design but are not built.
- **Tool execution:**
  - `subprocess` with an argument list, `shell=False`, a timeout and an address-space limit per
    tool;
  - a fresh working directory that holds only the staged files, and an environment allowlist;
  - no user-supplied Tcl or Yosys scripts.
  - Not yet: an OS-level sandbox (container, no network; P4-13).
- **Configs:** sweep parameters are validated against an allowlisted schema before they are
  written into ORFS config files.
- **Secrets:** environment variables only. `.env.example` is committed and `.env` is git-ignored.
  Tools never inherit API keys.
- **API:**
  - generic error messages, with details in server logs under an error id;
  - CSP on HTML reports;
  - no CORS; cross-site POSTs refused; Host allowlist; Content-Length required;
  - a concurrency cap.
  - **No authentication: both servers bind to localhost.**
- **Deployment (Phase 11, ADR-025; `docs/deploy.md`):**
  - one image, Ubuntu 24.04 pinned by digest (Yosys 0.33 and Verilator 5.020 asserted at build),
    with packages from `requirements.lock`;
  - a non-root user; under compose, a read-only root, tmpfs scratch, no capabilities,
    no-new-privileges, a PID limit, and ports published on 127.0.0.1 only;
  - build-time CA only as a BuildKit secret, so no secret is stored in a layer.
  - Not yet: egress control for the tools (P10-09, P11-08).

## 8. Risk register

| ID | Risk | Likelihood | Impact | Mitigation | Owner phase |
|---|---|---|---|---|---|
| K1 | OpenROAD not installable in cloud container | Med | High | Source build / prebuilt / your machine | 1 |
| K2 | Compute budget for D1 too large | Med | High | Pilot first; staged sweeps; small designs | 1–2 |
| K3 | Runtime label noise / contention | High | Med | Fixed concurrency; repeats; noise floor | 2 |
| K4 | Few unique designs | High | Med | Generators; CIs; explicit scope | 2 |
| K5 | Leakage via config or near-duplicate designs | Med | High | design_group hashing; leakage tests | 2 |
| K6 | Hidden prior work weakens novelty | Med | Med | Systematic search (P0-R2) | 0/2 |
| K7 | Injected faults unrealistic | High | Med | State limitation; diversify variants | 3 |
| K8 | Python 3.13 wheel gaps (SHAP, pyslang) | Low | Low | Pin 3.12 if needed | 1 |
| K9 | Scope creep | High | High | Phase gates; portfolio cut after Phase 3 | all |
| K10 | LLM cost / hallucination | Med | Med | Last; structured evidence; optional | 9 |
