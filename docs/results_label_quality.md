# P11-09 to P11-13 results: first-run overhead in runtime labels (L1–L4)

**Protocols:**

- **L1:** `docs/experiments.md` §18, committed as `5946a43` before any L1 run. The flag rule was
  added as an addendum (`7af5769`) after L1's results and before any sensitivity analysis.
- **L2:** §19, committed as `73dc496` about two minutes after a VM boot, before anything read the
  ORFS image. Its code was committed as `5a3aeaf` before the run.
- **L3:** §20, the corrected replication, committed as `a801dc6`. Its code was committed as
  `dd339bf`, both in the session before the boot in which L3 ran.
- **L4:** §21, a slow-start flag from idle time, committed as `136e73f` about 2 minutes after a
  boot. Its code was committed as `124a952`, before the new runs.

**Code:** committed as `69cd714` before the run (`scripts/run_l1.py`,
`siliconai/eda/warmup.py`, `siliconai/label_quality.py`).

**Data and records:**

- `data/l1/`: the registry export of all 35 runs, the converted-library counts and the
  warm-ups;
- `experiments/l1.json`: the record. `scripts/run_l1.py --from-registry` recomputes it
  identically from `data/l1/`;
- `data/l1/d1_slow_starts.json`: the flagged D1 runs;
- `experiments/exploratory_l1_*.json`: the sensitivity runs;
- `data/l2/` and `experiments/l2.json`: L2 (`scripts/run_l2.py --experiment l2 --from-registry`
  recomputes it);
- `data/l3/` and `experiments/l3.json`: L3 (the same with `--experiment l3`);
- `data/l4/` and `experiments/l4.json`: L4 (`scripts/run_l4.py --from-registry`);
  `data/l4/d1_slow_starts.json` holds D1 re-flagged with the L4 rule.
- `data/d1/d1_v1_1.parquet` and `d1_v2_1.parquet` (P11-14): D1 v1 and v2 with the L4 rule's
  columns (`meta__label_idle_s`, `meta__label_inflation`, `meta__slow_start`). On them,
  `scripts/run_experiments.py --exclude-slow-starts` uses the inputs of §6's sensitivity
  analysis.

## Summary

| Question | Result |
|---|---|
| **L1a:** does a cold page cache inflate the runtime labels? | **Not supported.** After the page cache was dropped, `gcd` was not slower: median ln(T_COLD / T_WARM) = −0.002 (needed ≥ 0.05), and it was slower in only 4 of 10 blocks (needed 9) |
| **L1b:** does the warm-up W1 remove the overhead? | **Not interpreted** (L1a failed). For the record: median ln(T_WARMED / T_WARM) = −0.003 |
| What does cause the overhead? (exploratory) | Probably the first read of files not yet read since the VM booted. Such reads were about 3× slower than reads after a cache drop, and their extra time grows with the amount of data |
| Which D1 runs are affected? (exploratory) | 3 of 372: `gcd` and `aes` on asap7 (D1 v1), and `sai_mac_l4_w8` on ihp-sg13g2 (D1 v2) |
| Does removing them change E1 or E1b? (exploratory) | **No.** E1: every verdict and best baseline unchanged; the primary ΔMAE moves by ≤ 0.012. E1b: still not supported, and its ΔMAE moves by ≤ 0.012 |
| **L2a:** right after a boot, is the first run slow in steps whose tools were not warmed? | **Supported:** +5.48 s in `6_1_merge` (Python/KLayout) and `4_rsz_lec` (kepler-formal), against a threshold of 1.5 s |
| **L2b:** are the steps whose tools were warmed not slow? | **Could not be evaluated.** The protocol named a Yosys step that asap7 does not run. **Not pre-registered:** the warmed OpenROAD steps had +0.31 s (threshold 0.5 s) |
| **L3a:** the same as L2a, on a new boot | **Supported:** +5.11 s (threshold 1.5 s) |
| **L3b:** are the warmed OpenROAD steps not slow? | **Supported:** +0.30 s (threshold 0.5 s), with the steps fixed in advance |
| **L4:** does a flag based on idle time (wall − CPU) catch inflated labels that the §18 flag misses? | **Passes validation on unseen runs.** Both first runs inflated by ≥ 10% were flagged, one of which the §18 flag missed, and no repeat run was flagged. Its estimate of the inflation was within 0.04 of the measured value |
| Does removing the runs it flags in D1 change E1 or E1b? (exploratory) | **No pre-registered verdict changes:** H1 and H1b stay not supported. ΔMAE moves by ≤ 0.029. One secondary E1 target near the boundary flips to supported (`y__floorplan__ln_peak`, a memory label the flag cannot have corrected), and the route-wall interval now excludes zero on the side where HGB is worse |

