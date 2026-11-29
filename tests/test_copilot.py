"""Copilot: tools, citation verifier, agent loop (scripted stub model; no network), gold set."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from siliconai.copilot.agent import FALLBACK_BETA, MODEL, ask, request_params
from siliconai.copilot.evaluate import cost_usd, score
from siliconai.copilot.tools import EXPERIMENTS, CopilotData, CopilotTools, ToolInputError
from siliconai.copilot.verify import check_answer, numbers_in

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "data/copilot/gold_questions.json"
pytestmark = pytest.mark.skipif(
    not (ROOT / "data/d1/d1_v2.manifest.json").exists(), reason="needs committed D1 v2"
)


@pytest.fixture(scope="module")
def tools():
    return CopilotTools(CopilotData(ROOT))


# ------------------------------------------------------------------ tools
def test_get_run_returns_cited_facts_and_rejects_unknown_runs(tools):
    rid = tools.data.runs["meta__run_id"].iloc[0]
    out = tools.get_run(rid)
    ids = {f["id"] for f in out["facts"]}
    assert f"run:{rid}:route.wall_s" in ids and f"run:{rid}:finish_setup_wns" in ids
    assert all(f["kind"] == "OBSERVED" and f["source"].startswith("data/d1/") for f in out["facts"])
    with pytest.raises(ToolInputError):
        tools.get_run("no_such_run")
    with pytest.raises(ToolInputError):
        tools.get_run("../../etc/passwd")


def test_every_curated_experiment_fact_resolves(tools):
    for exp in EXPERIMENTS:
        facts = tools.experiment_result(exp)["facts"]
        assert len(facts) == 2 + len(EXPERIMENTS[exp]["facts"])
        assert all(f["value"] is not None for f in facts)


def test_dispatch_validates_arguments(tools):
    with pytest.raises(ToolInputError):
        tools.call("get_run", {"run_id": "x", "extra": 1})
    with pytest.raises(ToolInputError):
        tools.call("rm_rf", {})
    with pytest.raises(ToolInputError):
        tools.call(
            "stage_stats",
            {"stage": "lunch", "metric": "wall_s", "platform": None, "design_group": None},
        )
    with pytest.raises(ToolInputError):
        tools.call("find_runs", {"design_group": None, "platform": None, "limit": 500})
    out = tools.call("timing_risk", {"floorplan_wns": -0.1, "clock_period": 1.0})
    assert out["facts"][0]["value"] == "violation_expected"


# ------------------------------------------------------------------ verifier
def test_numbers_in_ignores_labels_and_reads_percentages():
    nums = [
        (r, v, d, p) for r, v, d, p in numbers_in("E7 and ADR-020: APFD 0.607, kill rate 16.1%")
    ]
    assert [v for _, v, _, _ in nums] == [0.607, 16.1] and nums[1][3] is True


def test_check_answer_flags_invented_citations_and_unsupported_numbers():
    facts = {"a": {"value": 0.60727}, "b": {"value": 0.161}}
    good = check_answer(
        [
            {
                "text": "CH reached APFD 0.607 (kills 16.1%).",
                "tag": "RESULT",
                "citations": ["a", "b"],
            }
        ],
        facts,
    )
    assert good.citation_validity == 1.0 and good.grounding_rate == 1.0
    bad = check_answer(
        [
            {"text": "APFD was 0.75.", "tag": "RESULT", "citations": ["a"]},
            {"text": "It is fast.", "tag": "OBSERVED", "citations": ["zzz"]},
            {"text": "I cannot answer that.", "tag": "ABSTAIN", "citations": []},
        ],
        facts,
    )
    assert bad.citation_validity == 0.5 and bad.grounding_rate == 0.0
    assert bad.sentences[0].unsupported_numbers == ["0.75"] and bad.sentences[
        1
    ].invalid_citations == ["zzz"]
    quoted = check_answer(
        [
            {
                "text": "Requests default to 95% per resource.",
                "tag": "DECISION",
                "citations": ["adr"],
            }
        ],
        {"adr": {"value": "Resource requests default to **95% per resource**."}},
    )
    assert quoted.grounding_rate == 1.0


# ------------------------------------------------------------------ agent loop (stub model)
def _block(**kw):
    return SimpleNamespace(**kw)


class ScriptedClient:
    """Returns pre-written responses in order and records every request."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def create(self, **kwargs):
        self.requests.append(json.loads(json.dumps(kwargs, default=lambda o: o.__dict__)))
        return self.responses.pop(0)


