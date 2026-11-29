# Phase 4 results: RTL intelligence (lint gate, AST and Yosys features)

**Tools:**
- pyslang 12.2.0
- Yosys 0.33 (git sha1 2584903a060)
- Verilator 5.020

The same Yosys and Verilator versions are in Ubuntu 24.04, which CI now installs.

**Acceptance criterion (PLAN.md §12):** feature unit tests pass on ≥ 5 hand-checked designs.

## Summary

| Check | Result |
|---|---|
| Hand-checked designs (answer key committed before the extractor existed, `7eb4dc3`) | **7/7 designs, 245/245 values match** (182 AST, 63 Yosys). 0 corrections to the key. |
| Lint-gate cases | 2/2 (width truncation → `warn` with `WIDTHTRUNC`; missing `;` → `fail`, pipeline stops) |
| Generator families, expectations derived from the generator source | 7/7 families match (flip-flop bits, operator counts, multipliers, memories, FSMs). On D1, `y_fsm` misses the 128-state FSM (§2). |
| D1 v2 smoke run (34 designs: 23 generated, 11 ORFS) | 32 complete; `ibex` AST only (Yosys's own parser cannot read it); `mock-alu` stopped by the lint gate (contains pre-mapped asap7 cells) |
| AST ↔ Yosys agreement on D1 designs (descriptive) | instances, depth and div/mod 32/32; mul 31/32; memory 30/32 (25/32 before splitting out inferred ROMs, post hoc); add/sub 27/32; flip-flop bits **22/32** |
| Generic cell count `g_cells` vs real ORFS post-synthesis cell count | Spearman **0.965** (134 design × platform points, 32 designs); 0.961–0.987 per platform |
| Input-safety tests | 36 (names, sizes, encoding, includes, file-access tasks, token pasting, limits) |

Numbers: `experiments/exploratory_rtl_crosscheck.json` (final), `…_run1.json` (first run),
`data/d3/rtl_features_d1v2.jsonl` (the feature table).

## 1. Method

1. I wrote the feature definitions (`docs/rtl_features.md`) and 7 small designs, and counted
   every feature by hand into `tests/data/rtl/answer_key.yaml`. I committed them (`7eb4dc3`)
   before writing the extractor. The key has a `corrections` log for any value changed later.
   It is empty.
2. I built the extractor, ran it on the key designs and fixed the **extractor** wherever it
   disagreed (§2). The tests fail if the key is edited without a log entry.
3. As a second, larger check I wrote expectations for 7 generator families as formulas from
   the generator code. Example: a W-bit `mult` has 4W flip-flop bits and one W×W multiplier.
   These were written before those designs were run.
4. Finally I ran the extractor on every D1 v2 design. Then I compared the AST and Yosys features
   that should measure the same hardware, and `g_cells` with the real synthesis results in D1
   (§4–§6). This step is descriptive, not pre-registered.

The hand-checked designs cover:
- sequential logic with synchronous and asynchronous resets;
- signed multiply-accumulate;
- a 4-state Moore FSM;
- a 16×8 register file;
- a 3-level hierarchy with parameter overrides;
- a `case` ALU with shift and reduction;
- a generate loop.

## 2. First run on the hand-checked designs: four extractor bugs, no key errors

| # | Symptom | Cause | Fix |
|---|---|---|---|
| 1 | Every Yosys run failed | `write_json -noscopeinfo` does not exist in Yosys 0.33 | Flag removed |
| 2 | `regfile` `ast_mem_bits` 0 (key 128) | `bitWidth` is 0 for unpacked arrays in slang | Use `bitstreamWidth` |
| 3 | `gen_lanes` `ast_op_mul` 12 (key 0) | Index arithmetic `4*i` on a genvar was counted | Skip expressions that elaboration folds to a constant. The definition already excluded "range expressions"; the sentence was made explicit. |
| 4 | `fsm_seq` `y_fsm` 0 (key 1) | `opt` turned the state register into an enable flop, which `fsm_detect` skips. `fsm_detect` also rejected the FSM as "self-resetting" (its transitions return to the reset state) | Mirror Yosys's own `synth`: `opt -nodffe -nosdff` before FSM detection, plus `fsm_detect -ignore-self-reset` |

Fix 4 changes how Yosys is configured after seeing a mismatch on one design. That is the kind
of change that could overfit, so I checked both directions on D1:
- **False positives:** none of the 20 generated non-FSM designs (6 families) gets a false FSM.
- **Misses:** 2 of the 3 `gen_fsm` designs get exactly one FSM, with 32 and 15 states
  (S = 32 and 16).
- **The 128-state `gen_fsm` gets none.** Yosys turns its large next-state `case` table into a
  ROM (`proc_rom`), and `fsm_detect` cannot see a state machine behind a ROM.

So `y_fsm` undercounts large table-driven FSMs. On ORFS designs it reports:
- 5 in dynamic_node;
- 2 in picorv32;
- 1 in gcd;
- 0 elsewhere.

None of these were checked by hand.

## 3. Generator families

All 7 families match their formulas on the first run:
- `mult`, `addtree`, `mac`, `fifo`, `crc`, `alu`: AST flip-flop bits, operator counts, multipliers and memories;
- `fsm`: exactly 1 FSM, with states ≤ S.

See `tests/test_rtl_features.py::test_generator_families_match_their_construction`.

## 4. Smoke run on D1 v2 (34 designs)

All 23 generated designs: `pass` lint, all stages complete, under 3 s each.

The 11 ORFS designs. File lists and tops follow each design's `config.mk`; the RTL comes from
the pinned ORFS image and is not committed.

| Design | Result | Notes |
|---|---|---|
| aes, dynamic_node, ethmac, picorv32, riscv32i, uart, jpeg, gcd, spi | complete | jpeg slowest (54 s, mostly generic synthesis) |
| ibex | AST + lint only | Yosys's own SystemVerilog parser fails on `ibex_alu.sv:23`. ORFS uses the slang frontend for ibex. |
| mock-alu | stopped by the lint gate | `mult_hancarlson.v` is a 3.9 MB netlist of asap7 standard cells (`HAxp5_ASAP7_75t_R`, …). Without the cell library it is not RTL. This is correct gate behaviour. |

The first smoke run refused or failed 7 of the 11 ORFS designs. Each cause was a defect in my
pipeline, not in the design:

| Design | Cause | Change |
|---|---|---|
| aes, jpeg | My lexical ban on token pasting (`` `` ``) hit licence banners (``"``AS IS''"``) | Comments removed before the lexical scan. The ban was replaced by the stronger check on preprocessed tokens (§7). |
| ibex | Real token pasting in `prim_assert.sv` | Same change |
| ibex | Macros defined in one file were not seen in the next | All files parsed as one compilation unit, as Yosys and Verilator do. `SYNTHESIS` defined, as Yosys does by default. |
| mock-alu | Over the 1 MiB upload limit | Limits are a parameter. Trusted ORFS inputs get larger limits; uploads keep 1 MiB. |
| gcd | Verilator 5.020 makes the unknown metacomment `/*verilator -xinit: zeros*/` a hard error that cannot be waived | Reported as a warning (`SAI_UNKNOWN_METACOMMENT`) with `complete: false` |
| riscv32i | slang treats files mixing with and without `` `timescale`` as an error | Downgraded to a warning; Verilator warns, Yosys ignores it |
| aes, jpeg | `#1` delays made Verilator demand a timing mode | `--no-timing` (synthesis view) |

## 5. AST vs Yosys on D1 designs (descriptive)

They should agree only where they measure the same hardware (`docs/rtl_features.md` §3).

| Feature | Run 1 | Final | Disagreements in the final run, and what explains them |
|---|---|---|---|
| instances, hier_depth, divmod | 32/32 | 32/32 | none |
| mul | 31/32 | 31/32 | ethmac AST 2, Yosys 0. Not explained. |
| mem_bits | 25/32 | 30/32 | **Run 1:** all 7 disagreements were ROMs that Yosys infers from `case` tables (aes S-boxes, jpeg, 3 `gen_fsm` output tables, small ones in dynamic_node and riscv32i). In every case the extra Yosys bits equalled the inferred-ROM bits exactly. `y_rom_bits` was then split from `y_mem_bits` (**post hoc**). **Remaining 2** (aes, jpeg): Yosys turned those small arrays into registers, so they appear as flip-flops, not memory. |
| addsub | 27/32 | 27/32 | **Yosys has fewer** on dynamic_node, ethmac, picorv32 and uart. For dynamic_node the pre-optimisation count equals the AST count (45), so `opt` removes them, by constant folding and merging identical adders. For ethmac, picorv32 and uart, the Yosys frontend already has 1–6 fewer before `opt`. **Yosys has more** on jpeg, because it unrolls procedural `for` loops while the AST counts the body once (documented limitation). |
| ff_bits | 22/32 | 22/32 | **Verified:** 4 `addtree`, 1 `fsm` and picorv32 are flops that Yosys removes as constant or unused. Yosys's pre-optimisation count equals the AST count for addtree and fsm, and is within 4% for picorv32 (1853 vs 1788). **Not fully explained:** dynamic_node, ethmac, jpeg and riscv32i. Their pre-optimisation counts are above the AST counts, consistent with arrays that Yosys turns into registers, but I have not verified this design by design. |

Loop-control expressions (`n = n + 1`) were counted as adders in run 1. They are excluded in
the final run (post hoc). This changed jpeg's AST counts (add/sub 91 → 82; flip-flop bits
5308 → 5084, since loop variables are not registers). It did not change any agreement count.

