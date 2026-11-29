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

Operators and statements are counted only inside procedural blocks and continuous assignments,
so parameter and range expressions are not counted. The bodies of functions and tasks are not
counted (a known gap; none of the hand-checked designs uses them).

## 2. Yosys features (prefix `y_`)

The script is `read_verilog -sv`, `hierarchy -check -top <top>`, `proc`. The hierarchy features
are read from a JSON netlist written at this point. Then `flatten`, `opt`, `memory -nomap` and
`opt_clean` run, and the cell features are read from a second JSON netlist (coarse-grain
`$`-cells). Finally `fsm -nomap` runs and the FSM features are read from its `$fsm` cells.

| Feature | Definition |
|---|---|
| `y_instances` / `y_hier_depth` | As `ast_instances` / `ast_hier_depth`, from the pre-flatten netlist. |
| `y_ff_bits` | Sum of `WIDTH` over flip-flop cells (`$dff`, `$dffe`, `$adff`, `$adffe`, `$sdff`, `$sdffe`, `$sdffce`, `$dffsr`, `$dffsre`, `$aldff`, `$aldffe`). |
| `y_latch_bits` | Sum of `WIDTH` over `$dlatch`, `$adlatch`, `$dlatchsr`. |
| `y_mem_bits` | Sum of `SIZE × WIDTH` over `$mem` / `$mem_v2` cells. |
| `y_addsub` / `y_mul` / `y_divmod` | Counts of `$add`+`$sub`, `$mul`, `$div`+`$mod`+`$divfloor`+`$modfloor`. |
| `y_compare` | Counts of `$eq`, `$ne`, `$eqx`, `$nex`, `$lt`, `$le`, `$gt`, `$ge`. |
| `y_mux` / `y_pmux` / `y_shift` | Counts of `$mux`, `$pmux`, and `$shl`+`$shr`+`$sshl`+`$sshr`+`$shift`+`$shiftx`. |
| `y_cells` | All coarse cells after `opt`. |
| `y_fsm` / `y_fsm_states` | Number of `$fsm` cells after `fsm -nomap`, and the sum of their `STATE_NUM`. |

A second, independent Yosys run does a generic synthesis (`synth -flatten -top <top>`, Yosys's
built-in gate library). From it come `g_cells` (all cells), `g_ff_bits` (single-bit flip-flop
cells) and `g_logic_cells` (`g_cells − g_ff_bits`). These are technology-independent size
measures for Phase 5. They cannot be counted by hand, so the answer key does not contain them.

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

`verilator --lint-only -Wall -Wno-fatal --top-module <top>`. The verdict is:

- `fail` if there is any `%Error`;
- `warn` if there are only warnings;
- `pass` otherwise.

Each message is parsed into (severity, code, file, line, message). File paths are reported
relative to the staged input directory, never as absolute server paths.