def _resp(content, stop="tool_use"):
    return SimpleNamespace(
        content=content,
        stop_reason=stop,
        usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
    )


def test_request_uses_the_documented_model_settings():
    p = request_params([{"role": "user", "content": "hi"}])
    assert p["model"] == MODEL == "claude-opus-5-5"
    assert p["thinking"] == {"type": "adaptive"} and p["output_config"] == {"effort": "medium"}
    assert p["betas"] == [FALLBACK_BETA] and p["fallbacks"] == "default"
    assert "tool_choice" not in p  # forced tool use is a 400 on this model
    assert all(
        t["strict"] and t["input_schema"]["additionalProperties"] is False for t in p["tools"]
    )
    assert p["tools"][-1]["name"] == "submit_answer"
    closed = request_params([{"role": "user", "content": "hi"}], data_tools=False)
    assert [t["name"] for t in closed["tools"]] == ["submit_answer"]


def test_agent_answers_from_tool_facts_and_verifies(tools):
    client = ScriptedClient(
        [
            _resp(
                [
                    _block(
                        type="tool_use",
                        id="t1",
                        name="experiment_result",
                        input={"experiment": "E7"},
                    )
                ]
            ),
            _resp(
                [
                    _block(
                        type="tool_use",
                        id="t2",
                        name="submit_answer",
                        input={
                            "sentences": [
                                {
                                    "text": "H7 was not supported.",
                                    "tag": "RESULT",
                                    "citations": ["exp:E7:H7"],
                                }
                            ]
                        },
                    )
                ]
            ),
        ]
    )
    r = ask("Did the learned ranker win in E7?", tools, client)
    assert (
        r.stop == "answered" and r.check.citation_validity == 1.0 and r.check.grounding_rate == 1.0
    )
    # append-only: request 2 repeats the first assistant turn, then one tool_result message
    msgs = client.requests[1]["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert (
        msgs[2]["content"][0]["type"] == "tool_result"
        and msgs[2]["content"][0]["tool_use_id"] == "t1"
    )
    assert cost_usd(r.usage) == pytest.approx(2 * (1000 * 4 + 200 * 20) / 1e6)


def test_agent_reprompts_once_errors_go_back_as_results_and_refusals_stop(tools):
    client = ScriptedClient(
        [
            _resp([_block(type="tool_use", id="t1", name="get_run", input={"run_id": "nope"})]),
            _resp([_block(type="text", text="Done.")], stop="end_turn"),
            _resp(
                [
                    _block(
                        type="tool_use",
                        id="t2",
                        name="submit_answer",
                        input={
                            "sentences": [
                                {"text": "No such run.", "tag": "ABSTAIN", "citations": []}
                            ]
                        },
                    )
                ]
            ),
        ]
    )
    r = ask("Route time of run nope?", tools, client)
    assert r.stop == "answered" and r.tool_calls[0]["error"].startswith("no run")
    err = client.requests[1]["messages"][2]["content"][0]
    assert err["is_error"] is True
    assert (
        client.requests[2]["messages"][-1]["content"]
        == "Please call submit_answer with your final answer."
    )
    refused = ask("x", tools, ScriptedClient([_resp([], stop="refusal")]))
    assert refused.stop == "refusal" and refused.sentences == []
    looping = ScriptedClient(
        [
            _resp([_block(type="tool_use", id=f"t{i}", name="dataset_overview", input={})])
            for i in range(3)
        ]
    )
    assert ask("x", tools, looping, max_steps=3).stop == "step_limit"


# ------------------------------------------------------------------ gold set
def _oracle(q: dict, facts: dict) -> list[dict]:
    """A perfect answer: the expected values and words, citing every fact they come from."""
    if q.get("expect_abstain"):
        return [
            {"text": "The recorded data cannot answer this.", "tag": "ABSTAIN", "citations": []}
        ]
    expected = q.get("expect_numbers", [])
    nums = " ".join(str(v) for v in expected)
    words = " ".join(q.get("expect_strings", []))
    sources = [
        fid
        for fid, f in facts.items()
        if isinstance(f["value"], (int, float))
        and not isinstance(f["value"], bool)
        and f["value"] in expected
    ]
    cites = list(dict.fromkeys([*q.get("expect_citations", []), *sources]))
    return [{"text": f"{words} {nums}".strip(), "tag": "RESULT", "citations": cites}]


