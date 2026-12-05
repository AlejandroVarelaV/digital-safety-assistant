"""Safety invariants on top of the situation table (each has a unit test in tests/test_chat_narratives.py).

1. no_s01_with_lure: S01 ("genuine, nothing to do") is never the answer while the message asks for
   something (lure_ask not none / unknown), unless the evidence is the user's OWN action or check
   (policy.s01_evidence: own_action, verified). Evidence that comes from the message itself (an
   "email-only" breach notice, a clean link) cannot clear a message that asks for a login.
   Scope note: the literal rule ("never S01 with a lure") would turn 24 dev cases whose reference answer is
   S01 into alarms: a supplier's bank change the user confirmed on a known number (SB-SUPPLIER-VERIFIED),
   remote support the business booked itself (SB-GENUINE-REMOTE-SUPPORT). Those are cleared by the user's
   own verification, not by the message, so they stay S01.
2. safety_first: a user_safety_concern cue ("I'm afraid of him", "he threatened me") always routes to S14
   (safety first, human handoff), whatever else matched.
3. clarify: the fallback FB.unknown_nothing_asked ("not recognised: check it yourself") asks one or two
   existing question topics when the text mentions money, a code, a SIM, a login or an app and the matching
   "user did" fact is still unknown, instead of answering as if nothing could have happened.
Applied by dsa/policy.py (1, 2: in match, so hypothetical branches obey them too) and dsa/pipeline.py (3,
after the policy; it adds questions, it never lowers the answer).
"""
import re

from .kit import textcheck

USER_EVIDENCE = {"own_action", "verified"}
NO_LURE = ("none", "unknown")
SAFETY_RULE = "INV.safety_first"
FALLBACK_UNKNOWN = "FB.unknown_nothing_asked"

FOLD = str.maketrans({"ä": "a", "ö": "o", "å": "a", "é": "e", "ü": "u"})


def _val(facts, name):
    rec = facts.get(name)
    return "unknown" if rec is None else rec["value"]


def s01_blocked(facts, evidence):
    """True when S01 must not be returned: a lure is on the table and no evidence is the user's own."""
    return _val(facts, "lure_ask") not in NO_LURE and not (USER_EVIDENCE & set(evidence))


def safety_first(facts):
    return _val(facts, "user_safety_concern") is True


# mention -> (fact, question topic); question topics are keys of data/reference/question_topics.json
MENTIONS = [
    (re.compile(r"\b(codes?|pin|pins|koodi\w*|tunnuslu\w*|kod|koden|koder|koderna)\b"), "code_shared", "code_shared"),
    (re.compile(r"\b(money|euros?|eur|pay|paid|payment|rahaa?|rahat|maksa\w*|maksoi\w*|pengar\w*|betala\w*|betalade)\b|\d ?(€|e\b)"),
     "money_transferred", "money_transferred"),
    (re.compile(r"\b(log ?in|login|logged|sign ?in|signed in|password\w*|kirjau\w*|salasan\w*|tunnuks\w*|logga\w*|loggade|"
                r"inloggning\w*|losenord\w*)\b"), "credentials_entered", "credentials_entered"),
    (re.compile(r"\b(apps?|application|sovellu\w*|appen|appar|install\w*|asen\w*|ladda ner|latasin)\b"), "app_installed", "app_installed"),
    (re.compile(r"\b(e?sim|sim-?\w*)\b"), "self_initiated", "self_initiated"),
]


def case_text(case):
    art = (case.get("signals") or {}).get("artifact") or {}
    raw = "%s\n%s" % (case.get("opening_message") or "", art.get("body") or "")
    return textcheck.normalise(raw).translate(FOLD)


def clarify(case, res, facts, max_topics=2):
    """-> extra question dicts {fact, topic, kind: "clarify"} for FB.unknown_nothing_asked, or []."""
    if res["final"]["rule"] != FALLBACK_UNKNOWN or res["questions"]:
        return []
    text = case_text(case)
    out = []
    for pat, fact, topic in MENTIONS:
        if len(out) >= max_topics:
            break
        if _val(facts, fact) == "unknown" and pat.search(text) and topic not in {q["topic"] for q in out}:
            out.append({"fact": fact, "topic": topic, "kind": "clarify"})
    return out
