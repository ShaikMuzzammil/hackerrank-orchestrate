# Token usage report

Run: recorded model calls embedded in the saved results behind output.csv; final CSV replayed offline from those results with deterministic citation finalization and no new model calls | report generated 2026-12-12 18:51 UTC

Model names below are the labels recorded in the per-case traces. The CLI does not reliably expose the final billed model; list-price figures are estimates only where a label exactly matches a published model name.

## Calls and tokens by endpoint

| Endpoint | Model labels | Calls | Input tokens | Output tokens | Total tokens | Mean latency (s) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| text | glm-4-plus | 11 | 42,501 | 11,420 | 53,921 | 9.7 |
| vision | glm-5.3-flash | 28 | 53,950 | 10,672 | 64,622 | 6.8 |
| **all** | | **39** | **96,451** | **22,092** | **118,543** | |

Reasoning tokens included in output: 695. Cached calls: 0. Rate-limited calls with no tokens: 6.

## Tokens by purpose

| Purpose | Calls | Input tokens | Output tokens | Total tokens | Share |
| --- | ---: | ---: | ---: | ---: | ---: |
| writing the recommendation (explain) | 7 | 32,438 | 9,493 | 41,931 | 35.4% |
| checking a creative against the requirement (vision) | 14 | 28,422 | 4,093 | 32,515 | 27.4% |
| describing a creative (vision) | 14 | 25,528 | 6,579 | 32,107 | 27.1% |
| reading the request (intake) | 4 | 10,063 | 1,927 | 11,990 | 10.1% |

## Per-request totals

| Measure | Value |
| --- | ---: |
| Requests solved | 500 |
| Successful model calls | 39 (0.08 per request) |
| Input tokens | 96,451 (193 per request) |
| Output tokens | 22,092 (44 per request) |
| **Total tokens** | **118,543 (237 per request)** |

## List-price estimates

Z.ai published uncached-token rates (USD per 1M): https://docs.z.ai/guides/overview/pricing (checked 2026-12-12).

| Recorded model label | Calls | Input tokens | Output tokens | Estimate |
| --- | ---: | ---: | ---: | ---: |
| glm-4-plus | 11 | 42,501 | 11,420 | unavailable: no exact price match |
| glm-5.3-flash | 28 | 53,950 | 10,672 | $0.0134 (input $0.15, output $0.5 / 1M) |

Known-label subtotal: $0.0134; full run cost unavailable because there is no exact published price match for glm-4-plus.

Provider billing may differ because of model aliases, cached input, plan credits, or service-specific pricing.
