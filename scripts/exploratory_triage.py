"""Exploratory check of the rules-first triage (TODO P3-15). NOT pre-registered.

The triage design (siliconai.log_intelligence.triage) was chosen after seeing E5, and this
check runs on the same D2 v1 corpus, so it is descriptive only (docs/experiments.md §9).

For every D2 v1 run that failed, timed out or is a clean success, and for the 12 natural D1
failures, the reference is the D2 clean runs of the *other* design groups (as in E5's S3a).
Reported:
- the verdict of every run the rules call ``unknown``, with its novelty and the threshold;
- verdict counts per (true class, verdict), clean runs included (false alarms);
- per natural failure: label, verdict, novelty, threshold.

Usage: python scripts/exploratory_triage.py --manifest data/d2/d2_v1.manifest.json --scratch <dir>
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from siliconai.log_intelligence.e5 import extract_archives, load_d2, load_natural
from siliconai.log_intelligence.rules import UNKNOWN, keyword_predict
from siliconai.log_intelligence.triage import Triage

# D2 design group of each natural failure's design, where D2 has one (gcd, chi_async_bridge and
# tage_update are not D2 bases, so all 13 clean runs are their reference).
NATURAL_GROUP = {"aes_": "aes", "sai_fsm_": "gen_fsm"}


def natural_group(run_id: str) -> str | None:
    return next((g for p, g in NATURAL_GROUP.items() if run_id.startswith(p)), None)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--scratch", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, default=Path("experiments"))
    args = ap.parse_args()
    man = json.loads(args.manifest.read_text())
    d2 = args.manifest.parent
    root = extract_archives(sorted((d2 / "logs").glob("*.tar.gz")), args.scratch / "d2t")
    runs = load_d2(d2 / man["records"], root)
    clean = [r for r in runs if r.cls == "none" and r.status == "success"]
    nat_root = extract_archives([d2 / "natural" / "natural_logs.tar.gz"], args.scratch / "natt")
    natural = load_natural(d2 / "natural" / "natural_labels.yaml", nat_root)

    cache: dict[str | None, Triage] = {}

    def triage_for(group: str | None) -> Triage:
        if group not in cache:
            cache[group] = Triage([r.lines for r in clean if r.group != group])
        return cache[group]

    counts: Counter = Counter()
    rules_unknown = []
    for r in runs:
        if r.status == "success" and r.cls != "none":
            continue  # masked injections: not failures
        d = triage_for(r.group).diagnose(r.lines)
        truth = "clean" if r.cls == "none" else r.cls
        counts[f"{truth} -> {d.verdict}"] += 1
        if keyword_predict(r.lines)[0] == UNKNOWN:
            rules_unknown.append(
                {
                    "run_id": r.run_id,
                    "group": r.group,
                    "truth": truth,
                    "verdict": d.verdict,
                    "novelty": round(d.novelty, 4),
                    "threshold": round(d.threshold, 4),
                    "evidence": [ln.text[:160] for ln in d.evidence],
                }
            )
    nat = {}
    for rid, (label, lines) in sorted(natural.items()):
        d = triage_for(natural_group(rid)).diagnose(lines)
        nat[rid] = {
            "label": label,
            "verdict": d.verdict,
            "method": d.method,
            "novelty": round(d.novelty, 4),
            "threshold": round(d.threshold, 4),
            "evidence": [ln.text[:160] for ln in d.evidence],
        }
    out = {
        "exploratory": True,
        "dataset_hash": man["content_hash"],
        "verdict_counts": dict(sorted(counts.items())),
        "rules_unknown_runs": rules_unknown,
        "natural": nat,
        "thresholds_by_held_out_group": {
            str(g): round(t.threshold, 4) for g, t in sorted(cache.items(), key=lambda x: str(x[0]))
        },
    }
    path = args.out_dir / f"exploratory_triage_{man['content_hash']}.json"
    path.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: out[k] for k in ("verdict_counts", "natural")}, indent=1))
    for r in rules_unknown:
        print(r["group"], r["truth"], "->", r["verdict"], r["novelty"], "thr", r["threshold"])


if __name__ == "__main__":
    main()