**As pre-registered:**

- **L1:** the page-cache explanation is rejected.
- **L2:** a cold state after a boot exists, which supports the after-boot explanation. Whether
  the warm-up removes it was supported only post hoc.
- **L3:** both criteria supported on a new boot. As §20 specified, `siliconai sweep` now warms up
  before each platform's first run by default (`--no-warmup` turns it off).
- **L4:** the idle-time flag passed, so it replaces the §18 flag in `scripts/flag_slow_starts.py`
  (`--rule wbl` keeps the old one).

## 1. L1 as pre-registered

**The design:**

- `gcd` (default configuration) on 5 platforms × 2 replicates = 10 blocks.
- In each block:
  - **COLD:** drop the page cache, then run;
  - **WARM:** run again immediately;
  - **WARMED:** drop the cache, run the warm-up W1, then run.
- T is the sum of the step wall times in the label stages (synth to finish), the input of
  `y__total__ln_wall`.
- One gcd run per platform first filled the binary-liberty cache. No analysed run converted a
  library, so all 10 blocks were used.

| Platform | Replicate | T_COLD | T_WARM | T_WARMED | ln(COLD / WARM) | ln(WARMED / WARM) |
|---|---|---|---|---|---|---|
| nangate45 | 1 | 36.09 | 35.79 | 36.64 | +0.008 | +0.024 |
| sky130hd | 1 | 31.73 | 30.95 | 30.63 | +0.025 | −0.010 |
| asap7 | 1 | 29.30 | 30.04 | 28.64 | −0.025 | −0.048 |
| ihp-sg13g2 | 1 | 62.33 | 62.60 | 66.08 | −0.004 | +0.054 |
| gf180 | 1 | 29.02 | 29.79 | 29.48 | −0.026 | −0.011 |
| nangate45 | 2 | 35.65 | 34.74 | 34.45 | +0.026 | −0.008 |
| sky130hd | 2 | 30.37 | 30.16 | 31.23 | +0.007 | +0.035 |
| asap7 | 2 | 28.72 | 29.25 | 30.97 | −0.018 | +0.057 |
| ihp-sg13g2 | 2 | 61.36 | 62.66 | 62.79 | −0.021 | +0.002 |
| gf180 | 2 | 29.33 | 29.34 | 28.47 | −0.000 | −0.030 |

- **Size of the differences:** they are run-to-run noise. The median |ln ratio| is 0.020 for
  COLD and 0.027 for WARMED, against 0.026–0.034 between repeats within a day in D1.
- **Per step, COLD vs WARM:** the largest median extra time is 0.07 s (`6_1_merge`), with 0.055 s
  for `write_binary_libs` and 0.02 s for `1_2_yosys`. After boots, R2 and D1 had seconds in
  these steps.
- **Peak memory:** unchanged. The largest step peak was 637 MB for both COLD and WARM.

## 2. Exploratory: what does cause the overhead?

L1 was not designed for this question; these are observations.

- **When it happened:**
  - **R2's first run:** +16.6 s, its first ORFS run after the VM booted.
  - **D1's `aes` on asap7:** the first run after a new boot.
  - **D1's `gcd` on asap7 and `sai_mac` on ihp-sg13g2:** after pauses of 3.8 and 4.6 hours.
  - **Never** between runs in a continuous session.
- **Not the library conversion:** the slow D1 runs converted no library (`aes`, `sai_mac`) or
  converted 5. Converting 5 asap7 libraries takes about 1 s.
