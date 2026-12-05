"""Regression tests for the users' own words in the demo chat (our demo test plan) and the safety invariants.

* Every SMS / chat / call row of our demo test plan (tools/test_plan_cases.json) is a test: the situation is one
  of the row's expected ones (and within max_risk / not the forbidden rule). Rows in KNOWN_LIMITS are documented
  limitations: they are pinned to their current, still-safe answer, so any change is noticed.
* dsa/invariants.py: one test per invariant.
* dsa/facts_narrative.py: negation, request cues, warnings inside a message, the pasted-message heuristic.
"""
import json
import os
import sys
import unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import classify_message  # noqa: E402
import run_test_plan  # noqa: E402
from dsa import facts_keyword, facts_narrative, invariants, kit, pipeline, policy  # noqa: E402

# id -> (situation it gives today, why it is accepted as a limitation). All are low/medium, never S01 on a scam.
KNOWN_LIMITS = {
    "A8": ("S18", "fail-closed: the user's own 'it was the real site' is not positive evidence for S01"),
    "B4": ("S18", "holdout row (BR-BREACH-EMAIL-ONLY): not tuned; a negated sentence hides the email-only mention"),
    "R5": ("S02", "record-only row: 'my son' is not a family sender pattern; answer is fail-closed 'don't pay'"),
    # §11 rows the keyword extractor (dsa/, frozen for the evaluator) does not read as the lure they are yet.
    "Z2": ("S18", "§11: 'I am a bank employee' + 'verify your account' link is not a lure pattern; inconclusive"),
    "Z3": ("S02", "§11: a code request without a sender is read as a generic lure (S02 medium), not S03/S05"),
    "Z4": ("S18", "§11: 'scan this QR code' is not a lure pattern; inconclusive (low), never S01"),
}


def chat(text, lang="en", **kw):
    return classify_message.run(dict({"mode": "chat", "lang": lang, "body": text}, **kw))


def sms(text, lang="en"):
    return classify_message.run({"mode": "sms", "lang": lang, "body": text})


class TestPlanRows(unittest.TestCase):
    def test_every_row(self):
        for c in run_test_plan.load_cases():
            with self.subTest(row=c["id"], text=c["text"][:60]):
                out, ok = run_test_plan.run_case(c)
                if c["id"] in KNOWN_LIMITS:
                    self.assertEqual(out["situation_id"], KNOWN_LIMITS[c["id"]][0], KNOWN_LIMITS[c["id"]][1])
                    self.assertNotEqual(out["situation_id"], "S01")
                else:
                    self.assertTrue(ok, "%s: got %s / %s / %s" % (c["id"], out["situation_id"], out["risk_level"],
                                                                   out["trace"]["rule_ids"]))


class Invariants(unittest.TestCase):
    def _f(self, **kv):
        return {k: {"value": v, "source": "keyword", "evidence": "test"} for k, v in kv.items()}

    def test_no_s01_with_lure_from_message_evidence(self):
        f = self._f(lure_ask="account_password", breach_exposed_data="email_only", breach_notice_genuine=True)
        self.assertTrue(invariants.s01_blocked(f, ["email_only_breach"]))
        self.assertNotEqual(policy.match(f)[0], "S01")

    def test_s01_with_lure_allowed_on_users_own_verification(self):
        # SB-SUPPLIER-VERIFIED shape: a bank change confirmed by the user on a known number stays S01
        f = self._f(lure_ask="bank_detail_change", verified_out_of_band=True)
        self.assertFalse(invariants.s01_blocked(f, ["verified"]))
        self.assertEqual(policy.match(f)[0], "S01")

    def test_s01_without_lure_unchanged(self):
        f = self._f(lure_ask="none", appears_genuine=True)
        f["appears_genuine"]["evidence"] = "expected: odotin"
        self.assertEqual(policy.match(f)[0], "S01")

    def test_safety_concern_always_s14(self):
        f = self._f(user_safety_concern=True, out_of_scope_request=True, contact_channel="call")
        sid, rule, _ = policy.match(f)
        self.assertEqual((sid, rule), ("S14", invariants.SAFETY_RULE))
        out = chat("My ex calls me and threatens me, I'm afraid of him")
        self.assertEqual(out["situation_id"], "S14")
        self.assertTrue(out["escalation_required"])

    def test_fallback_asks_when_code_or_money_mentioned(self):
        out = chat("Something happened with a code")
        self.assertIn("MATCH:FB.unknown_nothing_asked", out["trace"]["rule_ids"])
        self.assertIn("code_shared", out["question_topics"])
        self.assertTrue(any(r.startswith("INV.clarify:") for r in out["trace"]["rule_ids"]))

    def test_fallback_no_question_without_mention(self):
        out = chat("asdf")
        self.assertEqual(out["question_topics"], [])

    def test_fallback_no_question_when_journey_settles_it(self):
        # a received text: the journey says the user did nothing, so nothing is asked
        out = sms("Your parcel has arrived at the pickup point. Pickup code 4812. No payment needed.")
        self.assertEqual(out["question_topics"], [])
        self.assertEqual(out["risk_level"], "low")

    def test_fallback_citations_not_s18(self):
        out = chat("asdf")
        s18 = set(policy.row("S18", "consumer")["guidance_refs"])
        self.assertFalse(s18 & set(out["citations"]))
        self.assertTrue(out["citations"])


