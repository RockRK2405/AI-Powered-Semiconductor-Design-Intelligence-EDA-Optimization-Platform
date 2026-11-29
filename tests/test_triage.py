import pytest

from siliconai.log_intelligence.logs import Line
from siliconai.log_intelligence.rules import UNKNOWN
from siliconai.log_intelligence.triage import UNFAMILIAR, Triage


def run(*texts: str) -> list[Line]:
    return [Line("console", i + 1, t) for i, t in enumerate(texts)]


def clean(i: int) -> list[Line]:
    return run(
        f"[INFO GPL-0002] Iteration {i * 7} overflow {i % 5}",
        f"Design area {100 + i} um^2 {i % 90}% utilization.",
        f"Elapsed time: 0:0{i % 9}.10[h:]min:sec. Peak memory: {500 + i}KB",
    )


@pytest.fixture
def triage() -> Triage:
    return Triage([clean(i) for i in range(5)])


def test_rule_wins_and_its_trigger_line_is_the_evidence(triage):
    r = run(*[ln.text for ln in clean(9)], "[ERROR GRT-0232] Routing congestion too high.")
    d = triage.diagnose(r)
    assert d.verdict == "routing_resources" and d.method == "rule"
    assert [e.text for e in d.evidence] == ["[ERROR GRT-0232] Routing congestion too high."]


def test_no_rule_and_unusual_lines_is_unfamiliar_with_the_unusual_lines(triage):
    odd = ["[ERROR SYN-0001] Elaboration failed.", "Build failed: 1 error, 0 warnings"]
    d = triage.diagnose(run(*[ln.text for ln in clean(9)], *odd))
    assert d.verdict == UNFAMILIAR and d.method == "novelty"
    assert d.novelty > d.threshold
    assert [e.text for e in d.evidence] == odd  # chronological, and only unseen templates


def test_unfamiliar_evidence_skips_make_and_traceback_wrappers(triage):
    tail = [
        "top.v:12:3: error: expected ';'",
        "Build failed: 1 error, 0 warnings",
        "    invoked from within",
        '    (file "/flow/scripts/run_step.tcl" line 26)',
        "make[1]: *** [Makefile:470: do-1_synth] Error 1",
        "make: *** [Makefile:470: x.odb] Error 2",
    ]
    d = triage.diagnose(run(*[ln.text for ln in clean(9)], *tail))
    assert d.verdict == UNFAMILIAR
    assert [e.text for e in d.evidence] == tail[:2]


def test_no_rule_and_ordinary_log_is_unknown(triage):
    d = triage.diagnose(clean(11))
    assert d.verdict == UNKNOWN and d.evidence == [] and d.novelty <= d.threshold


def test_threshold_is_leave_one_out_over_the_reference(triage):
    assert triage.n_reference == 5 and triage.threshold == max(triage.reference_novelty)
    with pytest.raises(ValueError):
        Triage([clean(0)])