- **A second level of caching:** W1 read each platform's files twice, each time right after the
  page cache was dropped. The first time, a platform's files had not been read since the VM
  booted:

  | Platform | Platform files | W1 read time: first | second | Extra |
  |---|---|---|---|---|
  | asap7 | 222 MB | 7.98 s | 2.54 s | +5.4 s |
  | gf180 | 108 MB | 4.92 s | 2.25 s | +2.7 s |
  | ihp-sg13g2 | 96 MB | 4.40 s | 2.22 s | +2.2 s |
  | sky130hd | 20 MB | 2.69 s | 2.36 s | +0.3 s |
  | nangate45 | 11 MB | 2.30 s | 2.33 s | about 0 |

  Each W1 read 1.1–1.3 GB. The tool installations had already been read since the boot, by the
  setup runs.
- **The likely picture:**
  - the VM's disk serves data it has not yet served since the boot slowly, roughly in
    proportion to its size;
  - data read once stays fast, even after the guest's page cache is dropped;
  - this fits a cache below the VM, outside what `drop_caches` reaches. Not verified.
  - At that rate, the tools a run needs first after a boot (the OpenROAD binary is 196 MB,
    Yosys 80 MB, the Python environment for KLayout 350 MB) would cost seconds. That matches the
    extra 7.4 s (`write_binary_libs`), 2.2 s (`1_2_yosys`) and 3.4 s (`6_1_merge`) of R2's first
    run.
- **What this means for warming up:** a warm-up would have to run right after a boot to help.
  A page-cache drop cannot simulate that, so L1 could not test it. TODO P11-10 describes a test
  that can.
- **A measurement caveat:** this session's first read of the tools was not an L1 run. An
  integration test of W1 ran shortly before L1 and read them. So no L1 run started from
  a boot-fresh state, even though L1 drops the page cache as its protocol defines.

## 3. Exploratory: the affected D1 runs and the sensitivity of E1 and E1b

**The flag rule**, fixed after L1 and before any sensitivity analysis: a run is a slow start if
`write_binary_libs` took more than 1.0 s + 0.5 s per converted library.

- **Why this step:**
  - it is outside every label;
  - it is the first OpenROAD step of every run, after the two Yosys steps, so it is where the
    196 MB OpenROAD binary is first loaded;
  - it does nearly the same work for every design.
- **Basis:**
  - in L1, it took at most 0.16 s when it converted nothing;
  - converting 5 asap7 libraries took 1.0–1.9 s.

| Flagged run | In | `write_binary_libs` | Converted | Context |
|---|---|---|---|---|
| `gcd_asap7_44136fa3_r0` | D1 v1 | 10.03 s | 5 | first asap7 run, after a 3.8 h pause |
| `aes_asap7_f1ace752_r0` | D1 v1 | 8.18 s | 0 | first run after a new boot |
| `sai_mac_l4_w8_ihp-sg13g2_44136fa3_r0` | D1 v2 | 6.81 s | 0 | after a 4.6 h pause |

**How much the labels moved:** D1 has a repeat of `gcd` on asap7 with the same configuration,
which shows the size of the effect:

- T was 37.9 s in the flagged run and 27.0 s in the repeat (ln ratio 0.34), a 40% inflated
  `y__total` label;
- the repeat matches L1's 29–30 s.

The other two have no repeat. Their T is larger (`aes` 332 s, `sai_mac` 104 s), so a few
seconds of overhead weigh less.

**Sensitivity of E1** (D1 v1 without its 2 flagged rows; 173 of 175 rows):

| Target | Best baseline | HGB − baseline ΔMAE, committed | Without flagged rows | Verdict |
|---|---|---|---|---|
| `y__route__ln_wall` (primary) | B1 | +0.189 [−0.003, +0.320] | +0.178 [−0.002, +0.313] | not supported, unchanged |
| `y__total__ln_wall` (primary) | B1 | +0.148 [−0.043, +0.354] | +0.160 [−0.029, +0.365] | not supported, unchanged |
| `y__finish__ln_wall` | B1 | −0.035 [−0.116, +0.059] | −0.053 [−0.141, +0.042] | not supported, unchanged |
| `y__cts__ln_wall` | B1 | −0.001 [−0.180, +0.197] | +0.025 [−0.169, +0.231] | not supported, unchanged |