**What this means for Phase 5:** the two feature families are not interchangeable on real
designs.
- Yosys post-`opt` counts describe the hardware that will actually be built. They should be the
  primary structural features.
- AST features describe the source. They remain the only option when Yosys cannot read a design
  (ibex), and they are cheaper.

## 6. Is `g_cells` a sensible size measure?

`g_cells` is the cell count after Yosys's technology-independent `synth -flatten`. I compared it
with the post-synthesis standard-cell count that ORFS reported in D1 v2 for the same design on
each platform (median over repeats):
- Spearman 0.965 over 134 design × platform points from 32 designs;
- 0.961 (asap7) to 0.987 (sky130hd) within each platform;
- log-log Pearson 0.964.

**Caveat:** 23 of the 32 designs are generated variants that span about three orders of
magnitude in size. Much of this rank correlation is the size spread itself. That is exactly
what a size feature should capture, but it says nothing yet about how well `g_cells` predicts
*within* a size class. Phase 5 tests that with leave-design-out models against a linear
baseline.

## 7. Safety checks added in this phase

- **Staging:**
  - only bare file names with `.v`/`.sv`/`.vh`/`.svh`;
  - 64 files, 1 MiB each, 8 MiB in all;
  - UTF-8 text, no NUL bytes;
  - a fresh 0700 directory per run that holds nothing else.
