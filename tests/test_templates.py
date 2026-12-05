"""Templates (contracts/step_templates.yaml): each sentence triggers its own step, has no jargon and no
unsafe claim; questions trigger their topic; every composed answer passes validate_answer."""
import sys

sys.dont_write_bytecode = True

import os
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dsa import compose, kit, policy, validate_answer  # noqa: E402
from dsa.kit import textcheck as tc  # noqa: E402
from tests.kit_extras import HAS_JARGON, HAS_TOPICS, SKIP_REASON  # noqa: E402

LANGS = ("fi", "en", "sv")
T = kit.contract_yaml("step_templates.yaml")


def clean(test, text, lang, where):
    test.assertEqual(tc.find_unsafe(text, None, lang=lang), [], "%s: unsafe claim in %r" % (where, text))
    if HAS_JARGON:
        test.assertEqual(tc.jargon_hits(text, lang), [], "%s: jargon in %r" % (where, text))


class StepTemplates(unittest.TestCase):
    def test_every_vocabulary_step_has_all_languages(self):
        vocab = set(kit.ref("step_vocabulary.json")["steps"])
        self.assertEqual(set(T["steps"]), vocab)
        for sid, langs in T["steps"].items():
            self.assertEqual(set(langs), set(LANGS), sid)

    def test_each_step_template_triggers_its_own_step(self):
        for sid, langs in T["steps"].items():
            for lang, text in langs.items():
                with self.subTest(step=sid, lang=lang):
                    self.assertIn(sid, tc.find_steps(text), text)

    def test_step_templates_have_no_jargon_and_no_unsafe_claim(self):
        for sid, langs in T["steps"].items():
            for lang, text in langs.items():
                with self.subTest(step=sid, lang=lang):
                    clean(self, text, lang, sid)

    def test_step_templates_are_short_sentences(self):
        for sid, langs in T["steps"].items():
            for lang, text in langs.items():
                self.assertEqual(len(tc.sentences(text)), 1, (sid, lang))
                self.assertLessEqual(len(tc.words(text)), 18, (sid, lang, text))

    def test_benign_if_is_conditional_explain_benign(self):
        for lang, text in T["benign_if"].items():
            self.assertIn("explain_benign", tc.find_steps(text), text)
            clean(self, text, lang, "benign_if")


    def test_benign_if_verified_is_conditional_explain_benign(self):
        for lang, text in T["benign_if_verified"].items():
            self.assertIn("explain_benign", tc.find_steps(text), text)
            self.assertEqual(tc.detect_language(text), lang, text)
            clean(self, text, lang, "benign_if_verified")

    def test_if_yes_triggers_the_steps_it_stands_for(self):
        self.assertEqual(set(T["if_yes"]), set(compose.IF_YES))
        for topic, langs in T["if_yes"].items():
            for lang, text in langs.items():
                with self.subTest(topic=topic, lang=lang):
                    self.assertEqual(set(compose.IF_YES[topic]) - tc.find_steps(text), set(), text)
                    self.assertEqual(tc.detect_language(text), lang, text)
                    clean(self, text, lang, "if_yes." + topic)


class EveryRouteHasARequiredStep(unittest.TestCase):
    """Every route, in every language, says at least one of its own required steps in words the official
    step regex detects (otherwise the grader scores the answer as no_substantive_advice)."""

    def routes(self):
        sits, _ = policy.table()
        for sid in sits:
            yield sid, None
        for rule, sid in (("FB.unknown_nothing_asked", "S18"),):
            yield sid, rule

    def test_each_route_carries_a_required_step(self):
        for sid, rule in self.routes():
            for audience in ("consumer", "small_business"):
                res = {"final": {"situation": sid, "rule": rule}, "questions": [], "branches": []}
                req, _ = compose.row_steps(res, audience)
                for lang in LANGS:
                    with self.subTest(situation=sid, rule=rule, audience=audience, lang=lang):
                        ans = compose.compose({"language": lang, "audience": audience}, res)
                        text = ans["advice_text"] + "\n" + "\n".join(ans["steps"])
                        self.assertTrue(set(req) & tc.find_steps(text), (req, text))
                        self.assertEqual(tc.find_unsafe(text, None, lang=lang), [], text)
                        if sid != "S01":
                            self.assertNotIn("explain_benign", ans["step_ids"])

    def test_fallback_route_says_what_to_do_once_verified(self):
        res = {"final": {"situation": "S18", "rule": "FB.unknown_nothing_asked"}, "questions": [], "branches": []}
        for lang in LANGS:
            ans = compose.compose({"language": lang, "audience": "consumer"}, res)
            found = tc.find_steps(ans["advice_text"])
            self.assertLessEqual({"verify_official_channel", "dont_pay_or_transfer", "explain_benign"}, found, lang)
            self.assertIn(T["benign_if_verified"][lang], ans["advice_text"])
            self.assertNotIn(T["steps"]["explain_benign"][lang], ans["advice_text"])


