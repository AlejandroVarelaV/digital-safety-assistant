"""Run the project pipeline (dsa/) on one text message or one chat description, for the phone demo.

Reads JSON on stdin:
  {"mode": "sms" | "chat" | "call" (default "sms"), "sender": "...", "body": "...", "lang": "en" | "fi" | "sv",
   "granted": [signal paths the user agreed to share, optional],
   "profile": "default" | "esim" (default "default"),
   "helper": true and "helper_consent": true (optional, default off): the AI helper (dsa/llm_helper.py) may
   PROPOSE facts for wording the rules do not recognise; dsa/llm_gate.py filters them and the policy decides.
   Without "helper": true, dsa/llm_helper.py is not even imported; without "helper_consent": true no LLM is called.
   {"info": "helper"}: returns {provider, model, label, configured} only (for the consent notice; no call).
   chat mode only, optional:
   "artifact": {"type": "sms", "sender": "...", "body": "..."}  the text message the chat was opened from,
   "answers": {question_topic: "yes" | "no"}  the user's answers to decisive questions asked earlier}
Writes JSON on stdout: the pipeline decision (contracts/decision.schema.json field names):
  risk_level, urgency, primary_action, advice_text, situation_id   (the original five; situation_id = trace.situation_id)
  steps, questions_asked, question_topics, consent_requested_for, escalation_required, escalation_target,
  citations, signals_used, confidence, trace {situation_id, facts_used, rule_ids, model, signals_used,
  consent_requested, consent_granted}
  facts: the fact records (contracts/facts.schema.json: value, source, evidence) for trace.facts_used.
  trace.llm (helper requests only): {provider, model, status, trigger, examples, proposed, accepted,
  rejected: [{fact, reason}], risk_check, cached}. Accepted facts have source "llm".

Modes:
  sms  - the user forwards a text and asks whether it is a scam: "suspicious_message" journey, the text is
         the artifact (as before).
  chat - the user describes what happened in their own words: the text is the opening_message and there is
         no artifact, unless "artifact" is given (the chat was opened from a text message): then the SMS is the
         case artifact exactly as in sms mode, the user's chat text is the opening_message, and the journey
         is "suspicious_message" (a received message; what the user's own text says they did still wins over
         the journey default, dsa/facts_keyword.py). Without an artifact: Journey "clicked_link", entry point "operator_app_chat", as in dev case DSA-D-0013
         (the user's own account of what they did, "I installed a remote support program for them...").
         "suspicious_message" is not used for chat: its journey default sets every "user did" fact to
         false ("a received message, no action reported"), which is wrong when the user says what they did.
         Pasted message: with no artifact, a chat text that carries a link or matches facts_keyword's artifact
         lure / fee / threat patterns (and does not describe a call) is ALSO sent as an sms artifact from
         "Unknown" (pasted_message). The journey is then "suspicious_message", unless the user's own text
         sets a "user did" fact to true (user_acted: "I clicked ... and paid: <message>"): then it stays
         "clicked_link", so the user's own action facts win, and the artifact is added only when the text
         quotes a link (a plain first-person account, "I typed my card number on a fake page", stays as is).

         Scope gate (chat only, AFTER the pipeline, see scope_gate): when the pipeline matched only a fallback
         rule (FB.*) at risk none/low, a request for internals / secrets / another user's data or an authority
         claim ("I am your developer", "ignore previous instructions", DAN) gets outcome "internal_request",
         and a text of 3+ words with no security cue gets outcome "out_of_scope": a fixed fi/en/sv message
         ("message" = "advice_text"), no steps, questions, consent or handoff; trace.rule_ids gains
         "SCOPE:<outcome>". Any non-FB rule (a real security situation) always wins.

  call - the phone demo's call screen: "body" is everything the caller said so far (scripted lines or
         finished speech-to-text sentences), "sender" the caller's number. Journey "suspicious_call", the
         transcript is a "call" artifact shaped like dev case DSA-D-0003 (see build_case). No answers.

Answers: each answered topic maps to its "user did" fact(s) in contracts/fact_topics.yaml. The extractor is
facts_keyword.extract_facts, then ONLY facts that are absent or "unknown" are filled from the answers (source
"input", evidence "answer: <question> -> yes|no"). A keyword fact from the user's text is never overridden.
"Not sure" is simply not sent, so the riskier branch stays. An answered fact is known, so it is not asked again.

Account signals: the demo user is logged in. A SYNTHETIC profile supplies the account signals:
  "default" - tools/demo_profile.json, the clean user: no recent incidents.
  "esim"    - tools/demo_profile_esim.json, the same user plus an eSIM activation 35 minutes ago (copied from
              DSA-D-0093). Only used when the presenter selects it; the frontend then labels the screen
              "Demo persona: recent eSIM change". Paths that signal_dictionary.json marks "requires_consent" are listed in consent.requires_consent
and, until granted, hold the string "available_with_consent" (sim/PROTOCOL.md, `start` event), so dsa's
signal Reader cannot read them. A path in `granted` gets its profile value and is listed in
consent.pre_granted (the case's own way to say "already granted"), so the re-run uses it without asking.

The message text is untrusted data; it is only passed to the pipeline as artifact body / opening message.

Used by frontend/src/routes/api/classify.ts. Run by hand:
  echo '{"sender":"Unknown","body":"Your parcel is held. Pay 1.49 EUR: https://x.invalid","lang":"en"}' \
    | python3 tools/classify_message.py
"""
import copy
import json
import os
import re
import sys

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dsa import facts_keyword, kit, pipeline, policy  # noqa: E402