- **Includes:** `` `include "<bare name>" `` only. A bare name that was not uploaded is allowed,
  because the tools only search the staged directory.
- **File-access and process system tasks** (`$readmem*`, `$fopen`, `$system`, …) are refused,
  in two layers:
  1. a lexical scan with comments removed;
  2. a scan of the **preprocessed token stream** in the AST worker, which sees names built by
     macro token pasting. A test builds `$readmemh("/etc/passwd")` from `` $read``x `` and
     checks that Yosys never runs.
- **Tools:** all three run out of process with a timeout and an address-space limit, an
  allowlisted environment and no shell. Messages are stripped of server paths, and a test checks
  this.
- **Not done:** OS-level sandboxing (container, no network, seccomp) for the upload path. This
  belongs to Phase 10. It is the main remaining risk if untrusted users can submit RTL.

## 8. Limitations

- **Hand-checked set:** 7 small designs. Real designs were checked only for AST ↔ Yosys
  consistency and against generator formulas, not by hand.
- **AST counts:**
  - procedural `for`-loop bodies are counted once, not per iteration;
  - function and task bodies are not counted.
- **Unexplained disagreements** (listed in §5, ~4 designs): Yosys's conversion of arrays to
  registers is the likely cause but is not verified.
- **ibex and other SystemVerilog-heavy designs** have no Yosys features. That needs the
  yosys-slang frontend in the ORFS image (TODO P4-09).
- **FSM count:** `y_fsm` depends on the `fsm_detect` heuristics of Yosys 0.33. It misses FSMs whose
  next-state table Yosys turns into a ROM (the 128-state `gen_fsm`, §2).
- **D3 table:** `data/d3/rtl_features_d1v2.jsonl` is a feature table, not a frozen dataset with
  a manifest. It is frozen together with the Phase 5 data.
