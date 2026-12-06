# Experiment protocols E1–E4 (pre-registered)

**Written 2026-11-24, before dataset D1 v1 exists and before any model is trained** (TODO P2-04).
Any change after the first E1 run is listed in the change log at the bottom with a reason. This
document fixes primary endpoints, splits, baselines and success criteria in advance, so the
results cannot be tuned to look good.

Hypotheses are defined in [`research/04_novelty_analysis.md`](../research/04_novelty_analysis.md).

## 0. Dataset D1 v1 — inclusion rules

| Rule | Why |
|---|---|
| One ORFS image digest (`openroad/orfs@sha256:620c13d9…`) | Tool version is a confounder (ADR-010) |
| One host fingerprint (CPU model, 4 logical CPUs) | Runtime is machine-specific |
| `concurrency = 1` | Contention distorts runtime labels (Phase 1 pilot) |
| Regression targets: runs with `status = success` only | A failed run has no downstream stages |
| `aborted` runs excluded everywhere | Caused by our infrastructure, not the design |
| `failed` / `timeout` runs kept for outcome-risk work (Phase 7) and the log corpus (H5) | |

Before E1 runs, the dataset is **frozen**: the Parquet file is content-hashed, and every experiment
record stores that hash. Adding runs creates D1 v2; results are never silently mixed.

**Label-quality columns (P11-14, 2026-12-06):**

- **What:** datasets frozen from now on carry three `meta__` columns: `meta__label_idle_s`,
  `meta__label_inflation` and `meta__slow_start`, the §21 idle time, its estimated inflation of
  the total-time label and the slow-start flag. Like every `meta__` column, they are never
  features.
- **Frozen versions are unchanged.** D1 v1.1 (`e2159ad066111a2a`) and D1 v2.1
  (`27a2f8d02503ada3`) are D1 v1 and v2 plus these columns, made by
  `scripts/annotate_dataset.py`. Dropping the columns gives back the frozen hashes, which the
  script and a test check.
- **Use:** `scripts/run_experiments.py --exclude-slow-starts` drops the flagged rows. On D1 v1.1
  and v2.1, the remaining rows are exactly the inputs of the exploratory L4 sensitivity analysis.
  Pre-registered experiments keep using the versions they name.

## 1. Targets, horizons and leakage

- **Stages** *s* ∈ {synth, floorplan, place, cts, route, finish}.
- **Targets** per stage: `ln(wall_s)` and `ln(peak_rss_mb)`; also total flow `ln(Σ wall_s)`.
  Wall time is the sum over the stage's ORFS steps; peak memory is the max (ADR-011).
- **Horizon** *h*: the last stage whose outputs are visible. A model at horizon *h* predicts only
  stages after *h*.
  - `h0` (pre-run): platform, flow-config knobs, design origin. No design-size information (RTL
    features arrive in Phase 4). This is deliberately weak and serves as a floor.
  - `h_synth`: + all synthesis METRICS2.1 values and synthesis wall/memory. **Primary horizon**:
    after cheap synthesis, predict the expensive physical-design cost.
  - `h_floorplan`, `h_place`, `h_cts`, `h_route`: each adds that stage's metrics and measurements.
- **Leakage rules (enforced by tests):** a feature is tagged with the stage that produces it,
  and a model at horizon *h* may only use features tagged ≤ *h*. Run ids, timestamps,
  `repeat_index`, `exit_code` and `status` are never features.

## 2. Splits

- **Primary: leave-one-group-out (LOGO)** over `design_group`. The same RTL on any platform, and
  every member of a generated family, share one group. So the test design's RTL lineage is never
  seen in training.
- **Contrast (E3 only):** random 5-fold over rows. This leaks design identity and is expected to
  look optimistic.
- Repeated runs of the same config always stay in the same group, so repeats can't leak.

## 3. Models

- **Baselines**
  - **B0:** the training median of the target, per platform.
  - **B1:** log-linear `ln(y) ~ a + b·ln(synth cell count) + platform` (from `h_synth` onward).
- **Candidates:** Ridge (standardized features), RandomForest, and scikit-learn
  HistGradientBoosting (GBM).
  - Hyperparameters come from a small fixed grid.
  - They are selected by inner LOGO on the training groups only.
- Seeds are fixed and recorded. Each run writes `experiments/<id>.json` with the params, dataset
  hash, git SHA, seed and metrics (ADR-006).

## 4. E1 — H1: learned models vs baselines on unseen designs

- **Primary endpoints (fixed now):** MAE of `ln(wall)` at horizon `h_synth` for (a) **route** and
  (b) **total-flow** wall time, under LOGO.
- **Secondary endpoints:** the same for every other stage and for peak memory; MdAPE on the original
  scale; R²; underestimation rate (prediction below actual by more than 20%).
- **Uncertainty:** a paired, group-level bootstrap (resample design groups; 2,000 replicates) of
  ΔMAE = MAE(best candidate) − MAE(best baseline).
- **H1 is supported** only if the 95% CI of ΔMAE lies entirely below 0 for **both** primary
  endpoints. Otherwise H1 is reported as not supported.
- **Noise floor:** Phase 1 measured per-stage CV ≤ 6%, which is about 0.06 on the ln scale. An MAE well
  below 0.06 would be implausible and triggers a leakage audit before it is reported.

## 5. E2 — H2: does each observed stage help downstream predictions?