def test_gold_set_is_answerable_from_the_tools(tools):
    gold = json.loads(GOLD.read_text())["questions"]
    assert len(gold) >= 40 and len({q["id"] for q in gold}) == len(gold)
    # Every expected citation must be a fact some tool returns, and every expected string must
    # appear in that fact (so the question can be answered from tool output alone).
    every_fact = {}
    for fn, args in [("dataset_overview", {})]:
        every_fact.update({f["id"]: f for f in tools.call(fn, args)["facts"]})
    for exp in EXPERIMENTS:
        every_fact.update({f["id"]: f for f in tools.experiment_result(exp)["facts"]})
    for adr in tools.data.adrs:
        every_fact.update({f["id"]: f for f in tools.decision_record(adr)["facts"]})
    for q in gold:
        for c in q.get("expect_citations", []):
            if c.startswith("run:"):
                every_fact.update({f["id"]: f for f in tools.get_run(c.split(":")[1])["facts"]})
            if c.startswith("stats:"):
                _, sm, plat, grp = c.split(":")[:4]
                stage, metric = sm.split(".")
                every_fact.update(
                    {
                        f["id"]: f
                        for f in tools.stage_stats(
                            stage,
                            metric,
                            None if plat == "all" else plat,
                            None if grp == "all" else grp,
                        )["facts"]
                    }
                )
    for q in gold:
        if q["category"] in ("recommendation", "timing"):
            continue  # facts depend on the question's arguments; covered by the agent tests
        for c in q.get("expect_citations", []):
            assert c in every_fact, (q["id"], c)
        if q["category"] == "decision":
            adr_id = q["expect_citations"][0].rsplit(":", 1)[0]  # e.g. adr:ADR-019
            text = (
                every_fact[f"{adr_id}:title"]["value"] + " " + every_fact[f"{adr_id}:text"]["value"]
            ).lower()
            assert all(s.lower() in text for s in q["expect_strings"]), q["id"]
        answer = _oracle(q, every_fact)
        assert score(q, answer).correct, (q["id"], score(q, answer).reasons)
        assert check_answer(answer, every_fact).grounding_rate in (1.0, None), q["id"]


def test_scoring_rejects_wrong_numbers_and_non_abstentions():
    q = {"expect_numbers": [0.607], "expect_citations": ["a"]}
    assert not score(q, [{"text": "APFD 0.75", "tag": "RESULT", "citations": ["a"]}]).correct
    assert score(q, [{"text": "APFD 0.607", "tag": "RESULT", "citations": ["a"]}]).correct
    assert not score(q, [{"text": "APFD 0.607", "tag": "RESULT", "citations": []}]).correct
    assert score(
        q, [{"text": "APFD 0.607", "tag": "RESULT", "citations": []}], require_citations=False
    ).correct
    oos = {"expect_abstain": True}
    assert not score(oos, [{"text": "About 12 mW.", "tag": "PREDICTED", "citations": []}]).correct
    assert score(oos, [{"text": "Not in the data.", "tag": "ABSTAIN", "citations": []}]).correct


def test_cli_ask_with_an_injected_client_prints_a_verified_answer(capsys):
    import argparse

    from siliconai.cli import cmd_ask

    client = ScriptedClient(
        [
            _resp([_block(type="tool_use", id="t1", name="dataset_overview", input={})]),
            _resp(
                [
                    _block(
                        type="tool_use",
                        id="t2",
                        name="submit_answer",
                        input={
                            "sentences": [
                                {
                                    "text": "D1 v2 has 354 runs.",
                                    "tag": "OBSERVED",
                                    "citations": ["d1:n_runs"],
                                }
                            ]
                        },
                    )
                ]
            ),
        ]
    )
    rc = cmd_ask(argparse.Namespace(question="How many runs?"), client=client)
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["check"]["grounding_rate"] == 1.0
