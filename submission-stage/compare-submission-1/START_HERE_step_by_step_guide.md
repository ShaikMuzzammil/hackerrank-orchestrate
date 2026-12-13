# HackerRank Orchestrate (December 26) - step-by-step guide

<!-- STATUS START -->
## Status of the submission files (written 2026-12-12 19:12 UTC)

| Item | State |
| --- | --- |
| Tests in `code/tests` | 43 passed |
| Agreement with the 37 worked examples (tools-only plan) | 37/37 on allocations and unallocated budget, 37/37 on metric values and statuses |
| Scored cases with a vision inspection and model text | 0 of 500 |
| Scored cases with model text only | 0 of 500 |
| Scored cases solved by the tools alone | 500 of 500 |
| Model calls and tokens of the final run | 0 calls, 0 tokens |
| Evaluator (deterministic checks, no model judge) | PASS 500, WARN 0, FAIL 0 |

The provider limits how fast the model may be called, so the model-driven run stops where it stopped: the cases above the line have model-written answers, the rest carry the plan and text of the tools alone. The run can be continued and the files rebuilt with the commands in the last section of this guide. Nothing was submitted to HackerRank by the agent.

<!-- STATUS END -->

Built for you in this session. Everything below is in this folder, ready to upload.

## 1. What you are submitting (3 files)

| File in this folder | Upload on HackerRank as | What it is |
| --- | --- | --- |
| `code.zip` | Code ZIP file | The agent (source code, prompts, README, tests), the evaluator, both evaluation reports, and the agent's traces |
| `output.csv` | Predictions CSV | One plan for each of the 500 scored requests, in the exact required format |
| `chat_transcript.zip` | AI chat transcript and agent traces ZIP | `log.txt` (session summary) and `agent-trace.zip` (one trace per scored case) |

All three were checked after packaging: `code.zip` opens and contains `evaluation/evaluation.md` and `evaluation/usage_report.md`; `chat_transcript.zip` has `log.txt` and `agent-trace.zip` at its root; `output.csv` has the exact header and 500 rows, every `_json` cell is a JSON array, UTF-8 with line feeds. Each file is far below the 50 MB upload limit.

## 2. How to submit (about 10 minutes)

1. Open the challenge link from your email and sign in to HackerRank Community.
2. Choose **Submit in the browser**.
3. Upload `code.zip`, then `output.csv`, then `chat_transcript.zip` (each must be under 50 MB).
4. Review the three files on the page, then click **Final Submit**. Files cannot be changed after this.
5. Start the **AI interview** right away: it is 30 minutes, voice based, and your **camera must stay on**. It closes on **13 December 2026 at 1:30 PM UTC** (7:00 PM IST), and you must submit before it closes.

Deadline for submitting: **13 December 2026, 12:30 UTC** (6:00 PM IST). Nothing was submitted by the agent: the upload and the final click are yours.

## 3. What was built

The agent solves one marketing request in five steps:

1. **Gather** - reads the client's scopes, deliveries, outcome reports, secondary reports, ad limits and video segments, and resolves every number at the request's cutoff date. Signed final reports replace earlier snapshots; funnel counts and dashboard exports are never counted as the result; reports not yet published are "pending"; only the latest ad limit effective by the cutoff applies.
2. **Interpret** - a language model reads the question and lists every rule it contains (quoted booking blocks, shared caps, per-ad values, creative requirements, a priced test). A deterministic reader (`agent/reader.py`) extracts the same rules from the literal request text and the signed notes; the two readings are merged and the literal request wins. Code checks that each number and id really appears in the request or its signed notes; anything else is dropped.
3. **Inspect** - when approval depends on what viewers saw, a vision model checks the actual creative (an image, the approved top crop, or frames sampled from the part of the video that played). One call returns the verdict, the frames that decided it and a short description of what the creative shows.
4. **Plan** - code computes the allocations: eligible placements only, with a confirmed result and a secondary metric inside the client's limit, ranked by cost per outcome (or net value), inside the budget and every cap. Indivisible blocks, fixed booking options, shared caps and audits are handled as the request states them. Unsupported spend is left unallocated.
5. **Explain** - the model writes the rationale, comparison findings, creative recommendations and the proposed test; a validator checks each citation, id and number against the evidence and asks for one repair (also when the request asks for a test and none is proposed). Code then completes the citations a reader needs. A request that asks only for the plan gets a short form of this step (the rationale), which keeps the model cost low for simple requests.

## 4. Honest status - read this before the interview

<!-- HONEST START -->
- The planning engine is validated: on the 37 worked sample plans it reproduces the allocations, unallocated budget and
  metric values in **37 of 37** cases, and 43 automated tests pass.
