# Architecture Decision Records

Status values: **Proposed** (awaiting your review) · **Accepted** · **Superseded**.

---

## ADR-001 — One repository, modular monolith
- **Status:** Accepted (by your direction to merge four projects into one).
- **Context:** four separate projects would duplicate data plumbing and fail to show integration.
- **Alternatives:** separate repos; microservices.
- **Choice:** one Python package with internal module boundaries.
- **Rationale:** shared run registry and features; simplest deployment.
- **Trade-offs:** module boundaries must be enforced by discipline and tests, not by the network.

## ADR-002 — Data engine before models; reorder Phase 2 as "Data engine + Runtime"
- **Status:** Accepted (approved 2026-11-24, end of Phase 0).
- **Context:** every module needs real tool outputs. Runtime/memory labels exist only if we run
  the flow ourselves.
- **Alternatives:** start from external datasets (CircuitNet, OpenABC-D); start from synthetic data.
- **Choice:** Phase 1 brings up the toolchain and a pilot. Phase 2 builds the sweep runner and the
  runtime models on the data it produces.
- **Rationale:** external datasets don't confirm runtime/memory labels; synthetic labels are
  not acceptable for headline results.
- **Trade-offs:** compute-bound; first ML results come later than with a downloaded dataset.

## ADR-003 — Primary research contribution: uncertainty-aware cross-stage flow-cost prediction
- **Status:** Accepted (approved 2026-11-24, end of Phase 0).
- **Context:** `research/04` scoring. RTL→PPA and congestion are mature; flow cost + UQ are thin.
- **Alternatives:** RTL→PPA as headline; LLM copilot as headline; verification ranking as headline.
- **Choice:** H1–H4 as the primary contribution; log corpus (H5) as the supporting contribution.
- **Rationale:** feasible on CPU, measurable, reproducible, defensible.
- **Trade-offs:** less "flashy" than an LLM headline; the novelty depends on the systematic search.

## ADR-004 — SQLite + Parquet; defer PostgreSQL
- **Status:** Accepted (approved 2026-11-24, end of Phase 0).
- **Context:** single-user, write-light workload.
- **Choice:** SQLite for the registry/metadata; Parquet for analytic datasets.
- **Trade-offs:** no concurrent writers. Migrate (SQLAlchemy Core keeps this cheap) if Phase 10 needs it.

## ADR-005 — Tabular gradient-boosted trees over GNNs
- **Status:** Accepted (approved 2026-11-24, end of Phase 0).
- **Context:** no GPU; hundreds to low thousands of rows; tabular stage metrics.
- **Choice:** linear baselines → RF → XGBoost (+ quantile). No PyTorch in the plan.
- **Trade-offs:** cannot learn netlist structure directly. This is acceptable because RTL→PPA SOTA
  is not our claim.

## ADR-006 — Experiment tracking: JSON records first, MLflow later if justified
- **Status:** Accepted (approved 2026-11-24, end of Phase 0).
- **Choice:** each experiment writes `experiments/<id>.json` (params, dataset hash, git SHA,
  metrics, seed). Adopt MLflow when comparisons become painful (more than about 50 runs).
- **Trade-offs:** no UI at first; the Streamlit page can render the JSON.

## ADR-007 — Hand-implemented conformal prediction
- **Status:** Accepted (approved 2026-11-24, end of Phase 0).
- **Choice:** implement split-conformal, CQR and Mondrian ourselves, with property tests that
  check coverage on synthetic data. MAPIE stays an optional cross-check.
- **Rationale:** about 100 lines of code; deep understanding for interviews; few dependencies.

## ADR-008 — Log diagnosis: classical pipeline first, LLM optional
- **Status:** Accepted (approved 2026-11-24, end of Phase 0).
- **Choice:** Drain templates → features → linear/GBM classifier + anomaly detector + evidence lines.
  An LLM may later *phrase* explanations, but only from the extracted evidence.
- **Rationale:** measurable (F1, evidence precision), cheap, no hallucinated causes.

## ADR-009 — Labels only from real tools; synthetic elements are tagged
- **Status:** Accepted (project rule).
- **Choice:** generated RTL and injected faults are allowed and are recorded as `design_origin`
  and `injected_fault` columns. All metrics and labels come from actual tool runs.

## ADR-010 — Route to OpenROAD: official ORFS Docker image, pinned by digest
- **Status:** Accepted (Phase 1, 2026-11-24).
- **Context:** none of OpenROAD/OpenSTA is packaged in Ubuntu apt; the GitHub release API is not
  reachable from this cloud session; a source build is estimated at ~1 h.
