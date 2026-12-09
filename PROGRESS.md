# Progress Log

## Phase 0 — Research & Strategy

- **Status:** Complete. Strategy approved by you on 2026-11-24 (ADR-002…008 accepted).
- **Completed tasks**
  - Inspected workspace. The repository was renamed from `AI-Driven-RTL-Optimization-PPA-Prediction-Framework`
    to `AI-Powered-Semiconductor-Design-Intelligence-EDA-Optimization-Platform`; both were empty.
  - Checked the environment: Python 3.13.18, 4 vCPU, 15 GB RAM, no GPU, Docker CLI without a daemon,
    no EDA tools installed. apt offers yosys 0.33, iverilog 12.0, verilator 5.020; no opensta.
    The scikit-learn 1.9.1 wheel for cp313 is available.
  - Web research: about 35 verified sources across ML-for-EDA surveys, datasets, RTL→PPA,
    physical-design prediction, flow tuning, runtime prediction, logs, verification, LLMs and UQ.
  - Wrote `research/01–08`, `PLAN.md`, `ARCHITECTURE.md`, `DECISIONS.md`, `TODO.md`, `README.md`.
- **Implemented features:** none (by design: Phase 0 has no implementation).
- **Tests executed:** none (no code).
- **Results:** a recommended contribution (ADR-003) and hypotheses H1–H5.
- **Issues / limitations**
  - Papers were not read in full; claims are abstract-level and marked as such.
  - The absence of prior work on G1/G4 is a search result, not proof. A systematic
    proceedings search is still owed (TODO P0-R1…R5).
  - OpenROAD availability is unresolved (TODO P1-03).
- **Next:** Phase 1 (done, see below).

## Phase 1 — Foundation & toolchain

- **Status:** Complete (2026-11-24). **Awaiting your approval to start Phase 2.**
- **Implemented features**
  - Package skeleton, config from env, logging, CI (ruff + unit tests on Python 3.11/3.13).
  - `eda/runner.py`: shell-free tool runner (argv only, env allowlist, timeout that kills the
    process group, GNU-time peak RSS, optional RLIMIT_AS).
  - `eda/orfs.py`: ORFS in a digest-pinned Docker image (ADR-010); allowlisted flow variables and
    regex-validated values; `--network none`; inner `timeout` plus `docker kill` backstop.
  - `eda/orfs_parse.py`: per-step wall/CPU/peak-memory from ORFS's in-container timing lines
    (ADR-011) and METRICS2.1 JSON; size caps; NaN/inf dropped.
  - `data/schemas.py` + `data/registry.py`: pydantic records and a SQLite registry
    (designs, runs, steps); deterministic run IDs make runs resumable.
  - `siliconai` CLI (`doctor`, `orfs-run`, `runs`); `scripts/pilot_phase1.sh`, `scripts/pilot_report.py`.
- **Tests:** 52 passed (`pytest -q`), including 2 end-to-end tests that run the real ORFS flow
  (marker `eda`). `ruff check` and `ruff format --check` clean.
- **Toolchain:** ORFS image `openroad/orfs@sha256:620c13d9…` (Yosys 0.68+post, OpenROAD, KLayout).
  On the host: Yosys 0.33, Icarus Verilog 12, Verilator 5.020 (apt).

### Pilot results (P1-09) — measured, not estimated

Machine: this cloud container (Intel Xeon @ 2.30 GHz, 4 vCPU, 15.7 GB RAM). One run at a time
(concurrency 1). 16 runs, 4,015 s of total run time (≈ 67 min). Raw numbers:
[`data/pilot_phase1/`](data/pilot_phase1/) (`runs.csv`, `stage_summary.csv`, `report.md`).

**Cost per design (default ORFS config; flow wall time = sum of step times; peak = max over steps)**

| Design | Platform | Runs | Flow wall s | Route share | Peak memory MB |
|---|---|---|---|---|---|
| gcd | nangate45 | 3 | 32.6 (mean) | 55% | 557 |
| gcd | sky130hd | 1 | 30.3 | 62% | 450 |
| aes | nangate45 | 3 | 297.1 (mean) | 67% | 925 |
| ibex | nangate45 | 1 | 285.7 | 60% | 959 |
| jpeg | nangate45 | 1 | 820.7 | 62% | 1,856 |
| aes | sky130hd | 1 | 1,571.9 | 93% | 2,867 |

- Docker start-up, teardown and make overhead add about 7–10 s per run on top of the step times. The runtime labels
  use the step times, not the outer wall time.
- Detailed routing dominates (55–93% of flow time). The same RTL (aes) costs **5.3×** more on
  sky130hd than on nangate45, almost all in routing. So the platform is a first-order feature.
- Peak memory stayed below 3 GB, so memory is not the binding constraint on this machine; time is.

> **Correction (2026-11-24, during Phase 2):** the numbers above were first published with the
> cts and finish stages over-counted. ORFS runs the logic-equivalence check (`4_rsz_lec`,
> `6_final_lec`) *inside* the CTS and report steps and echoes its timing line into their logs, and
> the parser added that line a second time. After the parser fix the pilot registry was re-parsed
> from the original logs (`siliconai reparse`, logged in `data/pilot_phase1/corrections.jsonl`). Flow
> times dropped by 0–5% (jpeg 860.0 → 820.7 s); route time and every conclusion are unchanged.
> Details: ADR-015.

**Run-to-run noise (3 repeats of an identical configuration)**

| Design | Whole-flow CV (outer wall) | Per-stage wall-time CV (stages > 0.5 s) | Per-stage peak-memory CV |
|---|---|---|---|
| gcd nangate45 | 1.7% | 2.1–5.9% | 0.1–2.1% |
| aes nangate45 | 0.7% | 0.7–4.6% | 0.1–3.0% |

Interpretation: on this machine, labels are reproducible to within a few percent, so a model
cannot meaningfully claim per-stage errors below ~5% on short stages. Caveat: n = 3 repeats on
2 designs, within about an hour on one shared cloud VM. This is a lower bound on noise, not a
full characterization (no cross-day or cross-host repeats).

**Sweep runs that failed (6 of 16): a real finding, not a code bug**

The `aes` utilization sweep (CORE_UTILIZATION = 30 and 50, 3 repeats each) failed at floorplan in
≈ 40 s with `Error: Floorplan initialization methods are mutually exclusive, pick one.`
`designs/nangate45/aes/config.mk` fixes the floorplan with `FLOORPLAN_DEF`, so a utilization
override conflicts with it. In the image, 20 design configs fix the floorplan (`FLOORPLAN_DEF`,
`DIE_AREA` or `CORE_AREA`). Consequences:
- Phase 2's sweep spec needs a **preflight compatibility check** per design (new TODO P2-10).
- These runs stay in the registry as `failed`. They are the first *real* (not injected) failure
  logs, useful for H5, and are excluded from runtime-model training sets.
- So the pilot measured noise on **2** repeated configurations, not the planned 3.

**Constraints discovered for Phase 2**

1. **Disk:** 16 runs produced 2.8 GB of ORFS artifacts (≈ 175 MB/run, mostly `objects/` and
   `results/`); the logs are only 3.5 MB in total. The sweep runner must prune large artifacts once
   metrics are parsed (new TODO P2-11).
