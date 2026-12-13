"""Evidence pack: everything the agent may look at for one request.

``build_pack`` joins scopes, deliveries, outcome reports, secondary reports,
ad limits, video segments and the ad catalog into one structure. All metric
values are resolved at the request's cutoff by :mod:`tools.metrics`. The pack
also carries an evidence catalog: one ``(source_id, detail)`` entry per record,
which is the only pool of citations the agent may draw from.
"""
from __future__ import annotations

import os
import re
from collections import OrderedDict

from tools import metrics as M
from tools.store import fmt_money


def money(x):
    if x is None:
        return "n/a"
    return f"${x:,.2f}" if float(x) != int(float(x)) else f"${x:,.0f}"


def num(x):
    return "n/a" if x is None else f"{x:,}"


def objective_sentence(req):
    event = M.humanize(req["success_event"])
    if req["objective"] == "net_value":
        return f"Maximize net value from {event}."
    if req["objective"] == "max_confirmed_outcomes":
        return f"Maximize confirmed results for {event}."
    return f"Lower cost per {event}."


def region_of(scope):
    return scope.get("region") or scope.get("country") or scope["scope_id"]


def _funnel_counts(store, delivery_id, as_of):
    """The latest visible count of each earlier funnel step (recorded before verification)."""
    out = {}
    for row in store.outcome_rows(delivery_id):
        if (row["stage"] or "") == "funnel" and (row["reported_on"] or "") <= as_of and row["count"] is not None:
            out[row["event"]] = row["count"]
    return out


def _delivery_record(store, d, req):
    return {
        "delivery_id": d["delivery_id"],
        "delivery_date": d["delivery_date"],
        "spend_usd": d["spend_usd"],
        "impressions": d["impressions"],
        "clicks": d["clicks"],
        "interactions": d["interactions"],
        "video_starts": d["video_starts"],
        "outcome": M.resolve_outcome(store.outcome_rows(d["delivery_id"]), req["success_event"], req["as_of"]),
        "secondary": M.resolve_secondary(store.secondary_rows(d["delivery_id"]), req["secondary_metric"], req["as_of"]),
        "segments": store.video_segments(d["delivery_id"]),
        "funnel": _funnel_counts(store, d["delivery_id"], req["as_of"]),
    }


def _definition_note(definition, report_id):
    """The signed definition of a final report, shortened to whole sentences (it explains why a count changed)."""
    if not definition:
        return ""
    if not any(m in definition.lower() for m in M.FINAL_MARKERS):
        return ""
    sentences, used = [], 0
    for s in re.split(r"(?<=[.!?])\s+", definition.strip()):
        if used + len(s) > 260 or len(sentences) >= 2:
            break
        sentences.append(s.strip())
        used += len(s)
    return " " + " ".join(sentences) if sentences else ""


def _placement(store, scope, ad_id, deliveries, req):
    ad = store.ad(ad_id) or {}
    recs = [_delivery_record(store, d, req) for d in deliveries]
    outcome = M.pool_outcome(recs) if recs else {"value": None, "status": "unavailable", "settles_on": None}
    secondary = M.pool_secondary(recs) if recs else {"value": None, "status": "unavailable", "numerator": None,
                                                     "denominator": None, "window_days": None, "settles_on": None}
    spend = sum(r["spend_usd"] for r in recs)
    cpo = round(spend / outcome["value"], 2) if outcome["status"] == "confirmed" and outcome["value"] else None
    current, superseded, future = M.current_ad_limit(store.ad_limit_rows(scope["scope_id"], ad_id), req["as_of"])
    return {
        "ad_id": ad_id,
        "scope_id": scope["scope_id"],
        "region": region_of(scope),
        "eligible": scope["eligible"] == 1,
        "scope_cap": scope["max_spend_usd"],
        "scope": scope,
        "ad": ad,
        "as_of": req["as_of"],
        "deliveries": recs,
        "spend_usd": spend,
        "impressions": sum(r["impressions"] or 0 for r in recs),
        "clicks": sum(r["clicks"] or 0 for r in recs),
        "interactions": sum(r["interactions"] or 0 for r in recs),
        "video_starts": sum(r["video_starts"] or 0 for r in recs),
        "outcome": outcome,
        "secondary": secondary,
        "cpo": cpo,
        "ad_limit": {"current": current, "superseded": superseded, "future": future},
        "secondary_pass": secondary["status"] == "confirmed" and M.meets_limit(secondary["value"], req["secondary_operator"], float(req["secondary_limit_pct"])) is True,
    }