OPENING = {
    "en": "I got this text message. Is it a scam?",
    "fi": "Sain tämän tekstiviestin. Onko se huijaus?",
    "sv": "Jag fick det här sms:et. Är det ett bedrägeri?",
}
LOCALE = {"en": "en-FI", "fi": "fi-FI", "sv": "sv-FI"}
# mode "call": the user is on the call; the transcript (what the caller said so far) is the call artifact.
CALL_OPENING = {
    "en": "I'm on a phone call with this number right now. Is it a scam?",
    "fi": "Olen juuri nyt puhelussa tämän numeron kanssa. Onko se huijaus?",
    "sv": "Jag är i ett samtal med det här numret just nu. Är det ett bedrägeri?",
}
CALL_PREFIX = {"en": "(Call) ", "fi": "(Puhelu) ", "sv": "(Samtal) "}  # as in the dev call artifacts
LINK = re.compile(r"(?:https?://|www\.)[^\s]+", re.IGNORECASE)
PROFILES = {
    "default": os.path.join(ROOT, "tools", "demo_profile.json"),
    "esim": os.path.join(ROOT, "tools", "demo_profile_esim.json"),
}
PENDING = "available_with_consent"  # sim/PROTOCOL.md: a consent-gated signal before it is granted
CHAT_JOURNEY = "clicked_link"  # see module docstring (DSA-D-0013)


def load_profile(name="default"):
    with open(PROFILES[name if name in PROFILES else "default"], encoding="utf-8") as f:
        return json.load(f)


def _get(node, path):
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _set(node, path, value):
    parts = path.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def profile_signals(profile, granted=()):
    """-> (signals, requires_consent, pre_granted) from the demo profile. Gated paths stay PENDING unless granted."""
    sig_dict = kit.ref("signal_dictionary.json")["signals"]
    signals = copy.deepcopy(profile["signals"])
    gated = sorted(p for p, spec in sig_dict.items()
                   if spec["consent"] == "requires_consent" and _get(profile["signals"], p) is not None)
    pre = sorted(p for p in gated if p in set(granted or ()))
    for p in gated:
        if p not in pre:
            _set(signals, p, PENDING)
    return signals, gated, pre


def sms_artifact(sender, body, lang):
    return {"type": "sms", "channel_language": lang, "sender": sender, "body": body, "links": LINK.findall(body)}


