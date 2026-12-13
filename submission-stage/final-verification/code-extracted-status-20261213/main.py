#!/usr/bin/env python3
"""Entry point for the campaign-planning agent.

    python3 main.py --dataset ../dataset --requests ../dataset/marketing_requests.csv --out ../output.csv

Options:
    --offline            run without any model call (tools + templates only)
    --cases a,b          solve only these case ids
    --workers N          request workers running side by side (default 4)
    --validate FILE      compare the result with a worked plan file (e.g. sample_output.csv)
    --traces DIR         write one agent trace per case into DIR
    --usage-dir DIR      JSONL log of every model call made in this run (one file per run)
    --cache DIR          reuse model answers for identical prompts (development aid)
    --resume             with --traces: keep the cases a previous run finished and only run the rest
    --passes N           retry cases that failed on a model outage, at most N times (default 6)
    --tokens-per-minute  token budget the run keeps itself to (default 10000; 0 = no pacing)

The requests that depend most on reading the question (extra rules, quoted
amounts, audits, creative requirements) are solved first, so that a shortage of
model capacity affects the least dependent cases.

Secrets are read from the environment only (LLM_BASE_URL, LLM_API_KEY and
LLM_MODEL for an OpenAI-compatible endpoint). With no such variables the agent
uses the ``z-ai`` command line SDK.
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent.llm import LLM, Pacer, Usage  # noqa: E402
from agent.orchestrator import COLUMNS, _write_trace, complete_row_evidence, run_case  # noqa: E402
from tools.store import Store, read_requests  # noqa: E402

CUES = ("only if", "at most", "at least", "no partial", "worst", "best case", "per arm", "per block", "reference extract",
        "requires", "must use", "defer", "separately", "cannot be met", "quoted", "top ", "shared", "split", "fixed",
        "pending", "unresolved", "adjudicated", "exact", "approve", "reject", "unless")


def priority(req):
    """How much the answer depends on reading the question; higher runs first.

    A request with an extra instruction (a creative requirement, a quoted price,
    an audit, a booking rule) is longer and uses constraint words more often than
    the plain "allocate the budget" requests, which the tools can solve alone.
    """
    q = req.get("question") or ""
    low = q.lower()
    score = len(q) + 60 * sum(1 for c in CUES if c in low)
    if (req.get("secondary_operator") or "<=") != "<=":
        score += 150
    return score


def model_value(req, store):
    """How much the answer depends on the models, from the request itself (0, 1 or 2); higher runs first.

    2: a creative has to be inspected before anything may be funded, or the request asks what a
       creative shows (only the vision model can answer).
    1: the request asks for a creative call, a comparison of finished arms or a proposed test,
       which the strategist model words from the evidence.
    0: the tools compute the whole plan and the template words it.
    """
    from agent import analyst, reader
    from tools.evidence import build_pack
    try:
        pack = build_pack(store, req)
        directive = reader.read_request(store, pack)
    except Exception:  # noqa: BLE001 - ordering only; the case itself reports any reader error
        return 0
    if analyst.needs_creative_check(directive, pack) or analyst.ads_to_describe(store, pack, directive):
        return 2
    asks = directive.get("asks") or {}
    if any(asks.get(k) for k in ("creative", "comparison", "test_feasibility", "credit_claim", "sensitivity", "funnel_gap")):
        return 1
    return 0


class Runner:
    def __init__(self, args):
        self.args = args
        self.store = Store(args.dataset)
        self.traces = args.traces
        self.lock = threading.Lock()
        self.finished = 0
        self.started = time.time()
        self.llm = None
        if not args.offline:
            pacer = Pacer(args.tokens_per_minute) if args.tokens_per_minute > 0 else None
            usage = Usage(os.path.join(args.usage_dir, f"usage-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.jsonl")
                          if args.usage_dir else None)
            self.llm = LLM(backend=args.backend, usage=usage, cache_dir=args.cache, work_dir=args.work_dir, pacer=pacer)

    def work(self, req):
        mode = "offline" if self.llm is None else "llm"
        try:
            row, trace = run_case(self.store, req, llm=self.llm, trace_dir=self.traces, mode=mode)
            return row, trace
        except Exception as e:  # noqa: BLE001 - a single broken request must not lose the run
            import traceback
            empty = json.dumps([], separators=(",", ":"))
            row = {"case_id": req["case_id"], "allocations_json": empty, "unallocated_budget_usd": _num(req["budget_usd"]),
                   "decision_metrics_json": empty, "creative_recommendations_json": empty, "comparisons_json": empty,
                   "evidence_refs_json": json.dumps([{"source_id": req["case_id"], "detail": f"Budget {req['budget_usd']} USD; the agent could not complete this case."}],
                                                    separators=(",", ":")),
                   "rationale": "The agent could not complete a supported plan for this request, so the budget is left unallocated."}
            trace = {"case_id": req["case_id"], "error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()[-2000:], "steps": []}
            if self.traces:
                _write_trace(self.traces, trace)
            return row, trace

    def done(self, trace):
        with self.lock:
            self.finished += 1
            tokens = sum((c.get("usage") or {}).get("total_tokens", 0) or 0 for c in self.llm.usage.calls) if self.llm else 0
            throttled = sum(1 for c in self.llm.usage.calls if (c.get("tag") or "").endswith(":throttled")) if self.llm else 0
            print(f"[{time.strftime('%H:%M:%S')}] {self.finished} done · {time.time() - self.started:6.0f}s · tokens {tokens:,} · "
                  f"throttled calls {throttled} · last {trace['case_id']} "
                  f"{'ERROR ' + str(trace.get('error'))[:120] if trace.get('error') else 'ok'}", flush=True)


def load_finished(traces_dir):
    """Rows of the cases an earlier run completed without a model or inspection error (kept in their traces)."""
    finished = {}
    if traces_dir and os.path.isdir(traces_dir):
        for name in os.listdir(traces_dir):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(traces_dir, name), encoding="utf-8") as f:
                    trace = json.load(f)
            except (OSError, ValueError):
                continue
            if trace.get("row") and not trace.get("error"):
                finished[trace["case_id"]] = (trace["row"], trace)
    return finished


def finalize_resumed(requests, finished, store, traces_dir):
    """Rebuild resumed rows through the agent's evidence finalizer and record each replay."""
    for req in requests:
        item = finished.get(req["case_id"])
        if not item:
            continue
        row, trace = item
        row, restored = complete_row_evidence(store, req, row)
        trace = dict(trace)
        trace["row"] = row
        trace["resume_finalization"] = {"required_citations_restored": restored,
                                        "source": "saved per-case result plus deterministic evidence catalog"}
        steps = [s for s in trace.get("steps") or [] if s.get("step") != "resume_finalize"]
        trace["steps"] = steps + [{"step": "resume_finalize", "citations_restored": restored}]
        _write_trace(traces_dir, trace)
        finished[req["case_id"]] = (row, trace)
    return finished


