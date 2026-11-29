"""Check a copilot answer against the facts its tools actually returned (Phase 9).

Per sentence:
- **citation validity:** every cited id must be a fact returned by a tool call in this session;
- **numeric grounding:** every number in the sentence must match the value of a fact it cites,
  or a number written in the text of a fact it cites, allowing for rounding to the precision
  the sentence shows, and for percentages of a fraction;
- **support:** a sentence tagged anything but ABSTAIN needs at least one valid citation.

Metrics for an answer: citation validity (valid / all citations), grounding rate (grounded
sentences / non-abstaining sentences), and the list of unsupported numbers. The verifier is pure
Python; it never asks the model whether it was right.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_NUM_RE = re.compile(r"(?<![\w.])[-−+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?(%?)")
# Numbers that are labels, not claims: experiment and ADR ids, "E7", "H9", "ADR-020", years.
_LABEL_RE = re.compile(
    r"\b(?:E\d+[a-z]?|H\d+[a-z]?|ADR-\d+|P\d+-\d+|D\d+ v\d+|v\d+|\d{4}-\d{2}-\d{2})\b"
)


@dataclass
class SentenceCheck:
    text: str
    tag: str
    citations: list[str]
    invalid_citations: list[str] = field(default_factory=list)
    unsupported_numbers: list[str] = field(default_factory=list)

    @property
    def grounded(self) -> bool:
        if self.tag == "ABSTAIN":
            return not self.unsupported_numbers
        valid = [c for c in self.citations if c not in self.invalid_citations]
        return bool(valid) and not self.unsupported_numbers


@dataclass
class AnswerCheck:
    sentences: list[SentenceCheck]

    @property
    def n_citations(self) -> int:
        return sum(len(s.citations) for s in self.sentences)

    @property
    def citation_validity(self) -> float | None:
        n = self.n_citations
        if n == 0:
            return None
        bad = sum(len(s.invalid_citations) for s in self.sentences)
        return (n - bad) / n

    @property
    def grounding_rate(self) -> float | None:
        claims = [s for s in self.sentences if s.tag != "ABSTAIN"]
        if not claims:
            return None
        return sum(s.grounded for s in claims) / len(claims)

    @property
    def abstained(self) -> bool:
        return bool(self.sentences) and all(s.tag == "ABSTAIN" for s in self.sentences)

    def to_dict(self) -> dict:
        return {
            "citation_validity": self.citation_validity,
            "grounding_rate": self.grounding_rate,
            "abstained": self.abstained,
            "sentences": [
                {
                    "text": s.text,
                    "tag": s.tag,
                    "citations": s.citations,
                    "invalid_citations": s.invalid_citations,
                    "unsupported_numbers": s.unsupported_numbers,
                    "grounded": s.grounded,
                }
                for s in self.sentences
            ],
        }


def numbers_in(text: str) -> list[tuple[str, float, int, bool]]:
    """(raw, value, decimals, is_percent) for every numeric claim in ``text``."""
    cleaned = _LABEL_RE.sub(" ", text)
    out = []
    for m in _NUM_RE.finditer(cleaned):
        raw = m.group(0)
        is_pct = raw.endswith("%")
        body = raw.rstrip("%").replace(",", "").replace("−", "-")
        try:
            value = float(body)
        except ValueError:
            continue
        decimals = len(body.split(".")[1]) if "." in body and "e" not in body.lower() else 0
        out.append((raw, value, decimals, is_pct))
    return out


def _matches(value: float, decimals: int, is_pct: bool, fact_value: float) -> bool:
    candidates = [fact_value]
    if is_pct or abs(fact_value) <= 1.0:
        candidates.append(fact_value * 100.0)
    for c in candidates:
        if round(c, decimals) == round(value, decimals):
            return True
        if abs(value) > 0 and abs(c - value) <= 0.005 * abs(value):
            return True
        # truncation to the shown precision (e.g. 0.9539 written as 0.95)
        scale = 10**decimals
        if int(abs(c) * scale) == int(abs(value) * scale) and (c >= 0) == (value >= 0):
            return True
    return False


def check_answer(sentences: list[dict], facts: dict[str, dict]) -> AnswerCheck:
    """``facts``: every fact returned by a tool in the session, keyed by id."""
    checks = []
    for s in sentences:
        sc = SentenceCheck(s["text"], s["tag"], list(s.get("citations", [])))
        sc.invalid_citations = [c for c in sc.citations if c not in facts]
        cited_values: list[float] = []
        for c in sc.citations:
            if c not in facts:
                continue
            v = facts[c]["value"]
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                cited_values.append(float(v))
            elif isinstance(v, str):  # a number quoted from text, e.g. "95%" in an ADR
                cited_values.extend(n for _, n, _, _ in numbers_in(v))
        for raw, value, decimals, is_pct in numbers_in(sc.text):
            if not any(_matches(value, decimals, is_pct, v) for v in cited_values):
                sc.unsupported_numbers.append(raw)
        checks.append(sc)
    return AnswerCheck(checks)
