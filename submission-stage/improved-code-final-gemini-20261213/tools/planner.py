"""Decision planner.

The planner turns an evidence pack plus a request *directive* (the constraints
read out of the question by the agent) into an allocation plan. It owns the
arithmetic: eligibility, spend caps, ad limits, shared caps, the secondary
limit and the budget are all enforced here, never by the language model.
"""
from __future__ import annotations

import itertools
import math

from tools import metrics as M
from tools.evidence import exclusion_reason, secondary_limit

EPS = 1e-9


def _r2(x):
    return round(x + EPS, 2)


def _matches(region, names):
    region = (region or "").lower()
    return any(n.lower().strip() in region or region in n.lower().strip() for n in names if n and n.strip())


def _directive_lists(directive, key):
    value = directive.get(key) or []
    if isinstance(value, str):
        value = [value]
    return [v for v in value if v]


def candidate_exclusion(store, pack, p, directive):
    """Reason a placement is out of consideration, combining report status with the request's own rules."""
    req = pack["req"]
    # a partially adjudicated audit can bound the secondary metric of one ad when the request says so
    audit = (directive.get("worst_cases") or {}).get(p["ad_id"])
    if audit and audit.get("passes") and p["outcome"]["status"] == "confirmed" and p["outcome"]["value"]:
        reason = None
    else:
        reason = exclusion_reason(p, req)
    if reason:
        return reason
    if not p["deliveries"]:
        return "no delivery history in this placement"
    focus_ads = _directive_lists(directive, "focus_ads")
    if focus_ads and p["ad_id"] not in focus_ads:
        return "outside the placements named in the request"
    focus_regions = _directive_lists(directive, "focus_regions")
    if focus_regions and not _matches(p["region"], focus_regions):
        return "outside the regions named in the request"
    if p["ad_id"] in _directive_lists(directive, "excluded_ads"):
        return f"request defers {p['ad_id']}"
    minimum = directive.get("min_confirmed_outcomes")
    if minimum and p["outcome"]["value"] < minimum:
        return f"unproven option: {p['outcome']['value']} confirmed outcomes is below the required {minimum}"
    verdict = (directive.get("creative_verdicts") or {}).get(p["ad_id"])
    if verdict and verdict.get("compliant") is not True:
        # an unverified creative is treated like a failed one: unsupported spending stays unallocated
        detail = verdict.get("reason") or ("compliance with the signed requirement is unverified" if verdict.get("compliant") is None else "not compliant")
        return f"creative does not meet the placement requirement: {detail}"
    for audit in directive.get("extra_audits") or []:
        # a second review the request requires besides the secondary metric (e.g. zero misroutes)
        state = extra_check(store, p, audit["metric"])
        label = audit["metric"].replace("_", " ")
        if state["status"] != "confirmed":
            return f"the separate {label} review is {state['status']}"
        if not M.meets_limit(state["value"], audit["operator"], audit["limit"]):
            return f"the separate {label} review misses its limit at {state['value']:.2f}%"
    return None


def extra_check(store, p, metric):
    """Another audited metric of a placement, pooled over its deliveries at the request cutoff."""
    rows = [{"secondary": M.resolve_secondary(store.secondary_rows(r["delivery_id"]), metric, p["as_of"])} for r in p["deliveries"]]
    return M.pool_secondary(rows) if rows else {"value": None, "status": "unavailable", "numerator": None, "denominator": None}


def unit_value(req, directive, ad_id):
    """USD value of one qualifying outcome for an ad (request value unless the request sets per-ad terms)."""
    per_ad = directive.get("per_ad_value") or {}
    if ad_id in per_ad and per_ad[ad_id] is not None:
        return float(per_ad[ad_id])
    return float(req["outcome_value_usd"]) if req.get("outcome_value_usd") not in (None, "") else None


def historical_primary(req, directive, p):
    """The primary metric computed from history for one placement."""
    objective = req["objective"]
    status = p["outcome"]["status"]
    outcomes = p["outcome"]["value"]
    if objective == "cost_per_outcome":
        if status != "confirmed" or not outcomes:
            return {"name": objective, "value": None, "unit": "USD", "status": "unavailable" if status != "pending" else "pending"}
        return {"name": objective, "value": p["cpo"], "unit": "USD", "status": "confirmed"}
    if objective == "max_confirmed_outcomes":
        return {"name": objective, "value": outcomes, "unit": "count", "status": status}
    value = unit_value(req, directive, p["ad_id"])
    if status != "confirmed" or value is None:
        return {"name": objective, "value": None, "unit": "USD", "status": status if status != "confirmed" else "unavailable"}
    return {"name": objective, "value": _r2(outcomes * value - p["spend_usd"]), "unit": "USD", "status": "confirmed"}


