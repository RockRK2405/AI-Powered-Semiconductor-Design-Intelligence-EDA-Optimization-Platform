"""Validation and staging of untrusted RTL input (Phase 4; ARCHITECTURE.md §7).

RTL from a user is untrusted. Before any tool sees it, the files are checked and copied into a
fresh directory that contains nothing else. Then the tools run with that directory as their
working directory.

The checks:
- File names: a bare name (no directory part) matching ``_NAME_RE``, with an allowed
  extension. No duplicates.
- Sizes: at most ``Limits.files`` files, ``Limits.file_bytes`` each, ``Limits.total_bytes`` in
  all. The defaults are the upload limits; trusted internal callers (the D1 feature table) may
  pass larger ones.
- Encoding: UTF-8 text with no NUL bytes.
- ```include``: only ```include "<name>"`` with a bare file name. An absolute path, a
  directory part, a macro or ``<...>`` could make a tool read a file outside the staged
  directory, so they are refused. A bare name that was not uploaded is allowed (it is often
  inside an ```ifdef`` that is never taken): the tools look it up only in the staged directory,
  which contains nothing else, so at worst the tool reports it missing.
- File-access and process system tasks (``$readmemh``, ``$fopen``, ``$system`` …) are refused.
  Yosys evaluates ``$readmem*`` while elaborating, so it would read an arbitrary path.

This scan is lexical (comments removed first, strings kept). It cannot see names built by macro
token pasting (`` $read``x ``), so it is only the first line of defence. The second is in the
AST worker: after preprocessing, every system-task token in every file is checked against the
same list, and Yosys does not run if one is found (see ``ast_features.forbidden_tokens``).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

SOURCE_SUFFIXES = frozenset({".v", ".sv"})
HEADER_SUFFIXES = frozenset({".vh", ".svh"})  # include-only, never compiled on their own
MAX_FILES = 64
MAX_FILE_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024

_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")
TOP_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_INCLUDE_RE = re.compile(r"`include\b(.*)")
_INCLUDE_OK_RE = re.compile(r'^\s*"([A-Za-z0-9_][A-Za-z0-9_.-]{0,99})"')
FORBIDDEN_TASK_RE = re.compile(
    r"\$(readmem|writemem|fopen|fclose|fread|fscanf|fgets|fgetc|fwrite|fdisplay|fstrobe|"
    r"fmonitor|ftell|fseek|rewind|fflush|system|dumpfile|dumpvars|sdf_annotate|value\$plusargs|"
    r"test\$plusargs)",
)
_COMMENT_RE = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', re.S)


@dataclass(frozen=True)
class Limits:
    files: int = MAX_FILES
    file_bytes: int = MAX_FILE_BYTES
    total_bytes: int = MAX_TOTAL_BYTES


DEFAULT_LIMITS = Limits()


def strip_comments(text: str) -> str:
    """Blank out comments, keeping line structure and string literals."""

    def blank(m: re.Match[str]) -> str:
        s = m.group(0)
        return s if s.startswith('"') else re.sub(r"[^\n]", " ", s)

    return _COMMENT_RE.sub(blank, text)


class RtlInputError(ValueError):
    """The input is refused. The message is safe to show to the user."""


@dataclass(frozen=True)
class StagedDesign:
    root: Path
    sources: tuple[str, ...]  # compilation units, in the order given
    headers: tuple[str, ...]
    top: str | None
    digest: str  # sha256 over the sorted (name, content) pairs

    def paths(self) -> list[Path]:
        return [self.root / n for n in self.sources]


def _check_name(name: str) -> str:
    if not _NAME_RE.match(name) or name in {".", ".."}:
        raise RtlInputError(f"file name not allowed: {name!r} (use letters, digits, _ . -)")
    suffix = Path(name).suffix.lower()
    if suffix not in SOURCE_SUFFIXES | HEADER_SUFFIXES:
        allowed = ", ".join(sorted(SOURCE_SUFFIXES | HEADER_SUFFIXES))
        raise RtlInputError(f"{name}: extension not allowed (allowed: {allowed})")
    return name


def check_top(top: str | None) -> str | None:
    if top is not None and not TOP_RE.match(top):
        raise RtlInputError(f"top module name not allowed: {top!r}")
    return top


def _decode(name: str, data: bytes) -> str:
    if b"\0" in data:
        raise RtlInputError(f"{name}: contains NUL bytes (not a text file)")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RtlInputError(f"{name}: not UTF-8 text") from exc


def scan_text(name: str, text: str) -> None:
    """Refuse constructs that could make a tool touch files outside the staged directory."""
    for lineno, line in enumerate(strip_comments(text).splitlines(), 1):
        m = FORBIDDEN_TASK_RE.search(line)
        if m:
            raise RtlInputError(f"{name}:{lineno}: system task ${m.group(1)} is not accepted")
        for inc in _INCLUDE_RE.finditer(line):
            ok = _INCLUDE_OK_RE.match(inc.group(1))
            if not ok:
                raise RtlInputError(
                    f'{name}:{lineno}: only `include "<file>" with a bare file name is accepted'
                )


def stage_files(
    files: Mapping[str, bytes],
    dest: Path,
    top: str | None = None,
    include_only: Collection[str] = (),
    limits: Limits = DEFAULT_LIMITS,
) -> StagedDesign:
    """Validate ``files`` (name -> content, in compilation order) and copy them into ``dest``.

    ``include_only`` names files that are only ever ```include``d (for example ``prim_assert.sv``
    in ibex); ``.vh``/``.svh`` files are include-only anyway. ``dest`` must not exist yet or be
    empty; it is created with mode 0700.
    """
    check_top(top)
    if not files:
        raise RtlInputError("no files given")
    if len(files) > limits.files:
        raise RtlInputError(f"too many files ({len(files)} > {limits.files})")
    names = [_check_name(n) for n in files]
    if len({n.lower() for n in names}) != len(names):
        raise RtlInputError("duplicate file names")
    total = 0
    texts: dict[str, str] = {}
    for name in names:
        data = files[name]
        if len(data) > limits.file_bytes:
            raise RtlInputError(f"{name}: larger than {limits.file_bytes // 1024} KiB")
        total += len(data)
        if total > limits.total_bytes:
            raise RtlInputError(f"input larger than {limits.total_bytes // 1024} KiB in all")
        texts[name] = _decode(name, data)
    for name, text in texts.items():
        scan_text(name, text)
    unknown = set(include_only) - set(names)
    if unknown:
        raise RtlInputError(f"include_only names files that were not given: {sorted(unknown)}")
    sources = tuple(
        n for n in names if Path(n).suffix.lower() in SOURCE_SUFFIXES and n not in include_only
    )
    if not sources:
        raise RtlInputError("no .v or .sv source file given")
    headers = tuple(n for n in names if n not in sources)

    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise RtlInputError("staging directory is not empty")
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    h = hashlib.sha256()
    for name in sorted(names):
        (dest / name).write_bytes(files[name])
        h.update(name.encode() + b"\0" + files[name] + b"\0")
    return StagedDesign(dest, sources, headers, top, h.hexdigest())


def stage_paths(
    paths: Sequence[Path],
    dest: Path,
    top: str | None = None,
    include_only: Collection[str] = (),
    limits: Limits = DEFAULT_LIMITS,
) -> StagedDesign:
    """Like :func:`stage_files` for files on disk; sizes are checked before reading."""
    if len(paths) > limits.files:
        raise RtlInputError(f"too many files ({len(paths)} > {limits.files})")
    files: dict[str, bytes] = {}
    for p in paths:
        p = Path(p)
        if not p.is_file():
            raise RtlInputError(f"not a file: {p.name}")
        if p.stat().st_size > limits.file_bytes:
            raise RtlInputError(f"{p.name}: larger than {limits.file_bytes // 1024} KiB")
        if p.name in files:
            raise RtlInputError("duplicate file names")
        files[p.name] = p.read_bytes()
    return stage_files(files, dest, top, include_only, limits)
