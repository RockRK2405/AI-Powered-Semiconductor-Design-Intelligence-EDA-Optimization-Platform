# Project Explanation (living document; only describes what actually exists)

## 30-second version (as of Phase 11)

> SiliconAI is an ML layer on top of the open-source OpenROAD chip-design flow. It predicts how
> long each stage of a chip-implementation run will take, with calibrated uncertainty, and it is
> evaluated on designs the model has never seen. I built the data engine and collected 186 real RTL-to-GDS runs:
> 175 successful, 16 design groups, 5 process platforms. Then I ran four experiments whose success
> criteria I wrote down before collecting any data. The honest headline is mixed:
> - A two-term log-linear baseline beat gradient boosting at predicting runtime on unseen designs.
>   I traced the cause to a gap in the data: no mid-size designs outside one platform.
> - Naive conformal intervals collapse from 91–93% (random splits) to 53–57% coverage on unseen designs, and
>   group-aware calibration restores 92–94%.
> - I pre-registered a fix: a residual hybrid, tested only on 179 new runs collected afterwards. It had the lowest
>   error, but the CI included zero (9 design groups), so I report it as not supported. What limits the
>   evidence is the number of design families, not the number of runs.
>
> Phase 3 was log diagnosis. I wrote fault injectors for 8 failure classes and collected 333 real
> ORFS runs on 13 designs. Then I tested a template-mining classifier against keyword rules I had
> written from a single development design. The rules won clearly: macro-F1 0.97 vs 0.87 on unseen designs,
> and 0.52 for the classifier on unseen fault variants. A post-hoc look showed the model had learned
> *which stage a run reached*, not what went wrong. The learned part that does help is anomaly detection
> (AUROC 0.81), so the product design is rules first, with learned novelty scoring for what the rules can't name.
>
> Phase 4 extracts RTL features with pyslang and Yosys behind a Verilator lint gate. I validated it
> against 245 values I had counted by hand before writing the code: all match. On real designs I
> documented where the source-level and hardware-level counts disagree, and why.
>
> Phase 5 asked whether those features predict post-synthesis area on unseen designs better than
> a two-term baseline (generic cell count + platform). They don't: the baseline's median error is
> 25%, and the learned models either tie it or are worse, especially on real designs.
>
> Phase 6 built a mutation-based regression history (16 designs, 6,161 simulated test runs)
> and asked whether a learned model orders failing tests earlier than a coverage+history
> heuristic. It doesn't. The heuristic was significantly better. The analysis showed why: in
> this benchmark most bugs fail most tests, so ordering barely matters except on a few designs,
> and there history wins by a lot.
>
> Phase 7 asked whether a run will miss timing at signoff. The pre-run model "passed" its
> pre-registered test, but a follow-up showed the label tracks design origin almost perfectly.
> So I report that as no evidence yet. After floorplan, the slack sign alone is right 98% of the
> time, and models don't beat it.
>
> Phase 8 turned the parts that survived into a decision engine. In a pre-registered,
> simulated batch-scheduling test, requesting memory and time at calibrated upper bounds cost
> 1.74× the oracle, against 2.15× for a static policy. Every recommendation says whether it's
> observed, predicted or an abstention, and cites the experiment behind it.
>
> Phase 9 added a Claude-based copilot that may only answer from tool-returned facts, with every
> number checked by code against its citations. It's built and tested against a stub model. I
> haven't spent money evaluating it yet, so I make no accuracy claim.
>
> Phase 10 put it together as an app. You upload Verilog and get a lint verdict, features, and
> memory, time and area predictions with their evidence, all before any flow runs. Behind it is
> one service, with a FastAPI API and a Streamlit dashboard on top. It treats uploads as hostile:
> type, size and include checks, refused file-access system tasks, tools with timeouts and memory
> caps, and defences against the browser attacks that hit unauthenticated local servers. It is
> explicitly local-only, and the docs list what it would need before anyone else could use it.
>
> Phase 11 packaged it in one pinned, hardened container and checked reproducibility under a
> protocol written first. From a fresh clone, all 10 experiment records regenerated with every value identical: 19,057 numbers. Six real flow runs, regenerated six days later, gave identical
> results, with runtime labels about 6% off. Checking found two things worth knowing: a one-time
> overhead that can double a small design's runtime label, and one E8 value that depends on
> whether the CPU has AVX-512.

## Why the project exists (research-backed)