- **Alternatives tried / considered:** (a) prebuilt release binaries: blocked here; (b) source build:
  slow, and pins nothing beyond our own build; (c) **Docker image `openroad/orfs`**; (d) OpenLane 2
  (needs Nix or Docker anyway); (e) your own machine.
- **Choice:** (c). Image `openroad/orfs@sha256:620c13d94b80290ccaa6d6d7fbaef9632bdb06ba7e6aedb88da845159b840c09`
  (built 2026-11-23; contains Yosys 0.68+post, OpenROAD, KLayout). Every run records this digest.
- **Rationale:** one artifact pins every tool version; the same image runs on any Linux/WSL2 machine,
  so data generation can move to your machine later without changing tool versions.
- **Trade-offs / caveats:** in this cloud container the Docker daemon is not started by default; we
  start `dockerd` manually as a background process. The `openroad -version` string inside the
  image reports `unknown`, so the **image digest is the version of record**. A `latest` tag moves:
  datasets must only mix runs with the same digest (enforced in Phase 2 dataset build).

## ADR-011 — Runtime/memory labels come from ORFS's in-container per-step measurement
- **Status:** Accepted (Phase 1).
- **Context:** wrapping `docker run` with GNU time would measure the Docker CLI (≈32 MB), not the
  tools. ORFS's `scripts/run_command.py` already appends, per command, `Elapsed time … CPU time …
  Peak memory …KB` measured inside the container.
- **Choice:** parse those lines per step (`eda/orfs_parse.py`); sum wall/CPU over commands in a
  step, take max peak memory. GNU time (`eda/runner.py`) is used for tools we run directly on the host.
- **Trade-offs:** we depend on ORFS's log format; a regex unit test on real log excerpts guards it,
  and a step with no timing line is stored with NULL timing rather than guessed.
- **Amended by ADR-015:** a timing line that belongs to a nested sub-step is subtracted, not added.

## ADR-012 — scikit-learn HistGradientBoosting instead of XGBoost
- **Status:** Accepted (Phase 2, 2026-11-24).
- **Context:** ADR-005 chose gradient-boosted trees; D1 has hundreds of rows, not millions.
- **Alternatives:** XGBoost, LightGBM.
- **Choice:** `sklearn.ensemble.HistGradientBoostingRegressor` (native NaN handling, quantile loss
  for CQR). No extra dependency.
- **Trade-offs:** fewer tuning knobs; XGBoost can be added as a cross-check if HGB looks limiting.

## ADR-013 — Generated designs are bind-mounted read-only into the ORFS image
- **Status:** Accepted (Phase 2).
- **Context:** ORFS expects designs under `flow/designs/<platform>/<name>/` inside the image.
- **Choice:** `rtlgen` writes `config.mk` + SDC + RTL on the host. The run mounts that one
  directory read-only at its ORFS path. Only `sai_*` names may be mounted (never shadows a
  bundled design), and only plain absolute paths (no `--mount` syntax injection).
- **Trade-offs:** v1 supports nangate45 only, reusing gcd's fine power grid for small blocks.

## ADR-014 — Collection in ≤ 2 h chunks; committed JSONL is the durable registry
- **Status:** Accepted (Phase 2).
- **Context:** this container stops background jobs (dockerd included) after 2 h and is
  reclaimed when idle. SQLite in the git-ignored workspace is not durable.
- **Choice:** each chunk restarts dockerd, runs a budgeted `siliconai sweep`, then
  `siliconai export` writes sorted JSONL to `data/d1/registry/` and the chunk's ORFS logs to
  `data/d1/logs/<chunk>.tar.gz`, and both are committed. `siliconai import` restores the registry
  in a fresh container. Runs whose labels were contaminated are removed with `siliconai forget`,
  and parser fixes are applied with `siliconai reparse`; both append to `data/d1/corrections.jsonl`.
- **Trade-offs:** git holds data (a few MB). This is acceptable at this scale; move to object storage if it grows.

## ADR-015 — Nested sub-steps, clean re-runs, and correcting recorded data
- **Status:** Accepted (Phase 2, 2026-11-24). Found while collecting D1 chunk c04.
- **Context:** three defects surfaced while collecting D1.
  - **(1) Nested timing counted twice.** ORFS runs the logic-equivalence check inside CTS
    (`4_rsz_lec` in `4_1_cts`) and inside the final report (`6_final_lec` in `6_report`). It
    echoes the check's `Elapsed time` line into the parent log, and the parent's own line already
    includes that time. Summing per ADR-011 counted it twice, inflating cts and finish labels by up
    to 2.4× on large designs. A survey of all 223 multi-line logs found only this pattern.
  - **(2) A killed run leaves `5_2_route.tmp.log`.** The schema correctly rejected the step name,
    which crashed chunk c04 before the run was recorded.
  - **(3) Re-runs reused stale outputs.** Nothing cleared a variant's directories first, so a
    re-run let ORFS `make` reuse an earlier attempt's results. One run (`aes_gf180_44136fa3_r0`,
    left half-done by an interrupted probe) was recorded as a 29 s success with 591 s of stale
    step logs.
- **Choice:**
  - A step whose (single) timing line appears in another step's log is nested in it. The parent
    keeps its own lines minus the nested ones, so steps add up to the flow time exactly. If the
    subtraction would go negative, the parser warns and sums instead.
  - `X.tmp.log` is recorded as step X, unfinished (no timing). Other unrecognized names are skipped.
  - If step records are rejected, the run is still recorded and the error is logged.
  - Before each run, the sweep deletes that variant's `results/`, `objects/`, `logs/` and
    `reports/`.
  - Recorded data is corrected only by reproducible commands that append to a corrections log:
    `siliconai reparse` re-parses runs from their original logs (run records untouched), and
    `siliconai forget` removes a contaminated run so it is re-collected.
- **Verification:** after the correction, Σ step time ≤ container wall time for every run (max
  ratio 0.995; it was up to 1.12, or 20× for the stale run). Only the cts and finish labels changed
  (median ×0.79 and ×0.89). The Phase 1 report was regenerated, and its corrected numbers are
  marked in PROGRESS.md. No model had been trained, and D1 had not been frozen.
- **Trade-offs:** nesting is detected from identical timing lines (wall, CPU and peak memory to
  the recorded precision), not from ORFS internals. An exact coincidence between unrelated steps is
  negligible, and the negative-remainder guard catches implausible cases.


## ADR-016 — Drain template mining implemented in the repository
- **Status:** Accepted (Phase 3, 2026-11-25).
- **Context:** E5 needs log templates learned from training runs only, with a `match` that never
  learns from test runs, so a held-out design cannot leak into the template set. Installing the
  `drain3` package was refused by this environment's permission policy.
- **Choice:** `log_intelligence/drain.py` is a small, tested implementation of Drain (fixed-depth
  prefix tree, token-similarity threshold). Parameters are depth 4 and similarity 0.5, fixed in the protocol.
  - It masks paths, quoted strings, hex and stand-alone numbers before parsing. Message codes such as `GPL-0301` and units such as `um^2` are kept.
  - `add`/`fit` learn; `match` only looks up.
  - Line length and token count are capped, because logs are untrusted.
- **Consequence found in E5 (post hoc):** masking every stand-alone number also erases make's exit
  code, so `Error 247` (killed for memory) and `Error 2` become one template. A later version
  should keep exit codes and message IDs (TODO P3-13). Under the pre-registered protocol the masking
  was not changed after seeing D2.
- **Trade-offs:** about 150 lines to maintain, and no upstream fixes. It is easy to audit, and its behaviour is fixed by tests.

## ADR-017 — Faults are injected as read-only overlay designs; RTL faults skipped on the slang frontend
- **Status:** Accepted (Phase 3, 2026-11-25).
- **Context:** fault injection must not modify the ORFS image or the original design. It must be
  reproducible from the repository, and every faulted run must be tied to a known label decided before it runs.
- **Choice:**
  - Each faulted design is a directory `sai_fi_<name>_<hash>`. It holds the base `config.mk` followed by an injection block, plus mutated copies of RTL/SDC where the fault needs them. It is bind-mounted read-only next to the original design (as for generated designs, ADR-013).
  - The directory name hashes the fault's identity (platform, base, group, class, variant), so a run ID names its fault uniquely within a corpus. It does *not* hash the generated content: after an injector change (as with P3-11) the same fault keeps its name. A new corpus therefore needs its own workspace, and its records must say which code version built it.
  - Flow variables that the platform config reassigns are injected with make's `override export`, for example the routing layers on nangate45.
  - On the two bases whose ORFS config uses the slang frontend, the 9 RTL-frontend faults are skipped. In this image slang prints the same single line ("Design elaboration failed") for all of them, so no log-based method could separate them, and including them would only add noise labels.
- **Known defect (post hoc, results_d2 §3):** copying a mutated RTL file into the overlay breaks
  a *relative* `` `include `` in the original source directory. On aes this turned 7 syntax and
  elaboration injections into missing-include failures. **Fixed (P3-11, 2026-11-29):** a mutated bundled top file now
  adds its original directory to `VERILOG_INCLUDE_DIRS`. The re-probe on aes (`data/d2/probe/p3_11_aes_include.*`) shows
  all 8 RTL-mutating faults failing with their injected class. D2 v1 itself is frozen and unchanged.
