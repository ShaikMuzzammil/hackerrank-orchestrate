"""Deterministic parts of a plan.

The metrics table, the evidence list, the findings for completed comparisons
and the fallback rationale are all rendered by code from the evidence pack,
so a valid, correctly numbered plan exists even when the language model is
unavailable. The agent may refine the wording, never the numbers.
"""
from __future__ import annotations

import re
from collections import OrderedDict

from tools import metrics as M
from tools.evidence import money, num, secondary_limit
from tools.planner import decision_entry, extra_check, unit_value


def _rate(sec):
    return "n/a" if sec["value"] is None else f"{sec['value']:.2f}%"


def _arm_metrics(recs, req):
    outcome = M.pool_outcome(recs) if recs else {"value": None, "status": "unavailable", "settles_on": None}
    secondary = M.pool_secondary(recs) if recs else {"value": None, "status": "unavailable", "numerator": None, "denominator": None}
    spend = sum(r["spend_usd"] for r in recs)
    cpo = round(spend / outcome["value"], 2) if outcome["status"] == "confirmed" and outcome["value"] else None
    return {"spend_usd": spend, "outcome": outcome, "secondary": secondary, "cpo": cpo,
            "meets_limit": M.meets_limit(secondary["value"], req["secondary_operator"], secondary_limit(req)),
            "delivery_ids": [r["delivery_id"] for r in recs]}


def arm_table(pack):
    """Pooled results per arm for every completed comparison visible at the cutoff."""
    req = pack["req"]
    out = []
    for t in pack["ab_tests"]:
        if (t["reported_on"] or "") > req["as_of"]:
            continue
        grouped = OrderedDict()
        for a in t["arms"]:
            grouped.setdefault(a["arm_id"], []).append(a)
        arms = []
        for arm_id, rows in grouped.items():
            m = _arm_metrics([r["record"] for r in rows if r["record"]], req)
            m.update({"arm_id": arm_id, "ad_ids": sorted({r["ad_id"] for r in rows if r["ad_id"]}),
                      "region": rows[0]["region"], "changed_element": rows[0]["changed_element"],
                      "held_fixed": rows[0]["held_fixed"], "assignment_method": rows[0]["assignment_method"]})
            arms.append(m)
        out.append({"comparison_id": t["comparison_id"], "reported_on": t["reported_on"], "arms": arms})
    return out


def _sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def _shared_sentence(arms, field):
    if not arms:
        return None
    sets = [set(_sentences(a[field])) for a in arms]
    common = set.intersection(*sets) if sets else set()
    for s in _sentences(arms[0][field]):
        if s in common and not re.match(r"(this is the|the planned comparison|both arms|the \w+ (control|treatment) ran)", s, re.I):
            return s
    return None


VAGUE_CHANGE = re.compile(r"changed the presentation|verify the treatment|^use the ad catalog|^this is the ", re.I)
VERB_PHRASE = re.compile(r"^(added|removed|changed|replaced|moved|switched|updated|renamed|swapped|introduced) (.+)$", re.I)


def _noun_phrase(text):
    """'added an opening line to the existing ad copy' -> 'an opening line added to the existing ad copy'."""
    m = VERB_PHRASE.match(text.strip())
    if not m:
        return text
    verb, obj = m.group(1).lower(), m.group(2)
    for sep in (" to ", " into "):
        if verb in ("added", "changed", "switched", "moved") and sep in obj:
            a, b = obj.split(sep, 1)
            return f"{a.strip()} {verb}{sep}{b.strip()}"
    if verb == "removed" and " from " in obj:
        a, b = obj.split(" from ", 1)
        return f"{a.strip()} removed from {b.strip()}"
    if verb == "replaced" and " with " in obj:
        a, b = obj.split(" with ", 1)
        return f"{a.strip()} replaced with {b.strip()}"
    return f"{obj} {verb}"


def _copy_difference(store, arms):
    """What differs between the arms' recorded copy when the test record does not say what changed."""
    if store is None:
        return ["presentation"]
    copies = []
    for a in arms:
        sentences = []
        for ad_id in a["ad_ids"]:
            ad = store.ad(ad_id) or {}
            sentences += [s.strip().lower() for s in _sentences(str(ad.get("ad_copy") or "")) if s.strip()]
        copies.append(set(sentences))
    first, second = copies[0], copies[-1]
    if first - second or second - first:
        return ["ad copy wording"]
    return ["served creative"]


