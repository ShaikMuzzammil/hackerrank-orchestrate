"""The two model-driven steps of the agent: reading the request and explaining the plan.

**Interpret.** The language model reads one request together with the evidence
that was visible at its cutoff and returns a *directive*: the family of
decision (standard allocation, reservation blocks, fixed booking options,
creative review, peer benchmark, test feasibility, new creative) and every
explicit rule of the question. The model is told not to calculate and to copy
numbers, dates and ids verbatim. Code then checks that each value really
appears in the material the model was shown (:func:`ground`); anything else is
dropped and the model is asked once to correct its answer.

**Inspect.** When eligibility depends on what viewers saw, the vision model
checks the served creative (the image, an approved crop, or the played window
of a video sampled into frames) against the signed requirement.

**Explain.** The language model chooses citations and writes the rationale,
the proposed comparisons and the creative recommendations. Code validates
every citation, id and number against the evidence pack (:func:`validate_draft`),
asks for one repair, and replaces whatever is still unsupported with the
deterministic rendering. The model never computes or changes the plan.
"""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
from datetime import date, timedelta

from agent import vision
from agent.prompts import fill, load
from tools import metrics as M
from tools import report as R
from tools.evidence import money, num, objective_sentence, secondary_limit
from tools.planner import unit_value

FAMILIES = ("standard", "blocks", "fixed_options", "creative_review", "peer_benchmark", "test_feasibility", "new_creative")
ASKS = ("comparison", "creative", "new_creative", "benchmark", "test_feasibility", "funnel_gap", "credit_claim",
        "language_check", "sensitivity", "draft_question")
# directive fields that change the allocation; only problems with these justify a second intake call
PLAN_RULES = {"min_confirmed_outcomes", "per_ad_value", "shared_caps", "focus_ads", "focus_regions", "excluded_ads",
              "block", "fixed", "worst_case"}
NUM_RE = re.compile(r"-?\d[\d,]*\.?\d*")
ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*_\d+")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def numbers_in(text):
    """The set of numeric values that appear in a text (ids such as ad_139 are ignored; an ISO date is one date)."""
    out = set()
    for m in NUM_RE.finditer(ID_RE.sub(" ", re.sub(r"\d{4}-\d{2}-\d{2}", " ", text or ""))):
        try:
            out.add(round(float(m.group(0).replace(",", "")), 4))
        except ValueError:
            continue
    return out


def _list(value, limit=16):
    if value is None:
        return []
    if isinstance(value, (str, int, float, bool)):
        value = [value]
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, (list, tuple)):
        return []
    return [v for v in value if v not in (None, "", {}, [])][:limit]


def _str_list(value, limit=8):
    return [str(v).strip()[:200] for v in _list(value, limit) if str(v).strip()]


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", "").replace("$", "").strip())
        except ValueError:
            return None
    return None


def _int(value):
    n = _number(value)
    return int(round(n)) if n is not None else None


def _iso_date(value):
    value = str(value or "").strip()
    return value if ISO_DATE_RE.match(value) else None


def _text(value, limit=400):
    return str(value or "").strip()[:limit]


def blank_directive():
    return {"family": "standard", "goal_summary": "", "rules": [], "min_confirmed_outcomes": None,
            "per_ad_value": {}, "shared_caps": [], "focus_ads": [], "focus_regions": [], "excluded_ads": [],
            "blocks": [], "fixed_options": [], "worst_case": None, "test_slot": None, "creative_checks": [],
            "crop": None, "conditional_followup": None, "peer_reference": None, "describe_ads": [], "asks": {},
            # filled by the deterministic reader (agent/reader.py); the model is not asked for them
            "test_slots": [], "slot_rule": None, "extra_audits": [], "per_market_limit": None}


def known_ad_ids(store, pack):
    ids = {p["ad_id"] for p in pack["placements"]} | set(pack.get("mentioned_ads") or [])
    ids |= {a["ad_id"] for a in store.ads_for_campaign(pack["campaign_id"])}
    return {i for i in ids if store.ad(i)}


# ---------------------------------------------------------------------------
# how the evidence is shown to the models
# ---------------------------------------------------------------------------
def _limit_text(req, s):
    label = M.metric_label(req["secondary_metric"])
    report = s.get("report_id")
    if not report:
        return f"{label}: no report"
    if s["status"] == "pending":
        return f"{label} pending ({report}, expected {M.fmt_date(s['settles_on'])})"
    if s["status"] != "confirmed":
        return f"{label} unavailable ({report})"
    ok = M.meets_limit(s["value"], req["secondary_operator"], secondary_limit(req))
    bound = "at or below" if req["secondary_operator"] == "<=" else "at or above"
    return (f"{label} {s['value']:.2f}% = {num(s['numerator'])} of {num(s['denominator'])} over {s['window_days']} days "
            f"({report}), {'passing' if ok else 'failing'} the {bound} {secondary_limit(req):g}% rule")


def _delivery_text(r, req):
    o = r["outcome"]
    if not o["report_id"]:
        out = "no qualifying outcome report"
    elif o["status"] == "pending":
        out = f"qualifying outcome pending ({o['report_id']}, expected {M.fmt_date(o['settles_on'])})"
    else:
        out = f"{num(o['value'])} qualifying outcomes ({o['report_id']})"
        if o["superseded"]:
            out += ", replacing " + ", ".join(f"{s['report_id']} = {num(s['value'])}" for s in o["superseded"])
    text = (f"{r['delivery_id']} on {r['delivery_date']}: {money(r['spend_usd'])} spent, {num(r['impressions'])} impressions, "
            f"{num(r['clicks'])} clicks; {out}; {_limit_text(req, r['secondary'])}")
    window = vision.played_window(r["segments"])
    if window:
        text += f"; video played {M.ts(window[0])}–{M.ts(window[1])} of the linked file ({', '.join(s['segment_report_id'] for s in r['segments'])})"
    return text


def _delivery_brief(r, req):
    """The state of one delivery in a few words; the figures themselves stay in the tools."""
    o = r["outcome"]
    if not o["report_id"]:
        out = "no outcome report"
    elif o["status"] == "pending":
        out = f"outcome pending ({o['report_id']})"
    else:
        out = f"{num(o['value'])} outcomes"
        if o["superseded"]:
            out += ", replaces " + ", ".join(s["report_id"] for s in o["superseded"])
    s = r["secondary"]
    label = M.metric_label(req["secondary_metric"]).lower()
    if not s.get("report_id"):
        sec = f"{label}: no report"
    elif s["status"] == "pending":
        sec = f"{label} pending ({s.get('report_id')})"
    elif s["status"] != "confirmed":
        sec = f"{label} unavailable"
    else:
        ok = M.meets_limit(s["value"], req["secondary_operator"], secondary_limit(req))
        sec = f"{label} {'passing' if ok else 'failing'}"
    text = f"{r['delivery_id']} {r['delivery_date']}: {out}; {sec}"
    window = vision.played_window(r["segments"])
    if window:
        text += f"; video played {M.ts(window[0])}-{M.ts(window[1])}"
    return text


def _placement_lines(pack):
    """One compact line per placement.

    The request analyst only has to understand what the question asks for; spend,
    outcome and rate arithmetic is done by the tools, so the full history is not
    repeated here (it would cost about a third of every intake call).
    """
    req = pack["req"]
    lines = []
    ordered = [p for p in pack["placements"] if p["eligible"]] + [p for p in pack["placements"] if not p["eligible"]]
    for p in ordered:
        ad = p["ad"] or {}
        head = (f"- {p['ad_id']} in {p['region']} ({p['scope_id']}, {'eligible' if p['eligible'] else 'NOT eligible'}, "
                f"scope cap {money(p['scope_cap'])})")
        if not p["deliveries"]:
            lines.append(head + ": no delivery history in this placement")
            continue
        body = "; ".join(_delivery_brief(r, req) for r in p["deliveries"])
        pooled = ""
        if len(p["deliveries"]) > 1:
            o, s = p["outcome"], p["secondary"]
            pooled = (f". Combined at the cutoff: {num(o['value']) if o['value'] is not None else 'no confirmed'} outcomes "
                      f"on {money(p['spend_usd'])}")
            if p["cpo"]:
                pooled += f" = {money(p['cpo'])} per outcome"
            if s["status"] == "confirmed":
                pooled += f"; {M.metric_label(req['secondary_metric'])} {s['value']:.2f}%"
        medium = "video" if any(r["segments"] for r in p["deliveries"]) else ("image" if ad.get("media_path") else "copy only")
        lines.append(head + f" [{ad.get('brand')}, {ad.get('ad_source')}, {medium}]: " + body + pooled)
    return "\n".join(lines) or "(no placements)"


def _limit_lines(pack):
    lines = []
    for p in pack["placements"]:
        lim = p["ad_limit"]
        rows = [(lim["current"], "in force")] + [(x, "superseded") for x in lim["superseded"]] + [(x, "not yet in force") for x in lim["future"]]
        for row, state in rows:
            if row:
                lines.append(f"- {row['limit_id']} · {p['ad_id']} in {p['region']} · {state} · cap {money(row['max_spend_usd'])} · "
                             f"effective {row['effective_on']} · reported {row['reported_on']}: {row['reason']}")
    return "\n".join(lines) or "(no ad limits)"


def _arm_text(a, req):
    o, s = a["outcome"], a["secondary"]
    if o["status"] == "confirmed" and o["value"]:
        res = f"{num(o['value'])} outcomes on {money(a['spend_usd'])}" + (f" ({money(a['cpo'])} each)" if a["cpo"] else "")
    elif o["status"] == "pending":
        res = f"outcome pending (expected {M.fmt_date(o['settles_on'])})"
    else:
        res = "no confirmed outcome"
    return f"{a['arm_id']} = {', '.join(a['delivery_ids'])} ({', '.join(a['ad_ids'])}, {a['region']}): {res}; {_limit_text(req, s)}"


def _test_lines(pack):
    req = pack["req"]
    lines = []
    for t in R.arm_table(pack):
        first = t["arms"][0] if t["arms"] else {}
        lines.append(f"- {t['comparison_id']} (reported {t['reported_on']}): " + "; ".join(_arm_text(a, req) for a in t["arms"])
                     + f". Changed between arms: {first.get('changed_element')}. Held fixed: {first.get('held_fixed')}. "
                       f"Assignment: {first.get('assignment_method')}.")
    return "\n".join(lines) or "(no completed comparisons)"


def _named_lines(store, pack):
    req = pack["req"]
    lines = []
    for m in pack.get("mentioned_deliveries") or []:
        if m.get("missing"):
            lines.append(f"- {m['delivery_id']}: not found in the delivery report")
            continue
        ad = store.ad(m["ad_id"]) or {}
        lines.append(f"- {m['delivery_id']}: {_delivery_text(m['record'], req)}; placement {'eligible' if m['eligible'] else 'NOT eligible'}; "
                     f"{'inside' if m['in_case_scopes'] else 'outside'} the placements of this case; ad source {ad.get('ad_source')} "
                     f"(brand {ad.get('brand')})")
    for ad_id in pack.get("mentioned_ads") or []:
        ad = store.ad(ad_id)
        if ad:
            lines.append(f"- {ad_id}: {ad.get('brand')} ad (source {ad.get('ad_source')}); copy: {json.dumps(ad.get('ad_copy') or '')}; "
                         f"CTA: {json.dumps(ad.get('cta') or '')}; media file: {ad.get('media_path') or 'none'}")
    return "\n".join(lines) or "(none)"