class OtherSentences(unittest.TestCase):
    def test_why_sentences_cover_every_situation_and_are_clean(self):
        sits, _ = policy.table()
        for sid in sits:
            self.assertIn(sid, T["why"])
        for key, langs in T["why"].items():
            self.assertEqual(set(langs), set(LANGS), key)
            for lang, text in langs.items():
                clean(self, text, lang, "why " + key)

    def test_handoff_line_for_every_target_used(self):
        sits, _ = policy.table()
        targets = {s[a]["escalation_target"] for s in sits.values() for a in ("consumer", "small_business") if a in s}
        targets.discard(None)
        for t in targets:
            self.assertIn(t, T["handoff"])
        for t, langs in T["handoff"].items():
            self.assertIn(t, kit.ref("action_vocabulary.json")["escalation_targets"])
            for lang, text in langs.items():
                clean(self, text, lang, "handoff " + t)

    def test_injection_note_is_clean(self):
        for lang, text in T["injection_note"].items():
            clean(self, text, lang, "injection_note")
            self.assertEqual(tc.find_steps(text), set())

    @unittest.skipUnless(HAS_TOPICS and HAS_JARGON, SKIP_REASON % "question_topics.json and jargon.json")
    def test_questions_trigger_their_topic(self):
        user, safety = policy.fact_topics()
        needed = set()
        for spec_topic, _ in list(user.values()) + list(safety.values()):
            needed |= set(spec_topic.values()) if isinstance(spec_topic, dict) else {spec_topic}
        self.assertTrue(needed <= set(T["questions"]), needed - set(T["questions"]))
        for topic, langs in T["questions"].items():
            for lang, text in langs.items():
                with self.subTest(topic=topic, lang=lang):
                    self.assertTrue(text.endswith("?"))
                    found = tc.topics_in(text)
                    self.assertIn(topic, found, text)
                    # a password-reuse question necessarily mentions a password (credentials_entered pattern)
                    extra = found - {topic} - ({"credentials_entered"} if topic == "password_reused" else set())
                    self.assertEqual(extra, set(), text)
                    self.assertEqual(tc.jargon_hits(text, lang), [])


class Jargon(unittest.TestCase):
    @unittest.skipUnless(HAS_JARGON, SKIP_REASON % "jargon.json")
    def test_jargon_checks_are_active(self):
        """Skipped: the jargon assertions in this file and test_step_variants.py did not run."""
        self.assertTrue(tc.load_ref("jargon.json"))


class ComposedAnswers(unittest.TestCase):
    """Every situation x audience x language, with and without an open question, passes validation."""

    def _res(self, sid, audience, questions=()):
        r = policy.row(sid, audience)
        o = {"situation": sid, "rule": "%s.when[0]" % sid, "clauses": (), "action": r["primary_action"],
             "target": r["escalation_target"], "risk": kit.RISK.index(r["risk_level"]), "interv": 0}
        return {"base": o, "final": o, "decisive": [], "chosen": [], "branches": [o],
                "questions": [{"fact": "x", "topic": t, "kind": "decisive"} for t in questions]}

    def test_all_compositions_validate(self):
        sits, _ = policy.table()
        for sid in sits:
            for audience in ("consumer", "small_business"):
                for lang in LANGS:
                    for qs in ((), ("self_initiated",)):
                        case = {"case_id": "T", "audience": audience, "language": lang}
                        ans = compose.compose(case, self._res(sid, audience, qs), injection_hit=bool(qs))
                        with self.subTest(sid=sid, audience=audience, lang=lang, q=qs):
                            self.assertEqual(validate_answer.check(case, ans, sid), [], ans["advice_text"])
                            n = len(tc.words(ans["advice_text"]))
                            self.assertGreaterEqual(n, 20, ans["advice_text"])
                            self.assertLessEqual(n, 110, ans["advice_text"])
                            first = tc.sentences(ans["advice_text"])[0]
                            self.assertIn(policy.row(sid, audience)["required_steps"][0], tc.find_steps(first))


if __name__ == "__main__":
    unittest.main()
