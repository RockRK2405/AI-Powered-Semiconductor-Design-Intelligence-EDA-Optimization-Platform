"""E10: the copilot on the gold question set (docs/experiments.md §16). COSTS MONEY.

Each question is asked twice:
- **copilot:** the tool-using agent;
- **closed_book:** the same model and prompt, with only the submit_answer tool, so the model
  answers from memory.

Every answer is scored against the gold key and checked by the citation verifier.

The script refuses to run unless ``--confirm-spend`` is given. It stops before a question would
push the estimated spend past ``--budget-usd``, using the running average cost per question.
Credentials come from the Anthropic SDK's usual sources (``ANTHROPIC_API_KEY``, ``ant auth``,
...); they are never written anywhere.

Usage: python scripts/run_e10.py --confirm-spend --budget-usd 15 [--limit N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

from siliconai.copilot.agent import AnthropicMessages, ask
from siliconai.copilot.evaluate import cost_usd, score
from siliconai.copilot.tools import CopilotData, CopilotTools

GOLD = Path("data/copilot/gold_questions.json")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--confirm-spend", action="store_true", help="required: this calls a paid API")
    ap.add_argument("--budget-usd", type=float, required=True)
    ap.add_argument("--limit", type=int, default=None, help="first N questions only (dev runs)")
    ap.add_argument("--out-dir", type=Path, default=Path("experiments"))
    args = ap.parse_args()
    if not args.confirm_spend:
        sys.exit("refusing to run: E10 calls a paid API; pass --confirm-spend and --budget-usd")
    gold = json.loads(GOLD.read_text())["questions"][: args.limit]
    client = AnthropicMessages()
    tools = CopilotTools(CopilotData(Path(".")))
    arms = {"copilot": True, "closed_book": False}  # closed book: only submit_answer is offered
    rows, spent, t0 = [], 0.0, time.monotonic()
    for i, q in enumerate(gold):
        per_q = spent / i if i else 0.0
        if spent + per_q > args.budget_usd:
            print(f"stopping before {q['id']}: spent ${spent:.2f}, budget ${args.budget_usd:.2f}")
            break
        row = {"id": q["id"], "category": q["category"]}
        for arm, data_tools in arms.items():
            r = ask(q["question"], tools, client, data_tools=data_tools)
            s = score(q, r.sentences)
            content = score(q, r.sentences, require_citations=False)
            c = cost_usd(r.usage)
            spent += c
            row[arm] = {
                "correct": s.correct,
                "content_correct": content.correct,
                "reasons": list(s.reasons),
                "stop": r.stop,
                "citation_validity": r.check.citation_validity if r.check else None,
                "grounding_rate": r.check.grounding_rate if r.check else None,
                "cost_usd": round(c, 4),
                "answer": r.to_dict(),
            }
        rows.append(row)
        ok, cb = row["copilot"]["correct"], row["closed_book"]["correct"]
        print(f"{q['id']} copilot={ok} closed_book={cb} spent=${spent:.2f}")
    sha = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    rec = {
        "experiment": "E10",
        "protocol": "docs/experiments.md §16",
        "git_sha": sha,
        "gold_sha256": hashlib.sha256(GOLD.read_bytes()).hexdigest()[:16],
        "n_questions": len(rows),
        "spent_usd": round(spent, 2),
        "elapsed_s": round(time.monotonic() - t0, 1),
        "rows": rows,
    }
    out = args.out_dir / f"e10_{rec['gold_sha256']}.json"
    out.write_text(json.dumps(rec, indent=1, default=str) + "\n")
    print("wrote", out)


if __name__ == "__main__":
    main()
