"""Optional provider-neutral LLM refinement.

The core plan is generated offline and verified in Python. If the participant
sets OPENAI_API_KEY or ANTHROPIC_API_KEY and passes ``--llm``, this module asks a
model only for evidence-grounded prose and test ideas. It never delegates budget,
eligibility, cutoff, or metric calculations to a model.
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any


SYSTEM = """You are an evidence-grounded campaign analyst. Return JSON only with keys
creative_recommendations (array), comparisons (array), rationale (string). Use only
sources in the supplied evidence. Do not invent IDs, metrics, timestamps, or spend.
Do not change allocations or decision metrics. Pending results must remain pending and
must never justify current funding. Keep the rationale under 100 words."""


class LLMClient:
    def __init__(self) -> None:
        self.provider = "openai" if os.getenv("OPENAI_API_KEY") else "anthropic" if os.getenv("ANTHROPIC_API_KEY") else "offline"
        self.model = os.getenv("MODEL", "gpt-4o-mini" if self.provider == "openai" else "claude-3-5-haiku-latest")
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    @property
    def available(self) -> bool:
        return self.provider != "offline"

    def _post(self, url: str, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(response.read().decode("utf-8"))

    def refine(self, evidence: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any] | None:
        if not self.available:
            return None
        prompt = json.dumps({"evidence": evidence, "baseline": baseline}, ensure_ascii=False, separators=(",", ":"))
        try:
            if self.provider == "openai":
                payload = {"model": self.model, "temperature": 0, "response_format": {"type": "json_object"}, "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
                result = self._post("https://api.openai.com/v1/chat/completions", {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}", "Content-Type": "application/json"}, payload)
                text = result["choices"][0]["message"]["content"]
            else:
                payload = {"model": self.model, "max_tokens": 900, "temperature": 0, "system": SYSTEM, "messages": [{"role": "user", "content": prompt}]}
                result = self._post("https://api.anthropic.com/v1/messages", {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "Content-Type": "application/json"}, payload)
                text = result["content"][0]["text"]
            usage = result.get("usage", {})
            self.calls += 1
            self.input_tokens += int(usage.get("prompt_tokens", usage.get("input_tokens", 0)) or 0)
            self.output_tokens += int(usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0)
            value = json.loads(text)
            return value if isinstance(value, dict) else None
        except Exception:
            return None
