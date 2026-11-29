# Phase 5 results: E6, PPA from RTL features on unseen designs

**Protocol:** `docs/experiments.md` §12. Committed as `2486213`, before any model was fitted. The
code was committed as `3b1d37f` before the run.

**Record:** `experiments/e6_3f601a94fdbaf60d_d3dae5ee31e05ced.json`
- Data: D1 v2 (`3f601a94fdbaf60d`) × D3 v1 (`d3dae5ee31e05ced`).
- Seed 0; 45 minutes on 4 CPUs.
- No deviations from the protocol.

## Summary

| | Result |
|---|---|
| **H6** (hybrid beats the log-linear size baseline BL on post-synthesis area, unseen groups) | **Not supported.** ΔMAE (hybrid − BL) = −0.022 on the ln scale, 95% CI [−0.167, +0.101], 16 groups |
| BL alone | MAE 0.354 on ln(area): **median absolute error 25.5%**, R² 0.964 (ln scale). Inputs: Yosys generic cell count + platform |
| Pure tree models (HGB, RF) on all features | **Significantly worse** than BL for area (HGB − BL +0.066 [+0.002, +0.177]) and cell count |
| Remove the generic-synthesis features | Area MAE 2.0–2.7× higher: Ridge/HGB 0.87/0.85 with AST only, vs 0.32/0.42 with all features |
| Secondary: floorplan power (default activity) | The one target where learned models beat BL: HGB − BL −0.238 [−0.474, −0.022]. Not judged; see §4 |
| Secondary: floorplan fmax | Nothing beats BL (MAE 0.31). Even the platform median is only 0.12 worse |

**What this means:** for an unseen design, the best area estimate here is a two-term model: how
many cells a quick technology-independent Yosys synthesis produces, plus which platform. The
extra structural features help some design groups and hurt others by similar amounts, so their
net effect is not distinguishable from zero.

## 1. Data

- **Size:** 133 design × platform units, 32 designs, 16 design groups (7 generated, 9 ORFS).
- **Exclusions (pre-registered):** ibex (no Yosys features), mock-alu (stopped by the lint gate),
  and riscv32i on asap7 (different top). One fewer unit than the 134 expected, because the
  exclusion removed that riscv32i unit.
- **Targets:** each is the median over the unit's runs. The within-unit spread has median 0:
  synthesis is deterministic for a given configuration. The maximum is 20% for area and cell
  count and 44% for fmax, from units whose runs differ in `SYNTH_HIERARCHICAL`.

## 2. Primary endpoint: ln(post-synthesis standard-cell area)

| Model | MAE (ln) | MdAPE | R² (ln) | Δ vs BL [95% CI] |
|---|---|---|---|---|
| B0 (platform median) | 1.215 | 83% | 0.642 | +0.862 [+0.589, +1.171] |
| **BL** (ln g_cells + platform) | **0.354** | **25.5%** | 0.964 | — |
| **Hybrid** (BL + HGB on residuals) | 0.331 | 31.9% | 0.974 | **−0.022 [−0.167, +0.101]** |
| Ridge (all features) | 0.322 | 26.9% | 0.973 | −0.032 [−0.173, +0.097] |
| RF | 0.422 | 34.1% | 0.945 | +0.068 [+0.015, +0.150] |
| HGB | 0.420 | 32.8% | 0.946 | +0.066 [+0.002, +0.177] |

The hybrid's MAE is slightly lower but its median error is higher. It fixes a few large misses
and adds error elsewhere: it is better on 6 of the 16 groups and worse on 10.

**Per group** (MAE, ln area):

| Hybrid better than BL | BL | Hybrid | Hybrid worse than BL | BL | Hybrid |
|---|---|---|---|---|---|
| gen_fifo | 0.997 | 0.547 | jpeg | 0.169 | 0.753 |
| ethmac | 0.899 | 0.650 | riscv32i | 0.183 | 0.541 |
| gen_mult | 0.329 | 0.102 | picorv32 | 0.082 | 0.431 |
| dynamic_node | 0.328 | 0.120 | aes | 0.121 | 0.387 |
| gen_crc | 0.329 | 0.136 | uart | 0.107 | 0.276 |
| spi | 0.723 | 0.673 | gen_mac | 0.187 | 0.326 |
| | | | gen_addtree, gen_alu, gen_fsm, gcd | 0.13–0.51 | 0.14–0.58 |

