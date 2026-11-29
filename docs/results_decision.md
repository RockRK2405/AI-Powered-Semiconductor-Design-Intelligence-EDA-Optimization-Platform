# Phase 8 results: E9 (simulated scheduling) and the decision engine

**Protocol:** `docs/experiments.md` §15, committed as `f8bd489` before any simulation.

**Code:** committed as `cfa8530` before the run.

**Data:** D1 v2 (`3f601a94fdbaf60d`), plus D3 v2 (`4f335cdcc476bb58`) for the pre-run variant.

**Record:** `experiments/e9_3f601a94fdbaf60d_4f335cdcc476bb58.json` (seed 0). There were no
deviations from the protocol.

**Everything here is a simulation** of a batch scheduler on recorded runs. No production
saving is claimed.

## Summary

| | Result |
|---|---|
| **H9** (CONF requests beat STATIC_Q90 on mean log-regret, unseen groups) | **Supported:** ΔMLR = −0.211, 95% CI [−0.329, −0.080], 18 groups |
| Cost vs the oracle (geometric mean over runs) | CONF **1.74×**, STATIC_Q90 2.15×, POINT_1.5 1.92×, STATIC_MAX 3.78× |
| Kill rate (runs with ≥ 1 kill) | CONF 16.1%, STATIC_Q90 15.8%, CONF_95 7.9%, STATIC_MAX 3.7% |
| **Total** reserved GB·h (oracle 19.4) | CONF_95 **49.5**, STATIC_MAX 60.3, CONF 62.5, POINT_1.5 64.9, STATIC_Q90 70.6 |
| Before the run (D3 `g_cells` instead of synthesis cells) | CONF_PRE −0.132 [−0.233, −0.013] vs STATIC_Q90 on 336 runs |
| Early abort with the floorplan-slack rule (descriptive) | Would save 7.2 h, **94% of post-floorplan time on violating runs**; 2 runs wrongly stopped, 5 violating runs missed |

## 1. The decision and the simulation

- **When and what:** after synthesis, request memory M and a time limit L for the remaining
  stages (floorplan → finish).
- **Kills:**
  - A run is killed when its peak memory exceeds M (halfway through the first stage that does)
    or when its wall time exceeds L.
  - It is retried with the exhausted resource set to 2 × max(previous request, per-platform
    training maximum).
- **Cost:** reserved GB × hours over all attempts. The oracle requests exactly what the run
  needed.
- **Scoring:** every run is scored once, when its design group is held out (LOGO, 18 groups,
  354 runs).

## 2. Primary and secondary results

| Policy | Mean log-regret | Cost vs oracle | Kill rate | Turnaround / W | Total GB·h |
|---|---|---|---|---|---|
| STATIC_Q90 (comparator) | 0.766 | 2.15× | 15.8% | 1.157 | 70.6 |
| STATIC_MAX | 1.329 | 3.78× | 3.7% | 1.042 | 60.3 |
| POINT_1.5 | 0.652 | 1.92× | 29.7% | 1.241 | 64.9 |
| **CONF (90% per resource)** | **0.555** | **1.74×** | 16.1% | 1.126 | 62.5 |
| CONF_80 | 0.632 | 1.88× | 30.8% | 1.255 | 75.6 |
| CONF_95 | 0.567 | 1.76× | **7.9%** | **1.063** | **49.5** |

**Against STATIC_Q90 (ΔMLR, 95% CI):**

| Policy | ΔMLR | Significant? |
|---|---|---|
| CONF | −0.211 [−0.329, −0.080] | yes (primary) |
| CONF_95 | −0.199 [−0.340, −0.092] | yes |
| POINT_1.5 | −0.114 [−0.224, −0.025] | yes |
| CONF_80 | −0.134 [−0.251, +0.023] | no |
| STATIC_MAX | +0.563 [+0.351, +0.689] | yes, worse |

**How to read these:**
- **Mean log-regret gives every run the same weight.**
  - Per-run fit, which is what the design-aware policies improve, dominates it.
  - In **total** GB·h, the few large runs dominate. There, killing a large run and retrying it
    is what costs most. STATIC_MAX, which almost never kills, beats CONF (60.3 vs 62.5).
  - CONF_95 is best on totals (49.5) and turnaround, with about half CONF's kill rate.
- **Kill rate vs nominal coverage.** A 90% bound on each of two resources targets only about
  81% joint completion, so CONF's 16.1% kill rate is about what the per-resource level
  implies. 95% per resource gives 7.9%.
- **By origin (mean log-regret):** CONF 0.487 on generated designs and 0.694 on ORFS designs,
  against STATIC_Q90's 0.669 and 0.966. CONF_95 does best on ORFS designs (0.506).
- **By platform:** CONF beats STATIC_Q90 on 4 of 5 platforms. ihp-sg13g2 is the exception
  (0.678 vs 0.562).
- **Before the run:** with the RTL generic cell count in place of the synthesis count, the
  policy still beats the static one (−0.132 [−0.233, −0.013]), though by less than after
  synthesis (−0.200 on the same 336 runs). This is the E6 link between `g_cells` and synthesis
  size, put to use.

## 3. Early abort with the timing rule (descriptive)

- **What the rule flags:** if floorplan WNS < 0, it recommends stopping after floorplan. It
  flags 112 runs.
- **Hours saved:** stopping them would have saved 7.17 h of the 7.63 h that violating runs spent
  after floorplan (94%). Across all runs, the post-floorplan total is 12.6 h.
- **Errors:** 2 runs that would have closed timing would be stopped, and 5 violating runs are
  missed.
- **It is a recommendation, not an automatic action.** Whether a violating run is still worth
  finishing (to inspect paths, say) is the user's call.

## 4. The decision engine (`src/siliconai/decision/engine.py`)

It assembles recommendations only from components that survived their tests. Each one carries a
status and its evidence:

| Topic | Status | Method | Evidence it cites |
|---|---|---|---|
| Memory request, time limit | RECOMMENDED, or ABSTAIN with a safe fallback | B1 + one-sided group-OOF conformal bound, **95% per resource** by default (ADR-022) | E9, the D1 v2 hash |
| Timing risk after floorplan | RECOMMENDED (violation expected) or PREDICTED | floorplan-WNS sign rule | E8 record (7/354), ADR-021 |
| Area estimate | PREDICTED | BL on `g_cells` | E6, ADR-019 |
| Failed-run diagnosis | OBSERVED (a rule matched) or PREDICTED (novelty) | keyword rules, then template novelty | the matching log lines, E5 |
| Regression test order | RECOMMENDED | failure history | E7, ADR-020 |

- **Abstention:** the engine abstains on resource requests when the platform has no training
  runs, or when the design size is outside [½ ×, 2 ×] the platform's training range. It then
  recommends the per-platform maximum. This support check was **not** evaluated in E9; E4 had
  found a distance-based OOD score unhelpful.
- **CLI:** `siliconai advise --platform P --synth-cells N [--floorplan-wns W --period T]`
  prints the recommendations as JSON.

## 5. Limitations

- **A simplified scheduler:**
  - kills happen halfway through the failing stage;
  - retries double;
  - there is no queueing, and no memory/CPU coupling.
- **Small numbers:** peak memories are small (MB to a few GB) and runs are minutes long. Only
  ratios carry over.
- **Metric choice:** the primary metric (mean log-regret) and the total-cost view point to
  different "best" policies (CONF vs CONF_95). The product default of 95% (ADR-022) rests on the
  secondary results, not on a pre-registered comparison.
- **Model limits:** B1 is the model that survived E1/E1b, and it misses most on unseen
  platform × size combinations. The intervals inherit that.
