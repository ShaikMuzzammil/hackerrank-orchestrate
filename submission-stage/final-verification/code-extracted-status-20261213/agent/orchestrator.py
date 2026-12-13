"""Per-request agent loop.

One request is handled in five steps:

1. **Gather**  - the evidence pack and its citation catalog are built from the
   dataset at the request cutoff (pure code, :mod:`tools.evidence`).
2. **Interpret** - the language model reads the question and returns a
   *directive*: the family of request and every explicit rule it contains
   (block prices, shared caps, per-ad values, creative requirements...).
   Each extracted number must literally appear in the text it was read from,
   otherwise the rule is dropped (:func:`agent.analyst.ground`).
3. **Inspect**  - when a decision depends on what viewers saw, the vision
   model checks the served creative (image, approved crop, or the played
   window of a video) against the signed placement requirement.
4. **Plan**     - :mod:`tools.planner` turns pack + directive into allocations.
   The model never computes or overrides this arithmetic.
5. **Explain**  - the language model selects citations and writes the
   rationale, comparisons and creative recommendations. A validator checks
   every citation, id and number; anything unsupported is repaired once and
   then replaced by the deterministic rendering.
"""
from __future__ import annotations

import json
import os
import re
import time
import traceback

from agent import reader
from tools import planner as P
from tools import report as R
from tools.evidence import build_catalog, build_pack

COLUMNS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
           "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]

MODEL_CALL_KEYS = ("tag", "model", "usage", "latency_s", "cached")

# failures of the model service itself (throttling, timeouts, truncated output); unlike a bug in the
# agent, they usually clear on their own, so a later pass may retry the request
TRANSIENT = ("failed after 7 attempts", "produced no output", "timed out", "Timeout", "Too many requests", "429",
             "URLError", "RemoteDisconnected", "ConnectionReset", "ConnectionError", "JSONDecodeError", "Expecting value")


def transient(error):
    text = f"{type(error).__name__}: {error}"
    return any(mark in text for mark in TRANSIENT)


def clean_metrics(entries):
    keep = ("ad_variant_id", "scope", "spend_usd", "qualifying_outcomes", "primary", "secondary",
            "reservation_usd", "projected_outcomes", "net_value_usd", "best_case_pct", "worst_case_pct",
            "tolerated_additional_misroutes", "additional_checks")
    return [{k: v for k, v in e.items() if k in keep} for e in entries]


def _str_list(value, limit=4):
    if not isinstance(value, (list, tuple)):
        return []
    return [str(v)[:120] for v in value[:limit] if v]


def creative_catalog(catalog, store, directive):
    """The catalog with the vision model's observations attached to the ads, so creative claims have a citable source."""
    out = [dict(c) for c in catalog]
    index = {c["source_id"]: i for i, c in enumerate(out)}

    def set_detail(sid, detail, kind):
        if sid in index:
            out[index[sid]] = {**out[index[sid]], "detail": detail}
        else:
            index[sid] = len(out)
            out.append({"source_id": sid, "detail": detail, "kind": kind, "key": sid})

    def base_detail(ad_id, fallback):
        return next((c["detail"] for c in out if c["source_id"] == ad_id), fallback)

    for ad_id, v in (directive.get("creative_verdicts") or {}).items():
        brand = (store.ad(ad_id) or {}).get("brand")
        shots = []
        for s in v.get("shots") or []:
            if not isinstance(s, dict):
                continue
            text = f"at {s.get('at')}: {s.get('scene')}"
            if s.get("on_screen_text"):
                text += " (on screen: " + ", ".join(_str_list(s["on_screen_text"])) + ")"
            shots.append(text)
        detail = base_detail(ad_id, f"{brand} ad copy, CTA, and linked creative.")
        if v.get("evidence"):
            detail += f" Served creative ({v.get('reference')}): {v['evidence']}."
        if shots:
            detail += " Observed: " + "; ".join(shots) + "."
        set_detail(ad_id, detail[:900], "ad")
    for ad_id, d in (directive.get("creative_descriptions") or {}).items():
        ad = store.ad(ad_id) or {}
        detail = base_detail(ad_id, f"{ad.get('brand')} {ad.get('ad_source')} ad copy, CTA, and linked creative.")
        if d.get("summary"):
            detail += f" Inspected frames ({d.get('reference')}): {d['summary']}"
        if d.get("notable_details"):
            detail += " Notable details: " + "; ".join(d["notable_details"]) + "."
        set_detail(ad_id, detail[:900], "ad")
    return out


def _asks_creative(directive):
    asks = directive.get("asks") or {}
    return bool(directive.get("creative_checks")) or asks.get("creative") or asks.get("new_creative") \
        or directive.get("family") in ("creative_review", "new_creative")