- **Nothing changes:** H1 stays not supported, and all 11 target verdicts and best baselines are
  unchanged.
- **The shifts are small:** ΔMAE moves by at most 0.03, against confidence intervals about 0.4
  wide.

**Sensitivity of E1b** (D1 v2 without its 3 flagged rows, with D1 v1 without its 2 as the seen
rows; 178 new runs scored instead of 179):

| Target | Hybrid − B1 ΔMAE on new runs, committed | Without flagged rows | HGB − B1, committed → without |
|---|---|---|---|
| `y__total__ln_wall` | −0.136 [−0.311, +0.054] | −0.147 [−0.315, +0.033] | −0.126 → −0.129 |
| `y__route__ln_wall` | −0.135 [−0.312, +0.062] | −0.123 [−0.308, +0.073] | −0.098 → −0.106 |

- **The verdict holds:** H1b stays not supported, because both intervals still include 0.
- **Interval coverage on new runs** moves by at most 0.023: 0.877 → 0.854 for HGB on route.

**Reading these together:**

- **The labels:** the slow starts made a few labels wrong, one of them by 40%.
- **The conclusions:** they did not move any conclusion, because 2–3 rows out of 175–354 carry
  little weight against differences between design groups.
- **What to fix:** the problem worth fixing is in future collection, small designs after a boot,
  not in the published results.

**Reproduce:**

```bash
python scripts/flag_slow_starts.py --filtered-dir /tmp/noslow
```

```bash
python scripts/run_experiments.py --data /tmp/noslow/d1_v1_noslow.parquet --only e1 --out-dir /tmp/noslow
```

```bash
python scripts/run_experiments.py --data /tmp/noslow/d1_v2_noslow.parquet --only e1b --seen /tmp/noslow/d1_v1_noslow.parquet --out-dir /tmp/noslow
```

The records are `experiments/exploratory_l1_e1_ec97ed2a5f903b3c.json` and
`experiments/exploratory_l1_e1b_6c99800f9d481a59.json`.

## 4. L2: a partial warm-up in a fresh boot (P11-10)

**The design (§19):** the run started 5 minutes after the VM booted (boot id `403bb224…`), before
anything else had read the ORFS image in that boot.

1. **W1p**, the partial warm-up, read only OpenROAD, Yosys, their linked libraries and the asap7
   platform: 504 MB. It did not read kepler-formal or the Python environment that runs KLayout.
2. `gcd` on asap7 ran twice, FIRST then SECOND.
3. The steps whose tool was not warmed are the negative control.

**What happened:**

| | |
|---|---|
| W1p's first read | 17.25 s (about 29 MB/s) |
| W1p again, after a page-cache drop | 0.85 s |
| T, FIRST / SECOND | 35.66 s / 29.19 s (ln ratio 0.20) |

**Per step, FIRST − SECOND:**

| Step | Tool | Warmed by W1p? | Extra |
|---|---|---|---|
| `6_1_merge` | Python with KLayout | no | **+3.81 s** |
| `4_rsz_lec` | kepler-formal | no | **+1.67 s** |
| `6_report` | OpenROAD | yes | +0.47 s |
| `5_2_route` | OpenROAD | yes | +0.33 s |
| `1_synth` | OpenROAD (asap7 synthesizes here) | yes | +0.19 s |
| `write_binary_libs` | OpenROAD | yes | +0.12 s |
| the 14 other steps | OpenROAD | yes | −0.11 to +0.13 s |

- **L2a, the boot was cold for unwarmed tools:** 3.81 + 1.67 = 5.48 s ≥ 1.5 s. **Supported.**
- **L2b, warmed steps not slow:** §19 named `write_binary_libs` and `1_2_yosys`.
  - **Not evaluable:** in this ORFS version asap7 (and ihp-sg13g2) synthesize inside OpenROAD's
    `1_synth`, so there is no Yosys step. L1's data already showed this, and I did not check
    it when writing §19.
  - **Not pre-registered:** the two OpenROAD steps that asap7 does run have +0.31 s, below the
    threshold.
  - **Not a decision basis:** the steps were chosen after the data was seen. L3 (§20) repeats
    the test with them fixed in advance.