2. **Session limits here:** a background command can run for at most 2 h, and this container is
   reclaimed when idle. Sweeps must run in ≤ 2 h resumable chunks, with the registry exported and
   committed after each chunk, or run on a persistent machine (your decision, see below).

- **Issues / limitations**
  - All timings come from one shared cloud VM; other tenants can add noise that we don't control.
  - `openroad -version` reports `unknown` inside the image; the image digest is the version of record.
  - The pilot covered 4 ORFS designs on 2 platforms; no generated designs yet.
- **Next:** Phase 2 (data engine + runtime intelligence), gated on your approval, plus two decisions:
  the dataset machine and the license (P0-D1).

## Phase 2 — Data engine + runtime intelligence

- **Status:** Implementation and first experiments complete (2026-11-25). **Awaiting your review
  before Phase 3.** Full results: [`docs/results_d1_v1.md`](docs/results_d1_v1.md).
- **Implemented features**
  - **Sweep engine:**
    - YAML sweep specs.
    - Deterministic, resumable plans with a floorplan-compatibility preflight.
    - Budgeted ≤ 2 h chunks with a registry export after each chunk (`scripts/run_chunk.sh`).
    - Outputs of an earlier attempt are cleared before every run.
    - Large ORFS artifacts are pruned after parsing.
  - **RTL generators** (adder tree, ALU, CRC, FIFO, FSM, MAC array, multiplier), tagged `generated`.
  - **Dataset builder:**
    - Horizon-tagged features, with leakage tests.
    - Refuses mixed tool images or hosts.
    - Refuses runs whose step times exceed wall time.
  - **Models and uncertainty:** baselines B0/B1, Ridge/RF/HGB, LOGO evaluation with inner GroupKFold selection and group-bootstrap CIs; conformal methods (split, group-OOF, CQR, Mondrian); OOD scoring and selective risk.
  - **Pre-registered protocols E1–E4** ([`docs/experiments.md`](docs/experiments.md)), written before any data existed.
  - **Tooling:** `siliconai reparse`/`forget` with an append-only `corrections.jsonl`, and a minimal Streamlit dashboard.
- **Data collected (D1 v1):**
  - 186 runs (10.4 h of flow time) in chunks c01–c07.
  - 175 successful runs: 44 designs, 16 design groups, 5 platforms. Also 8 failed and 3 timeout runs.
  - Frozen as `data/d1/d1_v1.parquet`, hash `ee0aebdd56278380`.
  - Logs are archived per chunk in `data/d1/logs/`.
- **Results (pre-registered; numbers from `experiments/*.json`):**

  | Hypothesis | Verdict | Key number |
  |---|---|---|
  | H1: learned model beats baselines on unseen designs | **Not supported**, and reversed on the primary endpoints | Route MAE (ln): B1 0.397 vs HGB 0.586; total: 0.327 vs 0.474 |
  | H2: observing more stages improves downstream prediction | **Not supported** | Route, h_place − h_synth: −0.076 [−0.191, +0.074] |
  | H3: naive conformal fails on unseen designs; group-aware restores coverage | **Supported** | Naive 53–57% under LOGO; group-OOF 92–94% |
  | H4: OOD abstention reduces large errors | **Not supported** | CIs include 0 at 80% and 90% coverage |

  - Secondary: HGB beats B1 on place/cts/finish peak memory (CIs exclude 0).
  - Exploratory (not pre-registered): HGB's loss comes from sparse platform × size coverage. Outside nangate45 there are no mid-size designs.
- **Tests:** 155 passed; ruff check and format clean.
- **Issues found and fixed during Phase 2 (all logged):**
  - Nested LEC timing was double-counted, plus stale re-run outputs and unrecognized `.tmp` logs (ADR-015). Both registries were re-parsed and the Phase 1 table corrected.
  - The scikit-learn 1.9.1 HGB crash on all-missing training columns (change log in `docs/experiments.md`).
  - One container restart mid-chunk: no data lost; the post-restart runs were checked against repeats (results §1).
- **Limitations:**
  - One VM type.
  - 16 design groups, so CIs are wide.
  - Generated RTL only on nangate45.
  - `d1_ext` not collected.
  - E4's widest-interval comparison not implemented.
- **Next:**
  - Your review.
  - Proposed: before Phase 3, a short D1 v2 round. Pre-register the hybrid vs B1 vs HGB comparison, then collect generated and mid-size designs on the other four platforms (P2-16, P2-18). Alternatively, move straight to Phase 3 (log intelligence: fault injectors, the D2 failure-log corpus, E5) and treat D1 v2 as later work. Phase 2's acceptance criteria (E1–E4 executed with reported numbers; leakage tests pass) are met either way.

### D1 v2 round (your decision, 2026-11-25: option A, before Phase 3)

- **Pre-registered first.** Protocol E1b (`docs/experiments.md` §10) was committed in `8feed44`, before any D1 v2 run. It tests the residual hybrid against B1, scoring only rows new since D1 v1.
- **Generated designs on all five platforms** (P2-16). Clock periods are scaled per platform. All 8 validation runs succeeded, with final setup slack at 59–75% of the period on every platform; on nangate45 it is 66%.
- **Collection** (`sweeps/d1_v2.yaml`):
  - 186 runs in about 4–5 chunks, with no new gcd runs.
  - The stopping rule is to freeze when the sweep completes or after 5 chunks.
  - First observation: high-utilization configs without routability-driven placement can congest detailed routing on sky130hd. Example: a 2.2k-cell FSM with about 30k open violations after 6 min. Such runs are kept as genuine `timeout` outcomes.
- **Collected and frozen.** `d1_v2.yaml` completed in 5 chunks (v2c01–v2c05; v2c00 was the validation round).
  - New runs: 186, of which 179 succeeded, 3 failed and 4 timed out. Every failure and timeout is a genuine flow outcome:
    - PDN-0185 on a tiny FSM on ihp-sg13g2;
    - ORFS's own LEC check cannot load tage_update's generated SRAMs;
    - detailed-route congestion for chi_async_bridge on asap7 and a 128-state FSM on sky130hd.
  - D1 v2: `data/d1/d1_v2.parquet`, hash `3f601a94fdbaf60d`, git `f765795`. 354 rows, 18 groups. Every platform now has 16–27 rows of 1k–5k cells.
- **E1b result ([`docs/results_d1_v2.md`](docs/results_d1_v2.md)): H1b not supported.**
  - On the 179 new rows the hybrid has the lowest MAE: route 0.537 vs B1 0.673 vs HGB 0.575; total 0.430 vs 0.565 vs 0.439.
  - ΔMAE hybrid − B1: route −0.135 [−0.312, +0.062], total −0.135 [−0.311, +0.054]. Only 9 groups have new rows, and they disagree (gen_alu goes the other way).
  - Secondary 1: the D1 v1 ordering "B1 beats HGB" did not repeat. HGB − B1 is −0.098 / −0.126, with CIs that include 0.
  - Secondary 4: group-OOF intervals on new rows cover 87.7% (HGB) and 82–83% (hybrid, about 10% narrower). Every CI includes 90%.
  - Secondary 5: placement information still does not help (−0.008 [−0.097, +0.084]).
  - **Conclusion:** no runtime model has been shown to beat B1 on unseen design groups. The limit is the number of design groups, not the number of runs.