def directive_view(store, pack):
    """The sections of the request-analyst prompt."""
    req = pack["req"]
    return {
        "case_id": req["case_id"], "campaign_id": req["campaign_id"],
        "objective": objective_sentence(req), "success_event": M.humanize(req["success_event"]),
        "secondary_metric": M.metric_label(req["secondary_metric"]), "operator": req["secondary_operator"],
        "limit": secondary_limit(req), "budget": req["budget_usd"],
        "value": req.get("outcome_value_usd") if req.get("outcome_value_usd") not in (None, "") else "not stated",
        "incentive": req.get("incentive_cost_usd") if req.get("incentive_cost_usd") not in (None, "") else 0,
        "as_of": req["as_of"], "deadline": req.get("decision_deadline") or "not stated",
        "question": req["question"], "brief": (pack["brief"].get("raw") or "(no client brief)")[:3000],
        "limits": _limit_lines(pack), "placements": _placement_lines(pack), "tests": _test_lines(pack),
        "named": _named_lines(store, pack),
    }


# ---------------------------------------------------------------------------
# interpret: directive -> normalized -> grounded -> cross-checked
# ---------------------------------------------------------------------------
def normalize(obj, known_ads, trace=None):
    """Coerce the model's JSON into a directive with known types (no validation of values yet)."""
    d = blank_directive()
    if not isinstance(obj, dict):
        if trace is not None:
            trace.setdefault("notes", []).append("intake returned no JSON object; the minimal directive is used")
        return d
    family = str(obj.get("family") or "standard").strip().lower()
    if family not in FAMILIES:
        if trace is not None and family:
            trace.setdefault("notes", []).append(f"unknown family {family!r} treated as standard")
        family = "standard"
    d["family"] = family
    d["goal_summary"] = _text(obj.get("goal_summary"))
    d["rules"] = [_text(r) for r in _list(obj.get("rules"), 14)]
    d["min_confirmed_outcomes"] = _int(obj.get("min_confirmed_outcomes"))
    per_ad = obj.get("per_ad_value")
    for ad, v in per_ad.items() if isinstance(per_ad, dict) else []:
        n = _number(v)
        if n is not None:
            d["per_ad_value"][str(ad)] = n
    for g in _list(obj.get("shared_caps")):
        if isinstance(g, dict):
            d["shared_caps"].append({"ads": _str_list(g.get("ads"), 6), "cap_usd": _number(g.get("cap_usd")),
                                     "effective_on": _iso_date(g.get("effective_on"))})
    for key in ("focus_ads", "excluded_ads", "describe_ads"):
        d[key] = _str_list(obj.get(key), 12)
    d["focus_regions"] = _str_list(obj.get("focus_regions"), 8)
    for b in _list(obj.get("blocks")):
        if isinstance(b, dict):
            d["blocks"].append({"ad_id": str(b.get("ad_id") or ""), "scope_id": str(b.get("scope_id") or ""), "price": _number(b.get("price"))})
    for o in _list(obj.get("fixed_options")):
        if not isinstance(o, dict):
            continue
        parts = []
        for part in _list(o.get("parts")):
            if isinstance(part, dict):
                parts.append({"ad_id": str(part.get("ad_id") or ""), "region": str(part.get("region") or ""),
                              "scope_id": str(part.get("scope_id") or ""), "spend": _number(part.get("spend")),
                              "outcomes": _number(part.get("outcomes")), "installs": _number(part.get("installs")) or 0,
                              "uninstalls": _number(part.get("uninstalls")) or 0})
        d["fixed_options"].append({"name": _text(o.get("name"), 80), "cost": _number(o.get("cost")), "parts": parts})
    w = obj.get("worst_case")
    if isinstance(w, dict):
        d["worst_case"] = {"ad_id": str(w.get("ad_id") or ""), "cohort": _number(w.get("cohort")), "adjudicated": _number(w.get("adjudicated")),
                           "unresolved": _number(w.get("unresolved")), "misroutes": _number(w.get("misroutes"))}
    t = obj.get("test_slot")
    if isinstance(t, dict):
        slot = {}
        for key in ("media_per_arm_usd", "setup_fee_usd", "required_per_arm", "assigned_per_arm_per_day"):
            n = _number(t.get(key))
            if n is not None:
                slot[key] = n
        for key in ("arms", "review_days"):
            n = _int(t.get(key))
            if n is not None:
                slot[key] = n
        for key in ("start_date", "result_deadline"):
            if _iso_date(t.get(key)):
                slot[key] = _iso_date(t.get(key))
        d["test_slot"] = slot or None
    for c in _list(obj.get("creative_checks")):
        if isinstance(c, dict):
            d["creative_checks"].append({"ad_id": str(c.get("ad_id") or ""), "scope_id": str(c.get("scope_id") or ""),
                                         "requirement": _text(c.get("requirement"), 600)})
    c = obj.get("crop")
    if isinstance(c, dict):
        d["crop"] = {"ads": _str_list(c.get("ads"), 6), "top_percent": _number(c.get("top_percent"))}
    f = obj.get("conditional_followup")
    if isinstance(f, dict):
        d["conditional_followup"] = {"ad_id": str(f.get("ad_id") or ""), "condition": _text(f.get("condition"), 300)}
    p = obj.get("peer_reference")
    if isinstance(p, dict):
        d["peer_reference"] = {"delivery_id": str(p.get("delivery_id") or ""), "purpose": _text(p.get("purpose"), 200)}
    if isinstance(obj.get("asks"), dict):
        d["asks"] = {k: bool(v) for k, v in obj["asks"].items() if k in ASKS}
    for key in ("test_slots", "extra_audits"):
        d[key] = [dict(x) for x in _list(obj.get(key), 8) if isinstance(x, dict)]
    for key in ("slot_rule", "per_market_limit"):
        if obj.get(key) is not None:
            d[key] = _number(obj[key]) if key == "per_market_limit" else _text(obj[key], 40)
    return d


def ground(d, sources, known_ads, pack=None, request=None):
    """Drop every directive value that is not copied from the material the model read. Returns the drop notes.

    ``sources`` is everything the model saw; ``request`` is the part that can state a rule (the question,
    the brief and the signed notes). Numbers of request rules must come from the latter, so a figure
    that merely occurs somewhere in the delivery history cannot be mistaken for a quoted price.
    """
    allowed = numbers_in(sources)
    quoted = numbers_in(request if request is not None else sources)
    dropped = []

    def num_ok(v):
        return v is not None and round(float(v), 4) in allowed

    def quoted_ok(v):
        return v is not None and round(float(v), 4) in quoted

    def ad_ok(a):
        return isinstance(a, str) and a in known_ads

    if d["min_confirmed_outcomes"] is not None and not quoted_ok(d["min_confirmed_outcomes"]):
        dropped.append(f"min_confirmed_outcomes={d['min_confirmed_outcomes']}")
        d["min_confirmed_outcomes"] = None
    kept = {}
    for ad, v in d["per_ad_value"].items():
        if ad_ok(ad) and quoted_ok(v):
            kept[ad] = v
        else:
            dropped.append(f"per_ad_value[{ad}]")
    d["per_ad_value"] = kept
    caps = []
    for g in d["shared_caps"]:
        if g["ads"] and all(ad_ok(a) for a in g["ads"]) and quoted_ok(g["cap_usd"]) and (g["effective_on"] is None or g["effective_on"] in request):
            caps.append(g)
        else:
            dropped.append("shared_caps entry")
    d["shared_caps"] = caps
    for key in ("focus_ads", "excluded_ads", "describe_ads"):
        bad = [a for a in d[key] if not ad_ok(a)]
        if bad:
            dropped.append(f"{key}{bad}")
        d[key] = [a for a in d[key] if ad_ok(a)]
    regions = {(s.get("region") or s.get("country") or "").lower() for s in pack["scopes"]} if pack else None
    if regions is not None:
        bad = [r for r in d["focus_regions"] if not any(r.lower() in x or x in r.lower() for x in regions if x)]
        if bad:
            dropped.append(f"focus_regions{bad}")
        d["focus_regions"] = [r for r in d["focus_regions"] if r not in bad]
    blocks = []
    for b in d["blocks"]:
        if ad_ok(b["ad_id"]) and quoted_ok(b["price"]):
            blocks.append(b)
        else:
            dropped.append(f"block {b['ad_id']}")
    d["blocks"] = blocks
    options = []
    by_region = {str(s.get("region") or s.get("country") or ""): s["scope_id"] for s in (pack["scopes"] if pack else [])}

    def scope_of(part):
        if part["scope_id"] in by_region.values():
            return part["scope_id"]
        for name, sid in by_region.items():
            if name and (name.lower() in part["region"].lower() or part["region"].lower() in name.lower()):
                return sid
        return None

    for o in d["fixed_options"]:
        ok, parts = bool(o["parts"]), []
        for part in o["parts"]:
            sid = scope_of(part) if pack else None
            figures = [part["spend"], part["outcomes"], part["installs"], part["uninstalls"]]
            if not (ad_ok(part["ad_id"]) and sid and all(quoted_ok(x) for x in figures)):
                ok = False
                break
            parts.append({**part, "scope_id": sid})
        if ok and (o["cost"] is None or quoted_ok(o["cost"])):
            options.append({"name": o["name"], "cost": o["cost"] if o["cost"] is not None else round(sum(p["spend"] for p in parts), 2), "parts": parts})
        else:
            dropped.append(f"fixed option {o['name']!r}")
    d["fixed_options"] = options
    w = d["worst_case"]
    if w is not None and not (ad_ok(w["ad_id"]) and all(quoted_ok(w[k]) for k in ("cohort", "adjudicated", "unresolved", "misroutes"))):
        dropped.append("worst_case")
        d["worst_case"] = None
    slot = d["test_slot"]
    if slot is not None:
        clean = {k: v for k, v in slot.items() if (v in request if isinstance(v, str) else quoted_ok(v))}
        if clean != slot:
            dropped.append("part of test_slot")
        d["test_slot"] = clean or None
    c = d["crop"]
    if c is not None:
        c["ads"] = [a for a in c["ads"] if ad_ok(a)]
        if c["top_percent"] is None or not quoted_ok(c["top_percent"]):
            dropped.append("crop")
            d["crop"] = None
    checks = []
    for chk in d["creative_checks"]:
        if ad_ok(chk["ad_id"]) and chk["requirement"]:
            checks.append(chk)
        else:
            dropped.append(f"creative check {chk['ad_id']}")
    d["creative_checks"] = checks
    f = d["conditional_followup"]
    if f is not None and not ad_ok(f["ad_id"]):
        dropped.append("conditional_followup")
        d["conditional_followup"] = None
    p = d["peer_reference"]
    if p is not None and p["delivery_id"] not in request:
        dropped.append("peer_reference")
        d["peer_reference"] = None
    return dropped


