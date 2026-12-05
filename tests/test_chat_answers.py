"""tools/classify_message.py chat mode: the SMS as artifact, decisive-question answers (fill unknown only,
never override a keyword fact), and the widened code_shared patterns (dsa/facts_keyword.py)."""
import sys

sys.dont_write_bytecode = True

import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import classify_message as cm  # noqa: E402
from dsa import facts_keyword  # noqa: E402

FI_SMS = "Pakettisi odottaa. Maksa 2,90 EUR tullimaksu: http://posti-tulli.example/x"
SIM_CALL = ("Someone called from my operator offering a free SIM upgrade. I got a code by text "
            "and he asked me to read it out.")


def chat(body, lang="en", **kw):
    return cm.run(dict(mode="chat", body=body, lang=lang, **kw))


def code_shared(text):
    c = {"case_id": "T", "audience": "consumer", "journey": "clicked_link", "opening_message": text, "signals": {}}
    return (facts_keyword.extract_facts(c).get("code_shared") or {}).get("value", "unknown")


class ArtifactChat(unittest.TestCase):
    def test_sms_artifact_in_chat_matches_sms_mode(self):
        sms = cm.run({"mode": "sms", "sender": "Posti", "body": FI_SMS, "lang": "fi"})
        ch = chat("Sain tämän tekstiviestin lähettäjältä Posti. Onko se huijaus?", lang="fi",
                  artifact={"type": "sms", "sender": "Posti", "body": FI_SMS})
        self.assertEqual(sms["situation_id"], "S02")
        self.assertEqual(ch["situation_id"], "S02")
        self.assertEqual(ch["primary_action"], sms["primary_action"])
        self.assertIn("artifact", ch["signals_used"])

    def test_without_artifact_the_quoted_question_alone_is_not_s02(self):
        ch = chat("Sain tämän tekstiviestin lähettäjältä Posti. Onko se huijaus?", lang="fi")
        self.assertNotEqual(ch["situation_id"], "S02")

    def test_case_artifact_and_opening(self):
        c = cm.build_case("U", "is this a scam?", "en", mode="chat", profile=False,
                          artifact={"sender": "Posti", "body": FI_SMS})
        art = c["signals"]["artifact"]
        self.assertEqual((art["type"], art["sender"], art["body"]), ("sms", "Posti", FI_SMS))
        self.assertEqual(art["links"], ["http://posti-tulli.example/x"])
        self.assertEqual(c["opening_message"], "is this a scam?")

    def test_artifact_ignored_in_sms_mode(self):
        out = cm.run({"mode": "sms", "body": FI_SMS, "lang": "fi", "artifact": {"body": "hello"}})
        self.assertEqual(out["situation_id"], "S02")


class PastedMessage(unittest.TestCase):
    """Chat with no artifact: a text that looks like a message (link / lure / fee / threat) is also the artifact."""

    def test_pasted_parcel_text_is_s02_like_the_sms(self):
        for lang in ("fi", "en", "sv"):
            ch = chat(FI_SMS, lang=lang)
            self.assertEqual(ch["situation_id"], "S02", lang)
            self.assertEqual(ch["facts"]["lure_ask"]["value"], "small_payment")
        c = cm.build_case("U", FI_SMS, "fi", mode="chat", profile=False)
        self.assertEqual(c["journey"], "suspicious_message")
        self.assertEqual((c["signals"]["artifact"]["sender"], c["signals"]["artifact"]["body"]), ("Unknown", FI_SMS))
        self.assertEqual(c["opening_message"], FI_SMS)

    def test_user_action_keeps_chat_journey(self):
        text = "I clicked the link in this text and paid 2,90 EUR: " + FI_SMS
        c = cm.build_case("U", text, "en", mode="chat", profile=False)
        self.assertEqual(c["journey"], cm.CHAT_JOURNEY)
        self.assertIn("artifact", c["signals"])
        out = chat(text)
        self.assertNotEqual(out["situation_id"], "S02")
        self.assertIs(out["facts"]["link_opened"]["value"], True)
        for t, lang in (("Klikkasin linkkiä ja maksoin: " + FI_SMS, "fi"),
                        ("Jag klickade på länken och betalade: " + FI_SMS, "sv")):
            self.assertEqual(cm.build_case("U", t, lang, mode="chat", profile=False)["journey"], cm.CHAT_JOURNEY, t)

    def test_detection(self):
        self.assertTrue(cm.pasted_message(FI_SMS))
        self.assertTrue(cm.pasted_message("Your account will be locked in 24 hours"))  # threat, no link
        self.assertTrue(cm.pasted_message("Customs fee due before delivery"))  # fee
        for t in ("I lost my phone on the bus", "Running 10 minutes late for dinner, see you soon!",
                  "Someone on WhatsApp says he is my son with a new number and needs 300 euros today",
                  SIM_CALL):  # a described call is the user's own report
            self.assertFalse(cm.pasted_message(t), t)

    def test_no_artifact_for_plain_chat(self):
        for t in ("I lost my phone on the bus",
                  "I typed my card number on a site that looked like my operator's login"):  # own account, no link
            c = cm.build_case("U", t, "en", mode="chat", profile=False)
            self.assertNotIn("artifact", c["signals"], t)
            self.assertEqual(c["journey"], cm.CHAT_JOURNEY)

    def test_unchanged_rows(self):
        self.assertEqual(chat(SIM_CALL)["situation_id"], "S09")
        self.assertEqual(chat("I typed my card number on a site that looked like my operator's login")["situation_id"], "S05")


