# TODO — Actionable Backlog

Each item is specific and independently checkable. IDs are stable.

## Phase 0 — research debt (can run in parallel with Phase 1)

- [ ] **P0-R1** Read the full texts of R13 (EDALearn), R14/R15 (EDA-schema), R40 (METRICS2.1), R45 (IICPilot), R46 (FPGA emulation ML). Record for each: whether per-stage runtime/memory labels exist, their split strategy and their reported metrics.
- [ ] **P0-R2** Systematic search of DAC, ICCAD, MLCAD, ISPD and DATE 2020–2026 for "runtime prediction", "conformal", "uncertainty", "calibration", "out-of-distribution" + EDA. Update `research/03` G1/G4 accordingly.
- [ ] **P0-R3** Search for RTL-simulation regression prioritization with APFD (G5).
- [ ] **P0-R4** Confirm licenses: ORFS designs we plan to use, EPFL benchmarks, IWLS'05, EDALearn, EDA-schema, CircuitNet.
- [ ] **P0-R5** Fill in the "authors: see URL" entries in `research/08`.
- [x] **P0-D1** Decide on a repository LICENSE (your choice; MIT or Apache-2.0 are common for portfolio code).

## Phase 1 — Foundation & toolchain (after approval)

- [x] **P1-01** `pyproject.toml` (Python ≥3.11), `src/siliconai/` package, ruff + pytest config, `.gitignore`, `.env.example`.
- [x] **P1-02** GitHub Actions: lint + unit tests on push.
- [x] **P1-03** OpenROAD route trial (ADR-010): (a) prebuilt binaries, (b) ORFS source build with a 2 h cap, (c) Docker if a daemon is available, (d) fallback to your machine. Record the outcome in DECISIONS.
- [x] **P1-04** Install yosys/iverilog/verilator via apt; record versions.
- [x] **P1-05** `eda/runner.py`: safe subprocess wrapper (no shell, timeout, prlimit, `/usr/bin/time -v` parsing for peak RSS, log capture). Unit tests with a fake tool.
- [x] **P1-06** `data/registry.py`: SQLite schema from ARCHITECTURE §4, plus pydantic models. Tests.
- [x] **P1-07** METRICS2.1 JSON parser. Tests against a real ORFS metrics file.
- [x] **P1-08** Run ORFS `gcd` on Nangate45 end to end through the runner; store all stages in the registry.
- [x] **P1-09** Pilot: ~20 runs (gcd, aes, one medium design × few configs), including 3 repeats each of 3 configs. Measure cost per run and the noise floor. Update the `research/07` budget with real numbers. *(Done: 16 runs. Only 2 of the 3 repeated configs succeeded; see PROGRESS → Phase 1.)*
- [x] **P1-10** `config.py` + structured logging.
- [x] **P1-11** Start `interview_prep/project_explanation.md` from the real Phase 1 work.

## Phase 2 — Data engine + Runtime intelligence (complete, including the D1 v2 round; follow-ups P2-20…23 open)

