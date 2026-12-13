#!/usr/bin/env python3
"""Evaluator for the campaign-planning agent.

    python3 evaluation/main.py --dataset ../dataset --requests ../dataset/marketing_requests.csv \\
        --output ../output.csv --traces ../traces --judge all --report evaluation/evaluation.md

Every request is reviewed from the evidence up to the decision:

1. **Contract** - the row obeys the ``output.csv`` contract: eight columns, a
   JSON array of objects in every ``_json`` column, finite numbers, one row per
   request.
2. **Decision** - the plan is checked against the dataset, not against the
   agent's own reasoning: only eligible placements of the case are funded,
   every funded placement has a confirmed outcome and a secondary metric inside
   the client's limit at the cutoff, allocations respect the scope caps, the ad
   limit in force and any shared cap, the allocations plus the unallocated
   budget equal the request budget, and the rules the request states (quoted
   blocks, fixed booking options, a priced test slot) are honoured. The rules
   come from the directive the agent stored in its trace, and each number in
   that directive is checked again against the request, its brief and the
   signed notes.
3. **Reasoning** - every citation exists and was published by the cutoff, the
   metrics equal a fresh computation from the reports, completed comparisons
   match the stored arms, proposed tests and creative recommendations are
   complete, and every number in the free text appears in the row's evidence.

``--judge all`` adds a fourth, qualitative review by a language model (does the
rationale answer the question, do the creative claims follow from what was
seen, does the test design fit the client's question). Its structured scores
are recorded next to the programmatic result; the judge never overrides a
failed programmatic check.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from evaluator_lib import (  # noqa: E402
    Review, check_case, contract_checks, known_source_ids, load_traces, verdict,
)


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def judge_review(llm, store, req, row, pack):
    """One model call: a qualitative review of the recommendation's text."""
    from agent.analyst import _placement_lines
    from agent.llm import extract_json
    from agent.prompts import fill, load
    from tools import metrics as M
    from tools.evidence import objective_sentence

    def short(value, limit):
        text = json.dumps(value, ensure_ascii=False, default=str)
        return text if len(text) <= limit else text[:limit] + " ..."

    view = {
        "case_id": req["case_id"], "objective": objective_sentence(req), "success_event": M.humanize(req["success_event"]),
        "secondary_metric": M.metric_label(req["secondary_metric"]), "operator": req["secondary_operator"],
        "limit": req.get("secondary_limit_pct"), "budget": req["budget_usd"], "as_of": req["as_of"], "question": req["question"],
        "placements": _placement_lines(pack), "tests": short([c for c in json.loads(row["comparisons_json"]) if c.get("status") == "analyzed"], 900),
        "allocations": row["allocations_json"], "unallocated": row["unallocated_budget_usd"],
        "rationale": (row["rationale"] or "")[:1500],
        "comparisons": short([c for c in json.loads(row["comparisons_json"]) if c.get("status") != "analyzed"], 1500),
        "creative": short(json.loads(row["creative_recommendations_json"]), 900),
    }
    system, user = load("judge_system"), fill(load("judge_user"), **view)
    answer = extract_json(llm.chat(system, user, tag="judge")[0])
    if not isinstance(answer, dict):
        raise ValueError("judge returned no JSON object")
    score = {}
    for key in ("evidence", "reasoning", "decision"):
        value = answer.get(key)
        score[key] = value if isinstance(value, int) and 0 <= value <= 2 else 0
    return score, str(answer.get("note") or "")[:400]