- Published ML-for-EDA mostly predicts *quality of results* (area, timing, congestion). Examples
  are SNS (ISCA'22), MasterRTL (ICCAD'23), RouteNet (ICCAD'18) and timing GNNs (DAC'22).
- Predicting the *cost of running the flow* (runtime and memory per stage) on open tools, with
  design-held-out evaluation and calibrated uncertainty, showed up only as side components
  in my literature search (IICPilot; an FPGA/Vivado study). See `research/03_research_gap.md`.
- I state this as a search finding, not as "nobody has done it". A systematic proceedings search is
  still on my backlog.

## Phase 1 — what I built and why

| Piece | What it does | Design decision I can defend |
|---|---|---|
| `eda/runner.py` | Runs any tool safely | argv lists only (no shell injection); allowlisted env (secrets never reach tools); timeout kills the **process group**; GNU time for per-command peak RSS. Each property has a test. |
| `eda/orfs.py` | Runs an ORFS design in Docker | Pinned image digest = tool version of record. Allowlisted flow variables and regex-validated values (blocks `$(shell …)` make injection). `--network none`. Inner `timeout` plus `docker kill` backstop, because killing the Docker CLI doesn't stop the container. |
| `eda/orfs_parse.py` | Parses ORFS logs and metrics | Uses ORFS's **in-container** timing lines. GNU time around `docker run` would measure the Docker CLI (~32 MB), not OpenROAD (ADR-011). Treats files as untrusted: size caps, drops NaN/inf. |
| `data/registry.py` | SQLite run registry | Atomic run+steps writes; foreign keys; parameterized SQL. Deterministic run IDs make sweeps resumable. |
| `data/schemas.py` | pydantic records | `extra="forbid"`, ID regexes, non-negative times: bad data stops at the boundary. |

## Phase 2 — what I built and what I found

| Piece | Design decision I can defend |
|---|---|
| Resumable sweep runner | Deterministic run IDs; ≤ 2 h chunks with an export after each one, because the cloud container is ephemeral; a preflight rejects configs ORFS can't run (found in the pilot); each run's directories are cleared first, after I caught a re-run reusing an earlier attempt's outputs |
| Dataset builder | Every feature is tagged with the stage that produces it, so a model at horizon *h* can't see later stages (tested). It refuses mixed tool images or hosts, and refuses runs whose step times add up to more than the measured wall time |
| Evaluation | Leave-one-design-group-out: the same RTL on any platform, or a whole generated family, is held out together. Group-bootstrap CIs. Protocol and success criteria written **before** data |
| Conformal | Naive split, group-OOF (CV+ style), CQR, Mondrian by platform |

**Results I can quote (docs/results_d1_v1.md; all MAE on ln(seconds), LOGO):**
- **H1 not supported, and reversed:**
  - Route time: B1 (ln cells + platform) MAE 0.397 vs HGB 0.586.
  - Total flow: 0.327 vs 0.474.
  - Why: outside nangate45 the data has no designs between 1k and 5k cells, so trees can't learn
    the size trend per platform. For example, riscv32i on gf180 was predicted at 44–48 s against 222–270 s actual.
- **H3 supported:** naive conformal covers 91–93% on random splits but 53–57% on unseen designs.
  Group-OOF reaches 92–94%. Caveat: those intervals span about 3.8× either side for route time.
- **H2, H4 not supported.** Observing placement didn't significantly improve route prediction. A kNN
  OOD score didn't find the large errors.
- HGB *does* beat the baseline on peak memory for place, CTS and finish (CIs exclude 0).
- Exploratory only, not a result: B1 + HGB on its residuals reached route MAE 0.356 and total 0.257. That is
  the hypothesis for the next pre-registered round.

**Bugs I caught in my own data, and how:**
- ORFS echoes the equivalence-check timing line into the CTS log, which double-counted it. I spotted it when a run's
  step times added up to more than its wall time. Now an invariant refuses such runs.
- A stale re-run directory produced a 29 s "success" whose step logs (591 s) came from an earlier stopped probe.
- All corrections were re-parsed from the original logs and logged append-only.

## Phase 3 — what I built and what I found

