"""The gate between the AI helper's proposals and our policy. The LLM only PROPOSES facts; this module decides
which proposals become facts, and dsa/policy.py then decides the answer as always.

Per-proposal rules (first failing rule is the rejection reason; each rule has a unit test in
tests/test_llm_gate.py):
  not_a_proposal      the item is not {fact, value, quote}
  unknown_fact        the fact is not a key of contracts/facts.schema.json
  not_proposable      structured-input or signal facts (audience, journey, ai_instruction_in_content,
                      link_verdict, call_warning_shown): they never come from text
  genuineness_fact    appears_genuine, breach_notice_genuine, verified_out_of_band: the helper may never say
                      that something is genuine or was verified (the facts that clear a message, policy.s01_evidence)
  invalid_value       the value is not in the fact's enum ("unknown" is no proposal at all)
  negative_user_action
                      a "what the user did" fact (every user_did fact of contracts/fact_topics.yaml, i.e. every
                      fact with a question topic) set to false: the helper may confirm that the user did
                      something, never deny it; a denial must come from the user's own answer
  quote_too_short     the quote has fewer than MIN_QUOTE characters after normalising
  quote_not_in_text   the normalised quote is not a substring of the normalised user text
  user_fact_from_forwarded_text
                      a "what the user did / knows" fact quoted from a text the user forwarded (an SMS or a call
                      transcript): a forwarded message cannot say what the user did
  already_known       our extractor already has the fact with a value other than "unknown": fills only
  duplicate           a second proposal for the same fact
Then the risk check over the accepted set (policy run WITH and WITHOUT the fills):
  lowers_risk         risk_level(with) < risk_level(without)        -> ALL fills rejected
  removes_escalation  the handoff (escalation_target) disappears     -> ALL fills rejected
  removes_question    the decision WITH the fills asks fewer decisive (non-safety) questions than WITHOUT,
                      counting a question as still answered when an accepted fill sets its own fact (that
                      fill is a confirmation, the only value negative_user_action lets through)
                                                                     -> ALL fills rejected
Normalising = typographic quotes/apostrophes to ASCII, whitespace collapsed, casefold, outer punctuation stripped.
"""
import json
import re

from . import kit, policy

NOT_PROPOSABLE = {"audience", "journey", "ai_instruction_in_content", "link_verdict", "call_warning_shown"}
GENUINENESS = {"appears_genuine", "breach_notice_genuine", "verified_out_of_band"}
# What the user did, said or knows: only the user's own words can settle these.
USER_SIDE = {"link_opened", "card_details_entered", "credentials_entered", "code_shared", "app_installed",
             "remote_access_given", "attachment_content_enabled", "money_transferred", "self_initiated",
             "password_reused", "user_safety_concern", "monitoring_suspected", "out_of_scope_request"}
MIN_QUOTE = 3
QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', " ": " "})


def schema_enums():
    """{fact: [allowed values except "unknown"]} for every key of contracts/facts.schema.json."""
    s = kit.contract_json("facts.schema.json")
    tri = s["$defs"]["tri"]["enum"]
    out = {}
    for name, spec in s["properties"].items():
        v = spec.get("properties", {}).get("value", {})
        enum = tri if v.get("$ref") == "#/$defs/tri" else v.get("enum") or ([True, False] if v.get("type") == "boolean" else [])
        out[name] = [e for e in enum if e != "unknown"]
    return out


def proposable():
    """{fact: allowed values} the helper may propose (the prompt lists exactly these)."""
    return {n: v for n, v in schema_enums().items() if n not in NOT_PROPOSABLE | GENUINENESS and v}


def norm(s):
    s = re.sub(r"\s+", " ", str(s or "").translate(QUOTES)).strip().casefold()
    return s.strip(" .,;:!?\"'«»()[]")


def coerce(value, allowed):
    """The proposal's value as a schema value, or None. Accepts JSON true/false or the strings "true"/"false"."""
    if isinstance(value, str) and value.strip().lower() in ("true", "false") and True in allowed:
        value = value.strip().lower() == "true"
    for a in allowed:
        if type(a) is type(value) and a == value:
            return a
    return None