- **A correction to the analysis code:** it first required all four steps for L2a, which §19
  does not. It was corrected to the protocol's definition, and the record was recomputed from
  the data.
- **gf180 afterwards (descriptive):** OpenROAD and Yosys were warm, but gf180's platform files
  had not been read. The first gf180 run's Yosys steps, which read the platform's liberty files,
  took +1.2 s; everything else took ≤ 0.27 s.
- **Slow-start flag (§18 rule):** FIRST's `write_binary_libs` took 0.20 s, so it is not flagged.
  Its slow part was later in the run, in steps the rule does not see.

**What this adds:**

- **The cold state after a boot is real and large.** The tool files took 17 s to read the first
  time and under 1 s afterwards.
- **It inflates the first run's labels:** T was 22% too large even though OpenROAD had been
  warmed.
- **Where the warm-up read the files, the extra time is small:** the largest is +0.47 s, against
  +7.4 s for OpenROAD's first step in R2's unwarmed first run. That points to the full W1
  removing the overhead, but this is not yet a pre-registered result.
- **The slow-start flag misses some cases:** a run whose OpenROAD was warm but whose
  Python/KLayout was not is not flagged.

## 5. L3: the corrected replication (P11-11)

**The run:** 45 s after the VM booted (boot id `e44c0bdc…`), before anything else had read the
ORFS image. Same sequence as L2, with fresh run ids.

| | L3 | L2 |
|---|---|---|
| W1p's first read (504 MB) | 15.91 s | 17.25 s |
| W1p again, after a page-cache drop | 0.90 s | 0.85 s |
| T, FIRST / SECOND | 34.56 s / 29.54 s | 35.66 s / 29.19 s |
| `6_1_merge` extra (not warmed) | +3.44 s | +3.81 s |
| `4_rsz_lec` extra (not warmed) | +1.67 s | +1.67 s |
| `write_binary_libs` extra (warmed) | +0.15 s | +0.12 s |
| `1_synth` extra (warmed) | +0.15 s | +0.19 s |
| largest other warmed step | +0.66 s (`6_report`) | +0.47 s (`6_report`) |

- **L3a, the boot was cold:** 3.44 + 1.67 = 5.11 s ≥ 1.5 s. **Supported.**
- **L3b, the warm-up removes the overhead of what it read:** 0.15 + 0.15 = 0.30 s ≤ 0.5 s.
  **Supported.**
- **The two boots agree** to within 0.4 s in every step that matters.
- **Remaining warm-step overhead:** `6_report`, an OpenROAD step, is the largest warmed extra in
  both (+0.66 s and +0.47 s). It may read something W1p does not; not investigated.
- **gf180 afterwards (descriptive):** its platform files had not been read. The Yosys steps,
  which read gf180's liberty files, took +1.05 s, and routing +0.80 s.

**What changed in the code** (as §20 specified):

- `siliconai sweep` runs the full W1 before the first run of each platform in each sweep chunk.
  W1 reads everything W1p reads, plus kepler-formal and the Python environment.
- `--no-warmup` turns it off. `scripts/reproduce_mini_d1.sh` passes it, so that R2's procedure
  stays as it was run.
- **The cost:** W1 reads 1.1–1.3 GB per platform.
  - In L1, that took 2.2–2.7 s when the files had already been read in the boot, and up to 8 s
    for a platform whose files had not.
  - Right after a boot, a full W1 has not been timed. At W1p's rate for unread files (about
    30 MB/s), it would take tens of seconds, more than the overhead it removes.
  - **The gain is not time:** runtime labels no longer depend on whether the machine just
    booted.

## 6. L4: a slow-start flag from idle time (P11-13)

**Why a new flag:**

- The §18 flag looks only at `write_binary_libs`, so it misses runs whose OpenROAD was warm but
  whose later tools were cold. Those are exactly L2's and L3's first runs.
- A cold start is time spent waiting for the disk, not computing. On the design data, a step's
  idle time (wall − user − sys CPU) was about 0 s when warm and close to the extra time when
  cold.

