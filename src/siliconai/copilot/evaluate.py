"""Gold-set scoring for the copilot (docs/experiments.md §16, E10).

A gold question carries:
- ``expect_numbers``: values that must appear in the answer (to the precision the answer shows);
- ``expect_strings``: lowercase substrings that must appear in the answer text;
- ``expect_citations``: fact ids that must be cited;
- or ``expect_abstain: true``: the copilot must abstain.

Answer correctness is all-or-nothing per question. Citation validity and grounding rate come
from :mod:`siliconai.copilot.verify`.
"""

from __future__ import annotations

from dataclasses import dataclass

from siliconai.copilot.verify import _matches, numbers_in

CLAIM_TAGS = {"OBSERVED", "RESULT", "PREDICTED", "RECOMMENDED"}
PRICE_PER_MTOK = {"input": 4.0, "output": 20.0}  # claude-opus-5-5, USD


@dataclass(frozen=True)
class Score:
    correct: bool
    reasons: tuple[str, ...]


def score(question: dict, sentences: list[dict], require_citations: bool = True) -> Score:
    """All-or-nothing correctness. ``require_citations=False`` scores content only (expected
    numbers, phrases, abstention): the comparison with E10's closed-book arm, which cannot cite."""
    text = " ".join(s["text"] for s in sentences)
    cited = {c for s in sentences for c in s.get("citations", [])}
    if question.get("expect_abstain"):
        abstains = any(s["tag"] == "ABSTAIN" for s in sentences)
        claims = [s for s in sentences if s["tag"] in CLAIM_TAGS and numbers_in(s["text"])]
        reasons = []
        if not abstains:
            reasons.append("did not abstain")
        if claims:
            reasons.append("made numeric claims instead of abstaining")
        return Score(not reasons, tuple(reasons))
    reasons = []
    nums = numbers_in(text)
    for v in question.get("expect_numbers", []):
        if not any(_matches(n, d, p, float(v)) for _, n, d, p in nums):
            reasons.append(f"missing number {v}")
    low = text.lower()
    for s in question.get("expect_strings", []):
        if s.lower() not in low:
            reasons.append(f"missing text {s!r}")
    for c in question.get("expect_citations", []) if require_citations else []:
        if c not in cited:
            reasons.append(f"missing citation {c}")
    return Score(not reasons, tuple(reasons))


def cost_usd(usage: list[dict]) -> float:
    tin = sum((u.get("input_tokens") or 0) for u in usage)
    tout = sum((u.get("output_tokens") or 0) for u in usage)
    return tin / 1e6 * PRICE_PER_MTOK["input"] + tout / 1e6 * PRICE_PER_MTOK["output"]