- For each target stage, report MAE and the 90% interval width (from E3's best method) at every
  admissible horizon, under LOGO.
- **H2 is supported** if, for route and finish targets, MAE at `h_place` is lower than at
  `h_synth`, with a group-bootstrap 95% CI of the difference below 0.

## 6. E3 — H3: conformal coverage on unseen designs

- **Nominal coverage:** 90%, on the ln scale, for the primary endpoints (route and total, at
  `h_synth`).
- **Methods**
  - **(i) Naive split-conformal:** the calibration set is a random 25% of the training rows.
  - **(ii) Group-aware conformal:** calibration residuals come from out-of-group predictions,
    using inner LOGO on the training groups (CV+ style).
  - **(iii) CQR:** GBM quantile regression at 5% and 95%, conformalized as in (ii).
  - **(iv) Mondrian by platform:** method (ii) applied per platform.
- **Report:** empirical coverage (group-bootstrap CI) and mean width, under random splits and under LOGO.
- **H3 is supported** if (i) reaches ≥ 88% coverage under random splits but stays below 85% under LOGO,
  **and** some method among (ii)–(iv) reaches ≥ 88% under LOGO. Both directions are reported
  whatever happens.

## 7. E4 — H4: abstention on out-of-distribution inputs

- **OOD score:** mean distance to the 5 nearest training rows in the standardized feature space
  of the `h_synth` model, computed on training groups only.
- **Large error:** |ln(pred/actual)| > ln 1.5 (off by more than 50%).
- **Comparison:** the large-error rate at 80% and 90% coverage when abstaining on the highest OOD
  scores, versus random abstention (mean of 1,000 random draws) and versus abstaining on the widest
  conformal intervals.
- **H4 is supported** if OOD abstention gives a lower large-error rate than random abstention at
  both coverages, with a group-bootstrap CI that excludes 0.

## 8. Threats to validity, acknowledged up front

- **One machine type** (a shared cloud VM, 4 vCPU). Absolute runtimes don't transfer to other
  machines; relative conclusions may.
- **Few design groups** (about 15–20): CIs will be wide. A null result can mean too little data
  rather than no effect.
- **Generated designs are synthetic RTL.** They are tagged, and results are also reported for ORFS
  designs only.
- **Light interactive work** (editing, unit tests) shared the VM during collection. Phase 1 noise
  measurements cover this regime, but it is uncontrolled.

## 9. Exploratory analyses (not pre-registered)

Analyses chosen after seeing a result live in `scripts/exploratory_*.py`, write
`experiments/exploratory_*.json` with `"exploratory": true`, and are reported in a separate,
labelled section. They can motivate a new pre-registered experiment on new data, never a claim.

Results on D1 v1: [`results_d1_v1.md`](results_d1_v1.md).

## 10. E1b — H1b: does the residual hybrid beat the baseline on *new* data? (D1 v2)

**Written 2026-11-25, after the D1 v1 results and before any D1 v2 run was collected.** *Status: run on frozen D1 v2 (`3f601a94fdbaf60d`) with no deviations; H1b not supported. See [`results_d1_v2.md`](results_d1_v2.md).* The
hybrid was found in an exploratory analysis of D1 v1 (§9, `docs/results_d1_v1.md` §6). So it is
judged only on rows that did not exist when it was proposed.

- **Hypothesis H1b.** On unseen design groups, at horizon `h_synth`, the residual hybrid (B1, then
  HGB on B1's residuals) predicts route and total-flow wall time more accurately than B1.
- **Data: D1 v2** = every D1 v1 run plus the runs from `sweeps/gen_validate_v2.yaml` and
  `sweeps/d1_v2.yaml`.
  - The §0 inclusion rules apply: same image, host CPU model, 4 CPUs and concurrency 1.
  - Purpose of the new runs: generated designs on asap7, gf180, ihp-sg13g2 and sky130hd (clock periods
    scaled per platform, see `rtlgen/orfs_design.py`), larger generated sizes, and bundled ORFS designs
    not in D1 v1. No new gcd runs.
- **Stopping rule.** D1 v2 is frozen when `d1_v2.yaml` is complete or after 5 collection chunks,
  whichever comes first. No model is fitted to any new row before the freeze.
- **Split.** LOGO over `design_group`, exactly as in E1. Training uses every row of the other
  groups, old and new.
- **Scored rows (primary).** Only **new rows**: runs absent from `d1_v1.parquet`. Rows from D1 v1
  shaped the hypothesis, so they are not used to judge it.
- **Models.**
  - B1, unchanged.
  - HGB as in E1.
  - **Hybrid:** B1 fitted on the training rows, then HGB fitted to B1's residuals. HGB hyperparameters
    are chosen from the E1 grid by inner GroupKFold(5) on the training groups.
  - Seed 0.
- **Primary endpoints.** MAE of ln(wall) for route and total flow, on the new rows.
- **Uncertainty.** Paired group bootstrap (2,000 replicates) of ΔMAE = MAE(hybrid) − MAE(B1), resampling
  the design groups that have new rows.
- **H1b is supported** only if the 95% CI of ΔMAE lies entirely below 0 for **both** endpoints.
- **Secondary (reported, not judged):**
  1. HGB − B1 on the new rows: does better platform × size coverage remove HGB's deficit?
  2. All three models on all D1 v2 rows.
  3. Results split by origin (ORFS vs generated) and by platform.
  4. Group-OOF conformal (E3 method ii, 90%) with the hybrid as point model, against HGB as point model:
     coverage and mean width on the new rows.
  5. E2 repeated with the hybrid: route MAE at `h_place` minus at `h_synth`, on the new rows.
- **Threats.**
  - The new generated rows belong to existing groups (`gen_*`), so the unseen-*group* test for them
    is about a family the model has never seen on any platform, as in E1.
  - New bundled ORFS designs are few. Their per-group results will be reported individually.

## 11. E5 — H5: log diagnosis on held-out designs and fault variants (D2)

**Written 2026-11-25, after the development-design probes and before any D2 run was collected.** *Status: run on frozen D2 v1 (`3d6cb327b1ed3b5d`) with no deviations. H5a and H5b are not supported: the keyword baseline is significantly better on all three primary endpoints. See [`results_d2.md`](results_d2.md).*
Code: `src/siliconai/log_intelligence/` (`faults.py`, `corpus.py`, `logs.py`, `rules.py`,
`drain.py`); data spec `sweeps/d2.yaml`.

- **Hypothesis H5** (research/04): a template + classifier diagnosis beats a keyword baseline on
  held-out designs *and* held-out fault variants (H5a), and puts a root-cause line in its top 3
  (H5b).
- **Development data, kept apart.**
  - gcd/nangate45 is the development design. It is probed with every injector (yosys and slang frontends; `data/d2/probe/`) and is never part of D2.
  - The keyword baseline and the gold root-cause patterns (`rules.py`) were written from the dev logs only and committed with this section.
- **Data: D2** = every (base, fault) pair of `sweeps/d2.yaml`:
  - 13 base designs, one per design group. 6 are bundled ORFS designs on 4 platforms and 7 are generated families on 5 platforms.
  - Each base gets 26 faults in 8 classes, plus 1 clean run.
  - The 2 slang-frontend bases skip the 9 RTL-frontend faults. In this image slang writes the same single line for all of them (dev probe 5), so no log-based method could separate them.
  - 333 planned runs, one at a time, same image and host type as D1.
  - Out-of-memory and timeout limits are scaled to each base's D1 clean run (peak RSS, wall time).
- **Stopping rule.** D2 is frozen when the plan is complete or after 6 collection chunks,
  whichever comes first. No model is fitted to any D2 run before the freeze.
- **Unit and input.** One run is one example. The input is the run's ORFS step logs in flow order,
  followed by its console log, loaded with the caps in `logs.py`. Nothing else is used: no exit
  code, no config.
- **Labels.**
  - A run whose status is `failed` or `timeout` is labelled with its *injected* class, decided before it ran.
  - **Masked** injections (the flow still succeeded) are excluded from classification; their rate is reported per (class, variant).
  - Clean runs that succeed form the `success` set, used for the anomaly endpoint. A clean run that fails is excluded and reported.
- **Classes (8):**
  - syntax_error, elaboration_error, missing_file, sdc_error;
  - floorplan_capacity (utilization/density/outline too small for cells or power grid);
  - routing_resources (too few routing layers; the dev probe shows either `GRT-0232` congestion or a detailed-router crash);
  - out_of_memory;
  - timeout.
  - The dev probe found these injections masked or misattributed, so they are not in D2: impossible clock, warning-only SDC errors, low `PLACE_DENSITY`, routing-layer adjustment, and a single routing layer (a configuration error).
- **Models.** All fixed: no tuning on D2. Seed 0.
  - **B-kw:** `rules.keyword_predict`. Ordered regex rules; `unknown` counts as wrong.
  - **M-tpl (the learned model under test):**
    - Drain (depth 4, similarity 0.5) is fitted on the training runs' lines.
    - Each run becomes a template-count vector. Test-run lines that match no learned template are ignored.
    - TF-IDF (sublinear tf, smoothed idf), then logistic regression (C = 1, balanced class weights).
  - **Secondary:**
    - M-raw: TF-IDF of masked word uni- and bigrams (min_df 2), then the same logistic regression.
    - M-svc: linear SVM (C = 1, balanced) on M-tpl's features.
- **Splits.**
  - **S-design:** leave one design group out (13 folds).
  - **S-variant:** for each (class, variant), train on all other labelled runs and test on that (class, variant). Every class has ≥ 2 variants, so every labelled run is predicted exactly once.
- **Primary endpoints.**
  - **P1:** macro-F1 over the 8 classes under S-design. Δ = F1(M-tpl) − F1(B-kw). 95% CI by group bootstrap: 2,000 replicates, resampling design groups and recomputing both macro-F1s on the pooled rows.
  - **P2:** the same under S-variant. The bootstrap still resamples design groups, because rows are clustered by design.
  - **P3 (evidence):** top-3 hit rate under S-design. A run is a hit if one of its 3 evidence lines matches `rules.GOLD[true class]`. Runs whose log contains no gold line are excluded (count reported).
    - M-tpl ranks a run's lines by the coefficient of their template for the *predicted* class (later line first on ties) and keeps 3 distinct texts.
    - The baseline B-ev is `rules.error_line_evidence`: the last 3 distinct lines containing "error".
    - Δ = hit(M-tpl) − hit(B-ev), with a group-bootstrap CI.
- **Criteria.**
  - **H5a** is supported only if the CI lower bound is > 0 for **both** P1 and P2.
  - **H5b** is supported only if the CI lower bound for P3 is > 0.
  - H5 = H5a and H5b. Each is reported separately.
- **Secondary (reported, not judged).**
  1. M-raw and M-svc against M-tpl, on both splits.
  2. Per-class F1, confusion matrices, and macro-F1 by origin (ORFS vs generated).
  3. Anomaly detection.
     - (a) The score is the share of a run's lines whose template does not occur in the clean runs of the training groups. AUROC for failed vs clean under S-design.
     - (b) Novel-class detection: for each class c and group g, train M-tpl without class c and group g, then score group g's runs by 1 − max class probability. AUROC for class-c runs (novel) against the others (known), pooled.
  4. B-kw's triggering line as an evidence list of length 1: its hit rate.
  5. The 12 natural D1 failures in `data/d2/natural/` (labels committed with this section):
     - M-tpl is trained on all labelled D2 runs, and B-kw is applied as is;
     - each run is reported individually with its prediction and top-3 evidence; for the 2 `novel` runs, the max probability.
  6. The manifestation table: outcome of every (class, variant) per base.
- **Threats.**
  - **The data:** injected faults are cleaner than real failures. One tool image, one host type, 13 design groups.
  - **The baseline is tuned on dev logs:** this favours B-kw, a deliberate strong-baseline choice.
  - **The gold patterns share an author with B-kw:** they are close to its rules. So S4 favours B-kw, which is why P3 compares against the generic error-line heuristic instead.
  - **The natural failures were read before their labels were fixed.** Some keyword-rule prefixes, GPL and IFP, come from general ORFS knowledge and were not seen in the dev logs. S5 is a sanity check, not evidence.

## 12. E6 — H6: PPA from RTL features on unseen designs (D1 v2 × D3 v1)

**Written 2026-11-29, before any model was fitted on RTL features and before any PPA target was
looked at against them.** What was already seen is disclosed under *Threats*. *Status: run on frozen D1 v2 × D3 v1 with no deviations (`experiments/e6_3f601a94fdbaf60d_d3dae5ee31e05ced.json`). H6 not supported: ΔMAE −0.022 [−0.167, +0.101]. See [`results_ppa.md`](results_ppa.md).*

PPA prediction is a platform feature here, not a research claim (`research/04` lists RTL→PPA as
mature, with GNN state of the art). E6 asks a narrower, practical question: do structural RTL
features add anything to a one-number size measure?

- **Hypothesis H6.** On unseen design groups, the residual hybrid predicts post-synthesis
  standard-cell area more accurately than the log-linear size baseline BL. The hybrid is BL,
  then HGB on BL's residuals, using all RTL features.
- **Data.**
  - D1 v2 (frozen, `3f601a94fdbaf60d`) joined with D3 v1 (frozen, `d3dae5ee31e05ced`,
    `data/d3/d3_v1.manifest.json`) by design name, after removing the platform suffix.
  - **Included:** designs whose D3 row is complete (lint not `fail`, AST, Yosys and generic
    stages all ok).
  - **Excluded, rule fixed now:**
    - ibex: no Yosys features;
    - mock-alu: stopped by the lint gate;
    - riscv32i on asap7: its ORFS top is `riscv_top`, with memory macros, not the `riscv` core
      the features describe.
  - **Unit:** one design × platform. Targets are the **median over that unit's runs**. Synthesis
    knobs (`SYNTH_HIERARCHICAL`) vary between runs and are absorbed by the median.
  - **Data-quality check, reported:** the within-unit spread of each target, as max/min − 1.
  - Expected size: 32 designs, 16 design groups (7 generated, 9 ORFS), about 134 units.
- **Features.** The D3 `ast_*`, `y_*` and `g_*` features plus platform one-hot. **No ORFS metric
  is a feature.** A test enforces that only those prefixes reach the models.
- **Targets** (ln scale; medians per unit):
  - **Primary:** `ln(synth stdcell area)` (`m__1_synth__synth__design__instance__area__stdcell`).
  - **Secondary:**
    - `ln(synth stdcell count)`;
    - `ln(fmax at floorplan)`, the earliest timing ORFS reports (`m__2_1_floorplan__floorplan__timing__fmax`);
    - `ln(total power at floorplan)`. This uses OpenSTA's default switching activity, not a
      workload, so it is a proxy only.
- **Split.** LOGO over `design_group`, as in E1. All units of a design group, on every platform,
  are held out together.
- **Models.**
  - **B0:** platform median.
  - **BL (baseline):** `ln(y) ~ a + b·ln(g_cells) + platform one-hot` (OLS), where `g_cells` is the
    generic-synthesis cell count from Yosys.
  - **Hybrid (primary candidate):** BL, then HGB on BL's residuals with all features. The grid is
    the E1 HGB grid, selected by inner GroupKFold(5) on the training groups.
  - **Secondary candidates:** Ridge, RF and HGB on all features (E1 grids, inner GroupKFold).
  - Seed 0.
- **Primary endpoint.** MAE of `ln(area)`, over units, under LOGO.
- **Uncertainty.** Paired group bootstrap (2,000 replicates, resampling design groups) of
  ΔMAE = MAE(hybrid) − MAE(BL).
- **H6 is supported** only if the 95% CI of ΔMAE lies entirely below 0. Otherwise it is
  reported as not supported. If the CI lies entirely above 0, the baseline is better, and that
  is reported too.
- **Secondary (reported, not judged).**
  1. All models on all four targets: MAE, MdAPE on the original scale, R² (ln scale).
  2. The hybrid − BL bootstrap for the three secondary targets.
  3. Results by origin (ORFS vs generated) and by platform.
  4. **Feature-set ablation** with Ridge and HGB:
     - AST only (no synthesis at all);
     - AST + Yosys structural;
     - all features.
     This asks how much each extraction step buys.
  5. **SHAP** (TreeExplainer): mean |SHAP| of the hybrid's residual model and of HGB, fitted on
     all units, for the primary target. Descriptive only: an explanation of a model, not
     evidence of causes.
- **Threats, acknowledged up front.**
  - **Already seen (Phase 4, exploratory):** `g_cells` vs the synthesis *cell count* on these same
    designs, Spearman 0.965. That informed the choice of BL. Area, fmax and power have not been
    looked at against any RTL feature. No model has been fitted.
  - **Origin of the hybrid's form:** E1b (runtime), where it was not supported. It is reused
    here unchanged, not tuned.
  - **16 groups:** CIs will be wide. Generated families dominate the unit count (23 of 32
    designs).
  - **Platforms:** area depends on the platform's cell library. Platform enters as one-hot, so
    an unseen platform is out of scope.
  - **Timing and power targets** depend on clock constraints and default activity that differ
    per design. They are secondary for that reason.

## 13. E7 — H7: learned test prioritisation on a simulated RTL regression history (D4)

**Written 2026-11-29, before D4 is collected.** The harness (`verification_intelligence/`) was
smoke-tested on `counter` and `gen_alu` with 6 commits each. Only that it ran, the test costs and
the coverage were looked at; no test outcome was inspected. *Status: run on frozen D4 v1
(`5ea1a470fdf65ac2`) with no deviations (`experiments/e7_5ea1a470fdf65ac2.json`). H7 not
supported; CH is significantly better: ΔAPFD −0.013 [−0.024, −0.001]. See
[`results_verification.md`](results_verification.md).*

**Prior work found at search level (not read in full; the hosts are blocked in this container):**
- an ASP-DAC 2022 paper on ML-based RTL regression test *selection* from regression, code-change
  and test history;
- a hierarchy-aware regression test prioritisation paper for hardware with an APFDc variant
  (HAPFDc);
- Luo et al. (ICSME 2018), which found that mutant-based evaluations *overestimate* TCP
  performance on real faults.

So E7 does not claim to be the first hardware TCP study. It is a reproducible, open, mutation-based
benchmark with a pre-registered comparison, and research gap G5 is narrowed accordingly.

### D4: the simulated history (labelled `history_origin = simulated_mutation`)

- **Candidate designs**, all single-clock:
  - generated: `addtree` (inputs 8, width 8), `mac` (lanes 2, width 8), `fifo` (depth 8,
    width 8), `fsm` (16 states, 2 inputs, 4 outputs, seed 2), `crc` (width 8), `alu` (width 16),
    `mult` (width 8);
  - hand-written (`tests/data/rtl`): `counter`, `mac_pipe`, `fsm_seq`, `regfile`, `tree_top`,
    `alu_case`, `gen_lanes`;
  - ORFS (pinned image; RTL not committed): `gcd`, `spi`, `uart`, `aes`, `picorv32`,
    `riscv32i` (core `riscv`), `jpeg`, `dynamic_node`.
- **Exclusion rules, applied mechanically:** a design is excluded if any of these holds:
  - its ports are unsupported: not exactly one 1-bit clock, or an inout;
  - the clean design fails to compile in Icarus;
  - the Verilator coverage build fails;
  - it has fewer than 8 valid mutation sites.

  A test whose golden trace differs between 3 clean runs is dropped as nondeterministic.
- **Suite:** the generic suite of `tbgen.py`, 10–12 tests per design. A test fails if its output
  trace differs from the clean design's, it times out (limit: 20× its clean time, at least 5 s),
  or the simulator errors.
- **Commits:**
  - Per design, seed 0. Up to **30 buggy commits** draw valid mutation sites *without
    replacement*: 1 site, or with probability 0.2 two non-overlapping sites.
  - Then 8 clean commits touch 1–2 site lines without changing anything.
  - The order is shuffled.
  - A buggy commit whose mutant does not compile is a build break. It is kept in history and
    never scored.
- **Freeze:** D4 v1 is content-hashed with a manifest before E7 runs.
- **Clarification, before any collection (logged in the change log):** mutation sites are taken
  only from modules instantiated under the top. Otherwise unused modules, such as aes's inverse
  cipher, would give mutants that no test can detect. pyslang elaborates with `SYNTHESIS`
  defined, as in Phase 4.

### Prioritisation

- **Unit:** one test run, (commit, test).
- **Features:** computed only from the design's *earlier* commits and from the clean design.
  - `cost`: ln(cycles), the test's simulated length. This is also its cost.
  - `hist_rate`: the test's failure rate over earlier commits (0 with no history), plus
    `hist_n`, the number of earlier commits.
  - `last_fail`: whether it failed in the previous commit. `fails_last5`: failures in the last
    5 commits.
  - `cov_changed`: the fraction of changed lines the test covers on the clean design (Verilator
    line + branch points with hits > 0). A changed line with no coverage point (for example a
    continuous assignment) counts as covered by every test. `cov_any`: whether it covers at
    least one changed line.
  - `cofail`: over earlier buggy commits that changed a line within ±2 lines of a line changed
    now, the fraction in which this test failed. `cofail_n` is the number of such commits;
    `cofail` is 0 when there are none.
  - The test's stimulus mode (one-hot).
- **Orderings:**
  - **R:** random. Expected APFD as the mean over 200 seeded permutations.
  - **S:** shortest first.
  - **H:** `hist_rate` descending.
  - **CH (the comparator):** `cov_changed` desc, then `hist_rate` desc. This is the strongest
    non-learned ordering we could name in advance.
  - **HGB (the primary candidate):** scikit-learn `HistGradientBoostingClassifier` with
    `max_iter=200`, `learning_rate=0.1`, `random_state=0`, all other parameters default, no
    tuning. Tests are ordered by P(fail).
  - **LR (secondary):** logistic regression on standardised features, C = 1.
  - All ties are broken by cost ascending, then by test name.
- **Training rows:** every (commit, test) row of the training designs, including clean commits
  and build breaks; a build break's rows are labelled failing.

### Evaluation

- **Primary split:** leave-one-design-out. Each design is its own group: the generated designs
  are one per family, and the hand-written and ORFS designs are distinct.
- **Scored commits:** buggy commits that built and have ≥ 1 failing test.
- **Primary endpoint:** APFD averaged over all scored commits of the held-out designs. APFD
  treats each failing test as one fault, as in CI test prioritisation:
  APFD = 1 − Σ pos_i / (n·m) + 1/(2n), for n tests of which m fail.
- **Uncertainty:** paired design-level bootstrap (2,000 replicates) of
  ΔAPFD = APFD(HGB) − APFD(CH).
- **H7 is supported** only if the 95% CI of ΔAPFD lies entirely above 0.
- **Secondary (reported, not judged):**
  1. APFDc with cost = cycles (Elbaum et al., severity 1).
  2. Every ordering against CH and against R.
  3. Per-design APFD.
  4. **Temporal split:** train on the first half of every design's commits, score the second
     halves.
  5. **HGB ablations:** without coverage features; without history features (`hist_*`,
     `last_fail`, `fails_last5`, `cofail*`).
  6. **Mutation score:** the fraction of buggy commits that some test detects, per design and
     per operator class.
  7. Rank of the first failing test.
- **Threats, acknowledged up front:**
  - Mutants are not real bugs, and mutant-based TCP results tend to be optimistic (Luo et al.).
  - Golden-trace tests are stricter than assertion-based checks, so almost any visible change
    fails some test.
  - The suites are generic random stimulus, not engineered tests.
  - About 12 designs pass the rules, so CIs will be wide.
  - Coverage is measured on the clean design only.
  - Cost is simulated cycles, not time.

## 14. E8 — H8: signoff timing risk on unseen designs (D1 v2 × D3 v2)

**Written 2026-11-29, before any risk model was fitted and before any label was looked at
against any feature.** *Status: run with two logged deviations (the period check; HGB
all-missing columns), `experiments/e8_3f601a94fdbaf60d_4f335cdcc476bb58.json`.*
- *H8a is supported as pre-registered, but an exploratory check shows the label is confounded
  with design origin.*
- *H8b is not supported: the floorplan-slack rule is already almost perfect.*

*See [`results_timing_risk.md`](results_timing_risk.md).*

What had been looked at:
- the label base rates;
- the slack and fmax *units* per platform, to normalise slack by the clock period.

Base rates on the 354 successful D1 v2 runs:

| Label | Positives |
|---|---|
| Setup violation at signoff (`finish` WNS < 0) | 115 (32%) |
| Hold violation | 0 |
| DRC errors after routing | 1 |
| Run failure (failed or timeout) | 18 runs in 6 design × platform combinations, mostly configuration errors that the preflight (P2-10) now blocks |

So **setup violation is the only learnable risk label in D1**. Hold, DRC and run-failure risk are
out of scope for lack of positives. That limitation is reported, not worked around.

Setup violation is also nearly constant within a design group: 10 of 18 groups always fail and
6 never do. So the question is whether an *unseen* design closes timing at its clock.

- **Unit:** one D1 v2 run (`status = success`). **Label:** `m__6_report__finish__timing__setup__ws` < 0.
- **Clock period T:**
  - generated designs: the generator period × `PERIOD_SCALE[platform]` (`rtlgen/orfs_design.py`);
  - ORFS designs: the `SDC_FILE` of the platform's `config.mk` in the pinned image.
  - **Check:** T must agree with 1/fmax + WNS at floorplan within 1% on every run; otherwise the
    run is reported and excluded. *(Deviation, logged before any model was fitted: this
    equality was a wrong assumption. ORFS's fmax comes from register-to-register paths, while
    WNS also covers I/O paths with input/output delays. So the valid check is
    1/fmax + WNS ≤ T(1 + 1%), which every run passes. Equality holds on 217 of 354 runs; see
    the change log.)*
- **New RTL feature (D3 v2):** `g_depth`, the longest topological path in cells of the generic
  netlist (Yosys `ltp -noff` after `synth -flatten`). D3 v2 must reproduce every D3 v1 feature
  exactly; otherwise the build is investigated before E8 runs.
- **Split:** LOGO over `design_group`.
- **Endpoint:** Brier score (a proper scoring rule: it rewards calibration and discrimination).
- **Uncertainty:** paired group bootstrap (2,000 replicates) of ΔBrier.

### H8a: before the run (RTL features + clock period)

- **Rows:** runs whose design has a complete D3 v2 row. This excludes ibex, mock-alu, and
  riscv32i on asap7, whose top differs. 16 groups.
- **Candidate LRa:** logistic regression, L2, C = 1, standardised features
  `[ln g_depth, ln T, ln g_cells]` + platform one-hot.
- **Baseline B0:** the training-fold prevalence per platform (the global prevalence for an
  unseen platform).
- **H8a is supported** only if the 95% CI of ΔBrier = Brier(LRa) − Brier(B0) lies entirely
  below 0.

### H8b: after floorplan (the earliest STA in ORFS)

- **Rows:** all 354 runs, 18 groups.
- **Candidate LRb:** logistic regression, L2, C = 1, standardised
  `[WNS_fp / T, sign · ln(1 + |TNS_fp| / T)]` + platform one-hot.
- **Baseline rule:** P(violation) = 1 if WNS_fp < 0, else 0.
- **H8b is supported** only if the 95% CI of ΔBrier = Brier(LRb) − Brier(rule) lies entirely
  below 0.

### Secondary (reported, not judged)

1. PR-AUC (average precision) and expected calibration error (ECE, 10 equal-width bins) for
   every model.
2. HGB (`HistGradientBoostingClassifier`, defaults, `random_state=0`) at both horizons:
   - before the run: all D3 v2 features + ln T + platform + the `cfg__*` knobs;
   - after floorplan: LRb's features + all `h_floorplan` metrics.
3. **Progressive risk:** LRb's form with the normalised WNS/TNS of each later stage (global
   place, detailed place, CTS, global route). Brier and PR-AUC per stage.
4. Results by origin and by platform.
5. A reliability table (predicted vs observed rate per bin) for LRa and LRb.

### Threats, acknowledged up front

- 16–18 groups, and labels nearly constant within a group, so the effective sample is
  about the number of groups.
- Clock periods were chosen per design by its authors, or scaled from one gcd period for the
  generated designs, so T carries the designers' own expectations.
- `g_depth` counts unit cells of Yosys's generic library, not real delays.
- Floorplan STA has no wire delay, and ORFS repairs timing after it, so floorplan slack can be
  pessimistic as well as optimistic.

## 15. E9 — H9: resource requests from calibrated predictions (simulated scheduling, D1 v2)

**Written 2026-11-29, before any request policy was simulated.** *Status: run with no deviations
(`experiments/e9_3f601a94fdbaf60d_4f335cdcc476bb58.json`). H9 supported: ΔMLR −0.211
[−0.329, −0.080]. See [`results_decision.md`](results_decision.md).* The only check on D1 v2 for
E9 was that the post-synthesis stages' wall time and peak memory are complete (they are, for
all 354 runs).

