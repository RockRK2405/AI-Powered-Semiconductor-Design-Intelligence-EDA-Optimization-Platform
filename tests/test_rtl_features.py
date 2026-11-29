"""RTL feature extractor against the hand-counted answer key and generator formulas (Phase 4).

The answer key (tests/data/rtl/answer_key.yaml) was committed before the extractor existed.
Generator expectations below are derived from the generator source (siliconai.rtlgen), not
from extractor output.
"""

import shutil
from pathlib import Path

import pytest
import yaml

from siliconai.rtl_intelligence.ast_features import count_loc
from siliconai.rtl_intelligence.extract import analyse_files, analyse_paths
from siliconai.rtl_intelligence.lint import parse_output, verdict
from siliconai.rtlgen.generators import crc32_step_equations, generate

DATA = Path(__file__).parent / "data" / "rtl"
KEY = yaml.safe_load((DATA / "answer_key.yaml").read_text())

try:
    import pyslang  # noqa: F401

    HAVE_PYSLANG = True
except ImportError:
    HAVE_PYSLANG = False

needs_tools = pytest.mark.skipif(
    not (HAVE_PYSLANG and shutil.which("yosys") and shutil.which("verilator")),
    reason="needs pyslang, yosys and verilator",
)


@pytest.fixture(scope="module")
def reports():
    out = {}
    for name, spec in {**KEY["designs"], **KEY["lint_cases"]}.items():
        out[name] = analyse_paths([DATA / f for f in spec["files"]], spec["top"])
    return out


def test_answer_key_has_at_least_five_designs_and_no_unlogged_edits():
    assert len(KEY["designs"]) >= 5
    assert KEY["corrections"] == []  # any change to the key must be logged here


@needs_tools
@pytest.mark.parametrize("name", sorted(KEY["designs"]))
def test_ast_features_match_the_hand_count(reports, name):
    r = reports[name]
    assert r.ast["ok"], r.ast["errors"]
    got = r.ast["features"]
    want = KEY["designs"][name]["ast"]
    assert {k: got[k] for k in want} == want


@needs_tools
@pytest.mark.parametrize("name", sorted(KEY["designs"]))
def test_yosys_features_match_the_hand_count(reports, name):
    r = reports[name]
    assert r.yosys["ok"], r.yosys["errors"]
    got = r.yosys["features"]
    want = KEY["designs"][name]["yosys"]
    assert {k: got[k] for k in want} == want


@needs_tools
@pytest.mark.parametrize("name", sorted(KEY["designs"]))
def test_hand_checked_designs_pass_the_lint_gate_and_synthesize(reports, name):
    r = reports[name]
    errors = [m for m in r.lint["messages"] if m["severity"] == "error"]
    assert len(errors) == KEY["designs"][name]["lint_errors"]
    assert (
        r.ok
        and r.generic["features"]["ff_bits"]
        == r.yosys["features"]["ff_bits"]
        + (
            r.yosys["features"]["mem_bits"]  # generic synthesis maps small memories to flops
        )
    )


@needs_tools
@pytest.mark.parametrize("name", sorted(KEY["lint_cases"]))
def test_lint_gate_cases(reports, name):
    r, spec = reports[name], KEY["lint_cases"][name]
    assert r.lint["verdict"] == spec["verdict"]
    if spec["verdict"] == "fail":
        assert r.ast is None and r.yosys is None  # the gate stops the pipeline
    if "expect_code_prefix" in spec:
        codes = [m["code"] or "" for m in r.lint["messages"]]
        assert any(c.startswith(spec["expect_code_prefix"]) for c in codes)
    for m in r.lint["messages"]:
        assert m["file"] is None or "/" not in m["file"]  # no server paths leak


# ------------------------------------------------------------------ generator families
def _crc_xors(width: int) -> int:
    return sum(max(len(c) + len(d) - 1, 0) for c, d in crc32_step_equations(width))