- **Trade-offs:**
  - Injected faults are cleaner than real failures.
  - Some injections do not manifest on every design (25 of 320 on D2). They are reported, not relabelled.

## ADR-018 — RTL features: three tools, one synthesis view, untrusted input handled in two layers
- **Status:** Accepted (Phase 4, 2026-11-29).
- **Context:**
  - RTL features feed the PPA baseline (Phase 5) and, later, the risk models.
  - Users will upload RTL, so it is untrusted input. Yosys evaluates `$readmem*` while
    elaborating, so it can be made to read files.
  - No single tool gives source-level and hardware-level features for every design.
- **Choice:**
  - **pyslang for source-level (AST) features**, from the elaborated design.
    - It runs in a separate `python -I` process through `run_tool`, with a timeout and a
      memory limit.
    - Preferred over Pyverilog for full SystemVerilog support (research/06).
  - **Yosys's own Verilog frontend for hardware-level features:**
    - coarse cells after `opt -nodffe -nosdff` (as in `synth`), with RAM and ROM counted
      separately;
    - FSMs via `fsm_detect -ignore-self-reset`;
    - generic `synth` cell counts as a technology-independent size measure.
  - **Verilator `--lint-only` as the gate.** A `fail` stops the pipeline. Unknown Verilator
    metacomments are downgraded, because they are version-specific directives.
  - **One synthesis view for all three tools:**
    - `SYNTHESIS` defined;
    - delays ignored;
    - all files form one compilation unit;
    - a missing `` `timescale `` is a warning.
  - **Untrusted input:**
    - staged into a private directory: bare names, size limits, `` `include `` of bare names
      only;
    - file-access system tasks refused **twice**: lexically (comments removed), then on the
      preprocessed token stream in the AST worker, which defeats macro token pasting. Yosys
      runs only after both checks pass.
