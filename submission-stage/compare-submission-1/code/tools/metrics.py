"""Cutoff-aware metric resolution.

Every number the agent reports is rebuilt from the raw reports that were
published on or before the request's ``as_of`` date. Reports that arrived
later are invisible, dashboard exports and planning-deck rows are never
treated as the qualifying outcome, and a signed review replaces the
cumulative snapshot it supersedes.
"""
from __future__ import annotations

import re

FINAL_MARKERS = (
    "signed review replacing",
    "signed return reconciliation",
    "final unique qualifying outcomes",
    "final attributed outcome",
    "reconciled unique qualifying",
)

DECOY_MARKERS = (
    "operational dashboard export",
    "dashboard placeholder",
    "planning deck",
    "provisional browser-session",
    "session denominator",
    "tracked starts",
    "paid outbound clicks",
    "all counted interactions",
    "engaged sessions",
    "dashboard engagement rate",
    "landing_page_session",
)

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fmt_date(iso):
    """2026-01-07 -> Jan 7 (the style used in the worked plans)."""
    if not iso:
        return None
    y, m, d = iso.split("-")
    return f"{MONTHS[int(m) - 1]} {int(d)}"


def classify_outcome(row):
    text = (row.get("measurement_definition") or "").lower()
    if any(m in text for m in FINAL_MARKERS):
        return "final"
    if any(m in text for m in DECOY_MARKERS):
        return "decoy"
    if row.get("count") is None:
        return "pending"
    return "plain"


def resolve_outcome(rows, success_event, as_of):
    """Resolve the qualifying-outcome count of one delivery at the cutoff.

    Returns a dict with value, status (confirmed / pending / unavailable),
    the report used, and the reports it superseded.
    """
    visible = [
        r for r in rows
        if r["event"] == success_event
        and (r["stage"] or "") != "funnel"
        and (r["reported_on"] or "") <= as_of
        and classify_outcome(r) != "decoy"
    ]
    if not visible:
        return {"value": None, "status": "unavailable", "report_id": None, "settles_on": None,
                "superseded": [], "reason": "no qualifying outcome report published by the cutoff"}
    finals = [r for r in visible if classify_outcome(r) == "final"]
    pool = finals if finals else visible
    row = pool[-1]
    superseded = [{"report_id": r["report_id"], "value": r["count"], "reported_on": r["reported_on"]} for r in visible if r is not row]
    if row["count"] is None:
        return {"value": None, "status": "pending", "report_id": row["report_id"], "settles_on": row["settles_on"],
                "superseded": superseded, "definition": row["measurement_definition"],
                "reason": "qualification review still open at the cutoff"}
    return {"value": row["count"], "status": "confirmed", "report_id": row["report_id"], "settles_on": None,
            "superseded": superseded, "definition": row["measurement_definition"], "reason": None}


def resolve_secondary(rows, metric, as_of):
    """Resolve the secondary metric of one delivery at the cutoff."""
    visible = [r for r in rows if r["metric"] == metric and (r["reported_on"] or "") <= as_of]
    if not visible:
        return {"value": None, "status": "unavailable", "report_id": None, "settles_on": None,
                "numerator": None, "denominator": None, "window_days": None}
    row = visible[-1]
    base = {"report_id": row["report_id"], "window_days": row["window_days"], "settles_on": row["settles_on"],
            "numerator": row["numerator"], "denominator": row["denominator"]}
    if row["numerator"] is None:
        return {**base, "value": None, "status": "pending"}
    if not row["denominator"]:
        return {**base, "value": None, "status": "unavailable"}
    return {**base, "value": round(row["numerator"] / row["denominator"] * 100, 2), "status": "confirmed"}


def meets_limit(value, operator, limit):
    if value is None or limit is None:
        return None
    if operator == ">=":
        return value >= limit - 1e-9
    return value <= limit + 1e-9


def current_ad_limit(rows, as_of):
    """The ad limit in force at the cutoff: published and effective by ``as_of``, latest effective date wins."""
    visible = [r for r in rows if (r["effective_on"] or "") <= as_of and (r["reported_on"] or "") <= as_of]
    future = [r for r in rows if r not in visible]
    if not visible:
        return None, [], future
    current = visible[-1]
    return current, [r for r in visible if r is not current], future


def pool_status(statuses):
    """Combine per-delivery statuses of one ad inside one scope."""
    statuses = list(statuses)
    if not statuses:
        return "unavailable"
    if all(s == "confirmed" for s in statuses):
        return "confirmed"
    if any(s == "pending" for s in statuses):
        return "pending"
    return "unavailable"