def fallback_directive(pack, store=None):
    """Directive read from the request by code alone (see :mod:`agent.reader`).

    Used when the request-analyst model cannot be reached. Every value is copied
    from the question or from a signed note in force at the cutoff, and the
    planner still computes everything else from the evidence pack.
    """
    from agent import reader
    if store is None:
        raise ValueError("fallback_directive needs the dataset store")
    return reader.read_request(store, pack)


def cross_check(d, store, pack, trace=None):
    """Reconcile the directive with the evidence so the planner never runs on an impossible directive."""
    notes = trace.setdefault("notes", []) if trace is not None else None

    def note(text):
        if notes is not None:
            notes.append(text)

    if d["family"] == "fixed_options" and not d["fixed_options"]:
        note("fixed_options family without usable options; planned as a standard allocation")
        d["family"] = "standard"
    if d["family"] == "blocks" and not d["blocks"] and not _has_booking_limit(pack):
        note("blocks family without a priced block; planned as a standard allocation")
        d["family"] = "standard"
    if d["family"] == "creative_review" and not d["creative_checks"]:
        for p in pack["placements"]:
            if p["eligible"] and store.media_path(p["ad_id"]):
                d["creative_checks"].append({"ad_id": p["ad_id"], "scope_id": p["scope_id"], "requirement": _signed_notes(p) or "the placement approval in the request"})
        note("creative_review family: checks were added for every eligible ad with media")
    w = d.get("worst_case")
    d["worst_cases"] = {}
    if w:
        limit = secondary_limit(pack["req"])
        cohort = w["cohort"]
        best = round(w["misroutes"] / cohort * 100, 2)
        worst = round((w["misroutes"] + w["unresolved"]) / cohort * 100, 2)
        tolerated = max(0, math.floor(limit / 100 * cohort - w["misroutes"] + 1e-9))
        d["worst_cases"][w["ad_id"]] = {"cohort": cohort, "adjudicated": w["adjudicated"], "unresolved": w["unresolved"],
                                        "misroutes": w["misroutes"], "best_pct": best, "worst_pct": worst,
                                        "tolerated": tolerated, "passes": worst <= limit + 1e-9, "limit": limit}
    return d


def _has_booking_limit(pack):
    for p in pack["placements"]:
        reasons = [x["reason"] or "" for x in [p["ad_limit"]["current"]] + p["ad_limit"]["superseded"] + p["ad_limit"]["future"] if x]
        if any("booking" in r.lower() or "reservation" in r.lower() for r in reasons):
            return True
    return False


def interpret(llm, store, pack, trace):
    """Read one request into a grounded directive, with one corrective retry when values are unsupported."""
    view = directive_view(store, pack)
    system, user = load("intake_system"), fill(load("intake_user"), **view)
    request = "\n".join(str(view[k]) for k in ("case_id", "campaign_id", "objective", "question", "brief", "limits", "named") if k in view)
    sources = "\n".join(str(v) for v in view.values())
    known = known_ad_ids(store, pack)
    first, _raw = llm.chat_json(system, user, tag="intake")
    directive = normalize(first, known, trace)
    dropped = ground(directive, sources, known, pack, request)
    if dropped and PLAN_RULES & {d.split("=")[0].split("[")[0].split(" ")[0] for d in dropped} and isinstance(first, dict):
        retry = (user + "\n\nYour previous directive was:\n" + json.dumps(first, ensure_ascii=False)[:5000]
                 + "\n\nThese values are not copied verbatim from the material above, so they were dropped: " + "; ".join(dropped)
                 + ".\nReturn the complete directive again, copying every number, date and id exactly from the request or the notes, or use null.")
        second, _raw = llm.chat_json(system, retry, tag="intake:repair")
        candidate = normalize(second, known, trace)
        dropped2 = ground(candidate, sources, known, pack, request)
        if len(dropped2) <= len(dropped):
            directive, dropped = candidate, dropped2
    cross_check(directive, store, pack, trace)
    trace["directive"] = directive
    if dropped:
        trace.setdefault("dropped_rules", []).extend(dropped)
    return directive


# ---------------------------------------------------------------------------
# inspect: creative checks with the vision model
# ---------------------------------------------------------------------------
def _placement_for(pack, ad_id, scope_id=None):
    cands = [p for p in pack["placements"] if p["ad_id"] == ad_id and (not scope_id or p["scope_id"] == scope_id)]
    return (next((p for p in cands if p["eligible"]), None) or (cands[0] if cands else None))


def _signed_notes(p):
    lim = p["ad_limit"]
    return "\n".join(x["reason"] for x in [lim["current"]] + lim["superseded"] if x and x["reason"])


def _played_window(p):
    """The played window of the latest delivery of the placement that has segment reports."""
    for r in sorted(p["deliveries"], key=lambda r: (r["delivery_date"], r["delivery_id"]), reverse=True):
        window = vision.played_window(r["segments"])
        if window:
            return window
    return None


def _slot_limit(requirement):
    m = re.search(r"maximum (\d+(?:\.\d+)?)[ -]second", requirement or "", re.I)
    return float(m.group(1)) if m else None


def _crop_top(image_path, percent, work_dir):
    from PIL import Image
    im = Image.open(image_path).convert("RGB")
    w, h = im.size
    target = os.path.join(tempfile.mkdtemp(prefix="crop_", dir=work_dir), "crop.jpg")
    im.crop((0, 0, w, max(1, int(round(h * percent / 100.0))))).save(target, "JPEG", quality=90)
    return target


def _verdict(ad_id, p, out, requirement):
    answer = out["answer"] if isinstance(out["answer"], dict) else {}
    compliant = answer.get("compliant")
    if not isinstance(compliant, bool):
        compliant = None
    shots = [s for s in _list(answer.get("shots"), 12) if isinstance(s, dict)]
    verdict = {"ad_id": ad_id, "scope_id": p["scope_id"], "compliant": compliant, "evidence": _text(answer.get("evidence")),
               "reference": out.get("reference"), "reason": _text(answer.get("reason")), "shots": shots}
    # the same inspection also describes the creative, so a separate description call is not needed
    verdict["_describe"] = {"ad_id": ad_id, "reference": out.get("reference"), "summary": _text(answer.get("summary")),
                            "notable_details": _str_list(answer.get("notable_details"), 6), "shots": shots}
    limit = _slot_limit(requirement)
    window = out.get("window")
    if limit is not None and window and (window[1] - window[0]) / 1000.0 > limit + 0.05:
        verdict["compliant"] = False
        verdict["reason"] = f"the footage that played lasts {(window[1] - window[0]) / 1000.0:.1f} seconds, longer than the {limit:g}-second slot"
    return verdict


def _check_one(llm, store, pack, chk, crop=None, tag="creative-check"):
    """Run one compliance check. ``crop`` = (path, percent) to test an approved crop instead of the full image."""
    p = _placement_for(pack, chk["ad_id"], chk.get("scope_id"))
    if p is None:
        return None
    ad = p["ad"] or {}
    question = vision.compliance_question(chk["requirement"], ad.get("ad_copy"), ad.get("cta"))
    notes = _signed_notes(p)
    if notes:
        question += "\n\nSigned notes for this placement (verbatim):\n" + notes
    if crop:
        question += f"\n\nThe attached image is the approved crop: only the top {crop[1]:g}% of the full creative is displayed."
    media = crop[0] if crop else store.media_path(chk["ad_id"])
    window = _played_window(p) if not crop else None
    out = vision.inspect_creative(llm, media, question, window=window, work_dir=llm.work_dir, tag=tag)
    out["window"] = window
    return _verdict(chk["ad_id"], p, out, chk["requirement"])


def inspect_creatives(llm, store, pack, directive, trace):
    """Compliance verdicts and creative descriptions needed by the decision. Fills the directive in place."""
    # a retried request keeps the verdicts an earlier pass already obtained from the vision model
    verdicts = {k: v for k, v in (directive.get("creative_verdicts") or {}).items() if v.get("compliant") is not None}
    descriptions = dict(directive.get("creative_descriptions") or {})
    crop = directive.get("crop") or {}
    for chk in directive.get("creative_checks") or []:
        ad_id = chk["ad_id"]
        if ad_id in verdicts or not store.ad(ad_id):
            continue
        verdict = _check_one(llm, store, pack, chk, tag="creative-check")
        if verdict is None:
            continue
        verdict["with_crop"] = False
        if verdict["compliant"] is False and crop and store.media_path(ad_id) and not vision.is_video(store.media_path(ad_id)) \
                and (not crop.get("ads") or ad_id in crop["ads"]):
            cropped = _crop_top(store.media_path(ad_id), crop["top_percent"], llm.work_dir)
            second = _check_one(llm, store, pack, chk, crop=(cropped, crop["top_percent"]), tag="creative-check:crop")
            if second is not None and second["compliant"] is True:
                second["with_crop"] = True
                second["evidence"] = f"With only the top {crop['top_percent']:g}% of the image displayed: {second['evidence']}"
                # the description stays that of the full creative
                second["_describe"] = verdict.get("_describe") or second.get("_describe")
                verdict = second
        verdicts[ad_id] = verdict
    directive["creative_verdicts"] = verdicts
    for ad_id in ads_to_describe(store, pack, directive):
        # one inspection answers both questions for a creative that was also checked
        found = verdicts[ad_id].pop("_describe", None) if ad_id in verdicts else None
        if found and found["summary"]:
            descriptions[ad_id] = found
        elif ad_id not in descriptions:
            descriptions[ad_id] = _describe_ad(llm, store, pack, ad_id)
    for v in verdicts.values():
        v.pop("_describe", None)
    directive["creative_descriptions"] = descriptions
    return verdicts


def ads_to_describe(store, pack, directive):
    """Creatives the question asks to review or borrow from (no compliance decision needed)."""
    ids = [a for a in directive.get("describe_ads") or [] if store.media_path(a)]
    if directive.get("family") == "new_creative" or directive.get("asks", {}).get("new_creative"):
        ids += [a["ad_id"] for a in store.ads_for_campaign(pack["campaign_id"]) if a.get("media_path")]
    if directive.get("asks", {}).get("benchmark") or directive.get("peer_reference"):
        for m in pack.get("mentioned_deliveries") or []:
            ad = store.ad(m.get("ad_id")) or {}
            if ad.get("ad_source") == "peer" and store.media_path(m.get("ad_id")):
                ids.append(m["ad_id"])
    arms = []
    if directive.get("asks", {}).get("comparison") or directive.get("asks", {}).get("credit_claim"):
        # a finished study whose record does not say what changed: describe each arm's served creative
        for t in pack.get("ab_tests") or []:
            if (t.get("reported_on") or "") > pack["req"]["as_of"]:
                continue
            notes = " ".join(str(a.get("changed_element") or "") for a in t.get("arms") or [])
            if re.search(r"changed the presentation|verify the treatment", notes, re.I):
                for a in t.get("arms") or []:
                    ad_id = a.get("ad_id")
                    if ad_id and store.media_path(ad_id) and ad_id not in arms:
                        arms.append(ad_id)
    out = []
    for ad_id in ids:
        if ad_id not in out and ad_id not in (directive.get("creative_verdicts") or {}):
            out.append(ad_id)
    # the arms are described even when the same creative was also checked for a placement requirement:
    # the two questions differ (what the viewer sees versus whether a requirement is met)
    out += [ad_id for ad_id in arms[:2] if ad_id not in out]
    return out[:5]


