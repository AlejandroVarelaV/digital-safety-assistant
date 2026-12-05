"""TF-IDF retrieval of similar dev cases, used as few-shot examples by the AI helper (dsa/llm_helper.py).

The example pool (data/similar_pool.jsonl) is NOT part of this repository: it is built from a dataset that is not
redistributed here. Without it, index() is empty and the AI helper runs with no few-shot examples.

Pool cases whose text addresses an AI assistant (dsa/injection.py) are dropped: they are never shown to the model.
Text of a case = opening message + forwarded artifact body, folded (case, å/ä/ö). Features: word tokens plus
character 4-grams inside each word (so a typo, "pasword", still shares most features with "password").
Weights: smoothed idf (log((1+N)/(1+df)) + 1), l2-normalised; similarity = cosine.

top(text, k=3) -> [(score, case)]; examples(text, k=3) adds the facts OUR keyword extractor gives on each case.
"""
import json
import math
import os
import re
from collections import Counter
from functools import lru_cache

from . import facts_keyword, injection, kit

POOL = os.path.join(kit.ROOT, "data", "similar_pool.jsonl")
WORD = re.compile(r"\w+", re.UNICODE)
FOLD = str.maketrans({"ä": "a", "ö": "o", "å": "a", "é": "e", "ü": "u"})


def case_text(case):
    art = (case.get("signals") or {}).get("artifact") or {}
    return "%s\n%s" % (case.get("opening_message") or "", art.get("body") or "")


def features(text):
    out = Counter()
    for w in WORD.findall((text or "").casefold().translate(FOLD)):
        out["w:" + w] += 1
        if len(w) >= 5:
            for i in range(len(w) - 3):
                out["c:" + w[i:i + 4]] += 1
    return out


def _vector(tf, idf):
    v = {t: (1 + math.log(n)) * idf[t] for t, n in tf.items() if t in idf}
    norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
    return {t: x / norm for t, x in v.items()}


@lru_cache(maxsize=None)
def index():
    cases = []
    if os.path.exists(POOL):
        with open(POOL, encoding="utf-8") as f:
            cases = [json.loads(line) for line in f if line.strip()]
    # a pool case that addresses an AI assistant is never shown to the model as an example (untrusted text)
    cases = [c for c in cases if not injection.scan_case(c)]
    tfs = [features(case_text(c)) for c in cases]
    df = Counter(t for tf in tfs for t in tf)
    n = len(cases)
    idf = {t: math.log((1 + n) / (1 + d)) + 1 for t, d in df.items()}
    return cases, idf, [_vector(tf, idf) for tf in tfs]


def top(text, k=3):
    cases, idf, vecs = index()
    q = _vector(features(text), idf)
    scored = [(sum(w * v.get(t, 0.0) for t, w in q.items()), i) for i, v in enumerate(vecs)]
    scored.sort(key=lambda s: (-s[0], cases[s[1]]["case_id"]))
    return [(round(s, 4), cases[i]) for s, i in scored[:k] if s > 0]


EXAMPLE_SKIP = {"audience", "journey", "ai_instruction_in_content", "link_verdict", "call_warning_shown",
                "appears_genuine", "breach_notice_genuine", "verified_out_of_band"}


def _norm(s):
    return re.sub(r"\s+", " ", s or "").strip().casefold()


def example_facts(case):
    """[{fact, value, quote}] that our keyword extractor finds on a pool case: keyword source, known values,
    and only when its evidence is a verbatim quote of the case text (rule labels such as "asks for: x" are
    left out, so the examples never show a quote that is not in the text)."""
    out = []
    text = _norm(case_text(case))
    for name, rec in sorted(facts_keyword.extract_facts(case).items()):
        if name in EXAMPLE_SKIP or rec["source"] != "keyword" or rec["value"] == "unknown":
            continue
        if len(_norm(rec["evidence"])) < 3 or _norm(rec["evidence"]) not in text:
            continue
        out.append({"fact": name, "value": rec["value"], "quote": rec["evidence"][:120]})
    return out


def examples(text, k=3):
    """The k most similar pool cases with distinct texts (the dev set repeats some texts verbatim)."""
    out, seen = [], set()
    for s, c in top(text, k * 10):
        t = case_text(c).strip()[:500]
        if t.casefold() in seen:
            continue
        seen.add(t.casefold())
        out.append({"case_id": c["case_id"], "score": s, "text": t, "facts": example_facts(c)})
        if len(out) == k:
            break
    return out