def _asks_test(directive):
    asks = directive.get("asks") or {}
    return bool(asks.get("test") or asks.get("test_feasibility") or directive.get("family") == "test_feasibility"
                or directive.get("test_slot"))


def run_case(store, req, llm=None, trace_dir=None, mode="llm"):
    """Solve one request; returns ``(row, trace)``."""
    from agent import analyst

    started = time.time()
    trace = {"case_id": req["case_id"], "mode": mode, "steps": []}

    def step(name, **info):
        trace["steps"].append({"step": name, **info})

    pack = build_pack(store, req)
    catalog = build_catalog(store, pack)
    directive = {"family": "standard"}
    step("gather", placements=len(pack["placements"]), catalog=len(catalog))

    calls_before = len(llm.usage.thread_calls()) if llm is not None else 0
    if mode == "llm" and llm is not None:
        prior = _read_trace(trace_dir, req["case_id"])
        if prior and prior.get("mode") == "llm" and prior.get("directive") and prior.get("steps") \
                and any(s.get("step") == "interpret" and not s.get("reused") for s in prior["steps"]):
            # a later pass after a model outage: the request was already read; keep that reading
            directive = prior["directive"]
            step("interpret", family=directive.get("family"), rules=len(directive.get("rules") or []),
                 checks=len(directive.get("creative_checks") or []), reused=True)
        else:
            try:
                directive = analyst.interpret(llm, store, pack, trace)
            except Exception as e:  # noqa: BLE001 - without the analyst the tools still plan from confirmed evidence
                directive = analyst.cross_check(analyst.fallback_directive(pack, store), store, pack, trace)
                trace["error"] = f"interpret failed: {type(e).__name__}: {e}"
                trace["transient"] = transient(e)
                step("interpret_failed", error=trace["error"], family=directive.get("family"))
            step("interpret", family=directive.get("family"), rules=len(directive.get("rules") or []),
                 checks=len(directive.get("creative_checks") or []))
        # The request reader checks the model's reading against the literal request: a number or rule
        # quoted in the request wins over the model's paraphrase, and anything the model missed is added.
        try:
            directive, conflicts = reader.merge(directive, reader.read_request(store, pack))
            analyst.cross_check(directive, store, pack, trace)
        except Exception as e:  # noqa: BLE001 - the model's reading is still a usable directive
            conflicts = []
            trace["reader_error"] = f"{type(e).__name__}: {e}"
        trace["directive"] = directive
        if conflicts:
            trace["reader_conflicts"] = conflicts
        step("read", family=directive.get("family"), rules=len(directive.get("rules") or []),
             conflicts=len(conflicts))
        if analyst.needs_creative_check(directive):
            try:
                analyst.inspect_creatives(llm, store, pack, directive, trace)
            except Exception as e:  # noqa: BLE001 - an uninspected creative must not be funded
                trace["error"] = f"inspection failed: {type(e).__name__}: {e}"
                trace["transient"] = transient(e)
                directive["creative_verdicts"] = {c["ad_id"]: {"ad_id": c["ad_id"], "compliant": None, "reason": "inspection could not be completed"}
                                                  for c in directive.get("creative_checks") or []}
            catalog = creative_catalog(catalog, store, directive)
            step("inspect", verdicts={k: v.get("compliant") for k, v in (directive.get("creative_verdicts") or {}).items()},
                 described=sorted(directive.get("creative_descriptions") or {}))
    else:
        # No model service: the request is read from its literal text only.
        directive = analyst.cross_check(analyst.fallback_directive(pack, store), store, pack, trace)
        # without the vision model only copy-based requirements can be checked; the rest stay unverified
        analyst.offline_verdicts(store, pack, directive)
        trace["directive"] = directive
        step("read", family=directive.get("family"), rules=len(directive.get("rules") or []),
             checks=len(directive.get("creative_checks") or []),
             verdicts={k: v.get("compliant") for k, v in (directive.get("creative_verdicts") or {}).items()})

    plan = P.plan(store, pack, directive)
    metrics = clean_metrics(R.decision_metrics(pack, directive, plan, store))
    feas = analyst.feasibility(directive, plan)
    analyzed = {c["comparison_id"]: c for c in R.analyzed_comparisons(pack, store=store)}
    evidence = R.select_evidence(pack, catalog, plan)
    rationale = analyst.fallback_rationale(pack, catalog, directive, plan, metrics, feas)
    creative = analyst.default_creative(store, pack, directive, plan) if _asks_creative(directive) else []
    proposed = []
    on_hold = analyst.test_on_hold(directive, pack)

    if mode == "llm" and llm is not None:
        try:
            draft = analyst.explain(llm, store, pack, catalog, directive, plan, metrics, list(analyzed.values()), trace)
            if draft["evidence"]:
                # Keep the model's citations and restore required support from the deterministic catalog.
                evidence = R.merge_evidence(evidence, draft["evidence"])
            for c in draft["comparisons"]:
                if c["status"] == "analyzed" and c.get("comparison_id") in analyzed:
                    analyzed[c["comparison_id"]] = c
            proposed = [c for c in draft["comparisons"] if c["status"] == "proposed"]
            if on_hold:
                # the request asks for a follow-up test only on a condition that has not come true
                proposed = []
            if draft["creative"]:
                creative = draft["creative"]
            if draft["rationale"]:
                rationale = draft["rationale"]
                if draft.get("what_would_change_plan"):
                    rationale += f" What would change this plan: {draft['what_would_change_plan']}"
            step("explain", validation=(trace.get("validation") or {}).get("explain"))
        except Exception as e:  # noqa: BLE001 - the deterministic plan and text are the safety net
            trace["error"] = f"{type(e).__name__}: {e}"
            trace["transient"] = transient(e)
            trace["traceback"] = traceback.format_exc()[-1500:]
            step("explain_failed", error=trace["error"])

    if _asks_test(directive) and not proposed and not on_hold:
        proposed = [analyst.default_proposed(pack, directive, feas, plan)]
    comparisons = list(analyzed.values()) + proposed
    if proposed and not creative and not directive.get("creative_checks"):
        # the official plans pair a proposed creative test with the edit that the test is about
        creative = [analyst.test_edit_creative(pack, directive, proposed[0])]

    if llm is not None:
        made = llm.usage.thread_calls()[calls_before:]
        trace["model_calls"] = [{k: c.get(k) for k in MODEL_CALL_KEYS} for c in made]
        # what the models actually did for this case: a throttled retry or a cached answer is not a model call
        live = [c for c in made if not c.get("cached") and not str(c.get("tag") or "").endswith(":throttled")]
        tags = {str(c.get("tag") or "").split(":")[0] for c in live}
        trace["model_use"] = {"interpret": "intake" in tags,
                              "vision": bool(tags & {"creative-check", "creative-describe"}),
                              "explain": "explain" in tags, "calls": len(live),
                              "tokens": sum(((c.get("usage") or {}).get("total_tokens") or 0) for c in live)}
    trace["plan"] = {"allocations": plan["allocations"], "unallocated_budget_usd": plan["unallocated_budget_usd"],
                     "excluded": [(p["ad_id"], p["scope_id"], r) for p, r in plan.get("excluded", [])],
                     "blocked": [(p["ad_id"], p["scope_id"], r) for p, r in plan.get("blocked", [])]}
    trace["seconds"] = round(time.time() - started, 2)
    row = {
        "case_id": req["case_id"],
        "allocations_json": json.dumps(plan["allocations"], ensure_ascii=False, separators=(",", ":")),
        "unallocated_budget_usd": _num(plan["unallocated_budget_usd"]),
        "decision_metrics_json": json.dumps(metrics, ensure_ascii=False, separators=(",", ":")),
        "creative_recommendations_json": json.dumps(creative, ensure_ascii=False, separators=(",", ":")),
        "comparisons_json": json.dumps([{k: v for k, v in c.items() if not k.startswith("_")} for c in comparisons],
                                       ensure_ascii=False, separators=(",", ":")),
        "evidence_refs_json": json.dumps(evidence, ensure_ascii=False, separators=(",", ":")),
        "rationale": rationale,
    }
    trace["row"] = row
    if trace_dir:
        _write_trace(trace_dir, trace)
    return row, trace


def _num(x):
    return f"{x:.2f}" if float(x) != int(float(x)) else f"{int(float(x))}"


def complete_row_evidence(store, req, row):
    """Return a row with mandatory catalog evidence retained, including during trace replay."""
    pack = build_pack(store, req)
    catalog = build_catalog(store, pack)
    try:
        selected = json.loads(row.get("evidence_refs_json") or "[]")
    except (TypeError, ValueError):
        selected = []
    if not isinstance(selected, list):
        selected = []
    required = R.select_evidence(pack, catalog)
    merged = R.merge_evidence(required, selected)
    restored = max(0, len(merged) - len(selected))
    if restored:
        row = dict(row)
        row["evidence_refs_json"] = json.dumps(merged, ensure_ascii=False, separators=(",", ":"))
    return row, restored


def _read_trace(trace_dir, case_id):
    path = os.path.join(trace_dir, f"{case_id}.json") if trace_dir else None
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_trace(trace_dir, trace):
    os.makedirs(trace_dir, exist_ok=True)
    with open(os.path.join(trace_dir, f"{trace['case_id']}.json"), "w", encoding="utf-8") as f:
        json.dump(trace, f, ensure_ascii=False, indent=1, default=str)