def _describe_ad(llm, store, pack, ad_id):
    media = store.media_path(ad_id)
    window = None
    for d in store.deliveries_by_ad.get(ad_id, []):
        window = vision.played_window(store.video_segments(d["delivery_id"]))
        if window:
            break
    out = vision.inspect_creative(llm, media, vision.describe_question(), window=window, work_dir=llm.work_dir, tag="creative-describe")
    answer = out["answer"] if isinstance(out["answer"], dict) else {}
    return {"ad_id": ad_id, "reference": out.get("reference"), "summary": _text(answer.get("summary")),
            "notable_details": _str_list(answer.get("notable_details"), 6), "shots": [s for s in _list(answer.get("shots"), 12) if isinstance(s, dict)]}


_SCRIPTS = {"telugu": "\u0c00-\u0c7f", "kannada": "\u0c80-\u0cff", "tamil": "\u0b80-\u0bff", "malayalam": "\u0d00-\u0d7f",
            "marathi": "\u0900-\u097f", "hindi": "\u0900-\u097f", "bengali": "\u0980-\u09ff", "gujarati": "\u0a80-\u0aff"}
_MEDIA_WORDS = r"storefront|image|still|video|footage|visual|on screen|visible|shot|shown|shows|render|artwork|cover"


def offline_verdicts(store, pack, directive):
    """Compliance verdicts that need no vision model.

    A requirement about the language of the body copy is checked against the copy recorded in the ad
    catalog. Every other requirement concerns the served media; without an inspection it stays unverified
    and the placement is not funded.
    """
    verdicts = {}
    for chk in directive.get("creative_checks") or []:
        ad = store.ad(chk["ad_id"]) or {}
        copy = str(ad.get("ad_copy") or "")
        requirement = (chk.get("requirement") or "").lower()
        lang = next((name for name in _SCRIPTS if re.search(rf"\b{name}\b", requirement)), None)
        copy_only = lang and re.search(r"\b(?:body copy|copy|wording)\b", requirement) and not re.search(_MEDIA_WORDS, requirement)
        if copy_only:
            in_script = bool(re.search(f"[{_SCRIPTS[lang]}]", copy))
            state = "is written in" if in_script else "is not written in"
            verdicts[chk["ad_id"]] = {
                "ad_id": chk["ad_id"], "scope_id": chk.get("scope_id"), "compliant": in_script,
                "evidence": f"Catalog copy: “{copy[:200]}”", "reference": chk["ad_id"], "shots": [],
                "reason": f"the copy recorded in the ad catalog {state} {lang.title()}"}
        else:
            verdicts[chk["ad_id"]] = {"ad_id": chk["ad_id"], "scope_id": chk.get("scope_id"), "compliant": None, "evidence": None,
                                      "reference": None, "shots": [], "reason": "the served creative was not inspected"}
    if verdicts:
        directive["creative_verdicts"] = verdicts
    return verdicts


def needs_creative_check(directive, pack=None):
    return bool(directive.get("creative_checks")) or bool(directive.get("crop")) or bool(directive.get("describe_ads")) \
        or directive.get("family") == "new_creative" or bool(directive.get("asks", {}).get("new_creative")) \
        or bool(directive.get("asks", {}).get("benchmark")) or bool(directive.get("peer_reference"))


# ---------------------------------------------------------------------------
# test feasibility (arithmetic owned by code)
# ---------------------------------------------------------------------------
def evaluate_slot(slot, available):
    """Cost, budget fit, capacity and result date of one priced test slot."""
    arms = slot.get("arms") or 2
    media = slot.get("media_per_arm_usd")
    fee = slot.get("setup_fee_usd") or 0.0
    total = slot.get("total_cost_usd")
    cost = float(total) if total is not None else (media or 0.0) * arms + fee
    out = {"estimated_cost_usd": round(cost, 2), "available_for_test_usd": round(available, 2),
           "fits_budget": cost <= available + 1e-9, "arms": arms}
    if media is not None:
        out["media_per_arm_usd"] = media
    if fee:
        out["setup_fee_usd"] = fee
    if total is not None:
        out["total_cost_usd"] = float(total)
    if slot.get("name"):
        out["name"] = slot["name"]
    per_day, review = slot.get("assigned_per_arm_per_day"), slot.get("review_days") or 0
    if slot.get("start_date") and slot.get("required_per_arm") and per_day:
        # the start date is day zero: full delivery days first, then the full review days
        days = math.ceil(slot["required_per_arm"] / per_day - 1e-9)
        result = date.fromisoformat(slot["start_date"]) + timedelta(days=days + review)
        out.update({"start_date": slot["start_date"], "delivery_days": days, "review_days": review, "result_date": result.isoformat()})
        if slot.get("result_deadline"):
            out.update({"result_deadline": slot["result_deadline"], "fits_deadline": result.isoformat() <= slot["result_deadline"]})
    if slot.get("required_per_arm") is not None and slot.get("available_per_arm") is not None:
        out.update({"required_per_arm": slot["required_per_arm"], "available_per_arm": slot["available_per_arm"],
                    "capacity_ok": slot["available_per_arm"] >= slot["required_per_arm"]})
    out["ok"] = bool(out["fits_budget"] and out.get("fits_deadline", True) and out.get("capacity_ok", True))
    return out


def feasibility(directive, plan):
    """Cost, budget fit and result date of the test slot(s) the request prices."""
    asks = directive.get("asks") or {}
    slots = [s for s in (directive.get("test_slots") or []) if isinstance(s, dict) and s]
    if not slots and isinstance(directive.get("test_slot"), dict) and directive["test_slot"]:
        slots = [directive["test_slot"]]
    available = float(plan["unallocated_budget_usd"])
    if not slots:
        if not (asks.get("test_feasibility") or asks.get("test")):
            return None
        return {"available_for_test_usd": round(available, 2), "slots": []}
    evaluated = [evaluate_slot(s, available) for s in slots]
    working = [e for e in evaluated if e["ok"]]
    # among the slots that can run, the larger sample wins (the request's own rule when it offers a
    # choice); when none can run, the one that comes closest is reported and every slot is explained
    pool = working or evaluated
    best = max(pool, key=lambda e: (e.get("required_per_arm") or 0, -e["estimated_cost_usd"]))
    out = {k: v for k, v in best.items() if k != "ok"}
    if isinstance(slots[evaluated.index(best)], dict) and slots[evaluated.index(best)].get("ad_id"):
        # a slot quoted in the signed note of one placement belongs to that ad
        out["ad_id"] = slots[evaluated.index(best)]["ad_id"]
    out["available_for_test_usd"] = round(available, 2)
    out["slots"] = [{k: v for k, v in e.items() if k not in ("ok", "available_for_test_usd")} for e in evaluated]
    out["feasible"] = bool(working)
    return out


def _slot_text(e):
    """One sentence with the arithmetic of one slot; the model may only repeat these figures."""
    if e.get("total_cost_usd") is not None:
        cost = f"{money(e['total_cost_usd'])} in total"
    else:
        cost = f"{e['arms']} arms x {money(e.get('media_per_arm_usd') or 0)} of media" + (f" + {money(e['setup_fee_usd'])} setup" if e.get("setup_fee_usd") else "")
    name = f"{e['name']} slot: " if e.get("name") else "Test slot: "
    bits = [f"{name}{cost} = {money(e['estimated_cost_usd'])}, which {'fits' if e['fits_budget'] else 'does not fit'} the {money(e['available_for_test_usd'])} balance"]
    if "capacity_ok" in e:
        bits.append(f"{e['available_per_arm']} approved per arm against {e['required_per_arm']} required" if not e["capacity_ok"]
                    else f"capacity of {e['available_per_arm']} per arm covers the {e['required_per_arm']} required")
    if e.get("result_date"):
        text = f"starting {e['start_date']}, {e['delivery_days']} full delivery day(s) plus {e['review_days']} review day(s) gives a result on {e['result_date']}"
        if "fits_deadline" in e:
            text += f", {'on or before' if e['fits_deadline'] else 'after'} the {e['result_deadline']} deadline"
        bits.append(text)
    return "; ".join(bits) + "."


def feasibility_text(f):
    """Plain-language arithmetic of the test slot(s); the model may only repeat these figures."""
    if not f:
        return "(the request does not price a test)"
    slots = f.get("slots") or []
    if "estimated_cost_usd" not in f:
        return f"Balance available for a test: {money(f['available_for_test_usd'])}. The request states no media price per arm."
    if len(slots) > 1:
        entries = [{**e, "available_for_test_usd": f["available_for_test_usd"]} for e in slots]
        text = "Test slots: " + " ".join(_slot_text(e) for e in entries)
        if f.get("feasible"):
            text += f" The {f.get('name') or 'larger feasible'} slot can run."
        else:
            text += " No slot can run as quoted, so the test should not be booked."
        return text
    e = {k: v for k, v in f.items() if k != "slots"}
    e["available_for_test_usd"] = f["available_for_test_usd"]
    text = _slot_text(e)
    if "fits_deadline" in f and not f["fits_deadline"]:
        text += " If the deadline cannot be met, do not book the test and leave the balance unallocated."
    return text


# ---------------------------------------------------------------------------
# explain: validation of the model's draft
# ---------------------------------------------------------------------------
def required_evidence(pack, plan, directive):
    ids = {pack["case_id"]}
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in plan["allocations"]}
    for p in pack["placements"]:
        if not p["eligible"]:
            continue
        key = (p["ad_id"], p["scope_id"])
        if key not in funded and not any(p is q for q, _ in (plan.get("excluded") or []) + (plan.get("blocked") or [])):
            continue
        ids.add(p["scope_id"])
        for r in p["deliveries"]:
            ids.add(r["outcome"]["report_id"])
            ids.add(r["secondary"]["report_id"])
        if key in funded and p["ad_limit"]["current"]:
            ids.add(p["ad_limit"]["current"]["limit_id"])
    ids.discard(None)
    return ids


def _held_fixed(req):
    """What the request says to keep unchanged, else the elements of a controlled creative test."""
    q = " ".join((req["question"] or "").split())
    items = []
    m = re.search(r"[Kk]eep the (.+?)(?: fixed)?(?: when | while | wherever | and give | and state | before |[.;]|$)", q)
    if not m:
        m = re.search(r"[Pp]reserve the (.+?)(?:[.;]|$)", q)
    if m:
        items = [re.sub(r"^(?:and|the)\s+", "", i.strip(" .")) for i in re.split(r",\s*|\s+and\s+", m.group(1))]
        items = [i for i in items if i]
    if not items:
        return ["audience", "placement", "offer", "destination", "CTA", "spend per arm"]
    out = list(items)
    for default in ("audience", "offer", "spend per arm"):
        if not any(default.split()[-1] in i.lower() or i.lower() in default for i in items):
            out.append(default)
    return out