## Phase 3 — Log intelligence

- **Status:** Implementation, D2 collection and E5 complete (2026-11-25). **Awaiting your review
  before Phase 4.** Full results: [`docs/results_d2.md`](docs/results_d2.md).
- **Acceptance criteria (PLAN §12):** E5 executed, per-class F1 reported. **Met.** The hypothesis
  itself is not supported (below).
- **Implemented features** (`src/siliconai/log_intelligence/`):
  - **Fault injectors** (`faults.py`): 26 faults in 8 classes.
    - A faulted design is a read-only overlay directory mounted next to the original ORFS design. It holds the base config plus an injection block, and mutated copies of RTL/SDC (ADR-017).
    - Out-of-memory and timeout limits are scaled to each base's measured clean run. `run_orfs` gained a validated `--memory` limit.
    - Injectors that the dev probe found masked or misattributed are listed in `MASKED_FAULTS`, not used.
  - **Corpus collector** (`corpus.py`, `scripts/run_d2_chunk.sh`, `scripts/freeze_d2.py`): seeded plan, budgeted chunks, JSONL records, per-chunk log archives, and a freeze manifest with archive hashes.
  - **Log loading** (`logs.py`): step logs in flow order, then the console. Logs are untrusted input: size, line and line-count caps, symlinks skipped.
  - **Drain template miner** (`drain.py`): implemented in the repo (ADR-016). It masks paths, quoted strings, hex and numbers, but keeps message codes.
  - **Diagnosis** (`diagnose.py`, `rules.py`):
    - the keyword baseline;
    - a template + TF-IDF + logistic regression classifier with evidence lines;
    - a raw-text classifier and an SVM variant;
    - template-novelty anomaly scoring;
    - gold root-cause patterns.
  - **E5 runner** (`e5.py`, `scripts/run_e5.py`): verifies archives against the manifest and extracts them with tarfile's `data` filter, which blocks path traversal (tested).
- **Pre-registered first.** The E5 protocol (`docs/experiments.md` §11), the keyword rules and the gold patterns were committed before any D2 run was collected. They were written from the development design (gcd) only, which is never in D2.
- **Data collected (D2 v1):**
  - 333 runs (13 bases × 26 faults + clean, minus the RTL-frontend faults on slang bases) in chunks d2c01–d2c02, 3.3 h of flow time.
  - Outcomes: 295 labelled failures and timeouts, 25 masked injections (excluded, as pre-registered), 13 of 13 clean runs succeeded.
  - Frozen: `data/d2/d2_v1.manifest.json`, hash `3d6cb327b1ed3b5d`, git `50c6aca`.
- **Results (pre-registered; `experiments/e5_3d6cb327b1ed3b5d.json`):**

  | Hypothesis | Verdict | Key number |
  |---|---|---|
  | H5a: template classifier beats keyword rules on unseen designs and unseen fault variants | **Not supported, reversed** | Macro-F1 Δ: −0.102 [−0.126, −0.078] (designs); −0.450 [−0.479, −0.416] (variants). Keyword rules 0.970 |
  | H5b: its top-3 evidence contains a root-cause line more often than "last 3 error lines" | **Not supported, reversed** | 0.372 vs 0.440, Δ −0.067 [−0.093, −0.045] |

  - Secondary:
    - template novelty separates failed from clean runs with AUROC 0.81;
    - novel-class detection is weak, AUROC 0.61;
    - the keyword rule's own trigger line is a root-cause line in 95% of runs;
    - a linear SVM on the same features scores 0.918, still below the rules.
  - Exploratory (post hoc, `scripts/exploratory_e5.py`):
    - Number masking merges the OOM exit code (`Error 247`) with every `Error 2`, so the model recognises OOM and timeout by the stage the run reached. That shortcut breaks on unseen variants.
    - The top-3 distinct evidence lines are filled by progress-table rows.
