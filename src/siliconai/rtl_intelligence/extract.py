"""One entry point for RTL intelligence: lint gate, then AST and Yosys features.

Order:
1. **Lint gate** (Verilator). On ``fail`` nothing else runs: the report says why.
2. **AST** (pyslang, separate limited process). This also finds the top module when none was
   given; more than one candidate is an error that asks for ``--top``.
3. **Yosys structural** features, then (optional) **generic synthesis** features.

Each stage records ``ok``, its features or its errors, and its wall time. Tool versions are
recorded once per report. Nothing here raises for a bad design; :class:`RtlInputError` is raised
only for input that fails validation, before any tool runs.
"""

from __future__ import annotations

import tempfile
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from siliconai.rtl_intelligence import ast_features, lint, yosys_features
from siliconai.rtl_intelligence.inputs import (
    DEFAULT_LIMITS,
    Limits,
    StagedDesign,
    stage_files,
    stage_paths,
)


@dataclass
class RtlReport:
    digest: str
    files: list[str]
    top: str | None
    lint: dict[str, Any]
    ast: dict[str, Any] | None = None
    yosys: dict[str, Any] | None = None
    generic: dict[str, Any] | None = None
    versions: dict[str, str | None] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        stages = [self.ast, self.yosys] + ([self.generic] if self.generic is not None else [])
        return self.lint["verdict"] != "fail" and all(s is not None and s["ok"] for s in stages)

    def features(self) -> dict[str, int]:
        """Flat feature dict with ``ast_``, ``y_`` and ``g_`` prefixes (only stages that ran)."""
        out: dict[str, int] = {}
        for prefix, stage in (("ast_", self.ast), ("y_", self.yosys), ("g_", self.generic)):
            if stage and stage.get("features"):
                out.update({prefix + k: v for k, v in stage["features"].items()})
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "digest": self.digest,
            "files": self.files,
            "top": self.top,
            "ok": self.ok,
            "lint": self.lint,
            "ast": self.ast,
            "yosys": self.yosys,
            "generic": self.generic,
            "versions": self.versions,
            "features": self.features(),
        }


def analyse_staged(staged: StagedDesign, work: Path, generic: bool = True) -> RtlReport:
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    versions = {"yosys": yosys_features.version(), "verilator": lint.version()}
    try:
        import pyslang

        versions["pyslang"] = getattr(pyslang, "__version__", None)
    except ImportError:
        versions["pyslang"] = None
    files = [*staged.sources, *staged.headers]
    lint_res = lint.lint(staged, work, staged.top)
    report = RtlReport(staged.digest, files, staged.top, lint_res, versions=versions)
    if lint_res["verdict"] == "fail":
        return report

    ast_res, _ = ast_features.run_isolated(staged, work)
    report.ast = ast_res
    if ast_res.get("forbidden"):
        return report  # a file-access system task survived preprocessing: Yosys must not run
    top = staged.top or ast_res.get("top")
    report.top = top
    if not top:
        return report
    report.yosys = yosys_features.structural(staged, top, work)
    if generic and report.yosys["ok"]:
        report.generic = yosys_features.generic(staged, top, work)
    return report


def analyse_paths(
    paths: list[Path],
    top: str | None = None,
    generic: bool = True,
    include_only: Collection[str] = (),
    limits: Limits = DEFAULT_LIMITS,
) -> RtlReport:
    with tempfile.TemporaryDirectory(prefix="sai_rtl_") as tmp:
        staged = stage_paths(paths, Path(tmp) / "in", top, include_only, limits)
        return analyse_staged(staged, Path(tmp) / "work", generic)


def analyse_files(
    files: Mapping[str, bytes],
    top: str | None = None,
    generic: bool = True,
    include_only: Collection[str] = (),
    limits: Limits = DEFAULT_LIMITS,
) -> RtlReport:
    with tempfile.TemporaryDirectory(prefix="sai_rtl_") as tmp:
        staged = stage_files(files, Path(tmp) / "in", top, include_only, limits)
        return analyse_staged(staged, Path(tmp) / "work", generic)