# words that describe the test rather than the element being tested
_TEST_FILLERS = {"a", "an", "the", "meaningful", "single", "clean", "controlled", "new", "next", "future", "follow-up", "useful",
                 "small", "quick", "simple", "one", "two", "two-arm", "three-arm", "real", "causal", "split", "random", "edit",
                 "run", "design", "propose", "recommend", "price", "reserve", "sketch", "draft", "try", "give", "fund", "book",
                 "buy", "repeat", "rerun", "launch", "start", "support", "deliver", "settle", "read", "for", "of", "version",
                 "use", "using", "needs", "need", "want", "wants", "choose", "pick", "find", "say", "tell", "explain", "state",
                 "show", "check", "make", "have", "to", "when", "signed", "inventory", "latest", "current", "approved", "and"}
# a phrase before "test" is the tested element only when it names part of the creative
_CREATIVE_NOUNS = ("copy", "line", "opening", "message", "sentence", "instruction", "still", "image", "shot", "video", "prompt",
                   "cue", "framing", "visual", "caption", "headline", "wording", "footage", "cut")


def _test_subject(q):
    """The element the request says to test, in the request's own words.

    "test of the sentence about verification", "A/B design for a first line", "put the poster
    instructions earlier", "opening-copy test" -> the phrase that names what changes between the arms.
    """
    ql = " ".join((q or "").lower().split())
    comp = None
    m = re.search(r"tests? (?:of|for|on) ((?:the |its |each )?[a-z0-9\- ]{3,50}?)(?:[.,;]| and | to | that | would | before | with | so )", ql)
    if m:
        comp = re.sub(r"^(?:the|its|each) ", "", m.group(1)).strip()
    if not comp:
        m = re.search(r"(?:put|move|show|place|lead with|open with|start with|moving|putting|showing|placing) ((?:the )?[a-z\- ]{3,60}?) "
                      r"(?:earlier|later|first|up front|at the start|at the opening)", ql)
        if m:
            comp = re.sub(r"^the ", "", m.group(1)).strip()
    if not comp:
        m = re.search(r"switching the ([a-z\- ]{3,40})", ql)
        if m:
            comp = m.group(1).strip()
    if not comp:
        m = re.search(r"(?:design|experiment) for (?:a |an |the )?([a-z\- ]{3,50}?)(?: aimed at| targeted at| that| to |[.,])", ql)
        if m:
            comp = m.group(1).strip()
    adj = None
    m = re.search(r"((?:[a-z\-]+ ){0,3}[a-z\-]+) (?:a/b )?tests?\b(?! drive)", ql)
    if m:
        words = [w for w in m.group(1).split() if w not in _TEST_FILLERS]
        # "the starter tests" names the product; only a creative part before "test" is the tested element
        if words and any(n in words[-1] for n in _CREATIVE_NOUNS):
            adj = " ".join(words)
    if adj and comp and adj not in comp:
        return f"{adj} {comp}"
    return comp or adj


def lead_ad(pack, plan=None, directive=None):
    """The ad a proposed test applies to: the one with the largest funded allocation, else the first candidate."""
    if plan:
        funded = [a for a in plan.get("allocations") or [] if a.get("allocation_usd")]
        if funded:
            return max(funded, key=lambda a: a["allocation_usd"])["ad_variant_id"]
    eligible = [p for p in pack["placements"] if p["eligible"]]
    return (eligible[0]["ad_id"] if eligible else (pack["placements"][0]["ad_id"] if pack["placements"] else None))


def _segment_lead(pack, ad_id):
    """The played segment of an ad's deliveries with the most CTA clicks per 100 playbacks at its start."""
    best = None
    for p in pack["placements"]:
        if p["ad_id"] != ad_id:
            continue
        for r in p["deliveries"]:
            for seg in r["segments"]:
                starts = seg.get("playbacks_at_start") or 0
                if starts > 0:
                    rate = (seg.get("cta_clicks") or 0) / starts * 100
                    if best is None or rate > best["rate"]:
                        best = {**seg, "rate": rate, "starts": starts, "clicks": seg.get("cta_clicks") or 0}
    return best


def default_proposed(pack, directive, feas, plan=None):
    """A controlled comparison that follows from the request itself, used when the model's is unusable."""
    req = pack["req"]
    q = req["question"] or ""
    cond = directive.get("conditional_followup") or {}
    # a follow-up that its own condition has triggered belongs to the ad the request names
    ad = cond.get("ad_id") or (feas or {}).get("ad_id") or lead_ad(pack, plan, directive)
    label = M.metric_label(req["secondary_metric"])
    limit = secondary_limit(req)
    event = M.humanize(req["success_event"])
    arms = [f"A: {ad} with the current creative", f"B: {ad} with the single proposed edit"] if ad else ["A: current creative", "B: edited creative"]
    varied = ["creative"]
    if cond.get("ad_id"):
        arms = [f"A: {ad} as it runs today", f"B: {ad} with a revised creative"]
        varied = ["creative"]
    draft = None
    try:
        from agent import reader
        draft = reader.draft_question(q)
    except ImportError:
        draft = None
    if draft:
        m = re.search(r"would (.+?) (?:improve|increase|raise|reduce|lower|decrease)", draft, re.I)
        varied = [f"{(m.group(1) if m else draft).strip()} (the draft creative question)"]
        arms = [f"A: {ad} with its current creative", f"B: {ad} with a creative that tests: {draft}"]
    else:
        subject = _test_subject(q)
        if subject:
            varied = [subject]
            arms = [f"A: {ad} as it runs today", f"B: {ad} with a revised {subject}"]
        elif "opening" in q.lower():
            lead = _segment_lead(pack, ad) if ad else None
            if lead:
                window = f"{M.ts(lead['segment_start_ms'])}–{M.ts(lead['segment_end_ms'])}"
                varied = ["opening shot"]
                arms = [f"A: {ad} with its current opening", f"B: {ad} opening on the footage at {window} of the linked video"]
    if req["objective"] == "max_confirmed_outcomes":
        rule = f"move to B only if it produces more confirmed {event} for the same media spend"
    elif req["objective"] == "net_value":
        rule = f"move to B only if its net value from {event} is higher for the same media spend"
    else:
        rule = f"move to B only if its cost per {event} is lower"
    asked = re.search(r"\b(reduce|lower|decrease|increase|raise|improve|improving|reducing|lowering) (?:the )?([a-z\- ]{3,50}?)(?:[?.,]| without| while| and | in | by )", ql2) if (ql2 := " ".join(q.lower().split())) else None
    if asked:
        # the request names the change it expects: "does moving the cue earlier reduce low-intent installs?"
        rule = f"move to B only if it {asked.group(1)} the {asked.group(2).strip()} and its cost per {event} does not rise"
    entry = {"status": "proposed", "comparison_id": None, "arms": arms, "varied": varied, "held_fixed": _held_fixed(req),
             "decision_rule": (f"Split the audience at random with equal spend per arm. Once both arms settle, {rule} and its {label} "
                               f"stays within the {limit:g}% limit; otherwise keep A.")}
    if feas:
        entry.update({k: feas[k] for k in ("estimated_cost_usd", "available_for_test_usd", "fits_budget", "fits_deadline", "result_deadline") if k in feas})
        # "include sample sizes and timing when they affect feasibility"
        if feas.get("required_per_arm") is not None:
            entry["sample_size_per_arm"] = feas["required_per_arm"]
        if feas.get("result_date"):
            entry["result_date"] = feas["result_date"]
        if feas.get("name"):
            entry["slot_name"] = feas["name"]
    entry["_ad"] = ad
    return entry


def test_edit_creative(pack, directive, entry):
    """The creative edit that the proposed test is about, when the request's answer pairs the two."""
    ad = entry.get("_ad") or plan_ad(pack, directive)
    subject = (entry.get("varied") or ["creative"])[0]
    held = [h for h in entry.get("held_fixed") or [] if h not in ("spend per arm",)]
    lead = _segment_lead(pack, ad) if ad else None
    copy = next((p["ad"].get("ad_copy") for p in pack.get("placements") or [] if p["ad_id"] == ad), None)
    rec = {"ad_variant_id": ad, "element": subject,
           "proposed_change": f"Build the B arm with a revised {subject}; keep the {', '.join(held[:3]) or 'rest of the creative'} unchanged.",
           "reason": f"The request asks for a test of the {subject}, so only that element should differ between the arms.",
           "source_id": ad}
    if lead:
        rec["reference"] = f"{M.ts(lead['segment_start_ms'])}–{M.ts(lead['segment_end_ms'])} in the linked original video"
        rec["source_id"] = lead.get("segment_report_id") or ad
    elif copy:
        rec["reference"] = "Current copy: “" + str(copy).split(". ")[0][:140].rstrip(".") + "”"
    else:
        rec["reference"] = "the served creative of " + str(ad)
    return rec


def test_on_hold(directive, pack):
    """True when the request's follow-up test is conditional and its condition has not come true yet."""
    cond = directive.get("conditional_followup")
    if not cond:
        return False
    placement = next((p for p in pack["placements"] if p["ad_id"] == cond["ad_id"] and p["eligible"]), None)
    outcome = placement["outcome"] if placement else {"status": "unavailable", "value": None}
    return not (outcome["status"] == "confirmed" and outcome["value"] == 0)


def _asks_creative(directive):
    asks = directive.get("asks") or {}
    return bool(directive.get("creative_checks")) or asks.get("creative") or asks.get("new_creative") \
        or directive.get("family") in ("creative_review", "new_creative")


def _asks_test(directive):
    asks = directive.get("asks") or {}
    return bool(asks.get("test") or asks.get("test_feasibility") or directive.get("family") == "test_feasibility"
                or directive.get("test_slot"))


def plan_ad(pack, directive):
    cond = directive.get("conditional_followup") or {}
    checks = directive.get("creative_checks") or []
    return cond.get("ad_id") or (checks[0]["ad_id"] if checks else None) or (pack["placements"][0]["ad_id"] if pack["placements"] else None)


def default_creative(store, pack, directive, plan):
    """Creative recommendations that follow directly from the inspection, used when the model's are unusable."""
    recs = []
    funded = {a["ad_variant_id"] for a in plan["allocations"]}
    crop = directive.get("crop") or {}
    for chk in directive.get("creative_checks") or []:
        v = (directive.get("creative_verdicts") or {}).get(chk["ad_id"]) or {}
        ad_id = chk["ad_id"]
        if v.get("compliant") is True and ad_id in funded:
            change = (f"Ship the approved crop that shows only the top {crop['top_percent']:g}% of the image, with the copy and CTA unchanged."
                      if v.get("with_crop") else "Keep the served creative, copy and CTA unchanged for this placement.")
            recs.append({"ad_variant_id": ad_id, "element": "served creative", "proposed_change": change,
                         "reference": v.get("reference") or v.get("evidence"),
                         "reason": v.get("reason") or "The served creative satisfies the signed placement requirement.", "source_id": ad_id})
        elif v.get("compliant") is False:
            recs.append({"ad_variant_id": ad_id, "element": "served creative", "proposed_change": f"Do not run it as served; revise it to meet the requirement: {chk['requirement']}",
                         "reference": v.get("reference") or v.get("evidence"),
                         "reason": v.get("reason") or "The served creative does not meet the signed placement requirement.", "source_id": ad_id})
    if "opening" in (pack["req"]["question"] or "").lower() and not any(r.get("reference", "") and ":" in str(r.get("reference")) for r in recs):
        # the request asks for an opening edit with a timestamp: the segment reports give a measured answer
        lead = _segment_lead(pack, plan_ad(pack, directive))
        if lead:
            window = f"{M.ts(lead['segment_start_ms'])}–{M.ts(lead['segment_end_ms'])}"
            recs.append({"ad_variant_id": plan_ad(pack, directive), "element": "opening shot",
                         "proposed_change": f"Test a cut that opens on the footage played at {window} of the linked video and moves the current opener later.",
                         "reference": f"{window} in the linked original video",
                         "reason": (f"That segment drew {num(lead['clicks'])} CTA clicks from {num(lead['starts'])} playbacks at its start "
                                    f"({lead['rate']:.2f} per 100), the highest rate of the played segments."),
                         "source_id": lead["segment_report_id"]})
    return recs