PLAN §12 asks the decision engine for "offline regret / simulated scheduling on held-out runs".
The decision tested here is the one research gap G1 names:
- **When:** after synthesis.
- **What:** the memory and the time limit to request for the rest of the flow (floorplan →
  finish).
- **Why it matters:** a batch scheduler kills a job that exceeds either request, and the job is
  re-run. Over-requesting wastes reserved capacity.

All of this is a **simulation** of a scheduler on recorded runs. It claims no production
savings (`research/07`).

### Simulated scheduler (fixed now)

- **Per run:**
  - P = max peak memory over floorplan, place, CTS, route and finish (GB);
  - W = the sum of their wall times (h).
- **A policy requests (M, L).** Attempt 1 then goes like this:
  - **Memory kill** if P > M. It happens at the first stage s* whose peak exceeds M, after the
    earlier stages plus half of s*.
  - **Time kill** if W > L, at L.
  - If neither happens, the attempt finishes at W.
  - The attempt occupies t₁ = its end time.
- **After a kill:**
  - The next attempt requests 2 × max(the previous request, the per-platform training maximum),
    for whichever resource ran out; the other request is kept.
  - This repeats until the run completes, as a user would.
- **Outputs per run:**
  - cost = Σₖ Mₖ · tₖ (GB·h reserved);
  - turnaround = Σₖ tₖ;
  - kills = the number of failed attempts.
