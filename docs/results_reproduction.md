# Phase 11 results: R1 and R2 (reproduction from a fresh clone)

**Protocol:** `docs/experiments.md` §17, committed as `ee101fd` before any reproduction run.

**Code:** the tooling (`scripts/reproduce.py`, `scripts/reproduce_mini_d1.sh`, the `Dockerfile`
and `requirements.lock`) was committed as `4fa4c4e` before any run. Both checks ran on a fresh
`git clone` at that commit.

**Records:** `experiments/reproduction/`.

**Status:** R2 is complete. R1 is complete for E1–E4; the other six records are running.

## Summary

| Check | Result |
|---|---|
| **R1**: do the 10 primary records regenerate from a fresh clone, in the image? | *Running.* E1–E4: pass, all 534 values identical. E1b and E5–E9 are still running |
| **R2.1**: are the non-timing ORFS metrics of 6 regenerated D1 runs identical? | **Pass:** 0 differences in 5,302 metric values compared, across 6 runs and their 11 D1 reference runs |
| **R2.2**: runtime labels, median \|ln(new / D1)\| over steps ≥ 0.5 s, ≤ 0.10 | **Pass:** 0.060 (49 steps) |
| **R2.3**: memory labels, the same statistic, ≤ 0.05 | **Pass:** 0.0047 |
| **R2.4**: does the pipeline freeze the dataset and run E1? | **Pass:** 6 rows, 658 columns, hash `76b384795844e1c2`; E1 completed in 231 s |
| Additional, not pre-registered: E7, E8 and E9 on GitHub's machines (CI) | Identical (CI run 58, and every later push) |

**What this establishes** (to be confirmed when R1 finishes):

- Every number the repository reports is a deterministic function of the committed code, the
  frozen data and the locked packages on this VM type.
- Python 3.12 (the image) instead of 3.13 (development) changed no value.
- With the ORFS image pinned by digest, the flow's results for these six configurations were
  identical six days apart.
- Runtime labels moved by about 6% across days (median), twice the within-day noise but within the
  pre-registered limit.

## R1: the experiment records

### Environment

- **Clone:** `git clone` of the pushed branch at `4fa4c4e`, in an empty directory.
- **Image:** `siliconai:r1`, built with `--no-cache` from the clone's `Dockerfile`:
  - Ubuntu 24.04 pinned by digest, Python 3.12.3;
  - numpy 2.5.3, scipy 1.18.1, scikit-learn 1.9.1, pandas 3.0.5, pyarrow 26.0.1, shap 0.54.1,
    pyslang 12.2.0 (from `requirements.lock`).
- **Run:** the clone mounted at `/work`, with `PYTHONPATH=/work/src`, as the image's non-root user.
  Each summary records that the package was imported from `/work/src/siliconai`.
- **Machine:** the same VM type as the original runs (4 vCPU, Linux 6.18).

### Records

`scripts/reproduce.py` ran each experiment's original command once, then compared the new record
with the committed one, leaf by leaf (`git_sha`, `finished_at`, `runtime_s` and `elapsed_s` are
ignored).

| Record | Values compared | Identical | Close | Different | Structural | Verdict |
|---|---|---|---|---|---|---|
| E1 (`e1_ee0aebdd56278380`) | 361 | 361 | 0 | 0 | 0 | pass |
| E2 (`e2_ee0aebdd56278380`) | 61 | 61 | 0 | 0 | 0 | pass |
| E3 (`e3_ee0aebdd56278380`) | 80 | 80 | 0 | 0 | 0 | pass |
| E4 (`e4_ee0aebdd56278380`) | 32 | 32 | 0 | 0 | 0 | pass |
| E1b, E5, E6, E7, E8, E9 | *running* | | | | | |

"Identical" means within a relative 1e-9 (absolute 1e-12); "close" means within 1e-6. Every
hypothesis verdict is one of the values compared, so no verdict changed.

### Wall time (descriptive)

| Experiment | Original | Fresh clone, in the image | Ratio |
|---|---|---|---|
| E1 | 2,092 s | 2,483 s | 1.19 |
| E2 | 2,932 s | 3,397 s | 1.16 |
| E3 | 587 s | 701 s | 1.19 |
| E4 | 0.3 s | 0.3 s | — |
| E1b, E5–E9 | | *running* | |

E1–E3 took 16–19% longer than originally. The cause was not isolated: it could be the container, Python 3.12 instead of 3.13, other work on the machine during the run, or the VM instance.

### How the runs were grouped

The protocol lists 10 records from 7 commands. They ran as three container invocations:

- **A:** E1–E4 (one command, as originally);
- **B:** E1b, E5, E7, E8, E9;
- **C:** E6.

The grouping only follows the Docker daemon, which this sandbox stops after two hours. Each
command still ran once, in its own process, and was compared on its own.

## R2: regenerating D1 runs

### Environment