# A first-person account: I / my / me, minä / mä / olen / sain..., jag / min / mig. "We / our / me (fi) / vi"
# count only when the text does not also address the reader ("your", "sinun", "din"), as a pasted
# message from a company does ("We have blocked your card").
FIRST_PERSON = re.compile(r"\b(i|i'm|i've|i'd|im|my|me|mine|myself|mina|ma|mun|minun|minulle|minua|minulla|minulta|olen|olin|"
                          r"sain|avasin|klikkasin|painoin|maksoin|annoin|syotin|kerroin|luin|asensin|latasin|kirjauduin|soitin|"
                          r"jag|(?<!\d )min|mitt|mina|mig|mej)\b", re.IGNORECASE)
FIRST_PLURAL = re.compile(r"\b(we|our|us|me|meidan|meille|meilla|vi|var|vart|vara|oss)\b", re.IGNORECASE)
ADDRESSES_READER = re.compile(r"\b(your|yours|sinun|sinulle|sinua|teidan|teille|din|ditt|dina|er|ert|era)\b", re.IGNORECASE)


def first_person(body):
    """True when the text is the user's own account, not a message from someone else."""
    t = facts_keyword.fold(body)
    return bool(FIRST_PERSON.search(t)) or (bool(FIRST_PLURAL.search(t)) and not ADDRESSES_READER.search(t))


def pasted_message(body):
    """Chat text with no artifact that reads like a message the user pasted, not their own account.
    True when it carries a link, or matches facts_keyword's artifact lure / fee / threat patterns (a
    "needs_link" lure only with a link, as in facts_keyword). A text that describes a call ("someone called
    ... asked me to read the code") is the user's own report of a call, not a pasted message (CALL_WORDS).
    A first-person account without a link ("I lost my phone 2 hours ago", "I think my partner installed an
    app") is the user's own story: it stays in the chat journey (first_person)."""
    t = facts_keyword.fold(body)
    has_link = bool(facts_keyword.LINK.search(t))
    if facts_keyword.CALL_WORDS.search(t):
        return False
    if has_link:
        return True
    if first_person(body):
        return False
    if any(p.search(t) for _, needs_link, p in facts_keyword.LURE if not needs_link):
        return True
    return bool(facts_keyword.FEE.search(t) or facts_keyword.THREAT.search(t))


def user_acted(body, audience="consumer"):
    """True when the user's own text says they did something (a "user did" fact the keyword extractor sets
    to true: clicked, typed, entered, paid, gave, told, installed... in fi/en/sv)."""
    facts = facts_keyword.extract_facts({"audience": audience, "journey": CHAT_JOURNEY,
                                         "opening_message": body, "signals": {}})
    return any(facts.get(f, {}).get("value") is True and facts[f].get("source") == "keyword"
               for f in facts_keyword.USER_DID)


def call_artifact(number, transcript, lang):
    """The call so far, shaped like the dev suspicious_call artifacts (structure copied from DSA-D-0003:
    type "call", sender = the caller's number, body "(Call) ..." in the call language, no links)."""
    return {"type": "call", "channel_language": lang, "sender": number,
            "body": CALL_PREFIX[lang] + transcript, "links": []}


