"""Design-independent regression suite and testbench generator (Phase 6).

A test drives the design's inputs with one stimulus *mode* for a number of cycles and prints all
outputs after every clock edge. Pass/fail is decided by comparing that trace with the trace of the
unmutated design (a golden-output regression, as many real suites work). No reference model is
needed, so any single-clock design can get a suite. Tests differ in what they exercise:

| test | mode | cycles |
|---|---|---|
| smoke | random | 16 |
| rand_s1 / rand_s2 / rand_s3 | random, seeds 1-3 | 200 |
| long | random | 2000 |
| zeros / ones | all data inputs 0 / all 1 | 200 |
| sparse | random with ~1/8 of bits set | 200 |
| onehot | one bit set per input | 200 |
| reset_storm | random, reset re-asserted ~1/8 of cycles (only with a reset) | 200 |
| hold_<input> | random, that input held at 0 (the two widest data inputs) | 200 |

Reset is asserted for the first 2 cycles of every test. Clock and reset are recognised by name.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

CLOCK_RE = re.compile(r"^(clk|clock|clk_i|i_clk|clk_in|wb_clk_i|sys_clk)$", re.I)
RESET_RE = re.compile(r"(^|_)(rst|reset|clr|clear)(_?n|_?b|_ni|_i)?$|^(rst|reset)", re.I)
ACTIVE_LOW_RE = re.compile(r"(_n|_ni|_b|n)$", re.I)
MODES = {"random": 0, "zeros": 1, "ones": 2, "sparse": 3, "onehot": 4, "storm": 5}
MAX_WIDTH = 4096


@dataclass(frozen=True)
class Port:
    name: str
    direction: str  # "in" | "out"
    width: int


@dataclass(frozen=True)
class TestSpec:
    name: str
    mode: str
    seed: int
    cycles: int
    hold: int = -1  # index into data inputs held at 0, or -1

    def plusargs(self) -> list[str]:
        return [
            f"+SEED={self.seed}",
            f"+CYCLES={self.cycles}",
            f"+MODE={MODES[self.mode]}",
            f"+HOLD={self.hold}",
        ]

    def to_dict(self) -> dict:
        return asdict(self)


def _elaborate(sources: list[Path], top: str):
    from pyslang import Bag, DiagnosticEngine, DiagnosticSeverity, Diags, ast, parsing, syntax

    opts = ast.CompilationOptions()
    opts.topModules = {top}
    comp = ast.Compilation(Bag([opts]))
    sm = syntax.SyntaxTree.getDefaultSourceManager()
    pp = parsing.PreprocessorOptions()
    pp.predefines = ["SYNTHESIS=1"]
    comp.addSyntaxTree(syntax.SyntaxTree.fromFiles([str(s) for s in sources], sm, Bag([pp])))
    engine = DiagnosticEngine(sm)
    engine.setSeverity(Diags.MissingTimeScale, DiagnosticSeverity.Warning)
    errs = [
        d
        for d in comp.getAllDiagnostics()
        if engine.getSeverity(d.code, d.location) in (DiagnosticSeverity.Error,)
    ]
    if errs:
        raise ValueError(f"{top}: {len(errs)} elaboration errors")
    (inst,) = [i for i in comp.getRoot().topInstances if i.name == top]
    return comp, inst


def used_modules(sources: list[Path], top: str) -> set[str]:
    """Names of the modules instantiated under (and including) the top."""
    from pyslang import ast

    comp, inst = _elaborate(sources, top)
    names = {inst.body.definition.name}

    def cb(obj):
        if isinstance(obj, ast.InstanceSymbol) and obj.isModule:
            names.add(obj.body.definition.name)
        return ast.VisitAction.Advance

    inst.body.visit(cb)
    return names


def ports_of(sources: list[Path], top: str) -> list[Port]:
    from pyslang import ast

    comp, inst = _elaborate(sources, top)
    out = []
    for p in inst.body.portList:
        if not isinstance(p, ast.PortSymbol):
            raise ValueError(f"{top}: unsupported port kind {p.kind}")
        if p.direction == ast.ArgumentDirection.InOut:
            raise ValueError(f"{top}: inout port {p.name} not supported")
        d = "out" if p.direction == ast.ArgumentDirection.Out else "in"
        out.append(Port(p.name, d, int(p.type.bitWidth)))
    return out


def classify(ports: list[Port]) -> tuple[Port, Port | None, list[Port], list[Port]]:
    ins = [p for p in ports if p.direction == "in"]
    clocks = [p for p in ins if CLOCK_RE.match(p.name)]
    if len(clocks) != 1 or clocks[0].width != 1:
        raise ValueError(f"need exactly one 1-bit clock input, found {[p.name for p in clocks]}")
    resets = [p for p in ins if p not in clocks and p.width == 1 and RESET_RE.search(p.name)]
    reset = resets[0] if resets else None
    data = [p for p in ins if p not in clocks and p is not reset]
    outs = [p for p in ports if p.direction == "out"]
    if not outs or any(p.width > MAX_WIDTH for p in ports):
        raise ValueError("no outputs, or a port wider than supported")
    return clocks[0], reset, data, outs


def suite(ports: list[Port]) -> list[TestSpec]:
    _, reset, data, _ = classify(ports)
    tests = [
        TestSpec("smoke", "random", 11, 16),
        TestSpec("rand_s1", "random", 1, 200),
        TestSpec("rand_s2", "random", 2, 200),
        TestSpec("rand_s3", "random", 3, 200),
        TestSpec("long", "random", 4, 2000),
        TestSpec("zeros", "zeros", 5, 200),
        TestSpec("ones", "ones", 6, 200),
        TestSpec("sparse", "sparse", 7, 200),
        TestSpec("onehot", "onehot", 8, 200),
    ]
    if reset is not None:
        tests.append(TestSpec("reset_storm", "storm", 9, 200))
    widest = sorted(range(len(data)), key=lambda i: (-data[i].width, i))[:2]
    for i in sorted(widest):
        tests.append(TestSpec(f"hold_{data[i].name}", "random", 10 + i, 200, hold=i))
    return tests


def _rand(width: int, kind: str) -> str:
    chunks = (width + 31) // 32
    if kind == "sparse":
        parts = ["($random(seed) & $random(seed) & $random(seed))" for _ in range(chunks)]
    else:
        parts = ["$random(seed)" for _ in range(chunks)]
    return "{" + ", ".join(parts) + "}" if chunks > 1 else parts[0]


def testbench(top: str, ports: list[Port]) -> str:
    clk, reset, data, outs = classify(ports)
    low = reset is not None and bool(ACTIVE_LOW_RE.search(reset.name))
    lines = ["`timescale 1ns/1ps", "module sai_tb;", f"  reg {clk.name} = 0;"]
    for p in data + ([reset] if reset else []):
        rng = f"[{p.width - 1}:0] " if p.width > 1 else ""
        lines.append(f"  reg {rng}{p.name};")
    for p in outs:
        rng = f"[{p.width - 1}:0] " if p.width > 1 else ""
        lines.append(f"  wire {rng}{p.name};")
    conns = ", ".join(f".{p.name}({p.name})" for p in ports)
    lines += [
        f"  {top} dut({conns});",
        "  integer seed, cycles, mode, hold, i, k;",
        f"  always #5 {clk.name} = ~{clk.name};",
        "  task drive;",
        "    begin",
    ]
    for idx, p in enumerate(data):
        ones = f"{{{p.width}{{1'b1}}}}"
        lines += [
            f"      if (hold == {idx} || mode == 1) {p.name} = 0;",
            f"      else if (mode == 2) {p.name} = {ones};",
            f"      else if (mode == 3) {p.name} = {_rand(p.width, 'sparse')};",
            (
                f"      else if (mode == 4) begin {p.name} = 0; k = $random(seed); "
                f"{p.name}[(k < 0 ? -k : k) % {p.width}] = 1'b1; end"
            )
            if p.width > 1
            else f"      else if (mode == 4) {p.name} = 1'b1;",
            f"      else {p.name} = {_rand(p.width, 'random')};",
        ]
    lines += ["    end", "  endtask"]
    if reset is not None:
        on, off = ("1'b0", "1'b1") if low else ("1'b1", "1'b0")
        lines += [
            "  task drive_reset;",
            "    begin",
            f"      if (i < 2) {reset.name} = {on};",
            f"      else if (mode == 5 && ($random(seed) & 7) == 0) {reset.name} = {on};",
            f"      else {reset.name} = {off};",
            "    end",
            "  endtask",
        ]
    fmt = " ".join(["%0d"] + ["%h"] * len(outs))
    args = ", ".join(["i"] + [p.name for p in outs])
    lines += [
        "  initial begin",
        '    if (!$value$plusargs("SEED=%d", seed)) seed = 1;',
        '    if (!$value$plusargs("CYCLES=%d", cycles)) cycles = 16;',
        '    if (!$value$plusargs("MODE=%d", mode)) mode = 0;',
        '    if (!$value$plusargs("HOLD=%d", hold)) hold = -1;',
        "    for (i = 0; i < cycles; i = i + 1) begin",
        f"      @(negedge {clk.name});",
        "      drive;",
    ]
    if reset is not None:
        lines.append("      drive_reset;")
    lines += [
        f"      @(posedge {clk.name}); #1;",
        f'      $display("{fmt}", {args});',
        "    end",
        "`ifdef VERILATOR",
        '    $c("Verilated::threadContextp()->coveragep()->write(\\"cov.dat\\");");',
        "`endif",
        "    $finish;",
        "  end",
        "endmodule",
        "",
    ]
    return "\n".join(lines)
