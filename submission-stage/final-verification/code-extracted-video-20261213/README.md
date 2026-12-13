# Are the Campaigns Working? - campaign-planning agent

An agent that reads one marketing request at a time, gathers the evidence that
was visible at the request's cutoff, decides which ads to fund in which
placements, and explains the plan with citations.

## How it works (one request, five steps)

1. **Gather** (`tools/evidence.py`) - scopes, deliveries, outcome reports,
   secondary reports, ad limits, video segments and the ad catalog are joined
   into an evidence pack. Every metric is resolved at the cutoff by
   `tools/metrics.py`: signed final reports replace earlier snapshots, funnel
   counts and dashboard exports are never treated as the qualifying outcome,
   a report that is not published yet is *pending*, and only the latest ad
   limit effective by the cutoff is in force.
2. **Interpret** (`agent/analyst.py`, prompt `prompts/intake_*.md`) - a language
   model reads the question and returns a *directive*: the family of request and
   every explicit rule it contains (quoted blocks, shared caps, per-ad values,
   creative requirements, a priced test slot). Code then checks that each number,
   date and id really appears in the request, its brief or a signed note; what
   cannot be grounded is dropped.
3. **Inspect** (`agent/vision.py`) - when eligibility depends on what viewers
   saw, a vision model checks the served creative: a still image, the approved
   top crop, or the played window of a video sampled into frames with ffmpeg.
   A creative that was not shown to comply is not funded.
4. **Plan** (`tools/planner.py`, `tools/report.py`) - the plan is computed by
   code from the pack and the directive: eligible placements with a confirmed
   outcome and a secondary metric inside the client's limit are ranked by cost
   per outcome (or net value) and funded inside the budget, scope caps, ad
   limits and shared caps. Anything unsupported stays unallocated. The model
   never computes or overrides this arithmetic.
5. **Explain** (`prompts/explain_*.md`) - the model selects citations and writes
   the rationale, the comparison findings and the proposed test. A validator
   checks every citation, id and number against the evidence pack, asks for one
   repair, and falls back to a deterministic rendering for whatever is still
   unsupported.

If the model service cannot be reached, the agent still produces a valid plan
from the tools alone (the request is read by a minimal rule set, the text is
templated), and a later pass reuses work already done.

## Setup

Requires Python 3.10+. Install requirements with pip; imageio-ffmpeg supplies a bundled FFmpeg executable for video creatives when system FFmpeg is unavailable.

```bash
python3 -m pip install -r requirements.txt
```

The agent calls Z.ai models through the `z-ai` command line SDK. No API key is
stored in the repository. To use any OpenAI-compatible endpoint instead, set
three environment variables: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`.
For a hidden PowerShell key prompt and GLM-5.4 run commands, see [MODEL_SETUP.md](MODEL_SETUP.md).
For Google Gemini setup using a hidden PowerShell prompt and its image-capable OpenAI-compatible endpoint, see [GEMINI_SETUP.md](GEMINI_SETUP.md).
For an architecture walkthrough and AI-interview practice, see [INTERVIEW_PREP.md](INTERVIEW_PREP.md).

## Run

```bash
# In this checkout, run from its root to replay the packaged result:
python3 improved-solution/code/main.py --dataset dataset --requests dataset/marketing_requests.csv \
    --out improved-solution/output.csv --offline --resume --traces improved-solution/code/traces
```

The `code.zip` archive contains source and traces, not the kickoff dataset. To reproduce after extracting it into a folder named `code` beside the supplied `dataset/` folder, run these commands from that workspace root:

```bash
cd code
# regenerate the packaged output from its 500 saved case traces (no model calls)
python3 main.py --dataset ../dataset --requests ../dataset/marketing_requests.csv \
    --out ../output.csv --offline --resume --traces traces
# fresh model-driven run (provider setup required; use a new trace directory)
python3 main.py --dataset ../dataset --requests ../dataset/marketing_requests.csv \
    --out ../new-output.csv --workers 1 --traces traces-live \
    --usage-dir traces-live/usage --work-dir /tmp/orch --tokens-per-minute 6000