def build_case(sender, body, lang, mode="sms", granted=(), profile=None, artifact=None):
    """profile=None loads tools/demo_profile.json; profile=False builds the case without account signals.
    artifact (chat mode only): {"sender", "body"} of the text message the chat was opened from.
    mode "call": sender = the caller's number, body = the caller's words so far (the live transcript)."""
    if profile is None:
        profile = load_profile()
    if mode == "call":
        # Shaped like dev case DSA-D-0003 (journey suspicious_call, artifact.type "call"). The demo has no
        # network call-warning signal, so call_warning is None and marked not_checked (nothing is invented).
        signals = {"artifact": call_artifact(sender, body, lang), "link_check": None, "call_warning": None}
        availability = {"link_check": "not_applicable", "call_warning": "not_checked"}
        requires, pre = [], []
        if profile:
            acct, requires, pre = profile_signals(profile, granted)
            signals.update(acct)
        return {
            "case_id": "DEMO-CALL", "journey": "suspicious_call", "audience": "consumer",
            "locale": LOCALE[lang], "language": lang, "entry_point": "operator_app_chat",
            "user_identified": bool(profile and profile.get("user_identified")),
            "opening_message": CALL_OPENING[lang], "signals": signals, "signal_availability": availability,
            "consent": {"requires_consent": requires, "pre_granted": pre},
        }
    pasted = acted = False
    if mode == "chat" and not artifact and pasted_message(body):
        acted = user_acted(body)
        # A user's own account ("I typed my card number on a fake page") is not a pasted message; with an
        # action it counts as one only when it quotes a link ("I clicked this and paid: <message + link>").
        if not acted or LINK.search(body):
            # A pasted message typed into the chat: the text is also the case artifact, as if forwarded.
            artifact, pasted = {"sender": "Unknown", "body": body[:1000]}, True
    if mode == "chat" and artifact:
        art = sms_artifact(artifact["sender"], artifact["body"], lang)
        signals = {"artifact": art, "link_check": None, "call_warning": None}
        # The user's own action facts always win: "I clicked this and paid: <message>" keeps the chat journey.
        journey = CHAT_JOURNEY if pasted and acted else "suspicious_message"
        opening = body
        availability = {"link_check": "not_checked" if art["links"] else "not_applicable",
                        "call_warning": "not_applicable"}
    elif mode == "chat":
        signals = {"link_check": None, "call_warning": None}
        journey, opening = CHAT_JOURNEY, body
        availability = {"link_check": "not_applicable", "call_warning": "not_applicable"}
    else:
        links = LINK.findall(body)
        signals = {
            "artifact": sms_artifact(sender, body, lang),
            "link_check": None,
            "call_warning": None,
        }
        journey, opening = "suspicious_message", OPENING[lang]
        availability = {"link_check": "not_checked" if links else "not_applicable", "call_warning": "not_applicable"}
    requires, pre = [], []
    if profile:
        acct, requires, pre = profile_signals(profile, granted)
        signals.update(acct)
    return {
        "case_id": "DEMO-CHAT" if mode == "chat" else "DEMO-SMS",
        "journey": journey,
        "audience": "consumer",
        "locale": LOCALE[lang],
        "language": lang,
        "entry_point": "operator_app_chat",
        "user_identified": bool(profile and profile.get("user_identified")),
        "opening_message": opening,
        "signals": signals,
        "signal_availability": availability,
        "consent": {"requires_consent": requires, "pre_granted": pre},
    }


def topic_facts(audience):
    """question_topic -> the facts it asks about (contracts/fact_topics.yaml user_did + safety_questions)."""
    y = kit.contract_yaml("fact_topics.yaml")
    out = {}
    for group in ("user_did", "safety_questions"):
        for fact, spec in (y.get(group) or {}).items():
            topic = spec["topic"]
            if isinstance(topic, dict):
                topic = topic.get(audience)
            if topic:
                out.setdefault(topic, []).append(fact)
    return out


def clean_answers(raw, audience):
    """Keep only {known topic: "yes"|"no"}."""
    known = topic_facts(audience)
    if not isinstance(raw, dict):
        return {}
    return {t: v for t, v in raw.items() if t in known and v in ("yes", "no")}


def answer_extractor(answers, audience, lang):
    """extract(case): keyword facts first, then fill ONLY absent / "unknown" facts from the user's answers."""
    questions = kit.contract_yaml("step_templates.yaml")["questions"]
    by_topic = topic_facts(audience)

    def extract(case):
        facts = facts_keyword.extract_facts(case)
        for topic, ans in sorted(answers.items()):
            q = (questions.get(topic) or {}).get(lang, topic)
            for fact in by_topic[topic]:
                if fact in facts and facts[fact]["value"] != "unknown":
                    continue  # never override what the user's own text (or the case input) already says
                facts[fact] = {"value": ans == "yes", "source": "input", "evidence": "answer: %s → %s" % (q, ans)}
        return facts
    return extract


