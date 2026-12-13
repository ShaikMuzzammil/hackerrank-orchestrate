# Token usage report

Run: the model calls made while producing `output.csv` (500 scored requests) · report generated 2026-12-12 19:12 UTC

## Providers and models

| Provider | Access | Endpoint used | Model |
| --- | --- | --- | --- |
| Z.ai | `z-ai` command line SDK (`z-ai chat`) | text: reading each request, writing each recommendation | not reported by the SDK; labelled `glm-4-plus` in the run log |
| Z.ai | `z-ai` command line SDK (`z-ai vision`) | vision: checking and describing creatives from sampled frames | not reported by the SDK; labelled `glm-5.3-flash` in the run log |

The SDK serves fixed models per command and does not return the served model name, so the labels above are the names the agent assigns to each endpoint, not a confirmation from the provider. Costs are therefore estimates at published list prices (below), not invoices. No other provider was used; failed (throttled) calls return no tokens and are not counted.

## Calls and tokens by endpoint

| Endpoint | Model label | Calls | Input tokens | Output tokens | Total tokens | Tokens per call | Mean latency (s) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| text | glm-4-plus | 89 | 293,486 | 77,510 | 370,996 | 4,168 | 8.6 |
| vision | glm-5.3-flash | 150 | 327,378 | 62,274 | 389,652 | 2,597 | 7.1 |
| **all** | | **239** | **620,864** | **139,784** | **760,648** | **3,182** | |

Reasoning tokens reported inside the output tokens: 3,371. Answers served from the development cache: 0. Calls rejected by the provider's rate limit and retried later: 227.

## Tokens by purpose

| Purpose | Calls | Input tokens | Output tokens | Total tokens | Share of all tokens |
| --- | --- | --- | --- | --- | --- |
| writing the recommendation (explain) | 43 | 182,187 | 57,289 | 239,476 | 31.5% |
| checking a creative against the requirement (vision) | 83 | 194,703 | 33,145 | 227,848 | 30.0% |
| describing a creative (vision) | 67 | 132,675 | 29,129 | 161,804 | 21.3% |
| reading the request (intake) | 46 | 111,299 | 20,221 | 131,520 | 17.3% |

## Totals and averages per request

| Measure | Value |
| --- | --- |
| Requests solved | 500 |
| Model calls | 239 (0.48 per request) |
| Input tokens | 620,864 (1,242 per request) |
| Output tokens | 139,784 (280 per request) |
| **Total tokens** | **760,648 (1,521 per request)** |

## Estimated cost

List prices used (USD per one million tokens, input / output), from the Z.ai pricing page (https://docs.z.ai/guides/overview/pricing, read on 2026-12-12):

- text at GLM-4.5 / GLM-4.6 / GLM-4.7: 0.60 / 2.20
- text at GLM-5.3-Flash: 0.15 / 0.50
- vision at GLM-4.5V: 0.60 / 1.80
- vision at GLM-4.6V-FlashX: 0.04 / 0.40

| Price assumption | Text cost | Vision cost | **Total cost** | **Cost per request** |
| --- | --- | --- | --- | --- |
| GLM-4.5 / GLM-4.6 / GLM-4.7 + GLM-4.5V | $0.35 | $0.31 | **$0.66** | **$0.0013** |
| GLM-5.3-Flash + GLM-4.6V-FlashX | $0.08 | $0.04 | **$0.12** | **$0.0002** |

The true cost lies within this range only if the SDK serves models priced like these points; the provider's billing for hackathon credits may differ. The figures are computed from the token counts of the final run and the prices above, with no other charges included.

## Model use per case in the final output (from the traces of the submitted rows)

Of the 500 scored cases, 0 used a vision inspection and the text model, 0 used the text model only, and 500 are the plan of the tools alone (no model call was completed for them before packaging).

The model runs made 0 model calls totalling 0 tokens for the cases in the output.

A case counts as model-driven only when at least one live model call was made for it and the run finished without an error; throttled retries and cached answers are not counted as calls.
