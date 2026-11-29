# Phase 6 results: E7, test prioritisation on a simulated RTL regression history (D4)

**Protocol:** `docs/experiments.md` §13. It was committed as `ccf5bcf` before D4 existed, and
one clarification was logged before collection.

**Code:** the harness (`83198c2`) and the E7 code (`169026f`) were both committed before the
run.

**Data:** D4 v1, frozen as `5ea1a470fdf65ac2` (`data/d4/d4_v1.manifest.json`).

**Record:** `experiments/e7_5ea1a470fdf65ac2.json` (seed 0, 29 s). There were no deviations
from the protocol.

**All of D4 is simulated:** `history_origin = simulated_mutation`. The labels come from real
Icarus simulations of real mutants, but the commits are not real engineering changes.

## Summary

| | Result |
|---|---|
| **H7** (the learned ranker HGB beats the coverage+history heuristic CH on APFD, unseen designs) | **Not supported, and CH is significantly better:** ΔAPFD = −0.013, 95% CI [−0.024, −0.001], 16 designs |
| Any history-based ordering vs random | **+0.10 to +0.12 APFD**, all CIs above 0 (CH +0.107 [+0.077, +0.141]) |
| Coverage on top of history | Adds nothing measurable: CH 0.607 vs history-only H 0.606 |
| Logistic regression (secondary) | 0.617, vs CH +0.010 [−0.003, +0.022]. Not significant |
| Cost-aware APFDc | Shortest-first wins (0.697). The learned rankers are worst (HGB 0.477, LR 0.374), because they put the long, failure-prone tests first |
| Temporal split (train on the first half of each history) | HGB is again worse than CH: −0.031 [−0.053, −0.014] |
| Why the gaps are small (exploratory) | Failures are dense. On the median buggy commit **80%** of the tests fail, and on 53 of the 276 scored commits **every** test fails, where APFD is 0.5 for any ordering |

## 1. D4 v1

**Designs:** 16 single-clock designs.
- 6 generated: addtree, mac, fifo, fsm, crc, alu.
- 2 hand-written: alu_case, gen_lanes. gen_lanes is hand-written despite its name.
- 8 ORFS: gcd, spi, uart, aes, picorv32, riscv32i, jpeg, dynamic_node.

**Excluded by the pre-registered rule** (fewer than 8 valid mutation sites): gen_mult, counter,
mac_pipe, fsm_seq, regfile, tree_top.

**Suites and commits:**
- 10–12 generic tests per design.
- 528 commits: 400 buggy and 128 clean. No build breaks.
- 6,161 test runs: 3,892 pass, 2,247 fail, 22 time out.

**Mutation score:** 276 of the 400 buggy commits (69%) are detected by at least one test. The
rest are equivalent mutants, or mutants that the generic random stimulus never exercises.

| Design | Detected | Design | Detected |
|---|---|---|---|
| gen_crc | 30/30 | aes | 20/30 |
| gen_fifo | 25/25 | riscv32i | 20/30 |
| gen_alu | 19/19 | picorv32 | 14/30 |
| spi | 23/23 | gen_mac | 12/15 |
| alu_case | 11/11 | uart | 11/30 |
| gen_fsm | 28/30 | gen_lanes | 5/7 |
| gcd | 26/30 | dynamic_node | 5/30 |
| gen_addtree | 25/30 | **jpeg** | **2/30** |

Random stimulus reaches very little of jpeg and dynamic_node: their interesting behaviour needs
protocol-correct inputs. By operator class, among single-site commits: logical/bitwise 87% are
detected, literal changes 65%, unary deletions 45%.

**Harness defect found during collection:** gcd's first collection attempt was excluded because
my metacomment filter missed `// verilator …` *line* comments. Verilator 5.020 rejects these. I
fixed the filter and re-collected gcd before the freeze. The other designs were unaffected: any
design the defect touched would have failed its coverage build, not passed with bad data.

## 2. Primary result (leave-one-design-out, 276 scored commits)