- **Oracle:** M = P, L = W, with cost P · W.
- **Regret:** log-regret = ln(cost / oracle cost).

### Policies (all fitted per LOGO fold on the training groups only)

- **STATIC_Q90 (comparator):** per platform, the 90th percentile of the training runs' P and W.
  It is design-agnostic and aims at about 90% success.
- **CONF (primary candidate):** B1, i.e. `ln(y) ~ ln(synth cell count) + platform` (§3), fitted
  separately for ln P and ln W.
  - The request is exp(upper bound), where the upper bound is the point prediction plus the
    one-sided 90% conformal quantile of B1's *group-out-of-fold* residuals (y − ŷ) on the
    training groups (as in E3 method (ii), one-sided).
- **Secondary policies:**
  - STATIC_MAX: the per-platform training maximum;
  - POINT_1.5: the B1 point prediction × 1.5, a common rule of thumb;
  - CONF at 80% and 95%;
  - CONF_PRE: CONF with D3's `g_cells` in place of the synthesis cell count, before any run;
    only designs with complete D3 v2 rows, riscv32i on asap7 excluded as in E8.

### Evaluation

- **Split:** LOGO over `design_group`, 18 groups. Every run is scored once, when its group is
  held out.
- **Primary endpoint:** mean log-regret over runs.
- **Uncertainty:** paired group bootstrap (2,000 replicates) of ΔMLR = MLR(CONF) − MLR(STATIC_Q90).
- **H9 is supported** only if the 95% CI of ΔMLR lies entirely below 0.
- **Secondary (reported, not judged):**
  1. Per policy: kill rate (runs with ≥ 1 kill), mean turnaround / W, total GB·h, mean
     log-regret.
  2. ΔMLR of every policy against STATIC_Q90.
  3. Results by platform and by origin.
  4. **Early abort** with the ADR-021 timing rule: if floorplan WNS < 0, recommend stopping after
     floorplan. Report the hours saved on runs that do end with a violation, and the runs
     wrongly stopped. This is descriptive only, since whether to stop is a user choice.