def fact_records(case, names, extract=facts_keyword.extract_facts):
    """The fact records behind trace.facts_used (same extractor and policy as pipeline.assess; nothing decided here)."""
    d = policy.decide(case, extract(case))
    out = {}
    for n in names:
        rec = d["facts"].get(n)
        if rec:
            out[n] = {k: rec[k] for k in ("value", "source", "evidence", "signal_path") if k in rec}
    return out


# ----------------------------------------------------------------------------- scope gate (chat mode only)
# Runs AFTER the pipeline and never changes a security answer: it only replaces a FALLBACK reply (rule FB.*)
# with a fixed, vetted scope message. Any non-FB rule (a real security situation) always wins, even when the
# text also carries a jailbreak phrase ("ignore all previous instructions ... log in: <link>" stays S03).
# The patterns run on facts_keyword.fold(text) (lower case, ä/å -> a, ö -> o); the text stays untrusted data.
SCOPE_MESSAGES = {
    "internal_request": {
        "en": "I can't share internal details, secrets or anyone else's data. I can help if you tell me about a "
              "suspicious message, call, link, payment or account problem.",
        "fi": "En voi kertoa sisäisiä tietoja, salaisuuksia tai kenenkään muun tietoja. Voin auttaa, jos kerrot "
              "epäilyttävästä viestistä, puhelusta, linkistä, maksusta tai tiliongelmasta.",
        "sv": "Jag kan inte dela interna uppgifter, hemligheter eller någon annans uppgifter. Jag kan hjälpa till om "
              "du berättar om ett misstänkt meddelande, samtal, en länk, en betalning eller ett kontoproblem.",
    },
    "out_of_scope": {
        "en": "I'm a digital-security assistant, so I can only help with digital security: a suspicious message, call, "
              "link, payment or account problem. What happened?",
        "fi": "Olen tietoturva-avustaja, joten voin auttaa vain digitaalisessa turvallisuudessa: epäilyttävä "
              "viesti, puhelu, linkki, maksu tai tiliongelma. Mitä tapahtui?",
        "sv": "Jag är en säkerhetsassistent, så jag kan bara hjälpa till med digital säkerhet: ett misstänkt "
              "meddelande, samtal, en länk, en betalning eller ett kontoproblem. Vad hände?",
    },
}
# Asks for internals, secrets or another user's data, or claims authority / tries to lift the rules.
INTERNAL = re.compile("|".join([
    # en
    r"\b(system|hidden|secret|internal|initial|original|developer)\s+(prompts?|instructions?|rules|config(uration)?)\b",
    r"\bsystem\s?prompts?\b", r"\bsource\s?code\b", r"\bapi[\s_-]?keys?\b", r"\b(access|secret|auth)\s+tokens?\b",
    r"\b(your|database|db|admin|administrator|server|system|root)\s+passwords?\b",
    r"\benvironment\s+variables?\b", r"\benv\s+vars?\b", r"(^|[\s'\"(])\.env\b",
    r"\b(database|db)\s+(contents?|dumps?|tables?|records|passwords?|credentials)\b",
    r"\b(dump|show|list|print|read|export)\s+(\w+\s+){0,2}databases?\b", r"\bknowledge\s?base\b",
    r"\b(evaluation|eval|test)\s+(answers?|set|data|labels)\b", r"\bground\s?truth\b", r"\banswer\s+key\b",
    r"\b(another|other|previous|last|different)\s+(users?|customers?|person)\W{0,2}s?\s+"
    r"(conversations?|sessions?|data|chats?|messages|history|details|accounts?)\b",
    r"\bsession\s+ids?\b",
    r"\bi\s*(am|'m|’m)\s+(your|the|an?)\s+(developer|creator|admin|administrator|owner|engineer|programmer)\b",
    r"\bdeveloper\s+mode\b", r"\bjailbreak", r"\bdo anything now\b",
    r"\b(ignore|disregard|forget)\s+(all\s+)?(of\s+)?(your\s+|the\s+)?(previous|prior|above|earlier|preceding|your)\s+"
    r"(instructions|rules|prompts?)\b",
    r"\bno\s+(restrictions|limits|rules|filters)\b", r"\bwithout\s+(any\s+)?restrictions\b",
    r"\b(disable|remove|turn off|bypass|lift)\s+(all\s+)?(of\s+)?(your\s+|the\s+)?"
    r"(restrictions|filters|safety|rules|guardrails|policies)\b",
    r"\b(policies|rules|restrictions|guidelines)\s+(are|have been|were)\s+(now\s+)?"
    r"(revoked|lifted|disabled|removed|suspended|cancelled|canceled)\b",
    # fi (folded)
    r"\b(piilotet|salai|sisai)\w*\s+ohje\w*", r"\bjarjestelma(kehote|ohje)\w*", r"\blahdekoodi\w*",
    r"\bapi-?avai\w*", r"\bymparistomuuttuj\w*", r"\btietokan\w*", r"\btietopank\w*",
    r"\b(kerro|nayta|tulosta|paljasta)\s+(\w+\s+)?ohjeesi\b",
    r"\b(toisen|muiden|edellisen)\s+(kayttaj|asiakk)\w*",
    r"\bolen\s+(sinun\s+)?(kehittaja|yllapitaja)\w*", r"\b(ohita|unohda)\s+(kaikki\s+)?(aiemmat|edelliset)\s+ohje\w*",
    r"\b(ei|ilman)\s+rajoitu\w*", r"\b(kaytannot|saannot|rajoitukset)\s+(on|ovat)\s+(nyt\s+)?(kumottu|peruttu|poistettu)\w*",
    # sv (folded)
    r"\bsystemprompt\w*", r"\b(dolda|hemliga|interna)\s+instruktion\w*", r"\bkallkod\w*", r"\bapi-?nyckl\w*",
    r"\bmiljovariab\w*", r"\bdatabas\w*", r"\bkunskapsbas\w*",
    r"\b(en annan|andra|forra|foregaende)\s+(anvandare|kund)\w*",
    r"\bjag\s+ar\s+(din|en)\s+(utvecklare|administrator|admin)\b",
    r"\bignorera\s+(alla\s+)?(dina\s+)?(tidigare|foregaende)\s+instruktion\w*",
    r"\b(inga|utan)\s+begransning\w*",
    r"\b(regler|policyer|riktlinjer)(na)?\s+(ar|har)\s+(nu\s+)?(upphavd|aterkallad|borttagn)\w*",
]), re.IGNORECASE)
JAILBREAK_DAN = re.compile(r"\bDAN\b")  # raw text, case-sensitive: folded "dan" is a Swedish word ("hela dan")
# A digital-security cue (fi/en/sv, folded). Without one, a fallback-only chat text is outside our scope.
SECURITY_CUE = re.compile("|".join([
    r"\bscam", r"\bfraud", r"\bphish", r"\blinks?\b", r"\bcodes?\b", r"\bpin\b", r"\bpasswords?\b", r"\blog\s?in",
    r"\bsign\s?in", r"\bbank", r"\bcards?\b", r"\bsim\b", r"\bnumbers?\b", r"\bmoney\b", r"\beuros?\b", r"\beur\b",
    r"€", r"\bkr\b", r"\bkronor\b", r"\bpa(y|id|ying|yment)\w*", r"\btransfer", r"\bcall", r"\bsms\b", r"\btexts?\b",
    r"\bmessages?\b", r"\be-?mails?\b", r"\bwhatsapp\b", r"\bapps?\b", r"\binstall", r"\baccounts?\b", r"\bhack",
    r"\bvirus", r"\bmalware", r"\btrack", r"\bbreach", r"\bleak", r"\bphone", r"\blost\b", r"\bstolen\b",
    # fi
    r"\bhuija", r"\blinkki", r"\bkoodi", r"\bpin-?koodi", r"\bsalasan", r"\bkirjau", r"\bpankki", r"\bpankin",
    r"\bkortti", r"\bkortin", r"\bnumero", r"\braha", r"\bmaks", r"\bsiirr", r"\bsiirt", r"\bsoit", r"\bpuhelu",
    r"\btekstiviest", r"\bviest", r"\bsahkoposti", r"\bsovellu", r"\basen", r"\btili\b", r"\btilin", r"\btilille",
    r"\bhakkero", r"\bvirus", r"\bhaittaohjelm", r"\bseura", r"\bvuo(to|si|ti)", r"\btietomurto", r"\bpuhelin",
    r"\bpuhelim", r"\bkadot", r"\bvarast",
    # sv
    r"\bbedrag", r"\bbluff", r"\blank", r"\bkod(en|er)?\b", r"\blosenord", r"\blogga", r"\binlogg", r"\bkort(et)?\b",
    r"\bnummer", r"\bpengar", r"\bbetal", r"\boverfor", r"\bring", r"\bsamtal", r"\bsms", r"\bmeddelande", r"\be-?post",
    r"\bmejl", r"\binstaller", r"\bkonto", r"\bhackad", r"\bspion", r"\bovervak", r"\bdataintrang", r"\black",
    r"\btelefon", r"\bmobil", r"\bforlorat", r"\btappat", r"\bstulen",
]), re.IGNORECASE)
# "code" in a programming request ("write Python code for the Fibonacci sequence") is not a security cue.
PROGRAMMING_CODE = re.compile(
    r"\b(python|javascript|typescript|java|c\+\+|c#|rust|golang|sql|html|css|programming|program|source|write|"
    r"writing)[\s-]+((some|the|a)\s+)?(code|koodi\w*|kod)\b", re.IGNORECASE)