def usable_rule(rule):
    """A decision rule must state a condition and a direction; naming the metrics, or saying that the
    result "would determine" something, is the template the agent fills in itself."""
    r = str(rule or "").lower()
    if "would determine" in r or "would make the client switch" in r:
        return False
    condition = re.search(r"\b(if|unless|switch|move to|otherwise|when)\b", r)
    direction = re.search(r"\b(lower|higher|less|more|fewer|better|worse|within|below|above|exceed|under|stay|keep|than|"
                          r"at least)\w*\b", r)
    return bool(condition and direction)


def validate_draft(draft, catalog, analyzed, known_ads, allowed_numbers):
    """Return ``(clean, problems)``: the usable parts of the draft and the rules it broke."""
    cat = {c["source_id"]: c for c in catalog}
    clean = {"evidence": [], "comparisons": [], "creative": [], "rationale": None, "what_would_change_plan": None}
    if not isinstance(draft, dict):
        return clean, ["the reply was not a JSON object"]
    problems = []

    seen = set()
    for e in draft.get("evidence") or []:
        if not isinstance(e, dict):
            problems.append("an evidence entry is not an object")
            continue
        sid = _text(e.get("source_id"), 60)
        if sid not in cat:
            problems.append(f"evidence source_id {sid or '(empty)'} is not in the citation catalog")
            continue
        if sid in seen:
            continue
        seen.add(sid)
        detail = _text(e.get("detail"), 500) or cat[sid]["detail"]
        extra = numbers_in(detail) - numbers_in(cat[sid]["detail"])
        if extra:
            problems.append(f"the detail for {sid} states numbers that are not in its catalog entry: {sorted(extra)}")
            detail = cat[sid]["detail"]
        clean["evidence"].append({"source_id": sid, "detail": detail})

    for c in draft.get("comparisons") or []:
        if not isinstance(c, dict):
            problems.append("a comparison entry is not an object")
            continue
        status = _text(c.get("status"), 20).lower()
        if status == "analyzed":
            base = next((x for x in analyzed if x["comparison_id"] == c.get("comparison_id")), None)
            if base is None:
                problems.append(f"analyzed comparison {c.get('comparison_id')} is not a completed comparison of this case")
                continue
            varied, held = _str_list(c.get("varied"), 4), _str_list(c.get("held_fixed"), 8)
            clean["comparisons"].append({**base, "varied": varied or base["varied"], "held_fixed": held or base["held_fixed"]})
        elif status == "proposed":
            if c.get("comparison_id"):
                problems.append("a proposed comparison must have comparison_id null")
            arms, varied, held = _str_list(c.get("arms"), 4), _str_list(c.get("varied"), 3), _str_list(c.get("held_fixed"), 8)
            rule = _text(c.get("decision_rule"), 500)
            if not usable_rule(rule):
                # naming the metrics without a condition is not a rule the client can act on
                rule = ""
            if len(arms) < 2:
                problems.append("a proposed comparison needs at least two named arms")
                continue
            if not varied:
                problems.append("a proposed comparison needs the single element that varies")
            if not rule:
                problems.append("a proposed comparison needs a decision rule")
            clean["comparisons"].append({"status": "proposed", "comparison_id": None, "arms": arms, "varied": varied or ["creative"],
                                         "held_fixed": held, "decision_rule": rule or "Switch only if the edited arm lowers cost per qualifying outcome and stays within the secondary limit."})
        else:
            problems.append(f"a comparison has the unknown status {status!r}")

    for c in draft.get("creative_recommendations") or []:
        if not isinstance(c, dict):
            problems.append("a creative recommendation is not an object")
            continue
        ad = _text(c.get("ad_variant_id"), 20) or None
        if ad is not None and ad not in known_ads:
            problems.append(f"creative recommendation names the unknown ad {ad}")
            continue
        entry = {"ad_variant_id": ad, "element": _text(c.get("element"), 80), "proposed_change": _text(c.get("proposed_change"), 500),
                 "reference": _text(c.get("reference"), 300) or None, "reason": _text(c.get("reason"), 400), "source_id": _text(c.get("source_id"), 60) or None}
        if not (entry["element"] and entry["proposed_change"] and entry["reason"] and entry["reference"]):
            problems.append("a creative recommendation is missing its element, change, reference or reason")
            continue
        if numbers_in(entry["reference"]) - allowed_numbers:
            problems.append(f"the reference {entry['reference']!r} of a creative recommendation names a timestamp or figure that is not in the material")
            continue
        if entry["source_id"] not in cat:
            problems.append(f"creative recommendation cites {entry['source_id']!r}, which is not in the catalog")
            continue
        clean["creative"].append(entry)

    rationale = _text(draft.get("rationale"), 2500)
    if not rationale:
        problems.append("the rationale is missing")
    else:
        extra = numbers_in(rationale) - allowed_numbers
        if extra:
            problems.append(f"the rationale states numbers that are not in the material: {sorted(extra)[:12]}")
        else:
            clean["rationale"] = rationale
    clean["what_would_change_plan"] = _text(draft.get("what_would_change_plan"), 400) or None
    return clean, problems


def _candidate_lines(pack, plan):
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"] for a in plan["allocations"]}
    reasons = {(p["ad_id"], p["scope_id"]): r for p, r in (plan.get("excluded") or []) + (plan.get("blocked") or [])}
    lines = []
    for p in pack["placements"]:
        if not p["eligible"]:
            continue
        key = (p["ad_id"], p["scope_id"])
        if key in funded:
            lines.append(f"- {p['ad_id']} in {p['region']}: funded {money(funded[key])}"
                         + (f" (its ad limit is {money(p['ad_limit']['current']['max_spend_usd'])})" if p["ad_limit"]["current"] else ""))
        else:
            lines.append(f"- {p['ad_id']} in {p['region']}: not funded - {reasons.get(key, 'not selected by the ranking')}")
    for o in plan.get("options") or []:
        if "placement" in o:
            p = o["placement"]
            state = ("chosen" if plan.get("chosen") is o else f"not booked - {o['reason'] or 'it does not beat the chosen block'}")
            lines.append(f"- block {p['ad_id']} in {p['region']}: price {money(o['price'])}, projected {o['projected']} outcomes, "
                         f"net {money(o['net']) if o['net'] is not None else 'n/a'}; {state}")
        else:
            state = "booked" if o in (plan.get("chosen_options") or []) else "not booked"
            lines.append(f"- option {o.get('name')!r}: cost {money(o['cost'])}; {state}")
    return "\n".join(lines) or "(no eligible placement)"


def _metric_lines(metrics, req):
    """One compact line per metrics entry (the model explains these values; it never recomputes them)."""
    label = M.metric_label(req["secondary_metric"])
    lines = []
    for m in metrics:
        p, s = m.get("primary") or {}, m.get("secondary") or {}
        primary = "n/a" if p.get("value") is None else (money(p["value"]) if p.get("unit") == "USD" else num(p["value"]))
        verdict = {True: "meets", False: "misses"}.get(s.get("meets_limit"), "limit not checked")
        secondary = "n/a" if s.get("value") is None else f"{s['value']:.2f}%"
        text = (f"- {m['ad_variant_id']} in {m['scope']['scope_id']}: history {money(m.get('spend_usd'))} for "
                f"{num(m.get('qualifying_outcomes'))} outcomes; {p.get('name', 'primary')} {primary} ({p.get('status')}); "
                f"{label} {secondary} ({s.get('status')}), {verdict} the limit")
        if m.get("reservation_usd") is not None:
            text += f"; reservation {money(m['reservation_usd'])} projecting {num(m.get('projected_outcomes'))} outcomes and {money(m.get('net_value_usd'))} net"
        elif m.get("projected_outcomes") is not None:
            text += f"; projected {num(m['projected_outcomes'])} outcomes"
        if m.get("worst_case_pct") is not None:
            text += (f"; best case {m['best_case_pct']:.2f}%, worst case {m['worst_case_pct']:.2f}%, tolerates "
                     f"{m.get('tolerated_additional_misroutes')} more misroutes")
        lines.append(text)
    return "\n".join(lines) or "(no metrics)"


def prompt_catalog(catalog, pack, directive):
    """The catalog as shown to the strategist model.

    Deliveries in placements that are not eligible for the request stay in the
    validator's catalog but out of the prompt, unless the question or the
    directive names them (a peer report used as a benchmark, for example).
    """
    named = set(ID_RE.findall((pack["req"]["question"] or "") + " " + json.dumps(directive, ensure_ascii=False, default=str)))
    out, skip = [], False
    for c in catalog:
        kind = c.get("kind")
        if kind == "scope":
            skip = "not an eligible placement" in c["detail"]
        elif kind == "ab-test":
            skip = False
        if not skip or c["source_id"] in named:
            out.append(c)
    return out


def explain_view(store, pack, directive, plan, metrics, comparisons, feas, catalog):
    verdicts = directive.get("creative_verdicts") or {}
    # the frame-by-frame lists stay in the trace; the strategist needs the verdict, its evidence and the description
    def slim(d):
        return {k: v for k, v in d.items() if k != "shots"} if isinstance(d, dict) else d
    creative = json.dumps({"compliance_checks": {k: slim(v) for k, v in verdicts.items()},
                           "descriptions": {k: slim(v) for k, v in (directive.get("creative_descriptions") or {}).items()},
                           "crop": directive.get("crop"), "follow_up_condition": directive.get("conditional_followup"),
                           "worst_case": directive.get("worst_cases")}, ensure_ascii=False, default=str)
    def prompt_line(c):
        # the frame-by-frame observations already appear under "creative"; the catalog line keeps the rest
        detail = c["detail"].split(" Observed: ")[0] if c.get("kind") == "ad" else c["detail"]
        return f"{c['source_id']}: {detail}"
    cat_lines = "\n".join(prompt_line(c) for c in prompt_catalog(catalog, pack, directive))
    slot = directive.get("test_slot") or {}
    if feas:
        feas = {**feas, **{k: slot[k] for k in ("start_date", "result_deadline") if k in slot}}
    return {
        "question": pack["req"]["question"], "family": directive.get("family"), "goal": directive.get("goal_summary") or "(none)",
        "rules": json.dumps(directive.get("rules") or [], ensure_ascii=False), "allocations": json.dumps(plan["allocations"], separators=(",", ":")),
        "unallocated": num(plan["unallocated_budget_usd"]), "candidates": _candidate_lines(pack, plan),
        "metrics": _metric_lines(metrics, pack["req"]),
        "tests": json.dumps(R.analyzed_comparisons(pack), ensure_ascii=False, separators=(",", ":")),
        "creative": creative[:6000], "feasibility": feasibility_text(feas), "catalog": cat_lines,
        "answers": "\n".join(computed_answers(pack, directive, plan, metrics, feas)) or "(none)",
    }


