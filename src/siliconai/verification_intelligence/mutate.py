"""RTL mutation sites and mutants (Phase 6; research/05 D4).

Mutation sites are found on pyslang's *syntax* tree, so every edit is an exact token edit at a
known offset. No regular expression guesses at the operators. Only code inside ``always`` blocks
and continuous assignments is mutated, so declarations, ranges and parameters are never touched.

Operators (classic mutation-testing operator classes, simplified to one edit each):

- ``aor`` arithmetic operator replacement: ``+``↔``-``, ``*``→``+``
- ``lor`` logical/bitwise operator replacement: ``&``↔``|``, ``^``→``|``, ``&&``↔``||``
- ``ror`` relational operator replacement: ``==``↔``!=``, ``<``↔``<=``, ``>``↔``>=``
- ``sor`` shift operator replacement: ``<<``↔``>>``
- ``uoi`` unary operator deletion: ``!x``→``x``, ``~x``→``x``
- ``cnd`` condition negation: ``if (c)``→``if (!(c))``
- ``lit`` literal change: the last digit of a binary literal flips 0↔1; of a decimal literal,
  d → (d+1) mod 10
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass

_CONTEXTS = {"AlwaysBlock", "AlwaysCombBlock", "AlwaysFFBlock", "AlwaysLatchBlock"}
_CONTEXTS |= {"ContinuousAssign"}
_BINARY = {
    "AddExpression": ("aor", {"+": "-"}),
    "SubtractExpression": ("aor", {"-": "+"}),
    "MultiplyExpression": ("aor", {"*": "+"}),
    "BinaryAndExpression": ("lor", {"&": "|"}),
    "BinaryOrExpression": ("lor", {"|": "&"}),
    "BinaryXorExpression": ("lor", {"^": "|"}),
    "LogicalAndExpression": ("lor", {"&&": "||"}),
    "LogicalOrExpression": ("lor", {"||": "&&"}),
    "EqualityExpression": ("ror", {"==": "!="}),
    "InequalityExpression": ("ror", {"!=": "=="}),
    "LessThanExpression": ("ror", {"<": "<="}),
    "LessThanEqualExpression": ("ror", {"<=": "<"}),
    "GreaterThanExpression": ("ror", {">": ">="}),
    "GreaterThanEqualExpression": ("ror", {">=": ">"}),
    "LogicalShiftLeftExpression": ("sor", {"<<": ">>"}),
    "LogicalShiftRightExpression": ("sor", {">>": "<<"}),
}
_UNARY = {"UnaryLogicalNotExpression": "!", "UnaryBitwiseNotExpression": "~"}


@dataclass(frozen=True)
class Edit:
    offset: int
    length: int
    text: str


@dataclass(frozen=True)
class Site:
    id: str  # f"{file}:{offset}:{op}"
    file: str
    line: int
    op: str  # operator class
    original: str
    replacement: str
    edits: tuple[Edit, ...]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["edits"] = [asdict(e) for e in self.edits]
        return d


def _in_context(node, modules: set[str] | None) -> bool:
    p = node.parent
    inside = False
    while p is not None:
        if p.kind.name in _CONTEXTS:
            inside = True
        if p.kind.name in ("FunctionDeclaration", "TaskDeclaration"):
            return False
        if p.kind.name == "ModuleDeclaration":
            return inside and (modules is None or p.header.name.valueText in modules)
        p = p.parent
    return False


def _line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _literal_site(text: str, node) -> tuple[str, str, Edit] | None:
    if node.kind.name == "IntegerVectorExpression":
        tok = node.value
        base = node.base.rawText.lower().lstrip("'").lstrip("s")
    else:  # IntegerLiteralExpression
        tok = node.literal
        base = "d"
    raw = tok.rawText
    if not raw or raw[-1] in "_xXzZ?" or base not in ("b", "d"):
        return None
    last = raw[-1]
    if base == "b":
        new_last = "1" if last == "0" else "0"
    else:
        if not last.isdigit():
            return None
        new_last = str((int(last) + 1) % 10)
    off = tok.location.offset + len(raw) - 1
    return raw, raw[:-1] + new_last, Edit(off, 1, new_last)


def find_sites(file_name: str, text: str, modules: set[str] | None = None) -> list[Site]:
    """Mutation sites in one source file: inside always blocks and continuous assignments, and,
    when ``modules`` is given, only in those modules (the ones instantiated under the top, so
    that no site sits in dead code)."""
    from pyslang import syntax

    tree = syntax.SyntaxTree.fromText(text)
    sites: list[Site] = []

    def add(node_off: int, op: str, original: str, replacement: str, edits: Sequence[Edit]):
        for e in edits:
            if e.length and not text[e.offset : e.offset + e.length]:
                return
        sid = f"{file_name}:{node_off}:{op}"
        sites.append(
            Site(sid, file_name, _line(text, node_off), op, original, replacement, tuple(edits))
        )

    def cb(node) -> None:
        if not isinstance(node, syntax.SyntaxNode):
            return
        kind = node.kind.name
        if (
            kind not in _BINARY
            and kind not in _UNARY
            and kind
            not in (
                "ConditionalStatement",
                "IntegerVectorExpression",
                "IntegerLiteralExpression",
            )
        ):
            return
        if not _in_context(node, modules):
            return
        if kind in _BINARY:
            op, table = _BINARY[kind]
            tok = node.operatorToken
            raw = tok.rawText
            if raw in table and text[tok.location.offset : tok.location.offset + len(raw)] == raw:
                add(
                    tok.location.offset,
                    op,
                    raw,
                    table[raw],
                    [Edit(tok.location.offset, len(raw), table[raw])],
                )
        elif kind in _UNARY:
            tok = node.operatorToken
            if tok.rawText == _UNARY[kind]:
                add(tok.location.offset, "uoi", tok.rawText, "", [Edit(tok.location.offset, 1, "")])
        elif kind == "ConditionalStatement":
            rng = node.predicate.sourceRange
            start, end = rng.start.offset, rng.end.offset
            pred = text[start:end]
            if pred.strip() and "matches" not in pred:
                add(start, "cnd", pred, f"!({pred})", [Edit(start, 0, "!("), Edit(end, 0, ")")])
        else:
            lit = _literal_site(text, node)
            if lit:
                raw, new, edit = lit
                add(edit.offset, "lit", raw, new, [edit])

    tree.root.visit(cb)
    sites.sort(key=lambda s: (s.file, s.edits[0].offset))
    seen, unique = set(), []
    for s in sites:
        if s.id not in seen:
            seen.add(s.id)
            unique.append(s)
    return unique


def apply(texts: dict[str, str], sites: Sequence[Site]) -> dict[str, str]:
    """Apply one or more non-overlapping sites; returns the mutated copies of the files touched."""
    out = dict(texts)
    by_file: dict[str, list[Edit]] = {}
    for s in sites:
        by_file.setdefault(s.file, []).extend(s.edits)
    for f, edits in by_file.items():
        t = out[f]
        last_end = None
        for e in sorted(edits, key=lambda e: e.offset, reverse=True):
            if last_end is not None and e.offset + e.length > last_end:
                raise ValueError("overlapping mutation edits")
            t = t[: e.offset] + e.text + t[e.offset + e.length :]
            last_end = e.offset
        out[f] = t
    return out


def overlap(a: Site, b: Site) -> bool:
    if a.file != b.file:
        return False
    ra = (min(e.offset for e in a.edits), max(e.offset + e.length for e in a.edits))
    rb = (min(e.offset for e in b.edits), max(e.offset + e.length for e in b.edits))
    return not (ra[1] <= rb[0] or rb[1] <= ra[0])
