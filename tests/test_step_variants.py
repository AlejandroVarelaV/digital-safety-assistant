"""Context-aware step variants (contracts/step_templates.yaml step_variants, dsa/compose.py variant_key):
every variant, in every language, is detected by the official dsakit.textcheck.find_steps as the SAME step ID,
has no jargon and no unsafe claim, and is one short sentence; a swap never changes the answer's step IDs."""
import sys

sys.dont_write_bytecode = True

import os
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dsa import compose, kit, policy, validate_answer  # noqa: E402
from dsa.kit import textcheck as tc  # noqa: E402
from tests.kit_extras import HAS_JARGON  # noqa: E402

LANGS = ("fi", "en", "sv")
T = kit.contract_yaml("step_templates.yaml")


def ctx(channels=(), link=False, att=False, acted=False):
    ch = list(channels)
    return {"has_link": link, "has_attachment": att, "channel": ch[0] if ch else "unknown", "channels": ch,
            "user_acted": acted}


class VariantTemplates(unittest.TestCase):
    def test_every_variant_is_detected_as_its_own_step(self):
        n = 0
        for sid, variants in T["step_variants"].items():
            self.assertIn(sid, T["steps"], sid)
            for key, langs in variants.items():
                self.assertEqual(set(langs), set(LANGS), (sid, key))
                for lang, text in langs.items():
                    with self.subTest(step=sid, variant=key, lang=lang):
                        self.assertIn(sid, tc.find_steps(text), text)
                        n += 1
        self.assertGreaterEqual(n, 3 * 15)

    def test_variants_are_clean_short_sentences(self):
        for sid, variants in T["step_variants"].items():
            for key, langs in variants.items():
                for lang, text in langs.items():
                    with self.subTest(step=sid, variant=key, lang=lang):
                        self.assertEqual(tc.find_unsafe(text, None, lang=lang), [], text)
                        if HAS_JARGON:
                            self.assertEqual(tc.jargon_hits(text, lang), [], text)
                        self.assertEqual(len(tc.sentences(text)), 1, text)
                        self.assertLessEqual(len(tc.words(text)), 18, text)

    def test_every_variant_key_is_reachable(self):
        contexts = [ctx(), ctx(["call"]), ctx(["email"]), ctx(["chat-app"]), ctx(["sms"]), ctx(link=True),
                    ctx(["email"], link=True), ctx(["chat-app"], acted=True), ctx(["call", "sms"])]
        reached = {(s, compose.variant_key(s, c)) for s in T["step_variants"] for c in contexts}
        for sid, variants in T["step_variants"].items():
            for key in variants:
                self.assertIn((sid, key), reached, (sid, key))

    def test_why_variants_exist_in_all_languages(self):
        for sid, (suffix, _) in compose.WHY_VARIANTS.items():
            self.assertEqual(set(T["why"]["%s.%s" % (sid, suffix)]), set(LANGS), sid)


class VariantSelection(unittest.TestCase):
    def test_presuppositions(self):
        vk = compose.variant_key
        self.assertEqual(vk("dont_open_link", ctx(["sms"])), "no_link")
        self.assertIsNone(vk("dont_open_link", ctx(["sms"], link=True)))
        self.assertEqual(vk("dont_open_link", ctx(["email"], link=True)), "email")
        self.assertEqual(vk("hang_up_dont_call_back", ctx(["chat-app"], acted=True)), "message_acted")
        self.assertEqual(vk("hang_up_dont_call_back", ctx(["email"])), "message")
        self.assertEqual(vk("hang_up_dont_call_back", ctx()), "unknown")
        self.assertIsNone(vk("hang_up_dont_call_back", ctx(["call"])))
        self.assertIsNone(vk("hang_up_dont_call_back", ctx(["call", "sms"])))
        self.assertEqual(vk("delete_or_report_message", ctx(["call"])), "call")
        self.assertIsNone(vk("delete_or_report_message", ctx(["call", "sms"])))  # a text came too
        self.assertEqual(vk("keep_evidence", ctx(["chat-app"])), "chat_app")
        self.assertEqual(vk("dont_open_attachment", ctx(["email"])), "no_attachment")
        self.assertIsNone(vk("dont_open_attachment", ctx(["email"], att=True)))
        self.assertIsNone(compose.variant_key("dont_open_link", None))

    def test_context_from_case(self):
        case = {"audience": "consumer", "language": "en", "journey": "other",
                "opening_message": "Someone on WhatsApp asked me for money", "signals": {}}
        c = compose.context(case, {})
        self.assertEqual((c["channel"], c["has_link"]), ("chat-app", False))
        case["signals"] = {"artifact": {"type": "sms", "body": "Pay: http://x.example", "links": ["http://x.example"]}}
        case["opening_message"] = "Is this a scam?"
        c = compose.context(case, {"contact_channel": {"value": "sms", "source": "artifact", "evidence": "x"}})
        self.assertEqual((c["channel"], c["has_link"]), ("sms", True))


class VariantComposition(unittest.TestCase):
    """Every situation x audience x language under every context: same step IDs as the default answer, and
    the answer still passes validate_answer (required steps found by find_steps, no unsafe claim, language)."""

    def test_variant_answers_keep_step_ids_and_validate(self):
        sits, _ = policy.table()
        contexts = [("WhatsApp", None), ("email", None), ("call", "call"), ("", None)]
        for sid in sits:
            for audience in ("consumer", "small_business"):
                res = {"final": {"situation": sid, "rule": "T"}, "base": {"situation": sid, "rule": "T"},
                       "branches": [], "questions": []}
                for lang in LANGS:
                    base = compose.compose({"case_id": "T", "audience": audience, "language": lang}, res)
                    for word, art_type in contexts:
                        case = {"case_id": "T", "audience": audience, "language": lang,
                                "opening_message": ("I got this on %s" % word) if word else "help",
                                "signals": {"artifact": {"type": art_type, "body": "", "links": []}} if art_type else {}}
                        with self.subTest(sid=sid, audience=audience, lang=lang, ctx=word or "unknown"):
                            ans = compose.compose(case, res, facts={})
                            self.assertEqual(ans["step_ids"], base["step_ids"])
                            self.assertEqual(validate_answer.check(case, ans, sid), [])


if __name__ == "__main__":
    unittest.main()
