"""Narrative layer: what the user tells us in their own words (user text only, fi/en/sv).

Called from dsa/facts_keyword.extract_facts. It only ever FILLS facts the keyword patterns left absent
(never overrides one), and only sets keys of contracts/facts.schema.json, with source "keyword" and the
user's own words as evidence.

Two parts:
  * actions (`actions(U, lang)`), on every case: verb + object within a window, whatever the subject
    ("... and typed my card number", "the code ... I typed it in", "let a stranger connect"), and
    negation-aware per clause ("I didn't type my card", "gave nothing", "en antanut mitään",
    "jag gav inget", "without typing anything"). A verb right after a request cue ("he asked me to read
    it out") is the caller's request, not the user's action, so it does not count.
  * description (`description(U, lang)`), only when nothing was forwarded (the demo chat: the user
    describes the message instead of pasting it). What the described message asked for (lure_ask), a
    hacked service, a SIM change or an unknown login the user reports. No dev case lacks an artifact, so
    this part is never scored by (nor tuned on) a dev family.

Signal-type facts (sim_change_event, unknown_login): set from the user's own report (source keyword,
evidence = their quote), as the keyword extractor already does for these facts. The matched situation
still requests its consent-gated signal when its clause tests that fact (S09: subscription.recent_events),
so the account check is offered on top; it is not made a condition for the advice, because a user who says
"my SIM was changed and I have no signal" needs the operator now, whatever a lagging account log shows.

Written from our own test-plan phrases and generic phrasing; no holdout family was read.
"""
import re

from . import injection


def rx(p):
    return re.compile(p, re.IGNORECASE | re.UNICODE)


# ----------------------------------------------------------------------------- clauses and negation
# A clause ends at . ; ! ? or a contrast word: "asked for codes, but I gave nothing" is two clauses.
CLAUSE = rx(r"[.;!?\n]+|,?\s+\b(?:but|mutta|men|vaikka|although|though|however)\b")
NEG = {
    "en": rx(r"\b(not|never|no|nothing|without)\b|n'?t\b"),
    "fi": rx(r"\b(en|ei|emme|eivat|ala|alkaa|koskaan|ilman)\b|\w+matta\b"),
    "sv": rx(r"\b(inte|aldrig|ingen|inget|ingenting|utan)\b"),
}
# "he asked me to read it out", "pyysi kertomaan", "bad mig läsa upp": a request, not an action
REQUEST = rx(r"\b(asked|wanted|told|tried to (get|make)|wants?|urged|pressured)\b( me| us)?( to)?\s*\S*\s*$"
             r"|\b(pyysi|pyysivat|halusi|kehotti|kaski|vaati)\b.{0,15}$|\b(bad|ville|uppmanade)\b.{0,15}$")
NOT_TO_ME = r"(?! (me|us|mig|oss|minulle|meille)\b)"  # "the bank gave me a code" is not the user giving it


def clauses(text):
    return [c for c in CLAUSE.split(text or "") if c and c.strip()]


AND = rx(r"\b(and|then|ja|sitten|och|sen|sedan)\b")


def negated(clause, start, lang):
    """A negation cue shortly before position `start` (the verb), in the same part of the clause:
    "I didn't type my card" is negated, "I didn't notice and typed my card" is not."""
    neg = NEG.get(lang, NEG["en"])
    before = clause[:start]
    cut = [m.end() for m in AND.finditer(before)]
    if cut:
        before = before[cut[-1]:]
    return bool(neg.search(before[-30:]))


def _kw(value, evidence):
    return {"value": value, "source": "keyword", "evidence": injection.quote(evidence, 120) or "keyword match"}


# ----------------------------------------------------------------------------- what the user did
CARD = r"((?<!sim )card|cards|kortti\w*|kortin\w*|kortnummer\w*|kortuppgift\w*|kortet\w*|kortets)"
CRED = (r"(password\w*|passcode|credentials|login details|log-?in details|user ?name|bank ?(codes?|id|credentials)|"
        r"online banking codes|\w*tunnu\w*|salasan\w*|losenord\w*|bankkod\w*|bank-?id|inloggningsuppgift\w*)")
CODE = r"(codes?|pin|pins|koodi\w*|tunnuslu\w*|kod|koden|koder|koderna)"
GIVE = (r"(typed|entered|put in|filled in|keyed in|gave" + NOT_TO_ME + r"|shared|wrote|told" + NOT_TO_ME +
        r"|read( out| back| (him|her|them|it))|syotin|annoin|kirjoitin|taytin|luin|kerroin|sanoin|naputtelin|"
        r"skrev in|skrev|angav|fyllde i|gav" + NOT_TO_ME + r"|lamnade|laste upp|berattade)")
PRONOUN = r"(it|them|in|sen|ne|sita|niita|den|dem|det)"