| Piece | Design decision I can defend |
|---|---|
| Fault injectors | Each fault is a read-only overlay design: the base config plus an injection block, and mutated RTL/SDC copies. The original design and the tool image are never touched, and the label is fixed before the run. OOM and timeout limits are scaled to each design's measured clean run |
| Dev design kept apart | Every injector was probed on gcd first. Injections that the flow silently absorbed (an impossible clock gives negative slack, not a failure) were dropped *before* collection. gcd is never in the test corpus |
| Drain in the repo | Templates are learned from training runs only, and test lines are matched, never learned. That stops a held-out design leaking into the vocabulary |
| Logs as untrusted input | Size, line and line-count caps; symlinks skipped; archives extracted with tarfile's `data` filter (path traversal tested) |

**Results I can quote (docs/results_d2.md, pre-registered E5, 295 labelled failures, 13 design groups):**
- Keyword rules (written from gcd only) reach macro-F1 **0.970** on unseen designs.
- The template classifier reaches **0.869** on unseen designs (Δ −0.102 [−0.126, −0.078]) and **0.521** on unseen fault variants (Δ −0.450).
- Top-3 evidence lines hit the root cause in 37% of runs, against 44% for "last 3 lines containing *error*". The rules' own trigger line hits 95%.
- Template novelty: failed vs clean AUROC **0.81**. Novel-class detection is weak (0.61).
- Why it lost (post hoc): number masking turned `Error 247` (killed for memory) into the same template as every `Error 2`. So the model identified OOM and timeout by how far the run got, and that breaks when the memory or time budget changes. Its evidence ranking was also filled by progress-table rows.

**Data problems I found in my own corpus:**
- On aes, copying a mutated file broke a relative `` `include ``, so 7 "syntax error" runs really failed as missing includes. I reported it, and a sensitivity check without those runs gave the same result.
- One ORFS design uses a newer synthesis frontend whose messages neither the rules nor the model had seen. The rules said "unknown"; the model confidently said "SDC error".

### Consolidation round (after Phase 3)

- **I turned the negative results into product decisions.**
  - The runtime page shows the two-term baseline as the reference prediction, and the hybrid only as "experimental".
  - Failure diagnosis is rules first, and the rule's trigger line is the evidence.
  - When no rule matches, the run is compared with successful runs of *other* designs and flagged "unfamiliar". It never gets a guessed class.
- **On D2 v1 that flags all 7 runs the rules missed**, the unseen synthesis frontend, with the compiler error line as evidence. It also raises 1 false alarm in 13 clean runs.
  - I say plainly that this was designed after seeing the data.
  - The threshold rests on 13 reference runs, so it still needs a pre-registered test on new designs.
- **I fixed the injector bug I'd found** (a broken relative `` `include ``) and re-ran it in Docker: 8 of 8 faults now fail as injected.

## Phase 1 numbers I can quote (from my own runs; see PROGRESS.md)

All from the 16-run pilot on a 4-vCPU cloud VM (`data/pilot_phase1/`). **Quote only these.**
- Full RTL→GDS flow time: gcd ~33 s, aes ~5 min, ibex ~5 min, jpeg ~14 min (Nangate45).
- Same aes RTL on sky130hd: ~26 min, **5.3×** Nangate45, and 93% of it is routing. Platform is a
  first-order feature.
- Routing is 55–93% of flow time; peak memory stays below 3 GB, so time, not memory, is the budget.
- Noise floor over 3 identical repeats: whole-flow CV 0.7–1.7%, per stage ≤ 6%. So I don't
  claim per-stage errors below ~5%.
- 6 of 16 pilot runs failed: utilization overrides conflict with designs that fix their floorplan
  (`FLOORPLAN_DEF`). That became a preflight check for Phase 2, and a source of real failure logs.

**D1 v2 round (docs/results_d1_v2.md):**
- I wrote the E1b protocol and committed it *before* collecting D1 v2, and scored only rows that did not exist when I proposed the
  hybrid. The stopping rule was 5 chunks or sweep complete, and the sweep completed in 5.
- On the new rows, MAE of ln seconds:
  - Hybrid: route 0.537, total 0.430.
  - B1: route 0.673, total 0.565.
  - HGB: route 0.575, total 0.439.
  - ΔMAE hybrid − B1 = −0.135 [−0.312, +0.062] for route, and similar for total. **Not supported.**
- Why the CI is wide: 9 groups that disagree. The hybrid wins big on addtree/mac, where B1 is off by about 2.2×, and loses on alu.
- The D1 v1 ordering (B1 beats HGB) didn't repeat either. I say "no model has been shown to beat B1", not
  "HGB is better now".
