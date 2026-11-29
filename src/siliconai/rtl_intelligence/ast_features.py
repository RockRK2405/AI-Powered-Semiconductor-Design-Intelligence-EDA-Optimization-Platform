"""AST features from the elaborated design, using pyslang (docs/rtl_features.md §1).

The extraction runs in a separate Python process (:func:`run_isolated`), started through the
hardened :func:`siliconai.eda.runner.run_tool`. That process has a timeout and a memory limit,
and its working directory is the staged input directory. pyslang only parses and elaborates; it
never executes the RTL. Elaboration can still be made expensive (huge generate loops, huge
constants), so the separate process with limits is the safety net. pyslang's own limits
(``maxGenerateSteps`` etc.) are left at their defaults.

Run as a module, this file is the worker:
``python -I -m siliconai.rtl_intelligence.ast_features --out OUT [--top T] SRC...``
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from siliconai.rtl_intelligence.inputs import FORBIDDEN_TASK_RE, strip_comments

AST_FEATURES = (
    "loc",
    "modules_used",
    "instances",
    "hier_depth",
    "in_ports",
    "in_bits",
    "out_ports",
    "out_bits",
    "always_ff",
    "always_comb",
    "cont_assigns",
    "ff_bits",
    "mem_bits",
    "op_addsub",
    "addsub_bits",
    "op_mul",
    "mul_bits",
    "op_divmod",
    "op_shift",
    "op_compare",
    "op_logical",
    "op_bitwise",
    "op_reduction",
    "op_mux",
    "if",
    "case",
)

_MAX_MESSAGES = 50
# Downgraded to warnings: mixing files with and without `timescale is legal for synthesis tools
# (Verilator reports it as the warning TIMESCALEMOD; Yosys ignores timescales).
_DOWNGRADE = ("MissingTimeScale",)


def count_loc(text: str) -> int:
    """Lines that are neither blank nor only comment. Strings are kept (they are code)."""
    return sum(1 for ln in strip_comments(text).splitlines() if ln.strip())


def forbidden_tokens(trees: list[Any]) -> list[str]:
    """System-task names after preprocessing (macro expansion, token pasting) on the list in
    ``inputs.FORBIDDEN_TASK_RE``. Comments are not tokens, so they are not seen."""
    from pyslang import parsing

    found: list[str] = []

    def cb(node: Any) -> None:
        is_sys = isinstance(node, parsing.Token) and node.kind == parsing.TokenKind.SystemIdentifier
        if is_sys and FORBIDDEN_TASK_RE.match(node.valueText) and node.valueText not in found:
            found.append(node.valueText)

    for tree in trees:
        tree.root.visit(cb)
    return found


def _op_groups() -> tuple[dict[Any, str], dict[Any, str]]:
    from pyslang import ast

    b, u = ast.BinaryOperator, ast.UnaryOperator
    binary = {
        b.Add: "op_addsub",
        b.Subtract: "op_addsub",
        b.Multiply: "op_mul",
        b.Divide: "op_divmod",
        b.Mod: "op_divmod",
        b.LogicalShiftLeft: "op_shift",
        b.LogicalShiftRight: "op_shift",
        b.ArithmeticShiftLeft: "op_shift",
        b.ArithmeticShiftRight: "op_shift",
        b.BinaryAnd: "op_bitwise",
        b.BinaryOr: "op_bitwise",
        b.BinaryXor: "op_bitwise",
        b.BinaryXnor: "op_bitwise",
        b.LogicalAnd: "op_logical",
        b.LogicalOr: "op_logical",
        b.LogicalImplication: "op_logical",
        b.LogicalEquivalence: "op_logical",
    }
    for op in (
        b.Equality,
        b.Inequality,
        b.CaseEquality,
        b.CaseInequality,
        b.WildcardEquality,
        b.WildcardInequality,
        b.LessThan,
        b.LessThanEqual,
        b.GreaterThan,
        b.GreaterThanEqual,
    ):
        binary[op] = "op_compare"
    unary = {
        u.BitwiseNot: "op_bitwise",
        u.LogicalNot: "op_logical",
        u.Preincrement: "op_addsub",
        u.Postincrement: "op_addsub",
        u.Predecrement: "op_addsub",
        u.Postdecrement: "op_addsub",
    }
    for op in (u.BitwiseAnd, u.BitwiseOr, u.BitwiseXor, u.BitwiseNand, u.BitwiseNor, u.BitwiseXnor):
        unary[op] = "op_reduction"
    return binary, unary


def _self_width(expr: Any) -> int:
    """Width of an operand before context sizing (implicit conversions removed)."""
    from pyslang import ast

    while isinstance(expr, ast.ConversionExpression) and expr.isImplicit:
        expr = expr.operand
    return int(expr.type.bitWidth)


def _lhs_roots(expr: Any) -> list[Any]:
    """The variables an assignment's left-hand side writes (not its index expressions)."""
    from pyslang import ast

    k = ast.ExpressionKind
    if expr.kind == k.NamedValue:
        return [expr.symbol]
    if expr.kind in (k.ElementSelect, k.RangeSelect, k.MemberAccess):
        return _lhs_roots(expr.value)
    if expr.kind == k.Conversion:
        return _lhs_roots(expr.operand)
    if expr.kind == k.Concatenation:
        return [s for op in expr.operands for s in _lhs_roots(op)]
    return []


