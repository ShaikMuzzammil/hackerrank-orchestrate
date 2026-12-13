#!/usr/bin/env python3
"""Summarize model calls recorded by a run.

    python3 evaluation/usage_report.py --usage "traces/usage/*.jsonl" --requests 500 \
        --report evaluation/usage_report.md

An exact list-price estimate is shown only when the recorded model label matches a
published Z.ai model name. Provider-side aliases and plan credits are not invoices.
"""
from __future__ import annotations

import argparse
import glob
import json
import time
from collections import defaultdict

# USD per 1M uncached input / output tokens. Source checked 2026-12-12:
# https://docs.z.ai/guides/overview/pricing
MODEL_PRICES = {
    "glm-5.4": (1.40, 4.40), "glm-5.3": (1.40, 4.40), "glm-5.3-flash": (0.15, 0.50),
    "glm-5.3-flashx": (0.37, 1.25), "glm-5.2": (1.40, 4.40), "glm-5.1": (1.40, 4.40),
    "glm-5": (1.00, 3.20), "glm-4.7": (0.60, 2.20), "glm-4.6": (0.60, 2.20),
    "glm-4.5": (0.60, 2.20), "glm-4.6v": (0.30, 0.90), "glm-4.6v-flashx": (0.04, 0.40),
    "glm-4.5v": (0.60, 1.80),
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


def tokens(rows):
    prompt = sum((r.get("usage") or {}).get("prompt_tokens", 0) or 0 for r in rows)
    completion = sum((r.get("usage") or {}).get("completion_tokens", 0) or 0 for r in rows)
    reasoning = sum(((r.get("usage") or {}).get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0 for r in rows)
    return prompt, completion, reasoning


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--usage", nargs="+", required=True, help="usage JSONL file(s) or glob patterns from the run")
    ap.add_argument("--requests", type=int, required=True, help="number of scored requests")
    ap.add_argument("--report", required=True)
    ap.add_argument("--run-note", default=None,
                    help="describe how the recorded calls relate to the output (for example, an offline replay)")
    args = ap.parse_args(argv)

    records = load(args.usage)
    calls = [r for r in records if r.get("model") not in (None, "", "none")]
    throttled = [r for r in records if r.get("model") == "none"]
    cached = [r for r in calls if r.get("cached")]
    by_endpoint, by_purpose, by_model = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in calls:
        by_endpoint[endpoint_of(row)].append(row)
        by_purpose[purpose_of(row)].append(row)
        by_model[str(row.get("model") or "unknown")].append(row)
    prompt, completion, reasoning = tokens(calls)
    total = prompt + completion
    per_request = max(1, args.requests)

    run_note = args.run_note or f"recorded model calls associated with `output.csv` ({args.requests} scored requests)"
    lines = ["# Token usage report", "",
             f"Run: {run_note} | "
             f"report generated {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}", "",
             "Model names below are the labels recorded in the per-case traces. The CLI does not reliably expose the final billed model; "
             "list-price figures are estimates only where a label exactly matches a published model name.", "",
             "## Calls and tokens by endpoint", "",
             "| Endpoint | Model labels | Calls | Input tokens | Output tokens | Total tokens | Mean latency (s) |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for endpoint in ("text", "vision"):
        rows = by_endpoint.get(endpoint) or []
        p, c, _ = tokens(rows)
        models = ", ".join(sorted({str(r.get("model") or "unknown") for r in rows})) or "-"
        latency = sum(r.get("latency_s", 0) or 0 for r in rows)
        lines.append(f"| {endpoint} | {models} | {len(rows)} | {p:,} | {c:,} | {p + c:,} | {latency / len(rows):.1f} |" if rows else
                     f"| {endpoint} | - | 0 | 0 | 0 | 0 | 0 |")
    lines += [f"| **all** | | **{len(calls)}** | **{prompt:,}** | **{completion:,}** | **{total:,}** | |", "",
              f"Reasoning tokens included in output: {reasoning:,}. Cached calls: {len(cached)}. "
              f"Rate-limited calls with no tokens: {len(throttled)}.", "",
              "## Tokens by purpose", "", "| Purpose | Calls | Input tokens | Output tokens | Total tokens | Share |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for purpose, rows in sorted(by_purpose.items(), key=lambda item: -sum((x.get("usage") or {}).get("total_tokens", 0) or 0 for x in item[1])):
        p, c, _ = tokens(rows)
        lines.append(f"| {purpose} | {len(rows)} | {p:,} | {c:,} | {p + c:,} | {(p + c) / total * 100 if total else 0:.1f}% |")
    lines += ["", "## Per-request totals", "", "| Measure | Value |", "| --- | ---: |",
              f"| Requests solved | {args.requests} |", f"| Successful model calls | {len(calls)} ({len(calls) / per_request:.2f} per request) |",
              f"| Input tokens | {prompt:,} ({prompt / per_request:,.0f} per request) |",
              f"| Output tokens | {completion:,} ({completion / per_request:,.0f} per request) |",
              f"| **Total tokens** | **{total:,} ({total / per_request:,.0f} per request)** |", "",
              "## List-price estimates", "", "Z.ai published uncached-token rates (USD per 1M): "
              "https://docs.z.ai/guides/overview/pricing (checked 2026-12-12).", "",
              "| Recorded model label | Calls | Input tokens | Output tokens | Estimate |", "| --- | ---: | ---: | ---: | ---: |"]
    known_cost = 0.0
    unknown_models = []
    for model, rows in sorted(by_model.items()):
        p, c, _ = tokens(rows)
        rates = MODEL_PRICES.get(model.lower())
        if rates is None:
            unknown_models.append(model)
            estimate = "unavailable: no exact price match"
        else:
            amount = (p * rates[0] + c * rates[1]) / 1_000_000
            known_cost += amount
            estimate = f"${amount:.4f} (input ${rates[0]:g}, output ${rates[1]:g} / 1M)"
        lines.append(f"| {model} | {len(rows)} | {p:,} | {c:,} | {estimate} |")
    if unknown_models:
        lines.append(f"\nKnown-label subtotal: ${known_cost:.4f} (${known_cost / per_request:.8f} per request across {args.requests} requests). "
                     "Full run cost and all-model per-request cost are unavailable because there is no exact published price match for "
                     + ", ".join(unknown_models) + ".")
    else:
        lines.append(f"\nEstimated list-price total: ${known_cost:.4f} (${known_cost / per_request:.8f} per request).")
    lines += ["", "Provider billing may differ because of model aliases, cached input, plan credits, or service-specific pricing.", ""]
    with open(args.report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"usage report written to {args.report}: {len(calls)} successful calls, {total:,} tokens")


if __name__ == "__main__":
    main()