| Ordering | APFD | APFDc (cost = cycles) | First-failure position (fraction of suite) |
|---|---|---|---|
| R (random, expected) | 0.500 | 0.499 | 0.152 |
| S (shortest first) | 0.465 | **0.697** | 0.182 |
| H (history) | 0.606 | 0.605 | 0.100 |
| **CH (coverage, then history)** | **0.607** | 0.602 | 0.100 |
| **HGB (primary candidate)** | 0.595 | 0.477 | 0.113 |
| LR (secondary) | 0.617 | 0.374 | 0.100 |

- **HGB − CH:** −0.013 [−0.024, −0.001] on APFD, −0.125 [−0.210, −0.044] on APFDc.
- **Per design:**
  - HGB beats CH most on dynamic_node (0.892 vs 0.825) and picorv32 (0.738 vs 0.715).
  - It loses on gen_addtree (0.506 vs 0.560), spi (0.614 vs 0.660), gen_alu and gen_crc.
- **The designs with sparse failures gain most from any history-based ordering:**
  - dynamic_node: 0.82–0.89 vs 0.49 random;
  - riscv32i: 0.74–0.78 vs 0.50 random;
  - picorv32: 0.71–0.76 vs 0.50 random.

## 3. Secondary analyses

- **Temporal split** (train on every design's first half, score the second halves; 135
  commits): CH 0.631, H 0.632, LR 0.621, HGB 0.600. HGB − CH = −0.031 [−0.053, −0.014].
- **HGB ablations:**
  - without coverage features: 0.593 (vs CH −0.014 [−0.025, −0.002]);
  - without history features: 0.599 (vs CH −0.009 [−0.032, +0.008]).

  Neither feature family rescues the learned model.
- **APFDc:** cost matters because test lengths range from 16 to 2,000 cycles.
  - When most tests fail, running cheap tests first finds a failure for little cost, so
    shortest-first wins APFDc while losing APFD.
  - The learned models rank by P(fail). That prefers long tests, which fail most often (fail
    rate 0.65 for `long` vs 0.49 for `smoke`), so they are the worst on cost.
  - A cost-aware learned ordering (P(fail)/cost) was not pre-registered and is not tested
    here.

## 4. Exploratory: why the differences are small (`scripts/exploratory_e7.py`)

Not pre-registered; it describes the data and makes no claim.

- **Failure density:**
  - Median failing fraction per scored commit: 0.80. Mean: 0.71.
  - 53 commits fail every test; 89 fail 75–99%.
  - By design: uart and gen_lanes have a median of 1.0, while dynamic_node (0.08), riscv32i
    (0.21) and picorv32 (0.42) are the only designs with sparse failures.
  - This is a property of the benchmark: golden-trace tests compare every output on every
    cycle, so almost any visible change fails almost every test. The protocol listed it as a
    threat.
- **On the 53 commits where at most half the tests fail** (9 designs):
  - H 0.746, CH 0.753, HGB 0.746, LR 0.763, random 0.500.
  - HGB − CH −0.007 [−0.062, +0.039].
  - History ordering is worth about +0.25 APFD here, and the learned model still only ties it.
- **Coverage:** failing rows have a higher covered-change fraction (0.85 vs 0.53 for passing
  rows). But 66% of all rows have a fraction of 1, because the generic suites cover nearly the
  same lines. So coverage separates tests too little to change the ordering.

## 5. Decision for the product

- The regression-ordering feature uses the **history heuristic** (H, or CH where coverage is
  available), not a learned ranker. It is the simplest ordering that is never significantly
  beaten here.
- When test costs differ a lot and most tests fail together, the report should also show the
  **shortest-first** order.
- See ADR-020.

## 6. Limitations

- **Simulated history.** Mutants are not real bugs, and mutant-based TCP results tend to be
  optimistic (R74).
- **Generic suites.**
  - The golden-trace tests are much stricter than real assertion-based tests, which makes
    failures unrealistically dense.
  - Random stimulus barely exercises protocol-driven designs (jpeg 2/30 detected).
- **Scale.** 16 designs and 276 scored commits; per-design results rest on 2–30 commits each.
- **No prior-work comparison.** The two hardware TCP papers (R72, R73) were found at search
  level only and were not read or reproduced.
- **Next benchmark.** A D4 v2 should use per-output or assertion-style checks, so that
  failures are sparse, plus a cost-aware learned ordering. Both would need a new pre-registered
  protocol (TODO P6-06, P6-07).