**The rule** (§21, fixed before validation):

- I is the idle time summed over the label steps;
- T is their total wall time;
- r = ln(T / (T − I)) is how much the total-time label would shrink without the idle time;
- **flag** if I ≥ 0.5 s and r ≥ 0.05.

**Validation on runs it was not designed on:**

- L3's two pairs, whose CPU times had not been examined;
- two new pairs, run 4 minutes after another boot with no warm-up.

| Pair | Measured inflation g = ln(T_FIRST / T_SECOND) | r of FIRST | FIRST flagged | SECOND flagged | §18 flag on FIRST |
|---|---|---|---|---|---|
| L4 asap7 (fully cold) | 0.213 | 0.250 (I 7.45 s) | yes | no (I 0.02 s) | yes |
| L3 asap7 (OpenROAD warmed) | 0.157 | 0.185 (I 5.83 s) | yes | no (I 0.05 s) | **no** |
| L3 gf180 (platform files cold) | 0.068 | 0.052 (I 1.55 s) | yes | no | no |
| L4 nangate45 (platform files cold) | 0.039 | 0.068 (I 2.22 s) | yes | no | no |

- **V1, sensitivity: passed.** Both first runs inflated by ≥ 0.10 were flagged. The §18 flag
  caught only the fully cold one.
- **V2, specificity: passed.** No repeat run was flagged.
  - Their idle time was 0.02–0.06 s.
  - No first run had g < 0.02, so V2's other half was not exercised.
- **Grey zone (0.02 ≤ g < 0.10):** both such first runs were flagged.
  - For L4 nangate45, the flag over-states the inflation: r 0.068 against g 0.039.
  - Its idle time is real; part of it may also be repeat-to-repeat noise in T.
- **The fully cold run:** 53.9 s wall against 34.3 s for its repeat, with T inflated by 21%.

**D1 re-flagged with the L4 rule:** 4 of 372 runs (`data/l4/d1_slow_starts.json`).

| Run | In | T | I | r | §18 flag |
|---|---|---|---|---|---|
| `gcd_asap7_44136fa3_r0` | D1 v1 | 37.9 s | 9.03 s | 0.272 | yes |
| `gcd_gf180_44136fa3_r0` | D1 v1 | 32.3 s | 4.32 s | 0.144 | no: the first gf180 run in D1 |
| `sai_mac_l4_w8_ihp-sg13g2_44136fa3_r0` | D1 v2 | 103.8 s | 9.36 s | 0.095 | yes |
| `uart_asap7_ba182e7b_r0` | D1 v1 | 40.7 s | 2.87 s | 0.073 | no |

- **`aes_asap7_f1ace752_r0` is no longer flagged.** It has 7.7 s of idle time, but against a
  332 s label that is r = 0.023. Its start was slow, but its label is barely affected.

**Sensitivity of E1** (exploratory; D1 v1 without its 3 flagged rows, 172 of 175):

| Target | Best baseline | HGB − baseline ΔMAE, committed | Without L4-flagged rows | Verdict |
|---|---|---|---|---|
| `y__route__ln_wall` (primary) | B1 | +0.189 [−0.003, +0.320] | +0.198 [**+0.018**, +0.327] | not supported, unchanged |
| `y__total__ln_wall` (primary) | B1 | +0.148 [−0.043, +0.354] | +0.164 [−0.032, +0.369] | not supported, unchanged |
| `y__floorplan__ln_peak` | B1 | −0.015 [−0.056, +0.015] | −0.022 [−0.052, **−0.002**] | **not supported → supported** |
| `y__floorplan__ln_wall` | B1 | −0.086 [−0.235, +0.048] | −0.115 [−0.261, +0.011] | not supported, unchanged |
| `y__cts__ln_wall` | B1 | −0.001 [−0.180, +0.197] | +0.023 [−0.177, +0.212] | not supported, unchanged |

- **H1 stays not supported,** and every best baseline is unchanged (B1 for all 11 targets).
- **The shifts are small:** ΔMAE moves by at most 0.029 (`y__floorplan__ln_wall`), against
  intervals 0.03–0.40 wide.