def parse_varied(arms, store=None):
    sentence = _shared_sentence(arms, "changed_element")
    if sentence and not VAGUE_CHANGE.search(sentence):
        text = re.sub(r"^(?:Primary|secondary)\s+", "", _noun_phrase(sentence.rstrip(".")))
        if re.match(r"^[A-Z][a-z]", text):
            text = text[0].lower() + text[1:]
        return [text]
    if store is not None:
        varied = _copy_difference(store, arms)
        if varied != ["presentation"]:
            return varied
    for a in arms:
        m = re.search(r"changed (?:both )?(?:the )?([a-z ,]+?)(?: and ([a-z ,]+))?[.!?]", a["changed_element"] or "", re.I)
        if m and not VAGUE_CHANGE.search(m.group(1)):
            items = [m.group(1).strip()] + ([m.group(2).strip()] if m.group(2) else [])
            return items
    return ["presentation"]


def parse_held_fixed(arms):
    out = []
    for a in arms:
        m = re.search(r"shared (.+?)(?:\.|$)", a["held_fixed"] or "", re.I)
        if m:
            items = re.split(r",\s*and\s+|,\s*|\s+and\s+", m.group(1))
            out = [re.sub(r"^(?:and|the)\s+", "", i.strip(" .")) for i in items if i.strip(" .")]
            break
    if not out:
        out = ["audience", "placement", "offer"]
    return out


def _arm_clause(arm, req):
    o, s = arm["outcome"], arm["secondary"]
    name = M.humanize(req["success_event"])
    if o["status"] == "pending":
        first = f"{arm['arm_id']} ({', '.join(arm['ad_ids'])}) is pending for {name} (expected {M.fmt_date(o['settles_on'])})"
    elif o["status"] == "confirmed" and o["value"]:
        first = (f"{arm['arm_id']} ({', '.join(arm['ad_ids'])}) produced {num(o['value'])} {M.outcome_noun(o['value'], req['success_event'])}"
                 f" on {money(arm['spend_usd'])}" + (f" at {money(arm['cpo'])} each" if arm["cpo"] else ""))
    else:
        first = f"{arm['arm_id']} ({', '.join(arm['ad_ids'])}) has no confirmed {name}"
    label = M.metric_label(req["secondary_metric"])
    if s["status"] == "confirmed":
        verdict = "within" if arm["meets_limit"] else "outside"
        second = (f"{label} {s['value']:.2f}% ({num(s['numerator'])} of {num(s['denominator'])}), {verdict} the "
                  f"{secondary_limit(req):g}% limit")
    elif s["status"] == "pending":
        second = f"{label} is pending (expected {M.fmt_date(s['settles_on'])})"
    else:
        second = f"{label} is unavailable"
    return f"{first}; {second}."


def analyzed_comparisons(pack, extra=None, store=None):
    """Completed comparisons as they must appear in ``comparisons_json``."""
    out = []
    for t in arm_table(pack):
        arms = t["arms"]
        finding = " ".join(_arm_clause(a, pack["req"]) for a in arms)
        entry = {"status": "analyzed", "comparison_id": t["comparison_id"], "arms": [a["arm_id"] for a in arms],
                 "varied": parse_varied(arms, store), "held_fixed": parse_held_fixed(arms), "finding": finding}
        out.append(entry)
    return out + [e for e in (extra or []) if e.get("status") != "analyzed"]


def _extra_checks(store, p, directive):
    """Other reviews the request requires besides the secondary metric (e.g. a zero-misroute audit)."""
    out = []
    for audit in directive.get("extra_audits") or []:
        state = extra_check(store, p, audit["metric"]) if store else {"value": None, "status": "unavailable"}
        out.append({"name": audit["metric"], "value": state["value"], "unit": "percent", "status": state["status"],
                    "operator": audit["operator"], "limit": audit["limit"],
                    "meets_limit": M.meets_limit(state["value"], audit["operator"], audit["limit"])})
    return out


