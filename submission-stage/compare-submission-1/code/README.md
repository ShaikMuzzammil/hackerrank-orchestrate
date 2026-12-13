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
   One call returns both the verdict (with the frames that decided it) and a
   short description of what the creative shows; the description is the
   evidence for new-creative briefs and for the wording of a proposed test.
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
   unsupported. A draft is also sent back when the request asks for a test and
   none is proposed, or when a creative call is missing; a decision rule that
   names only the metrics is replaced by the computed rule. A request that asks
   only for the plan gets the short form of this step (`explain_lite_user.md`):
   the model writes the rationale and the tools select the citations. Whatever
   the model wrote, code then completes the citations a reader needs: the
   request, the scope, the reports and the ad limit of every funded placement,
   every completed comparison the row reports, and the record behind each figure
   of the rationale.

If the model service cannot be reached, the agent still produces a valid plan
from the tools alone: the request is read from its literal text by
`agent/reader.py` (the same reader whose rules win over the model's
paraphrase), the plan is computed and the text is templated. Only the served
creative cannot be inspected then, so a placement whose approval depends on
what viewers saw is left unfunded unless the requirement concerns the body
copy. A later pass (`--resume`) keeps the cases already finished.

## Setup

Requires Python 3.10+ and `ffmpeg` (only for video creatives).

```bash
python3 -m pip install -r requirements.txt
```

The agent calls Z.ai models through the `z-ai` command line SDK. No API key is
stored in the repository. To use any OpenAI-compatible endpoint instead, set
three environment variables: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`.

## Run

```bash
cd code
# full model-driven run (writes one trace per case)
python3 main.py --dataset ../dataset --requests ../dataset/marketing_requests.csv \
    --out ../output.csv --workers 4 --traces traces --usage-dir traces/usage --work-dir /tmp/orch \
    --tokens-per-minute 10000 --resume
# without any model call (tools and templates only)
python3 main.py --dataset ../dataset --requests ../dataset/marketing_requests.csv --out ../output.csv --offline
# check the deterministic core against the worked sample plans
python3 main.py --dataset ../dataset --requests ../dataset/sample_marketing_requests.csv \
    --out sample_check.csv --offline --validate ../dataset/sample_output.csv
```

`--resume` keeps the cases an earlier run finished, `--tokens-per-minute` keeps
the run inside the provider's rate limit, and the requests are solved in the
order of their dependence on the models: a creative to inspect first, then
requests that ask for creative, comparison or test wording, then plain plans.

## Evaluate

```bash
cd code
python3 evaluation/main.py --dataset ../dataset --requests ../dataset/marketing_requests.csv \
    --output ../output.csv --traces traces --judge all --report evaluation/evaluation.md
python3 evaluation/usage_report.py --usage "traces/usage/*.jsonl" --requests 500 --report evaluation/usage_report.md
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

- Without a model service no creative can be inspected, so a placement whose
  approval depends on what viewers saw stays unfunded (see above). The row then
  also lacks the model's wording of comparisons and creative calls.
- The model provider limits the rate of calls (HTTP 429); a run over all 500
  requests takes several hours and is resumed rather than restarted.
- The vision model reads sampled frames, not every frame of a video.
- The Z.ai SDK does not report which model served a call; cost figures in the
  usage report are estimates at published list prices.

## Layout

```text
main.py                 entry point (run, resume, validate)
agent/orchestrator.py   the five-step loop and the per-case trace
agent/analyst.py        directive grounding, creative checks, explain + validator
agent/reader.py         the literal request reader whose rules win over the model's paraphrase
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