def _is_edge_triggered(block: Any) -> bool:
    from pyslang import ast

    kind = block.procedureKind
    if kind == ast.ProceduralBlockKind.AlwaysFF:
        return True
    if kind != ast.ProceduralBlockKind.Always:
        return False
    body = block.body
    if body.kind != ast.StatementKind.Timed:
        return False
    timing = body.timing
    events = timing.events if timing.kind == ast.TimingControlKind.EventList else [timing]
    return any(
        e.kind == ast.TimingControlKind.SignalEvent and e.edge != ast.EdgeKind.None_ for e in events
    )


class _Walker:
    def __init__(self) -> None:
        from pyslang import ast

        self.ast = ast
        self.binary, self.unary = _op_groups()
        self.f: Counter[str] = Counter()
        self.ff_vars: dict[str, int] = {}  # hierarchical path -> width
        self.mem_vars: dict[str, int] = {}
        self.modules: set[str] = set()
        self.max_depth = 1

    # ---- expressions and statements inside one always block or continuous assignment
    def _ops(self, node: Any, edge: bool) -> None:
        ast = self.ast

        def cb(obj: Any) -> Any:
            if isinstance(obj, ast.Expression) and obj.constant is not None:
                return ast.VisitAction.Skip  # folded at elaboration (e.g. 4*i): no hardware
            if isinstance(obj, ast.BinaryExpression):
                group = self.binary.get(obj.op)
                if group:
                    self.f[group] += 1
                    if group == "op_addsub":
                        self.f["addsub_bits"] += int(obj.type.bitWidth)
                    elif group == "op_mul":
                        self.f["mul_bits"] += _self_width(obj.left) * _self_width(obj.right)
            elif isinstance(obj, ast.UnaryExpression):
                group = self.unary.get(obj.op)
                if group:
                    self.f[group] += 1
                    if group == "op_addsub":
                        self.f["addsub_bits"] += int(obj.type.bitWidth)
            elif isinstance(obj, ast.ConditionalExpression):
                self.f["op_mux"] += 1
            elif isinstance(obj, ast.AssignmentExpression):
                if obj.op is not None:  # compound assignment: a += b
                    group = self.binary.get(obj.op)
                    if group:
                        self.f[group] += 1
                        if group == "op_addsub":
                            self.f["addsub_bits"] += int(obj.left.type.bitWidth)
                if edge:
                    for sym in _lhs_roots(obj.left):
                        if not sym.type.isUnpackedArray:
                            self.ff_vars[sym.hierarchicalPath] = int(sym.type.bitWidth)
            elif isinstance(obj, ast.ForLoopStatement):
                # Loop control (n = n + 1, n <= W) makes no hardware; the body is counted once,
                # not once per iteration (a documented limitation, docs/rtl_features.md).
                obj.body.visit(cb)
                return ast.VisitAction.Skip
            elif isinstance(obj, ast.ConditionalStatement):
                self.f["if"] += 1
            elif isinstance(obj, ast.CaseStatement):
                self.f["case"] += 1
            return ast.VisitAction.Advance

        node.visit(cb)

    # ---- one instance body (recursive over sub-instances)
    def body(self, body: Any, depth: int) -> None:
        ast = self.ast
        self.modules.add(body.definition.name)
        self.max_depth = max(self.max_depth, depth)

        def cb(obj: Any) -> Any:
            if obj is body:
                return ast.VisitAction.Advance
            if isinstance(obj, ast.InstanceSymbol):
                if obj.isModule:
                    self.f["instances"] += 1
                    self.body(obj.body, depth + 1)
                return ast.VisitAction.Skip
            if isinstance(obj, ast.GenerateBlockSymbol) and obj.isUninstantiated:
                return ast.VisitAction.Skip
            if isinstance(obj, ast.ProceduralBlockSymbol):
                kind = obj.procedureKind
                if kind in (ast.ProceduralBlockKind.Initial, ast.ProceduralBlockKind.Final):
                    return ast.VisitAction.Skip
                edge = _is_edge_triggered(obj)
                self.f["always_ff" if edge else "always_comb"] += 1
                self._ops(obj.body, edge)
                return ast.VisitAction.Skip
            if isinstance(obj, ast.ContinuousAssignSymbol):
                self.f["cont_assigns"] += 1
                self._ops(obj.assignment, False)
                return ast.VisitAction.Skip
            if isinstance(obj, ast.VariableSymbol) and obj.type.isUnpackedArray:
                self.mem_vars[obj.hierarchicalPath] = int(obj.type.bitstreamWidth)
            return ast.VisitAction.Advance

        body.visit(cb)