- **Alternatives rejected:**
  - **Banning token pasting outright.** It was my first version, and it refused aes, jpeg and
    ibex: licence banners contain ``` `` ```, and ibex's assertion macros paste tokens.
  - **Running the Yosys stage in the ORFS image** (which has the yosys-slang frontend). It is
    heavier, needs Docker for every request, and the host Yosys reads 32 of 33 D1 RTL designs.
    It is kept as P4-09 for ibex.
- **Trade-offs:**
  - AST and Yosys features disagree on real designs (results_rtl.md §5). Yosys removes
    constant flops, infers ROMs and turns arrays into registers. Both families are kept, and
    the disagreements are documented, not reconciled.
  - The upload path still lacks an OS-level sandbox (P4-13).

## ADR-019 — The PPA estimate is the log-linear size baseline, not a learned model
- **Status:** Accepted (Phase 5, 2026-11-29). Based on E6 (`docs/results_ppa.md`).
- **Context:** E6 compared four models against BL on unseen design groups:
  - BL: ln(area) from ln(Yosys generic cell count) and platform;
  - the residual hybrid, Ridge, RF and HGB, using all RTL features.
- **Findings:**
  - No model beat BL significantly. Pure tree models were significantly worse.
  - On real ORFS designs, BL's MAE is 0.215 against the hybrid's 0.377.
- **Choice:**
  - Area and cell count are estimated with BL, and the estimate is reported with its measured
    error: median 25.5% on unseen designs, larger for memory-heavy designs.
  - No fmax estimate is offered. Nothing beat BL, and BL was barely better than the platform
    median.
  - Power is not offered until a pre-registered test on new designs confirms the secondary
    finding (structural features beat BL on a default-activity power proxy). See TODO P5-05.
- **Trade-offs:**
  - BL ignores design structure, so it cannot tell two designs of equal generic size apart.
  - It needs a Yosys generic synthesis, which takes seconds to a minute on the D1 designs;
    AST-only estimates are 2.0–2.7× worse (E6 ablation).