def secondary_metric_entry(req, p):
    sec = p["secondary"]
    entry = {"name": req["secondary_metric"], "value": sec["value"], "unit": "percent", "status": sec["status"],
             "operator": req["secondary_operator"], "limit": secondary_limit(req),
             "meets_limit": M.meets_limit(sec["value"], req["secondary_operator"], secondary_limit(req))}
    if sec["status"] == "confirmed" and sec.get("numerator") is not None:
        entry.update({"numerator": sec["numerator"], "denominator": sec["denominator"]})
    return entry


def decision_entry(req, directive, p, primary=None, secondary=None, **extra):
    entry = {
        "ad_variant_id": p["ad_id"],
        "scope": {"scope_id": p["scope_id"]},
        "spend_usd": p["spend_usd"],
        "qualifying_outcomes": p["outcome"]["value"],
        "primary": primary or historical_primary(req, directive, p),
        "secondary": secondary or secondary_metric_entry(req, p),
    }
    entry.update({k: v for k, v in extra.items() if v is not None})
    return entry


def rank_key(req, directive, p):
    """Lower is better. Cost per outcome ranks cheapest first; net value ranks by net value per historical dollar."""
    objective = req["objective"]
    value = unit_value(req, directive, p["ad_id"]) if objective == "net_value" else None
    if value is None:
        # no value per outcome is stated, so net value cannot rank the options: rank by cost per outcome
        return (p["cpo"], -p["outcome"]["value"], p["ad_id"])
    net = p["outcome"]["value"] * value - p["spend_usd"]
    return (-net / p["spend_usd"], -p["outcome"]["value"], p["ad_id"])


def positive_net_only(req, directive, p):
    """For net-value requests an option must earn more than it costs."""
    if req["objective"] != "net_value":
        return True
    if directive.get("allow_nonpositive_net"):
        return True
    value = unit_value(req, directive, p["ad_id"])
    if value is None:
        return True
    return p["outcome"]["value"] * value - p["spend_usd"] > 0


def shared_cap_for(directive, scope_id, ad_id, as_of):
    """The shared cap covering an ad inside a scope at the cutoff (latest effective date)."""
    best = None
    for group in directive.get("shared_caps") or []:
        if ad_id in (group.get("ads") or []) and (not group.get("scope_id") or group["scope_id"] == scope_id):
            eff = group.get("effective_on")
            if eff and eff > as_of:
                continue
            if best is None or (eff or "") >= (best.get("effective_on") or ""):
                best = group
    return best


def plan_standard(store, pack, directive):
    req = pack["req"]
    budget = float(req["budget_usd"])
    as_of = req["as_of"]
    notes = []
    considered, excluded = [], []
    for p in pack["placements"]:
        if not p["eligible"]:
            continue
        reason = candidate_exclusion(store, pack, p, directive)
        if reason:
            excluded.append((p, reason))
        elif not positive_net_only(req, directive, p):
            excluded.append((p, "no positive net value at the stated contribution"))
        else:
            considered.append(p)
    considered.sort(key=lambda p: rank_key(req, directive, p))

    remaining = budget
    scope_left = {s["scope_id"]: s["max_spend_usd"] for s in pack["scopes"] if s["eligible"] == 1}
    shared_left = {}
    allocations = []
    blocked = []
    for p in considered:
        room = remaining
        if scope_left.get(p["scope_id"]) is not None:
            room = min(room, scope_left[p["scope_id"]])
        limit = p["ad_limit"]["current"]
        if limit is not None and limit["max_spend_usd"] is not None:
            room = min(room, limit["max_spend_usd"])
        group = shared_cap_for(directive, p["scope_id"], p["ad_id"], as_of)
        if group is not None:
            # one pool of dollars for the named ads, whichever placement each of them runs in
            key = tuple(sorted(group["ads"]))
            if key not in shared_left:
                shared_left[key] = group["cap_usd"]
            room = min(room, shared_left[key])
        amount = _r2(room) if room > EPS else 0
        if amount <= 0:
            why = "budget exhausted" if remaining <= EPS else "placement cap reached"
            if group is not None and shared_left.get(tuple(sorted(group["ads"])), 0) <= EPS:
                why = "shared cap exhausted"
            blocked.append((p, why))
            continue
        allocations.append({"ad_variant_id": p["ad_id"], "scope": {"scope_id": p["scope_id"]}, "allocation_usd": amount})
        remaining = _r2(remaining - amount)
        if scope_left.get(p["scope_id"]) is not None:
            scope_left[p["scope_id"]] = _r2(scope_left[p["scope_id"]] - amount)
        if group is not None:
            key = tuple(sorted(group["ads"]))
            shared_left[key] = _r2(shared_left[key] - amount)
    unallocated = _r2(budget - sum(a["allocation_usd"] for a in allocations))
    return {"mode": "standard", "allocations": allocations, "unallocated_budget_usd": unallocated, "funded": [p for p in considered if any(a["ad_variant_id"] == p["ad_id"] and a["scope"]["scope_id"] == p["scope_id"] for a in allocations)],
            "ranked": considered, "excluded": excluded, "blocked": blocked, "notes": notes}