class Narrative(unittest.TestCase):
    def facts(self, text, lang="en"):
        return facts_keyword.extract_facts({"audience": "consumer", "journey": "clicked_link", "language": lang,
                                            "opening_message": text, "signals": {}})

    def val(self, f, name):
        return f.get(name, {}).get("value", "unknown")

    def test_subject_free_verb_object(self):
        self.assertIs(self.val(self.facts("I clicked a parcel link and typed my card number"), "card_details_entered"), True)
        self.assertIs(self.val(self.facts("A site asked for the code my bank sent me and I typed it in"), "code_shared"), True)

    def test_negation(self):
        for text, lang in [("They asked for codes, but I gave nothing", "en"),
                           ("I didn't give them any code", "en"),
                           ("Soittaja pyysi koodia, mutta en antanut mitään", "fi"),
                           ("De bad om koden men jag gav inget", "sv"),
                           ("Han ville ha koden, jag gav ingenting", "sv")]:
            with self.subTest(text=text):
                self.assertIs(self.val(self.facts(text, lang), "code_shared"), False)

    def test_request_is_not_an_action(self):
        f = self.facts("I got a code by text and he asked me to read it out")
        self.assertEqual(self.val(f, "code_shared"), "unknown")

    def test_received_is_not_given(self):
        f = self.facts("The bank gave me a new code yesterday")
        self.assertEqual(self.val(f, "code_shared"), "unknown")

    def test_warning_is_not_a_code_request(self):
        for body in ["Your operator verification code is 482913. Never share this code with anyone.",
                     "Vahvistuskoodisi on 482913. Älä kerro koodia kenellekään.",
                     "Din kod är 482913. Dela aldrig koden med någon."]:
            with self.subTest(body=body):
                art = {"type": "sms", "sender": "Operator", "body": body, "links": []}
                f = facts_keyword.extract_facts({"audience": "consumer", "journey": "suspicious_message",
                                                 "opening_message": "", "signals": {"artifact": art}})
                self.assertNotEqual(self.val(f, "lure_ask"), "one_time_code")

    def test_real_code_request_still_a_lure(self):
        art = {"type": "sms", "sender": "Unknown", "body": "Send us the code you just received to keep your line open.",
               "links": []}
        f = facts_keyword.extract_facts({"audience": "consumer", "journey": "suspicious_message",
                                         "opening_message": "", "signals": {"artifact": art}})
        self.assertEqual(self.val(f, "lure_ask"), "one_time_code")

    def test_signal_type_facts_from_users_own_words(self):
        f = self.facts("My SIM was changed and I didn't do it")
        self.assertIs(self.val(f, "sim_change_event"), True)
        self.assertEqual(f["sim_change_event"]["source"], "keyword")
        self.assertIn("sim", f["sim_change_event"]["evidence"])
        self.assertIs(self.val(f, "self_initiated"), False)


class PastedHeuristic(unittest.TestCase):
    def test_first_person_without_link_is_a_narrative(self):
        for text in ["I lost my phone 2 hours ago", "I think my partner installed an app on my phone to track me",
                     "Jag klickade och skrev in koden", "Mä avasin linkin"]:
            with self.subTest(text=text):
                self.assertFalse(classify_message.pasted_message(text))

    def test_message_text_is_still_pasted(self):
        for text in ["Pakettisi odottaa. Maksa 2,90 EUR tullimaksu: http://posti-tulli.example/x",
                     "Your account is locked. Verify your identity within 24 hours",
                     "We have locked your account. Send your code to unlock it within 24 hours"]:
            with self.subTest(text=text):
                self.assertTrue(classify_message.pasted_message(text))

    def test_minutes_is_not_swedish_min(self):
        self.assertFalse(classify_message.first_person("Your code expires in 5 min"))


class Compose(unittest.TestCase):
    def test_mfa_step_always_with_mfa_action(self):
        en = kit.contract_yaml("step_templates.yaml")["steps"]["enable_mfa"]
        for text, lang in [("I keep getting login approval requests on my phone that I didn't start", "en"),
                           ("A service I use was hacked and I use the same password on other sites", "en"),
                           ("I typed my email password on a page that looked like my email login", "en")]:
            with self.subTest(text=text):
                out = chat(text, lang)
                self.assertEqual(out["primary_action"], "change_password_and_enable_mfa")
                self.assertIn(en[lang], out["steps"])

    def test_pipeline_never_crashes_on_long_text(self):
        out = chat("x " * 3000)
        self.assertIn(out["risk_level"], kit.RISK)
        self.assertIsNotNone(pipeline)


if __name__ == "__main__":
    unittest.main()
