# RTL features (Phase 4): definitions

This file defines every RTL feature that SiliconAI extracts. The hand-counted answer key
(`tests/data/rtl/answer_key.yaml`) was written from these definitions **before** the extractor
was run on the toy designs. Any later correction to the key is logged in the key itself, with
the reason.

All counts are over the **elaborated** design: parameters are resolved, generate loops are
unrolled, and every module instance is counted separately. So a module instantiated three times
contributes three times.

## 1. AST features (pyslang, prefix `ast_`)

| Feature | Definition |
|---|---|
| `ast_loc` | Source lines that are not blank and not only a comment, over all files (not elaborated). |
| `ast_modules_used` | Distinct module definitions in the elaborated hierarchy, including the top. |
| `ast_instances` | Module instances below the top (elaborated; every instance-array element counts). |
| `ast_hier_depth` | Instance depth: 1 when the top has no sub-instances. |
| `ast_in_ports` / `ast_in_bits` | Top-level input ports and their total bit width (inouts are counted as inputs). |
| `ast_out_ports` / `ast_out_bits` | Top-level output ports and their total bit width. |
| `ast_always_ff` | Procedural blocks with an edge-triggered event control: `always_ff`, or `always @(posedge/negedge …)`. |
| `ast_always_comb` | `always_comb`, `always_latch`, `always @*` and `always @(<level-sensitive list>)`. |
| `ast_cont_assigns` | Continuous assignments (`assign a = …, b = …;` counts 2). |
| `ast_ff_bits` | Total width of the distinct non-array variables written anywhere inside edge-triggered blocks, per instance. A variable written only through a part-select counts at its full width. |
| `ast_mem_bits` | Total bits of unpacked-array variables (elements × element width), per instance. |
| `ast_op_addsub` / `ast_addsub_bits` | Binary `+` and `-`, and the sum of their context-determined result widths (IEEE 1800 §11.6). |
| `ast_op_mul` / `ast_mul_bits` | Binary `*`, and the sum of the products of the operands' self-determined widths. |
| `ast_op_divmod` | Binary `/` and `%`. |
| `ast_op_shift` | `<<`, `>>`, `<<<`, `>>>`. |
| `ast_op_compare` | `==`, `!=`, `===`, `!==`, `==?`, `!=?`, `<`, `<=`, `>`, `>=` (relational, not the non-blocking assignment). |
| `ast_op_logical` | `&&`, `||`, `->`, `<->` and unary `!`. |
| `ast_op_bitwise` | Binary `&`, `|`, `^`, `~^` and unary `~`. |
| `ast_op_reduction` | Unary `&`, `~&`, `|`, `~|`, `^`, `~^`. |
| `ast_op_mux` | The conditional operator `?:`. |
| `ast_if` | `if` statements; an `else if` is a second `if`. |
| `ast_case` | `case`, `casez`, `casex` statements. |

Operators and statements are counted only inside `always`-family blocks and continuous
assignments (not `initial`/`final`), so parameter and range declarations are not counted.
Expressions that elaboration folds to a constant (for example the index arithmetic `4*i` on a
genvar) are not counted either: they make no hardware. *(This sentence was made explicit after
the first extractor run, which counted `4*i` in `gen_lanes` as multipliers; the answer key
already assumed it. See docs/results_rtl.md.)* `++`/`--` and compound assignments (`+=`, …)
count as the corresponding operator.

Procedural `for` loops: the loop control (`n = n + 1`, `n <= W`) is not counted, and the body is
counted **once**, not once per iteration. Yosys unrolls the loop, so for designs with procedural
loops the AST operator counts are lower than the hardware. *(Loop control was counted in the
first D1 run; it was excluded after the cross-check showed it, docs/results_rtl.md §3.)* The bodies of functions and tasks are not
counted (a known gap; none of the hand-checked designs uses them).

## 2. Yosys features (prefix `y_`)

The script is `read_verilog -sv`, `hierarchy -check -top <top>`, `proc`. The hierarchy features
are read from a JSON netlist written at this point. Then `flatten`, `opt_expr`, `opt_clean`,
`opt -nodffe -nosdff`, `memory -nomap` and `opt_clean` run, and the cell features are read from
a second JSON netlist (coarse-grain `$`-cells). Finally `fsm_detect -ignore-self-reset` and
`fsm -nomap -nodetect` run and the FSM features are read from the `$fsm` cells.

All three tools see the **synthesis view**: `SYNTHESIS` is defined (Yosys does this by default;
pyslang and Verilator are given `-DSYNTHESIS`), delays such as `#1` are ignored (Verilator
`--no-timing`), and pyslang parses all files as one compilation unit, as Yosys and Verilator do.

*Changes after the first run on the answer-key designs (docs/results_rtl.md §2):* `opt` became
`opt -nodffe -nosdff`, as in Yosys's own `synth` script, because `fsm_detect` skips enable and
sync-reset flops; and `fsm_detect` gets `-ignore-self-reset`, because its default heuristic
rejected the 1-0-1 detector, whose transitions return to the reset state.

