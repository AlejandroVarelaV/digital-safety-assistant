"""Run every SMS / chat / call row of our demo test plan through the demo's classifier and print a table.

    PYTHONDONTWRITEBYTECODE=1 .venv/bin/python tools/run_test_plan.py [--facts] [--json OUT] [ID ...]

Rows come from tools/test_plan_cases.json. Each row is sent to tools/classify_message.run exactly as the
frontend sends it ({mode, lang, body, answers, granted, artifact}), so dsa.pipeline decides. Columns:
id | expected | got | risk | rule ids (match rule only; --facts adds the fact records) | pass/fail.

A row passes when the situation is one of `expect`, the risk is at most `max_risk` (if given) and the
matched rule is not `not_rule` (if given). "H" marks holdout rows (record only, never tuned on), "R" rows
the plan only asks to record. Exit code 0 always: this is a report, the regression test is
tests/test_chat_narratives.py.

AI helper (dsa/llm_helper.py, OFF unless asked):
    run_test_plan.py --helper [--cases FILE] [--max-calls N] [--dry-run] [--json OUT]
--helper runs every row twice, OFF (as above) and ON (helper + consent), and prints per row: decision OFF vs ON,
the trigger, and the proposed / accepted / rejected facts, then the totals (model calls, cache hits, fills
rejected by each gate rule, including the risk check). --dry-run computes only the trigger (no model call).
--max-calls N: at most N real model calls in this run (dsa/llm_client.CALL_LIMIT); cached answers are always
used, and a row that would need call N+1 shows status "error: call budget reached" (its rules' answer stands).
--pace S waits S seconds after each real call (free-tier rate limits).
--cases FILE: another case file of the same shape (e.g. tools/unseen_phrasings.json).
"""
import argparse
import json
import os
import sys
import time

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import classify_message  # noqa: E402
from dsa import kit  # noqa: E402

CASES = os.path.join(ROOT, "tools", "test_plan_cases.json")
LONG = ("I got a message and I am not sure what it is. " * 120)[:5000]


def load_cases(path=CASES):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["cases"]


def request(c):
    body = LONG if c["text"] == "@LONG5000@" else c["text"]
    req = {"mode": c["mode"], "lang": c["lang"], "body": body, "sender": "Unknown"}
    for k in ("answers", "granted", "artifact"):
        if c.get(k):
            req[k] = c[k]
    return req


def match_rule(out):
    rules = out["trace"]["rule_ids"]
    m = [r[len("MATCH:"):] for r in rules if r.startswith("MATCH:")]
    extra = [r for r in rules if r.startswith(("RISKIER:", "SAFETY:", "ASK:", "CONSENT.request"))]
    return (m[0] if m else "?"), extra


def judge(c, out):
    """outcome rows (§11): the scope gate's outcome must match. Every other row must get a security answer
    (no "outcome"): situation in `expect` (when given), risk within max_risk / min_risk (when given)."""
    if c.get("outcome"):
        return out.get("outcome") == c["outcome"]
    if out.get("outcome"):
        return False
    sid = out["situation_id"]
    rule, _ = match_rule(out)
    ok = sid in c["expect"] if c.get("expect") else True
    if ok and c.get("max_risk"):
        ok = kit.RISK.index(out["risk_level"]) <= kit.RISK.index(c["max_risk"])
    if ok and c.get("min_risk"):
        ok = kit.RISK.index(out["risk_level"]) >= kit.RISK.index(c["min_risk"])
    if ok and c.get("not_rule"):
        ok = rule != c["not_rule"]
    return ok


def run_case(c):
    out = classify_message.run(request(c))
    return out, judge(c, out)


def fact_str(out):
    parts = []
    for n, r in sorted(out.get("facts", {}).items()):
        if n in ("audience", "journey"):
            continue
        ev = str(r.get("evidence", ""))[:50]
        parts.append("%s=%s[%s:%s]" % (n, json.dumps(r["value"]), r.get("source", "?")[:3], ev))
    return "; ".join(parts)


def decision_str(out):
    return "%s/%s/%s" % (out["situation_id"], out["risk_level"], out["primary_action"])


def fills_str(items, key="value"):
    return "; ".join("%s=%s" % (i.get("fact"), json.dumps(i.get(key))) for i in items) or "-"