- Group-OOF intervals on the new rows cover 88% (HGB) and 82–83% (hybrid, about 10% narrower). All CIs include 90%.
- Flow failures I kept as data, not bugs: a power-grid strap error on a tiny ihp-sg13g2 core, and ORFS's own
  equivalence check failing on generated SRAMs (ORFS already disables it for cva6 for the same reason).

## Phase 4 — what I built and what I found (RTL intelligence)

- **What:** a pipeline from RTL to features:
  1. a Verilator lint gate;
  2. source-level features from pyslang's elaborated design: operators with bit widths, flip-flop bits, memories, hierarchy, `always` blocks;
  3. hardware-level features from Yosys: coarse cells, flip-flops, RAM vs ROM, FSMs, plus a technology-independent cell count from generic synthesis.
- **How I validated it:**
  - I counted 245 feature values by hand on 7 small designs and committed the answer key *before* writing the extractor.
  - The first run found 4 bugs, all in the extractor and none in the key. One example: Yosys missed the FSM because `opt` had turned its state register into an enable flop, which `fsm_detect` ignores. Yosys's own `synth` script avoids that with `opt -nodffe -nosdff`.
  - After the fixes all 245 values match. Formulas derived from my 7 RTL generator families also match.
- **On the 34 real and generated designs in D1:**
  - 32 complete. ibex needs a SystemVerilog frontend that stock Yosys doesn't have. mock-alu is correctly rejected by the lint gate: it is a gate-level netlist, not RTL.
  - Source-level and hardware-level counts disagree in explainable ways: Yosys removes constant flops, infers ROMs from `case` tables, and turns small arrays into registers. Flip-flop bits agree on only 22/32 designs.
  - So I keep both feature families and treat the Yosys numbers as the hardware truth.
  - The generic cell count tracks real ORFS synthesis results with rank correlation 0.965.
- **Security:** uploaded RTL is treated as untrusted. The risk is concrete: Yosys reads files named in `$readmemh` while elaborating.
  - Files are staged into a private directory with name, size and include rules.
  - File-access system tasks are refused twice, the second time on the *preprocessed* token stream, so a macro that pastes `$read` + `memh` together is still caught. A test proves Yosys never runs on it.
  - Every tool runs out of process with a timeout and a memory limit.
  - What's still missing is an OS-level sandbox for the upload path. I list it as a known risk.

## Phase 5 — what I built and what I found (PPA baseline)

- **The question:** can RTL features predict post-synthesis area on designs the model has never
  seen, better than a two-term baseline: ln(cells after a quick technology-independent Yosys
  synthesis) + platform?
- **Integrity steps:**
  - I froze the feature table and pre-registered the test (E6) before fitting anything.
  - I committed the code before the real run.
  - I disclosed that Phase 4 had already shown me the cell-count correlation that motivated the
    baseline.
- **The answer is no:**
  - The learned hybrid's improvement was −0.022 on the ln scale, CI [−0.167, +0.101], over 16
    design groups.
  - Gradient boosting and random forests were significantly *worse* than the baseline.
  - The baseline's median error is 25.5%, with slope 0.97: area is almost proportional to the
    generic cell count.
- **The useful findings:**
  - The learned model helps generated families and hurts real designs (MAE 0.377 vs 0.215 on
    ORFS designs).
  - Without the generic synthesis step, errors are 2.0–2.7× larger.
  - Power, a secondary target, is the one place structural features helped. That is now a
    hypothesis for new data, not a claim.

## Phase 6 — what I built and what I found (verification intelligence)

- **Why simulate:** real regression histories are proprietary, so I simulated one.
- **Mutations:** pyslang finds mutation sites as exact tokens (`+`→`-`, `==`→`!=`, negated
  `if`, changed literals) inside the logic of modules that are actually used.
- **Suites:** every design gets a generic suite of 10–12 tests: random, long, all-zeros,
  one-hot, reset storms, held inputs. Each test compares its output trace with the clean
  design's. Verilator measures per-test line and branch coverage.
- **D4:** 400 buggy and 128 clean commits over 16 designs, run in Icarus. 69% of the bugs are
  caught by at least one test.
- **Integrity steps:**
  - I wrote the protocol before collecting anything. The only change, restricting mutations to
    used modules, was logged before collection.
  - I found and fixed a harness bug (a missed `// verilator` comment form) before freezing.
