# Phase 7 results: E8, signoff timing risk on unseen designs

**Protocol:** `docs/experiments.md` §14, committed as `e6020b3` before any risk model.

**Code and inputs:** committed in `72e725e` and `cb0e6c1`. That covers D3 v2, the clock-period
table and two logged deviations, all before any number existed.

**Data:** D1 v2 (`3f601a94fdbaf60d`) × D3 v2 (`4f335cdcc476bb58`, adds `g_depth`).

**Record:** `experiments/e8_3f601a94fdbaf60d_4f335cdcc476bb58.json` (seed 0).

**Exploratory follow-up:** `scripts/exploratory_e8.py` →
`experiments/exploratory_e8_*.json`.

## Summary

| | Result |
|---|---|
| **Which risks D1 can support** | **Only signoff setup violation:** 115 of 354 runs. Hold violations: 0. DRC errors: 1. Run failures: 18, mostly config errors that the preflight now blocks. Hold, DRC and run-failure risk models are not possible on this data |
| **H8a** (before the run: depth, period, size + platform vs the platform base rate) | **Supported as pre-registered:** Brier 0.113 vs 0.255, Δ −0.142 [−0.225, −0.076]; PR-AUC 0.85. **But confounded (exploratory, §3):** every ORFS group always fails and every generated group passes, so origin alone predicts the label. An origin-only predictor reaches Brier 0.003 and beats LRa significantly. This is **not evidence** that RTL features predict timing closure |
| **H8b** (after floorplan: calibrated LR on normalised slack vs the rule "floorplan WNS < 0") | **Not supported:** the rule is already almost perfect, with 7 errors in 354 runs (Brier 0.020). LR: Δ +0.009 [−0.002, +0.020]. HGB is slightly but significantly worse (+0.003 [+0.0001, +0.008]) |
| Later stages (secondary) | After detailed placement, CTS and global route, LR on normalised slack has lower Brier than the sign rule (CTS 0.018 vs 0.031). Descriptive only |

## 1. Data and the two logged deviations

- **Runs:** 354 successful D1 v2 runs, 18 design groups. 336 runs (16 groups) have complete
  pre-run features. Excluded from the before-the-run question: ibex, mock-alu, and riscv32i on
  asap7 (its ORFS top includes memory macros).
- **Clock periods:** from each config's SDC in the pinned image, or from the generator code
  that wrote the generated designs' SDCs. They are committed in `data/d1/clock_periods.json`.
- **Deviation 1: the period cross-check.** The pre-registered equality T = 1/fmax + WNS failed
  on 137 runs.
  - The cause is my wrong assumption, not wrong periods. ORFS's fmax comes from
    register-to-register paths, while WNS also covers I/O paths constrained by input/output
    delays. dynamic_node, for example, sets input delays of up to 2.1 ns against a 2.0 ns clock.
  - The valid check is 1/fmax + WNS ≤ T(1 + 1%). Every run passes it, and equality holds on 217.
  - The change was logged before any model was fitted. No run was excluded.
- **Deviation 2:** the first run crashed in scikit-learn's HGB on an all-missing `cfg__*`
  column. HGB now drops such columns, as E1 does. It was logged before any number existed and
  does not affect the primary logistic models.
- **New feature, `g_depth`:** Yosys's longest topological path in the generic netlist. D3 v2
  reproduces every D3 v1 feature exactly, which I checked before freezing.

## 2. Results as pre-registered

**H8a: before the run** (336 runs, 16 groups, LOGO)

| Model | Brier | PR-AUC | ECE |
|---|---|---|---|
| B0 (platform prevalence) | 0.255 | 0.18 | 0.32 |
| **LRa** (ln depth, ln T, ln cells, platform) | **0.113** | 0.85 | 0.11 |
| HGBa (all D3 + ln T + platform + knobs; secondary) | 0.057 | 0.92 | 0.06 |