def write_report(args, requests, reviews, judged, started):
    counts = {"pass": 0, "pass with notes": 0, "fail": 0}
    for r in reviews:
        counts[verdict(r)] += 1
    judged_ok = sum(1 for r in reviews if r.judge)
    mean = {k: (sum(r.judge[k] for r in reviews if r.judge) / judged_ok) if judged_ok else 0.0 for k in ("evidence", "reasoning", "decision")}
    lines = ["# Evaluation report", "",
             f"Output reviewed: `{os.path.basename(args.output)}` · {len(reviews)} scored requests · "
             f"evaluated {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())} · {time.time() - started:.0f} seconds", "",
             "## Summary", "", "| Verdict | Cases |", "| --- | --- |"]
    for k in ("pass", "pass with notes", "fail"):
        lines.append(f"| {k} | {counts[k]} |")
    lines += ["", f"Programmatic checks ran on all {len(reviews)} requests"]
    if judged:
        lines.append(f"; the model judge reviewed {judged_ok} of them (mean score out of 2: evidence {mean['evidence']:.2f}, "
                     f"reasoning {mean['reasoning']:.2f}, decision {mean['decision']:.2f}).")
    else:
        lines.append(".")
    lines += ["", "## How each case was reviewed", "",
              "1. **Contract**: one row per request, eight columns, every `_json` column an array of objects, a rationale of some substance.",
              "2. **Decision**, rebuilt from the dataset: eligible placements only; a confirmed outcome and a secondary metric inside the "
              "client's limit at the cutoff (or a passing worst-case audit bound); scope caps, the ad limit in force and shared caps; "
              "allocations plus unallocated budget equal to the request budget; the request's own rules (focus, exclusions, minimum outcomes, "
              "creative requirements, a priced test slot). Each rule number is checked again against the request, its brief and the signed notes.",
              "3. **Reasoning**: citations exist and were published by the cutoff; metrics equal a fresh computation from the reports; "
              "completed comparisons match the stored arms; test cost and result dates are recomputed; creative recommendations are complete; "
              "numbers in the rationale appear in the row's evidence."]
    if judged:
        lines.append("4. **Model judge**: scores evidence, reasoning and decision from 0 to 2 by reading the recommendation against the "
                     "request and the placement history. A score of 0 fails the case, a score of 1 is a note.")
    lines += ["", "A case **fails** when a programmatic check fails (or the judge scores 0). It **passes with notes** when a weakness was "
              "found that does not make the plan unsafe or wrong.", "", "## Verdicts", "",
              "| Case | Programmatic checks | Judge (E / R / D) | Verdict | Findings |", "| --- | --- | --- | --- | --- |"]
    for r in reviews:
        failed = sum(1 for f in r.findings if f[0] == "fail")
        noted = sum(1 for f in r.findings if f[0] == "note")
        prog = "ok" if not r.findings else f"{failed} failed, {noted} noted"
        if r.judge:
            jscore = f"{r.judge['evidence']} / {r.judge['reasoning']} / {r.judge['decision']}"
        elif r.judge_error:
            jscore = "judge unavailable"
        else:
            jscore = "not judged"
        parts = [f"{'**' if sev == 'fail' else ''}{check}: {msg}{'**' if sev == 'fail' else ''}" for sev, check, msg in r.findings[:5]]
        if r.judge_note:
            parts.append("judge: " + r.judge_note)
        if r.judge_error:
            parts.append("judge: " + r.judge_error)
        lines.append(f"| {r.case_id} | {prog} | {jscore} | {verdict(r)} | {'<br>'.join(parts).replace('|', '/')} |")
    lines += ["", "## Most frequent findings", ""]
    tally = {}
    for r in reviews:
        for sev, check, _ in r.findings:
            tally[(sev, check)] = tally.get((sev, check), 0) + 1
    for (sev, check), n in sorted(tally.items(), key=lambda kv: -kv[1])[:20]:
        lines.append(f"- {sev} · {check}: {n} case(s)")
    if not tally:
        lines.append("- none")
    lines.append("")
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"report written to {args.report}: {counts}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--requests", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--traces", default=None, help="agent traces of the run that produced the output")
    ap.add_argument("--judge", default="none", help="all | sample:N | none (model review of each case's text)")
    ap.add_argument("--report", required=True)
    ap.add_argument("--usage", default=None, help="JSONL log of the judge's model calls")
    args = ap.parse_args(argv)

    from tools.evidence import build_pack
    from tools.store import Store, read_requests

    started = time.time()
    store = Store(args.dataset)
    requests = read_requests(args.requests)
    rows = read_csv(args.output)
    by_case = {}
    for r in rows:
        by_case.setdefault(r.get("case_id"), []).append(r)
    traces = load_traces(args.traces)
    known = known_source_ids(store)
    reviews = []
    for req in requests:
        review = Review(req["case_id"])
        found = by_case.get(req["case_id"], [])
        if contract_checks(found, review):
            try:
                check_case(store, req, found[0], build_pack(store, req), traces.get(req["case_id"]), known, review)
            except (KeyError, TypeError, ValueError) as e:  # noqa: BLE001 - a malformed cell is a finding, not a crash
                review.fail("contract", f"the row could not be interpreted ({type(e).__name__}: {e})")
        reviews.append(review)
    unexpected = sorted(c for c in by_case if c not in {r["case_id"] for r in requests})
    if unexpected:
        print(f"warning: {len(unexpected)} case ids in the output are not scored requests: {unexpected[:5]}")
    print(f"programmatic checks: {len(reviews)} requests in {time.time() - started:.1f}s", flush=True)

    judge = None
    if args.judge != "none":
        from agent.llm import LLM, Pacer, Usage
        judge = LLM(usage=Usage(args.usage), work_dir=os.environ.get("ORCHESTRATE_TMP") or None,
                    pacer=Pacer(float(os.environ.get("ORCHESTRATE_TPM", "9000"))))
        wanted = set()
        if args.judge.startswith("sample:"):
            step = max(1, int(args.judge.split(":")[1]))
            wanted = {r["case_id"] for i, r in enumerate(requests) if i % step == 0}
        todo = [(req, r) for req, r in zip(requests, reviews) if r.row is not None and (args.judge == "all" or r.case_id in wanted)]
        with ThreadPoolExecutor(max_workers=3) as ex:
            futures = {ex.submit(judge_review, judge, store, req, r.row, build_pack(store, req)): r for req, r in todo}
            for i, fut in enumerate(as_completed(futures), 1):
                r = futures[fut]
                try:
                    r.judge, r.judge_note = fut.result()
                except Exception as e:  # noqa: BLE001 - a judge failure is reported, the programmatic verdict stands
                    r.judge_error = f"{type(e).__name__}: {e}"[:200]
                if i % 50 == 0:
                    print(f"judged {i}/{len(todo)}", flush=True)
        if judge.usage.log_path:
            judge.usage.dump(judge.usage.log_path)
    write_report(args, requests, reviews, args.judge != "none", started)
    return 0


if __name__ == "__main__":
    sys.exit(main())
