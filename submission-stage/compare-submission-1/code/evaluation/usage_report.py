#!/usr/bin/env python3
"""Token usage and cost report for the run that produced ``output.csv``.

    python3 evaluation/usage_report.py --usage ../traces/usage/*.jsonl --requests 500 --report evaluation/usage_report.md

Reads the JSONL log the agent writes for every model call (model, prompt and
completion tokens, latency, whether the answer came from the cache) and
aggregates it by endpoint and by purpose. Costs are estimates at Z.ai's
published list prices: the ``z-ai`` command line SDK does not report which
model served a call, so the report states the price points it used.
"""
from __future__ import annotations

import argparse
import glob
import json
import time
from collections import defaultdict

# Z.ai list prices on 2026-12-12, USD per one million tokens (input, output):
# https://docs.z.ai/guides/overview/pricing
PRICE_POINTS = {
    "text": {"GLM-4.5 / GLM-4.6 / GLM-4.7": (0.60, 2.20), "GLM-5.3-Flash": (0.15, 0.50)},
    "vision": {"GLM-4.5V": (0.60, 1.80), "GLM-4.6V-FlashX": (0.04, 0.40)},
}
VISION_PURPOSES = ("creative-check", "creative-describe", "vision")


def endpoint_of(record):
    if record.get("endpoint"):
        return record["endpoint"]
    return "vision" if (record.get("tag") or "").split(":")[0] in VISION_PURPOSES else "text"


def purpose_of(record):
    tag = (record.get("tag") or "").split(":")[0]
    return {"intake": "reading the request (intake)", "explain": "writing the recommendation (explain)",
            "creative-check": "checking a creative against the requirement (vision)",
            "creative-describe": "describing a creative (vision)"}.get(tag, tag or "other")