GEN_CASES = [
    # family, params, expected AST features, expected Yosys features (from generator source)
    ("mult", {"width": 8}, {"ff_bits": 32, "op_mul": 1, "mul_bits": 64}, {"mul": 1, "ff_bits": 32}),
    (
        "addtree",
        {"inputs": 8, "width": 6},
        {"ff_bits": 15 * 9, "op_addsub": 7},
        {"addsub": 7},
    ),
    (
        "mac",
        {"lanes": 3, "width": 6},
        {"ff_bits": 1 + 3 * (12 + 20), "op_mul": 3, "op_addsub": 3, "op_mux": 3},
        {"mul": 3, "addsub": 3},
    ),
    (
        "fifo",
        {"depth": 8, "width": 5},
        {"mem_bits": 40, "ff_bits": 5 + 2 * 4, "op_addsub": 2},
        {"mem_bits": 40, "addsub": 2},
    ),
    ("crc", {"width": 8}, {"ff_bits": 32 + 8 + 1, "op_bitwise": _crc_xors(8)}, {"ff_bits": 41}),
    (
        "alu",
        {"width": 16},
        {"ff_bits": 3 * 16 + 3, "op_addsub": 2, "op_bitwise": 3, "op_shift": 2, "op_compare": 1},
        {"addsub": 2, "ff_bits": 51, "fsm": 0},
    ),
    (
        "fsm",
        {"states": 5, "inputs": 2, "outputs": 3, "seed": 1},
        {"ff_bits": 3 + 2 + 3},
        {"fsm": 1},
    ),
]


@needs_tools
@pytest.mark.parametrize(
    ("family", "params", "ast", "ys"), GEN_CASES, ids=[c[0] for c in GEN_CASES]
)
def test_generator_families_match_their_construction(family, params, ast, ys):
    d = generate(family, params)
    r = analyse_files({f"{d.name}.v": d.verilog.encode()}, d.name, generic=False)
    assert r.ast["ok"] and r.yosys["ok"], (r.ast["errors"], r.yosys["errors"])
    assert {k: r.ast["features"][k] for k in ast} == ast
    assert {k: r.yosys["features"][k] for k in ys} == ys
    if family != "fsm":
        assert r.yosys["features"]["fsm"] == 0  # no false FSMs in non-FSM families
    else:
        assert 1 <= r.yosys["features"]["fsm_states"] <= params["states"]


# ------------------------------------------------------------------ pipeline behaviour
@needs_tools
def test_top_is_inferred_when_unique_and_required_when_ambiguous():
    a = b"module a(input x, output y); assign y = x; endmodule\n"
    b = b"module b(input x, output y); assign y = ~x; endmodule\n"
    r = analyse_files({"a.v": a}, generic=False)
    assert r.top == "a" and r.ok
    r2 = analyse_files({"a.v": a, "b.v": b}, generic=False)
    assert r2.top is None and not r2.ok
    assert "exactly one top" in r2.ast["errors"][0]


@needs_tools
def test_header_include_works_end_to_end():
    files = {
        "w.v": b'`include "defs.vh"\nmodule w(input [`W-1:0] a, output [`W-1:0] y);\n'
        b"assign y = a + 1'b1;\nendmodule\n",
        "defs.vh": b"`define W 6\n",
    }
    r = analyse_files(files, "w", generic=False)
    assert r.ok and r.ast["features"]["in_bits"] == 6 and r.ast["features"]["op_addsub"] == 1


@needs_tools
def test_elaboration_errors_are_reported_without_server_paths():
    bad = b"module m(input a, output b); assign b = undefined_sig; endmodule\n"
    r = analyse_files({"m.v": bad}, "m", generic=False)
    assert not r.ok
    text = " ".join(r.ast["errors"] if r.ast else []) + str(r.lint["messages"])
    assert "sai_rtl_" not in text and "/tmp" not in text


@needs_tools
def test_file_access_task_built_by_token_pasting_stops_before_yosys():
    src = (
        b"`define R(x) $read``x\n"
        b"module m(input clk, output [7:0] q);\n  reg [7:0] mem [0:3];\n"
        b'  initial `R(memh)("/etc/passwd", mem);\n  assign q = mem[0];\nendmodule\n'
    )
    r = analyse_files({"m.v": src}, "m")  # the lexical staging scan cannot see it ...
    assert r.ast["forbidden"] == ["$readmemh"]  # ... the token scan after preprocessing does
    assert r.yosys is None and r.generic is None and not r.ok