- **Issues found (post hoc, logged in results §3):**
  - **Injector artefact.** On aes, 7 RTL mutations broke a relative `` `include ``, so those runs failed as missing includes. Their labels are wrong. The sensitivity check gives the same verdict (Δ −0.102 [−0.126, −0.078]).
  - **Unseen frontend.** dynamic_node uses ORFS's newer SYN frontend, whose messages neither the rules nor the model had seen. The rules say `unknown` and the model says `sdc_error` on all 7 RTL-frontend runs.
- **Tests:** 219 passed with the Docker daemon running (217 passed + 2 Docker end-to-end tests skipped without it); ruff check and format clean.
- **Limitations:**
  - Injected faults are cleaner than real failures, and each class has a near-unique message, which favours rules.
  - 13 design groups, one image, one host type.
  - Routing has only 15 labelled runs.
- **Next:**
  - Your review.
  - **Proposed for the product:** diagnosis is rules first, with the triggering line as evidence. Template novelty flags runs the rules cannot classify, and those are shown as "unfamiliar" rather than given a guessed class.
  - **Proposed fixes, as a later pre-registered D2 v2 (TODO P3-11…P3-15):**
    - severity-aware masking that keeps exit codes and message IDs;
    - features restricted to error and warning lines;
    - the include-path fix for overlays;
    - SYN-frontend bases.
  - **Phase 4** (RTL intelligence: pyslang + Yosys feature extractor, Verilator lint gate) per PLAN §12 can start on your go-ahead. PLAN names Phases 1–3 plus a minimal dashboard as the portfolio cut, so the alternative is consolidation first (P3-10, P2-21).

### Consolidation round (your decision, 2026-11-29: option A, before Phase 4)

- **Goal:** turn the Phase 2–3 findings into a usable prototype before adding modules.
- **P3-11, injector include fix.** A mutated bundled top file now adds its original directory to `VERILOG_INCLUDE_DIRS`. Re-probed on aes in Docker: all 8 RTL-mutating faults fail with their injected class, where in D2 v1 7 of them failed on the broken include (`data/d2/probe/p3_11_aes_include.*`). D2 v1 stays frozen and unchanged.
  - ADR-017 is corrected: the fault directory name hashes the fault's identity, not its content, so a future corpus needs its own workspace.
- **P3-10, rules-first triage** (`log_intelligence/triage.py`) plus a dashboard tab, "Diagnose a failed run":
  - If a rule matches, its class is the verdict and its trigger line is the evidence.
  - Otherwise, template novelty is compared against clean runs of other design groups, giving `unfamiliar` or `unknown`. No class is guessed.
  - The tab reads the frozen D2 v1 archives (SHA-256 checked against the manifest, extracted with tarfile's `data` filter) and the 12 natural D1 failures.
  - Known artefact runs are flagged on the page.
- **P3-15, checked post hoc on D2 v1** (`scripts/exploratory_triage.py`, results_d2.md §8):
  - all 7 rule misses (dynamic_node, SYN frontend) are flagged `unfamiliar`, with the compiler error line as evidence;
  - 1 of the 2 natural novel failures is flagged;
  - 1 of 13 clean runs is a false alarm.
  - The threshold and evidence rule were chosen after seeing D2 v1 and rest on 12–13 reference runs, so they are not validated (P3-17).
- **P2-21, runtime prediction.** `predict_unseen` takes `model=` and defaults to B1. The dashboard shows B1 as the reference with its group-OOF interval, and the residual hybrid in a collapsed "experimental" panel with the E1b caveat.
- **Screenshots:** `docs/img/dashboard_predict.png`, `docs/img/dashboard_diagnose.png`.
- **Tests:** 226 passed with Docker running, including new triage, fault and dashboard tests (the AppTest drives the diagnosis tab through a rule hit, an `unfamiliar` run and an artefact run). Ruff check and format clean.
- **Next:** your review, then Phase 4 (RTL intelligence: pyslang + Yosys feature extractor, Verilator lint gate, validated on ≥ 5 hand-checked designs).

## Phase 4 — RTL intelligence (complete; your decision 2026-11-29: "ok go with Phase 4")

- **Acceptance criterion** (PLAN §12): feature unit tests pass on ≥ 5 hand-checked designs. **Met:** 7 designs, 245/245 hand-counted values (182 AST, 63 Yosys).
  - The answer key and feature definitions were committed **before** the extractor existed (`7eb4dc3`).
  - The key's correction log is empty. The tests fail if the key is edited without a log entry.
  - Full report: [`docs/results_rtl.md`](docs/results_rtl.md).
- **Built:** `src/siliconai/rtl_intelligence/`:
  - `inputs.py`: staging of untrusted RTL (names, sizes, encoding, include rules, file-access system tasks; limits as a parameter);
  - `ast_features.py`: pyslang, elaborated design, 26 features. It runs in a separate `python -I` process under `run_tool` limits and checks the preprocessed token stream for forbidden system tasks;
  - `yosys_features.py`: 16 structural features and 3 generic-synthesis features;
  - `lint.py`: Verilator lint gate;
  - `extract.py`: lint → AST → Yosys pipeline. It stops at the lint gate on `fail`, and before Yosys if a forbidden task survives preprocessing.
  - CLI `siliconai rtl FILES... [--top T]`; pyproject extra `rtl` (pyslang 12.2); CI installs Yosys and Verilator.
- **First run on the key designs:** 4 extractor defects, no key errors (results_rtl.md §2).
  1. A Yosys 0.33 flag that does not exist.
  2. The unpacked-array width.
  3. Genvar index arithmetic counted as multipliers.
  4. FSM detection: `opt -nodffe -nosdff` and `fsm_detect -ignore-self-reset`, mirroring Yosys's own `synth`.
- **Generator families:** expectations derived from the generator source match for all 7 families.
- **D1 v2 smoke run** (`scripts/rtl_features_d1.py`, `data/d3/rtl_features_d1v2.jsonl`):
  - 32/34 designs complete;
  - ibex has AST features only (Yosys's own SystemVerilog parser fails);
  - mock-alu is correctly stopped by the lint gate (a netlist of asap7 cells, not RTL).
  - The first pass failed 7 of 11 ORFS designs, each through my own pipeline: a lexical ban on `` `` `` hit licence banners; files were not one compilation unit; `SYNTHESIS` was not defined; `#1` delays; a Verilator 5.020 metacomment error; slang's timescale error. All are fixed and documented.
- **AST ↔ Yosys agreement on D1** (descriptive, `scripts/exploratory_rtl_crosscheck.py`):
  - instances, depth and div/mod 32/32; mul 31/32; RAM bits 30/32; add/sub 27/32; flip-flop bits 22/32.
  - All 7 memory disagreements in run 1 were Yosys-inferred ROMs, so `y_rom_bits` was split out (post hoc).
  - Flip-flop gaps: verified as Yosys removing constant or unused flops for addtree, fsm and picorv32. 4 designs are not fully explained.
  - **Conclusion for Phase 5:** Yosys post-`opt` counts are the primary structural features; AST features complement them and are the fallback.
- **`g_cells` (generic synthesis) vs real ORFS post-synthesis cell count:** Spearman 0.965 overall (134 points, 32 designs), 0.961–0.987 per platform. Much of this is size spread; Phase 5 tests prediction within a size class.
- **Known gaps:**
  - `y_fsm` misses table-driven FSMs that Yosys turns into ROMs;
  - AST counts procedural loop bodies once;
  - no OS-level sandbox yet for untrusted uploads (Phase 10);
  - ibex needs the yosys-slang frontend (P4-09).
- **Tests:** 302 passed with Docker running (226 before; 76 new: 36 input-safety, 40 feature/lint/CLI). Ruff check and format clean.
- **Next:** your review, then Phase 5 (PPA baseline: synthesis-level PPA models on the RTL features, leave-design-out vs a linear baseline, SHAP).

## Phase 5 — PPA baseline (complete; your decision 2026-11-29: "ok go with Phase 5")

- **Pre-registered E6** (`docs/experiments.md` §12, commit `2486213`) before any model was fitted on RTL features.
  - D3 v1 was frozen first (`data/d3/d3_v1.manifest.json`, hash `d3dae5ee31e05ced`).
  - The code was committed (`3b1d37f`) before the real run.
- **Built:** `src/siliconai/ppa_prediction/`:
  - `table.py`: design × platform units; median targets; only `ast_`/`y_`/`g_`/platform features, enforced by a test;
  - `models.py`: BL = ln(g_cells) + platform; the residual hybrid;
  - `experiment.py`: LOGO, group bootstrap, ablation, SHAP.
  - `scripts/run_e6.py`. `logo_oof` now takes a model factory. pyproject extra `ppa` (shap 0.54).
- **Result (H6 not supported):**
  - Area MAE (ln): BL 0.354 (median error 25.5%, R² 0.964); hybrid 0.331, ΔMAE −0.022 [−0.167, +0.101], 16 groups.
  - HGB and RF are significantly *worse* than BL.
  - By origin: the hybrid helps generated families (0.324 vs 0.377) and hurts real ORFS designs (0.377 vs 0.215). It is better on 6 groups and worse on 10.
- **Ablation:** without the generic-synthesis counts, area error is 2.0–2.7× higher (AST only: Ridge 0.87, HGB 0.85).
- **Secondary targets:**
  - cell count: hybrid − BL −0.045 [−0.105, +0.016];
  - fmax: nothing beats BL;
  - **power** (default activity): HGB beats BL, −0.238 [−0.474, −0.022]. This is a lead for a pre-registered test, not a result.
- **SHAP (descriptive):** HGB is dominated by platform and `g_cells`; the hybrid's residuals by `y_mem_bits`, `ast_in_ports` and `ast_addsub_bits`.
- **Decision (ADR-019):** the product's PPA estimate is BL, reported with its measured error.
- **Report:** [`docs/results_ppa.md`](docs/results_ppa.md).
- **Tests:** 311 passed with Docker running (9 new for E6). Ruff check and format clean.
- **Next:** your review, then Phase 6 (verification intelligence: mutation harness, D4 simulated regression history, test-prioritisation ranker, APFD vs baselines).