## ADR-020 — Regression ordering uses the failure-history heuristic, not a learned ranker
- **Status:** Accepted (Phase 6, 2026-11-29). Based on E7 (`docs/results_verification.md`).
- **Context:** E7 compared learned rankers with simple orderings on D4, a simulated mutation
  history of 16 designs, in a pre-registered test:
  - HGB was significantly *worse* than coverage+history (CH): ΔAPFD −0.013 [−0.024, −0.001].
    It was also worse in the temporal split.
  - Logistic regression tied CH.
  - History-based orderings beat random by about 0.1 APFD, and by about 0.25 on commits where
    failures are sparse.
  - Coverage added nothing measurable over history.
- **Choice:**
  - The product orders tests by failure history (H), with coverage of the changed lines as the
    first key when coverage exists (CH).
  - Where test costs differ a lot, shortest-first is shown as well. It had the best
    cost-weighted APFDc, because most tests fail together in D4.
- **Trade-offs:**
  - D4's golden-trace suites make failures unrealistically dense (median 80% of tests fail per
    bug), which compresses every APFD difference.
  - A learned ranker might help on a realistic suite. That needs D4 v2 and a new
    pre-registration (P6-06, P6-07). It is not assumed.

## ADR-021 — Timing risk: the floorplan-slack sign after floorplan; no pre-run timing risk yet
- **Status:** Accepted (Phase 7, 2026-11-29). Based on E8 (`docs/results_timing_risk.md`).
- **Context:**
  - D1 supports one risk label, signoff setup violation. Hold, DRC and run-failure risk lack
    positives.
  - Before the run, E8's model beat the platform base rate. But the label follows design origin
    almost exactly (ORFS always fails, generated designs pass), and an origin-only predictor is
    near-perfect, so nothing shows that RTL depth and clock predict closure.
  - After floorplan, the sign of the floorplan WNS mispredicted only 7 of 354 runs, and
    calibrated models did not improve on it.
- **Choice:**
  - Report signoff-timing risk after floorplan as the slack-sign rule, with its measured record.
  - Offer no pre-run timing risk until a clock-period sweep gives within-design variation
    (P7-06).
  - Treat later-stage probabilities as a candidate for a pre-registered test (P7-07).
- **Trade-offs:** the warning comes only after floorplan, not before the run. But floorplan is a
  small fraction of the flow, so it is still early.

## ADR-022 — The decision engine: only validated components, evidence on every recommendation
- **Status:** Accepted (Phase 8, 2026-11-29). Based on E9 (`docs/results_decision.md`) and
  ADR-016/019/020/021.
- **Context:**
  - E9 showed that requesting resources at B1's conformal upper bounds beats a static
    per-platform policy on mean log-regret (−0.211 [−0.329, −0.080]).
  - At 90% per resource, though, the kill rate is 16%, and total reserved GB·h is no better
    than STATIC_MAX.
  - At 95% per resource the kill rate is 7.9%, and total GB·h and turnaround are the lowest of
    all policies.
- **Choice:**
  - The engine (`decision/engine.py`) builds recommendations only from components that passed,
    or were chosen by, their tests: B1 + conformal requests, the floorplan-slack timing rule, BL
    area, rules-first triage, and history test ordering.
  - Each recommendation carries a status (OBSERVED, PREDICTED, RECOMMENDED or ABSTAIN) and its
    evidence: the model or rule, the dataset hash, the experiment record and the ADR.
  - Resource requests default to **95% per resource**. This choice rests on E9's secondary
    results, not on a pre-registered comparison, and `--alpha` changes it.
  - The engine abstains, recommending the per-platform maximum, when the platform has no
    training runs or the size is outside [½ ×, 2 ×] the training range. This support check was
    not evaluated.
- **Trade-offs:** the scheduler in E9 is simplified, so no production saving is claimed. The
  timing and diagnosis parts are as good as their own experiments showed, and no better.

## ADR-023 — Copilot: a Messages API tool loop over read-only tools, answers checked by code
- **Status:** Accepted (Phase 9, 2026-11-29). The user chose the surface and chose to make no
  paid calls yet.
- **Context:**
  - The copilot must answer only from SiliconAI's own data, and its claims must be checkable
    (research gap G6).
  - Two places to run the agent loop were offered: our own Messages API loop, or Anthropic's
    Managed Agents. The user chose the Messages API loop, hosted in the repository.
  - The user approved no API spend, so the build had to be testable without the model.