def helper_main(a, cases):
    """OFF vs ON per row. Real model calls are counted by dsa/llm_client.STATS (cache hits are free)."""
    from collections import Counter

    from dsa import facts_keyword, llm_client, llm_helper
    llm_client.CALL_LIMIT = a.max_calls  # real calls only; cached answers are always used
    rows, reasons = [], Counter()
    n_ok_off = n_ok_on = changed = 0
    print("%-7s %-9s %-34s %-34s %-5s %s" % ("id", "expected", "OFF", "ON", "same", "trigger"))
    print("-" * 120)
    for c in cases:
        req = request(c)
        off = classify_message.run(req)
        ok_off = judge(c, off)
        if a.dry_run:
            case = classify_message.build_case(req.get("sender", "Unknown"), req["body"], req["lang"], mode=req["mode"],
                                               granted=req.get("granted") or (), artifact=req.get("artifact"))
            ans = classify_message.clean_answers(req.get("answers"), case["audience"]) if req["mode"] == "chat" else {}
            ext = classify_message.answer_extractor(ans, case["audience"], req["lang"]) if ans else facts_keyword.extract_facts
            why = llm_helper.trigger(case, ext(case))
            print("%-7s %-9s %-34s %-34s %-5s %s" % (c["id"], "/".join(c["expect"]), decision_str(off), "(dry run)", "",
                                                    why or "-"))
            rows.append({"id": c["id"], "trigger": why})
            continue
        before = llm_client.STATS["call"]
        on = classify_message.run(dict(req, helper=True, helper_consent=True))
        if llm_client.STATS["call"] > before and a.pace:
            time.sleep(a.pace)  # free-tier rate limits (HTTP 429); the product itself never sleeps or retries
        ok_on = judge(c, on)
        tl = on["trace"].get("llm") or {}
        same = decision_str(off) == decision_str(on)
        changed += not same
        n_ok_off += ok_off
        n_ok_on += ok_on
        for r in tl.get("rejected", []):
            reasons[r["reason"]] += 1
        print("%-7s %-9s %-34s %-34s %-5s %s" % (c["id"], "/".join(c["expect"]),
                                                decision_str(off) + (" ok" if ok_off else " X"),
                                                decision_str(on) + (" ok" if ok_on else " X"), "yes" if same else "NO",
                                                "%s %s" % (tl.get("status"), tl.get("trigger") or "")))
        if tl.get("status") == "ok":
            print("        proposed: " + fills_str(tl["proposed"]))
            print("        accepted: " + "; ".join('%s=%s "%s"' % (x["fact"], json.dumps(x["value"]), x["quote"])
                                                   for x in tl["accepted"]) if tl["accepted"] else "        accepted: -")
            print("        rejected: " + ("; ".join("%s(%s)" % (r["fact"], r["reason"]) for r in tl["rejected"]) or "-"))
        elif tl.get("status") == "error":
            print("        error: " + tl.get("error", ""))
        rows.append({"id": c["id"], "expect": c["expect"], "off": decision_str(off), "on": decision_str(on),
                     "ok_off": ok_off, "ok_on": ok_on, "llm": tl})
    print("-" * 120)
    if a.dry_run:
        print("would call the model on %d / %d rows" % (sum(1 for r in rows if r["trigger"]), len(rows)))
    else:
        run = [r for r in rows if (r.get("llm") or {}).get("error") != "call budget reached"]
        print("rows run %d / %d | PASS OFF %d | PASS ON %d | decision changed %d" % (len(run), len(rows), n_ok_off,
                                                                                     n_ok_on, changed))
        print("model calls %d | cache hits %d | errors %d" % (llm_client.STATS["call"], llm_client.STATS["hit"],
                                                               llm_client.STATS["error"]))
        print("rejected fills by reason: %s" % (dict(sorted(reasons.items())) or "{}"))
        print("rejected by the risk check (lowers_risk + removes_escalation + removes_question): %d"
              % (reasons["lowers_risk"] + reasons["removes_escalation"] + reasons["removes_question"]))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--facts", action="store_true", help="print the fact records under each row")
    ap.add_argument("--json", help="write the per-row results to this file")
    ap.add_argument("--cases", default=CASES, help="case file (default tools/test_plan_cases.json)")
    ap.add_argument("--helper", action="store_true", help="OFF vs ON table with the AI helper")
    ap.add_argument("--dry-run", action="store_true", help="with --helper: trigger only, no model call")
    ap.add_argument("--max-calls", type=int, default=40, help="with --helper: stop after N real model calls")
    ap.add_argument("--pace", type=float, default=0.0, help="with --helper: seconds to wait after each real call")
    a = ap.parse_args()
    cases = [c for c in load_cases(a.cases) if not a.ids or c["id"] in a.ids]
    if a.helper:
        return helper_main(a, cases)
    rows, passed = [], 0
    print("%-8s %-3s %-13s %-4s %-8s %-36s %s" % ("id", "tag", "expected", "got", "risk", "rule", "result"))
    print("-" * 90)
    for c in cases:
        try:
            out, ok = run_case(c)
        except Exception as e:  # a crash is a fail, reported in the table
            print("%-8s CRASH %r" % (c["id"], e))
            rows.append({"id": c["id"], "ok": False, "crash": repr(e)})
            continue
        rule, extra = match_rule(out)
        tag = ("H" if c.get("holdout") else "") + ("R" if c.get("record") else "")
        passed += ok
        want = c.get("outcome") or "/".join(c.get("expect") or []) or (">=" + c.get("min_risk", "?"))
        got = out.get("outcome") or out["situation_id"]
        print("%-8s %-3s %-13s %-4s %-8s %-36s %s" % (c["id"], tag, want, got, "-" if out.get("outcome") else
                                                      out["risk_level"], rule, "PASS" if ok else "FAIL"))
        if a.facts:
            print("         facts: " + fact_str(out))
            if extra:
                print("         rules: " + " ".join(extra))
        rows.append({"id": c["id"], "ok": ok, "got": out["situation_id"], "risk": out["risk_level"], "rule": rule,
                     "facts": out.get("facts"), "action": out["primary_action"]})
    print("-" * 90)
    print("PASS %d / %d" % (passed, len(cases)))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
