"""The application core shared by the API and the dashboard (Phase 10).

``Service.analyse`` takes uploaded RTL (name → bytes), a top module and a platform, and returns
a report:

1. **Validation and staging** (``rtl_intelligence.inputs``). Untrusted input; nothing in it is
   executed. Refused input raises :class:`RtlInputError`, whose message is safe to show.
2. **Lint gate, AST, Yosys and generic synthesis** (``rtl_intelligence.extract``), each tool
   with a timeout and a memory limit.
3. **Predictions before any flow runs.** All are based on the generic cell count ``g_cells``:
   - memory request and time limit for the post-synthesis stages: B1 on ``g_cells`` with a
     one-sided 95% group-out-of-fold conformal bound (ADR-022's level). E9 tested the two
     halves separately on held-out designs: ``g_cells`` at 90% (CONF_PRE, −0.132 mean
     log-regret vs static) and 95% after synthesis (CONF_95). This exact combination was not
     simulated (TODO P8-05);
   - post-synthesis area: BL (E6, ADR-019), median error about 25% on unseen designs.

   All three abstain for a platform without training runs or a size outside the platform's
   training range (×2 margin). Abstaining memory and time requests fall back to the training
   maximum; area gives no number.
4. **History**: the report is stored in a SQLite database of its own (``SILICONAI_APP_DB``),
   never in the research data. Uploaded file contents are not stored; their digest is.

Models are fitted once, from the committed frozen datasets (D1 v2 × D3 v2).
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from siliconai.decision.engine import PLATFORMS
from siliconai.rtl_intelligence.inputs import DEFAULT_LIMITS, Limits, RtlInputError

log = logging.getLogger(__name__)

PLATFORM_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
ID_RE = re.compile(r"^[0-9a-f]{32}$")
KNOWN_PLATFORMS = PLATFORMS  # the platforms with training runs
NOTES = (
    "Predictions are for a design never seen in training, made before any flow runs, from the "
    "generic cell count of a Yosys synthesis.",
    "Memory and time-limit requests are one-sided 95% upper bounds (ADR-022). E9 tested this "
    "policy on held-out designs at 90% from RTL and at 95% after synthesis, not this exact "
    "combination (docs/results_decision.md).",
    "Area: median error about 25% on unseen designs, larger for memory-heavy designs "
    "(docs/results_ppa.md).",
)


@dataclass(frozen=True)
class AppConfig:
    db_path: Path
    limits: Limits = DEFAULT_LIMITS
    # Host headers the API answers to. Refusing others blocks DNS rebinding: a hostile site
    # whose name resolves to 127.0.0.1 would otherwise count as same-origin.
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")
    # analyses that may run at once; each runs Yosys with up to 8 GiB of address space
    max_concurrent: int = 2

    @classmethod
    def from_env(cls) -> AppConfig:
        home = Path(os.environ.get("SILICONAI_HOME", "./workspace")).expanduser()
        db = Path(os.environ.get("SILICONAI_APP_DB", str(home / "app.sqlite"))).expanduser()
        mb = os.environ.get("SILICONAI_APP_MAX_UPLOAD_MB", "").strip()
        limits = DEFAULT_LIMITS
        if mb:
            total = int(float(mb) * 1024 * 1024)
            if total <= 0:
                raise ValueError("SILICONAI_APP_MAX_UPLOAD_MB must be positive")
            limits = Limits(DEFAULT_LIMITS.files, min(DEFAULT_LIMITS.file_bytes, total), total)
        hosts = os.environ.get("SILICONAI_APP_ALLOWED_HOSTS", "").strip()
        allowed = tuple(h.strip() for h in hosts.split(",") if h.strip()) if hosts else None
        if allowed and "*" in allowed:
            raise ValueError("SILICONAI_APP_ALLOWED_HOSTS must list host names, not '*'")
        conc = int(os.environ.get("SILICONAI_APP_MAX_CONCURRENT", "").strip() or cls.max_concurrent)
        if conc < 1:
            raise ValueError("SILICONAI_APP_MAX_CONCURRENT must be at least 1")
        return cls(db, limits, allowed or cls.allowed_hosts, conc)


class ServiceBusy(Exception):
    """All analysis slots are in use. Safe to show; the client should retry later."""


class History:
    """Analysis history in SQLite. Parameterised queries only."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._conn().close()

    def _conn(self) -> sqlite3.Connection:
        # the schema is (re)created on every connection, so a deleted database file is
        # recreated empty instead of failing every request
        self.path.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(self.path)
        c.execute(
            "CREATE TABLE IF NOT EXISTS analyses (id TEXT PRIMARY KEY, created_at TEXT, "
            "top TEXT, platform TEXT, status TEXT, digest TEXT, report TEXT)"
        )
        return c

    def add(self, report: dict) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO analyses VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    report["id"],
                    report["created_at"],
                    report.get("top"),
                    report["platform"],
                    report["status"],
                    report.get("digest"),
                    json.dumps(report),
                ),
            )

    def get(self, analysis_id: str) -> dict | None:
        if not ID_RE.match(analysis_id):
            return None
        with self._conn() as c:
            row = c.execute("SELECT report FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self, limit: int = 50) -> list[dict]:
        limit = max(1, min(int(limit), 200))
        with self._conn() as c:
            rows = c.execute(
                "SELECT id, created_at, top, platform, status FROM analyses "
                "ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        keys = ("id", "created_at", "top", "platform", "status")
        return [dict(zip(keys, r, strict=True)) for r in rows]


class Models:
    """Fitted once from the committed frozen datasets."""

    def __init__(self, root: Path) -> None:
        from siliconai.decision.engine import ResourceAdvisor
        from siliconai.decision.experiment import build_table
        from siliconai.ppa_prediction.models import LogLinearSize
        from siliconai.ppa_prediction.table import build_units, feature_columns
        from siliconai.runtime_intelligence.models import SYNTH_CELLS

        root = Path(root)
        m1 = json.loads((root / "data/d1/d1_v2.manifest.json").read_text())
        m3 = json.loads((root / "data/d3/d3_v2.manifest.json").read_text())
        d1 = pd.read_parquet(root / "data/d1" / m1["file"])
        lines = (root / "data/d3" / m3["records"]).read_text().splitlines()
        d3 = {json.loads(x)["design"]: json.loads(x) for x in lines if x.strip()}
        table = build_table(d1, d3)
        pre = table[table["g_cells"].notna()].assign(**{SYNTH_CELLS: lambda d: d["g_cells"]})
        self.dataset = f"D1 v2 {m1['content_hash']} x D3 v2 {m3['content_hash']}"
        self.advisor = ResourceAdvisor(
            pre,
            m1["content_hash"],
            alpha=0.05,
            size_label="generic cells",
            dataset_label=self.dataset,
        )
        units, _ = build_units(d1, d3)
        self.area = LogLinearSize().fit(units[feature_columns(units)], units["t_area"])


class Service:
    def __init__(self, config: AppConfig, models: Models | None = None, root: Path = Path(".")):
        self.config = config
        self.history = History(config.db_path)
        self._models = models
        self._root = Path(root)
        self._slots = threading.BoundedSemaphore(config.max_concurrent)

    @property
    def models(self) -> Models:
        if self._models is None:
            self._models = Models(self._root)
        return self._models

    def analyse(self, files: dict[str, bytes], top: str | None, platform: str) -> dict:
        from siliconai.decision.engine import area_estimate
        from siliconai.rtl_intelligence.extract import analyse_files

        if not isinstance(platform, str) or not PLATFORM_RE.match(platform):
            raise RtlInputError("platform must be a short lowercase name, e.g. nangate45")
        if not self._slots.acquire(blocking=False):  # refuse rather than queue without bound
            raise ServiceBusy("the server is busy with other analyses; retry in a minute")
        try:
            rep = analyse_files(files, top, generic=True, limits=self.config.limits)
        finally:
            self._slots.release()
        d = rep.to_dict()
        lint = d["lint"]
        report: dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "platform": platform,
            "top": d["top"],
            "digest": d["digest"],
            "files": d["files"],
            "lint": {
                "verdict": lint["verdict"],
                "errors": sum(m["severity"] == "error" for m in lint["messages"]),
                "warnings": sum(m["severity"] == "warning" for m in lint["messages"]),
                "messages": lint["messages"][:50],
            },
            "features": d["features"],
            "versions": d["versions"],
            "recommendations": [],
            "notes": list(NOTES),
        }
        if not rep.ok:
            report["status"] = "rejected" if lint["verdict"] == "fail" else "incomplete"
            report["problems"] = [
                e for s in ("ast", "yosys", "generic") for e in ((d[s] or {}).get("errors") or [])
            ][:20]
        else:
            report["status"] = "ok"
            g_cells = float(d["features"]["g_cells"])
            advisor = self.models.advisor
            recs = advisor.recommend(platform, g_cells)
            # one support check for all three: an unseen platform or size abstains everywhere
            outside = advisor.support_reason(platform, g_cells)
            recs.append(
                area_estimate(
                    self.models.area,
                    platform,
                    g_cells,
                    self.models.dataset,
                    outside,
                    dataset_label=self.models.dataset,
                )
            )
            report["recommendations"] = [r.to_dict() for r in recs]
        self.history.add(report)
        return report


def render_report_html(report: dict) -> str:
    """A self-contained HTML report. Every value is escaped; nothing is executed."""
    e = html.escape

    def row(k: str, v: Any) -> str:
        return f"<tr><th>{e(str(k))}</th><td>{e(str(v))}</td></tr>"

    def value(r: dict) -> str:
        v = r["value"]
        shown = "" if v is None else (f"{v:.4g}" if isinstance(v, float) else str(v))
        return f"{shown} {r['unit'] or ''}".strip()

    def interval(r: dict) -> str:
        return " – ".join(f"{x:.4g}" for x in r["interval"]) if r.get("interval") else ""

    recs = "".join(
        f"<tr><td>{e(r['topic'])}</td><td>{e(r['status'])}</td><td class=n>{e(value(r))}</td>"
        f"<td class=n>{e(interval(r))}</td><td>{e(r['text'])}</td></tr>"
        for r in report.get("recommendations", [])
    )
    msgs = "".join(
        f"<li>{e(m['severity'])} {e(m.get('code') or '')} {e(m.get('file') or '')}:"
        f"{e(str(m.get('line') or ''))} {e(m['message'])}</li>"
        for m in report["lint"]["messages"][:20]
    )
    feats = "".join(
        row(k, v) for k, v in sorted(report.get("features", {}).items()) if k.startswith("g_")
    )
    notes = "".join(f"<li>{e(n)}</li>" for n in report.get("notes", []))
    problems = "".join(f"<li>{e(p)}</li>" for p in report.get("problems", []))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SiliconAI report</title>
<style>
body {{ font: 15px/1.5 system-ui, sans-serif; margin: 2rem auto; max-width: 60rem; padding: 0 1rem;
  color: #1d2329; background: #fbfbfa; }}
table {{ border-collapse: collapse; margin: .5rem 0 1.5rem; }}
th, td {{ border-bottom: 1px solid #ddd; padding: .3rem .6rem; text-align: left;
  vertical-align: top; }}
.status {{ font-weight: 600; }}
.n {{ white-space: nowrap; }}
@media (prefers-color-scheme: dark) {{ body {{ color: #e6e6e3; background: #17191c; }}
  th, td {{ border-color: #333; }} }}
</style></head><body>
<h1>SiliconAI analysis report</h1>
<table>{row("analysis id", report["id"])}{row("created", report["created_at"])}
{row("top module", report.get("top"))}{row("platform", report["platform"])}
{row("files", ", ".join(report.get("files", [])))}{row("input digest", report.get("digest"))}
<tr><th>status</th><td class="status">{e(report["status"])}</td></tr></table>
<h2>Lint gate</h2>
<p>{e(report["lint"]["verdict"])}: {report["lint"]["errors"]} errors,
{report["lint"]["warnings"]} warnings</p><ul>{msgs}</ul>
{"<h2>Problems</h2><ul>" + problems + "</ul>" if problems else ""}
<h2>Recommendations and predictions</h2>
<table><tr><th>topic</th><th>status</th><th>value</th><th>interval</th><th>detail</th></tr>
{recs}</table>
<h2>Generic synthesis</h2><table>{feats}</table>
<h2>Read this first</h2><ul>{notes}</ul>
</body></html>
"""