- **Choice:**
  - **Model and loop:** `claude-opus-5-5` with adaptive thinking and effort `medium`, called
    through `client.beta.messages.create` with the server-side refusal fallback. The manual loop
    keeps every tool result for verification, caps steps, and takes an injectable client, so
    tests run on a stub.
  - **Tools:** 8 read-only tools return facts with stable ids, kinds and source paths.
    Arguments are validated, and tool output is passed as data.
  - **Answers:** they come through a strict `submit_answer` tool as tagged, cited sentences.
    Forced `tool_choice` is unavailable on this model, so the prompt asks for it and the loop
    re-prompts once.
  - **Checking:** a pure-Python verifier checks citation existence and numeric grounding. The
    model never grades itself.
  - **Gold set:** 44 questions, generated from committed data. A test proves each one is
    answerable from tool output.
  - **E10** is pre-registered but not run.
- **Trade-offs:**
  - The verifier checks numbers and ids, not the meaning of a sentence.
  - The tools cover frozen data only (no log access yet).
  - Until E10 runs, the copilot's real accuracy is unknown.


## ADR-024 — Unified app: one service behind FastAPI and the dashboard, local-only by design
- **Status:** Accepted (Phase 10, 2026-11-29).
- **Context:**
  - Phase 10 joins the parts into an app: upload RTL → lint → features → predictions with
    intervals → report, with a history.
  - The master prompt's security rules apply in full: validate uploads, restrict types and
    sizes, never execute uploads, treat RTL as untrusted, safe subprocesses with timeouts,
    generic errors, no secrets in the repository, separate test and development data.
  - There is no user management, and no deployment target has been chosen.
- **Choice:**
  - **One service** (`app/service.py`) does validation, analysis, predictions and history. The
    FastAPI API (`app/api.py`) and the Streamlit tabs are thin front ends over it, so both
    enforce the same checks.
  - **Synchronous analysis** within a request, with at most 2 analyses at once (503 beyond).
    Small designs take seconds. A job queue can come later without changing the report format.
  - **Predictions are the validated ones only:** B1 + conformal requests (E9) and BL area
    (E6), each with its evidence. A single support check makes all three abstain for an unseen
    platform or size. Area gives no number when it abstains.
  - **The 95% request level** (ADR-022) is kept for the pre-run requests too. E9 tested 90%
    from RTL and 95% after synthesis, but not this combination; that is written in every
    report and in `docs/app.md`.
  - **History:** SQLite in its own file (`SILICONAI_APP_DB`). It stores the report and an input
    digest, never the uploaded RTL, and it never feeds a model.
  - **Local-only security posture:** no authentication, so both servers bind to 127.0.0.1.
    Against browser attacks on a local server, unsafe requests are checked: a cross-site
    `Origin` gets 403, an unknown `Host` gets 400 (DNS rebinding), and a missing
    `Content-Length` gets 411 (an unbounded chunked spool).
- **Alternatives rejected:**
  - **Separate API and dashboard logic:** two sets of checks would drift.
  - **Storing uploads for re-analysis:** a privacy and storage risk with no current use.
  - **Adding authentication now:** an access model needs a deployment target, and there isn't
    one (P10-05).
- **Trade-offs:**
  - Not deployable beyond one machine as is. There is no authentication, TLS, rate limiting,
    OS-level sandbox for the tools (P4-13), or job queue. `docs/app.md` lists these
    limitations.

## ADR-025 — One pinned image for the app and for reproduction; reproduction is checked by code
- **Status:** Accepted (Phase 11, 2026-11-30).
- **Context:**
  - Phase 11 is accepted when a fresh clone reproduces a headline experiment. Success criterion
    §14 asks more: every reported number from a script and a dataset hash, and a mini D1 plus E1
    from one command.
  - The app's predictions depend on Yosys's generic cell count, so the Yosys version is part of
    the model.
  - This container stops background jobs, the Docker daemon included, after 2 hours.