def user_action_facts():
    """Every "what the user did" fact with a question topic (contracts/fact_topics.yaml user_did)."""
    return set(policy.fact_topics()[0])


def check_one(p, known, user_text, forwarded, seen, enums=None):
    """-> (record, None) when the proposal passes every per-proposal rule, else (None, reason)."""
    enums = enums if enums is not None else schema_enums()
    if not isinstance(p, dict) or not isinstance(p.get("fact"), str) or "value" not in p:
        return None, "not_a_proposal"
    name = p["fact"]
    if name not in enums:
        return None, "unknown_fact"
    if name in NOT_PROPOSABLE:
        return None, "not_proposable"
    if name in GENUINENESS:
        return None, "genuineness_fact"
    v = coerce(p.get("value"), enums[name])
    if v is None:
        return None, "invalid_value"
    if v is False and name in user_action_facts():
        return None, "negative_user_action"
    q = norm(p.get("quote"))
    if len(q) < MIN_QUOTE:
        return None, "quote_too_short"
    if q not in norm(user_text):
        return None, "quote_not_in_text"
    if forwarded and name in USER_SIDE:
        return None, "user_fact_from_forwarded_text"
    cur = known.get(name)
    if cur is not None and cur["value"] != "unknown":
        return None, "already_known"
    if name in seen:
        return None, "duplicate"
    quote = re.sub(r"\s+", " ", str(p["quote"])).strip()[:200]
    return {"value": v, "source": "llm", "evidence": quote}, None


def outcome(case, facts):
    """(risk index, escalation target, facts asked as decisive questions) of the policy's answer for these text
    facts. Safety questions are not counted: they never decide the answer (contracts/fact_topics.yaml)."""
    res = policy.decide(case, facts)["res"]
    return res["final"]["risk"], res["final"]["target"], [q["fact"] for q in res["questions"] if q["kind"] != "safety"]


def gate(case, proposals, known, user_text, forwarded):
    """-> {"facts": known + accepted fills, "proposed", "accepted", "rejected": [{fact, reason}], "risk_check"}.
    proposals: the model's list [{fact, value, quote}]; known: our extractor's facts for the case."""
    enums = schema_enums()
    proposed, accepted, rejected, fills = [], [], [], {}
    for p in proposals if isinstance(proposals, list) else []:
        item = {k: p.get(k) for k in ("fact", "value", "quote")} if isinstance(p, dict) else {"raw": str(p)[:80]}
        proposed.append(item)
        rec, reason = check_one(p, known, user_text, forwarded, fills, enums)
        if reason:
            rejected.append({"fact": item.get("fact"), "reason": reason})
            continue
        fills[p["fact"]] = rec
        accepted.append({"fact": p["fact"], "value": rec["value"], "quote": rec["evidence"]})
    check = None
    if fills:
        (r0, t0, q0), (r1, t1, q1) = outcome(case, known), outcome(case, dict(known, **fills))
        answered = [f for f in q0 if f in fills]  # a question settled by a confirmation still counts as asked
        check = {"risk_without": kit.RISK[r0], "risk_with": kit.RISK[r1],
                 "escalation_without": t0, "escalation_with": t1,
                 "questions_without": q0, "questions_with": q1, "answered_by_fills": answered}
        reason = ("lowers_risk" if r1 < r0 else "removes_escalation" if (t0 is not None and t1 is None)
                  else "removes_question" if len(q1) + len(answered) < len(q0) else None)
        if reason:
            rejected += [{"fact": a["fact"], "reason": reason} for a in accepted]
            accepted, fills = [], {}
    return {"facts": dict(known, **fills), "proposed": proposed, "accepted": accepted, "rejected": rejected,
            "risk_check": check}


def describe(enums=None):
    """Prompt lines: '- fact: description. Values: a | b'."""
    s = kit.contract_json("facts.schema.json")["properties"]
    return "\n".join("- %s: %s Values: %s" % (n, s[n].get("description", ""), " | ".join(json.dumps(x) if isinstance(x, bool) else x for x in v))
                     for n, v in sorted((enums or proposable()).items()))