def load(paths):
    records = []
    for pattern in paths:
        for path in glob.glob(pattern):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    try:
                        records.append(json.loads(line))
                    except ValueError:
                        continue
    return records


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--usage", nargs="+", required=True, help="usage JSONL file(s) or glob patterns of the final run")
    ap.add_argument("--requests", type=int, required=True, help="number of requests in the run (for the per-request averages)")
    ap.add_argument("--report", required=True)
    args = ap.parse_args(argv)

    records = load(args.usage)
    calls = [r for r in records if r.get("model") not in (None, "", "none")]
    throttled = [r for r in records if r.get("model") == "none"]
    cached = [r for r in calls if r.get("cached")]

    def tokens(rows):
        prompt = sum((r.get("usage") or {}).get("prompt_tokens", 0) or 0 for r in rows)
        completion = sum((r.get("usage") or {}).get("completion_tokens", 0) or 0 for r in rows)
        reasoning = sum(((r.get("usage") or {}).get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0 for r in rows)
        return prompt, completion, reasoning

    by_endpoint = defaultdict(list)
    for r in calls:
        by_endpoint[endpoint_of(r)].append(r)
    by_purpose = defaultdict(list)
    for r in calls:
        by_purpose[purpose_of(r)].append(r)

    prompt, completion, reasoning = tokens(calls)
    total = prompt + completion
    n = max(1, args.requests)

    def cost(rows, kind, point):
        pin, pout = PRICE_POINTS[kind][point]
        p, c, _ = tokens(rows)
        return (p * pin + c * pout) / 1e6

    lines = ["# Token usage report", "",
             f"Run: the model calls made while producing `output.csv` ({args.requests} scored requests) · "
             f"report generated {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}", "",
             "## Providers and models", "",
             "| Provider | Access | Endpoint used | Model |", "| --- | --- | --- | --- |",
             "| Z.ai | `z-ai` command line SDK (`z-ai chat`) | text: reading each request, writing each recommendation | not reported by the SDK; "
             "labelled `glm-4-plus` in the run log |",
             "| Z.ai | `z-ai` command line SDK (`z-ai vision`) | vision: checking and describing creatives from sampled frames | "
             "not reported by the SDK; labelled `glm-5.3-flash` in the run log |",
             "",
             "The SDK serves fixed models per command and does not return the served model name, so the labels above are the "
             "names the agent assigns to each endpoint, not a confirmation from the provider. Costs are therefore estimates at "
             "published list prices (below), not invoices. No other provider was used; failed (throttled) calls return no tokens "
             "and are not counted.", "",
             "## Calls and tokens by endpoint", "",
             "| Endpoint | Model label | Calls | Input tokens | Output tokens | Total tokens | Tokens per call | Mean latency (s) |",
             "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    labels = defaultdict(set)
    for r in calls:
        labels[endpoint_of(r)].add(r.get("model"))
    for kind in ("text", "vision"):
        rows = by_endpoint.get(kind) or []
        p, c, _ = tokens(rows)
        latency = sum(r.get("latency_s", 0) or 0 for r in rows)
        lines.append(f"| {kind} | {', '.join(sorted(labels[kind]))} | {len(rows)} | {p:,} | {c:,} | {p + c:,} | "
                     f"{(p + c) // len(rows) if rows else 0:,} | {latency / len(rows):.1f} |" if rows else
                     f"| {kind} | - | 0 | 0 | 0 | 0 | 0 | 0 |")
    lines.append(f"| **all** | | **{len(calls)}** | **{prompt:,}** | **{completion:,}** | **{total:,}** | **{total // max(1, len(calls)):,}** | |")
    lines += ["", f"Reasoning tokens reported inside the output tokens: {reasoning:,}. "
              f"Answers served from the development cache: {len(cached)}. "
              f"Calls rejected by the provider's rate limit and retried later: {len(throttled)}.", "",
              "## Tokens by purpose", "", "| Purpose | Calls | Input tokens | Output tokens | Total tokens | Share of all tokens |",
              "| --- | --- | --- | --- | --- | --- |"]
    for purpose, rows in sorted(by_purpose.items(), key=lambda kv: -sum((r.get("usage") or {}).get("total_tokens", 0) or 0 for r in kv[1])):
        p, c, _ = tokens(rows)
        share = (p + c) / total * 100 if total else 0
        lines.append(f"| {purpose} | {len(rows)} | {p:,} | {c:,} | {p + c:,} | {share:.1f}% |")
    lines += ["", "## Totals and averages per request", "",
              "| Measure | Value |", "| --- | --- |",
              f"| Requests solved | {args.requests} |",
              f"| Model calls | {len(calls)} ({len(calls) / n:.2f} per request) |",
              f"| Input tokens | {prompt:,} ({prompt / n:,.0f} per request) |",
              f"| Output tokens | {completion:,} ({completion / n:,.0f} per request) |",
              f"| **Total tokens** | **{total:,} ({total / n:,.0f} per request)** |", "",
              "## Estimated cost", "",
              "List prices used (USD per one million tokens, input / output), from the Z.ai pricing page "
              "(https://docs.z.ai/guides/overview/pricing, read on 2026-12-12):", ""]
    for kind, points in PRICE_POINTS.items():
        for point, (pin, pout) in points.items():
            lines.append(f"- {kind} at {point}: {pin:.2f} / {pout:.2f}")
    lines += ["", "| Price assumption | Text cost | Vision cost | **Total cost** | **Cost per request** |", "| --- | --- | --- | --- | --- |"]
    combos = [("GLM-4.5 / GLM-4.6 / GLM-4.7 + GLM-4.5V", "GLM-4.5 / GLM-4.6 / GLM-4.7", "GLM-4.5V"),
              ("GLM-5.3-Flash + GLM-4.6V-FlashX", "GLM-5.3-Flash", "GLM-4.6V-FlashX")]
    for label, text_point, vision_point in combos:
        text_cost = cost(by_endpoint.get("text") or [], "text", text_point)
        vision_cost = cost(by_endpoint.get("vision") or [], "vision", vision_point)
        lines.append(f"| {label} | ${text_cost:,.2f} | ${vision_cost:,.2f} | **${text_cost + vision_cost:,.2f}** | "
                     f"**${(text_cost + vision_cost) / n:.4f}** |")
    lines += ["", "The true cost lies within this range only if the SDK serves models priced like these points; the provider's "
              "billing for hackathon credits may differ. The figures are computed from the token counts of the final run and the "
              "prices above, with no other charges included.", ""]
    with open(args.report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"usage report written to {args.report}: {len(calls)} calls, {total:,} tokens")


if __name__ == "__main__":
    main()