- **Choice:**
  - **Base image:** Ubuntu 24.04, pinned by digest, because its apt packages are exactly Yosys
    0.33 and Verilator 5.020 (the D3 versions, also used in CI). The build fails if either
    changes. We use its Python 3.12 rather than the development Python 3.13; that difference is
    part of what R1 tests.
  - **`requirements.lock`:** the development versions, resolved in a clean Python 3.12 venv for
    the extras the image needs (not `copilot`).
  - **Build-time CA as a BuildKit secret** (`pip_ca`, optional). It works behind proxies that
    re-terminate TLS and never enters a layer. Verified: no secret, CA or proxy variable in the
    image.
  - **Runtime hardening in `compose.yaml`:** non-root user, read-only root, tmpfs for scratch,
    no capabilities, no-new-privileges, a PID limit, init, healthchecks, and ports on 127.0.0.1
    only.
  - **Reproduction is a program, not a reading** (`scripts/reproduce.py`):
    - each primary experiment is re-run with its original command and compared leaf by leaf with
      the committed record, under rules pre-registered in `docs/experiments.md` §17;
    - committed records are always restored, and new ones are kept separately.
  - **CI** builds the image, runs tests inside it, starts the hardened stack, checks one real
    analysis through the published port, and reproduces E7, E8 and E9 on GitHub's machines.
    Actions are pinned to commit SHAs.
- **Alternatives rejected:**
  - **`python:3.13-slim`:** it matches the development Python, but Debian's Yosys and Verilator
    differ from the versions that built D3. Changing the app's model inputs is worse than
    changing the Python minor version.
  - **Re-running the reproduction at each record's original commit:** that tests history, not the
    repository as it stands. It is the fallback if a record fails.
  - **Network isolation by an internal Docker network:** it would also block the published port.
    A tool sandbox is left as TODO P10-09.
- **Trade-offs:**
  - The image is about 1.45 GB.
  - The full R1 takes about 3 hours, so CI runs only the fast subset.
  - Same VM type as the original runs, so the main R1 is not a cross-machine test. The CI subset
    is.
- **Amendment (2026-11-30, after CI run 60):**
  - "Identical" holds per CPU family, not across machines. On runners without AVX-512, one E8
    value (a secondary PR-AUC) changes in the 5th decimal.
  - **Choice:** CI accepts exactly the documented alternative values, listed with their sources in
    `experiments/reproduction/known_differences.json`. Any other difference still fails.
  - **Correction (2026-12-01, after CI runs 67 and 70):**
    - The first alternative came from forcing OpenBLAS's AVX2 kernels on an AVX-512 Xeon.
    - A real AVX2-only CPU, the AMD EPYC 7763, gives a different value (0.9571589). It is now
      listed too.
    - Still exact values, not a tolerance, so a new CPU family fails CI with a named leaf and
      value.
  - **Rejected alternatives:**
    - a general tolerance, which would also hide real drift;
    - pinning one kernel in CI, which would not match the records' kernel;
    - skipping E8 in CI.
  - R1 is unchanged. Reproduction summaries now record the CPU model and the kernel each BLAS
    library selected.

## ADR-026 — Runtime-label quality: record the boot, flag slow starts, warm up before sweeps
- **Status:** Accepted (P11-09, 2026-12-01).
- **Context:**
  - R2 found one run whose runtime label was 2× too large because its tools started slowly.
  - D1 has three such runs, after reboots or long pauses.
  - L1 (`docs/experiments.md` §18, `docs/results_label_quality.md`) tested the obvious
    explanation, a cold page cache, and rejected it: dropping the cache adds no overhead.
  - The likely cause is a slow first read of data the VM has not served since it booted. It
    cannot be tested without a fresh boot.
- **Choice:**
  - **The host fingerprint records the kernel's boot id,** so the first runs after a boot can be
    found later.
  - **Slow starts are flagged by an observable signature:** `write_binary_libs` above
    1.0 s + 0.5 s per converted library (`siliconai.label_quality.slow_start`,
    `scripts/flag_slow_starts.py`). The signature does not depend on the mechanism.
  - **`siliconai sweep --warmup` (W1) is available but off by default,** as L1's protocol said
    for this outcome. It may become the default only after a test from a fresh boot (TODO
    P11-10).
  - **Frozen datasets are not changed.** D1 v1 and v2 keep their flagged rows, and the
    pre-registered results stand. The effect of removing them is reported as exploratory.
- **Alternatives rejected:**
  - **Drop flagged runs from D1 and re-freeze:** that would change the data behind every
    reported number, after the fact.
  - **Turn the warm-up on anyway:** it costs 3–8 s per platform per sweep. Its benefit after a
    boot is plausible but untested, and the protocol said not to.
  - **Subtract an estimated overhead from flagged labels:** there is no measured per-step model
    of the overhead to subtract.
- **Trade-offs:** future datasets still contain slow starts unless someone runs the flag script.
  The boot id makes the check cheaper, not automatic.