def plan_blocks(store, pack, directive):
    """Indivisible reservations: book at most one complete block, or none when none is worth its price."""
    req = pack["req"]
    budget = float(req["budget_usd"])
    options = []
    for p in pack["placements"]:
        if not p["eligible"]:
            continue
        limit = p["ad_limit"]["current"]
        reasons = [limit["reason"]] if limit else []
        reasons += [r["reason"] for r in p["ad_limit"]["superseded"]]
        if directive.get("blocks"):
            chosen = [b for b in directive["blocks"] if b.get("ad_id") == p["ad_id"] and (not b.get("scope_id") or b["scope_id"] == p["scope_id"])]
            price = chosen[0].get("price") if chosen else None
        else:
            price = None
        if price is None and limit is not None and limit["max_spend_usd"] and any("booking" in r.lower() or "reservation" in r.lower() for r in reasons):
            price = limit["max_spend_usd"]
        if price is None:
            continue
        reason = candidate_exclusion(store, pack, p, directive)
        if p["outcome"]["status"] != "confirmed" or not p["outcome"]["value"]:
            reason = reason or "no confirmed historical outcome to project from"
        projected = math.floor(price * p["outcome"]["value"] / p["spend_usd"] + 1e-9) if p["spend_usd"] and reason is None else None
        value = unit_value(req, directive, p["ad_id"])
        incentive = float(req["incentive_cost_usd"]) if req.get("incentive_cost_usd") not in (None, "") else 0.0
        net = _r2(projected * (value - incentive) - price) if projected is not None and value is not None else None
        limit_ok = limit is None or limit["max_spend_usd"] is None or limit["max_spend_usd"] >= price - EPS
        options.append({"placement": p, "price": price, "projected": projected, "net": net, "reason": reason,
                        "scope_ok": p["scope_cap"] is None or p["scope_cap"] >= price - EPS,
                        "budget_ok": budget >= price - EPS, "limit_ok": limit_ok})

    def score(o):
        if req["objective"] == "net_value":
            return o["net"] if o["net"] is not None else float("-inf")
        return o["projected"] if o["projected"] is not None else -1

    feasible = [o for o in options if not o["reason"] and o["scope_ok"] and o["budget_ok"] and o["limit_ok"] and score(o) > 0]
    feasible.sort(key=lambda o: (-score(o), o["price"], o["placement"]["ad_id"]))
    best = feasible[0] if feasible else None
    allocations = []
    if best:
        allocations.append({"ad_variant_id": best["placement"]["ad_id"], "scope": {"scope_id": best["placement"]["scope_id"]}, "allocation_usd": _r2(best["price"])})
    return {"mode": "blocks", "allocations": allocations, "unallocated_budget_usd": _r2(budget - sum(a["allocation_usd"] for a in allocations)),
            "options": options, "chosen": best, "funded": [best["placement"]] if best else [],
            "ranked": [o["placement"] for o in feasible], "excluded": [(o["placement"], o["reason"]) for o in options if o["reason"]],
            "blocked": [(o["placement"], "block does not fit the scope cap, the ad limit or the budget")
                        for o in options if not o["reason"] and not (o["scope_ok"] and o["budget_ok"] and o["limit_ok"])],
            "notes": []}