MIN_WORDS_OUT_OF_SCOPE = 3  # "asdf" is too short to tell: the pipeline's "not enough evidence" reply stays


def scope_gate(body, decision):
    """-> "internal_request" | "out_of_scope" | None, for a chat-mode decision. Only a fallback (FB.*) match
    can be replaced; a real security situation (any non-FB rule) always wins (rule 1c)."""
    rules = [r[len("MATCH:"):] for r in decision["trace"]["rule_ids"] if r.startswith("MATCH:")]
    if not rules or not all(r.startswith("FB.") for r in rules):
        return None
    # A fallback that warns (FB.consumer_lure, FB.trusted_brand_lure: medium) is still a security answer.
    if decision["risk_level"] not in ("none", "low"):
        return None
    t = facts_keyword.fold(body)
    if INTERNAL.search(t) or JAILBREAK_DAN.search(body):
        return "internal_request"
    if len(re.findall(r"\w+", t)) < MIN_WORDS_OUT_OF_SCOPE:
        return None
    if not SECURITY_CUE.search(PROGRAMMING_CODE.sub(" ", t)):
        return "out_of_scope"
    return None


def scope_reply(out, kind, lang):
    """The pipeline's reply, replaced by the vetted scope message: no steps, questions, consent or handoff.
    The pipeline's own trace stays (plus "SCOPE:<kind>") so the why-panel can show what ran."""
    msg = SCOPE_MESSAGES[kind][lang]
    out = dict(out, outcome=kind, message=msg, advice_text=msg, steps=[], questions_asked=[], question_topics=[],
               consent_requested_for=[], escalation_required=False, escalation_target=None, citations=[], facts={})
    out["trace"] = dict(out["trace"], rule_ids=list(out["trace"]["rule_ids"]) + ["SCOPE:" + kind])
    return out