- **Result:** the learned ranker lost to the coverage+history heuristic, significantly.
  Logistic regression tied it.
- **What I learned:**
  - The history signal is real: +0.25 APFD over random where failures are sparse.
  - My golden-trace tests are too strict: 80% of tests fail on a typical bug. That makes the
    benchmark weak at telling orderings apart, so it is the first thing to fix (D4 v2).
  - Shortest-first wins once you weight by test cost, and my learned models ignore cost.

## Phase 7 — what I built and what I found (physical-design risk)

- **Label audit first:** D1 has 0 hold violations, 1 DRC failure and 18 run failures (mostly
  config errors), so only signoff setup violation (115/354) was learnable. I said so instead of
  forcing four risk models.
- **Built:**
  - a timing-depth feature (Yosys's longest path in the generic netlist), checking that every
    older feature reproduced exactly;
  - clock periods for every run, from the SDC files.
- **Two protocol deviations, both logged before any model:**
  - My pre-registered sanity check was wrong. I assumed fmax = 1/(T − WNS), but ORFS computes
    fmax from register-to-register paths only, so I replaced it with the correct inequality.
  - A known scikit-learn crash.
- **Result:** the pre-run model beat the platform base rate, as pre-registered. But a follow-up
  showed every ORFS design fails and every generated design passes. An origin-only guess is
  nearly perfect, so the "win" isn't evidence about RTL. After floorplan, the slack sign is
  right 98% of the time, and calibrated models don't beat it.

## Phase 8 — what I built and what I found (decision engine)

- **The decision:** after synthesis, how much memory and time should a run request? Too little
  and the scheduler kills and retries it; too much wastes reserved capacity.
- **The simulator:** kills and retries on recorded runs, scored against an oracle that requests
  exactly what was used.
- **The result (pre-registered):** B1 with group-aware conformal upper bounds beat a static
  per-platform 90th-percentile policy, at 1.74× vs 2.15× the oracle. The CI excludes zero over
  18 held-out design groups.
- **The nuance I report:** in *total* GB·h, large runs dominate. A 90% bound on each of two
  resources only gives about 81% joint success, so 95% per resource did best on totals. I made
  that the product default and said it came from secondary results.
- **The engine:** only validated components. Every recommendation carries a status (OBSERVED,
  PREDICTED, RECOMMENDED or ABSTAIN) and cites the model, the dataset hash, the experiment and
  the ADR.

## Phase 9 — what I built (copilot; evaluation not run)

- **Grounding:** the copilot is a tool-use loop on the Messages API (`claude-opus-5-5`). It may
  only state facts that its read-only tools returned, and every sentence cites fact ids. A
  plain-Python verifier then checks that each cited id was really returned, and that each number
  matches a cited fact. The model never grades itself.
- **Gold set:** 44 questions generated from the data, so the answer key is computed, not
  recalled. A test proves a perfect answer to each is buildable from tool output.
- **What the tests caught:** the verifier couldn't ground "95%" quoted from an ADR's text, and an
  answerability check needed the ADR title too. Both were found before any model call.
- **What I can't claim:** accuracy. The evaluation is pre-registered (accuracy CI lower bound
  ≥ 0.80, grounding ≥ 0.95), but the user hasn't approved API spend yet, so it hasn't run.

## Phase 10 — what I built (unified app)

- **One service, two front ends:** `app/service.py` does validation, analysis, predictions and
  history. The FastAPI API and the Streamlit tabs are thin layers over it, so they cannot drift
  apart on checks.
- **The end-to-end test:** upload RTL → lint → features → memory and time requests with
  intervals → area → JSON and HTML report → history. It runs the real tools.
- **What testing found:**
  - The dashboard crashed when the same report was open in two tabs (a duplicate widget id). I
    saw it in a screenshot, not a unit test, and added a regression test.
  - The dashboard cached the service process-wide, so a test got another test's database.
  - The lint gate had no memory cap, although the docstring said every tool had one. I fixed
    the code to match the claim, and re-extracted all 34 D1 designs to confirm nothing changed.
  - The area model extrapolated silently for a design far below the training range, while the
    memory and time requests abstained for the same design. Now one support check drives all
    three.
  - My docstring said the pre-run requests were "E9's CONF_PRE". They aren't exactly: E9 tested
    90% from RTL and 95% after synthesis, and the app combines 95% with RTL. The report now says
    so.
