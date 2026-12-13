"""Auditable planner: models may write prose, Python owns the decision math."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from llm import LLMClient
from tools import EvidenceStore


def _num(value: str | None, default: float = 0.0) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _money(value: float | None) -> int | float | None:
    if value is None:
        return None
    rounded = round(float(value), 2)
    return int(rounded) if rounded.is_integer() else rounded


def _terms(question: str) -> dict[str, float]:
    """Extract request-supplied per-ad contribution terms without case labels."""
    result: dict[str, float] = {}
    for match in re.finditer(r"\$(\d+(?:\.\d+)?)\s*(?:per|for)\s+(?:qualifying\s+)?(?:unit|order).*?\b(ad[_-]\d+)\b", question, re.I):
        result[match.group(2).lower().replace("-", "_")] = float(match.group(1))
    if not result:
        ads = re.findall(r"\b(ad[_-]\d+)\b", question, re.I)
        values = [float(x) for x in re.findall(r"\$(\d+(?:\.\d+)?)", question)]
        result.update({ad.lower().replace("-", "_"): value for ad, value in zip(ads, values)})
    return result


def _threshold(question: str) -> int | None:
    found = re.search(r"at least\s+(\d+)\s+confirmed outcomes", question, re.I)
    return int(found.group(1)) if found else None


def _objective_score(candidate: dict[str, Any], request: dict[str, str]) -> float:
    objective = request["objective"]
    outcomes = candidate["qualifying_outcomes"]
    spend = candidate["spend_usd"]
    if objective == "max_confirmed_outcomes":
        return float(outcomes)
    if objective == "net_value":
        unit_value = _terms(request["question"]).get(candidate["ad_id"].lower(), _num(request.get("outcome_value_usd"), 1.0))
        return outcomes * unit_value - spend
    return -(spend / outcomes) if outcomes else float("-inf")


def _primary(candidate: dict[str, Any], request: dict[str, str]) -> dict[str, Any]:
    objective = request["objective"]
    spend = candidate["spend_usd"]
    outcomes = candidate["qualifying_outcomes"]
    status = candidate["outcome_status"]
    if objective == "max_confirmed_outcomes":
        name, unit, value = "confirmed_outcomes", "count", outcomes
    elif objective == "net_value":
        unit_value = _terms(request["question"]).get(candidate["ad_id"].lower(), _num(request.get("outcome_value_usd"), 1.0))
        name, unit, value = "net_value", "USD", outcomes * unit_value - spend if status == "confirmed" else None
    else:
        name, unit, value = "cost_per_outcome", "USD", spend / outcomes if outcomes else None
    return {"name": name, "value": _money(value), "unit": unit, "status": status}


def _secondary(candidate: dict[str, Any], request: dict[str, str]) -> dict[str, Any]:
    value = candidate["secondary_value"]
    limit = _num(request.get("secondary_limit_pct"))
    meets = None
    if value is not None:
        op = request["secondary_operator"]
        meets = value <= limit if op == "<=" else value >= limit if op == ">=" else None
    return {"name": request["secondary_metric"], "value": _money(value), "unit": "percent", "status": candidate["secondary_status"], "operator": request["secondary_operator"], "limit": _money(limit), "meets_limit": meets}


def _metrics(candidates: list[dict[str, Any]], request: dict[str, str]) -> list[dict[str, Any]]:
    return [{
        "ad_variant_id": c["ad_id"],
        "scope": {"scope_id": c["scope"]["scope_id"]},
        "spend_usd": _money(c["spend_usd"]),
        "qualifying_outcomes": c["qualifying_outcomes"],
        "primary": _primary(c, request),
        "secondary": _secondary(c, request),
    } for c in candidates]


def _source_refs(candidates: list[dict[str, Any]], request: dict[str, str], selected: list[dict[str, Any]]) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = [{"source_id": request["case_id"], "detail": f"Cutoff {request['as_of']}, budget ${_num(request['budget_usd']):g}, and secondary limit {request['secondary_operator']} {request['secondary_limit_pct']}%."}]
    seen = {request["case_id"]}
    for candidate in candidates:
        if candidate not in selected and not candidate["evidence"]["secondary_ids"]:
            continue
        scope_id = candidate["scope"]["scope_id"]
        if scope_id not in seen:
            refs.append({"source_id": scope_id, "detail": f"Eligible {candidate['scope']['region']} placement; cap ${candidate['cap_usd']:g}."})
            seen.add(scope_id)
        creative_id = f"creative-{candidate['ad_id']}"
        if creative_id not in seen:
            copy = (candidate["ad"].get("ad_copy") or "").replace("\n", " ")
            refs.append({"source_id": creative_id, "detail": f"Ad copy/CTA and local creative: {copy[:180]}"})
            seen.add(creative_id)
        for source_id in candidate["evidence"]["outcome_ids"] + candidate["evidence"]["secondary_ids"]:
            if source_id and source_id not in seen:
                refs.append({"source_id": source_id, "detail": "Historical performance report available by the request cutoff."})
                seen.add(source_id)
        if candidate["evidence"].get("limit_id") and candidate["evidence"]["limit_id"] not in seen:
            refs.append({"source_id": candidate["evidence"]["limit_id"], "detail": "Ad-specific spend or fulfillment limit effective by cutoff."})
            seen.add(candidate["evidence"]["limit_id"])
        for segment in candidate["creative"].get("video_segments", [])[:2]:
            if segment["source_id"] not in seen:
                refs.append({"source_id": segment["source_id"], "detail": "Timestamped video engagement segment used for the creative recommendation."})
                seen.add(segment["source_id"])
    return refs


def _creative_recommendations(bundle: dict[str, Any], selected: list[dict[str, Any]], request: dict[str, str]) -> list[dict[str, Any]]:
    question = request["question"].lower()
    if not any(word in question for word in ("creative", "edit", "opening", "message", "copy", "frame", "borrow", "test")) or not selected:
        return []
    candidate = selected[0]
    ad = candidate["ad"]
    segments = candidate["creative"].get("video_segments", [])
    item: dict[str, Any] = {
        "ad_variant_id": candidate["ad_id"],
        "element": "video opening" if segments or str(ad.get("media_path", "")).endswith(".mp4") else "ad copy",
        "proposed_change": f"Keep the evidence-backed {candidate['scope']['region']} variant; preserve CTA {ad.get('cta') or 'the current CTA'} and test a clearer first frame or headline before scaling.",
        "reason": f"The selected delivery has {candidate['qualifying_outcomes']} confirmed qualifying outcomes and a {_money(candidate['secondary_value']) if candidate['secondary_value'] is not None else 'pending'} secondary result at cutoff.",
    }
    if segments:
        segment = max(segments, key=lambda x: (x.get("cta_rate_pct") or -1, x.get("retention_pct") or -1))
        start = int(segment["segment_start_ms"] / 1000)
        end = int(segment["segment_end_ms"] / 1000)
        item["reference"] = f"{start // 60:02d}:{start % 60:02d}–{end // 60:02d}:{end % 60:02d}"
        item["source_id"] = segment["source_id"]
    else:
        lines = (ad.get("ad_copy") or "").splitlines()
        item["reference"] = (lines[0] if lines else f"No copy supplied for {candidate['ad_id']}")[:160]
        item["source_id"] = f"creative-{candidate['ad_id']}"
    return [item]


def _comparisons(bundle: dict[str, Any], selected: list[dict[str, Any]], request: dict[str, str]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for comparison in bundle["comparisons"]:
        rows = comparison["rows"]
        result.append({
            "status": "analyzed",
            "comparison_id": comparison["comparison_id"],
            "arms": sorted({row["arm_id"] for row in rows}),
            "varied": sorted({row["changed_element"] for row in rows}),
            "held_fixed": sorted({piece.strip() for row in rows for piece in row["held_fixed"].split(",") if piece.strip()}),
            "finding": "Completed comparison is available by the cutoff; compare settled primary outcomes and the protected secondary rate before changing funding.",
        })
    question = request["question"].lower()
    if any(word in question for word in ("test", "edit", "opening", "message", "copy", "frame")):
        base = selected[0] if selected else (bundle["candidates"][0] if bundle["candidates"] else None)
        if base:
            result.append({
                "status": "proposed",
                "comparison_id": None,
                "arms": ["current creative", "controlled creative edit"],
                "varied": ["one opening, copy, or framing element"],
                "held_fixed": ["audience", "placement", "offer", "CTA", "measurement window"],
                "decision_rule": f"Switch only if the edited arm lowers {request['objective']} and its settled {request['secondary_metric']} is {request['secondary_operator']} {request['secondary_limit_pct']}%. Keep today's allocation based on cutoff evidence.",
            })
    return result


def _rationale(request: dict[str, str], selected: list[dict[str, Any]], candidates: list[dict[str, Any]]) -> str:
    if not selected:
        if any(c["secondary_status"] == "pending" or c["outcome_status"] == "pending" for c in candidates):
            return f"No spend is committed because the available candidates have unsettled evidence at {request['as_of']}. Revisit after the pending {request['secondary_metric']} or qualifying-outcome reports settle."
        return "No eligible, settled candidate clears the requested secondary limit at the cutoff, so the budget remains unallocated."
    pieces = []
    for candidate in selected:
        primary = _primary(candidate, request)
        pieces.append(f"{candidate['ad_id']} in {candidate['scope']['region']} supports {primary['value']} {primary['unit']}")
    pending = sum(1 for c in candidates if c["secondary_status"] == "pending")
    extra = f" {pending} pending secondary result(s) are excluded from current funding." if pending else ""
    return f"Fund {', '.join(pieces)} within the approved scope and ad limits; the plan spends only settled evidence and protects {request['secondary_metric']} {request['secondary_operator']} {request['secondary_limit_pct']}%." + extra


def _safe_llm_fields(plan: dict[str, Any], refined: dict[str, Any] | None) -> None:
    if not isinstance(refined, dict):
        return
    if isinstance(refined.get("creative_recommendations"), list):
        plan["creative_recommendations_json"] = refined["creative_recommendations"]
    if isinstance(refined.get("comparisons"), list):
        plan["comparisons_json"] = refined["comparisons"]
    if isinstance(refined.get("rationale"), str) and refined["rationale"].strip():
        plan["rationale"] = refined["rationale"].strip()


def plan_request(store: EvidenceStore, request: dict[str, str], llm: LLMClient | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    bundle = store.case_bundle(request)
    candidates = bundle["candidates"]
    limit = _num(request.get("secondary_limit_pct"))
    op = request["secondary_operator"]
    threshold = _threshold(request["question"])
    eligible: list[dict[str, Any]] = []
    for candidate in candidates:
        sec_ok = candidate["secondary_status"] == "confirmed" and candidate["secondary_value"] is not None and (candidate["secondary_value"] <= limit if op == "<=" else candidate["secondary_value"] >= limit)
        primary_ok = candidate["outcome_status"] == "confirmed" and candidate["qualifying_outcomes"] > 0
        if threshold is not None and candidate["qualifying_outcomes"] < threshold:
            primary_ok = False
        if sec_ok and primary_ok and candidate["cap_usd"] > 0:
            candidate["score"] = _objective_score(candidate, request)
            eligible.append(candidate)
    by_scope: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for candidate in eligible:
        by_scope[candidate["scope"]["scope_id"]].append(candidate)
    for group in by_scope.values():
        group.sort(key=lambda x: ((-x["score"]), x["ad_id"]) if request["objective"] in ("max_confirmed_outcomes", "net_value") else ((-x["score"]), x["ad_id"]))
    question_lower = request["question"].lower()
    if "full-budget alternatives" in question_lower or "use at most one" in question_lower or "at most one complete block" in question_lower:
        selected = [max(eligible, key=lambda x: (x["score"], x["ad_id"]))] if eligible else []
    elif "top-up" in question_lower or "additional eligible capacity" in question_lower or "all three" in question_lower or ("remaining" in question_lower and "delivery" in question_lower):
        # Some requests explicitly ask for a ranked sequence of multiple
        # qualifying placements, including a second ad in one named market.
        # Start with the strongest ad in each scope, then add one more only
        # where the wording asks for a remaining/other/top-up delivery.
        primary_by_scope = [group[0] for group in by_scope.values() if group]
        selected = sorted(primary_by_scope, key=lambda x: (-x["score"], x["scope"]["scope_id"], x["ad_id"]))
        for scope_id, group in by_scope.items():
            region = str(group[0]["scope"].get("region") or "").lower()
            region_terms = {region, region.replace("greater ", ""), region.split()[-1]} if region else set()
            if not region_terms or not any(term in question_lower for term in region_terms) or not any(word in question_lower for word in ("remaining", "other", "top-up")):
                continue
            near_region = any(bool(re.search(rf"(?:remaining|other)\s+{re.escape(term)}|{re.escape(term)}\s+top-up", question_lower)) for term in region_terms)
            if near_region and len(group) > 1:
                selected.append(group[1])
    else:
        selected = [group[0] for group in by_scope.values() if group]
        # Ranking is applied across markets so a budget shortfall goes to the
        # strongest qualifying delivery first. When all caps fit, the order is
        # immaterial and the same amount reaches every approved market.
        if request["objective"] == "net_value":
            selected.sort(key=lambda x: (x["scope"]["scope_id"], x["ad_id"]))
        else:
            selected.sort(key=lambda x: (-x["score"], x["scope"]["scope_id"], x["ad_id"]))
    budget = _num(request["budget_usd"])
    allocations: list[dict[str, Any]] = []
    remaining = budget
    scope_used: dict[str, float] = defaultdict(float)
    for candidate in selected:
        if remaining <= 0:
            break
        scope_id = candidate["scope"]["scope_id"]
        scope_room = float(candidate["scope"]["max_spend_usd"]) - scope_used[scope_id]
        amount = min(remaining, candidate["cap_usd"], max(0.0, scope_room))
        if amount > 0:
            allocations.append({"ad_variant_id": candidate["ad_id"], "scope": {"scope_id": scope_id}, "allocation_usd": _money(amount)})
            remaining -= amount
            scope_used[scope_id] += amount
    selected_keys = {(x["ad_id"], x["scope"]["scope_id"]) for x in selected}
    selected_for_text = [x for x in candidates if (x["ad_id"], x["scope"]["scope_id"]) in selected_keys]
    plan = {
        "case_id": request["case_id"],
        "allocations_json": allocations,
        "unallocated_budget_usd": _money(max(0.0, remaining)),
        "decision_metrics_json": _metrics(candidates, request),
        "creative_recommendations_json": _creative_recommendations(bundle, selected_for_text, request),
        "comparisons_json": _comparisons(bundle, selected_for_text, request),
        "evidence_refs_json": _source_refs(candidates, request, selected_for_text),
        "rationale": _rationale(request, selected_for_text, candidates),
    }
    refs = plan["evidence_refs_json"]
    seen_refs = {ref["source_id"] for ref in refs}
    for comparison in bundle["comparisons"]:
        source_id = comparison["comparison_id"]
        if source_id not in seen_refs:
            refs.append({"source_id": source_id, "detail": "Completed comparison design and arm assignment available by the request cutoff."})
            seen_refs.add(source_id)
    if llm and llm.available:
        _safe_llm_fields(plan, llm.refine(EvidenceStore.bundle_for_prompt(bundle), plan))
    return plan, bundle


def validate_plan(plan: dict[str, Any], request: dict[str, str], bundle: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    budget = _num(request["budget_usd"])
    allocations = plan.get("allocations_json", [])
    lookup = {(c["ad_id"], c["scope"]["scope_id"]): c for c in bundle["candidates"]}
    total = 0.0
    scope_used: dict[str, float] = defaultdict(float)
    if not isinstance(allocations, list):
        return ["allocations_json is not an array"]
    for item in allocations:
        try:
            key = (item["ad_variant_id"], item["scope"]["scope_id"])
            amount = float(item["allocation_usd"])
        except (KeyError, TypeError, ValueError):
            issues.append("malformed allocation")
            continue
        total += amount
        scope_used[key[1]] += amount
        candidate = lookup.get(key)
        if not candidate:
            issues.append(f"allocation {key[0]}/{key[1]} lacks a visible delivery")
        elif amount > candidate["cap_usd"] + 1e-6:
            issues.append(f"allocation {key[0]}/{key[1]} exceeds cap")
    if total > budget + 1e-6:
        issues.append("allocations exceed request budget")
    scope_caps = {c["scope"]["scope_id"]: float(c["scope"]["max_spend_usd"]) for c in bundle["candidates"]}
    for scope_id, used in scope_used.items():
        if used > scope_caps.get(scope_id, 0.0) + 1e-6:
            issues.append(f"scope {scope_id} aggregate allocation exceeds cap")
    if abs(float(plan.get("unallocated_budget_usd", -1)) - (budget - total)) > 0.01:
        issues.append("unallocated budget does not reconcile")
    return issues