def _num(x):
    try:
        return f"{float(x):.2f}" if float(x) != int(float(x)) else f"{int(float(x))}"
    except (TypeError, ValueError):
        return str(x)


def write_output(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def validate(got_rows, expected_path):
    with open(expected_path, newline="", encoding="utf-8") as f:
        expected = {r["case_id"]: r for r in csv.DictReader(f)}
    ok_alloc, ok_metrics, total = 0, 0, 0
    lines = []
    for row in got_rows:
        exp = expected.get(row["case_id"])
        if not exp:
            continue
        total += 1
        a_got = sorted((a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2)) for a in json.loads(row["allocations_json"]))
        a_exp = sorted((a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2)) for a in json.loads(exp["allocations_json"]))
        u_got, u_exp = round(float(row["unallocated_budget_usd"]), 2), round(float(exp["unallocated_budget_usd"]), 2)
        if a_got == a_exp and u_got == u_exp:
            ok_alloc += 1
        else:
            lines.append(f"[alloc mismatch] {row['case_id']}: expected alloc={a_exp} unalloc={u_exp} | got alloc={a_got} unalloc={u_got}")
        m_got = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in json.loads(row["decision_metrics_json"])}
        m_exp = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in json.loads(exp["decision_metrics_json"])}
        diffs = []
        for key, em in m_exp.items():
            gm = m_got.get(key)
            if gm is None:
                diffs.append(f"missing metric {key}")
                continue
            for part in ("primary", "secondary"):
                ev, gv = em.get(part, {}).get("value"), gm.get(part, {}).get("value")
                if (ev is None) != (gv is None) or (ev is not None and abs(float(ev) - float(gv)) > 0.011):
                    diffs.append(f"{key} {part} value exp={ev} got={gv}")
                if em.get(part, {}).get("status") != gm.get(part, {}).get("status"):
                    diffs.append(f"{key} {part} status exp={em.get(part, {}).get('status')} got={gm.get(part, {}).get('status')}")
            if em.get("secondary", {}).get("meets_limit") != gm.get("secondary", {}).get("meets_limit") and key[0] != "x":
                diffs.append(f"{key} meets_limit exp={em.get('secondary', {}).get('meets_limit')} got={gm.get('secondary', {}).get('meets_limit')}")
        if not diffs:
            ok_metrics += 1
        else:
            lines.append(f"[metric mismatch] {row['case_id']}: " + " | ".join(diffs[:8]))
    lines.append(f"SUMMARY: {total} cases | allocations+unallocated match {ok_alloc}/{total} | metrics match {ok_metrics}/{total}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True, help="path to the dataset directory")
    ap.add_argument("--requests", required=True, help="request CSV (marketing_requests.csv or the sample file)")
    ap.add_argument("--out", required=True, help="output CSV to write")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--cases", default="")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--validate", default=None)
    ap.add_argument("--traces", default=None)
    ap.add_argument("--usage-dir", default=None)
    ap.add_argument("--cache", default=None)
    ap.add_argument("--backend", default=None)
    ap.add_argument("--work-dir", default=None, help="directory for temporary files (frames, model outputs)")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--passes", type=int, default=6)
    ap.add_argument("--tokens-per-minute", type=float, default=10000.0)
    args = ap.parse_args(argv)

    requests = read_requests(args.requests)
    if args.cases:
        wanted = set(args.cases.split(","))
        requests = [r for r in requests if r["case_id"] in wanted]
    finished = load_finished(args.traces) if args.resume else {}
    todo = [r for r in requests if r["case_id"] not in finished]
    print(f"{len(requests)} requests, {len(requests) - len(todo)} finished earlier, {len(todo)} to run", flush=True)
    started = time.time()
    runner = Runner(args)
    if args.resume:
        finished = finalize_resumed(requests, finished, runner.store, args.traces)
    # the cases that depend most on the models first (a creative to inspect, then creative and
    # comparison answers), then the most question-dependent ones; ties keep the file order
    position = {r["case_id"]: i for i, r in enumerate(requests)}
    value = {r["case_id"]: model_value(r, runner.store) for r in todo}
    todo.sort(key=lambda r: (-value[r["case_id"]], -priority(r), position[r["case_id"]]))
    tiers = collections.Counter(value[r["case_id"]] for r in todo)
    print("to run by dependence on the models: " + ", ".join(f"level {k}: {tiers[k]}" for k in sorted(tiers, reverse=True)), flush=True)
    for attempt in range(1, max(1, args.passes) + 1):
        if not todo:
            break
        workers = max(1, min(args.workers, len(todo)))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = [ex.submit(runner.work, r) for r in todo]
            todo = []
            for fut in as_completed(futures):
                row, trace = fut.result()
                if trace.get("error") and trace.get("transient") and attempt < args.passes:
                    todo.append(next(r for r in requests if r["case_id"] == row["case_id"]))
                else:
                    finished[row["case_id"]] = (row, trace)
                runner.done(trace)
        if todo:
            print(f"pass {attempt}: {len(todo)} case(s) hit a model outage and will be retried", flush=True)
    results = list(finished.values())
    order = {r["case_id"]: i for i, r in enumerate(requests)}
    results.sort(key=lambda item: order.get(item[0]["case_id"], len(order)))
    rows = [r for r, _ in results]
    write_output(args.out, rows)
    errors = [(t["case_id"], t.get("error")) for _, t in results if t.get("error")]
    print(f"wrote {len(rows)} rows to {args.out} in {time.time() - started:.1f}s", flush=True)
    if runner.llm is not None:
        for model, m in runner.llm.usage.totals().items():
            print(f"model {model}: {m['calls']} calls, {m['prompt_tokens']:,} prompt + {m['completion_tokens']:,} completion tokens", flush=True)
    if errors:
        print(f"{len(errors)} case(s) reported an error:")
        for cid, err in errors[:20]:
            print(f"  {cid}: {err}")
    if args.validate:
        print(validate(rows, args.validate))
    return 0


if __name__ == "__main__":
    sys.exit(main())