- **LRa − B0:** −0.142 [−0.225, −0.076], so the criterion is met.
- **HGBa − B0:** −0.198 [−0.356, −0.081].
- **Reliability of LRa:** it is under-confident in the middle range. Predictions near 0.46
  correspond to an observed rate of 0.82.

**H8b: after floorplan** (354 runs, 18 groups)

| Model | Brier | PR-AUC | ECE |
|---|---|---|---|
| **Rule: floorplan WNS < 0** | **0.020** | 0.95 | 0.02 |
| LRb (normalised WNS, TNS, platform) | 0.028 | 0.96 | 0.07 |
| HGBb (secondary) | 0.023 | 0.93 | 0.03 |
| B0 | 0.261 | 0.22 | 0.28 |

- **The rule's confusion matrix:** 110 true positives, 237 true negatives, 2 false positives,
  5 false negatives.
- **LRb − rule:** +0.009 [−0.002, +0.020], so H8b is not supported.
- **HGBb − rule:** +0.003 [+0.0001, +0.008].

**Progressive risk** (secondary; LR on that stage's normalised slack vs the sign rule)

| Stage | LR Brier | Rule Brier |
|---|---|---|
| floorplan | 0.028 | 0.020 |
| global place | 0.019 | 0.017 |
| detailed place | 0.017 | 0.020 |
| CTS | 0.018 | 0.031 |
| global route | 0.018 | 0.025 |

From detailed placement on, the slack *magnitude* starts to matter: timing repair later flips
some signs, and the rule misses those. This was not judged.

## 3. Exploratory: why H8a's "support" is not what it seems

- **The label follows origin almost exactly:**

  | Origin | Failure rate | Groups |
  |---|---|---|
  | ORFS | 100% | all 9 |
  | Generated | 0.4% | 7 (1 failing run, in gen_alu) |

- **The reason:** ORFS ships its reference designs with deliberately aggressive clocks, while
  my generators use generous ones.
- **Consequence:** inside either origin there is essentially no variation to learn from.
- **An origin-only predictor** (training-fold failure rate per origin) reaches **Brier 0.003**.
  LRa is significantly worse than it: +0.110 [+0.044, +0.198].
- **LRa's coefficients:**
  - standardised `ln T` −6.1, `ln g_cells` +0.70, `ln g_depth` +0.29;
  - large platform terms, which absorb asap7's picosecond unit.

  The period term dominates. Periods do overlap between origins (on nangate45 both have 1.0
  and 2.0 ns), so the model is not reading origin from the period alone. But it has no
  within-origin variation to learn depth effects from.
- **What H8a can and cannot claim:** in E8, B0 knew the platform but not the origin, so beating
  it shows little. The protocol listed "periods carry the designers' expectations" as a threat.
  It turned out to be the dominant effect.
- **What a real test needs:** the *same* designs run at several clock periods, so that each
  design both passes and fails (TODO P7-06).

## 4. Decision for the product (ADR-021)

- **No timing risk before the run.** A pre-run timing-risk estimate is not offered: E8 cannot
  tell whether it would work.
- **After floorplan,** the report shows the floorplan slack sign as the signoff-timing
  prediction, with its measured record: 7 errors in 354 runs on unseen designs (2 false alarms,
  5 misses). Floorplan is a few percent of the run time, so this is an early, cheap warning.
- **Later stages:** normalised-slack probabilities after detailed placement are a candidate for
  a pre-registered test (P7-07), not a feature yet.

## 5. Limitations

- **Labels:** one risk label only. Hold, DRC and run-failure risk need data with positives.
- **Effective sample:** labels are nearly constant within groups, so the effective sample is
  the 16–18 groups, and those are split perfectly by origin.
- **Depth:** `g_depth` counts generic unit cells, not real delays.
- **Floorplan STA:** it has no wire delay. Its sign was nonetheless right in 98% of runs, but
  only on these designs and clocks.