- The deterministic evaluator (output contract, eligibility, evidence status, limits, budget reconciliation, citations,
  recomputed metrics and test arithmetic, numbers in the rationale traced to the row's evidence) reports
  **PASS 500, WARN 0, FAIL 0** on the 500 submitted rows.
- Model use in the submitted rows: **0 of the 500** cases have a vision inspection of the creative and model-written
  text, **0** have model-written text only, and **500** are produced by the tools alone. The provider limits how fast the model may be called, so the model-driven run stops where it stopped: the cases above the line have model-written answers, the rest carry the plan and text of the tools alone. The run can be continued and the files rebuilt with the commands in the last section of this guide.
- The model runs made 0 model calls totalling 0 tokens for the submitted rows; the provider refused
  227 calls with HTTP 429 and every refusal was waited out and repeated.
- The model judge was not run (the model provider's rate limit was needed for the cases themselves), so evaluation.md says "not judged" for every case.
- `usage_report.md` lists the model calls by type with tokens and latency; cost figures are estimates at Z.ai list
  prices because the SDK does not report which model served a call.
- What is still weak: 500 rows are produced by the tools alone: their explanations are templated and a creative that needs an inspection is left unfunded in them; the vision model reads frames sampled from the creative, not every frame; the model's free text can vary between runs, while the plan itself is deterministic.

Say exactly this if asked "what would you improve": finish the model-driven run so that every request gets the model's reading and explanation, then measure the plan against real campaign results.
<!-- HONEST END -->

## 5. AI interview preparation (30 minutes, camera on)

Topics the interviewer covers, and what to answer:

**Overview of your agent**
"One request at a time: gather the evidence at the cutoff, have a language model turn the question into explicit rules, check the creatives with a vision model, let deterministic code compute the plan, then have the model explain it with citations that code validates and completes."

**Information retrieval and architecture**
"Tools own the data: a read-only store over the dataset's tables, a metric resolver that knows about signed final reports replacing snapshots, funnel rows that are not results, pending reports and ad limits with several effective dates. The model interprets the question and writes text; every number it uses must appear in the source text or it is dropped, and a deterministic reader extracts the same rules from the literal request so a misread by the model cannot change the plan."

**Safety risks and failure handling**
"The model never computes or changes the plan. Anything without a confirmed result or inside the secondary limit is not funded. If the model service is down, the agent still returns a valid tools-only plan, and the run resumes where it stopped. A creative that could not be inspected is not funded."

**Implementation and code familiarity**
Know these files: `tools/metrics.py` (cutoff logic), `tools/planner.py` (allocations, caps, blocks), `agent/reader.py` (literal request rules), `agent/analyst.py` (directive grounding, validator, citations), `agent/vision.py` (frame sampling), `evaluation/main.py` (evaluator). Offer to walk through how a pending secondary report blocks a placement, or how the played window of a video is sampled into frames.

**Testing and evaluation**
"37 of 37 worked sample plans reproduced exactly, and the test suite covers the metric rules, the planner families, the output contract and the agent loop with a scripted model. The evaluator rebuilds each decision from the dataset instead of trusting the agent: eligibility, evidence status, limits, budget reconciliation, citations that exist and were published by the cutoff, metrics recomputed, test cost and dates recomputed, and every number in the rationale traced to the row's evidence."

**Production monitoring**
"I would log every model call with tokens and latency, track the rate of validator repairs and fallbacks per request family, and alert when the share of tools-only plans rises."

**What makes it different**
"Grounding: the model's reading of a request is accepted only when every value traces back to the request text, the plan is computed by code, and the vision model's observation is recorded with the frames that decided it. That keeps the model's language ability for interpretation and explanation while the numbers stay reproducible."

**How you used AI**
Be honest: you directed the work and an AI coding agent wrote and tested the code in this session; you reviewed the results and can explain every design decision above. The rules require you to submit your own work, so make sure you can explain the code yourself before the interview.

## 6. If you have time before the deadline: continue the model-driven run

The run can be stopped and resumed at any time; finished cases are kept. It needs the `z-ai` SDK to be configured on the machine (or the three environment variables `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` for another OpenAI-compatible endpoint) and takes several hours because of the provider's rate limit.

Setup: unzip the official starter repository you were given, delete the files inside its `code` folder, and unzip `code.zip` there, so that `code` and `dataset` sit side by side.

```bash
cd code
python3 main.py --dataset ../dataset --requests ../dataset/marketing_requests.csv \
    --out ../output.csv --workers 4 --resume --passes 60 --tokens-per-minute 10000 \
    --traces traces --usage-dir traces/usage --work-dir /tmp/orch
python3 evaluation/main.py --dataset ../dataset --requests ../dataset/marketing_requests.csv \
    --output ../output.csv --traces traces --judge sample:25 --report evaluation/evaluation.md
python3 evaluation/usage_report.py --usage "traces/usage/*.jsonl" --requests 500 --report evaluation/usage_report.md
```

Then zip the `code/` folder again and upload the new `code.zip` and `output.csv` (and `chat_transcript.zip`, which contains the traces).

## 7. Timing

| When (UTC) | What |
| --- | --- |
| 12 Dec, 12:30 | Hackathon opens |
| 13 Dec, 12:30 | Submission closes |
| 13 Dec, 13:30 | AI interview closes (start it well before) |
| 15 Dec | Results |