def decision_metrics(pack, directive, plan, store=None):
    """One entry per ad and eligible placement that affects the decision."""
    req = pack["req"]
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in plan["allocations"]}
    ordered = list(plan.get("funded") or []) + [p for p in plan.get("ranked") or [] if (p["ad_id"], p["scope_id"]) not in funded]
    seen = {(p["ad_id"], p["scope_id"]) for p in ordered}
    ordered += [p for p, _ in plan.get("excluded") or [] if (p["ad_id"], p["scope_id"]) not in seen]
    seen |= {(p["ad_id"], p["scope_id"]) for p in ordered}
    ordered += [p for p, _ in plan.get("blocked") or [] if (p["ad_id"], p["scope_id"]) not in seen]

    def with_checks(entry, p):
        if directive.get("extra_audits"):
            entry["additional_checks"] = _extra_checks(store, p, directive)
        return entry

    if plan.get("mode") == "blocks":
        # reservation blocks: report the projection, keeping the historical counts beside it
        entries = []
        for o in plan["options"]:
            p = o["placement"]
            if o["projected"] is None:
                entries.append(decision_entry(req, directive, p))
                continue
            if req["objective"] == "net_value":
                primary = {"name": "net_value", "value": o["net"], "unit": "USD", "status": "projected"}
            else:
                primary = {"name": "max_confirmed_outcomes", "value": o["projected"], "unit": "count", "status": "projected"}
            entries.append(decision_entry(req, directive, p, primary=primary, reservation_usd=o["price"], projected_outcomes=o["projected"],
                                          net_value_usd=o["net"], allocation_usd=plan.get("block_allocations", {}).get((p["ad_id"], p["scope_id"]))))
        return entries

    if plan.get("mode") == "fixed_options":
        # the request quotes the bookings: report the quoted projection of every part of the chosen options
        placements = {(p["ad_id"], p["scope_id"]): p for p in pack["placements"]}
        best = plan.get("best")
        parts, spent, seen = [], {}, set()
        for opt in (plan.get("chosen_options") or []) if best else (plan.get("options") or []):
            for part in opt.get("parts", []):
                key = (part["ad_id"], part["scope_id"])
                spent[key] = round(spent.get(key, 0) + part["spend"], 2)
                if key not in seen:
                    seen.add(key)
                    parts.append(part)
        entries = []
        for part in parts:
            p = placements.get((part["ad_id"], part["scope_id"]))
            if p is None:
                continue
            if req["objective"] == "net_value":
                value = unit_value(req, directive, p["ad_id"]) or 0
                primary = {"name": "net_value", "value": round(part["outcomes"] * value - part["spend"], 2), "unit": "USD", "status": "projected"}
            else:
                primary = {"name": req["objective"], "value": part["outcomes"], "unit": "count", "status": "projected"}
            secondary = decision_entry(req, directive, p)["secondary"]
            if best:
                # the limit is tested on the combined booking, not on one part
                secondary = {**secondary, "value": best["rate"], "status": "projected", "meets_limit": best["meets"],
                             "numerator": best["uninstalls"], "denominator": best["installs"]}
            entries.append(decision_entry(req, directive, p, primary=primary, secondary=secondary, reservation_usd=spent[(part["ad_id"], part["scope_id"])],
                                          projected_outcomes=part["outcomes"]))
        return entries

    entries = []
    for p in ordered:
        entry = with_checks(decision_entry(req, directive, p), p)
        worst = (directive.get("worst_cases") or {}).get(p["ad_id"])
        if worst and worst.get("cohort"):
            entry["secondary"] = {**entry["secondary"], "value": worst["worst_pct"], "status": "projected", "meets_limit": worst["passes"],
                                  "best_case_pct": worst["best_pct"], "worst_case_pct": worst["worst_pct"],
                                  "tolerated_additional_misroutes": worst["tolerated"]}
        entries.append(entry)
    return entries


def select_evidence(pack, catalog, plan=None):
    """Evidence for the plan: every report behind a candidate plus the limits and deliveries in force."""
    cat = {c["source_id"]: c for c in catalog}
    order = []
    eligible = [p for p in pack["placements"] if p["eligible"]]
    others = [p for p in pack["placements"] if not p["eligible"]]

    def add(sid):
        if sid and sid in cat and cat[sid] not in order:
            order.append(cat[sid])

    add(pack["case_id"])
    for group in (eligible, others):
        scopes = OrderedDict()
        for p in group:
            scopes.setdefault(p["scope_id"], []).append(p)
        for sid, ps in scopes.items():
            add(sid)
            for p in ps:
                for r in p["deliveries"]:
                    add(r["outcome"]["report_id"])
                    add(r["secondary"]["report_id"])
                if p["ad_limit"]["current"]:
                    add(p["ad_limit"]["current"]["limit_id"])
        for p in group:
            for r in p["deliveries"]:
                add(r["delivery_id"])
                for seg in r["segments"]:
                    add(seg["segment_report_id"])
            add(p["ad_id"])
    for t in pack["ab_tests"]:
        add(t["comparison_id"])
    for m in pack["mentioned_deliveries"]:
        add(m.get("delivery_id"))
    return [{"source_id": c["source_id"], "detail": c["detail"]} for c in order]


