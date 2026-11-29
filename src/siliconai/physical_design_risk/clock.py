"""Clock period T of every D1 design (docs/experiments.md §14).

- Generated designs: the generator's period (chosen for nangate45, in ns) × ``PERIOD_SCALE``
  for the platform, which is in the platform's SDC time unit (asap7: ps). This is exactly what
  ``rtlgen.orfs_design`` wrote into their SDC.
- ORFS designs: the ``SDC_FILE`` named in the platform's ``config.mk`` (or in the design's
  ``defaults.mk``), read from a copy of the pinned image's ``flow/designs``. The value comes
  from ``set clk_period X`` or else the first ``create_clock -period X``.

Periods are in the SDC's own unit, the same unit as ORFS's WNS/TNS metrics for that platform
(checked in ``table.check_periods`` against ``1/fmax + WNS``).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from siliconai.rtlgen.generators import FAMILIES, generate
from siliconai.rtlgen.orfs_design import PERIOD_SCALE

PLATFORMS = ("asap7", "gf180", "ihp-sg13g2", "nangate45", "sky130hd")
PS_PLATFORMS = {"asap7"}  # SDC/metric time unit is ps; ns elsewhere
_SET_RE = re.compile(r"^\s*set\s+clk_period\s+([0-9.]+)", re.M)
_CREATE_RE = re.compile(r"create_clock\b[^\n]*?-period\s+([0-9.]+)")
_SDC_LINE_RE = re.compile(r"^\s*export\s+SDC_FILE\s*\??=\s*(\S+)", re.M)


def split_design_id(design_id: str) -> tuple[str, str]:
    for p in PLATFORMS:
        if design_id.endswith("_" + p):
            return design_id[: -len(p) - 1], p
    raise ValueError(f"no platform suffix in {design_id!r}")


def generated_period(design: str, platform: str) -> float:
    _, family, *tokens = design.split("_")
    keys = sorted(FAMILIES[family][1])
    params = {k: int(t[1:]) for k, t in zip(keys, tokens, strict=True)}
    g = generate(family, params)
    return round(g.clock_period_ns * PERIOD_SCALE[platform], 6)


def parse_period(sdc_text: str) -> float:
    m = _SET_RE.search(sdc_text) or _CREATE_RE.search(sdc_text)
    if not m:
        raise ValueError("no clock period found in SDC")
    return float(m.group(1))


def orfs_sdc(designs_dir: Path, design: str, platform: str) -> Path:
    """Locate the SDC that the platform's config uses for ``design`` (an ORFS design dir name)."""
    cfg = designs_dir / platform / design / "config.mk"
    text = cfg.read_text()
    m = _SDC_LINE_RE.search(text)
    if not m:
        inc = re.search(r"^\s*include\s+designs/src/([^/\s]+)/defaults\.mk", text, re.M)
        if not inc:
            raise ValueError(f"{cfg}: no SDC_FILE")
        m = _SDC_LINE_RE.search((designs_dir / "src" / inc.group(1) / "defaults.mk").read_text())
        if not m:
            raise ValueError(f"{cfg}: no SDC_FILE in defaults.mk")
    name = Path(m.group(1)).name
    path = designs_dir / platform / design / name
    if not path.exists():
        raise FileNotFoundError(path)
    return path


def period_record(design_id: str, origin: str, designs_dir: Path | None) -> dict:
    design, platform = split_design_id(design_id)
    unit = "ps" if platform in PS_PLATFORMS else "ns"
    if origin == "generated":
        return {"period": generated_period(design, platform), "unit": unit, "source": "generator"}
    if designs_dir is None:
        raise ValueError("ORFS designs need the image's flow/designs directory")
    sdc = orfs_sdc(designs_dir, design, platform)
    text = sdc.read_text()
    return {
        "period": parse_period(text),
        "unit": unit,
        "source": f"{platform}/{design}/{sdc.name}",
        "sdc_sha256": hashlib.sha256(text.encode()).hexdigest()[:16],
    }