def build_pack(store, req):
    as_of = req["as_of"]
    scopes = store.scopes(req["case_id"])
    placements = []
    for s in scopes:
        grouped = OrderedDict()
        for d in store.deliveries(s["scope_id"]):
            grouped.setdefault(d["ad_id"], []).append(d)
        ad_ids = list(grouped)
        for row in store.tables["ad_limits"]:
            if row["scope_id"] == s["scope_id"] and row["ad_id"] not in ad_ids:
                ad_ids.append(row["ad_id"])
        for ad_id in ad_ids:
            placements.append(_placement(store, s, ad_id, grouped.get(ad_id, []), req))

    # Completed comparisons whose arms run on this case's deliveries.
    tests = []
    for cid in store.ab_tests_for_case(req["case_id"]):
        arms = []
        for a in store.ab_test(cid):
            d = store.delivery(a["delivery_id"])
            rec = _delivery_record(store, d, req) if d else None
            scope = store.scope(d["scope_id"]) if d else None
            arms.append({"arm_id": a["arm_id"], "delivery_id": a["delivery_id"], "ad_id": d["ad_id"] if d else None,
                         "region": region_of(scope) if scope else None, "language": (scope or {}).get("language"),
                         "record": rec,
                         "assignment_method": a["assignment_method"], "changed_element": a["changed_element"],
                         "held_fixed": a["held_fixed"]})
        tests.append({"comparison_id": cid, "reported_on": store.ab_test(cid)[0]["reported_on"], "arms": arms})

    # Deliveries the question points at by id (peer extracts, past reports).
    mentioned = []
    for did in sorted(set(re.findall(r"delivery_\d+", req["question"]))):
        d = store.delivery(did)
        if not d:
            mentioned.append({"delivery_id": did, "missing": True})
            continue
        scope = store.scope(d["scope_id"])
        ad = store.ad(d["ad_id"]) or {}
        mentioned.append({"delivery_id": did, "ad_id": d["ad_id"], "scope_id": d["scope_id"], "region": region_of(scope),
                          "eligible": scope["eligible"] == 1, "in_case_scopes": any(s["scope_id"] == d["scope_id"] for s in scopes),
                          "ad_source": ad.get("ad_source"), "record": _delivery_record(store, d, req)})
    return {"case_id": req["case_id"], "campaign_id": req["campaign_id"], "as_of": as_of, "req": req,
            "brief": store.brief(req["campaign_id"]), "scopes": scopes, "placements": placements,
            "ab_tests": tests, "mentioned_deliveries": mentioned,
            "mentioned_ads": sorted(set(re.findall(r"ad_\d+", req["question"])))}


def eligible_placements(pack):
    return [p for p in pack["placements"] if p["eligible"]]


def secondary_limit(req):
    return float(req["secondary_limit_pct"]) if req.get("secondary_limit_pct") not in (None, "") else None


def exclusion_reason(p, req):
    """Why a placement cannot be funded today, or None when it is a live candidate."""
    if p["outcome"]["status"] == "pending":
        return "qualifying outcome is pending"
    if p["outcome"]["status"] == "unavailable" or not p["outcome"]["value"]:
        return "no confirmed qualifying outcome"
    if p["secondary"]["status"] == "pending":
        return "secondary metric is pending"
    if p["secondary"]["status"] != "confirmed":
        return "secondary metric unavailable"
    if not p["secondary_pass"]:
        return "secondary metric misses the limit"
    if p["scope_cap"] is not None and p["scope_cap"] <= 0:
        return "scope spend cap is zero"
    limit = p["ad_limit"]["current"]
    if limit is not None and (limit["max_spend_usd"] or 0) <= 0:
        return "ad limit is zero"
    return None