- **Two intervals cross zero, both by less than 0.02:**
  - **`y__route__ln_wall`:** the interval now excludes zero on the side where HGB is *worse* than
    B1. H1 asked whether HGB is better, so its verdict cannot change. The committed record
    already had HGB worse in its point estimate, with a lower bound of −0.003; the L1
    sensitivity had −0.002. Whether this interval excludes zero depends on which 2–3 rows are
    removed, so it is not a new finding.
  - **`y__floorplan__ln_peak`:** a secondary target becomes supported (4 of 11 instead of 3).
    A slow start inflates wall time, not peak memory, so this is not a corrected label. It is
    what removing 3 rows does to a design-group bootstrap at the boundary.
- **What this shows:** verdicts whose interval ends within about 0.02 of zero are fragile to a
  few rows. That is true of the committed record as well, and is a reason to read E1's per-target
  verdicts together with their intervals.

**Sensitivity of E1b** (exploratory; D1 v2 without its 4 flagged rows, with D1 v1 without its 3
as the seen rows; 178 new runs scored instead of 179):

| Target | Hybrid − B1 ΔMAE on new runs, committed | Without L4-flagged rows | HGB − B1, committed → without |
|---|---|---|---|
| `y__total__ln_wall` | −0.136 [−0.311, +0.054] | −0.134 [−0.320, +0.058] | −0.126 → −0.121 |
| `y__route__ln_wall` | −0.135 [−0.312, +0.062] | −0.129 [−0.315, +0.073] | −0.098 → −0.110 |

- **The verdict holds:** H1b stays not supported, because both intervals still include 0.
- **The point estimates move by at most 0.012.**
- **Interval coverage on new runs** moves by at most 0.027: 0.821 → 0.848 for the hybrid on
  route.

**Reading these together:**

- **No pre-registered conclusion changes** with either flag rule (§3 and here): H1 and H1b stay
  not supported.
- **The new rule removes a different set:** one more `gcd` run whose start was cold (gf180) and a
  `uart` run, and it keeps `aes`, whose label was barely inflated. The results move by about as
  much as with the §18 set.
- **Where the effect was real,** it was in individual labels (one by 40%), not in conclusions
  drawn from 175–354 rows.

**Reproduce:**

```bash
python scripts/flag_slow_starts.py --rule idle --out /tmp/l4flags.json --filtered-dir /tmp/noslow_l4
```

```bash
python scripts/run_experiments.py --data /tmp/noslow_l4/d1_v1_noslow.parquet --only e1 --out-dir /tmp/noslow_l4
```

```bash
python scripts/run_experiments.py --data /tmp/noslow_l4/d1_v2_noslow.parquet --only e1b --seen /tmp/noslow_l4/d1_v1_noslow.parquet --out-dir /tmp/noslow_l4
```

The records are `experiments/exploratory_l4_e1_4759fb035caa2c52.json` and
`experiments/exploratory_l4_e1b_48352c7b8cce9463.json`.

## Limits

- **L1 tested the guest page cache only.** L2 tested the after-boot case, with one pair of runs
  and no replication.
- **L2b was mis-specified;** L3 is the pre-registered evidence for the warm-up. It is one pair of
  runs, on one design and platform, in one boot. Its agreement with L2 is the only replication.
- **The full W1 was never measured itself after a boot.** Its effect is inferred: it reads a
  superset of W1p's files.
- **The idle-time flag was validated on 4 pairs, all `gcd`.**
  - Its specificity on large, multithreaded designs rests on D1's distribution: median run idle
    time 0.06 s; the rule flags 4 of 372 runs.
  - It is not on any ground truth for those designs.
- **The idle time needs CPU times.** A step whose log has no CPU time adds nothing to I.
- **Only `gcd` was used,** the smallest design. The overhead is roughly a fixed number of
  seconds, so it matters most for small designs, and L1 was built to see it there.
- **The flag rule sees only slow starts.** A run that slowed down later, for example during a
  pause in the middle of a run, would not be flagged.
- **Both sensitivity analyses are exploratory.** The pre-registered E1 and E1b results stand as
  reported.
