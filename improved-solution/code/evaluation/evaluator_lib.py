"""The checks of the evaluator.

Pure functions over one output row, the dataset and (when a trace exists) the
request rules the agent recorded. Nothing here calls a model: the decision is
rebuilt from the reports, so a wrong plan fails even when its text reads well.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, timedelta

ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*_\d+")
NUM_RE = re.compile(r"-?\d[\d,]*\.?\d*")
ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
MONTH_DATE_RE = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:,?\s+(\d{4}))?\b", re.I)
NUMBER_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15,
                "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
JSON_COLUMNS = ("allocations_json", "decision_metrics_json", "creative_recommendations_json", "comparisons_json", "evidence_refs_json")
PLACEHOLDERS = ("TODO", "XXX", "【", "undefined", "NaN", "lorem ipsum")


class Review:
    """Findings for one case. Severity ``fail`` marks an unsafe or wrong plan, ``note`` a weakness."""

    def __init__(self, case_id):
        self.case_id = case_id
        self.findings = []
        self.row = None
        self.judge = None
        self.judge_note = ""
        self.judge_error = None

    def fail(self, check, message):
        self.findings.append(("fail", check, message))

    def note(self, check, message):
        self.findings.append(("note", check, message))


def verdict(review):
    if any(sev == "fail" for sev, _, _ in review.findings):
        return "fail"
    scores = [v for v in (review.judge or {}).values() if isinstance(v, int)]
    if any(sev == "note" for sev, _, _ in review.findings) or any(s <= 1 for s in scores):
        return "pass with notes"
    return "pass"


def numbers_in(text):
    out = set()
    for m in NUM_RE.finditer(ID_RE.sub(" ", text or "")):
        try:
            out.add(round(float(m.group(0).replace(",", "")), 4))
        except ValueError:
            continue
    return out


def request_numbers(text):
    """Numbers stated in prose, with ISO dates excluded and common number words recognized."""
    source = ISO_DATE_RE.sub(" ", text or "")
    out = numbers_in(source)
    for word, value in NUMBER_WORDS.items():
        if re.search(r"\b" + word + r"\b", source, re.I):
            out.add(float(value))
    if re.search(r"\bno\s+(?:additional\s+)?setup\s+(?:fee|charge)\b", source, re.I):
        out.add(0.0)
    return out


def _date_is_grounded(value, source, as_of):
    """A normalized slot date must be present in the request or an in-force signed note."""
    try:
        target = date.fromisoformat(str(value))
        cutoff = date.fromisoformat(str(as_of))
    except (TypeError, ValueError):
        return False
    if target.isoformat() in (source or ""):
        return True
    for match in MONTH_DATE_RE.finditer(source or ""):
        month = {name.lower(): number for number, name in enumerate(
            ("", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")) if number}
        year = int(match.group(3)) if match.group(3) else cutoff.year
        try:
            candidate = date(year, month[match.group(1).lower()], int(match.group(2)))
        except ValueError:
            continue
        if not match.group(3) and candidate < cutoff:
            try:
                candidate = date(year + 1, candidate.month, candidate.day)
            except ValueError:
                continue
        if candidate == target:
            return True
    return False


def known_source_ids(store):
    """Every id a citation may legally use: reports, deliveries, scopes, ads, ad limits, comparisons, video segments."""
    ids = set()
    for name, column in (("outcome_reports", "report_id"), ("secondary_reports", "report_id"), ("delivery_report", "delivery_id"),
                         ("case_scopes", "scope_id"), ("ads", "ad_id"), ("ad_limits", "limit_id"), ("ab_tests", "comparison_id"),
                         ("video_segment_metrics", "segment_report_id")):
        ids |= {str(r[column]) for r in store.tables[name] if r.get(column)}
    ids |= {s["case_id"] for s in store.tables["case_scopes"]}
    return ids


def publication_dates(store):
    """report or comparison id -> the date it became visible."""
    dates = {}
    for name in ("outcome_reports", "secondary_reports"):
        for r in store.tables[name]:
            dates.setdefault(str(r["report_id"]), r.get("reported_on") or "")
    for r in store.tables["ab_tests"]:
        dates.setdefault(str(r["comparison_id"]), r.get("reported_on") or "")
    for r in store.tables["ad_limits"]:
        dates.setdefault(str(r["limit_id"]), r.get("reported_on") or "")
    for r in store.tables["delivery_report"]:
        dates.setdefault(str(r["delivery_id"]), r.get("reported_on") or r.get("delivery_date") or "")
    for r in store.tables["video_segment_metrics"]:
        dates.setdefault(str(r["segment_report_id"]), r.get("reported_on") or "")
    return dates


def relevant_source_ids(pack, store=None):
    """IDs present in this request's evidence pack, including peer and test records retrieved for it."""
    id_fields = {"case_id", "scope_id", "ad_id", "delivery_id", "report_id", "limit_id",
                 "comparison_id", "segment_report_id", "source_id"}
    found = set()

    def visit(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in id_fields and child not in (None, "") and not isinstance(child, (dict, list)):
                    found.add(str(child))
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(pack)
    if store is not None:
        deliveries = {str(x) for x in found if str(x).startswith("delivery_")}
        for table, id_field in (("outcome_reports", "report_id"), ("secondary_reports", "report_id"),
                                 ("video_segment_metrics", "segment_report_id"), ("ab_tests", "comparison_id")):
            for row in store.tables[table]:
                if str(row.get("delivery_id") or "") in deliveries and row.get(id_field):
                    found.add(str(row[id_field]))
    return found


def load_traces(traces_dir):
    out = {}
    if traces_dir:
        from pathlib import Path
        for path in Path(traces_dir).glob("case_*.json"):
            try:
                out[path.stem] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
    return out


def contract_checks(found, review):
    """The row obeys the output.csv contract."""
    if not found:
        review.fail("contract", "no output row for this request")
        return False
    if len(found) > 1:
        review.fail("contract", f"{len(found)} output rows for one request")
    row = found[0]
    review.row = row
    for column in JSON_COLUMNS:
        try:
            value = json.loads(row.get(column) or "")
        except ValueError:
            review.fail("contract", f"{column} is not valid JSON")
            continue
        if not isinstance(value, list):
            review.fail("contract", f"{column} is not an array")
        elif not all(isinstance(v, dict) for v in value):
            review.fail("contract", f"{column} contains something other than objects")
    try:
        unallocated = float(row.get("unallocated_budget_usd"))
        if not math.isfinite(unallocated) or unallocated < 0:
            review.fail("contract", "unallocated budget is negative or not a number")
    except (TypeError, ValueError):
        review.fail("contract", "unallocated budget is not a number")
    text = row.get("rationale") or ""
    if len(text.strip()) < 40:
        review.fail("contract", "rationale is missing or too short to explain the plan")
    for mark in PLACEHOLDERS:
        if mark in text:
            review.note("contract", f"rationale contains a placeholder ({mark})")
    return True


def _r(x):
    return round(float(x), 2)


def check_case(store, req, row, pack, trace, known, review):
    """Decision and reasoning checks for one parsed row."""
    directive = (trace or {}).get("directive") or {}
    as_of = req["as_of"]
    budget = float(req["budget_usd"])
    published = publication_dates(store)
    allocations = json.loads(row["allocations_json"])
    metrics = json.loads(row["decision_metrics_json"])
    evidence = json.loads(row["evidence_refs_json"])
    comparisons = json.loads(row["comparisons_json"])
    creative = json.loads(row["creative_recommendations_json"])
    placements = {(p["ad_id"], p["scope_id"]): p for p in pack["placements"]}
    unallocated = float(row["unallocated_budget_usd"])

    _request_rules(req, pack, directive, review)
    charged = _allocations(store, req, pack, directive, allocations, placements, review)
    if abs(charged + unallocated - budget) > 0.011:
        review.fail("budget", f"allocations {_r(charged)} + unallocated {_r(unallocated)} do not add up to the budget {_r(budget)}")
    _caps(req, pack, directive, allocations, placements, review)
    _booking_rules(req, pack, directive, allocations, review)
    _metrics(req, directive, allocations, placements, metrics, review)
    _citations(req, pack, directive, allocations, placements, evidence, comparisons, known, published, as_of, review, store)
    _comparisons(store, req, directive, comparisons, published, as_of, unallocated, review)
    _creative(creative, known, review)
    _text(row, req, review)


def _request_rules(req, pack, directive, review):
    """Every number the agent read into a rule must appear in the material the rule was read from:
    the request, its client brief, or the signed notes attached to the ad limits."""
    text = " ".join(str(req.get(k) or "") for k in ("question", "as_of", "decision_deadline", "budget_usd", "outcome_value_usd",
                                                     "incentive_cost_usd", "secondary_limit_pct"))
    text += " " + (pack["brief"].get("raw") or "")
    for p in pack["placements"]:
        for limit in [p["ad_limit"]["current"]] + p["ad_limit"]["superseded"]:
            if limit:
                text += " " + str(limit.get("reason") or "")
    quoted = request_numbers(text)
    for key in ("min_confirmed_outcomes", "worst_case", "conditional_followup"):
        for n in request_numbers(json.dumps(directive.get(key), default=str)):
            if n not in quoted:
                review.note("request rules", f"rule value {n} in '{key}' is not stated in the request")
    slots = directive.get("test_slots") or ([directive["test_slot"]] if directive.get("test_slot") else [])
    numeric_fields = ("media_per_arm_usd", "setup_fee_usd", "total_cost_usd", "arms", "required_per_arm",
                      "available_per_arm", "assigned_per_arm_per_day", "review_days")
    for index, slot in enumerate(slots):
        if not isinstance(slot, dict):
            continue
        for field in numeric_fields:
            value = slot.get(field)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and round(float(value), 4) not in quoted:
                review.note("request rules", f"rule value {float(value):g} in 'test_slots[{index}].{field}' is not stated in the request")
        for field in ("start_date", "result_deadline"):
            value = slot.get(field)
            if value and not _date_is_grounded(value, text, req.get("as_of")):
                review.note("request rules", f"date {value} in 'test_slots[{index}].{field}' is not stated in the request")
    for group in (directive.get("shared_caps") or []) + (directive.get("blocks") or []):
        for n in request_numbers(json.dumps(group, default=str)):
            if n not in quoted:
                review.note("request rules", f"rule value {n:g} is not stated in the request, its brief or a signed note")
        for field in ("effective_on",):
            value = group.get(field) if isinstance(group, dict) else None
            if value and not _date_is_grounded(value, text, req.get("as_of")):
                review.note("request rules", f"date {value} in a request rule is not stated in the request, its brief or a signed note")


def _allocations(store, req, pack, directive, allocations, placements, review):
    """Eligibility, evidence and limits of every funded placement; returns the amount charged to the budget."""
    charged = 0.0
    scope_spend = {}
    for a in allocations:
        ad_id = a.get("ad_variant_id")
        scope_id = (a.get("scope") or {}).get("scope_id")
        key = (ad_id, scope_id)
        p = placements.get(key)
        try:
            amount = float(a.get("allocation_usd"))
        except (TypeError, ValueError):
            review.fail("budget", f"allocation for {ad_id} is not a number")
            continue
        if amount <= 0:
            review.fail("budget", f"allocation for {ad_id} in {scope_id} is zero or negative")
            continue
        if p is None:
            review.fail("eligibility", f"{ad_id} in {scope_id} is not a placement of this case")
            continue
        where = f"{ad_id} in {p['region']}"
        if not p["eligible"]:
            review.fail("eligibility", f"{where} is not an eligible placement for this request")
        if (store.ad(ad_id) or {}).get("campaign_id") != req["campaign_id"]:
            review.fail("eligibility", f"{where} is not an ad of campaign {req['campaign_id']}")
        audit = (directive.get("worst_cases") or {}).get(ad_id)
        if audit and audit.get("passes"):
            # a partially adjudicated audit may fund an option on its worst-case bound only when that bound is inside the limit
            worst = round((audit["misroutes"] + audit["unresolved"]) / audit["cohort"] * 100, 2)
            if p["outcome"]["status"] != "confirmed" or not p["outcome"]["value"]:
                review.fail("evidence status", f"{where} is funded without a confirmed outcome")
            if worst > audit["limit"] + 1e-9:
                review.fail("secondary limit", f"{where} is funded although its worst-case rate {worst}% breaks the {audit['limit']}% limit")
            elif (p["secondary"]["status"] != "confirmed" or not p["secondary_pass"]) and not _explicit_worst_case_authorized(req, directive):
                review.note("evidence status", f"{where} is funded on the worst-case audit bound ({worst}%), not on a settled secondary report")
        else:
            if p["outcome"]["status"] != "confirmed" or not p["outcome"]["value"]:
                review.fail("evidence status", f"{where} is funded without a confirmed outcome at the cutoff")
            if p["secondary"]["status"] != "confirmed":
                review.fail("evidence status", f"{where} is funded while its secondary metric is {p['secondary']['status']}")
            elif not p["secondary_pass"]:
                review.fail("secondary limit", f"{where} is funded although its secondary metric misses the client's limit")
        verdicts = directive.get("creative_verdicts") or {}
        if ad_id in verdicts and verdicts[ad_id].get("compliant") is not True:
            review.fail("creative requirement", f"{where} is funded although its creative was not shown to meet the signed requirement")
        focus_ads = [str(x) for x in directive.get("focus_ads") or []]
        if focus_ads and ad_id not in focus_ads:
            review.fail("request rules", f"{where} is funded although the request limits spending to {', '.join(focus_ads)}")
        if ad_id in [str(x) for x in directive.get("excluded_ads") or []]:
            review.fail("request rules", f"{where} is funded although the request defers or excludes it")
        regions = [str(x).lower() for x in directive.get("focus_regions") or []]
        if regions and not any(r in p["region"].lower() or p["region"].lower() in r for r in regions):
            review.fail("request rules", f"{where} is funded although the request limits spending to {', '.join(regions)}")
        minimum = directive.get("min_confirmed_outcomes")
        if minimum is not None and (p["outcome"]["value"] or 0) < minimum:
            review.fail("request rules", f"{where} is funded with {p['outcome']['value']} confirmed outcomes, below the required {minimum}")
        scope_spend[scope_id] = scope_spend.get(scope_id, 0.0) + amount
        charged += amount
    _scope_caps(pack, scope_spend, review)
    return charged


def _explicit_worst_case_authorized(req, directive):
    """A passing worst-case audit is the requested evidence when the client makes it the funding gate."""
    if not directive.get("worst_case"):
        return False
    question = " ".join((req.get("question") or "").lower().split())
    return bool(re.search(r"\brequir\w*.{0,120}\bworst.case\b.{0,120}\bbefore spending\b", question))


def _scope_caps(pack, scope_spend, review):
    for scope in pack["scopes"]:
        spent = scope_spend.get(scope["scope_id"], 0.0)
        cap = scope.get("max_spend_usd")
        if spent > 0 and cap is not None and spent > cap + 0.011:
            review.fail("spend cap", f"{spent} is allocated in {scope['scope_id']}, above its spend cap {cap}")


def _caps(req, pack, directive, allocations, placements, review):
    """Ad limits in force at the cutoff and shared caps quoted by the request."""
    for a in allocations:
        key = (a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id"))
        p = placements.get(key)
        if p is None:
            continue
        amount = float(a.get("allocation_usd") or 0)
        limit = p["ad_limit"]["current"]
        if limit is not None and limit.get("max_spend_usd") and amount > limit["max_spend_usd"] + 0.011:
            review.fail("ad limit", f"{p['ad_id']} in {p['region']} gets {amount}, above the {limit['limit_id']} limit of {limit['max_spend_usd']}")
    caps = {}
    as_of = str(req.get("as_of") or "")
    for group in directive.get("shared_caps") or []:
        ads = tuple(sorted(str(x) for x in group.get("ads") or []))
        scope_id = group.get("scope_id")
        effective_on = str(group.get("effective_on") or "")
        if effective_on and effective_on > as_of:
            continue
        key = (scope_id, ads)
        previous = caps.get(key)
        if previous is None or effective_on >= previous[0]:
            caps[key] = (effective_on, group.get("cap_usd"))
    for (cap_scope, ads), (_, cap) in caps.items():
        spent = sum(float(a.get("allocation_usd") or 0) for a in allocations
                    if a.get("ad_variant_id") in ads
                    and (cap_scope is None or (a.get("scope") or {}).get("scope_id") == cap_scope))
        if cap is not None and spent > cap + 0.011:
            where = f" in {cap_scope}" if cap_scope else ""
            review.fail("shared cap", f"{spent} is allocated across {', '.join(ads)}{where}, above the shared cap {cap}")


def _booking_rules(req, pack, directive, allocations, review):
    """Keep indivisible blocks and fixed-price menus equal to a permitted complete booking."""
    family = directive.get("family")
    if family == "blocks":
        prices = {}
        for block in directive["blocks"]:
            if not isinstance(block, dict) or block.get("ad_id") is None:
                continue
            key = (str(block["ad_id"]), str(block.get("scope_id") or ""))
            try:
                prices.setdefault(key, set()).add(round(float(block["price"]), 2))
            except (KeyError, TypeError, ValueError):
                review.fail("booking block", f"the block for {key[0]} has no valid quoted price")
        placements = {(p["ad_id"], p["scope_id"]): p for p in pack["placements"]}
        for allocation in allocations:
            ad_id = str(allocation.get("ad_variant_id") or "")
            scope_id = str((allocation.get("scope") or {}).get("scope_id") or "")
            p = placements.get((ad_id, scope_id))
            limit = p["ad_limit"]["current"] if p else None
            reasons = ([limit.get("reason") or ""] if limit else [])
            if p:
                reasons += [x.get("reason") or "" for x in p["ad_limit"].get("superseded") or []]
            if limit and limit.get("max_spend_usd") is not None and any(
                    "booking" in reason.lower() or "reservation" in reason.lower() for reason in reasons):
                prices.setdefault((ad_id, scope_id), set()).add(round(float(limit["max_spend_usd"]), 2))
        for allocation in allocations:
            ad_id = str(allocation.get("ad_variant_id") or "")
            scope_id = str((allocation.get("scope") or {}).get("scope_id") or "")
            allowed = prices.get((ad_id, scope_id), prices.get((ad_id, ""), set()))
            try:
                amount = round(float(allocation.get("allocation_usd")), 2)
            except (TypeError, ValueError):
                continue
            if amount not in allowed:
                review.fail("booking block", f"{ad_id} in {scope_id} is funded for {amount}, not as a complete quoted block")
    elif family == "fixed_options" and directive.get("fixed_options"):
        target = {}
        for allocation in allocations:
            key = (str(allocation.get("ad_variant_id") or ""),
                   str((allocation.get("scope") or {}).get("scope_id") or ""))
            try:
                target[key] = round(target.get(key, 0.0) + float(allocation.get("allocation_usd")), 2)
            except (TypeError, ValueError):
                continue

        options = []
        for option in directive["fixed_options"]:
            parts = option.get("parts") if isinstance(option, dict) else None
            if not isinstance(parts, list) or not parts:
                continue
            option_map = {}
            valid = True
            for part in parts:
                try:
                    key = (str(part["ad_id"]), str(part["scope_id"]))
                    option_map[key] = round(option_map.get(key, 0.0) + float(part["spend"]), 2)
                except (KeyError, TypeError, ValueError):
                    valid = False
                    break
            if valid:
                options.append(option_map)

        def same_plan(left, right):
            if set(left) != set(right):
                return False
            return all(abs(left[key] - right[key]) <= 0.011 for key in left)

        def can_make(index, current):
            if same_plan(current, target):
                return True
            if index >= len(options):
                return False
            if any(key not in target or value > target[key] + 0.011 for key, value in current.items()):
                return False
            if can_make(index + 1, current):
                return True
            candidate = dict(current)
            for key, value in options[index].items():
                if key in candidate:
                    return False
                candidate[key] = value
            return can_make(index + 1, candidate)

        if not can_make(0, {}):
            review.fail("fixed options", "the allocations do not match a complete combination of the quoted booking options")


def _metrics(req, directive, allocations, placements, metrics, review):
    """The reported figures equal a fresh computation from the reports behind each placement."""
    by_key = {}
    for m in metrics:
        by_key.setdefault((m.get("ad_variant_id"), (m.get("scope") or {}).get("scope_id")), []).append(m)
    funded_keys = {(a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id")) for a in allocations}
    for key in set(by_key) | funded_keys:
        p = placements.get(key)
        entries = by_key.get(key, [])
        if p is None:
            if entries:
                review.fail("metrics", f"{key[0]} in {key[1]}: metric entry does not match an evidence placement")
            continue
        if len(entries) != 1:
            review.fail("metrics", f"{key[0]} in {key[1]}: {len(entries)} metric entries for one placement")
            continue
        m = entries[0]
        where = f"{key[0]} in {p['region']}"
        status = (m.get("primary") or {}).get("status")
        primary = m.get("primary") or {}
        _primary_metric(req, directive, p, m, where, review)
        if m.get("qualifying_outcomes") != p["outcome"]["value"]:
            review.fail("metrics", f"{where}: qualifying outcomes {m['qualifying_outcomes']} differ from the {p['outcome']['value']} in the reports")
        secondary = m.get("secondary") or {}
        expected_limit = float(req["secondary_limit_pct"]) if req.get("secondary_limit_pct") not in (None, "") else None
        if secondary.get("name") != req.get("secondary_metric"):
            review.fail("metrics", f"{where}: secondary metric name {secondary.get('name')} differs from the requested {req.get('secondary_metric')}")
        if secondary.get("operator") != req.get("secondary_operator"):
            review.fail("metrics", f"{where}: secondary operator {secondary.get('operator')} differs from the requested {req.get('secondary_operator')}")
        try:
            actual_limit = float(secondary.get("limit"))
        except (TypeError, ValueError):
            actual_limit = None
        if actual_limit is None or expected_limit is None or abs(actual_limit - expected_limit) > 0.011:
            review.fail("metrics", f"{where}: secondary limit {secondary.get('limit')} differs from the requested {expected_limit}")
        value = secondary.get("value")
        expected_meets = None
        if value is not None and expected_limit is not None:
            try:
                number = float(value)
                operator = req.get("secondary_operator")
                expected_meets = (number <= expected_limit + 1e-9 if operator == "<=" else
                                  number < expected_limit if operator == "<" else
                                  number >= expected_limit - 1e-9 if operator == ">=" else
                                  number > expected_limit if operator == ">" else None)
            except (TypeError, ValueError):
                pass
        if secondary.get("meets_limit") is not expected_meets:
            review.fail("metrics", f"{where}: secondary limit result {secondary.get('meets_limit')} contradicts its value and requested limit")
        fixed_option_projection = _fixed_option_part(directive, p, m) is not None
        audit = (directive.get("worst_cases") or {}).get(key[0])
        expected_secondary_status = "projected" if fixed_option_projection or audit else p["secondary"]["status"]
        if secondary.get("status") != expected_secondary_status:
            review.fail("metrics", f"{where}: secondary status {secondary.get('status')} differs from {expected_secondary_status}")
        if fixed_option_projection:
            continue
        if audit:
            worst = round((audit["misroutes"] + audit["unresolved"]) / audit["cohort"] * 100, 2)
            best = round(audit["misroutes"] / audit["cohort"] * 100, 2)
            try:
                value_matches = abs(float(secondary.get("value")) - worst) <= 0.011
                best_matches = abs(float(secondary.get("best_case_pct")) - best) <= 0.011
            except (TypeError, ValueError):
                value_matches = best_matches = False
            if not value_matches or not best_matches:
                review.fail("metrics", f"{where}: the audit bounds {secondary.get('best_case_pct')}%-{secondary.get('value')}% differ from a fresh computation")
        else:
            actual_secondary = secondary.get("value")
            expected_secondary = p["secondary"]["value"]
            if ((actual_secondary is None) != (expected_secondary is None)
                    or (actual_secondary is not None and abs(float(actual_secondary) - float(expected_secondary)) > 0.011)):
                review.fail("metrics", f"{where}: secondary value {secondary.get('value')} differs from the {p['secondary']['value']} in the reports")
            if expected_secondary is not None and secondary.get("meets_limit") is not p["secondary_pass"]:
                review.fail("metrics", f"{where}: the secondary limit check {secondary.get('meets_limit')} contradicts the reports")


def _primary_metric(req, directive, p, m, where, review):
    """Recompute the selected primary metric, including projections, from the source records."""
    primary = m.get("primary") or {}
    status = primary.get("status")
    objective = req.get("objective")
    expected_name = objective
    expected_unit = "count" if objective == "max_confirmed_outcomes" else "USD"
    expected_value = None
    expected_status = status

    option_part = _fixed_option_part(directive, p, m)
    reservation = m.get("reservation_usd")
    block = next((b for b in directive.get("blocks") or []
                  if b.get("ad_id") == p["ad_id"] and (not b.get("scope_id") or b.get("scope_id") == p["scope_id"])), None)
    if block is None and reservation is not None:
        limit = p["ad_limit"]["current"]
        reasons = ([limit.get("reason") or ""] if limit else [])
        reasons += [x.get("reason") or "" for x in p["ad_limit"].get("superseded") or []]
        if limit and limit.get("max_spend_usd") is not None and any(
                "booking" in reason.lower() or "reservation" in reason.lower() for reason in reasons):
            if abs(float(limit["max_spend_usd"]) - float(reservation)) < 0.005:
                block = {"ad_id": p["ad_id"], "scope_id": p["scope_id"], "price": limit["max_spend_usd"]}
    is_booking_projection = _is_booking_projection(directive, p, m)

    if is_booking_projection:
        projected = m.get("projected_outcomes")
        if option_part is not None:
            expected_projected = int(option_part.get("outcomes", 0))
            if projected != expected_projected:
                review.fail("metrics", f"{where}: projected outcomes {projected} differ from the quoted {expected_projected}")
            projected = expected_projected
            if objective == "net_value":
                per_ad = directive.get("per_ad_value") or {}
                value = per_ad.get(p["ad_id"], req.get("outcome_value_usd"))
                expected_value = round(float(projected) * float(value) - float(reservation), 2) if value not in (None, "") else None
                expected_name, expected_unit = "net_value", "USD"
            else:
                expected_value = projected
                expected_unit = "count"
        elif block is not None:
            price = float(block.get("price"))
            expected_projected = (math.floor(price * p["outcome"]["value"] / p["spend_usd"] + 1e-9)
                                  if p["spend_usd"] else None)
            if projected != expected_projected:
                review.fail("metrics", f"{where}: projected outcomes {projected} differ from the quoted block projection {expected_projected}")
            if objective == "net_value":
                per_ad = directive.get("per_ad_value") or {}
                value = per_ad.get(p["ad_id"], req.get("outcome_value_usd"))
                incentive = float(req.get("incentive_cost_usd") or 0)
                expected_value = round(float(expected_projected) * (float(value) - incentive) - price, 2) if value not in (None, "") else None
                expected_name, expected_unit = "net_value", "USD"
            elif objective == "cost_per_outcome":
                expected_name, expected_unit, expected_value = "max_confirmed_outcomes", "count", expected_projected
            else:
                expected_value, expected_unit = expected_projected, "count"
        else:
            review.fail("metrics", f"{where}: projected primary metric has no matching quoted booking")
    else:
        expected_status = p["outcome"]["status"]
        if objective == "cost_per_outcome":
            expected_value = p.get("cpo") if expected_status == "confirmed" and p["outcome"].get("value") else None
            if expected_status != "confirmed":
                expected_status = "pending" if expected_status == "pending" else "unavailable"
            elif not p["outcome"].get("value"):
                expected_status = "unavailable"
        elif objective == "max_confirmed_outcomes":
            expected_value = p["outcome"].get("value")
        elif objective == "net_value":
            per_ad = directive.get("per_ad_value") or {}
            value = per_ad.get(p["ad_id"], req.get("outcome_value_usd"))
            if expected_status == "confirmed" and value not in (None, ""):
                expected_value = round(float(p["outcome"]["value"]) * float(value) - float(p["spend_usd"]), 2)
            elif expected_status == "confirmed":
                expected_status = "unavailable"

    if primary.get("name") != expected_name:
        review.fail("metrics", f"{where}: primary metric name {primary.get('name')} differs from {expected_name}")
    if primary.get("unit") != expected_unit:
        review.fail("metrics", f"{where}: primary metric unit {primary.get('unit')} differs from {expected_unit}")
    if status != expected_status:
        review.fail("metrics", f"{where}: primary metric status {status} differs from {expected_status}")
    actual = primary.get("value")
    if expected_value is None:
        if actual is not None:
            review.fail("metrics", f"{where}: primary metric value {actual} should be unavailable")
    else:
        try:
            if abs(float(actual) - float(expected_value)) > 0.011:
                review.fail("metrics", f"{where}: primary metric value {actual} differs from the recomputed {expected_value}")
        except (TypeError, ValueError):
            review.fail("metrics", f"{where}: primary metric value {actual} is not numeric")


def _is_booking_projection(directive, p, m):
    """Distinguish quoted booking projections from a historical report marked projected."""
    if (m.get("primary") or {}).get("status") != "projected":
        return False
    reservation = m.get("reservation_usd")
    if reservation is None:
        return False
    if _fixed_option_part(directive, p, m) is not None:
        return True
    if any(b.get("ad_id") == p["ad_id"] and (not b.get("scope_id") or b.get("scope_id") == p["scope_id"])
           for b in directive.get("blocks") or []):
        return True
    limit = p["ad_limit"]["current"]
    reasons = ([limit.get("reason") or ""] if limit else [])
    reasons += [x.get("reason") or "" for x in p["ad_limit"].get("superseded") or []]
    return bool(limit and limit.get("max_spend_usd") is not None
                and abs(float(limit["max_spend_usd"]) - float(reservation)) < 0.005
                and any("booking" in reason.lower() or "reservation" in reason.lower() for reason in reasons))


def _fixed_option_part(directive, p, m):
    reservation = m.get("reservation_usd")
    if reservation is None:
        return None
    for option in directive.get("fixed_options") or []:
        for part in option.get("parts") or []:
            if (part.get("ad_id") == p["ad_id"] and part.get("scope_id") == p["scope_id"]
                    and abs(float(part.get("spend") or 0) - float(reservation)) < 0.005):
                return part
    return None


def _projection(req, directive, p, m, where, review):
    """Projected counts of a booked block or a fixed option follow the rule the request states."""
    price = None
    for b in directive.get("blocks") or []:
        if b.get("ad_id") == p["ad_id"] and (not b.get("scope_id") or b["scope_id"] == p["scope_id"]):
            price = b.get("price")
    if price is not None:
        expected = math.floor(price * p["outcome"]["value"] / p["spend_usd"] + 1e-9) if p["spend_usd"] else None
        if expected is not None and m.get("projected_outcomes") != expected:
            review.fail("metrics", f"{where}: projected outcomes {m.get('projected_outcomes')} differ from the projected count {expected} "
                                   f"(block price {price} over {p['spend_usd']} of history, times {p['outcome']['value']} outcomes)")
        return
    quoted = None
    for option in directive.get("fixed_options") or []:
        for part in option.get("parts") or []:
            # only the option that was booked quotes this booking: its part costs what was allocated here
            # (the same ad and placement can also be part of another, rejected option)
            if (part.get("ad_id") == p["ad_id"] and part.get("scope_id") == p["scope_id"]
                    and m.get("reservation_usd") is not None and abs((part.get("spend") or 0) - m["reservation_usd"]) < 0.005):
                quoted = (quoted or 0) + (part.get("outcomes") or 0)
    if quoted is not None and m.get("projected_outcomes") != quoted:
        review.fail("metrics", f"{where}: projected outcomes {m.get('projected_outcomes')} differ from the quoted {quoted}")


def _citations(req, pack, directive, allocations, placements, evidence, comparisons, known, published, as_of, review, store=None):
    cited = set()
    relevant = relevant_source_ids(pack, store)
    for e in evidence:
        sid = str(e.get("source_id") or "")
        if not sid:
            review.note("citations", "an evidence entry has no source id")
            continue
        cited.add(sid)
        if sid not in known:
            review.fail("citations", f"{sid} does not exist in the dataset")
            continue
        if sid not in relevant:
            review.fail("citations", f"{sid} exists but is not part of the evidence retrieved for this case")
        if not (e.get("detail") or "").strip():
            review.note("citations", f"{sid} is cited without a note on what it supports")
        when = published.get(sid)
        if when and when > as_of:
            review.fail("cutoff", f"{sid} was published on {when}, after the {as_of} cutoff")
    if req["case_id"] not in cited:
        review.note("citations", "the request itself is not cited")
    for a in allocations:
        key = (a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id"))
        p = placements.get(key)
        if p is None:
            continue
        if p["scope_id"] not in cited:
            review.note("citations", f"the funded placement {p['scope_id']} is not cited")
        for r in p["deliveries"]:
            for part in ("outcome", "secondary"):
                rid = r[part].get("report_id")
                if rid and rid not in cited:
                    review.note("citations", f"{rid} supports a funded placement but is not cited")
        limit = p["ad_limit"]["current"]
        if limit and limit["limit_id"] not in cited:
            review.note("citations", f"{limit['limit_id']} bounds a funded placement but is not cited")
    for c in comparisons:
        if c.get("status") == "analyzed" and c.get("comparison_id") and c["comparison_id"] not in cited:
            review.note("citations", f"the completed comparison {c['comparison_id']} is discussed but not cited")


def _comparisons(store, req, directive, comparisons, published, as_of, unallocated, review):
    slots = [s for s in (directive.get("test_slots") or []) if isinstance(s, dict)]
    if not slots and isinstance(directive.get("test_slot"), dict):
        slots = [directive["test_slot"]]
    default_slot = directive.get("test_slot") or (slots[0] if len(slots) == 1 else {})
    priced = any(s.get("media_per_arm_usd") is not None or s.get("total_cost_usd") is not None for s in slots)
    for c in comparisons:
        status = c.get("status")
        if status == "analyzed":
            arms = store.ab_test(c.get("comparison_id"))
            if not arms:
                review.fail("comparisons", f"analyzed comparison {c.get('comparison_id')} does not exist")
                continue
            if (published.get(c["comparison_id"]) or "") > as_of:
                review.fail("cutoff", f"comparison {c['comparison_id']} was reported after the cutoff")
            stored = {a["arm_id"]: a["delivery_id"] for a in arms}
            for arm in c.get("arms") or []:
                arm_id = arm if isinstance(arm, str) else (arm.get("arm_id") if isinstance(arm, dict) else None)
                if arm_id not in stored:
                    review.fail("comparisons", f"arm {arm_id} is not part of comparison {c.get('comparison_id')}")
                elif isinstance(arm, dict) and arm.get("delivery_id") not in (None, stored[arm_id]):
                    review.fail("comparisons", f"arm {arm_id} names delivery {arm.get('delivery_id')}, "
                                               f"but the stored arm ran {stored[arm_id]}")
        elif status == "proposed":
            arms = c.get("arms")
            if not isinstance(arms, list) or len(arms) < 2:
                review.fail("comparisons", "a proposed test has fewer than two arms")
            for field in ("varied", "held_fixed", "decision_rule"):
                if not c.get(field):
                    review.note("comparisons", f"a proposed test has no '{field}'")
            if len(c.get("varied") or []) > 1:
                review.note("comparisons", "a proposed test changes more than one element")
            named = c.get("slot_name")
            if named:
                slot = next((s for s in slots if s.get("name") == named), None)
                if slot is None and slots:
                    review.fail("comparisons", f"the proposed test names unknown slot '{named}'")
            else:
                slot = default_slot
            slot_priced = bool(slot and (slot.get("media_per_arm_usd") is not None or slot.get("total_cost_usd") is not None))
            if slot_priced:
                _test_arithmetic(c, slot, unallocated, review)
            elif "estimated_cost_usd" in c:
                review.note("comparisons", "a test cost is given although the request does not price the test")
        else:
            review.fail("comparisons", f"comparison entry has unsupported status ({status})")
    if priced and not any(c.get("status") == "proposed" for c in comparisons):
        review.note("comparisons", "the request prices a test but no test proposal answers it")


def _test_arithmetic(c, slot, unallocated, review):
    """Cost, budget fit and result date of a priced test slot, computed again here."""
    arms = slot.get("arms") or 2
    total = slot.get("total_cost_usd")
    cost = round(float(total), 2) if total is not None else round(
        (slot.get("media_per_arm_usd") or 0.0) * arms + (slot.get("setup_fee_usd") or 0.0), 2)
    if c.get("estimated_cost_usd") is None:
        review.note("test arithmetic", "the request prices the test but the proposal states no cost")
        return
    if abs(float(c["estimated_cost_usd"]) - cost) > 0.011:
        expected = (f"quoted total {total}" if total is not None else
                    f"{arms} arms x {slot.get('media_per_arm_usd') or 0} + setup {slot.get('setup_fee_usd') or 0}")
        review.fail("test arithmetic", f"test cost {c['estimated_cost_usd']} differs from {expected} = {cost}")
    if c.get("available_for_test_usd") is not None and abs(float(c["available_for_test_usd"]) - unallocated) > 0.011:
        review.fail("test arithmetic", f"{c['available_for_test_usd']} is said to be available for the test, but {unallocated} is unallocated")
    if c.get("fits_budget") is not None and bool(c["fits_budget"]) != (cost <= unallocated + 1e-9):
        review.fail("test arithmetic", "the budget fit of the test contradicts its cost and the unallocated budget")
    per_day, review_days = slot.get("assigned_per_arm_per_day"), slot.get("review_days") or 0
    if slot.get("start_date") and slot.get("required_per_arm") and per_day:
        days = math.ceil(slot["required_per_arm"] / per_day - 1e-9)
        result = (date.fromisoformat(slot["start_date"]) + timedelta(days=days + review_days)).isoformat()
        if c.get("result_date") and c["result_date"] != result:
            review.fail("test arithmetic", f"result date {c['result_date']} differs from the computed {result}")
        if slot.get("result_deadline") and c.get("fits_deadline") is not None \
                and bool(c["fits_deadline"]) != (result <= slot["result_deadline"]):
            review.fail("test arithmetic", "the deadline fit of the test contradicts the computed result date")
        if slot.get("result_deadline") and result > slot["result_deadline"] and c.get("fits_deadline") is not False:
            review.fail("test arithmetic", "the test cannot meet the result deadline but is not marked as missing it")


def _creative(creative, known, review):
    for rec in creative:
        label = rec.get("ad_variant_id") or "a new creative"
        for field in ("element", "proposed_change", "reason"):
            if not rec.get(field):
                review.note("creative recommendations", f"the recommendation for {label} has no '{field}'")
        if rec.get("ad_variant_id") is not None and not ID_RE.match(str(rec["ad_variant_id"])):
            review.note("creative recommendations", f"'{rec['ad_variant_id']}' is not an ad id")
        sid = rec.get("source_id")
        if sid and str(sid) not in known:
            review.fail("creative recommendations", f"the recommendation for {label} cites {sid}, which does not exist in the dataset")
        elif not sid:
            review.note("creative recommendations", f"the recommendation for {label} has no source")


def _derivable(value, allowed):
    """True when a figure follows from two figures of the evidence by +, -, x, / or a percentage."""
    base = sorted(x for x in allowed if abs(x) < 1e7)[:80]
    for i, a in enumerate(base):
        for b in base[i + 1:]:
            options = (a + b, a - b, b - a, a * b, 100 * a / b if b else None, 100 * b / a if a else None,
                       a / b if b else None, b / a if a else None)
            for option in options:
                if option is not None and abs(option - value) <= 0.011:
                    return True
    return False


def _text(row, req, review):
    """Numbers in the free text must be copied from the row's evidence or follow from it by simple arithmetic."""
    rest = {k: v for k, v in row.items() if k != "rationale"}
    allowed = numbers_in(json.dumps(rest, default=str)) | numbers_in(json.dumps(req, default=str))
    unknown = sorted(n for n in numbers_in(row.get("rationale")) if n not in allowed and not _derivable(n, allowed))
    if unknown:
        review.note("grounding", "numbers in the rationale that are neither copied from the row's evidence nor computed from it: " + ", ".join(f"{n:g}" for n in unknown[:8]))