# ---------------------------------------------------------------------------
# Evidence catalog
# ---------------------------------------------------------------------------
def build_catalog(store, pack):
    req = pack["req"]
    cat = OrderedDict()

    def add(source_id, detail, kind, key=None):
        if source_id and source_id not in cat:
            cat[source_id] = {"source_id": source_id, "detail": detail, "kind": kind, "key": key or source_id}

    add(req["case_id"], f"{objective_sentence(req)} The budget is {money(float(req['budget_usd']))} and the evidence cutoff is {M.fmt_date(req['as_of'])}.", "case")
    for p in pack["placements"]:
        s = p["scope"]
        cap = "no scope spend cap" if p["scope_cap"] is None else f"Spend cap {money(p['scope_cap'])}"
        if p["eligible"]:
            add(s["scope_id"], f"Eligible placement in {p['region']}. {cap}.", "scope")
        else:
            add(s["scope_id"], f"{p['region']} is not an eligible placement for this request.", "scope")
        for r in p["deliveries"]:
            o = r["outcome"]
            if o["report_id"]:
                if o["status"] == "pending":
                    add(o["report_id"], f"{p['region']} qualifying outcome for {p['ad_id']} is pending. Expected {M.fmt_date(o['settles_on'])}.", "outcome")
                else:
                    definition = _definition_note(o.get("definition"), o["report_id"])
                    add(o["report_id"], f"{p['region']} qualifying outcome report for {p['ad_id']}: {num(o['value'])} confirmed.{definition}", "outcome")
            # rows that are visible at the cutoff but are not the qualifying outcome: earlier funnel
            # counts, dashboard exports, and snapshots that a signed review replaced
            for row in store.outcome_rows(r["delivery_id"]):
                if (row["reported_on"] or "") > req["as_of"] or row["report_id"] == o["report_id"]:
                    continue
                kind = M.classify_outcome(row)
                if (row["stage"] or "") == "funnel" or kind == "decoy":
                    label = M.metric_label(M.humanize(row["event"]))
                    note = "recorded before verification; it is not the qualifying outcome" if (row["stage"] or "") == "funnel" \
                        else "an operational export; it is not a confirmed qualifying outcome"
                    add(row["report_id"], f"{label} for {p['ad_id']} in {p['region']}: {num(row['count'])} {note}.", "funnel" if (row["stage"] or "") == "funnel" else "decoy")
                elif any(s["report_id"] == row["report_id"] for s in o["superseded"]):
                    state = num(o["value"]) if o["value"] is not None else "pending"
                    add(row["report_id"], f"Cumulative snapshot for {p['ad_id']} in {p['region']}: {num(row['count'])}, replaced by {o['report_id']} ({state}) after the signed review.", "snapshot")
            sec = r["secondary"]
            if sec["report_id"]:
                if sec["status"] == "pending":
                    add(sec["report_id"], f"{M.metric_label(req['secondary_metric'])} is pending. Expected {M.fmt_date(sec['settles_on'])}.", "secondary")
                elif sec["status"] == "confirmed":
                    add(sec["report_id"], f"{M.metric_label(req['secondary_metric'])} was {num(sec['numerator'])} of {num(sec['denominator'])} over {sec['window_days']} days.", "secondary")
            add(r["delivery_id"], f"{p['ad_id']} ran in {p['region']} on {M.fmt_date(r['delivery_date'])}. {money(r['spend_usd'])} spent, {num(r['impressions'])} impressions, {num(r['clicks'])} clicks.", "delivery")
            for seg in r["segments"]:
                add(seg["segment_report_id"], f"{p['ad_id']} played {M.ts(seg['segment_start_ms'])}–{M.ts(seg['segment_end_ms'])} in {r['delivery_id']}: {num(seg['playbacks_at_start'])} playbacks at the segment start, {num(seg['cta_clicks'])} CTA clicks.", "video-segment")
        lim = p["ad_limit"]
        for l in [lim["current"]] + lim["superseded"] + lim["future"]:
            if l:
                when = "in force" if l is lim["current"] else ("superseded" if l in lim["superseded"] else "not yet in force")
                add(l["limit_id"], f"Ad limit for {p['ad_id']} in {p['region']} ({when} at the cutoff): {money(l['max_spend_usd'])}. {l['reason']}", "ad-limit")
        if p["ad"]:
            add(p["ad_id"], f"{p['ad'].get('brand')} ad copy, CTA, and linked creative.", "ad")
            # the wording itself, for requests that ask what the ads say
            if p["ad"].get("ad_copy") and p["ad_id"] in cat:
                kind = "video" if str(p["ad"].get("media_path") or "").lower().endswith((".mp4", ".mov", ".webm", ".m4v")) else "image"
                cat[p["ad_id"]]["detail"] = (f"{p['ad'].get('brand')} ad {p['ad_id']}. Copy: “{str(p['ad']['ad_copy']).strip()}” "
                                             f"CTA: “{str(p['ad'].get('cta') or '').strip()}”. Linked {kind}: "
                                             f"{os.path.basename(str(p['ad'].get('media_path') or ''))}.")
    for t in pack["ab_tests"]:
        add(t["comparison_id"], f"Completed comparison with arms {', '.join(a['arm_id'] for a in t['arms'])}.", "ab-test")
    for m in pack["mentioned_deliveries"]:
        if m.get("missing"):
            continue
        if m["delivery_id"] not in cat:
            r = m["record"]
            add(m["delivery_id"], f"{m['ad_id']} ran in {m['region']} on {M.fmt_date(r['delivery_date'])} and spent {money(r['spend_usd'])}.", "delivery")
    for t in pack["ab_tests"]:
        for a in t["arms"]:
            if a.get("ad_id") and a["ad_id"] not in cat and store.ad(a["ad_id"]):
                add(a["ad_id"], f"{store.ad(a['ad_id']).get('brand')} ad copy, CTA, and linked creative.", "ad")
    return list(cat.values())