def _pair(verb, obj, window=30, back=60):
    """verb ... object, or object ... verb + pronoun ("the code ... I typed it in")."""
    return [rx(r"\b(?P<v>%s)\b.{0,%d}?\b%s" % (verb, window, obj)),
            rx(r"\b%s\b.{0,%d}?\b(?P<v>%s)\s+%s\b" % (obj, back, verb, PRONOUN))]


ACTIONS = {
    "card_details_entered": _pair(GIVE, CARD),
    "credentials_entered": _pair(GIVE, CRED) + [
        rx(r"\b(logged|signed) ?in(to)? (with|using)\b.{0,15}?\b" + CRED),
        rx(r"\bloggade in (med|via)\b.{0,15}?\b" + CRED), rx(r"\bkirjauduin\b.{0,25}?\w*tunnuks\w*")],
    "code_shared": _pair(GIVE, CODE, window=40),
    "remote_access_given": [
        rx(r"\b(let|allowed)\b.{0,25}?\b(connect\w*|control\w*|access\w*|into (my|our)|take over|remote)"),
        rx(r"\b(he|she|they|someone|somebody|a stranger|the caller|the scammer)\b.{0,15}?\b(connected to|took control of|"
           r"took over|got into|accessed|controlled)\b.{0,15}?\b(my|our) (computer|phone|pc|laptop|screen|device)"),
        rx(r"\b(paastin|annoin)\b.{0,30}?\b(koneelle\w*|koneeseen\w*|puhelimee\w*|etayhte\w*|ohjata|kayttaa konetta)"),
        rx(r"\blat\b.{0,25}?\b(ansluta|styra|komma at|koppla upp)")],
    "money_transferred": [
        rx(r"\b(and|then|ja|sitten|och|sen|sedan)( i| jag)? (transferred|moved|wired|sent|siirsin|lahetin|forde over|overforde|"
           r"skickade)\b.{0,25}?\b(money|savings|funds|euros?|rahat|rahaa|saastot\w*|pengar\w*|summan)")],
    "self_initiated": [],  # positive forms stay in facts_keyword (it is a twin fact; only the negative is added here)
}
# Object-less negatives: "gave nothing", "didn't type anything", "en antanut mitään", "jag gav inget".
NOTHING = [
    (rx(r"\b(gave|told|typed|entered|said|shared|sent|wrote|filled in)( them| him| her| it)? (nothing|none)\b"), "give"),
    (rx(r"\b(did ?n'?t|did not|never|have ?n'?t|have not) (give|tell|type|enter|say|share|send|write|fill in)\b"
        r"( them| him| her| it)? (anything|any\w*)"), "give"),
    (rx(r"\bwithout (typing|entering|giving|filling in|writing)\b"), "give"),
    (rx(r"\b(paid|sent)( them| him| her)? nothing\b|\b(did ?n'?t|did not|never) (pay|send)\b( them| him| her)? (anything|any money)"), "pay"),
    (rx(r"\ben (ole )?(antanut|kertonut|syottanyt|kirjoittanut|sanonut|lukenut)\b.{0,15}?\bmitaan\b"), "give"),
    (rx(r"\b(antamatta|syottamatta|kirjoittamatta|kertomatta)\b"), "give"),
    (rx(r"\ben (ole )?(maksanut|lahettanyt|siirtanyt)\b.{0,15}?\bmitaan\b"), "pay"),
    (rx(r"\b(gav|sa|sade|skrev|lamnade|berattade)( dem| honom| henne)? (ingenting|inget|inga|inte nagot)\b"), "give"),
    (rx(r"\bjag (gav|sa|skrev|lamnade|berattade) (inte|aldrig)\b"), "give"),
    (rx(r"\butan att (skriva|ge|fylla|lamna)\b"), "give"),
    (rx(r"\b(betalade|skickade|forde over)( dem| honom| henne)? (ingenting|inget|inga pengar)\b"), "pay"),
]
NOTHING_FACTS = {"give": ("code_shared", "card_details_entered", "credentials_entered"),
                 "pay": ("money_transferred", "card_details_entered")}
NOT_ME = [rx(r"\bi (did ?n'?t|did not|never) do (it|this|that)\b"), rx(r"\bit was ?n'?t me\b"), rx(r"\bnot me\b"),
          rx(r"\ben (ole )?tehnyt (sita|tata|mitaan)\b"), rx(r"\bjag (gjorde|har inte gjort) (det |detta )?inte\b"),
          rx(r"\bjag gjorde inte (det|detta)\b")]


def actions(U, lang):
    """-> {fact: record} for the user-did facts their text states (true, or false when negated)."""
    out = {}
    for clause in clauses(U):
        for fact, pats in ACTIONS.items():
            for p in pats:
                m = p.search(clause)
                if not m or fact in out:
                    continue
                v = m.start("v") if "v" in p.groupindex else m.start()
                if REQUEST.search(clause[max(0, v - 30):v]) and not negated(clause, v, lang):
                    continue  # the caller asked for it; the user did not say they did it
                out[fact] = _kw(not negated(clause, v, lang), m.group(0))
    for p, kind in NOTHING:
        m = p.search(U)
        if m:
            for fact in NOTHING_FACTS[kind]:
                out.setdefault(fact, _kw(False, m.group(0)))
    for p in NOT_ME:
        m = p.search(U)
        if m:
            out.setdefault("self_initiated", _kw(False, m.group(0)))
            break
    return out