## Phase 6 — Verification intelligence (complete; your decision 2026-11-29: "ok go with Phase 6")

- **Research refresh:**
  - Hardware test-prioritisation prior work exists: R72 (ML-based RTL regression test
    selection, ASP-DAC 2022) and R73 (hierarchy-aware hardware TCP, HAPFDc). Both were found at
    search level only; their hosts are blocked here.
  - Gap G5 is narrowed accordingly.
  - R74 (Luo et al.) warns that mutant-based TCP results tend to be optimistic.
- **Pre-registered E7** (`docs/experiments.md` §13, `ccf5bcf`) before any history existed. One
  clarification was logged before collection: mutation sites only in modules under the top.
- **Built:** `src/siliconai/verification_intelligence/`:
  - `mutate.py`: pyslang-located token edits; 7 operator classes; only inside always blocks
    and continuous assignments of used modules;
  - `tbgen.py`: generic golden-trace suite of 10–12 tests per design; clock and reset
    recognised by name;
  - `sim.py`: Icarus via `run_tool`; Verilator line + branch coverage per test, written by the
    testbench itself through `$c`;
  - `history.py`: seeded commit planner, parallel simulation;
  - `rank.py`: features from earlier commits only, orderings, APFD/APFDc;
  - `experiment.py`: LOGO, temporal split, ablations.
  - Scripts: `collect_d4.py`, `run_e7.py`, `exploratory_e7.py`.
- **D4 v1** (`5ea1a470fdf65ac2`, simulated):
  - 16 designs (6 generated, 2 hand-written, 8 ORFS);
  - 528 commits (400 buggy, 128 clean), 6,161 test runs;
  - 69% of the buggy commits are detected (jpeg only 2/30, dynamic_node 5/30);
  - 6 small designs excluded by the fewer-than-8-sites rule.
  - A harness defect (`// verilator` line comments not stripped) first excluded gcd. It was
    fixed and gcd re-collected before the freeze.
- **Result (H7 not supported):**
  - APFD: CH 0.607, H 0.606, HGB 0.595, LR 0.617, random 0.500, shortest-first 0.465.
  - HGB − CH −0.013 [−0.024, −0.001].
  - APFDc: shortest-first is best (0.697); the learned rankers are worst (0.48/0.37).
  - Temporal split: HGB − CH −0.031 [−0.053, −0.014].
- **Exploratory:**
  - Failures are dense: on the median buggy commit 80% of the tests fail, and 53 of 276 commits
    fail every test.
  - On sparse-failure commits, history beats random by about 0.25 APFD, and HGB ties CH.
- **Decision (ADR-020):** order regression tests by failure history (+ coverage where
  available); no learned ranker.
- **Report:** [`docs/results_verification.md`](docs/results_verification.md).
- **CI incident:** an unquoted `: ` in a step name (Phase 4) made `ci.yml` invalid, so 3 pushes
  ran no jobs. Fixed in `4137537`: step name quoted, Icarus installed, `shap>=0.48` for
  Python 3.11. It was verified in a local 3.11 environment, and GitHub run 44 passed.
- **Tests:** 319 passed locally (`-m "not eda"`; Docker was not running, so the 2 ORFS integration tests were deselected). Ruff clean.
- **Next:** your review, then Phase 7 (physical-design risk: design-level classifiers for
  timing, DRC and run failure from D1, with PR-AUC and calibration).

## Phase 7 — Physical-design risk (complete; your decision 2026-11-29: "ok go with Phase 7")

- **Label audit (before the protocol):** on D1 v2's 354 successful runs only signoff **setup**
  violation is learnable (115 positives).
  - Hold violations: 0.
  - DRC errors: 1.
  - Run failures: 18, mostly config errors that the preflight now blocks.
  - This is reported as a limitation, not worked around.
- **Pre-registered E8** (`docs/experiments.md` §14, `e6020b3`):
  - H8a, before the run: depth, period, size + platform vs the platform base rate;
  - H8b, after floorplan: calibrated LR on normalised slack vs the rule "floorplan WNS < 0";
  - Brier score; LOGO; group bootstrap.
- **Built:**
  - `g_depth` (Yosys `ltp -noff` on the generic netlist) in the RTL extractor. D3 v2
    (`4f335cdcc476bb58`) reproduces every D3 v1 feature exactly.
  - `physical_design_risk/`: `clock.py` (periods from SDC files or the generator),
    `table.py`, `experiment.py`.
  - `data/d1/clock_periods.json`, `scripts/run_e8.py`, `scripts/exploratory_e8.py`, tests.
- **Two deviations, both logged before any number:**
  1. The pre-registered period equality T = 1/fmax + WNS was wrong. fmax is
     register-to-register, while WNS includes I/O paths. It was replaced by the inequality,
     which all runs pass; none were excluded.
  2. HGB drops all-missing columns, as in E1.
- **Results:**
  - **H8a supported as pre-registered:** Brier 0.113 vs 0.255, Δ −0.142 [−0.225, −0.076].
    **But it is confounded (exploratory).** Every ORFS group always fails and every generated
    group passes. An origin-only predictor has Brier 0.003 and beats LRa significantly, so this
    is no evidence that RTL features predict timing closure.
  - **H8b not supported:** the floorplan-slack sign errs on only 7 of 354 runs (Brier 0.020).
    LR +0.009 [−0.002, +0.020]; HGB slightly worse.
  - **Later stages (secondary):** after detailed placement and CTS, LR on slack beats the sign
    rule (CTS 0.018 vs 0.031).
- **Decision (ADR-021):** after floorplan, show the slack-sign rule with its record; no pre-run
  timing risk until a clock-period sweep exists.
- **Report:** [`docs/results_timing_risk.md`](docs/results_timing_risk.md).
- **Session note:** the worker restarted mid-phase and the usage limit was hit once. Nothing was
  lost: the work was resumed from the committed state.
- **Tests:** 326 passed (`-m "not eda"`). Ruff clean.
- **Next:** your review, then Phase 8 (decision engine: risk aggregation, resource
  recommendations, abstention policy), built on the parts that held up: the B1 runtime model
  with group-aware conformal intervals, rules-first log triage, BL area estimates, history-based
  test ordering, and the floorplan-slack timing rule.

## Phase 8 — Decision engine (complete; your decision 2026-11-29: "ok go with Phase 8")

- **Pre-registered E9** (`docs/experiments.md` §15, `f8bd489`) before any simulation. It asks:
  after synthesis, what memory and time limit should be requested for the rest of the flow?
  - Simulated scheduler: kills when a request is exceeded, retries at double the request.
  - Cost = reserved GB·h. Regret against an oracle. LOGO over 18 groups.
- **Built:** `src/siliconai/decision/`:
  - `simulate.py`: kill and retry model;
  - `policies.py`: static quantiles, B1 point, one-sided group-OOF conformal bound;
  - `experiment.py`: E9;
  - `engine.py`: evidence-tagged recommendations from validated components, with abstention.
  - CLI `siliconai advise`, `scripts/run_e9.py`, tests.