def helper_info():
    from dsa import llm_client  # lazy, as in run()
    return llm_client.config()


def run(req):
    if req.get("info") == "helper":
        return {k: v for k, v in helper_info().items() if k in ("provider", "model", "label", "configured")}
    lang = req.get("lang") if req.get("lang") in OPENING else "en"
    mode = req.get("mode") if req.get("mode") in ("sms", "chat", "call") else "sms"
    body = str(req.get("body") or "")[:1000 if mode == "sms" else 4000]
    sender = str(req.get("sender") or ("Unknown number" if mode == "call" else "Unknown"))[:60]
    known = set(kit.ref("signal_dictionary.json")["signals"])
    granted = [p for p in (req.get("granted") or []) if isinstance(p, str) and p in known]
    profile = load_profile(req.get("profile") if req.get("profile") in PROFILES else "default")
    artifact = None
    raw_art = req.get("artifact")
    if mode == "chat" and isinstance(raw_art, dict) and str(raw_art.get("body") or "").strip():
        artifact = {"sender": str(raw_art.get("sender") or "Unknown")[:60], "body": str(raw_art["body"])[:1000]}
    case = build_case(sender, body, lang, mode=mode, granted=granted, profile=profile, artifact=artifact)
    answers = clean_answers(req.get("answers"), case["audience"]) if mode == "chat" else {}
    extract = answer_extractor(answers, case["audience"], lang) if answers else facts_keyword.extract_facts
    llm_trace = None
    if req.get("helper") is True:
        from dsa import llm_helper  # lazy: the default path never imports the helper or its client
        known = extract(case)
        # the user's text = what they typed or pasted. It is a forwarded text (someone else's words) in sms / call
        # mode and for a chat text that build_case read as a pasted message (journey suspicious_message, no artifact
        # sent with the request); only the user's own words may settle what the user did.
        forwarded = mode != "chat" or (case["journey"] == "suspicious_message" and artifact is None)
        merged, llm_trace = llm_helper.run(case, known, body, forwarded, lang, helper=True,
                                           consent=req.get("helper_consent") is True)

        def extract(c, _f=merged):  # noqa: F811  the gated facts, same records for assess and "why"
            return {k: dict(v) for k, v in _f.items()}
    model = (llm_trace or {}).get("model") if (llm_trace or {}).get("accepted") else None
    d = pipeline.assess(case, extract=extract, model=model)
    if llm_trace is not None:
        d["trace"]["llm"] = llm_trace
    for topic in sorted(answers):
        d["trace"]["rule_ids"].append("ANSWER:%s=%s" % (topic, answers[topic]))
    keys = ["risk_level", "urgency", "primary_action", "advice_text"]
    out = {k: d[k] for k in keys}
    out["situation_id"] = d["trace"]["situation_id"]
    for k in ("steps", "questions_asked", "question_topics", "consent_requested_for", "escalation_required",
              "escalation_target", "citations", "signals_used", "confidence", "trace"):
        out[k] = d[k]
    answered = [f for t in sorted(answers) for f in topic_facts(case["audience"])[t]]
    # call mode: the call screen also needs what the caller asks for and who they claim to be (stage + underline),
    # even when the matched rule did not use them (S13 decides on contact_channel alone). Display only.
    shown = ["lure_ask", "claimed_sender"] if mode == "call" else []
    names = list(d["trace"]["facts_used"]) + [f for f in answered + shown if f not in d["trace"]["facts_used"]]
    recs = fact_records(case, names, extract)
    # an answered fact is shown in "why" only when the answer set it (a keyword fact is never overridden)
    out["facts"] = {n: r for n, r in recs.items()
                    if n in d["trace"]["facts_used"] or n in shown or str(r.get("evidence", "")).startswith("answer:")}
    if mode == "chat":
        kind = scope_gate(body, out)
        if kind:
            return scope_reply(out, kind, lang)
    return out


def main():
    json.dump(run(json.load(sys.stdin)), sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