### Threats, acknowledged up front

- The kill model (half of the failing stage; doubling on retry) is a simplification.
- Peak memory here is small, MB to a few GB. Only ratios are meaningful.
- B1 errs most on unseen platform × size combinations (E1).
- Runs per group are unequal: generated families have up to 38 runs. The group bootstrap
  accounts for clustering but not for the weighting.
- STATIC_Q90 knows nothing about the design. That is the point of the comparison, and also why
  CONF is expected to do well: a strong result here would be expected, not surprising.

## 16. E10 — H10: an evidence-tagged copilot on a gold question set

**Written 2026-11-29, before any model call.** *Status: **not run.** On 2026-11-29 the user chose
to build the copilot without paid API calls. Running E10 needs Anthropic credentials and an
explicit spend confirmation (`scripts/run_e10.py --confirm-spend --budget-usd N`). This protocol
stays fixed until then.*

- **System under test:** `src/siliconai/copilot/`.
  - Model: `claude-opus-5-5`, adaptive thinking, effort `medium`, server-side refusal fallback
    (`fallbacks: "default"`).
  - A Messages API tool loop, at most 8 steps, over 8 read-only tools (runs, stage statistics,
    experiment records, ADRs, decision engine).
  - The final answer comes through `submit_answer` as sentences tagged
    OBSERVED, RESULT, DECISION, PREDICTED, RECOMMENDED, INFERRED or ABSTAIN, each with fact ids.
- **Gold set:** `data/copilot/gold_questions.json`, 44 questions, sha256 `01007d59…`.
  - Built by `scripts/build_copilot_gold.py` from the committed data, so its expected values are
    computed, not recalled.
  - Categories: run lookups 8, aggregates 6, experiment results 10, decisions 5, recommendations
    7 (2 of them where the engine must abstain), timing risk 3, out of scope 5 (must abstain).
  - A test checks that a perfect answer to every question can be built from tool output alone.
- **Scoring (per question, all-or-nothing):**
  - every expected number appears, to the precision the answer shows;
  - every expected phrase appears;
  - every expected fact id is cited;
  - or, for out-of-scope questions, the answer abstains and makes no numeric claim.
- **Verification (per sentence):**
  - *citation validity:* cited ids were returned by a tool in this conversation;
  - *grounding:* every number matches a cited fact.
  - This is pure code; the model is never asked whether it was right.
- **H10 (two primary criteria, both required):**
  1. copilot accuracy: the lower bound of the 95% bootstrap CI over questions (2,000 replicates)
     is ≥ 0.80;
  2. copilot sentence grounding rate ≥ 0.95, pooled over all non-abstaining sentences.
- **Secondary (reported, not judged):**
  - **closed-book arm:** the same model and prompt with only `submit_answer`, scored on content
    only (it cannot cite), with the paired difference in content accuracy;
  - citation validity;
  - accuracy by category;
  - abstention on the 5 out-of-scope questions;
  - stop reasons;
  - cost per question.
- **Budget:** the runner stops before a question would exceed `--budget-usd`. Agreed budget: none
  yet. The earlier estimate was about $5–10 per full run.
- **Threats:**
  - The same author wrote the tools and the gold set: the questions are answerable by design,
    and they probe faithfulness more than open-ended reasoning.
  - n = 44; one run; the model is not deterministic.
  - The closed-book comparison is expected to favour the copilot on data questions. Its useful
    signal is how often the closed-book model *invents* numbers instead of abstaining.