- **Result (H9 supported):**
  - CONF costs 1.74× the oracle on average, vs 2.15× for STATIC_Q90: ΔMLR −0.211
    [−0.329, −0.080]. Similar kill rate (16.1% vs 15.8%).
  - Secondary: in *total* GB·h, large runs dominate, and STATIC_MAX (60.3) edges out CONF
    (62.5). CONF at 95% per resource is best on totals (49.5), turnaround and kills (7.9%).
  - Before the run, with D3's generic cell count: −0.132 [−0.233, −0.013].
  - Early abort with the floorplan rule (descriptive): it would save 94% of post-floorplan
    time on violating runs, wrongly stopping 2 runs.
- **Decision (ADR-022):** the engine uses only validated components and tags every
  recommendation with status and evidence. Resource requests default to 95% per resource.
- **Report:** [`docs/results_decision.md`](docs/results_decision.md).
- **Tests:** 336 passed (`-m "not eda"`). Ruff clean.
- **Next:** your review, then Phase 9 (copilot: an evidence-tagged, tool-calling assistant over
  the run database and the decision engine, evaluated by citation precision on a gold
  question set).

## Phase 9 — Copilot (built, evaluation not run; your decisions 2026-11-29)

- **Your choices:** the agent loop runs on the Messages API in the repository (not Managed
  Agents), and there are **no paid API calls**. So the copilot is built and tested with a
  scripted stub model, and its evaluation (E10) is pre-registered but not run.
- **Built:** `src/siliconai/copilot/`:
  - `tools.py`: 8 read-only tools; facts with stable ids, kinds and sources; validated inputs;
  - `agent.py`: `claude-opus-5-5`, adaptive thinking, effort `medium`, refusal fallback,
    strict tools, `submit_answer`, append-only history, step cap, injectable client;
  - `verify.py`: citation validity and numeric grounding, pure Python;
  - `evaluate.py`: gold scoring, with a content-only mode for the closed-book arm.
  - Also: CLI `siliconai ask`, `scripts/build_copilot_gold.py`, `scripts/run_e10.py` (refuses
    without `--confirm-spend`; budget-capped), `docs/copilot.md`, ADR-023.
- **Gold set:** `data/copilot/gold_questions.json`, 44 questions in 7 categories, with expected
  values computed from committed data (reproducible, sha256 `01007d59…`).
- **The tests found two real problems before any model was involved:**
  - the verifier could not ground a number quoted from text (the "95%" in ADR-022): fixed;
  - an answerability check needed both the ADR title and its text.
- **E10 protocol** (`docs/experiments.md` §16):
  - H10 requires the lower bound of the copilot's accuracy CI to be ≥ 0.80 and its sentence
    grounding rate to be ≥ 0.95;
  - the closed-book arm is secondary.
  - **Not run.**
- **Process note:** the auto-mode classifier blocked a command of mine that would have made a
  (credential-less) API request through `siliconai ask`. That was correct given "no paid calls";
  the CLI is tested with an injected stub instead.