def merge_evidence(required, selected):
    """Keep model-selected citations and append any deterministic evidence it omitted."""
    merged, seen = [], set()
    for entry in list(selected or []) + list(required or []):
        if not isinstance(entry, dict):
            continue
        source_id = str(entry.get("source_id") or "")
        if not source_id or source_id in seen:
            continue
        seen.add(source_id)
        merged.append({"source_id": source_id, "detail": str(entry.get("detail") or "")})
    return merged


def _excluded_clause(reason, p, req):
    sec = p["secondary"]
    if reason == "secondary metric misses the limit":
        return (f"{p['ad_id']} in {p['region']} missed the {secondary_limit(req):g}% {req['secondary_metric'].replace('_', ' ')} limit "
                f"at {sec['value']:.2f}%")
    if reason == "secondary metric is pending":
        return f"{p['ad_id']} in {p['region']} cannot be booked while its {req['secondary_metric'].replace('_', ' ')} is pending (expected {M.fmt_date(sec['settles_on'])})"
    if reason == "qualifying outcome is pending":
        return f"{p['ad_id']} in {p['region']} has a qualifying outcome that is still pending (expected {M.fmt_date(p['outcome']['settles_on'])})"
    if reason == "no confirmed qualifying outcome":
        return f"{p['ad_id']} in {p['region']} has no confirmed qualifying outcome"
    if reason == "secondary metric unavailable":
        return f"{p['ad_id']} in {p['region']} has no {req['secondary_metric'].replace('_', ' ')} report"
    if reason.startswith("creative does not meet"):
        detail = reason.split(":", 1)[1].strip()
        if "unverified" in detail or "not inspected" in detail:
            return (f"{p['ad_id']} in {p['region']} cannot be approved yet because its creative has not been checked against "
                    f"the signed placement requirement ({detail})")
        return (f"{p['ad_id']} in {p['region']} is not funded because its creative does not meet the signed placement "
                f"requirement ({detail})")
    if reason.startswith("unproven option"):
        return f"{p['ad_id']} in {p['region']} is unproven ({reason.split(':')[1].strip()})"
    if reason.startswith("outside"):
        return f"{p['ad_id']} in {p['region']} is outside the placements named in the request"
    if reason == "no positive net value at the stated contribution":
        return f"{p['ad_id']} in {p['region']} does not earn back its cost at the stated contribution"
    if reason.startswith("request defers"):
        return f"{p['ad_id']} is deferred by the request"
    if reason.startswith("the separate"):
        return f"{p['ad_id']} in {p['region']} is not funded because {reason}"
    return f"{p['ad_id']} in {p['region']} is not fundable ({reason})"


def limit_text(limit):
    return f"{limit:g}%" if limit is not None else "signed"