@needs_tools
def test_unknown_verilator_metacomment_is_a_warning_and_marks_lint_incomplete():
    src = b"/*verilator -xinit: zeros*/\nmodule m(input a, output b); assign b = a; endmodule\n"
    r = analyse_files({"m.v": src}, "m", generic=False)
    assert r.lint["verdict"] == "warn" and r.lint["complete"] is False
    assert r.lint["messages"][0]["code"] == "SAI_UNKNOWN_METACOMMENT" and r.ok


@needs_tools
def test_mixed_timescales_are_a_warning_not_an_error():
    a = b"`timescale 1ns/1ps\nmodule a(input x, output y); b u(.x(x), .y(y)); endmodule\n"
    b = b"module b(input x, output y); assign y = x; endmodule\n"
    r = analyse_files({"b.v": b, "a.v": a}, "a", generic=False)  # b precedes the `timescale
    assert r.ast["ok"] and any("time scale" in w for w in r.ast["warnings"])


def test_count_loc_ignores_comments_and_blank_lines():
    src = (
        "// c\n\nmodule m; /* a\n b */\n  wire x; // t\n"
        '  string s = "// not a comment";\nendmodule\n'
    )
    assert count_loc(src) == 4


def test_lint_output_parsing_and_verdict():
    out = (
        "%Warning-WIDTHTRUNC: /tmp/sai_rtl_x/in/a.v:7:27: Operator ASSIGNDLY expects 4 bits\n"
        "                    : ... note: In instance 'a'\n"
        "%Error: /tmp/sai_rtl_x/in/b.v:8:3: syntax error, unexpected endmodule\n"
        "%Error: Exiting due to 1 error(s)\n"
    )
    msgs = parse_output(out, strip="/tmp/sai_rtl_x/in/")
    assert [(m.severity, m.code, m.file, m.line) for m in msgs] == [
        ("warning", "WIDTHTRUNC", "a.v", 7),
        ("error", None, "b.v", 8),
    ]
    assert (
        verdict(msgs, 1) == "fail" and verdict(msgs[:1], 0) == "warn" and verdict([], 0) == "pass"
    )


@needs_tools
def test_cli_rtl_prints_a_report_and_refuses_bad_input(capsys):
    import json

    from siliconai.cli import main

    assert main(["rtl", str(DATA / "counter.sv"), "--no-generic"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["top"] == "counter" and out["features"]["ast_ff_bits"] == 8
    assert main(["rtl", str(DATA / "answer_key.yaml")]) == 2
    assert "extension not allowed" in json.loads(capsys.readouterr().out)["refused"]


@needs_tools
def test_generic_depth_grows_with_a_longer_combinational_chain():
    def chain(n: int) -> bytes:
        terms = " ^ ".join(f"(a[{i}] & b[{i}])" for i in range(n))
        return (
            f"module c(input clk, input [{n - 1}:0] a, b, output reg y);\n"
            f"  always @(posedge clk) y <= {terms};\nendmodule\n"
        ).encode()

    def serial(n: int) -> bytes:
        body = "x0" + "".join(f" + x{i}" for i in range(1, n))
        decl = ", ".join(f"input [7:0] x{i}" for i in range(n))
        return (
            f"module c(input clk, {decl}, output reg [7:0] y);\n"
            f"  always @(posedge clk) y <= {body};\nendmodule\n"
        ).encode()

    d = {n: analyse_files({"c.v": serial(n)}, "c").generic["features"]["depth"] for n in (2, 6)}
    assert 0 < d[2] < d[6]
    assert analyse_files({"c.v": chain(2)}, "c").generic["features"]["depth"] > 0


def test_ltp_depth_parser():
    from siliconai.rtl_intelligence.yosys_features import ltp_depth

    assert ltp_depth("x\nLongest topological path in mac_pipe (length=24):\n  0: a") == 24
    assert ltp_depth("no path") == 0
