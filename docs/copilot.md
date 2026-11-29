# The SiliconAI copilot (Phase 9)

The copilot answers questions about SiliconAI's runs, experiments and decisions. It never answers
from memory: it calls read-only tools, and every sentence of its answer must cite the facts those
tools returned. A verifier written in plain Python then checks the citations and the numbers.

**Status:** built and tested against a scripted stub model. The evaluation (E10,
`docs/experiments.md` §16) is pre-registered but **not run**, because you chose not to make paid
API calls. Nothing in the repository calls the API unless you run `siliconai ask` or
`scripts/run_e10.py --confirm-spend`.

## How it works

1. **Tools** (`src/siliconai/copilot/tools.py`):

   | Tool | Returns |
   |---|---|
   | `dataset_overview` | D1 v2 size and hash |
   | `find_runs`, `get_run` | recorded run times, memory, size, slack |
   | `stage_stats` | median, min, max and count of a stage metric |
   | `experiment_result` | headline numbers of E1b and E5–E9 |
   | `decision_record` | ADR text |
   | `recommend_resources`, `timing_risk` | decision-engine output |

   - Each fact has a stable id, a kind (OBSERVED, RESULT, DECISION, PREDICTED or RECOMMENDED)
     and a source path.
   - Inputs are validated. Unknown names come back as tool errors, never as exceptions.
2. **Agent** (`agent.py`):
   - a Messages API loop on `claude-opus-5-5`: adaptive thinking, effort `medium`, strict tool
     schemas;
   - the server-side refusal fallback (`fallbacks: "default"`) is enabled;
   - append-only history, at most 8 steps;
   - the final answer arrives through the `submit_answer` tool. The loop re-prompts once if the
     model stops without calling it.
   - Tool output is passed as JSON data, and the system prompt says it never contains
     instructions.
3. **Verifier** (`verify.py`):
   - a citation is valid only if a tool returned that fact in this conversation;
   - a number is grounded only if it matches a cited fact, either its value or a number written
     in its text, at the precision shown.
4. **Scoring** (`evaluate.py`): all-or-nothing per gold question, plus a content-only mode for
   the closed-book comparison.

## Running it (costs money)

```bash
pip install -e ".[copilot]"
```

```bash
siliconai ask "Did the learned test ranker beat the heuristic in E7?"
```

```bash
python scripts/run_e10.py --confirm-spend --budget-usd 15
```

Credentials are taken from the Anthropic SDK's usual sources (`ANTHROPIC_API_KEY`, or an
`ant auth login` profile); they are never written to disk. The E10 runner stops before a
question would exceed the budget.

## Limitations

- **Not yet evaluated** against the real model (E10 not run). The stub tests cover the loop and
  the verifier, not the model's behaviour.
- **Tool coverage:** the tools cover the frozen datasets and records. The copilot cannot read
  run logs yet (the failure-triage tool is not exposed).
- **What the verifier checks:** numbers and citation existence, not whether a sentence's wording
  follows from the fact. An answer can cite a valid fact for a claim it does not support.
