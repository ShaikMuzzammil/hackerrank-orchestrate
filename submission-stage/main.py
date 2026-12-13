"""Generate the required output.csv from the supplied marketing requests."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from agent import CampaignAgent


HEADER = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json", "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]


def compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def write_usage(code_root: Path, usage: dict[str, object]) -> None:
    requests = int(usage["requests"] or 0)
    total_tokens = int(usage["input_tokens"]) + int(usage["output_tokens"])
    average = total_tokens / requests if requests else 0
    cost = float(usage["estimated_cost_usd"])
    per_request = cost / requests if requests else 0
    report = f"""# Token usage and cost report

Run requests: {requests}
Provider: {usage['provider']}
Model: {usage['model']}
Model calls: {usage['calls']}
Input tokens: {usage['input_tokens']}
Output tokens: {usage['output_tokens']}
Total tokens: {total_tokens}
Average tokens per request: {average:.2f}
Estimated total cost (USD): {cost:.6f}
Estimated cost per request (USD): {per_request:.6f}

Offline runs use no model calls and cost $0. API estimates use the provider's documented list-price assumptions in `agent.py`; verify the selected model's current pricing before submission.
"""
    target = code_root / "evaluation" / "usage_report.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(report, encoding="utf-8", newline="\n")


def generate(repo_root: Path, sample: bool = False, limit: int | None = None, output: Path | None = None, use_llm: bool = False) -> tuple[Path, int]:
    code_root = repo_root / "code"
    trace = code_root / "traces" / ("sample_agent_traces.jsonl" if sample else "scored_agent_traces.jsonl")
    if trace.exists():
        trace.unlink()
    agent = CampaignAgent(repo_root, use_llm=use_llm, trace_path=trace)
    requests = agent.store.load_requests(sample=sample, limit=limit)
    target = output or (repo_root / "output.csv")
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
        writer.writeheader()
        for index, request in enumerate(requests, start=1):
            plan = agent.run(request)
            writer.writerow({
                "case_id": plan["case_id"],
                "allocations_json": compact(plan["allocations_json"]),
                "unallocated_budget_usd": plan["unallocated_budget_usd"],
                "decision_metrics_json": compact(plan["decision_metrics_json"]),
                "creative_recommendations_json": compact(plan["creative_recommendations_json"]),
                "comparisons_json": compact(plan["comparisons_json"]),
                "evidence_refs_json": compact(plan["evidence_refs_json"]),
                "rationale": plan["rationale"],
            })
            if index == 1 or index % 50 == 0 or index == len(requests):
                print(f"generated {index}/{len(requests)}: {request['case_id']}")
    write_usage(code_root, agent.usage(len(requests)))
    return target, len(requests)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true", help="Use the 37-row sample input")
    parser.add_argument("--limit", type=int, help="Process only the first N requests")
    parser.add_argument("--workers", type=int, default=1, help="Accepted for compatibility; deterministic writer is sequential")
    parser.add_argument("--llm", action="store_true", help="Use an environment-keyed LLM for prose/test refinement")
    parser.add_argument("--output", type=Path, help="Output CSV path")
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parent.parent
    target, count = generate(repo_root, sample=args.sample, limit=args.limit, output=args.output, use_llm=args.llm)
    print(f"wrote {count} rows to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