- **By origin:**
  - On **generated** designs the hybrid is better: 0.324 vs BL 0.377.
  - On **real ORFS designs** BL is clearly better: 0.215 vs 0.377. The residual model learns
    corrections from families like fifo and mult that do not carry over to processors and
    cryptographic cores.
  - These splits are secondary and were not judged, but they are the most useful practical
    finding.
- **By platform:** BL's MAE is 0.33–0.38 on every platform, so no platform is badly served.

## 3. Feature-set ablation (secondary)

| Features | Ridge | HGB |
|---|---|---|
| AST only (no synthesis at all) | 0.872 | 0.845 |
| AST + Yosys structural (no generic synthesis) | 0.922 | 1.041 |
| All (with `g_cells`, `g_ff_bits`, `g_logic_cells`) | **0.322** | **0.420** |

The generic-synthesis count is what carries the size information. Source-level and coarse-cell
counts alone are 2.0–2.7× worse on unseen designs (vs the same model with all features). Adding the Yosys coarse counts to the AST
features did not help (Ridge) or hurt (HGB). With 16 groups, that is noise, not evidence.

## 4. Secondary targets

| Target | BL | Hybrid | Best other | Hybrid − BL [95% CI] |
|---|---|---|---|---|
| ln(synth cell count) | 0.295 | **0.251** | HGB 0.418 | −0.045 [−0.105, +0.016] |
| ln(fmax at floorplan) | **0.310** | 0.327 | RF 0.315 | +0.017 [−0.015, +0.062] |
| ln(power at floorplan) | 0.883 | 0.670 | **Ridge 0.586**, HGB 0.646 | −0.214 [−0.650, +0.155] |

- **Power** is the one place where the structural features clearly add something: HGB − BL
  −0.238 [−0.474, −0.022]. This is plausible. With default switching activity, power follows
  the flop count (clock and sequential power) and the logic mix, not only the total cell count.
  But it is a secondary target with a proxy label (no real workload), and the comparison was
  not pre-registered as a hypothesis. So it is a lead for a future pre-registered test, not a
  result.
- **fmax** is hard to predict from RTL size in either direction. The platform median alone is
  within 0.12 of the best model. A useful timing model will need path-level structure (logic
  depth), which these features do not contain.

## 5. SHAP (descriptive; models fitted on all 133 units)

- **HGB:** platform and size dominate. Mean |SHAP|:
  - `plat__asap7` 1.35;
  - `g_cells` 0.77;
  - `plat__nangate45` 0.52;
  - `g_ff_bits` 0.30;
  - every source-level feature ≤ 0.04.
- **Hybrid's residual model** (what BL misses):
  - `y_mem_bits` 0.138;
  - `ast_in_ports` 0.109;
  - `ast_addsub_bits` 0.076;
  - then a long tail ≤ 0.03.
  - BL's fitted slope is 0.97, so area grows almost exactly in proportion to the generic cell
    count.
- **How to read this:** RAM bits as the top residual feature matches the per-group table, where
  the memory-heavy family gen_fifo is BL's largest miss. *Why* generic-synthesis cell counts
  understate ORFS area for memory-heavy designs is not established here. This describes the
  models; it is not causal evidence.

## 6. Decision for the product

- **The PPA estimate shown to users is BL:** `exp(a + 0.97·ln g_cells + platform)`.
- **What to tell users:** about ±25% median error on area for an unseen design on a known
  platform, and larger for memory-heavy designs.
- **No learned model is offered** for area or fmax.
- **Power** is shown only as a labelled proxy, and only after a pre-registered test on new
  designs (TODO P5-05).
- See ADR-019.

## 7. Limitations

- **Small sample:** 16 design groups, so CIs are wide. Generated families supply 23 of the 32
  designs, and their corrections do not transfer to real designs.
- **Target choice:** area is post-synthesis standard-cell area. Post-route area and utilisation
  depend on floorplan knobs and are not modelled.
- **Proxy labels:** the power label uses default activity, and fmax depends on per-design clock
  constraints.
- **Unseen platforms:** a platform the models have never seen is out of scope (platform enters
  as one-hot).
- **No benchmark comparison:** no comparison with published RTL→PPA models (MasterRTL etc.).
  They use different data, and their code and data were not run here.