def _ports(body: Any) -> dict[str, int]:
    from pyslang import ast

    out = Counter()
    for port in body.portList:
        if not isinstance(port, ast.PortSymbol):
            continue  # interface ports and multi-ports are not counted
        side = "out" if port.direction == ast.ArgumentDirection.Out else "in"
        out[f"{side}_ports"] += 1
        out[f"{side}_bits"] += int(port.type.bitWidth)
    return dict(out)


def extract(sources: list[Path], top: str | None = None, strip: str = "") -> dict[str, Any]:
    """Parse, elaborate and count. Returns ``{"ok", "top", "features", "errors", "warnings"}``.

    ``strip`` is removed from diagnostic messages (the staging directory, so that no server
    path is reported back).
    """
    from pyslang import Bag, DiagnosticEngine, DiagnosticSeverity, Diags, ast, parsing, syntax

    sm = syntax.SyntaxTree.getDefaultSourceManager()
    opts = ast.CompilationOptions()
    if top:
        opts.topModules = {top}
    comp = ast.Compilation(Bag([opts]))
    # The synthesis view, as Yosys sees it: SYNTHESIS is defined (Yosys defines it by default),
    # and all files form one compilation unit, so macros carry over from file to file.
    pp = parsing.PreprocessorOptions()
    pp.predefines = ["SYNTHESIS=1"]
    trees = [syntax.SyntaxTree.fromFiles([str(s) for s in sources], sm, Bag([pp]))]
    result: dict[str, Any] = {"ok": False, "top": None, "features": None, "warnings": []}
    bad = forbidden_tokens(trees)
    result["forbidden"] = bad
    if bad:
        result["errors"] = [
            f"system task {b} is not accepted (found after preprocessing)" for b in bad
        ]
        return result
    for tree in trees:
        comp.addSyntaxTree(tree)

    engine = DiagnosticEngine(sm)
    for name in _DOWNGRADE:
        engine.setSeverity(getattr(Diags, name), DiagnosticSeverity.Warning)
    diags = comp.getAllDiagnostics()

    def is_error(d: Any) -> bool:
        sev = engine.getSeverity(d.code, d.location)
        return sev in (DiagnosticSeverity.Error, DiagnosticSeverity.Fatal)

    def fmt(d: Any) -> str:
        text = DiagnosticEngine.reportAll(sm, [d]).strip().splitlines()[0]
        return text.replace(strip, "") if strip else text

    errors = [fmt(d) for d in diags if is_error(d)][:_MAX_MESSAGES]
    warnings = [fmt(d) for d in diags if not is_error(d)][:_MAX_MESSAGES]
    root = comp.getRoot()
    tops = [inst for inst in root.topInstances if inst.isModule]
    result.update(errors=errors, warnings=warnings, tops=[t.name for t in tops])
    if errors:
        return result
    if len(tops) != 1:
        result["errors"] = [
            f"expected exactly one top module, found {len(tops)}: "
            f"{', '.join(t.name for t in tops) or 'none'} (give the top module name)"
        ]
        return result

    w = _Walker()
    w.body(tops[0].body, 1)
    f = Counter({k: 0 for k in AST_FEATURES})
    f.update(w.f)
    f.update(_ports(tops[0].body))
    f["ff_bits"] = sum(w.ff_vars.values())
    f["mem_bits"] = sum(w.mem_vars.values())
    f["modules_used"] = len(w.modules)
    f["hier_depth"] = w.max_depth
    f["loc"] = sum(count_loc(Path(s).read_text(errors="replace")) for s in sources)
    result.update(ok=True, top=tops[0].name, features={k: int(f[k]) for k in AST_FEATURES})
    return result


def run_isolated(staged, work_dir: Path, timeout_s: float = 120.0, memory_mb: int = 4096):
    """Run :func:`extract` in a separate, limited process. Returns (result dict, ToolResult)."""
    from siliconai.eda.runner import run_tool

    out = Path(work_dir) / "ast.json"
    argv = [sys.executable, "-I", "-m", "siliconai.rtl_intelligence.ast_features"]
    argv += ["--out", str(out)]
    if staged.top:
        argv += ["--top", staged.top]
    argv += ["--", *staged.sources]
    tr = run_tool(
        argv,
        cwd=staged.root,
        log_path=Path(work_dir) / "ast.log",
        timeout_s=timeout_s,
        address_space_limit_mb=memory_mb,
    )
    if tr.ok and out.exists():
        return json.loads(out.read_text()), tr
    why = "timed out" if tr.timed_out else f"exited with code {tr.exit_code}"
    return {"ok": False, "top": None, "features": None, "errors": [f"AST worker {why}"]}, tr


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--top")
    ap.add_argument("sources", nargs="+")
    args = ap.parse_args(argv)
    cwd = str(Path.cwd()) + "/"
    res = extract([Path(s) for s in args.sources], args.top, strip=cwd)
    args.out.write_text(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