- **Clone:** a second fresh clone at `4fa4c4e`.
- **Host:** Python 3.12.3 with `requirements.lock` and the clone installed; Docker 29.9.3; the ORFS
  image `openroad/orfs@sha256:620c13d9…`, as in D1.
- **Command:** `scripts/reproduce_mini_d1.sh` (8 min 40 s in total). The six runs ran one at a time
  on 2026-11-30, with nothing else running on the machine. The D1 reference runs are from
  2026-11-24.

### Results per run

| Run | D1 reference runs | Metric values compared | Differences | Steps timed | Whole-flow wall time, new / D1 |
|---|---|---|---|---|---|
| `gcd` nangate45 | 3 | 1,410 | 0 | 8 | 1.09 |
| `gcd` sky130hd | 2 | 978 | 0 | 9 | 1.06 |
| `spi` ihp-sg13g2 | 2 | 1,004 | 0 | 5 | 1.06 |
| `uart` asap7 | 2 | 974 | 0 | 12 | 1.10 |
| generated `mult` (w8) nangate45 | 1 | 468 | 0 | 7 | 1.08 |
| generated `addtree` (8 × 8) nangate45 | 1 | 468 | 0 | 8 | **2.03** |

"Metric values compared" counts each non-timing ORFS metric of each step, once per reference run.
Timing and memory metrics are those whose name matches `runtime`, `_s` at the end, `elapsed`,
`cpu` or `memory`.

### Timing labels

- **Steps:** a step is timed if it lasted ≥ 0.5 s in the new run and in every reference run. There
  are 49 such steps.
- **Wall time:**
  - median |ln ratio| 0.060 (criterion ≤ 0.10);
  - signed median +0.051: the new runs were about 5% slower, and 80% of the steps were slower;
  - quartiles of the signed ln ratio: +0.013, +0.051, +0.120.
- **Peak memory:** median |ln ratio| 0.0047 (criterion ≤ 0.05), signed median −0.003, largest
  |ln ratio| 0.035.
- **Against the pre-registered expectations:**
  - within-day repeats in D1 had medians of 0.026–0.034;
  - the only earlier cross-day pair (`gcd` on asap7) had 0.105.

  So cross-day drift is about twice the within-day noise, and below the limit.

### The largest deviation: a first-run overhead (exploratory)

- **The run:** `addtree` took 2.03 times its D1 wall time: 32.8 s instead of 16.2 s.
- **Where the extra time went:** steps that take 0.1–0.5 s in D1:

  | Step | D1 | New |
  |---|---|---|
  | `write_binary_libs` | 0.08 s | 7.51 s |
  | `6_1_merge` | 0.19 s | 3.57 s |
  | `1_2_yosys` | 0.53 s | 2.68 s (the largest step deviation, ln +1.62) |
  | `4_rsz_lec` | 0.13 s | 1.69 s |

- **Context:** it was the first ORFS run after the Docker daemon started. The later nangate45 runs
  of the same sweep took 0.08 s for `write_binary_libs`.
- **The same effect in D1:** `write_binary_libs` has a median of 0.08 s on every platform in D1,
  but takes 6.8–10.0 s in three runs (`gcd` and `aes` on asap7, `sai_mac` on ihp-sg13g2).
- **Likely cause (not tested):** a cold file cache. If so, a few D1 runtime labels include several
  seconds of overhead that is not a property of the design. For a 16 s flow, that doubles the
  label. TODO P11-09 tracks it.

### Mini dataset against D1 v1 (exploratory)

The frozen mini dataset was compared, column by column, with the D1 v1 rows of the same six runs:

- All 610 shared non-timing columns are identical in every row: 3,660 values.
- The 47 timing columns differ, as expected.
- D1 v1 has one more column, `plat__gf180`: a platform indicator that is 0 for these rows, and
  absent because the mini dataset has no gf180 run.

## Additional evidence: E7, E8 and E9 on a different machine (not pre-registered)

CI rebuilds the image on GitHub's runners and re-runs E7, E8 and E9 inside it on every push
(`.github/workflows/ci.yml`, job `image`).

The first such run was run 58 (commit `25ca395`), on `Linux-7.0.0-1020-azure` with Python 3.12.3.
All three records were identical, with no close values: E7 in 25.9 s, E8 in 4.3 s and E9 in
5.2 s.

That was a different machine, kernel and CPU from the development VM. It was not part of the
protocol, so it is reported separately.

## Limits

- **E1–E6 were reproduced on the same VM type only.** A different CPU or BLAS can change
  floating-point results. Only E7–E9 have run elsewhere (TODO P11-07).
- **R2 regenerated 6 of D1's 354 runs**, all with the default configuration. Configuration sweeps
  and the larger designs (`aes`, `ibex`, `jpeg`) were not re-run.
- **Wall-time labels depend on the machine and its state.** R2 was measured on the same VM type;
  another machine would shift every label.
- **"Reproducible" here means a deterministic recomputation, not a validation.** Re-running a
  flawed analysis gives the same flawed numbers; the experiments' own limitations still apply.