## 17. R1 and R2 — fresh-clone reproduction (Phase 11)

Written on 2026-11-30, before any reproduction run. These are checks of the repository, not new
hypotheses about EDA.

### R1: do the committed experiment records regenerate from a fresh clone?

- **Scope:** every primary record:
  - E1, E2, E3 and E4 (D1 v1), from one invocation, as originally (E4 reuses E1's out-of-fold
    predictions);
  - E1b (D1 v2, with D1 v1 as the seen rows);
  - E5 (D2 v1), E6 (D1 v2 × D3 v1), E7 (D4 v1), E8 and E9 (D1 v2 × D3 v2).

  Exploratory records are out of scope. E10 has no record.
- **Environment:**
  - a `git clone` of the pushed branch, at the commit that adds this section and the tooling, into
    an empty directory;
  - a container image built from that clone's `Dockerfile`:
    - Ubuntu 24.04, pinned by digest, with its Python 3.12;
    - Python packages from `requirements.lock`, pinned to the development environment's
      versions (the experiments ran on Python 3.13 with the same versions; only `pillow`
      differs);
  - no access to the development workspace, caches or uncommitted files.
  - Same VM type (4 vCPU) as the original runs. A different machine would be a stronger test; none
    is available.
- **Code:** the clone's HEAD, not each record's original commit. The claim being tested is "the
  repository as it stands reproduces the numbers it reports".
- **Procedure:** `scripts/reproduce.py` runs each experiment's original command, then compares
  the new record with the committed one, leaf by leaf.
- **Comparison rules:**
  - `git_sha`, `finished_at`, `runtime_s` and `elapsed_s` are ignored;
  - strings, booleans, integers and nulls must be equal;
  - lists must have equal length; dictionaries must have the same keys;
  - two NaNs are equal;
  - floats are **identical** if they agree to a relative 1e-9 (absolute 1e-12 near zero), and
    **close** if they agree to a relative 1e-6 (absolute 1e-9). Otherwise they are **different**.
- **Pass criterion (per record):** no *different* leaf and no structural difference (keys, lengths,
  types). *Close* leaves are allowed, but are counted and reported. **R1 passes if all 10 records
  pass.** Every hypothesis verdict is a leaf, so a pass implies all verdicts are unchanged.
- **If a record fails:** report it, and do not edit the committed record. Diagnose the cause:
  - re-run it in the development environment (Python 3.13) to separate the environment from the
    code;
  - if it still fails, re-run it at the record's own commit to separate code drift from
    non-determinism.
- **Secondary (descriptive):** wall time per experiment.

### R2: does a fresh clone regenerate D1 runs, and how far do labels move across days?

- **Runs:** the default configuration of six D1 v1 design configurations, each run once,
  sequentially, with nothing else running on the machine:
  - `gcd` on nangate45 and on sky130hd;
  - `spi` on ihp-sg13g2;
  - `uart` on asap7;
  - generated `mult` (width 8) and `addtree` (8 inputs × 8 bits), both on nangate45.

  That is 5 design groups. Spec: `sweeps/d1_mini.yaml`; ORFS image pinned by digest
  (`620c13d9…`, as D1).
- **Reference:** the D1 v1 runs with the same configuration hash (`44136fa3`). gcd and the other
  ORFS designs have 2–3 repeats from 2026-11-24; the generated designs have 1.
- **One command:** `scripts/reproduce_mini_d1.sh` runs the sweep, exports the registry, freezes a
  mini dataset, compares the runs with D1, and runs E1 on the mini dataset.
- **Criteria (pre-registered):**
  1. **Results identical:** every ORFS metric that is not a time or memory measurement (names
     matching `runtime`, `_s` at the end, `elapsed`, `cpu` or `memory` are excluded) equals the D1
     value exactly, in every step of every run.
     - Basis: across D1's existing repeats of these configurations, all such metrics were
       identical, including the one pair recorded on different days (`gcd` on asap7).
  2. **Runtime labels:** per ORFS step lasting ≥ 0.5 s, the median over all steps of
     |ln(new wall time / geometric mean of the D1 repeats)| is ≤ 0.10.
     - Basis: about 3× the within-day median of 0.026–0.034 seen in D1's repeats.
     - The only cross-day pair in D1 (`gcd` on asap7, 2026-11-24 vs 25) had a median of 0.105,
       so this criterion may fail. If it does, that is a finding about cross-day label noise.
  3. **Memory labels:** the same statistic for per-step peak memory is ≤ 0.05. Within-day medians
     in D1 are 0.002–0.012.
  4. **Pipeline:** the command freezes the mini dataset and E1 completes on it.
     - No claim is made from E1's numbers: 6 runs, 5 groups.
     - A dry run on these 6 runs' existing D1 v1 rows completed in 225 s.
- **Reported, not judged:**
  - the per-step ratio distribution;
  - the whole-flow wall-time ratio per run;
  - the largest step-level deviation.

## 18. L1 — first-run overhead in runtime labels (P11-09)

Written on 2026-12-01, before any L1 run. This checks the labels, not a modelling hypothesis.

### Why

- **R2:** one regenerated run took 2.03× its D1 time. The extra time was in steps that normally
  take under a second: `write_binary_libs`, `6_1_merge`, `1_2_yosys` and `4_rsz_lec`.
  `docs/results_reproduction.md` has the details.
- **The same steps in D1:**
  - `write_binary_libs` (outside every label) has a median of 0.08 s, but takes 6.8–10.0 s in
    three runs.
  - `1_2_yosys` feeds the synth label, `4_rsz_lec` the cts label, and `6_1_merge` the finish
    label, so the overhead reaches E1's primary target `y__total__ln_wall`.
- **Already checked against the logs (exploratory, 2026-12-01):** the step converts liberty files
  into a cache shared by all runs in a workspace, and its log says how many it converted.
  - **Converting is cheap:** `uart` on asap7 converted 5 libraries in about 1 s, in D1 and in R2.
  - **The slow cases converted nothing:**
    - D1's `aes` on asap7: 8.2 s, the first run after a reboot;
    - D1's `sai_mac` on ihp-sg13g2: 6.8 s, after a 4.6-hour pause;
    - R2's first run: 7.5 s, the first ORFS run after the machine booted.
- **Hypothesis:** the overhead is the time to read the image's tool installations and platform
  files from disk when they are not in the page cache.

### Design

- **Design and platforms:** `gcd`, default configuration (`44136fa3`), on all 5 platforms, with
  the ORFS image pinned by digest (`620c13d9…`).
