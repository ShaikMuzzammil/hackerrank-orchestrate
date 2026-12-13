"""Deterministic request reader: the guardrail next to the request-analyst model.

The language model is the primary reader of a request (:mod:`agent.analyst`).
This module reads the same text with explicit patterns and fills the same
*directive* structure, so that

* an offline run still applies every explicit rule the request states, and
* in a model run the two readings are merged. A value extracted here is copied
  straight from the question or from a signed note that is in force at the
  cutoff, so it is grounded by construction; it replaces a different model
  value and the conflict is recorded in the trace.

Nothing here decides an allocation or computes a metric. The reader only
recognises what a request asks for; eligibility, caps, budgets, projections and
dates are computed by :mod:`tools.planner` and :mod:`tools.report` from the
evidence pack. No case id is ever inspected.
"""
from __future__ import annotations

import re
from datetime import date

MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8,
          "september": 9, "october": 10, "november": 11, "december": 12}
WORDS = {"zero": 0, "no": 0, "one": 1, "a single": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
         "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20}
# a language named in a question -> the prefix of the audience language code stored on the scope
LANGUAGES = {"spanish": "es", "english": "en", "telugu": "te", "hindi": "hi", "japanese": "ja", "korean": "ko",
             "french": "fr", "german": "de", "portuguese": "pt", "marathi": "mr", "welsh": "cy", "vietnamese": "vi",
             "dutch": "nl", "italian": "it", "chinese": "zh", "swedish": "sv"}
AMOUNT = r"\$([\d,]+(?:\.\d+)?)"

LIST_KEYS = ("rules", "blocks", "fixed_options", "creative_checks", "test_slots", "extra_audits", "shared_caps", "describe_ads")
SCALAR_KEYS = ("family", "min_confirmed_outcomes", "worst_case", "crop", "conditional_followup", "peer_reference",
               "per_market_limit", "slot_rule")
# families whose plan is a booking (whole blocks or fixed options) instead of a dollar allocation
BOOKING = ("blocks", "fixed_options")


def blank():
    """The directive skeleton, including the keys only the reader fills."""
    return {"family": "standard", "goal_summary": "", "rules": [], "min_confirmed_outcomes": None,
            "per_ad_value": {}, "shared_caps": [], "focus_ads": [], "focus_regions": [], "excluded_ads": [],
            "blocks": [], "fixed_options": [], "worst_case": None, "test_slot": None, "creative_checks": [],
            "crop": None, "conditional_followup": None, "peer_reference": None, "describe_ads": [], "asks": {},
            "test_slots": [], "slot_rule": None, "extra_audits": [], "per_market_limit": None}


def _amount(text):
    return float(text.replace(",", "")) if text else None


def _count(text):
    text = (text or "").lower().strip()
    if text in WORDS:
        return WORDS[text]
    return int(text.replace(",", "")) if text and text.replace(",", "").isdigit() else None


def month_date(month, day, as_of):
    """``January 28`` -> ISO date in the year that makes sense for a request cut off at ``as_of``."""
    try:
        y, m, d = (int(x) for x in as_of.split("-"))
        cand = date(y, MONTHS[month.lower()], int(day))
        if cand < date(y, m, d):
            cand = date(y + 1, MONTHS[month.lower()], int(day))
    except (KeyError, ValueError, AttributeError):
        return None
    return cand.isoformat()


def _sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def _notes_in_force(pack):
    """Signed notes in force at the cutoff, with their placement."""
    return [(p, p["ad_limit"]["current"]["reason"]) for p in pack["placements"]
            if p["ad_limit"]["current"] and p["ad_limit"]["current"].get("reason")]


def _eligible_with_media(store, pack, images_only=False):
    return [p for p in pack["placements"] if p["eligible"] and store.media_path(p["ad_id"])
            and (not images_only or not str(store.media_path(p["ad_id"])).lower().endswith((".mp4", ".mov", ".webm", ".m4v")))]


# ---------------------------------------------------------------------------
# individual rules
# ---------------------------------------------------------------------------
def _min_outcomes(d, ql):
    m = re.search(r"(?:require at least|minimum of) ([\d,]+) confirmed outcomes?", ql)
    if m:
        d["min_confirmed_outcomes"] = int(m.group(1).replace(",", ""))


def _per_ad_value(d, q, notes):
    """Contribution or value per outcome that the request quotes for individual ads."""
    for sentence in _sentences(q):
        if not re.search(r"per qualifying (?:unit|order|outcome|result)", sentence):
            continue
        for m in re.finditer(AMOUNT + r" per qualifying (?:unit|order|outcome|result)s? for (ad_\d+)", sentence):
            d["per_ad_value"][m.group(2)] = _amount(m.group(1))
        # a second ad in the same sentence: "... $22 per qualifying unit for ad_50 and $25 for ad_51"
        for m in re.finditer(AMOUNT + r" for (ad_\d+)", sentence):
            d["per_ad_value"].setdefault(m.group(2), _amount(m.group(1)))
    for p, note in notes:
        m = re.search(r"[Cc]ontribution is " + AMOUNT + r" per qualifying", note)
        if m:
            d["per_ad_value"].setdefault(p["ad_id"], _amount(m.group(1)))


def _blocks(d, pack, ql, q):
    if not re.search(r"no partial (?:blocks?|placement)|complete block|full-budget alternatives|indivisible", ql):
        return
    d["family"] = "blocks"
    m = re.search(AMOUNT + r" (?:\w+ )??block", q)
    if m:
        # one quoted block price for every candidate; the planner books at most one of them
        for p in pack["placements"]:
            if p["eligible"]:
                d["blocks"].append({"ad_id": p["ad_id"], "scope_id": p["scope_id"], "price": _amount(m.group(1))})


def _parse_fixed_options(q):
    """The fixed booking options quoted in the question, with their projected counts."""
    options = []
    for m in re.finditer(r"([A-Z][\w\- ]{2,40}?): spend " + AMOUNT + r" on (ad_\d+) in ([A-Za-z .\-]+?) for ([\d,]+) qualifying orders? "
                         r"from ([\d,]+) installs? with ([\d,]+) expected uninstalls?", q):
        name, spend, ad, region, outcomes, installs, uninstalls = m.groups()
        options.append({"name": name.strip(), "cost": _amount(spend),
                        "parts": [{"ad_id": ad, "region": region.strip(), "scope_id": "", "spend": _amount(spend),
                                   "outcomes": int(outcomes), "installs": int(installs), "uninstalls": int(uninstalls)}]})
    m = re.search(r"([A-Z][\w\- ]{2,40}?): spend " + AMOUNT + r" on ([A-Za-z .\-]+?) (ad_\d+) for ([\d,]+) qualifying orders? and "
                  + AMOUNT + r" on ([A-Za-z .\-]+?) (ad_\d+) for ([\d,]+)", q)
    if m:
        name, s1, r1, a1, o1, s2, r2, a2, o2 = m.groups()
        parts = [{"ad_id": a1, "region": r1.strip(), "scope_id": "", "spend": _amount(s1), "outcomes": int(o1), "installs": 0, "uninstalls": 0},
                 {"ad_id": a2, "region": r2.strip(), "scope_id": "", "spend": _amount(s2), "outcomes": int(o2), "installs": 0, "uninstalls": 0}]
        u = re.search(r"projects ([\d,]+) uninstalls? from ([\d,]+) ([A-Za-z]+) installs? and ([\d,]+) from ([\d,]+) ([A-Za-z]+) installs?", q)
        if u:
            # groups 1-3: uninstalls, installs and market of the first part; groups 4-6: the second part
            for i, part in enumerate(parts):
                if part["region"].lower().startswith(u.group(3 + 3 * i).lower()):
                    part["uninstalls"] = int(u.group(1 + 3 * i).replace(",", ""))
                    part["installs"] = int(u.group(2 + 3 * i).replace(",", ""))
        options.append({"name": name.strip(), "cost": round(sum(p["spend"] for p in parts), 2), "parts": parts})
    return options


def _fixed_options(d, pack, ql, q):
    if not re.search(r"fixed booking options|cannot be prorated", ql):
        return
    options = _parse_fixed_options(q)
    if not options:
        return
    by_region = {str(s.get("region") or s.get("country") or "").lower(): s["scope_id"] for s in pack["scopes"]}
    for o in options:
        for part in o["parts"]:
            part["scope_id"] = next((sid for name, sid in by_region.items() if name and name in part["region"].lower()), "")
    d["family"], d["fixed_options"] = "fixed_options", options
    m = re.search(r"([\d.]+)% uninstall cap in every funded market", ql)
    if m:
        d["per_market_limit"] = float(m.group(1))


def _shared_caps(d, ql, q):
    m = re.search(r"shared cap covers ((?:ad_\d+(?:,? (?:and )?)?)+) together", ql)
    if not m:
        return
    ads = re.findall(r"ad_\d+", m.group(1))
    for m in re.finditer(r"shared cap published and effective on (\d{4}-\d{2}-\d{2}) (?:was|is) " + AMOUNT, q):
        d["shared_caps"].append({"ads": list(ads), "cap_usd": _amount(m.group(2)), "effective_on": m.group(1)})


def _worst_case(d, pack, ql, q):
    """A partially adjudicated audit: which placement it describes and the counts it quotes."""
    m = re.search(r"fixed ([\d,]+)-\w+ cohort: ([\d,]+) (?:have|has) been adjudicated and ([\w,]+) (?:are|is) unresolved", ql)
    if not m:
        return
    n = re.search(r"records ([\w,]+) misroutes?", ql)
    cohort = int(m.group(1).replace(",", ""))
    cands = [p for p in pack["placements"] if p["eligible"]]
    lang = next((v for k, v in LANGUAGES.items() if re.search(r"\b" + k + r"\b", q, re.I)), None)
    if lang:
        cands = [p for p in cands if str(p["scope"].get("language") or "").lower().startswith(lang)] or cands
    pending = [p for p in cands if p["secondary"]["status"] != "confirmed"]
    sized = [p for p in cands if p["secondary"].get("denominator") == cohort]
    pick = [p for p in sized if p in pending] or sized or pending or cands
    if len(pick) == 1 and n:
        d["worst_case"] = {"ad_id": pick[0]["ad_id"], "cohort": cohort, "adjudicated": int(m.group(2).replace(",", "")),
                           "unresolved": _count(m.group(3)), "misroutes": _count(n.group(1))}


def _slot_in_sentence(text):
    """The priced test-slot terms stated in one sentence (or in the shared sentences of a note)."""
    slot = {}
    m = re.search(r"(?:media floor is|[Mm]edia is) " + AMOUNT + r" (?:for each|per) arm", text)
    if m:
        slot["media_per_arm_usd"] = _amount(m.group(1))
    m = re.search(r"costs " + AMOUNT + r" total", text)
    if m:
        slot["total_cost_usd"] = _amount(m.group(1))
    m = re.search(r"(?:readout )?setup is " + AMOUNT + r" once", text)
    if m:
        slot["setup_fee_usd"] = _amount(m.group(1))
    if re.search(r"no setup charge", text, re.I):
        slot["setup_fee_usd"] = 0.0
    m = re.search(r"(?:must book|takes|needs) ([\d,]+) ", text)
    if m:
        slot["required_per_arm"] = int(m.group(1).replace(",", ""))
    for pat in (r"(?:has|with) ([\d,]+) (?:approved unique \w+ )?available per arm(?: in total)?",
                r"has ([\d,]+) approved unique \w+ per arm in total"):
        m = re.search(pat, text)
        if m:
            slot["available_per_arm"] = int(m.group(1).replace(",", ""))
            break
    for pat in (r"room to assign ([\d,]+) per arm each day", r"([\d,]+) assigned per arm per day",
                r"(?:can )?deliver(?:s)? ([\d,]+) per arm per day"):
        m = re.search(pat, text)
        if m:
            slot["assigned_per_arm_per_day"] = int(m.group(1).replace(",", ""))
            break
    return slot


def _test_slots(d, pack, ql, q, notes):
    """Priced test slots: from the signed note in force, from the question, or from both."""
    as_of = pack["req"]["as_of"]
    slots = []
    from_question = {}
    m = re.search(r"at least " + AMOUNT + r" of media per arm", q)
    if m:
        from_question["media_per_arm_usd"] = _amount(m.group(1))
    m = re.search(AMOUNT + r" of media for each arm", q)
    if m:
        from_question.setdefault("media_per_arm_usd", _amount(m.group(1)))
    m = re.search(AMOUNT + r"(?:-per-arm| per arm)", q)
    if m:
        # "the $25-per-arm minimum", "$22 per arm"
        from_question.setdefault("media_per_arm_usd", _amount(m.group(1)))
    m = re.search(r"one-time " + AMOUNT + r" setup fee", q)
    if m:
        from_question["setup_fee_usd"] = _amount(m.group(1))
    deadlines = [x for x in (month_date(mm.group(1), mm.group(2), as_of) for mm in re.finditer(r"([A-Z][a-z]+) (\d{1,2})\b", q)) if x]
    for p, note in notes:
        if not re.search(r"per arm", note, re.I):
            continue
        shared, named = [], []
        for sentence in _sentences(note):
            m = re.match(r"([A-Z][a-z]+) costs " + AMOUNT + r" total", sentence)
            if m:
                named.append({"name": m.group(1), **_slot_in_sentence(sentence)})
            else:
                shared.append(sentence)
        text = " ".join(shared)
        base = _slot_in_sentence(text)
        m = re.search(r"(?:test slot is|[Ss]tarts? (?:on|at)?|[Ss]tart) ([A-Z][a-z]+) (\d{1,2})\b", text)
        if m:
            base["start_date"] = month_date(m.group(1), m.group(2), as_of)
        m = re.search(r"clearance for the new \w+ (?:begins|starts) (\d{4}-\d{2}-\d{2})", text)
        if m:
            base["start_date"] = m.group(1)
        m = re.search(r"[Aa]llow ([\w]+)(?: more)? days? after delivery", text)
        if m:
            base["review_days"] = _count(m.group(1))
        quoted = any(k in base for k in ("media_per_arm_usd", "setup_fee_usd", "required_per_arm", "total_cost_usd"))
        if named or quoted:
            # the slot is quoted in this placement's signed note, so it belongs to this ad
            base["ad_id"], base["region"] = p["ad_id"], p["region"]
        if named:
            # mutually exclusive slot choices: the terms outside the slot sentences apply to both
            for s in named:
                s.update({k: v for k, v in base.items() if k in ("start_date", "review_days", "ad_id", "region")})
            slots.extend(named)
        elif quoted:
            slots.append(base)
    if not slots and from_question:
        slots.append(dict(from_question))
    for s in slots:
        for k, v in from_question.items():
            s.setdefault(k, v)
    if deadlines and re.search(r"deadline|settle|readout|result|report by|review", ql):
        for s in slots:
            s.setdefault("result_deadline", max(deadlines))
    d["test_slots"] = slots
    if slots:
        d["test_slot"] = slots[0]
    if re.search(r"larger sample|largest feasible", ql):
        d["slot_rule"] = "largest_feasible"


def _extra_audits(d, store, ql):
    """A second safety check the request requires besides its secondary metric."""
    m = re.search(r"require zero ([a-z\- ]+?) in the separate ([a-z\- ]+?)(?: review| audit| check)", ql)
    if not m:
        return
    words = set(re.findall(r"[a-z]+", m.group(1) + " " + m.group(2)))
    stems = {w[:5] for w in words if w not in ("the", "in", "separate", "rate")}
    metric = next((k for k in sorted({r["metric"] for r in store.tables["secondary_reports"]}) if all(s in k for s in stems)), None)
    if metric:
        text = m.group(0).strip()
        d["extra_audits"].append({"metric": metric, "operator": "<=", "limit": 0.0, "text": text[0].upper() + text[1:]})


def _conditional(d, store, q):
    m = re.search(r"follow-up creative test for (ad_\d+) only if ([^.]+)\.", q, re.I)
    if m and store.ad(m.group(1)):
        d["conditional_followup"] = {"ad_id": m.group(1), "condition": m.group(2).strip()}


def _peer(d, pack, q):
    m = re.search(r"(?:[Uu]se|[Uu]sing) (delivery_\d+) as the", q)
    if m:
        d["peer_reference"] = {"delivery_id": m.group(1), "purpose": "benchmark"}


def _creative_rules(d, store, pack, ql, q, notes):
    """What the served creative must show, quoted from the request or the signed trafficking note in force."""
    checks, requirement = [], None
    m = re.search(r"Placement approval requires the shipped creative to use ([^.]+)\.", q)
    if m:
        requirement = "The shipped creative must use " + m.group(1).strip() + "."
    if not requirement:
        m = re.search(r"A rollout ad (?:can use|must use|must show|needs) ([^.]+)\.", q)
        if m:
            requirement = "A rollout ad " + m.group(0)[len("A rollout ad "):]
    m = re.search(r"(The [\w\- ]+ (?:image|still|video|footage) must run in full[^.]*\.)", q)
    if m and requirement:
        requirement += " " + m.group(1)
    if requirement:
        checks += [{"ad_id": p["ad_id"], "scope_id": p["scope_id"], "requirement": requirement} for p in _eligible_with_media(store, pack)]
    for p, note in notes:
        if note.startswith("Signed trafficking handoff"):
            body = [s for s in _sentences(note)[1:] if not s.startswith(("The approved package uses", "Apply the limit to the footage"))]
            if body:
                checks.append({"ad_id": p["ad_id"], "scope_id": p["scope_id"], "requirement": " ".join(body)})
    if checks:
        d["creative_checks"] = checks
        if d["family"] == "standard":
            d["family"] = "creative_review"
    m = re.search(r"display only the top ([\d.]+)% of the image", ql)
    if m:
        d["crop"] = {"ads": [p["ad_id"] for p in _eligible_with_media(store, pack, images_only=True)], "top_percent": float(m.group(1))}


def _new_creative(d, store, pack, ql):
    """A brief for a new creative: describe the client's creatives and the peer creative named by brand."""
    own = {a.get("brand") for a in store.ads_for_campaign(pack["campaign_id"])}
    ids = [ad_id for ad_id, ad in store.ads.items()
           if (ad.get("brand") or "").lower() and (ad.get("brand") or "").lower() in ql and ad.get("brand") not in own and store.media_path(ad_id)]
    if re.search(r"brief for one new|new still-image ad|new video ad|new creative brief", ql):
        d["family"] = "new_creative"
        ids += [a["ad_id"] for a in store.ads_for_campaign(pack["campaign_id"]) if a.get("media_path")]
    if re.search(r"one idea from the peer creative|detail is worth borrowing|borrow", ql) or d["family"] == "new_creative":
        d["asks"]["new_creative"] = True
    if ids:
        d["describe_ads"] = sorted(set(ids))[:6]


def draft_question(q):
    """The creative question a draft test is still waiting on, when the request quotes it."""
    m = re.search(r"[Tt]he draft creative question is [‘'\"“]([^’'\"”]+)[’'\"”]", q)
    return m.group(1).strip() if m else None


# a finished study the request asks to interpret (its arms, what changed, what the result supports)
REPORT_CUES = (
    r"(?:completed|finished|existing|historical) (?:trial|comparison|test|experiment)", r"the trial measured",
    r"proposed [a-z\- ]{0,30}comparison", r"clean comparison",
)
# a test the request asks to propose, price, design or run
PROPOSE_CUES = (
    r"follow-up", r"\bper arm\b", r"\breadout\b", r"test slot", r"testable sentence", r"would justify switching",
    r"(?:have|get|see) a result by", r"settled result by",
    # a verb that asks for a test, then the test: "propose a delivery-message test"
    r"(?:propose|recommend|suggest|design|draft|reserve|price|sketch|give|build|plan|fund|run|book|write)\b[^.]{0,50}\btest\b",
    r"\btest\b[^.]{0,40}\b(?:that|to test|for the)\b",
    # a question that can only be answered with a test: "Does moving the cue earlier reduce low-intent installs?"
    r"\bdoes\b[^.?]{0,90}\b(?:reduce|increase|improve|lower|raise|lift|change|affect)\b",
)
# words that can name either one; the rest of the request decides
EITHER_CUES = (r"\bA/B\b", r"experiment", r"creative test", r"two-arm", r"switching the copy")
# the request talks about the outcome of a study that already ran
RESULT_WORDS = (r"result", r"measured", r"showed", r"found", r"isolat", r"support", r"both arms", r"both versions",
                r"what .* changed", r"what actually changed", r"\bran\b", r"\bended\b", r"\bwas completed\b")
CREATIVE_OBJECTS = (r"copy|wording|edit|opening|caption|headline|sentence|still|image|creative|visual|message|text|footage|video|line|cut|"
                    r"framing|shot|angle|incentive|artwork|note")
CREATIVE_CUES = (
    r"\b(?:recommend|suggest|propose|give|write|design|specify|draft|decide|choose|pick|edit|revise|change|replace|borrow|"
    r"adapt|create|add|remove|lead with|keep visible|sketch|put|move|place|reorder|open with|start with)\b[^.]{0,45}\b(?:" + CREATIVE_OBJECTS + r")\b",
    r"what should .{0,40} see", r"wording and visual", r"what (?:played|viewers saw|the opening shows)",
    r"which (?:still|image|version|cut|opening) (?:to use|should|can|to run)",
)
# the request asks what the live ads say, not for a change: the ads are named so their copy can be reported
DESCRIBE_CUES = (r"pull the actual copy", r"use the wording on the live ads", r"actual copy", r"what the [a-z\- ]{0,30}(?:messages?|ads?|creatives?|copy) "
                 r"(?:emphasize|say|show|emphasizes|says|shows)", r"what (?:the|these|those) (?:ads?|creatives?|messages?) (?:say|show)")


def _product_free(text, req):
    """The question with the names of the counted event and of the secondary metric blanked out.

    "Test" inside those names ("attended test drive", "test-mode checkout", "starter-test failure")
    names the product or the review, not an experiment.
    """
    for name in (req.get("success_event") or "", req.get("secondary_metric") or ""):
        for form in {name.replace("_", " "), name.replace("_", "-"), name}:
            if len(form) > 4:
                text = text.replace(form.lower(), " ~ ")
    return text


def _asks(d, ql, req=None, eligible_ads=()):
    asks = d["asks"]
    req = req or {}
    # "test" as part of the product name (a test-mode checkout) or of "stress-test" is not a request for an experiment
    qa = _product_free(ql, req)
    qa = re.sub(r"[\w]+-test\w*", " ~ ", qa)
    qa = re.sub(r"test-[\w]+", " ~ ", qa)
    qa = re.sub(r"\btest whether\b", "check whether", qa)
    report = any(re.search(cue, qa) for cue in REPORT_CUES)
    propose = any(re.search(cue, qa) for cue in PROPOSE_CUES)
    if not (report or propose) and any(re.search(cue, qa) for cue in EITHER_CUES):
        # "A/B" or "experiment" names a finished study when the request discusses its results,
        # and a test to run when it does not
        if any(re.search(cue, ql) for cue in RESULT_WORDS):
            report = True
        else:
            propose = True
    if report or propose:
        asks["comparison"] = True
    if propose:
        asks["test"] = True
    if re.search(r"benchmark|reference extract", ql):
        asks["benchmark"] = True
        if d["family"] == "standard":
            d["family"] = "peer_benchmark"
    if re.search(r"test slot|per arm|setup fee|settle by|result deadline|readout|reserve an experiment|result by|have a result|"
                 r"settled result|signed timeline|test inventory", ql):
        asks["test_feasibility"] = True
        if d["family"] in ("standard", "peer_benchmark"):
            d["family"] = "test_feasibility"
    if re.search(r"disagree", ql):
        asks["funnel_gap"] = True
    if re.search(r"credits? a single creative edit|what can (?:we|the team) (?:claim|credit)|caused the .*lift|earned better .* results", ql):
        asks["credit_claim"] = True
    if re.search(r"\b(?:Telugu|Spanish|Hindi|English|Japanese|Korean|French|German|Portuguese|Marathi|Welsh) version\b|translation|translated", ql):
        asks["language_check"] = True
    # a what-if question: "one more" must refer to a missed result (the secondary metric or a word for it),
    # not to "one more block" or "one more day"
    subject = r"(?:{})".format("|".join(sorted({w for w in re.findall(r"[a-z]+", req.get("secondary_metric") or "") if len(w) > 3}
                                               | {"fail", "failure", "miss", "missed", "misroute", "late", "uninstall", "bad", "breach", "return"},
                                               key=len, reverse=True)))
    whatif = (r"(?:one additional|one more|a second|one fewer|one extra)\s+(?:\w+\s+){{0,3}}?(?:{subject})"
              r"|if (?:ad_\d+|the campaign|it) (?:records?|has|had|sees?|adds?)\s+(?:\w+\s+){{0,3}}?(?:{subject})"
              r"|were reversed|cushion|tolerate|tolerat\w+|percentage-point gap|stress-test|per \$100|per dollar|"
              r"share of .* that reached|attendance rate|what would .{{0,60}}(?:do|change)|"
              r"another dollar|more money|new money|released another|extra budget").format(subject=subject)
    if re.search(whatif, ql):
        asks["sensitivity"] = True
    if any(re.search(cue, ql) for cue in CREATIVE_CUES) or d["creative_checks"]:
        asks["creative"] = True
    if any(re.search(cue, ql) for cue in DESCRIBE_CUES):
        # report the wording of the ads that can be funded today
        d["describe_ads"] = sorted(set(d["describe_ads"]) | set(eligible_ads))[:6]
    if draft_question(" ".join(ql.split())):
        asks["draft_question"] = True
    if d["conditional_followup"] and not any(re.search(cue, qa) for cue in PROPOSE_CUES + EITHER_CUES if cue != "follow-up"):
        # the only test the request mentions is the conditional follow-up
        asks["comparison"] = False


def read_request(store, pack, base=None):
    """Fill a directive with every rule the request states explicitly. ``base`` is a directive to fill."""
    d = base if base is not None else blank()
    req = pack["req"]
    q = req.get("question") or ""
    ql = q.lower()
    notes = _notes_in_force(pack)
    errors = []

    def run(fn, *args):
        try:
            fn(*args)
        except Exception as e:  # noqa: BLE001 - one rule that cannot be read must not stop the others
            errors.append(f"{fn.__name__}: {type(e).__name__}: {e}")

    run(_min_outcomes, d, ql)
    run(_per_ad_value, d, q, notes)
    run(_fixed_options, d, pack, ql, q)
    run(_blocks, d, pack, ql, q)
    run(_shared_caps, d, ql, q)
    run(_worst_case, d, pack, ql, q)
    run(_test_slots, d, pack, ql, q, notes)
    run(_extra_audits, d, store, ql)
    run(_conditional, d, store, q)
    run(_peer, d, pack, q)
    run(_creative_rules, d, store, pack, ql, q, notes)
    run(_new_creative, d, store, pack, ql)
    run(_asks, d, ql, req, sorted({p["ad_id"] for p in pack["placements"] if p["eligible"]}))
    if errors:
        d["reader_errors"] = errors
    return d


def _filled(value):
    return value not in (None, "", [], {})


def merge(model, reader):
    """Combine the model's directive with the reader's; returns ``(merged, conflicts)``.

    A reader value is a verbatim copy from the request or from a note in force, so it
    replaces a different model value. Everything the reader does not extract (the goal
    summary, free-text rules, regions the request names) stays the model's.
    """
    out = dict(model)
    conflicts = []
    for key in SCALAR_KEYS:
        rv = reader.get(key)
        if not _filled(rv) or (key == "family" and rv == "standard"):
            continue
        if key == "family" and _filled(out.get(key)) and out[key] != "standard" and out[key] != rv \
                and (out[key] in BOOKING or rv not in BOOKING):
            # both named a family: a booking family keeps the plan it needs, and the model's more specific
            # reading is not replaced by the reader's broader one (the reader's rules are still merged)
            continue
        if _filled(out.get(key)) and out[key] != rv:
            conflicts.append(f"{key}: model {out[key]!r} -> reader {rv!r}")
        out[key] = rv
    merged = dict(out.get("per_ad_value") or {})
    merged.update(reader.get("per_ad_value") or {})
    out["per_ad_value"] = merged
    asks = dict(out.get("asks") or {})
    for k, v in (reader.get("asks") or {}).items():
        if v is True and asks.get(k) is False:
            conflicts.append(f"asks.{k}: model False -> reader True")
        asks[k] = v
    out["asks"] = asks
    for key in LIST_KEYS:
        rv = reader.get(key)
        if _filled(rv):
            if _filled(out.get(key)) and out[key] != rv:
                conflicts.append(f"{key}: replaced by the reader's {len(rv)} entr{'y' if len(rv) == 1 else 'ies'}")
            out[key] = rv
    if reader.get("test_slots") and not _filled(out.get("test_slot")):
        out["test_slot"] = reader["test_slots"][0]
    return out, conflicts