def template_rationale(pack, directive, plan, metrics):
    """A correct, plain-language rationale built only from computed values."""
    req = pack["req"]
    event = M.humanize(req["success_event"])
    limit = secondary_limit(req)
    label = req["secondary_metric"].replace("_", " ")
    funded = plan.get("funded") or []
    sentences = []
    if plan.get("mode") == "blocks":
        parts = []
        for o in plan["options"]:
            p = o["placement"]
            if o["projected"] is None:
                parts.append(f"{p['ad_id']} cannot be projected ({o['reason']})")
            elif req["objective"] == "net_value":
                parts.append(f"{p['ad_id']} projects {o['projected']} outcomes and {money(o['net'])} net value at its {money(o['price'])} block price")
            else:
                parts.append(f"{p['ad_id']} projects {o['projected']} outcomes at its {money(o['price'])} block price")
        sentences.append("Projected whole outcomes for each reservation: " + "; ".join(parts) + ".")
        chosen = plan.get("chosen")
        if chosen:
            p = chosen["placement"]
            sentences.append(f"Book the {p['ad_id']} block in {p['region']} for {money(chosen['price'])} because it gives the best result of the reservations that pass the {limit:g}% {label} limit.")
        else:
            sentences.append(f"Book none of them: no reservation qualifies inside the {limit:g}% {label} limit with a positive result, so the budget stays unallocated.")
    elif plan.get("best"):
        b = plan["best"]
        names = ", ".join(o.get("name", f"option {i}") for i, o in enumerate(plan["options"]) if o in (plan.get("chosen_options") or []))
        sentences.append(f"Book {names} for {money(b['cost'])}: together they project {b['outcomes']} {M.outcome_noun(b['outcomes'], req['success_event'])}.")
        sentences.append(f"The combined projected {label} is {b['rate']:.2f}% ({b['uninstalls']} of {b['installs']}), which is within the {limit:g}% limit.")
        if b.get("market_rates"):
            counts = {}
            for opt in plan.get("chosen_options") or []:
                for part in opt.get("parts", []):
                    c = counts.setdefault(part["scope_id"], [0, 0, part.get("region") or part["scope_id"]])
                    c[0] += part.get("installs", 0)
                    c[1] += part.get("uninstalls", 0)
            parts_txt = [f"{c[2]} at {b['market_rates'][sid]:.2f}% ({c[1]} of {c[0]})" for sid, c in counts.items() if sid in b["market_rates"]]
            if parts_txt:
                sentences.append(f"That is inside the {directive.get('per_market_limit'):g}% cap in every funded market: " + ", ".join(parts_txt) + ".")
        for r in plan.get("rejected") or []:
            sentences.append(f"{r['name']} is not booked because {r['reason']}.")
    elif plan.get("mode") == "fixed_options":
        for r in plan.get("rejected") or []:
            sentences.append(f"{r['name']} is not booked because {r['reason']}.")
        sentences.append("No booking option satisfies every rule in the request, so the budget stays unallocated.")
    else:
        for a in plan["allocations"]:
            p = next((x for x in funded if x["ad_id"] == a["ad_variant_id"] and x["scope_id"] == a["scope"]["scope_id"]), None)
            if not p:
                continue
            bits = []
            if req["objective"] == "cost_per_outcome":
                bits.append(f"{money(p['cpo'])} per {event}")
            elif req["objective"] == "net_value":
                v = decision_entry(req, directive, p)["primary"]["value"]
                bits.append(f"{money(v)} historical net value")
            else:
                bits.append(f"{num(p['outcome']['value'])} confirmed {M.outcome_noun(p['outcome']['value'], req['success_event'])}")
            sec = p["secondary"]
            worst = (directive.get("worst_cases") or {}).get(p["ad_id"])
            if sec["status"] == "confirmed" and sec["value"] is not None:
                bits.append(f"{sec['value']:.2f}% {label} against the {limit_text(limit)} limit")
            elif worst and worst.get("cohort"):
                # the review is unfinished: the request asks for the rate if every unresolved review failed
                bits.append(f"a worst-case {label} of {worst['worst_pct']:.2f}% if all {worst['unresolved']} unresolved reviews fail, "
                            f"inside the {limit_text(limit)} limit")
            else:
                bits.append(f"{label} {sec['status']}")
            entry = next((m for m in metrics if m.get("ad_variant_id") == a["ad_variant_id"] and m.get("scope", {}).get("scope_id") == p["scope_id"]), {})
            for check in entry.get("additional_checks") or []:
                bits.append(f"the separate {check['name'].replace('_', ' ')} review is {_rate(check)}" if check["value"] is not None
                            else f"the separate {check['name'].replace('_', ' ')} review is {check['status']}")
            limit_row = p["ad_limit"]["current"]
            capped = []
            if limit_row is not None and limit_row["max_spend_usd"] is not None and abs(a["allocation_usd"] - limit_row["max_spend_usd"]) < 0.005:
                capped.append("its signed ad limit")
            if p["scope_cap"] is not None and abs(a["allocation_usd"] - p["scope_cap"]) < 0.005:
                capped.append("the placement spend cap")
            sentences.append(f"Fund {a['ad_variant_id']} in {p['region']} with {money(a['allocation_usd'])}: " + ", ".join(bits) + "."
                             + (f" The amount is bounded by {' and '.join(capped)}." if capped else ""))
        if not plan["allocations"]:
            reasons = [r for _, r in plan.get("excluded") or []]
            if reasons and all(r.startswith("creative does not meet") for r in reasons):
                sentences.append("No placement can be approved today: the creatives have not been checked against the signed placement requirement.")
            else:
                sentences.append(f"No placement can be funded today: none combines a confirmed {event} with a {label} inside the {limit:g}% limit.")
        excluded = plan.get("excluded") or []
        if excluded:
            sentences.append("Not funded: " + "; ".join(_excluded_clause(r, p, req) for p, r in excluded[:6]) + ".")
        blocked = plan.get("blocked") or []
        if blocked:
            sentences.append("Left unfunded because the money ran out: " + "; ".join(f"{p['ad_id']} in {p['region']}" for p, _ in blocked[:4]) + ".")
    unallocated = plan["unallocated_budget_usd"]
    if unallocated > 0:
        why = "no remaining placement has confirmed evidence inside the secondary limit"
        if plan.get("mode") == "blocks":
            why = "the request allows no partial booking"
        elif plan.get("mode") == "fixed_options":
            why = "the remaining booking options overlap the booked one or break a rule in the request, and an option cannot be bought in part"
        sentences.append(f"{money(unallocated)} stays unallocated because {why}.")
    return " ".join(s for s in sentences if s)