- **Tests:** 347 passed (`-m "not eda"`), including 11 copilot tests. They also pass on Python 3.11 without the Anthropic SDK, as in CI. Ruff clean.
- **Next:** your review. Then either run E10 (needs a key and a budget), or Phase 10 (unified
  app: FastAPI + Streamlit pages, uploads, history; E2E test "upload RTL → prediction with
  interval → report").


## Phase 10 — Unified app (built; your decision 2026-11-29: "ok go with Phase 10")

- **Built:**
  - `src/siliconai/app/service.py`: one service for validation, analysis, predictions, history
    and the HTML report;
  - `src/siliconai/app/api.py`: FastAPI. `POST /analyses`, `GET /analyses`, `GET /analyses/{id}`
    and `/report`, `/health`; started with `siliconai serve`;
  - dashboard tabs **Analyse RTL** and **History** over the same service;
  - the `app` extra; `.streamlit/config.toml`; `docs/app.md`; ADR-024.
- **Acceptance test (passes, real tools):** upload `alu_case.sv` → lint pass → memory and time
  requests with intervals and E9 evidence → area estimate → JSON and HTML report → history.
- **Security** (master-prompt rules; `docs/app.md` maps each to its measure):
  - types, names, sizes, includes and file-access system tasks checked; uploads never executed
    or stored;
  - tools with timeouts and memory caps;
  - generic 500s with an error id;
  - CSP on reports;
  - a concurrency cap (503);
  - for a local server without authentication: cross-site POSTs refused, a Host allowlist (DNS
    rebinding), Content-Length required (chunked uploads would otherwise spool without a cap);
  - both servers bind to localhost.
- **Found and fixed during the phase:**
  - **Dashboard crash** (a duplicate widget id) when the same report was open in Analyse and
    History. I saw it in the screenshot and fixed it; the History tab is now tested.
  - **Process-wide service cache:** a test got another test's database. The service is now
    keyed by its configuration, and the models are cached once.
  - **Lint gate without a memory cap,** contrary to the docstring. A 4 GiB cap is added. All 34
    D1 designs were re-extracted: features, lint verdicts and digests are identical.
  - **Area extrapolated silently** where memory and time abstained (28 cells on sky130hd,
    training range 181–10453). Now one support check drives all three, and area abstains with
    no number.
  - **Overstated evidence:** I had written that the pre-run requests were "E9's CONF_PRE". E9
    ran CONF_PRE at 90%; the app uses 95% (ADR-022). Reports, docs and the ADR now say this
    combination was not simulated; P8-05 covers it.
- **Live checks** (`siliconai serve` + curl):
  - health 200; rebinding Host 400; cross-site POST 403; chunked POST 411;
  - upload 200 with abstention outside support;
  - report 200 with CSP, nosniff and no-referrer;
  - no errors in the server log.
- **Limitations (not mitigated):** no authentication, TLS, rate limiting, OS-level sandbox or
  job queue; single process, SQLite. Local use only. TODO P10-05…P10-10.
- **Tests:** 368 passed (`-m "not eda"`), including 20 app tests and 3 dashboard tests; the app, dashboard, decision and RTL tests also pass on Python 3.11 with CI's extras (111). Ruff
  clean.
- **Next:** your review. Then Phase 11 (deployment and validation: Docker, CI, a demo, a
  fresh-clone reproduction of a headline experiment), or E10 if you approve a budget.


## Phase 11 — Deployment and validation (your decision 2026-11-30: "ok go with Phase 11")

- **Built:**
  - `Dockerfile`: Ubuntu 24.04 pinned by digest (Yosys 0.33 and Verilator 5.020 asserted at
    build), packages from `requirements.lock`, a non-root user, and an optional BuildKit CA secret
    for TLS-intercepting proxies;
  - `compose.yaml`: API and dashboard, with a read-only root, no capabilities,
    no-new-privileges, a PID limit, init, healthchecks, and ports on 127.0.0.1 only;
  - `siliconai/reproduce.py` and `scripts/reproduce.py` (R1), and
    `scripts/reproduce_mini_d1.sh` with `scripts/compare_mini_d1.py` (R2);
  - CI job `image`: build, tests inside the image, a hardened-stack smoke test with a real
    upload, and E7–E9 re-run on GitHub's machines. Actions are pinned to SHAs;
  - `scripts/demo.sh` and `docs/demo.md`; `docs/deploy.md`; `docs/results_reproduction.md`;
    ADR-025.
- **Pre-registered** before any run (`docs/experiments.md` §17, commit `ee101fd`): R1 re-runs
  all 10 primary records from a fresh clone in the image, leaf by leaf; R2 regenerates six D1
  runs and checks results and label drift.
- **R1: passed.**
  - All 10 records regenerated in the image, from a fresh clone, with every value identical:
    19,057 values, none close.
  - Python 3.12 in the image instead of 3.13 changed nothing.
  - It ran as three container invocations because of the Docker daemon's 2-hour limit here. In
    total 3.7 hours.
- **R2: passed all four criteria.**
  - 0 differences in 5,302 non-timing metric values against D1 runs from six days earlier.
  - Median |ln wall ratio| 0.060 (limit 0.10); memory 0.0047 (limit 0.05).
  - The mini dataset froze, and E1 ran on it.
- **Found along the way:**
  - **First-run overhead in runtime labels.** One regenerated run took 2.03× its D1 time: several
    seconds of one-time library caching in its first steps. Three D1 runs show the same overhead.
    TODO P11-09.
  - **CPU-kernel dependence.** CI run 60 failed E8 on a runner without AVX-512. I reproduced it
    locally by forcing OpenBLAS's kernel: one secondary PR-AUC changes by a relative 1.3e-5, and no
    verdict changes. CI now accepts exactly that documented value, and nothing else. The script
    now records the CPU and kernel. ADR-025 is amended.
  - **The mini dataset matches D1 v1** in all 3,660 non-timing values (exploratory).
  - **Fixed:**
    - the app's evidence label repeated "D1 v2" (now tested);
    - the dashboard subtitle still said "Phases 2–3";
    - in the container, Streamlit contacted `checkip.amazonaws.com` at startup (now
      `browser.serverAddress` is set);
    - `.gitignore` ignored `experiments/reproduction/`.
- **Demo:** an analysis, an abstention and two refused attacks in about 8 seconds on the hardened
  stack.
- **Tests:** 392 passed (`-m "not eda"`); ruff clean; CI green on GitHub (3.11, 3.13, image).
- **Not done:**
  - image signing and a vulnerability scan (P11-06);
  - E1–E6 on a different machine (P11-07);
  - egress control for the tools (P11-08);
  - E10, which needs an approved API budget.


## P11-09 — First-run overhead in runtime labels (your decision 2026-12-01: "ok go with P11-09")

- **Pre-registered first:** L1 (`docs/experiments.md` §18, commit `5946a43`). Its code was
  committed before the run (`69cd714`).
- **Diagnosis before L1 (exploratory, from the logs):** the step `write_binary_libs` fills a
  shared library cache, and its log says how much it converted.
  - The slow D1 runs converted nothing, or 5 libraries. Converting 5 libraries takes about 1 s.
  - So the conversion was not the cause, and the hypothesis became a cold page cache.
- **L1 result: not supported.** On `gcd` × 5 platforms × 2 replicates, dropping the page cache
  added nothing: median ln(T_COLD / T_WARM) = −0.002, slower in only 4 of 10 blocks.
  - As pre-registered, the warm-up does not become the sweep default (L1b not interpreted).
  - The record recomputes identically from `data/l1/` (`scripts/run_l1.py --from-registry`).
- **The likely cause (exploratory):** a slow first read of data not yet read since the VM booted.
  - W1's first read of each platform took longer in proportion to the platform's size: +5.4 s
    for asap7's 222 MB, about 0 for nangate45's 11 MB.
  - Every slow D1 or R2 run came after a reboot or a pause of hours.
  - A test needs a fresh boot (TODO P11-10).
  - One caveat: an integration test of W1 read the tools shortly before L1, so no L1 run started
    from a boot-fresh state.
- **D1 impact (exploratory, rule committed before any sensitivity analysis):**
  - **Flagged:** 3 of 372 runs. The clearest, `gcd` on asap7, has T 37.9 s against 27.0 s in its
    repeat: its `y__total` label is 40% too large.
  - **E1 without the 2 flagged v1 rows:**
    - H1 unchanged and all 11 target verdicts unchanged;
    - primary ΔMAE route +0.189 → +0.178, total +0.148 → +0.160.
  - **E1b without the 3 flagged rows:**
    - H1b still not supported;
    - hybrid − B1 on new runs: total −0.136 → −0.147, route −0.135 → −0.123, with CIs still
      including 0.
- **Built:**
  - `siliconai/eda/warmup.py` (W1: no shell, no network) and `siliconai sweep --warmup` (off by
    default);
  - the boot id in every run's host fingerprint;
  - `siliconai/label_quality.py`, `scripts/run_l1.py` and `scripts/flag_slow_starts.py`;
  - ADR-026.
- **Tests:** 422 passed (`-m "not eda"`), 30 of them new. The W1 integration test (`eda` marker)
  passed in the ORFS image. Ruff clean.
- **Correction to Phase 11 (CI):**
  - Two CI runs during this work (67, 70) failed E8 on AMD EPYC 7763 runners. The value was
    0.9571589, not the 0.9571792 I had documented from forcing OpenBLAS's kernel locally.
  - The emulation reproduced the kind of difference, not the value.
  - `known_differences.json` now lists the observed value with its source. The results doc,
    ADR-025 and the deploy docs are corrected.
- **Next:** P11-10 needs a freshly booted VM, which a new session usually is. Run it before
  anything touches Docker.


## P11-10 — The after-boot test, L2 (your decision 2026-12-02: "ok go with P11-10")

- **The opportunity:** the VM had just booted (kernel `fc-v1098`, up 1 minute). Before anything
  read the ORFS image:
  - L2 was pre-registered: §19, `73dc496`, written 2 minutes after the boot;
  - its code was committed (`5a3aeaf`) and tested without Docker.
- **The design:**
  - W1p, a partial warm-up, read only OpenROAD, Yosys and the asap7 platform;
  - then `gcd` on asap7 ran twice;
  - the steps whose tools were not warmed are the negative control.
- **L2a: supported.** The first run's unwarmed steps took +5.48 s: `6_1_merge` (Python/KLayout)
  +3.81 s, `4_rsz_lec` (kepler-formal) +1.67 s.
  - W1p's first read took 17.25 s; after a cache drop, 0.85 s.
  - So the after-boot cold state exists, as L1's exploratory analysis suggested.
- **L2b: not evaluable, my mistake.**
  - §19 named `1_2_yosys` as a warmed step, but asap7 synthesizes inside OpenROAD's `1_synth`
    and runs no Yosys step. L1's data already showed this.
  - Post hoc, the warmed OpenROAD steps took +0.31 s, below the 0.5 s threshold. Every warmed
    step was ≤ +0.47 s.
  - Not a decision basis.
- **A code bug, fixed before the record was written:** the evaluation required all four steps
  for L2a, which §19 does not. Corrected to the protocol, and the record recomputed from
  `data/l2/`.
- **Decision, per the protocol:** `--warmup` stays off by default.
  - L3 (§20, `a801dc6`) is pre-registered: the same test, with the OpenROAD steps fixed in
    advance.
  - It needs the next fresh boot (TODO P11-11).
- **Also seen:**
  - the first gf180 run (OpenROAD and Yosys warm, gf180 files not) took +1.2 s in its Yosys
    steps, which read gf180's liberty files;
  - the slow-start flag would not catch L2's first run, because its slow steps came after a warm
    `write_binary_libs`.
- **Tests:** 427 passed (`-m "not eda"`), 5 of them new; ruff clean.


## P11-11 — L3, the corrected replication (your decision 2026-12-05: "ok go with P11-11")

- **Ran first thing:** the VM had booted under a minute earlier (kernel `fc-v1252`). Nothing
  read the ORFS image before L3. Its protocol (§20) and code were committed in the previous
  session.
- **L3a: supported.** The first run's unwarmed steps took +5.11 s (`6_1_merge` +3.44 s,
  `4_rsz_lec` +1.67 s). W1p's first read took 15.9 s; after a cache drop, 0.9 s.