- **Update (2026-12-02, after L2, §19):**
  - **The after-boot cold state is real:** in the first run after a boot, the steps whose tools
    were not warmed took +5.48 s (L2a supported).
  - **The decision is unchanged:** whether the warm-up removes it is supported only post hoc
    (+0.31 s in warmed OpenROAD steps), because L2b named a step asap7 does not run. So
    `--warmup` stays off by default, as L2's rule said.
  - **What would change it:** L3 (§20) repeats the test with the steps fixed in advance, at the
    next fresh boot.
- **Update (2026-12-05, after L3, §20): the warm-up is on by default.**
  - L3 ran 45 s after a boot. L3a was supported (+5.11 s in unwarmed steps), and so was L3b
    (+0.30 s in warmed OpenROAD steps), matching L2.
  - As §20 specified, `siliconai sweep` runs the full W1 before each platform's first run in a
    chunk; `--no-warmup` skips it.
  - `scripts/reproduce_mini_d1.sh` passes `--no-warmup`, so R2's procedure stays as it was run.
  - Frozen datasets are still unchanged.
  - The cost is time: W1 reads 1.1–1.3 GB per platform, about 2–8 s once the tools have been read
    in a boot, more right after a boot (not measured; TODO P11-12).
- **Update (2026-12-06, after L4, §21): the flag uses idle time.**
  - **The rule:** a run is flagged if its label steps' idle time (wall − CPU) is I ≥ 0.5 s and
    r = ln(T / (T − I)) ≥ 0.05. It replaces the `write_binary_libs` rule as the default.
  - **Why:**
    - it catches a cold tool at any step, which the old rule did not (L3's first asap7 run);
    - it measures the label's inflation directly, so it ignores a slow start that barely
      affects a long run (D1's `aes` on asap7: r = 0.023).
  - **Validation:** 4 unseen pairs, with both criteria passed. The old rule is kept as
    `--rule wbl`, and its outputs are unchanged.
  - **A weakness L2 showed:** the slow-start flag misses runs whose first OpenROAD step was warm
    but whose later tools were cold.
  - **Sensitivity (exploratory):** removing the 4 runs it flags leaves H1 and H1b not supported
    and every best baseline unchanged. One secondary E1 target whose interval ended within 0.02
    of zero flips (`y__floorplan__ln_peak`, a memory label). The published verdicts stand, and
    per-target verdicts are read with their intervals.

## ADR-027 — The public deployment is a static, read-only documentation site on Vercel
- **Status:** Accepted (2026-12-06, at the request to deploy on Vercel).
- **Context:**
  - The user asked for deployment on Vercel.
  - The app runs Yosys and Verilator on uploaded RTL and has no authentication, TLS or rate
    limiting (ADR-024; TODO P10-05 to P10-09). Exposing it publicly would contradict the
    project's own security limits.
  - Vercel serves static files and short serverless functions. It cannot run the EDA tools or
    the Docker image.
- **Choice:**
  - **Public:** a static site generated from the repository's Markdown
    (`scripts/build_site.py`). It is read-only, has no JavaScript, and is protected by a strict
    Content-Security-Policy.
  - **Not public:** the app, raw records and datasets. The app stays local (ADR-024, ADR-025).
  - **Deploy:** the built site is committed in `public/`. Vercel deploys it from GitHub with no
    install or build step (the root `vercel.json`), so it never runs the project's Python code.
    A test fails if `public/` is older than the documents. `scripts/deploy_vercel.py` is the
    alternative without GitHub: it uploads only the built files through Vercel's API, with the
    token from `VERCEL_TOKEN`.
  - **Why commit the build:** Vercel's import screen did not offer the build overrides, and a
    build on Vercel's machines could not be tested from here. Serving prebuilt files cannot fail
    to build.
  - **Content:** the site renders the same documents as the repository, so it cannot disagree
    with them. Its numbers come from committed records, like everything else.
- **Alternatives rejected:**
  - **The FastAPI app as a Vercel function:** no EDA tools there, no authentication, and public
    uploads to an unauthenticated endpoint.
  - **A prediction-only API** (B1 on posted features): an unauthenticated public compute
    endpoint without rate limiting, for little value over the documented results.
  - **A hand-written site:** it would drift from the documents.
- **Consequences:**
  - A public page now exists. A mistake in the documents is published when the site is
    rebuilt, so the site is rebuilt from committed, CI-tested commits only.
  - Deploying the app publicly still needs P10-05 to P10-09 first.