def pool_outcome(deliveries):
    """Sum confirmed outcome counts across the deliveries of one (ad, scope) pair."""
    statuses = [d["outcome"]["status"] for d in deliveries]
    status = pool_status(statuses)
    if status != "confirmed":
        settles = [d["outcome"]["settles_on"] for d in deliveries if d["outcome"]["settles_on"]]
        return {"value": None, "status": status, "settles_on": min(settles) if settles else None}
    return {"value": sum(d["outcome"]["value"] for d in deliveries), "status": "confirmed", "settles_on": None}


def pool_secondary(deliveries):
    statuses = [d["secondary"]["status"] for d in deliveries]
    status = pool_status(statuses)
    if status != "confirmed":
        settles = [d["secondary"]["settles_on"] for d in deliveries if d["secondary"]["settles_on"]]
        return {"value": None, "status": status, "numerator": None, "denominator": None,
                "window_days": deliveries[0]["secondary"]["window_days"] if deliveries else None,
                "settles_on": min(settles) if settles else None}
    num = sum(d["secondary"]["numerator"] for d in deliveries)
    den = sum(d["secondary"]["denominator"] for d in deliveries)
    windows = {d["secondary"]["window_days"] for d in deliveries}
    if not den:
        return {"value": None, "status": "unavailable", "numerator": num, "denominator": den, "window_days": None, "settles_on": None}
    return {"value": round(num / den * 100, 2), "status": "confirmed", "numerator": num, "denominator": den,
            "window_days": windows.pop() if len(windows) == 1 else None, "settles_on": None}


_FLAT_ENDINGS = ("complete", "active")
_TAIL_PREPS = (" with ", " from ", " of ", " after ", " via ", " through ", " during ", " using ", " without ")


def _plural_word(word):
    if re.search(r"(s|x|z|ch|sh)$", word):
        return word + "es"
    if re.search(r"[^aeiou]y$", word):
        return word[:-1] + "ies"
    return word + "s"


def outcome_noun(count, event):
    """The outcome name with a correct plural: 3 first fulfilled attributed app orders, 1 verified project."""
    noun = humanize(event)
    if count == 1:
        return noun
    # a trailing phrase takes the plural as well: "orders from new installs", "reviews of passing agent changes"
    for prep in _TAIL_PREPS:
        if prep in noun:
            head, tail = noun.split(prep, 1)
            return _plural_word(head.rstrip()) + prep + _plural_word(tail)
    last = noun.rsplit(" ", 1)[-1]
    if last == "published":
        # "campaign published" names the act, so the count attaches to the publish
        return noun[: -len("published")] + "publishes"
    if last == "open":
        return noun + "s"
    if last in _FLAT_ENDINGS:
        # the event name ends in a verb form ("... and ports complete"), which has no plural
        return "outcomes"
    return _plural_word(noun)


def humanize(event):
    text = (event or "").replace("_", " ")
    specials = {"fold8": "Fold8", "ai": "AI", "apple": "Apple", "kangoo e tech": "Kangoo E-Tech",
                "creme bar": "Creme Bar", "soundgear clips": "Soundgear Clips", "garmin": "Garmin",
                "aeroclip": "AeroClip", "pixel": "Pixel", "copilot": "Copilot", "pocket": "Pocket",
                "tiktok": "TikTok", "uk": "UK", "us": "US", "e transit": "E-Transit", "payment link": "Payment Link",
                "coastal collection": "Coastal Collection", "quietcomfort": "QuietComfort", "air monarch iv": "Air Monarch IV",
                "air monarch": "Air Monarch", "stack case": "Stack Case", "samsung": "Samsung", "starbucks": "Starbucks"}
    low = text.lower()
    for key, val in sorted(specials.items(), key=lambda kv: -len(kv[0])):
        # whole words only: "ai" must not touch "claim", "us" must not touch "household"
        low = re.sub(r"(?<![a-z0-9])" + re.escape(key) + r"(?![a-z0-9])", val, low)
    return low[0].lower() + low[1:] if low else text


def ts(ms):
    """Milliseconds since the start of the linked video -> 00:03 or 00:07.8."""
    if ms is None:
        return None
    seconds = ms / 1000
    whole = int(seconds)
    rest = seconds - (whole // 60) * 60
    if seconds - whole < 0.05:
        return f"{whole // 60:02d}:{whole % 60:02d}"
    return f"{whole // 60:02d}:{rest:04.1f}"


def metric_label(metric):
    text = (metric or "").replace("_", " ")
    return text[:1].upper() + text[1:]
