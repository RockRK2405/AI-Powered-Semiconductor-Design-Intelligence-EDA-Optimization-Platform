"""Rules-first diagnosis of a failed ORFS run (TODO P3-10; motivated by E5, docs/results_d2.md §6).

E5 found that the hand-written keyword rules beat every learned classifier on D2 v1. Their
triggering line was a root-cause line in 95% of runs. The learned signal that did work was
template novelty: the share of a run's lines whose template never occurs in successful runs
separates failed from clean runs with AUROC 0.81. So a diagnosis here is:

1. **Rule.** If a keyword rule matches, the verdict is its class and the evidence is the line
   that triggered it.
2. **Otherwise, novelty.** Nothing guesses a class. The run's novelty is compared with the
   novelty of the reference clean runs (each scored leave-one-out against the others):
   - above the largest reference value -> ``unfamiliar``. The evidence is the last 3 lines
     whose template is unseen in the reference runs, skipping the generic failure wrappers
     (make's ``***`` lines and indented Tcl traceback/source lines) and preferring lines that
     mention an error. This evidence rule was chosen after inspecting D2 v1 (the wrappers
     appear in every failure and were all the first version showed), so it is not validated;
     see scripts/exploratory_triage.py;
   - otherwise -> ``unknown`` (no rule matched and the log looks like a successful run).

The threshold (the largest leave-one-out reference novelty) is a simple, documented rule, not a
tuned or validated one. With 12-13 reference runs its false-alarm rate cannot be estimated
precisely. Reference runs should come from design groups other than the run's own, as in E5's
S3a, so the score reflects an unseen design.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from siliconai.log_intelligence.diagnose import _Templates
from siliconai.log_intelligence.logs import Line
from siliconai.log_intelligence.rules import ERROR_RE, UNKNOWN, keyword_predict

UNFAMILIAR = "unfamiliar"
N_EVIDENCE = 3
_WRAPPER_RE = re.compile(r"^\s|^make(\[\d+\])?: \*\*\*")


@dataclass(frozen=True)
class Diagnosis:
    verdict: str  # a failure class, "unfamiliar" or "unknown"
    method: str  # "rule" or "novelty"
    evidence: list[Line]
    novelty: float  # share of non-empty lines whose template is unseen in the reference runs
    threshold: float  # largest leave-one-out novelty among the reference runs
    n_reference: int
    notes: list[str] = field(default_factory=list)


def _novelty(tpl: _Templates, run: Sequence[Line]) -> tuple[float, list[Line]]:
    nonempty = [ln for ln in run if ln.text.strip()]
    unseen = [ln for ln in nonempty if tpl.tid(ln.text) is None]
    return (len(unseen) / len(nonempty) if nonempty else 1.0), unseen


class Triage:
    """Rules first, then novelty against ``reference`` (successful runs' lines)."""

    def __init__(self, reference: Sequence[Sequence[Line]]) -> None:
        if len(reference) < 2:
            raise ValueError("need at least two reference (successful) runs")
        self.n_reference = len(reference)
        self.tpl = _Templates(reference)
        loo = []
        for i, run in enumerate(reference):
            others = [r for j, r in enumerate(reference) if j != i]
            loo.append(_novelty(_Templates(others), run)[0])
        self.reference_novelty = loo
        self.threshold = max(loo)

    def diagnose(self, run: Sequence[Line]) -> Diagnosis:
        nov, unseen = _novelty(self.tpl, run)
        cls, trigger = keyword_predict(list(run))
        common = {"novelty": nov, "threshold": self.threshold, "n_reference": self.n_reference}
        if cls != UNKNOWN and trigger is not None:
            return Diagnosis(cls, "rule", [trigger], **common)
        if nov > self.threshold:
            cands = [ln for ln in unseen if not _WRAPPER_RE.search(ln.text)]
            pool = [ln for ln in cands if ERROR_RE.search(ln.text)] or cands or unseen
            evidence: list[Line] = []
            seen: set[str] = set()
            for ln in reversed(pool):
                t = ln.text.strip()
                if t not in seen:
                    evidence.append(ln)
                    seen.add(t)
                    if len(evidence) == N_EVIDENCE:
                        break
            return Diagnosis(
                UNFAMILIAR,
                "novelty",
                evidence[::-1],
                **common,
                notes=["No rule matched. These are the last lines unlike any successful run."],
            )
        return Diagnosis(
            UNKNOWN,
            "novelty",
            [],
            **common,
            notes=["No rule matched, and the log is no more unusual than a successful run."],
        )