class CallMode(unittest.TestCase):
    """mode "call": the call screen's transcript so far, shaped like dev case DSA-D-0003."""
    LINES = ["Good afternoon, this is Mikko from Example Bank's security department. Is Aino there?",
             "We've noticed some suspicious payments on her account, about nine hundred euros. I need to speak with her directly.",
             "To cancel them, I'll send codes to her banking app. She needs to read the codes to me as they arrive."]

    def call(self, body, lang="en"):
        return cm.run({"mode": "call", "lang": lang, "sender": "+358 9 000 9811", "body": body})

    def test_case_shape(self):
        c = cm.build_case("+358 9 000 9811", "Hello.", "fi", mode="call", profile=False)
        self.assertEqual(c["journey"], "suspicious_call")
        art = c["signals"]["artifact"]
        self.assertEqual((art["type"], art["sender"], art["body"], art["links"]),
                         ("call", "+358 9 000 9811", "(Puhelu) Hello.", []))
        self.assertIsNone(c["signals"]["call_warning"])
        self.assertEqual(c["signal_availability"]["call_warning"], "not_checked")

    def test_risk_rises_at_the_code_request(self):
        risks = [self.call(" ".join(self.LINES[:i + 1]))["risk_level"] for i in range(3)]
        self.assertEqual(risks[:2], ["low", "low"])
        self.assertIn(risks[2], ("high", "critical"))

    def test_answers_ignored_in_call_mode(self):
        out = cm.run({"mode": "call", "lang": "en", "body": " ".join(self.LINES), "answers": {"x": "yes"}})
        self.assertFalse(any(r.startswith("ANSWER:") for r in out["trace"]["rule_ids"]))


class Answers(unittest.TestCase):
    def test_question_then_yes_then_no(self):
        first = chat(SIM_CALL)
        self.assertEqual(first["situation_id"], "S09")
        self.assertIn("code_shared", first["question_topics"])
        yes = chat(SIM_CALL, answers={"code_shared": "yes"})
        no = chat(SIM_CALL, answers={"code_shared": "no"})
        for d, v in ((yes, True), (no, False)):
            self.assertNotIn("code_shared", d["question_topics"])  # never asked again
            rec = d["facts"]["code_shared"]
            self.assertEqual((rec["value"], rec["source"]), (v, "input"))
            self.assertTrue(rec["evidence"].startswith("answer: "))
        self.assertEqual(yes["primary_action"], first["primary_action"])  # riskier branch was already shown
        self.assertNotEqual(no["primary_action"], yes["primary_action"])

    def test_answer_never_overrides_keyword_fact(self):
        d = chat("I have tell my PIN to someone", answers={"code_shared": "no"})
        rec = d["facts"]["code_shared"]
        self.assertEqual((rec["value"], rec["source"]), (True, "keyword"))

    def test_extractor_fills_unknown_only(self):
        case = cm.build_case("U", "I didn't tell anyone the code", "en", mode="chat", profile=False)
        f = cm.answer_extractor({"code_shared": "yes", "money_transferred": "no"}, "consumer", "en")(case)
        self.assertEqual((f["code_shared"]["value"], f["code_shared"]["source"]), (False, "keyword"))
        self.assertEqual((f["money_transferred"]["value"], f["money_transferred"]["source"]), (False, "input"))

    def test_unknown_value_is_filled(self):
        case = cm.build_case("U", "hello", "en", mode="chat", profile=False)
        base = facts_keyword.extract_facts

        def with_unknown(c):
            f = base(c)
            f["code_shared"] = {"value": "unknown", "source": "keyword", "evidence": "t"}
            return f
        facts_keyword.extract_facts = with_unknown
        try:
            f = cm.answer_extractor({"code_shared": "yes"}, "consumer", "en")(case)
        finally:
            facts_keyword.extract_facts = base
        self.assertEqual((f["code_shared"]["value"], f["code_shared"]["source"]), (True, "input"))

    def test_money_answer(self):
        msg = "Someone on WhatsApp says he is my son with a new number and needs 300 euros today"
        first = chat(msg)
        self.assertEqual(first["situation_id"], "S04")
        self.assertIn("money_transferred", first["question_topics"])
        after = chat(msg, answers={"money_transferred": "yes"})
        self.assertNotIn("money_transferred", after["question_topics"])
        self.assertEqual(after["facts"]["money_transferred"]["value"], True)

    def test_bad_answers_dropped(self):
        self.assertEqual(cm.clean_answers({"code_shared": "maybe", "nope": "yes", "money_transferred": "no"},
                                          "consumer"), {"money_transferred": "no"})
        self.assertEqual(cm.clean_answers(["code_shared"], "consumer"), {})

    def test_topics_map_to_fact_topics_yaml(self):
        m = cm.topic_facts("small_business")
        self.assertEqual(m["payment_status"], ["money_transferred"])
        self.assertEqual(set(m["app_installed"]), {"app_installed", "attachment_content_enabled"})


class CodeSharedPatterns(unittest.TestCase):
    def test_new_phrases_true(self):
        for t in ("I have tell my PIN to someone", "I told him the code", "I've given the code",
                  "I’ve given the code", "olen kertonut koodin", "kerroin PIN-koodin",
                  "jag har sagt koden", "jag berättade koden"):
            self.assertIs(code_shared(t), True, t)

    def test_negations_false(self):
        for t in ("I didn't tell anyone the code", "I have not told anyone the code", "en ole kertonut koodia",
                  "jag har inte sagt koden", "jag berättade inte koden"):
            self.assertIs(code_shared(t), False, t)

    def test_not_true(self):
        for t in ("Should I give the code?", "I have given nobody the code"):
            self.assertIsNot(code_shared(t), True, t)


if __name__ == "__main__":
    unittest.main()