- **L3b: supported.** The warmed OpenROAD steps took +0.30 s (`write_binary_libs` +0.15 s,
  `1_synth` +0.15 s); the threshold was 0.5 s.
- **L2 and L3 agree** to within 0.4 s in every judged step.
- **Applied, as §20 specified:**
  - `siliconai sweep` warms up (full W1) before each platform's first run by default;
    `--no-warmup` skips it;
  - the CLI's parser is now `build_parser()`, so the default is tested;
  - `scripts/reproduce_mini_d1.sh` passes `--no-warmup` to keep R2's procedure;
  - ADR-026 is updated.
- **Open:**
  - the full W1's own cost and effect right after a boot are not measured (P11-12);
  - the slow-start flag misses runs that are slow only after `write_binary_libs` (P11-13).
- **Tests:** 428 passed (`-m "not eda"`), including a new test of the CLI default. The full W1 integration test (`eda`) passed in the ORFS image. Ruff clean.


## P11-13 — A slow-start flag from idle time, L4 (your decision 2026-12-06: "ok go with P11-13")

- **The idea:** a cold start is time spent waiting for the disk, so a step's idle time
  (wall − user − sys CPU) shows it, whatever tool is cold.
  - Exploration on D1, L1, L2 and R2: idle time is about 0 s when warm, and close to the extra
    time when cold.
  - In D1, the median run has 0.06 s of idle time.
- **The rule:** label-step idle time I ≥ 0.5 s and r = ln(T / (T − I)) ≥ 0.05. Because r is an
  estimate of the label's inflation, a slow start in a long run (D1's `aes`) is not flagged.
- **Validation, pre-registered (§21, `136e73f`), on runs the rule had not seen:**
  - The VM had just booted, so four new runs ran 4 minutes after boot with no warm-up: `gcd` on
    asap7 and on nangate45, twice each. With them, L3's two pairs.
  - **V1 passed:** both first runs inflated by ≥ 10% were flagged. One of them (L3 asap7) is
    missed by the §18 flag.
  - **V2 passed:** no repeat was flagged; their idle time was 0.02–0.06 s.
  - The estimate r was within 0.04 of the measured inflation.
  - The fully cold first run's label was 21% too large.
- **Applied, as §21 specified:**
  - `scripts/flag_slow_starts.py` uses the idle rule by default (`--rule wbl` for the old one);
  - D1 re-flagged: 4 of 372 runs, 2 of them new; `aes` on asap7 dropped.
  - ADR-026 updated.
- **Sensitivity of E1/E1b to the new set (exploratory):**
  - H1 and H1b stay not supported; every best baseline is unchanged; ΔMAE moves by ≤ 0.029.
  - One secondary target flips at the boundary: `y__floorplan__ln_peak` becomes supported
    (upper bound −0.002). It is a memory label, which a slow start does not inflate.
  - The route-wall interval now excludes zero on the side where HGB is worse (lower bound
    +0.018; committed −0.003). Not a new finding: it depends on which 2–3 rows are removed.
  - Records: `experiments/exploratory_l4_e1_4759fb035caa2c52.json`, `..._e1b_48352c7b8cce9463.json`.
- **Next:** P11-14, the flag inside the dataset at freezing time. P11-12 is still open.
- **Tests:** 431 passed (`-m "not eda"`; 3 Docker tests deselected), 36 of them label-quality
  tests. Ruff check and format clean.

## P11-14 and the public site (your decision 2026-12-06: "ok go with P11-14 … if there's something to do with deployment do it in vercel")

- **P11-14, the slow-start flag in the datasets:**
  - `build_table` adds three `meta__` columns to every dataset frozen from now on:
    `meta__label_idle_s`, `meta__label_inflation` and `meta__slow_start` (§21's rule). Like all
    `meta__` columns, they are never features; a test checks that for every horizon.
  - **New versions of the frozen datasets:** D1 v1.1 (`e2159ad066111a2a`, 175 rows, 3 flagged)
    and D1 v2.1 (`27a2f8d02503ada3`, 354 rows, 4 flagged), made by `scripts/annotate_dataset.py`.
    - The script refuses to write unless every row's label time in the registry matches its
      `y__total__ln_wall`. It also checks that dropping the new columns gives back the frozen
      hashes (`ee0aebdd56278380`, `3f601a94fdbaf60d`).
    - The flagged runs are the same 4 as `data/l4/d1_slow_starts.json`.
  - **`run_experiments.py --exclude-slow-starts`** drops flagged rows and records which. On v1.1
    and v2.1, the remaining rows hash to the inputs of the L4 sensitivity analysis
    (`4759fb035caa2c52`, `48352c7b8cce9463`) once the new columns are dropped. Because `meta__`
    columns are never features, it reproduces that analysis without re-running it (tested).
  - Frozen datasets and every pre-registered record are unchanged.
- **Deployment on Vercel (ADR-027):**
  - **Built for deployment:** a static, read-only site of the documentation (README, `docs/`,
    architecture, decisions). Built by `scripts/build_site.py` with no JavaScript and a strict
    CSP; uploaded by `scripts/deploy_vercel.py`, which sends only the built files.
  - **Not deployed:** the app. It runs EDA tools on uploads and has no authentication, and
    Vercel can't run the tools anyway. It stays local (ADR-024).
  - Checked: 27 files, 2.6 MB. Playwright on desktop and phone width showed no console errors
    and no horizontal scroll.
  - **Deploy status (2026-12-09): live at https://siliconai.vercel.app**, deployed by you from
    GitHub; it redeploys on every push. History: the Vercel token saved on the session's environment never
    reached Vercel ("missing token"). Since then, the built site is committed in `public/`, with a
    root `vercel.json`, so importing the repository in Vercel deploys it with no settings.
- **Branch (2026-12-09):** `main` now exists at the same commit as
  `claude/intelligent-edison-2cwfi1`. Making it the default needs a repository-settings change,
  which you make in GitHub (the session was not allowed to); new commits are pushed to both.
- **Tests:** 444 passed (`-m "not eda"`; 3 Docker tests deselected), 13 of them new: 6 for
  P11-14, 7 for the site and the deploy script. Ruff check and format clean.