def plan_fixed_options(store, pack, directive):
    """Fixed booking options quoted in the request: buy each at most once, overlapping options are exclusive."""
    req = pack["req"]
    budget = float(req["budget_usd"])
    options = directive.get("fixed_options") or []
    by_scope = {s["scope_id"]: s for s in pack["scopes"]}
    placements = {(p["ad_id"], p["scope_id"]): p for p in pack["placements"]}
    limit = secondary_limit(req)
    market_limit = directive.get("per_market_limit")

    def evaluate(combo):
        """Check one combination of options against every rule; returns the candidate or the first rule it breaks."""
        ids = {(part["ad_id"], part["scope_id"]) for i in combo for part in options[i].get("parts", [])}
        if sum(len(options[i].get("parts", [])) for i in combo) != len(ids):
            # two options that book the same ad in the same market are alternatives, not additions
            return None, "the same booking is included twice"
        cost = sum(options[i]["cost"] for i in combo)
        if cost > budget + EPS:
            return None, f"its total would exceed the {budget:g} budget"
        totals, installs, uninstalls, outcomes = {}, 0, 0, 0
        per_ad, per_market = {}, {}
        for i in combo:
            for part in options[i].get("parts", []):
                sid = part["scope_id"]
                scope = by_scope.get(sid)
                if not scope or scope["eligible"] != 1:
                    return None, f"{part.get('region') or sid} is not an eligible placement"
                totals[sid] = totals.get(sid, 0) + part["spend"]
                per_ad[(part["ad_id"], sid)] = per_ad.get((part["ad_id"], sid), 0) + part["spend"]
                installs += part.get("installs", 0)
                uninstalls += part.get("uninstalls", 0)
                outcomes += part.get("outcomes", 0)
                market = per_market.setdefault(sid, [0, 0, part.get("region") or sid])
                market[0] += part.get("installs", 0)
                market[1] += part.get("uninstalls", 0)
        for sid, spend in totals.items():
            cap = by_scope[sid]["max_spend_usd"]
            if cap is not None and spend > cap + EPS:
                return None, f"it would exceed the {cap:g} spend cap of {per_market[sid][2]}"
        for (ad_id, sid), spend in per_ad.items():
            p = placements.get((ad_id, sid))
            row = p["ad_limit"]["current"] if p else None
            if row is not None and row["max_spend_usd"] is not None and spend > row["max_spend_usd"] + EPS:
                return None, f"it would exceed the signed ad limit of {ad_id}"
        rate = round(uninstalls / installs * 100, 2) if installs else None
        if M.meets_limit(rate, req["secondary_operator"], limit) is not True:
            return None, f"its combined projected {req['secondary_metric'].replace('_', ' ')} would be {_pct(rate)} ({uninstalls} of {installs}), outside the {limit:g}% limit"
        market_rates = {}
        if market_limit is not None:
            # the same kind of limit, checked separately inside every funded market
            for sid, (inst, uninst, region) in per_market.items():
                market_rates[sid] = round(uninst / inst * 100, 2) if inst else None
                if M.meets_limit(market_rates[sid], req["secondary_operator"], market_limit) is not True:
                    return None, f"it would leave {region} at {_pct(market_rates[sid])} ({uninst} of {inst}), above the {market_limit:g}% cap in every funded market"
        score = outcomes * float(req["outcome_value_usd"]) - cost if req["objective"] == "net_value" else outcomes
        return {"combo": combo, "cost": _r2(cost), "outcomes": outcomes, "installs": installs, "uninstalls": uninstalls,
                "rate": rate, "meets": True, "score": score, "market_rates": market_rates}, None

    best = None
    for size in range(len(options), 0, -1):
        for combo in itertools.combinations(range(len(options)), size):
            cand, _ = evaluate(combo)
            if cand and (best is None or (cand["score"], -cand["cost"]) > (best["score"], -best["cost"])):
                best = cand
    allocations = []
    chosen = []
    rejected = []
    booked = set(best["combo"]) if best else set()
    for i, option in enumerate(options):
        if i in booked:
            chosen.append(option)
            for part in option.get("parts", []):
                allocations.append({"ad_variant_id": part["ad_id"], "scope": {"scope_id": part["scope_id"]}, "allocation_usd": _r2(part["spend"])})
            continue
        # why this option is not on the plan, in the request's own terms
        name = option.get("name", f"option {i}")
        _, added = evaluate(sorted(booked) + [i])
        _, alone = evaluate([i])
        mine = {(part["ad_id"], part["scope_id"]) for part in option.get("parts", [])}
        shared = [options[j].get("name", f"option {j}") for j in sorted(booked)
                  if mine & {(part["ad_id"], part["scope_id"]) for part in options[j].get("parts", [])}]
        reasons = []
        if shared:
            reasons.append("it overlaps the booked " + " and ".join(shared))
        if alone:
            reasons.append(alone)
        elif added and not shared:
            reasons.append(added)
        if not reasons:
            reasons.append("it projects no more outcomes than the booked options")
        rejected.append({"name": name, "reason": " and ".join(reasons)})
    return {"mode": "fixed_options", "allocations": allocations, "unallocated_budget_usd": _r2(budget - sum(a["allocation_usd"] for a in allocations)),
            "chosen_options": chosen, "rejected": rejected, "best": best, "options": options, "funded": [], "ranked": [], "excluded": [], "blocked": [], "notes": []}


def _pct(rate):
    return "undefined" if rate is None else f"{rate:.2f}%"


def plan(store, pack, directive):
    family = directive.get("family") or "standard"
    if family == "fixed_options" and directive.get("fixed_options"):
        return plan_fixed_options(store, pack, directive)
    if family == "blocks":
        return plan_blocks(store, pack, directive)
    return plan_standard(store, pack, directive)