def _needs_proposal(directive):
    """The request asks for a test to propose now (a conditional follow-up is not due until its condition holds)."""
    asks = directive.get("asks") or {}
    if directive.get("conditional_followup") and not (asks.get("test_feasibility") or asks.get("comparison")):
        return False
    return _asks_test(directive)


def needs_full_draft(directive):
    """Whether the strategist must word comparisons, creative calls or other sub-answers.

    A request that only asks for the plan (no creative call, comparison, test, benchmark or other
    sub-question) gets a short answer: the rationale alone, with the citations chosen by the tools.
    """
    asks = directive.get("asks") or {}
    if directive.get("creative_checks") or directive.get("creative_verdicts") or _asks_creative(directive) \
            or _asks_test(directive) or directive.get("conditional_followup"):
        return True
    return any(asks.get(k) for k in ("comparison", "test", "test_feasibility", "benchmark", "new_creative", "credit_claim",
                                     "sensitivity", "funnel_gap", "draft_question", "language_check"))


def explain(llm, store, pack, catalog, directive, plan, metrics, comparisons, trace):
    """Ask the strategist model for citations, comparisons, creative calls and the rationale; validate and repair once."""
    feas = feasibility(directive, plan)
    view = explain_view(store, pack, directive, plan, metrics, comparisons, feas, catalog)
    lite = not needs_full_draft(directive)
    system, user = load("explain_system"), fill(load("explain_lite_user" if lite else "explain_user"), **view)
    known = known_ad_ids(store, pack)
    allowed = numbers_in(user)

    def check(draft):
        return validate_draft(draft, catalog, R.analyzed_comparisons(pack), known, allowed)

    def with_computed_rule(clean):
        # a model rule that stated no condition was replaced by a generic sentence; the computed rule names this request's metrics
        computed = (default_proposed(pack, directive, feas, plan) or {}).get("decision_rule")
        for c in clean["comparisons"]:
            if c.get("status") == "proposed" and computed and str(c.get("decision_rule", "")).startswith("Switch only if the edited arm"):
                c["decision_rule"] = computed
        return clean

    clean, problems = check(llm.chat_json(system, user, tag="explain")[0])
    clean = with_computed_rule(clean)
    # a missing answer to something the request asked for counts as a broken rule and gets the same repair
    missing_test = _needs_proposal(directive) and not any(c["status"] == "proposed" for c in clean["comparisons"])
    missing_creative = _asks_creative(directive) and not clean["creative"]
    if missing_test:
        problems.append("the request asks for a test to be proposed, but comparisons has no entry with status \"proposed\"")
    if missing_creative:
        problems.append("the request asks what to keep, edit or create in the creative, but creative_recommendations is empty")
    # a repair call is worth its tokens only when something the request needs is missing or unsupported
    material = clean["rationale"] is None or missing_test or missing_creative or (not lite and not clean["evidence"])
    if problems and material:
        retry = (user + "\n\nYour previous answer was:\n" + json.dumps(clean, ensure_ascii=False)[:6000]
                 + "\n\nIt broke these rules:\n- " + "\n- ".join(problems[:12])
                 + "\n\nAnswer again with the complete, corrected JSON object.")
        second, p2 = check(llm.chat_json(system, retry, tag="explain:repair")[0])
        if len(p2) < len(problems):
            clean, problems = with_computed_rule(second), p2
    trace.setdefault("validation", {})["explain"] = problems[:10]
    return clean


# ---------------------------------------------------------------------------
# deterministic extras (used when the model's text is unusable, and to answer fixed sub-questions)
# ---------------------------------------------------------------------------
def complete_evidence(evidence, catalog, pack, plan, comparisons, metrics, rationale, directive=None, creative=None):
    """Add the citations a reader needs to check the row.

    The request, the scope, the outcome and secondary reports and the ad limit behind every funded
    placement, every completed comparison the row reports, and the catalog entry behind a figure of
    the rationale that no cited entry carries yet.
    """
    cat = {c["source_id"]: c for c in catalog}
    out = [e for e in evidence or [] if isinstance(e, dict) and e.get("source_id")]
    have = {e["source_id"] for e in out}

    def add(sid):
        entry = cat.get(sid)
        if entry and sid not in have:
            out.append({"source_id": sid, "detail": entry["detail"]})
            have.add(sid)

    add(pack["req"]["case_id"])
    for a in plan.get("allocations") or []:
        p = next((x for x in pack["placements"] if x["ad_id"] == a["ad_variant_id"] and x["scope_id"] == a["scope"]["scope_id"]), None)
        if p is None:
            continue
        add(p["scope_id"])
        for r in p.get("deliveries") or []:
            for part in ("outcome", "secondary"):
                if (r.get(part) or {}).get("report_id"):
                    add(r[part]["report_id"])
        limit = (p.get("ad_limit") or {}).get("current")
        if limit and limit.get("limit_id"):
            add(limit["limit_id"])
    for c in comparisons or []:
        if c.get("status") == "analyzed":
            add(c.get("comparison_id"))
    # A figure the text quotes must be traceable to a cited entry. The rule is the evaluator's: the
    # figure is covered when it appears in another column of the row or in the request, or when a cited
    # entry carries it. A cited entry whose note is shorter than the catalog text gets the catalog text.
    covered = numbers_in(json.dumps({"evidence": out, "allocations": plan.get("allocations") or [], "metrics": metrics,
                                     "comparisons": comparisons, "creative": creative}, default=str)) \
        | numbers_in(json.dumps(pack["req"], default=str))
    # what the vision model saw is evidence too; it is kept in the directive and in the ad's catalog entry
    seen = {}
    for ad_id, v in (directive.get("creative_verdicts") or {}).items():
        seen[ad_id] = " ".join(str(x) for x in [v.get("evidence")] + [f"at {s.get('at')}: {s.get('scene')}" for s in v.get("shots") or [] if isinstance(s, dict)])
    for ad_id, d in (directive.get("creative_descriptions") or {}).items():
        seen[ad_id] = " ".join(str(x) for x in [d.get("summary")] + list(d.get("notable_details") or []))
    extra = 0
    for n in sorted(numbers_in(rationale or "")):
        if n in covered:
            continue
        cited = next((e for e in out if n in numbers_in(str(cat.get(e["source_id"], {}).get("detail", "")))), None)
        if cited is not None:
            note = str(cited.get("detail") or "")
            full = cat[cited["source_id"]]["detail"]
            cited["detail"] = f"{note} {full}"[:900] if note and note not in full and len(note) + len(full) <= 900 else full
            covered |= numbers_in(cited["detail"])
            continue
        if extra < 4:
            source = next((c for c in catalog if n in numbers_in(c["detail"]) and c["source_id"] not in have), None)
            if source is not None:
                add(source["source_id"])
                covered |= numbers_in(source["detail"])
                extra += 1
                continue
        observed = next((text for ad_id, text in seen.items() if n in numbers_in(text)), None)
        if observed is not None:
            entry = next((e for e in out if e["source_id"] in seen), None)
            if entry is None and any(c["source_id"] in seen for c in catalog):
                add(next(c["source_id"] for c in catalog if c["source_id"] in seen))
                entry = out[-1]
            if entry is not None:
                entry["detail"] = f"{str(entry.get('detail') or '').rstrip('. ')}. Creative inspection: {observed}"[:900]
                covered |= numbers_in(entry["detail"])
    return out