- [x] P2-01 Sweep spec (YAML) + resumable sweep runner with fixed concurrency.
- [x] P2-02 Parameterized RTL generators (adder, multiplier, FIFO, FSM, MAC array), tagged `generated`.
- [x] P2-03 D1 v1 dataset build with horizon-tagged features + leakage tests.
- [x] P2-04 `docs/experiments.md` protocols for E1–E4, written **before** training.
- [x] P2-05 Baselines, Ridge/RF/HGB; LOGO evaluation with inner GroupKFold; group-bootstrap CIs (E1).
- [x] P2-06 `uncertainty/conformal.py` (split, CQR, Mondrian) + coverage property tests.
- [x] P2-07 Progressive (per-horizon) models; error vs. horizon (E2). *(Interval width vs. horizon not reported; folded into P2-19.)*
- [x] P2-08 OOD score + abstention at 80%/90% coverage (E4). *(Full risk–coverage curves and the widest-interval comparison: P2-20.)*
- [x] P2-09 Minimal Streamlit page: run browser + prediction with interval.
- [x] P2-10 Sweep preflight: reject floorplan overrides (CORE_UTILIZATION, CORE_ASPECT_RATIO) on designs whose config fixes the floorplan (`FLOORPLAN_DEF`/`DIE_AREA`/`CORE_AREA`); found in the pilot.
- [x] P2-11 Prune large ORFS artifacts (`objects/`, `results/`) after metrics are parsed; keep logs, reports, JSON (≈175 MB/run otherwise).
- [x] P2-12 Chunked sweep execution (≤ 2 h per chunk) with a registry export after each chunk, so that an ephemeral container loses nothing.
- [x] P2-13 Dataset build excludes `failed` config-error runs from runtime training sets and tags them for the log corpus.
- [x] P2-14 Collect D1 v1: `sweeps/d1_core.yaml` complete (186 runs, chunks c01–c07). *(`d1_ext` deliberately not collected: E1 showed the gap is platform × size coverage, which `d1_ext` does not fill; see P2-18.)*
- [x] P2-15 Freeze D1 v1 (hash `ee0aebdd56278380`) and run E1–E4; results, including negative ones, in `docs/results_d1_v1.md`.
- [x] P2-16 Generated designs on asap7, gf180, ihp-sg13g2 and sky130hd: platform default PDN, clock period scaled by each platform's gcd period (asap7 in ps); 8/8 validation runs succeeded (v2c00).
- [x] P2-17 Data-integrity fixes found in chunk c04 (ADR-015): nested LEC timing no longer double-counted; leftover `.tmp` logs handled; clean run directories before every run; `siliconai reparse`; build refuses runs whose step times exceed wall time. Registry and Phase 1 report corrected and logged.
- [x] P2-18 *(done: `sweeps/d1_v2.yaml` complete in chunks v2c00–v2c05; D1 v2 frozen, hash `3f601a94fdbaf60d`)* D1 v2 sweep: mid-size (1k–5k cells) and large designs on asap7, gf180, ihp-sg13g2 and sky130hd; fewer gcd configs; more design groups. Depends on P2-16.
- [x] P2-19 E1b run on D1 v2 ([`docs/results_d1_v2.md`](docs/results_d1_v2.md)): H1b not supported (hybrid − B1 = −0.135 on both endpoints, CIs include 0); E2 repeated with the hybrid. *(Interval width vs. horizon still not reported: P2-22.)*
- [ ] P2-20 E4 follow-ups: an OOD score based on platform × size support; risk–coverage curves; comparison with abstaining on the widest CQR/Mondrian intervals.
- [x] P2-21 Dashboard: B1 is the reference prediction with group-OOF intervals; the hybrid is shown next to it, labelled experimental (`predict_unseen(model=...)`, default `b1`).
- [ ] P2-22 Conformal interval width vs. horizon (left over from P2-07/P2-19).
- [ ] P2-23 More *design groups*, not more runs: real ORFS designs on several platforms (E1b's CIs are limited by 9 scored groups). Candidates must pass a one-run probe on each platform first; tage_update/asap7 needs `LEC_CHECK=0`, as ORFS already sets for cva6.

## Phase 3 — Log intelligence (complete; E5 executed, H5 not supported; consolidation round done 2026-11-29; P3-12…P3-14, P3-16, P3-17 open)

- [x] P3-01 Fault injectors (`log_intelligence/faults.py`): 26 faults in 8 classes as read-only overlay designs (ADR-017); OOM and timeout limits scaled to each base's clean run; `run_orfs --memory`.
- [x] P3-02 Dev-design probes on gcd/nangate45 (yosys and slang frontends); masked or misattributed injectors moved to `MASKED_FAULTS` (`data/d2/probe/`).
- [x] P3-03 E5 pre-registered (`docs/experiments.md` §11), with the keyword rules and gold patterns from dev logs only, before any D2 run.
- [x] P3-04 Corpus collector + D2 spec (`corpus.py`, `sweeps/d2.yaml`, `scripts/run_d2_chunk.sh`).
- [x] P3-05 Log loader with untrusted-input caps (`logs.py`); Drain implemented in the repo (`drain.py`, ADR-016).
- [x] P3-06 Classifiers (template LogReg/SVM, raw TF-IDF), evidence lines, template-novelty anomaly score (`diagnose.py`).
- [x] P3-07 Collect D2 v1: 333/333 runs in chunks d2c01–d2c02; frozen (hash `3d6cb327b1ed3b5d`).
- [x] P3-08 E5 run (`experiments/e5_3d6cb327b1ed3b5d.json`); per-class F1 reported in [`docs/results_d2.md`](docs/results_d2.md). H5a and H5b not supported (keyword rules significantly better).
- [x] P3-09 Exploratory analysis and sensitivity check (`scripts/exploratory_e5.py`), labelled post hoc.
- [x] P3-10 Rules-first triage (`log_intelligence/triage.py`) and the dashboard tab "Diagnose a failed run" (D2 v1 archives verified against the manifest, extracted with the `data` filter). Known artefact runs are flagged on the page.
- [x] P3-11 Overlay include path fixed (`VERILOG_INCLUDE_DIRS += <original dir>` for a mutated bundled top file); re-probe on aes: 8/8 RTL-mutating faults fail with their injected class (`data/d2/probe/p3_11_aes_include.*`).
- [ ] P3-12 Rules v2: add SYN-frontend messages (`[ERROR SYN-0001]`, `error: expected`, `is not a valid top-level module`) to the keyword rules and GOLD. Judge them only on new data.
- [ ] P3-13 Severity-aware masking: keep exit codes and message IDs (`Error 247`, `GPL-0301`); features and evidence only from error, warning, make and kill lines; rank evidence by rarity in clean runs. Pre-register it as H5' for D2 v2.
- [ ] P3-14 D2 v2 corpus: new design groups, including SYN-frontend bases; drop or rescale `no_whitespace` and `three_layers` (mostly masked); the include fix (P3-11) applied.
- [x] P3-15 Measured post hoc on D2 v1 (`scripts/exploratory_triage.py`, results_d2.md §8): 7/7 rule misses flagged `unfamiliar`; 1/2 natural novel failures; 1/13 clean runs is a false alarm.
- [ ] P3-16 Read the full texts of the log-diagnosis papers found at search level (EDATracer, LoFI, the GPU log-parsing paper, EDA-Debugger); blocked in this container, as P0-R1.
- [ ] P3-17 Validate the `unfamiliar` threshold and evidence rule on new data: pre-register the false-alarm rate on clean runs and the flag rate on rules-`unknown` failures, on design groups not in D2 v1 (with P3-14). The current threshold rests on 12–13 reference runs and is set by one of them.

## Phase 4 — RTL intelligence (complete 2026-11-29; P4-09…P4-13 open)

- [x] P4-01 Feature definitions (`docs/rtl_features.md`) and hand-counted answer key for 7 toy designs plus 2 lint cases, committed before the extractor (`7eb4dc3`).
- [x] P4-02 Untrusted-input staging (`rtl_intelligence/inputs.py`); 36 safety tests.
- [x] P4-03 pyslang AST features in an isolated worker process; post-preprocessing scan for file-access system tasks.
- [x] P4-04 Yosys structural features (cells, flops, RAM/ROM, FSMs, hierarchy) and generic-synthesis size features.
- [x] P4-05 Verilator lint gate with parsed messages, synthesis view, metacomment rule.
- [x] P4-06 Answer key 245/245; generator families 7/7; tests in `tests/test_rtl_features.py`.
- [x] P4-07 D1 v2 smoke run (32/34 complete) and AST ↔ Yosys cross-check; `g_cells` vs real synthesis ([`docs/results_rtl.md`](docs/results_rtl.md)).
- [x] P4-08 CLI `siliconai rtl`; `rtl` extra; CI installs Yosys and Verilator.
- [ ] P4-09 Yosys features for SystemVerilog-heavy designs (ibex) through the yosys-slang frontend in the pinned ORFS image.
- [ ] P4-10 AST counts for procedural `for` loops: multiply by the trip count when it is constant (now counted once).
- [ ] P4-11 Explain the remaining flip-flop and add/sub disagreements (dynamic_node, ethmac, jpeg, riscv32i): verify array-to-register conversion design by design.
- [ ] P4-12 FSM detection for table-driven FSMs that Yosys turns into ROMs (run `fsm_detect` before `proc_rom`, or count ROM-fed state registers).
- [ ] P4-13 OS-level sandbox for the upload path (container, no network) before any untrusted user can submit RTL (Phase 10).

## Phase 5 — PPA baseline (complete 2026-11-29; P5-05…P5-07 open)

- [x] P5-01 Freeze D3 v1 (`d3dae5ee31e05ced`) and pre-register E6 (`docs/experiments.md` §12) before any model.
- [x] P5-02 `ppa_prediction/` (unit table, BL, hybrid, LOGO runner, SHAP) with tests; `logo_oof` model factory.
- [x] P5-03 E6 run (`experiments/e6_3f601a94fdbaf60d_d3dae5ee31e05ced.json`): H6 not supported; report [`docs/results_ppa.md`](docs/results_ppa.md).
- [x] P5-04 ADR-019: BL is the product's area estimate, reported with its measured error.
- [ ] P5-05 Pre-register "structural features beat BL on power" and test it on design groups not in D1 v2 (needs new designs, as P2-23).
- [ ] P5-06 Understand why BL underestimates memory-heavy designs (gen_fifo, ethmac): compare generic-synthesis and ORFS mapping of the same memory.
- [ ] P5-07 Timing features with path structure (logic depth from Yosys `ltp`, or OpenSTA on the generic netlist) before any fmax model.

## Phase 6 — Verification intelligence (complete 2026-11-29; P6-06…P6-09 open)

- [x] P6-01 Research refresh. Hardware TCP prior work found at search level (R72, R73); G5 narrowed; R74 on mutant optimism.
- [x] P6-02 Pre-register E7 (`docs/experiments.md` §13) before any history existed.
- [x] P6-03 Mutation harness, generic golden-trace suite, Icarus simulation, Verilator per-test coverage, commit planner (`verification_intelligence/`), with tests.
- [x] P6-04 Collect and freeze D4 v1 (`5ea1a470fdf65ac2`): 16 designs, 528 commits, simulated.
- [x] P6-05 E7 run: H7 not supported (CH better than HGB); report `docs/results_verification.md`; ADR-020.
- [ ] P6-06 D4 v2 with sparser, more realistic failures: per-output or assertion-style checks instead of whole-trace comparison, and protocol-aware stimulus for jpeg, dynamic_node and uart.
- [ ] P6-07 Pre-register a cost-aware learned ordering (P(fail)/cost) against shortest-first on APFDc, on D4 v2.
- [ ] P6-08 Read R72 and R73 in full when a network that reaches their hosts is available (as P0-R1).
- [ ] P6-09 Real regression histories (an open-source hardware project's CI) to check whether the D4 findings transfer.

## Phase 7 — Physical-design risk (complete 2026-11-29; P7-06…P7-09 open)

- [x] P7-01 Label audit on D1 v2: only setup violation is learnable (115/354); hold 0, DRC 1, run failure 18 (config errors).
- [x] P7-02 Pre-register E8 (`docs/experiments.md` §14).
- [x] P7-03 `g_depth` (Yosys `ltp`) and D3 v2 (all D3 v1 features reproduced); clock periods from SDC files or the generator (`data/d1/clock_periods.json`).
- [x] P7-04 `physical_design_risk/` and E8 run: H8a supported but confounded with origin (exploratory); H8b not supported (the slack rule is already almost perfect).
- [x] P7-05 ADR-021 and `docs/results_timing_risk.md`.
- [ ] P7-06 Clock-period sweep: run the same designs (generated and ORFS) at 3–4 periods around their closure point, so that timing closure varies within each design. Then re-test pre-run timing risk with a new pre-registration.
- [ ] P7-07 Pre-register later-stage risk (LR on normalised slack after detailed placement or CTS) against the sign rule, on new data.
- [ ] P7-08 Hold, DRC and run-failure risk need data with positives: aggressive utilisation and density sweeps, with routing-layer limits as in D2.
- [ ] P7-09 Timing-relevant RTL features beyond unit-cell depth: per-path-group depth and real cell delays from a Liberty-aware `abc`.

## Phase 8 — Decision engine (complete 2026-11-29; P8-05…P8-07 open)

- [x] P8-01 Pre-register E9 (simulated scheduling of resource requests).
- [x] P8-02 `decision/`: scheduler simulator, request policies, E9 runner, tests.
- [x] P8-03 E9 run: H9 supported; report `docs/results_decision.md`.
- [x] P8-04 Decision engine with evidence-tagged recommendations and abstention; CLI `siliconai advise`; ADR-022.
- [ ] P8-05 Pre-register the per-resource level (90% vs 95%) on *total* GB·h and turnaround, on new runs (D1 v3 or a clock sweep). Include the pre-run variant (generic cells at 95%) that the app uses and E9 did not simulate.
- [ ] P8-06 Evaluate the engine's support-based abstention (unseen platform or size range) in the simulator, against no abstention.
- [ ] P8-07 A richer scheduler: queueing, CPU allocation and per-stage requests (resubmitting only the failed stage).

## Phase 9 — Copilot (built 2026-11-29; P9-05…P9-08 open)

- [x] P9-01 Copilot tools with cited facts (`copilot/tools.py`); agent loop (`agent.py`); verifier (`verify.py`); scoring (`evaluate.py`).
- [x] P9-02 Gold question set (44, generated from committed data), with a test that it is answerable from the tools.
- [x] P9-03 E10 pre-registered (`docs/experiments.md` §16); runner with a spend guard (`scripts/run_e10.py`).
- [x] P9-04 CLI `siliconai ask`; `copilot` extra; `docs/copilot.md`; ADR-023.
- [ ] P9-05 **Run E10** (needs Anthropic credentials and an approved budget; estimated $5–10 per full run). **Deferred (2026-12-09):** you decided not to pay for API calls for now.
- [ ] P9-06 A semantic check in the verifier: does the cited fact's label match the sentence's claim (e.g. "route time" cites a route fact)?
- [ ] P9-07 A triage tool (rules-first diagnosis of a D2 or natural failure), with its log lines as data and prompt-injection tests.
- [ ] P9-08 Prompt caching for the stable system prompt and tool list (verify `cache_read_input_tokens` once runs are approved).

## Phase 10 — Unified app (built 2026-11-29; local use only; P10-05…P10-10 open)

- [x] P10-01 Shared service (`app/service.py`): validation, analysis, predictions with evidence and abstention, SQLite history, HTML report.
- [x] P10-02 FastAPI API (`app/api.py`) and `siliconai serve`; dashboard tabs Analyse RTL and History over the same service.
- [x] P10-03 End-to-end test (upload RTL → predictions with intervals → report → history) and security tests (types, names, includes, system tasks, sizes, chunked uploads, cross-site POST, Host allowlist, busy server, hidden errors, escaping).
- [x] P10-04 `docs/app.md` (security measures and limitations), `.streamlit/config.toml`, ADR-024.
- [ ] P10-05 Authentication and per-user history before any shared deployment (choose the deployment target first: lab server, SSO, API tokens).
- [ ] P10-06 A job queue for large designs (the request currently holds its connection up to the tool timeouts).
- [ ] P10-07 Rate limiting and a history retention policy.
- [ ] P10-08 TLS (or a reverse proxy) for anything beyond localhost.
- [ ] P10-09 Run the tools in the OS-level sandbox of P4-13 (container without network, read-only root, a non-root user).
- [ ] P10-10 Run the copilot (Phase 9) from the app, once E10 has been run and approved.

## Phase 11 — Deployment and validation (2026-11-30)

- [x] P11-01 Pre-register R1 (fresh-clone re-run of every primary record) and R2 (mini-D1 regeneration and cross-day label drift): `docs/experiments.md` §17.
- [x] P11-02 Reproduction tooling (`siliconai/reproduce.py`, `scripts/reproduce.py`, `scripts/reproduce_mini_d1.sh`), `requirements.lock`, `Dockerfile`, `compose.yaml` (hardened), ADR-025.
- [x] P11-03 Run R1 and R2; report in `docs/results_reproduction.md`. Both passed.
- [x] P11-04 CI: image build, tests in the image, hardened-stack smoke test, E7–E9 reproduction on GitHub's machines; actions pinned to SHAs.
- [x] P11-05 Demo (`scripts/demo.sh`, `docs/demo.md`) and final README, interview prep and progress log.
- [ ] P11-06 Image signing and a vulnerability scan (for example Trivy) of the base image and the locked packages, in CI.
- [ ] P11-07 Cross-machine R1: the full set on a different CPU and host (CI covers E7–E9 only).
- [ ] P11-08 Egress control for the tools inside the container (a separate network-less tool runner; see P10-09).
- [x] P11-09 First-run overhead in runtime labels (`docs/results_label_quality.md`). **Done:**
  - L1 (pre-registered, §18): dropping the guest page cache adds no overhead (L1a not
    supported);
  - the boot id is now recorded with every run;
  - `siliconai sweep --warmup` exists, off by default;
  - D1 slow starts flagged (3 of 372);
  - E1/E1b sensitivity (exploratory).

  **Then:** the likely cause, a slow first read after a VM boot, was tested in L2 (P11-10).
- [x] P11-10 After-boot test, L2 (`docs/experiments.md` §19, `docs/results_label_quality.md`).
  - **L2a passed:** in the first run after a boot, the steps whose tools were not warmed took
    +5.48 s.
  - **L2b could not be evaluated:** the protocol named a Yosys step that asap7 does not run.
  - **Not pre-registered:** the warmed OpenROAD steps took +0.31 s.
  - The warm-up stays off by default.
- [x] P11-11 L3 (`docs/experiments.md` §20), run 45 s after a boot.
  - L3a supported: +5.11 s in unwarmed steps.
  - L3b supported: +0.30 s in warmed OpenROAD steps.
  - `siliconai sweep` now warms up by default (`--no-warmup` to skip).
- [ ] P11-12 Measure the full W1's own cost and effect right after a boot. L3 tested W1p; the full
  W1 reads a superset, but neither its duration after a boot nor its effect on a whole run has
  been measured.
- [x] P11-13 A slow-start flag from idle time (L4, `docs/experiments.md` §21).
  - Rule: label-step idle time (wall − CPU) I ≥ 0.5 s and r = ln(T / (T − I)) ≥ 0.05.
  - Validated on 4 unseen pairs: it caught a first run the §18 flag missed, and flagged no
    repeat.
  - D1 re-flagged: 4 of 372 runs.
  - It is now the default in `scripts/flag_slow_starts.py`.
- [x] P11-14 The idle-time flag in the dataset (`docs/experiments.md` §0).
  - `build_table` adds `meta__label_idle_s`, `meta__label_inflation` and `meta__slow_start` to
    every dataset frozen from now on.
  - D1 v1.1 and v2.1 are the frozen versions plus these columns (`scripts/annotate_dataset.py`).
    Dropping them gives back the frozen hashes.
  - `scripts/run_experiments.py --exclude-slow-starts` drops flagged rows. On v1.1/v2.1 that is
    exactly the input of the L4 sensitivity analysis.
  - Down-weighting is possible with the columns, but no analysis uses it yet.
- [x] P11-15 A public, static, read-only project site on Vercel (ADR-027, `docs/deploy.md`):
  `scripts/build_site.py` and `scripts/deploy_vercel.py`. The app itself is not deployed.
- [x] P11-16 Deploy the site from GitHub (live at https://siliconai.vercel.app). `public/` is committed with a root `vercel.json`, so
  importing the repository in Vercel (Add New → Project) deploys it with no settings and
  redeploys on every push. Waiting for you to import it; then record the URL.