| Feature | Definition |
|---|---|
| `y_instances` / `y_hier_depth` | As `ast_instances` / `ast_hier_depth`, from the pre-flatten netlist. |
| `y_ff_bits` | Sum of `WIDTH` over flip-flop cells (`$dff`, `$dffe`, `$adff`, `$adffe`, `$sdff`, `$sdffe`, `$sdffce`, `$dffsr`, `$dffsre`, `$aldff`, `$aldffe`). |
| `y_latch_bits` | Sum of `WIDTH` over `$dlatch`, `$adlatch`, `$dlatchsr`. |
| `y_mem_bits` | Sum of `SIZE × WIDTH` over `$mem` / `$mem_v2` cells with at least one write port (RAM). |
| `y_rom_bits` | The same over memories with no write port: ROMs that Yosys infers from `case` tables. *(Split from `y_mem_bits` after the first D1 cross-check, where all 7 memory disagreements were inferred ROMs; docs/results_rtl.md §3.)* |
| `y_addsub` / `y_mul` / `y_divmod` | Counts of `$add`+`$sub`, `$mul`, `$div`+`$mod`+`$divfloor`+`$modfloor`. |
| `y_compare` | Counts of `$eq`, `$ne`, `$eqx`, `$nex`, `$lt`, `$le`, `$gt`, `$ge`. |
| `y_mux` / `y_pmux` / `y_shift` | Counts of `$mux`, `$pmux`, and `$shl`+`$shr`+`$sshl`+`$sshr`+`$shift`+`$shiftx`. |
| `y_cells` | All coarse cells after `opt`. |
| `y_fsm` / `y_fsm_states` | Number of `$fsm` cells after `fsm -nomap`, and the sum of their `STATE_NUM`. |

A second, independent Yosys run does a generic synthesis (`synth -flatten -top <top>`, Yosys's
built-in gate library). From it come `g_cells` (all cells), `g_ff_bits` (single-bit flip-flop
cells) and `g_logic_cells` (`g_cells − g_ff_bits`). These are technology-independent size
measures for Phase 5. They cannot be counted by hand, so the answer key does not contain them.

*Added in Phase 7 (D3 v2):* `g_depth` is the longest topological path, in cells, of the generic
netlist, from `ltp -noff` (flip-flops break paths). It is a technology-independent proxy for
logic depth: unit cells, not real delays. Its test only checks that it is monotone in chain
length; it is not hand-counted.

## 3. Which AST and Yosys features should agree

They measure the same hardware only for some features. The cross-check (`ast_*` vs `y_*`) is
expected to agree on:

- `ff_bits` and `mem_bits`, unless Yosys removes flops whose output is unused or constant;
- `mul`, `addsub` and `divmod` counts, before any resource sharing (the script runs no
  `share` or `alumacc`);
- `instances` and `hier_depth`.

They are **not** expected to agree on `compare` and `mux`. `proc` turns `case` and `if` into
`$eq`, `$mux` and `$pmux` cells, and `opt` folds constant comparisons and turns reset muxes into
`$sdff` flops.

## 4. Lint gate (Verilator)

`verilator --lint-only -Wall -Wno-fatal --no-timing -DSYNTHESIS -I. --top-module <top>`, i.e. the
synthesis view (`#` delays ignored). The verdict is:

- `fail` if there is any `%Error`, or a non-zero exit that no parsed message explains. On `fail`
  nothing else runs.
- `warn` if there are only warnings;
- `pass` otherwise.

Each message is parsed into (severity, code, file, line, message). File paths are reported
relative to the staged input directory, never as absolute server paths.

One exception was added after the D1 smoke run (docs/results_rtl.md §4). Verilator 5.020
makes an unknown `/*verilator …*/` metacomment a hard error that cannot be waived; ORFS's `gcd`
has one. Such comments are directives for other Verilator versions and mean nothing to the
other tools. So they are reported as warnings with the code `SAI_UNKNOWN_METACOMMENT`, and the
result records `complete: false`, because Verilator stops after parsing.

## 5. Input safety (summary; details in `rtl_intelligence/inputs.py`)

- **File names:** bare names with `.v`/`.sv`/`.vh`/`.svh` only.
- **Upload limits:** 64 files, 1 MiB each, 8 MiB in all. Trusted ORFS designs may use larger limits.
- **Encoding:** UTF-8 text, no NUL bytes.
- **Includes:** `` `include "<bare name>" `` only.
- **System tasks:** file-access and process tasks are refused (`$readmem*`, `$fopen`,
  `$system`, …). They are checked twice:
  1. lexically, with comments removed, before anything runs;
  2. on the preprocessed token stream in the AST worker, which also catches names built by
     macro token pasting. Yosys does not run if this second check fails.
- **Tool isolation:** every tool runs through `run_tool`:
  - argument lists, no shell;
  - allowlisted environment;
  - timeout that kills the process group;
  - address-space limit;
  - the working directory is a fresh 0700 directory holding only the staged files.

  pyslang also runs out of process (`python -I -m …ast_features`) under the same limits.
- **Known limitations:**
  - the lexical check may refuse a forbidden name inside a string literal;
  - the tools are not sandboxed at the OS level (no seccomp or container) when called from
    the host. The Phase 10 upload service should run them in a container with no network.