- **Workspace:** one new workspace for all L1 runs (not D1's).
- **Setup:** one `gcd` run per platform fills the workspace's binary-liberty cache. These runs
  are not analysed. Every L1 run's `write_binary_libs` log must then report 0 libraries
  converted; a run that converts any is reported and excluded.
- **Blocks:** 10, that is 2 replicates × 5 platforms, in the order nangate45, sky130hd, asap7,
  ihp-sg13g2, gf180, then again. Each block runs three conditions:
  1. **COLD:** drop the page cache (`sync`, then `echo 3 > /proc/sys/vm/drop_caches`), then run
     `gcd`.
  2. **WARM:** run `gcd` again, immediately.
  3. **WARMED:** drop the page cache, run the warm-up W1, then run `gcd`.
- **W1, the warm-up under test:** in a container from the same ORFS image, with no network, read
  every regular file under:
  - `tools/install` (OpenROAD, Yosys, kepler-formal);
  - `/opt/orfs-python` (the Python environment that runs KLayout for `6_1_merge`);
  - the Python standard library, and the shared libraries that `openroad`, `yosys`,
    `kepler-formal` and `python3` link against;
  - `flow/scripts`, `flow/util` and `flow/platforms/<platform>`.

  No flow step runs.
- **Conditions of measurement:** nothing else runs on the machine; one run at a time.

### Measurements

- **Per run:** T, the sum of the step wall times in the stages synth to finish (the input of the
  `y__total__ln_wall` label), plus each step's wall time and peak memory.
- **Per block:** W1's duration.

### Criteria (pre-registered)

- **L1a, a cold page cache causes an overhead:** the median over the 10 blocks of
  ln(T_COLD / T_WARM) is ≥ 0.05, and the ratio is > 0 in at least 9 of the 10 blocks.
- **L1b, W1 removes it:** the median over blocks of ln(T_WARMED / T_WARM) is ≤ 0.03, and the
  ratio is ≤ 0.10 in every block.
  - Basis: the within-day noise in D1's repeats has per-step medians of 0.026–0.034.
  - L1b is interpreted only if L1a passes.
- **Descriptive:**
  - which steps carry the overhead (per-step median ln(COLD / WARM));
  - the overhead per platform;
  - W1's duration;
  - peak memory in each condition.

### What follows from each outcome (decided now)

- **L1a and L1b pass:**
  - the sweep runner runs W1 before the first run of each platform in each sweep invocation;
  - the host fingerprint records the boot id, so runs after a reboot can be identified later.
- **L1a passes, L1b fails:** the warm-up becomes a discarded `gcd` run per platform, the WARM
  condition, which L1 measures.
- **L1a fails:** the cold-cache explanation is rejected and P11-09 stays open.

### D1 impact (exploratory)

- **The flag rule comes first:** the rule that flags D1 runs as affected is written and committed
  after L1's results and before any sensitivity analysis is computed.
- **Sensitivity:** E1 and E1b are re-run with the flagged runs removed. The changes in their
  ΔMAE and verdicts are reported as exploratory.
- **No verdict changes:** the pre-registered E1 and E1b results stand as reported.

### Addendum: the flag rule (2026-12-01, after L1's results, before any sensitivity analysis)

- **Rule:** a D1 run is flagged as a slow start if its `write_binary_libs` step took more than
  1.0 s + 0.5 s per liberty file it converted. The count comes from the step's log.
- **Why this step:**
  - it is outside every label;
  - it is the first OpenROAD step of every run (after the two Yosys steps), so it is where the
    OpenROAD binary is first loaded (corrected on 2026-12-01: the first version said "the first
    tool step"; the rule is unchanged);
  - it does nearly the same work for every design.

  So it marks a run whose tools started slowly, whatever the cause.
- **Basis:**
  - in L1, runs that converted nothing took at most 0.16 s;
  - converting 5 asap7 libraries took 1.0–1.9 s (D1, R2 and L1's setup).
- **Known before writing it:**
  - **Flagged:** the rule flags 3 of D1's 372 runs:
    - `gcd` on asap7 (`44136fa3_r0`) and `aes` on asap7 (`f1ace752_r0`), both in D1 v1;
    - `sai_mac_l4_w8` on ihp-sg13g2 (`44136fa3_r0`), added in D1 v2.

    These were already listed in TODO P11-09.
  - **Not known:** any sensitivity result.
- **Sensitivity, as stated above:**
  - E1 on D1 v1 without the 2 flagged rows;
  - E1b on D1 v2 without the 3 flagged rows, with D1 v1 without its 2 as the seen rows.

  Both use the committed code and the development environment. They are compared with the
  committed records (ΔMAE per target, verdicts).

## 19. L2 — does a warm-up remove the first-run overhead after a boot? (P11-10)

Written on 2026-12-02, about two minutes after the VM booted, before anything read the ORFS
image in this boot. It follows L1 (§18), which rejected the page-cache explanation.

### Why one boot is enough

- **The hypothesis** (from L1's exploratory results): after a VM boot, the first read of each
  file is slow. Files read once stay fast, even after the guest's page cache is dropped.
- **Why a single boot normally gives only one condition:** a run uses all the tools, so with or
  without a warm-up is one condition per boot.
- **The design that gets around it:** warm up only some tools, then read the answer per step.
  Each ORFS step uses one main tool:
  - `write_binary_libs` and the other OpenROAD steps use OpenROAD;
  - `1_1_yosys_canonicalize` and `1_2_yosys` use Yosys;
  - `4_rsz_lec` uses kepler-formal (the first equivalence check);
  - `6_1_merge` uses ORFS's Python environment with KLayout (`/opt/orfs-python`).

### Design

- **Before anything reads the ORFS image in this boot:**
  - start Docker;
  - read the L1 workspace's binary-liberty cache (`workspace/l1/runs/objects/binary_libs`) on
    the host, so that cache is not a cold-file confound;
  - every run uses that workspace, which already holds every platform's converted libraries.
- **W1p, the partial warm-up:** W1 (§18), restricted to:
  - `tools/install/OpenROAD` and `tools/install/yosys`, and the shared libraries `openroad` and
    `yosys` link against;
  - `flow/scripts`, `flow/util` and `flow/platforms/asap7`.

  It does not read kepler-formal, `/opt/orfs-python` or the Python standard library.
- **Sequence:**
  1. W1p for asap7;
  2. `gcd` on asap7, default configuration: **FIRST**;
  3. `gcd` on asap7 again: **SECOND**;
  4. `gcd` on gf180, twice (descriptive: tools warm, gf180's platform files cold);
  5. drop the page cache, then W1p for asap7 again (descriptive: its read time once every file
     has been read in this boot).
- **Conditions:** nothing else runs on the machine; one run at a time; the ORFS image is pinned by
  digest.

### Criteria (pre-registered)

For a step s, let extra(s) = wall(FIRST, s) − wall(SECOND, s).

- **L2a, the boot was cold (negative control):** extra(`6_1_merge`) + extra(`4_rsz_lec`) ≥ 1.5 s.
  These steps' tools were not warmed. R2's first run after a boot had +3.4 s and +1.6 s in them;
  in L1 the median extra was ≤ 0.07 s.
- **L2b, the warm-up removes the overhead of what it read:** extra(`write_binary_libs`) +
  extra(`1_2_yosys`) ≤ 0.5 s. These steps' tools were warmed. R2 had +7.4 s and +2.2 s in them.
- **Interpretation:**
  - L2b is interpreted only if L2a passes. Otherwise there was no cold state to remove, and L2 is
    inconclusive.
  - If both pass, `siliconai sweep --warmup` (the full W1, which reads everything W1p reads and
    also kepler-formal and the Python environment) becomes the default.
  - If L2a passes and L2b fails, the warm-up stays off and P11-10 stays open.
- **Descriptive:**
  - every step's extra time;
  - T (§18) for FIRST and SECOND;
  - the gf180 pair;
  - W1p's first and second read times;
  - whether FIRST is flagged as a slow start (§18 addendum rule).

### Known limits, stated in advance

- **One pair, no replication:** a second fresh boot would be needed. The thresholds are far
  from L1's measured noise to compensate.
- **The step-to-tool mapping is approximate:** steps share system libraries, and `make` and
  `bash` run before every step. Small, shared costs fall on whichever step comes first.

## 20. L3 — the corrected replication of L2 (P11-11)

Written on 2026-12-02, after L2's results and before any L3 data. L3 runs at the start of a
later session, on a freshly booted VM.

### Why

- **L2a passed:** in the first run after a boot, the steps whose tools the warm-up did not read
  took 5.48 s extra.
- **L2b could not be evaluated:** §19 named `1_2_yosys` as a warmed step, but in this ORFS version
  asap7 synthesizes inside OpenROAD's `1_synth` and runs no Yosys step.
- **The post-hoc value:** the OpenROAD steps asap7 does run had +0.31 s. That is not evidence,
  because the steps were chosen after the data was seen. L3 tests the same claim on new data,
  with the steps fixed in advance.

### Design

Identical to §19, run with `python scripts/run_l2.py --experiment l3`:

- the run repeat indices are 21 and 22;
- the records are `data/l3/` and `experiments/l3.json`.

**Precondition:** nothing reads the ORFS image in the boot before L3 starts. Check it with the
uptime and the boot id, and record both.

### Criteria (pre-registered)

- **L3a, the boot was cold:** extra(`6_1_merge`) + extra(`4_rsz_lec`) ≥ 1.5 s. These steps use
  Python with KLayout and kepler-formal, which W1p does not read.
- **L3b, the warm-up removes the overhead of what it read:** extra(`write_binary_libs`) +
  extra(`1_synth`) ≤ 0.5 s. Both are OpenROAD steps, and W1p reads OpenROAD.
  - L3b is interpreted only if L3a passes.
- **If both pass:** `siliconai sweep --warmup` (the full W1) becomes the default.
- **If L3a fails:** L3 is inconclusive, because the boot was not cold.
- **If L3a passes and L3b fails:** the warm-up stays off.

## 21. L4 — a slow-start flag from idle time, validated on unseen runs (P11-13)

Written on 2026-12-06, about 2 minutes after a VM boot (the first version said 10; corrected
before any L4 run), before anything read the ORFS image in this boot. The rule below was designed on D1, L1, L2 and R2. It is validated only on L3's runs,
whose CPU times had not been examined, and on new runs.

### Why

- **The §18 flag misses later cold tools:** it looks only at `write_binary_libs`. L2 and L3 had
  first runs whose OpenROAD was warm but whose Python/KLayout and kepler-formal were not.
- **Idle time catches any tool:** a cold start is time spent waiting for the disk, not
  computing. Exploration showed that a step's idle time (wall − user − sys CPU) is about 0 s
  when warm and about equal to the extra time when cold.
  - In L2's first asap7 run: `6_1_merge` 3.78 s, `4_rsz_lec` 1.74 s, `write_binary_libs` 0.12 s;
    about 0.0 s in the repeat.
  - In D1, the median run has 0.06 s of idle time in total.

### The rule (fixed now)

- **Idle per step:** idle(s) = max(0, wall(s) − user(s) − sys(s)).
- **For a run:**
  - I = the sum of idle(s) over the steps in the label stages (synth to finish);
  - T = the sum of their wall times, which is the `y__total__ln_wall` input;
  - r = ln(T / (T − I)): how much the total-time label would shrink without the idle time.
- **Flag:** a run is flagged if I ≥ 0.5 s and r ≥ 0.05. The 0.05 is just above the within-day
  noise of 0.026–0.034.

### Validation data

- **L3's four runs** (`data/l3`): FIRST and SECOND of `gcd` on asap7 and on gf180.
- **New runs, before anything else reads the ORFS image in this boot, with no warm-up:**
  - `gcd` on asap7 twice, FIRST and SECOND;
  - then `gcd` on nangate45 twice.
- **Setup:** the L1 workspace's binary-liberty cache is read first, as in §19. The runs use
  repeat indices 31 and 32, and are saved in `data/l4/`.

### Ground truth and criteria (pre-registered)

- **Ground truth:** for each FIRST run, g = ln(T_FIRST / T_SECOND), its measured inflation against
  its immediate repeat.
- **V1, sensitivity:** every FIRST run with g ≥ 0.10 is flagged.
- **V2, specificity:**
  - no SECOND run is flagged;
  - no FIRST run with g < 0.02 is flagged.
- **Grey zone:** FIRST runs with 0.02 ≤ g < 0.10 are reported, not judged.
- **Descriptive:**
  - r against g for each FIRST run;
  - the §18 rule's flags on the same runs.
- **The rule passes if V1 and V2 both hold.**

### What follows

- **If it passes:**
  - the idle-time rule replaces the §18 rule in `scripts/flag_slow_starts.py` (the §18 flags are
    still reported);
  - D1 is re-flagged;
  - the E1/E1b sensitivity analysis is re-run for the new flagged set (exploratory).
- **If it fails:** the §18 rule stays, and the failure is reported.

## Change log

| Date | Change | Reason |
|---|---|---|
| 2026-11-24 | Initial version | — |
| 2026-11-24 (before any data or result) | §3: hyperparameters are selected by inner **GroupKFold(5)** on the training groups instead of inner LOGO | Compute: inner LOGO costs about 16× more fits per outer fold on a 4-vCPU VM; GroupKFold is still group-aware |
| 2026-11-24 (before any data or result) | §4: the primary comparison is **HGB (the pre-declared main model, ADR-005) vs the better of B0/B1**. Ridge and RF are reported as secondary | Choosing the best of three candidates after seeing test errors would bias the comparison toward H1 |
| 2026-11-24 (before any data or result) | §6: E3 uses HGB with fixed hyperparameters (learning_rate 0.1, max_leaf_nodes 15, min_samples_leaf 5) and CQR uses the same settings with quantile loss | Keeps E3's nested group-OOF calibration affordable; E3 is about calibration, not accuracy |
| 2026-11-25 (first E1 attempt crashed before producing any number) | HGB models drop feature columns that are entirely missing in the training rows (`DropAllMissing`) | scikit-learn 1.9.1's HGB crashes while binning an all-NaN column, which happens when a LOGO fold's training groups never report some metric. The column carries no information, so the model is unchanged in substance |
| 2026-11-25 (after E4 ran) | E4's secondary comparison against "abstaining on the widest conformal intervals" was not implemented | Group-OOF intervals have constant width, so the comparison is degenerate for method (ii); it was not part of the H4 criterion. Reported as a deviation; TODO P2-20 |
| 2026-11-29 (E7, before D4 collection) | Mutation sites are restricted to modules instantiated under the top | Sites in unused modules (e.g. aes's inverse cipher) give mutants that no test can detect. No D4 data existed yet |
| 2026-11-29 (E8, before any risk model was fitted) | The period check 1/fmax + WNS = T (±1%) is replaced by 1/fmax + WNS ≤ T(1 + 1%) | The equality failed on 137 of 354 runs, always with 1/fmax + WNS *below* T (ratio 0.15–0.99). ORFS's fmax comes from register-to-register paths, while WNS includes I/O paths constrained by input/output delays (dynamic_node sets input delays of up to 2.1 ns against a 2.0 ns clock). Applied literally, the rule would have dropped 39% of runs for a reason unrelated to the period. Every run passes the inequality, so no run is excluded. The periods come from the SDC files, or from the generator code that wrote the SDCs |
| 2026-11-29 (first E8 attempt crashed before producing any number) | E8's HGB classifiers drop feature columns that are entirely missing in the training rows (`DropAllMissing`, as in E1) | scikit-learn 1.9.1's HGB crashes while binning an all-NaN column (here a `cfg__*` knob that no run in some training folds sets). The column carries no information; the secondary HGB models are unchanged in substance, and the primary logistic models are not affected |
| 2026-11-30 (before any reproduction run) | Added §17: R1 (fresh-clone re-run of every primary record) and R2 (mini-D1 regeneration and cross-day label drift) | Phase 11 acceptance: fresh-clone reproduction of a headline experiment |
| 2026-11-30 (after R1 jobs A and B had passed; CI only) | CI's cross-machine re-run of E7–E9 accepts documented alternative values, listed in `experiments/reproduction/known_differences.json` (one E8 value). **R1 itself is unchanged:** same VM type, no alternatives | CI run 60 failed E8 on a runner without AVX-512. OpenBLAS's kernels for such CPUs change one logistic model's PR-AUC by a relative 1.3e-5; this was reproduced locally by forcing the kernel. The CI check is not pre-registered evidence |
| 2026-12-01 (before any L1 run) | Added §18: L1 (first-run overhead in runtime labels: cold page cache and a warm-up) | TODO P11-09, from R2's 2.03× run |
| 2026-12-01 (after CI runs 67 and 70; CI only) | `known_differences.json` also lists 0.9571589, the E8 value observed on AMD EPYC 7763 runners (AVX2 only). The 2026-11-30 entry's value came from forcing OpenBLAS kernels on an AVX-512 Xeon, which the real CPU does not reproduce | Two CI failures on that CPU, with the value printed. R1 is unchanged |
| 2026-12-02 (2 minutes after a boot, before any L2 run) | Added §19: L2 (a partial warm-up in a fresh boot; warmed vs unwarmed steps of the first run) | TODO P11-10, after L1 rejected the page-cache explanation |
| 2026-12-02 (after L2, before any L3 data) | Added §20: L3, L2 with the warmed steps asap7 actually runs (`write_binary_libs`, `1_synth`) | L2b named `1_2_yosys`, which asap7 does not run, so it could not be evaluated |
| 2026-12-06 (about 10 minutes after a boot, before any L4 run) | Added §21: L4, a slow-start flag from idle time (wall − CPU), validated on L3 and new runs | TODO P11-13: the §18 flag misses first runs whose later tools were cold |
| 2026-12-06 (after L4; no experiment re-run) | §0: new datasets carry the §21 label-quality columns; D1 v1.1 and v2.1 add them to the frozen versions | TODO P11-14: analyses can exclude or down-weight flagged runs without a separate script. Frozen hashes are unchanged |
