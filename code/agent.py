"""Agent orchestration and trace writing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from llm import LLMClient
from planner import plan_request, validate_plan
from tools import EvidenceStore


class CampaignAgent:
    def __init__(self, repo_root: str | Path, use_llm: bool = False, trace_path: str | Path | None = None):
        self.repo_root = Path(repo_root).resolve()
        self.store = EvidenceStore(self.repo_root)
        self.llm = LLMClient() if use_llm else None
        self.trace_path = Path(trace_path) if trace_path else None
        if self.trace_path:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)

    def run(self, request: dict[str, str]) -> dict[str, Any]:
        plan, bundle = plan_request(request=request, store=self.store, llm=self.llm)
        issues = validate_plan(plan, request, bundle)
        event = {"case_id": request["case_id"], "as_of": request["as_of"], "tools": ["get_brief", "get_scopes", "query_performance", "inspect_creative", "verify_plan"], "candidate_count": len(bundle["candidates"]), "selected": plan["allocations_json"], "issues": issues, "llm_provider": self.llm.provider if self.llm else "offline"}
        if self.trace_path:
            with self.trace_path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
        if issues:
            raise ValueError(f"{request['case_id']} plan verification failed: {'; '.join(issues)}")
        return plan

    def usage(self, request_count: int) -> dict[str, Any]:
        client = self.llm
        if not client:
            return {"provider": "offline", "model": "none", "calls": 0, "input_tokens": 0, "output_tokens": 0, "requests": request_count, "estimated_cost_usd": 0.0}
        in_price = 0.15 / 1_000_000 if client.provider == "openai" else 0.80 / 1_000_000
        out_price = 0.60 / 1_000_000 if client.provider == "openai" else 4.00 / 1_000_000
        cost = client.input_tokens * in_price + client.output_tokens * out_price
        return {"provider": client.provider, "model": client.model, "calls": client.calls, "input_tokens": client.input_tokens, "output_tokens": client.output_tokens, "requests": request_count, "estimated_cost_usd": cost}