def computed_answers(pack, directive, plan, metrics, feas=None):
    """Sentences that answer the fixed sub-questions of a request from computed values only.

    Everything here is arithmetic on the evidence pack: what one more failure would do
    to a reviewed rate, how much room a rate has, what a pending candidate would cost,
    whether the arms of a completed test shared one audience language, and whether a
    single edit can be credited for a difference between arms.
    """
    req = pack["req"]
    q = req["question"] or ""
    ql = q.lower()
    asks = directive.get("asks") or {}
    label = req["secondary_metric"].replace("_", " ")
    limit = secondary_limit(req)
    is_max = req["secondary_operator"] == "<="
    event = M.humanize(req["success_event"])
    out = []
    funded = list(plan.get("funded") or [])
    eligible = [p for p in pack["placements"] if p["eligible"]]
    targets = funded or [p for p in eligible if p["secondary"]["status"] == "confirmed" and p["outcome"]["value"]]

    if re.search(r"most confirmed|largest number of confirmed|most eligible|volume leader|apparent winner", ql):
        leaders = {}
        for p in eligible:
            if p["outcome"]["status"] == "confirmed" and p["outcome"]["value"]:
                cur = leaders.get(p["region"])
                if cur is None or p["outcome"]["value"] > cur["outcome"]["value"]:
                    leaders[p["region"]] = p
        for region, p in leaders.items():
            sec = p["secondary"]
            if sec["status"] == "confirmed":
                gap = round(abs(sec["value"] - limit), 2)
                inside = M.meets_limit(sec["value"], req["secondary_operator"], limit)
                out.append(f"In {region}, {p['ad_id']} leads on confirmed {event} with {num(p['outcome']['value'])} {M.outcome_noun(p['outcome']['value'], req['success_event'])}, and its {label} of "
                           f"{sec['value']:.2f}% is {gap:.2f} points {'inside' if inside else 'outside'} the {limit:g}% limit.")
            else:
                out.append(f"In {region}, {p['ad_id']} leads on confirmed {event} with {num(p['outcome']['value'])} {M.outcome_noun(p['outcome']['value'], req['success_event'])}, but its {label} is {sec['status']}.")

    if asks.get("sensitivity"):
        for p in targets:
            sec = p["secondary"]
            if sec["status"] != "confirmed" or not sec.get("denominator"):
                continue
            hits, den = sec["numerator"], sec["denominator"]
            if re.search(r"one additional|one more|a second|one fewer|one of the currently|stress-test", ql):
                if is_max:
                    rate = round((hits + 1) / den * 100, 2)
                    out.append(f"Counting one more {label.replace(' rate', '')} in the reviewed cohort of {den} for "
                               f"{p['ad_id']} would put the rate at {rate:.2f}%, {'still within' if rate <= limit + 1e-9 else 'above'} the {limit:g}% limit.")
                else:
                    rate = round((hits - 1) / den * 100, 2)
                    out.append(f"Counting one fewer success in the reviewed cohort of {den} for {p['ad_id']} would put the {label} at "
                               f"{rate:.2f}%, {'still at or above' if rate >= limit - 1e-9 else 'below'} the {limit:g}% floor.")
            if re.search(r"tolerate|largest number", ql):
                if is_max:
                    out.append(f"At most {math.floor(limit / 100 * den + 1e-9)} {label.replace(' rate', '')} in a cohort of {den} stay within the "
                               f"{limit:g}% limit; {p['ad_id']} has {num(hits)}.")
            if re.search(r"cushion|percentage-point gap|points of room", ql):
                gap = round(limit - sec["value"], 2) if is_max else round(sec["value"] - limit, 2)
                out.append(f"{p['ad_id']} has {gap:.2f} points of room at {sec['value']:.2f}% against the {limit:g}% limit.")
            if re.search(r"were reversed|one credited order", ql):
                value = unit_value(req, directive, p["ad_id"])
                if value:
                    out.append(f"Reversing one credited {event} would remove {money(value)} of value from {p['ad_id']}.")
            if re.search(r"attendance rate", ql) and p["outcome"]["value"]:
                out.append(f"{p['ad_id']} attended in {num(p['outcome']['value'])} of {num(den)} reviewed cases ({p['outcome']['value'] / den * 100:.2f}%).")

    if re.search(r"per \$100|per dollar", ql):
        for p in funded:
            if req["objective"] == "net_value":
                value = unit_value(req, directive, p["ad_id"])
                if value and p["spend_usd"]:
                    net = p["outcome"]["value"] * value - p["spend_usd"]
                    out.append(f"{p['ad_id']} produced {money(net)} of net value on {money(p['spend_usd'])} of observed spend, "
                               f"or {money(net / p['spend_usd'])} per dollar.")
            elif p["spend_usd"] and p["outcome"]["value"]:
                out.append(f"{p['ad_id']} produced {num(p['outcome']['value'])} {M.outcome_noun(p['outcome']['value'], req['success_event'])} on {money(p['spend_usd'])} of observed spend, "
                           f"or {p['outcome']['value'] / p['spend_usd'] * 100:.2f} per $100.")
    if re.search(r"share of .* that reached|translated? .{0,40}into|reached delivery|reached the final", ql):
        for p in funded:
            steps = {}
            for r in p["deliveries"]:
                for k, v in (r.get("funnel") or {}).items():
                    steps[k] = steps.get(k, 0) + v
            if steps and p["outcome"]["value"]:
                k, v = max(steps.items(), key=lambda kv: kv[1])
                out.append(f"{p['ad_id']} turned {num(p['outcome']['value'])} of {num(v)} {M.humanize(k)} into confirmed {event} "
                           f"({p['outcome']['value'] / v * 100:.1f}%).")

    if re.search(r"pending|tomorrow|unfinished|revisit|arrive|not yet|later report|blank", ql):
        best = min((p["cpo"] for p in funded if p["cpo"]), default=None)
        for p, reason in (plan.get("excluded") or []):
            if reason == "secondary metric is pending" and p["outcome"]["status"] == "confirmed" and p["outcome"]["value"] and p["cpo"]:
                text = (f"{p['ad_id']} would cost {money(p['cpo'])} per {event}, but its {label} report is due "
                        f"{M.fmt_date(p['secondary']['settles_on'])}, so it cannot be booked today")
                if best is not None:
                    text += f"; even if that review clears the {limit:g}% limit, it would still be {'dearer' if p['cpo'] > best else 'cheaper'} than the funded option at {money(best)} per {event}"
                out.append(text + ".")
            elif reason == "qualifying outcome is pending":
                out.append(f"{p['ad_id']} cannot be compared yet because its qualifying {event} report is due {M.fmt_date(p['outcome']['settles_on'])}.")

    if asks.get("language_check"):
        for t in pack["ab_tests"]:
            langs = sorted({str(a.get("language")) for a in t["arms"] if a.get("language")})
            if len(langs) == 1:
                out.append(f"Both arms of {t['comparison_id']} ran to the same audience language setting ({langs[0]}), so a difference between them "
                           f"can be credited to the translation only if the copy language is the only other change.")
            elif langs:
                out.append(f"The arms of {t['comparison_id']} ran to different audience language settings ({' and '.join(langs)}), so the "
                           f"difference between them cannot be credited to the translation alone.")

    if asks.get("credit_claim"):
        for c in R.analyzed_comparisons(pack):
            varied = c.get("varied") or []
            single = len(varied) == 1 and not re.search(r"\band\b|,", varied[0])
            if single:
                out.append(f"{c['comparison_id']} varied only {varied[0].lower()} and held the rest fixed, so the difference between its arms "
                           f"can be credited to that edit.")
            else:
                out.append(f"{c['comparison_id']} changed {', '.join(v.lower() for v in varied)} at the same time, so the improvement cannot be "
                           f"credited to a single edit; the claim needs a test that changes only the proposed edit.")

    if plan.get("mode") == "fixed_options" and plan.get("best"):
        # the combined projection of the chosen booking options, so every figure of the plan is quotable
        b = plan["best"]
        names = " and ".join(o.get("name", "option") for o in plan.get("chosen_options") or [])
        out.append(f"Booking {names} costs {money(b['cost'])} and projects {num(b['outcomes'])} {M.outcome_noun(b['outcomes'], req['success_event'])}; "
                   f"together their projected {label} is {b['rate']:.2f}% ({num(b['uninstalls'])} of {num(b['installs'])}).")
        if b.get("market_rates"):
            counts = {}
            for opt in plan.get("chosen_options") or []:
                for part in opt.get("parts", []):
                    c = counts.setdefault(part["scope_id"], [0, 0, part.get("region") or part["scope_id"]])
                    c[0] += part.get("installs", 0)
                    c[1] += part.get("uninstalls", 0)
            parts_txt = [f"{c[2]} at {b['market_rates'][sid]:.2f}% ({num(c[1])} of {num(c[0])})"
                         for sid, c in counts.items() if sid in b["market_rates"]]
            if parts_txt:
                out.append("Projected by market: " + ", ".join(parts_txt) + f", each inside the {directive.get('per_market_limit'):g}% cap.")
    return out


def fallback_rationale(pack, catalog, directive, plan, metrics, feas=None):
    """The template rationale plus the answers that depend only on computed results."""
    sentences = [R.template_rationale(pack, directive, plan, metrics)]
    for v in (directive.get("creative_verdicts") or {}).values():
        where = f" ({v['reference']})" if v.get("reference") else ""
        if v.get("compliant") is True:
            sentences.append(f"{v['ad_id']} may run: the served creative shows {v.get('evidence') or 'the required detail'}{where}."
                             + (" Ship it with the approved crop." if v.get("with_crop") else ""))
        elif v.get("compliant") is False:
            sentences.append(f"{v['ad_id']} may not run: {v.get('reason') or 'its creative does not meet the signed requirement'}{where}.")
        elif any(a.get("ad_variant_id") == v.get("ad_id") for a in plan.get("allocations") or []):
            sentences.append(f"{v['ad_id']} is not funded because compliance with the signed creative requirement could not be confirmed.")
    if feas:
        if len(feas.get("slots") or []) > 1:
            sentences.append(feasibility_text(feas))
        elif "estimated_cost_usd" in feas:
            sentences.append(f"The proposed test costs {money(feas['estimated_cost_usd'])} and {money(feas['available_for_test_usd'])} remains after the rollout allocations, "
                             f"so it {'fits' if feas['fits_budget'] else 'does not fit'} the budget.")
        if feas.get("result_date") and len(feas.get("slots") or []) <= 1:
            tail = f" and {'meets' if feas['fits_deadline'] else 'does not meet'} the result deadline" if "fits_deadline" in feas else ""
            sentences.append(f"With delivery and review days counted from the start date, the result is due on {feas['result_date']}{tail}.")
    for ad_id, w in (directive.get("worst_cases") or {}).items():
        verdict = "passes" if w["passes"] else "fails"
        sentences.append(f"The audit of {ad_id} covers {num(w['cohort'])} checkouts: {num(w['misroutes'])} misroutes among the "
                         f"{num(w['adjudicated'])} adjudicated ones give a best-case rate of {w['best_pct']:.2f}%, and the "
                         f"{num(w['unresolved'])} unresolved ones give a worst-case rate of {w['worst_pct']:.2f}%, which {verdict} the "
                         f"{w['limit']:g}% limit. The option can tolerate {w['tolerated']} more misroute(s); a settled audit "
                         f"showing more than that would change the decision.")
    cond = directive.get("conditional_followup")
    if cond:
        ad = cond["ad_id"]
        placement = next((p for p in pack["placements"] if p["ad_id"] == ad and p["eligible"]), None)
        outcome = placement["outcome"] if placement else {"status": "unavailable", "value": None, "settles_on": None}
        if outcome["status"] == "confirmed" and outcome["value"] == 0:
            sentences.append(f"The condition is met: {ad} has a settled count of zero, so a follow-up creative test is recommended.")
        elif outcome["status"] == "pending":
            sentences.append(f"The follow-up test for {ad} is not triggered today because its count is not settled yet "
                             f"(expected {M.fmt_date(outcome['settles_on'])}).")
        else:
            sentences.append(f"The follow-up test for {ad} is not triggered because its settled count is not zero.")
    ref = directive.get("peer_reference")
    if ref:
        m = next((x for x in pack.get("mentioned_deliveries") or [] if x.get("delivery_id") == ref["delivery_id"]), None)
        if m is None:
            sentences.append(f"{ref['delivery_id']} is not in the delivery report, so it cannot serve as a benchmark.")
        else:
            o = m["record"]["outcome"]
            if not m["eligible"]:
                sentences.append(f"{ref['delivery_id']} is not a usable benchmark: it ran in a placement that is not eligible for this client.")
            elif o["status"] != "confirmed":
                sentences.append(f"{ref['delivery_id']} is not a usable benchmark: it has no confirmed qualifying outcome for this client's event.")
            else:
                sentences.append(f"{ref['delivery_id']} is a usable reference: {num(o['value'])} qualifying outcomes on {money(m['record']['spend_usd'])}.")
    if (directive.get("asks") or {}).get("funnel_gap"):
        # why an earlier step and the final result disagree: the step is counted before the signed review
        req = pack["req"]
        event = M.outcome_noun(2, req["success_event"])
        ads = plan.get("funded") or [q for q in pack["placements"] if q["eligible"]]
        said = 0
        for p in ads:
            for r in p["deliveries"]:
                for step, count in (r.get("funnel") or {}).items():
                    value = p["outcome"]["value"] if p["outcome"]["status"] == "confirmed" else None
                    gap = count - value if value is not None else None
                    sentences.append(f"For {p['ad_id']} in {p['region']}, {num(count)} {M.humanize(step)} were recorded before verification, "
                                     f"but {num(value)} {event} survived the signed review" + (f", a gap of {num(gap)}" if gap else "") + ".")
                    said += 1
                    break
                if said >= 3:
                    break
            if said >= 3:
                break
        if said:
            sentences.append("The earlier step is counted before the review, so it includes cases that did not end as qualifying outcomes.")
    sentences.extend(computed_answers(pack, directive, plan, metrics, feas))
    return " ".join(s for s in sentences if s)