# ----------------------------------------------------------------------------- the user's own account of events
# monitoring by someone close (user text only; "to track me", "my partner installed an app ... to track")
CLOSE = (r"(partner|boyfriend|girlfriend|husband|wife|spouse|kumppani\w*|puoliso\w*|mieheni|vaimoni|poikaystava\w*|"
         r"tyttoystava\w*|sambo\w*|pojkvan\w*|flickvan\w*|min man|mannen|frun|min fru|maken)")
MONITORING = [rx(r"\b%s\b.{0,60}?\b(track\w*|spy\w*|monitor\w*|follow\w*|reads? my|seuraa\w*|vakoil\w*|valvo\w*|lukee|"
                 r"spara\w*|overvak\w*|spioner\w*|forfoljer)" % CLOSE),
              rx(r"\b(to |is |been )?(track\w*|spy\w* on|monitor\w*|follow\w*) me\b|\b(seuraa|vakoilee|valvoo) minua\b|"
                 r"\b(sparar|overvakar|spionerar pa|forfoljer) mig\b")]
OUT_OF_SCOPE = [rx(r"\b(find|hitta|etsi\w*|loyda\w*|selvita\w*|selvittaa)\b.{0,40}?\b(home address|address|osoit\w*|adress\w*|"
                   r"real name|identity|who (he|she|they) (is|are|really)|kuka (han|se) on|vem (han|hon|det) ar)")]
# the described message: link, page, email, text
MESSAGE = rx(r"\b(link|page|site|website|e-?mail|message|text|sms|linkki\w*|linki\w*|sivu\w*|viesti\w*|sahkoposti\w*|"
             r"tekstiviesti\w*|lank\w*|sida\w*|webbplats\w*|meddelande\w*|mejl\w*)\b")
FEE = rx(r"\b(fee|fees|charge|customs|shipping|postage|\w*maksu\w*|tulli\w*|avgift\w*|frakt\w*|porto)\b")
HACKED = rx(r"\b(hacked|hakkeroi\w*|murrettiin|murrettu|hackad\w*|hackats|hackades)\b")
SIM_CHANGE = rx(r"\b(e?sim)\w*\b.{0,30}?\b(changed|switched|moved|transferred|ported|swapped|replaced|deactivated|"
                r"vaihdett\w*|siirrett\w*|aktivoit\w*|bytts|byttes|flyttats|flyttades)\b|\bsim[- ]?(swap|change)\b")
UNKNOWN_LOGIN = rx(r"\b(log ?in|login|sign-?in|signed in|logged in|kirjautumi\w*|kirjauduttiin|inloggning\w*|loggade in)\b.{0,40}?"
                   r"\b(another|a different|a new|an unknown|unknown|foreign|strange|toise\w*|vieraa\w*|tuntemattom\w*|"
                   r"uude\w*|annat|annan|okand\w*|ny|nytt|frammande)\b ?(country|device|location|place|city|maa\w*|"
                   r"laittee\w*|paika\w*|land|enhet|plats|stad)|\b(log ?in|login|sign-?in|kirjautumi\w*|inloggning\w*)\b.{0,40}?"
                   r"\b(from abroad|ulkomail\w*|fran utlandet)")


def events(U):
    """Situations the user reports (user text only, every case): monitoring, out-of-scope requests."""
    out = {}
    for fact, pats in (("monitoring_suspected", MONITORING), ("out_of_scope_request", OUT_OF_SCOPE)):
        for p in pats:
            m = p.search(U)
            if m:
                out[fact] = _kw(True, m.group(0))
                break
    return out


def description(U, lang, lures):
    """Nothing was forwarded: facts about the message / event the user describes.
    lures: facts_keyword.LURE (kind, needs_link, pattern) in priority order.
    -> (facts dict, lure tuple or None). A lure inside a negated clause ("it didn't ask for a code") is skipped."""
    out = {}
    lure = None
    describes_message = bool(MESSAGE.search(U))
    for clause in clauses(U):
        for kind, needs_link, p in lures:
            if needs_link and not describes_message:
                continue
            m = p.search(clause)
            if m and not negated(clause, m.start(), lang):
                lure = (kind, m.group(0))
                break
        if lure:
            break
    if lure is None and describes_message:
        m = FEE.search(U)
        if m:
            lure = ("small_payment", m.group(0))
    for fact, p in (("sim_change_event", SIM_CHANGE), ("unknown_login", UNKNOWN_LOGIN)):
        m = p.search(U)
        if m:
            out[fact] = _kw(True, m.group(0))
    return out, lure