```

Use a new empty trace directory for a fresh run. Do not use --resume with old traces: completed cases are deliberately skipped. The agent calls a model when the case needs interpretation or vision; it does not make a model call for every request. See GEMINI_SETUP.md for the secure Gemini setup and STATUS.md for the measured model coverage.


For the test suite, set `ORCHESTRATE_DATASET` to the supplied `dataset/` directory and run `python3 -m unittest discover -s tests -v` from the code folder.

`--resume` keeps cases an earlier run finished and restores mandatory catalog
citations through the solution before the CSV writer runs. In the packaged
replay, saved model-backed text and visual findings are reused; replay makes no
new model calls. `--tokens-per-minute` paces provider usage, and requests that
depend most on model interpretation are solved first.

## Evaluate

```bash
cd code
python3 evaluation/main.py --dataset ../dataset --requests ../dataset/marketing_requests.csv \
    --output ../output.csv --traces traces --judge all --report evaluation/evaluation.md
python3 evaluation/usage_report.py --usage traces/usage/usage-from-case-traces.jsonl --requests 500 \
    --report evaluation/usage_report.md --run-note "Saved model calls behind output.csv; final CSV replayed offline with no new calls"
```

The evaluator never asks the agent whether it is right. For every request it
checks the output contract, rebuilds the decision from the dataset (eligible
placements only, confirmed evidence, the secondary limit, scope caps, ad limits,
shared caps, budget reconciliation, and the rules the request states), and
verifies the reasoning (citations exist and were published by the cutoff,
metrics equal a fresh computation, comparisons match the stored arms, test cost
and result dates are recomputed, numbers in the rationale are copied or computed
from the row's evidence). With `--judge all` a language model adds a qualitative
review of each case; it cannot override a failed check.

## Comparisons

Completed A/B tests are pooled per arm from the delivery records and resolved at
the cutoff. When a test bears on the decision, its finding is reported with both
arms, what changed and what was held fixed. When the request asks for a test, or
more evidence would change the plan, the agent proposes one: two arms, a single
varied element, everything else held fixed, and a decision rule on the primary
and secondary metric. When the request prices the test, the cost, the budget fit
and the result date are computed by code.

## Reproducibility

The plan (allocations, unallocated budget, metrics, evidence) is deterministic:
it is computed from the dataset, and the model's reading of a request is
accepted only when every value is grounded in the request text. The free text
(rationale, proposed tests, creative recommendations) depends on the model and
can vary between runs. Temperature is fixed by the SDK. The development cache
(`--cache`) was not used for the submitted output.

## Known limitations

- If the model service is unavailable, requests with unusual rules (indivisible
  booking blocks, fixed booking options, shared caps quoted on two dates, audits
  of partially adjudicated cohorts) are planned with the standard allocation
  rules, which can differ from what the request asks for.
- The vision model reads sampled frames, not every frame of a video.
- The Z.ai CLI model labels are not a provider-signed billing record; the usage
  report leaves full-run cost unavailable when no exact published rate matches.

## Layout

```text
main.py                 entry point (run, resume, validate)
agent/orchestrator.py   the five-step loop and the per-case trace
agent/analyst.py        directive grounding, creative checks, explain + validator
agent/vision.py         frame sampling and creative inspection
agent/llm.py            model access (z-ai SDK or OpenAI-compatible), usage log, pacer
agent/prompts.py        template loading
prompts/                intake and explain prompts
tools/store.py          read-only dataset access
tools/metrics.py        outcome and secondary metric resolution at a cutoff
tools/evidence.py       evidence pack and citation catalog
tools/planner.py        allocation, block and fixed-option planning
tools/report.py         decision metrics, comparisons, evidence selection
evaluation/             evaluator, judge prompts and usage report
traces/                 one trace per scored request of the submitted run
```
