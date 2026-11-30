"""Check an analysis report from the API (used by CI's deployment smoke test and the demo).

Usage: python3 scripts/check_analysis.py analysis.json [--summary-only]

Standard library only, so it runs outside the package's environment. It requires:
- status "ok" and a lint verdict that is not "fail";
- memory and time requests that are RECOMMENDED, with an interval whose upper end is the value;
- a PREDICTED, positive area estimate.

It prints a one-line summary and exits non-zero otherwise. ``--summary-only`` only prints.
"""

from __future__ import annotations

import json
import sys


def check(rep: dict) -> list[str]:
    problems = []
    if rep.get("status") != "ok":
        problems.append(f"status {rep.get('status')!r}")
    if rep.get("lint", {}).get("verdict") == "fail":
        problems.append("lint failed")
    recs = {r["topic"]: r for r in rep.get("recommendations", [])}
    for topic in ("memory_request", "time_limit"):
        r = recs.get(topic)
        if not r or r["status"] != "RECOMMENDED":
            problems.append(f"{topic}: {r and r['status']}")
        elif not (r["interval"] and 0 < r["interval"][0] <= r["interval"][1] == r["value"]):
            problems.append(f"{topic}: bad interval {r['interval']} for value {r['value']}")
    area = recs.get("area_estimate")
    if not area or area["status"] != "PREDICTED" or not area["value"] or area["value"] <= 0:
        problems.append(f"area_estimate: {area}")
    return problems


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as f:
        rep = json.load(f)
    problems = check(rep)
    recs = {r["topic"]: r for r in rep.get("recommendations", [])}
    print(
        f"{rep.get('top')} on {rep.get('platform')}: status {rep.get('status')}; "
        + "; ".join(
            f"{t} {r['status']}"
            + (f" {r['value']:.4g} {r['unit'] or ''}".rstrip() if r["value"] is not None else "")
            for t, r in recs.items()
        )
    )
    if problems and "--summary-only" not in sys.argv[2:]:
        sys.exit("analysis check failed: " + "; ".join(problems))


if __name__ == "__main__":
    main()
