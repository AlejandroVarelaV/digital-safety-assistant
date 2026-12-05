"""Call mode: a caller's request for a secret or money sets lure_ask (dsa/facts_keyword.call_ask), and the
call screen gets lure_ask + claimed_sender to stage and underline (tools/classify_message.py, mode "call").
The stage rule mirrors frontend/src/lib/callJudge.ts stageOf."""
import os
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tools.classify_message import run  # noqa: E402

ASK = {"one_time_code", "account_password", "bank_credentials", "id_credentials", "card_details",
       "remote_access", "money_transfer", "app_install"}


def stage(d):
    if d["risk_level"] in ("high", "critical") or d["facts"].get("lure_ask", {}).get("value") in ASK:
        return "scam"
    return "careful" if d["risk_level"] == "medium" else "listening"


CASES = [
    ("en", "This is your bank. We need your password to stop a payment.", "account_password"),
    ("fi", "Täällä pankista. Tarvitsemme salasanasi maksun pysäyttämiseksi.", "account_password"),
    ("sv", "Det här är banken. Vi behöver ditt lösenord för att stoppa en betalning.", "account_password"),
    ("en", "Please read me the code we just sent you.", "one_time_code"),
    ("en", "Give me your card number and the CVV.", "card_details"),
    ("en", "Install AnyDesk so I can fix your computer.", "remote_access"),
    ("en", "Move your money to a safe account today.", "money_transfer"),
]


class CallAsks(unittest.TestCase):
    def call(self, lang, line):
        return run({"mode": "call", "body": line, "lang": lang})

    def test_requests_are_scam(self):
        for lang, line, lure in CASES:
            with self.subTest(line=line):
                d = self.call(lang, line)
                self.assertEqual(d["facts"]["lure_ask"]["value"], lure)
                self.assertEqual(stage(d), "scam")

    def test_dentist_is_not_scam(self):
        d = self.call("en", "Hello, this is the dentist confirming your appointment tomorrow at ten.")
        self.assertIn(stage(d), ("careful", "listening"))

    def test_negated_request_sets_no_lure(self):
        for lang, line in [("en", "This is your bank. We will never ask for your password or codes."),
                           ("en", "We will never ask you to tell us your code."),
                           ("fi", "Emme koskaan pyydä sinua kertomaan salasanaa."),
                           ("sv", "Vi ber dig aldrig att säga din kod.")]:
            with self.subTest(line=line):
                d = self.call(lang, line)
                self.assertNotIn(d["facts"]["lure_ask"]["value"], ASK)
                self.assertNotEqual(stage(d), "scam")

    def test_claimed_sender_is_shown(self):
        d = self.call("en", "This is your bank. We need your password to stop a payment.")
        self.assertEqual(d["facts"]["claimed_sender"]["value"], "bank")


if __name__ == "__main__":
    unittest.main()