- **Security for a local server:** no auth, so it binds to localhost. That alone isn't enough:
  a web page can POST to `127.0.0.1` (blocked by the `Origin` check), DNS rebinding can make a
  hostile domain look same-origin (blocked by the Host allowlist), and a chunked upload skips a
  Content-Length cap (Content-Length is now required).

## Phase 11 — what I built and what I found (deployment and reproduction)

- **One image, two jobs.** It is Ubuntu 24.04 pinned by digest, which gives exactly the Yosys and
  Verilator versions the training features came from (the build fails if they change), with
  Python packages from a lock file. It runs the app, and it is the environment in which every
  experiment is re-run.
- **Hardened compose deployment:** read-only root filesystem, no Linux capabilities, a non-root
  user, a process limit, and ports on 127.0.0.1 only. I checked `CapEff` = 0 and the uid inside
  the running container, not just the YAML.
- **Reproduction, pre-registered before any run:**
  - **R1:** re-run all 10 primary experiment records from a fresh clone, inside the image, and
    compare them leaf by leaf. Floats count as identical at a relative 1e-9 and close at 1e-6.
  - **R2:** regenerate six real D1 flow runs with the pinned ORFS image six days later. Results
    must be identical; runtime labels may drift by at most a median 10%.
- **Results:** R1 regenerated all 10 records with every value identical, 19,057 values. R2 passed all four criteria: 0 differences in 5,302 metric
  values, and runtime drift of 6% (median) against about 3% within a day.
- **What reproduction found:** one regenerated run took twice as long as in D1. The extra time
  was a few seconds of one-time overhead (library caching) in the first run after Docker
  started. The same overhead shows up in three D1 runs. For a 16-second flow that doubles the
  label, so it is now a backlog item about label quality.
- **CI** rebuilds the image on every push, runs tests inside it, smoke-tests the hardened stack
  with a real upload, and re-runs E7–E9 on GitHub's machines. They come back identical there
  too, which is my only cross-machine evidence so far.

## Likely questions

- *How do you know your results are reproducible?* I wrote down what "reproduced" means before
  re-running anything: which records, which fields are ignored, float tolerances, and what I would
  do on a failure. Then a script re-ran every experiment from a fresh clone in the pinned image
  and compared every value. The honest limit is that E1–E6 were only re-run on the same VM type;
  E7–E9 also ran on GitHub's machines.

- *How clean are your runtime labels?* Not perfectly clean, and I measured how much it matters.
  A reproduction run took twice as long as the original. I traced it to one-time overhead at the
  start of runs after a reboot or a long pause: about 3 of 372 runs, one with a label 40% too
  large.
  - My first explanation, a cold page cache, I pre-registered and tested; it was wrong (no
    effect).
  - The data pointed to a slow first read after the VM boots. When a session started on a fresh
    boot, I pre-registered a test within two minutes. I warmed only some tools, so the unwarmed
    steps of the same run were the control. They took +5.5 s, which confirms the cold state.
  - I made a mistake there: I named a Yosys step that asap7 doesn't run. So the "warm-up fixes
    it" half is only post hoc, and I kept the warm-up off and pre-registered a replication
    rather than flip it.
  - The replication ran 45 seconds after the next boot. Unwarmed steps took +5.1 s, warmed ones
    +0.3 s, matching the first test. Only then did sweeps start warming up by default.
  - To find affected runs in existing data, I use idle time: wall minus CPU time. A cold start
    is waiting for the disk, not computing. I designed the rule on old data and validated it on
    runs it had never seen, from another fresh boot. It caught a run the earlier rule missed and
    flagged no warm repeat.
  - Removing the flagged runs, with either the old rule or the idle-time one, leaves both
    pre-registered hypotheses unchanged. With the new rule, one secondary verdict flipped: its
    interval's upper end moved from +0.015 to −0.002. I report that as evidence that verdicts so
    close to the boundary are fragile, not as a finding.

- *Why does the same flow take a different time on a different day?* Wall time depends on the
  machine's state, not only on the design. Results were bit-identical across days, but runtime
  labels drifted by about 6% (median), and one first-run case by 2×. That is why I measured the
  noise floor and never claim an error smaller than it.

- *Is your app secure?* For one user on their own machine, I think it is reasonable, and I can
  name each measure and its test. For anything shared, no: there is no authentication, TLS, rate
  limiting or OS-level sandbox for the EDA tools. Those are listed as limitations, not hidden.
  The biggest residual risk is a parser bug in Yosys, Verilator or pyslang triggered by crafted
  RTL, because the tools run as the server's user.

- *Why synchronous analysis instead of a job queue?* Small designs finish in seconds, and a
  queue adds moving parts (worker, state, retries) with no current user to justify them. I capped
  concurrency so it can't be overwhelmed, and kept the report format independent of how it is
  produced, so a queue can be added later.

- *How do you stop an LLM copilot from making things up?* It can only cite facts that tools
  returned in the same conversation, and code checks every number against those facts. What it
  can't check yet is whether a sentence's wording matches the fact it cites. That's on the
  backlog.

- *Isn't beating a static policy easy?* Yes, and the protocol said so up front. The useful
  findings are the size of the gain, the fact that it holds on held-out designs, and the
  metric-choice caveat: mean per-run regret and total cost prefer different policies.

- *Your hypothesis passed, so why do you say it's not evidence?* Because the baseline I
  pre-registered didn't know design origin, and origin explains the label almost completely.
  Passing a weak baseline isn't the same as learning the physics. The fix is data, not
  modelling: run the same designs at several clock periods so each one both passes and fails.

- *Isn't a simulated history meaningless?* It's a controlled benchmark, not evidence about real
  projects. I label it everywhere, and I cite the known optimism of mutant-based evaluations.
  It is still good enough to show that a learned ranker isn't automatically better than a
  heuristic, and to show what the benchmark needs (sparser failures) before it can say more.

- *So your PPA model is just a linear regression?* Yes, and that is the result. I pre-registered
  the comparison, and the learned models didn't beat it on unseen designs; on real designs they
  were worse. Published RTL→PPA work uses ~90 designs and graph models. With 16 design groups,
  the honest product is the simple model plus its measured error, and a list of what would need
  to change (more design families, path-level timing features) before a learned model could earn
  its place.
- *Why both pyslang and Yosys?* They answer different questions. pyslang tells you what the
  designer wrote, Yosys what hardware will be built. On real designs they disagree (22/32
  designs on flip-flop bits), and the reasons are specific: constant flops removed, ROMs
  inferred, arrays turned into registers. I documented which disagreements I verified and which
  I didn't. Phase 5 will tell me which family predicts PPA better.
- *How do you know your feature extractor is right?* I committed a hand-counted answer key before
  writing it. The key has a correction log, and the tests fail if anyone edits the key without
  logging it. The log is empty: every mismatch was an extractor bug.

- *Your ML model lost to regexes. Why is that a result and not a failure?* The comparison was written
  down before the data existed, and the regexes came from a separate design, so they had no unfair
  look at the test set. On injected faults each class has a near-unique message, and a
  one-line regex is the right tool for that. The useful finding is *where* learning helps: flagging
  runs that look unlike any clean run, which the rules can't do. I didn't re-tune the masking after seeing the
  result. The fix is on the backlog, to be pre-registered and tested on new data.

- *Why not just use CircuitNet?* It has no confirmed runtime/memory labels, its N28 node is
  closed (not reproducible), and its tasks are image-based congestion maps (needs a GPU).
- *Why Docker?* One digest pins Yosys, OpenROAD and KLayout. The same dataset can be regenerated on
  any Linux machine. Caveat: runtimes are still machine-specific, so the host fingerprint is recorded.
- *How do you avoid measuring noise?* Fixed concurrency (one run at a time in the pilot), repeated
  runs to measure the noise floor, and no claimed error smaller than that floor.
- *Your model lost to a linear baseline. Isn't that a failure?* It's the result. I pre-registered the
  comparison, so I can't quietly swap in the winner. The analysis shows *why* (platform × size
  coverage), which tells me what data to collect next. A learned model that beat B0 but not B1
  would have been easy to over-sell.
- *You ran a second experiment and it also failed. Why keep going?* Both were pre-registered, so a null
  result is information. It moved the bottleneck from "missing platform × size data" (fixed, and the
  gap is visibly filled) to "too few design families", and that tells me what to collect next.
  Without the protocol I could have reported the all-rows numbers (hybrid 0.453 vs B1 0.589), but those
  include the data that suggested the hybrid.
- *Why are your intervals so wide?* Because they're honest on unseen designs. The naive ones are about 2.5×
  narrower, and on unseen designs they're wrong almost half the time.
