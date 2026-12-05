"""The frontend's danger-phrase file must match dsa/facts_keyword.py.

If this fails, re-run:  python3 tools/export_frontend_patterns.py
"""
import json
import os
import sys
import unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dsa import facts_keyword as fk  # noqa: E402

GENERATED = os.path.join(ROOT, "frontend", "src", "generated", "dangerPatterns.json")


class FrontendPatternsInSync(unittest.TestCase):
    def test_generated_file_matches_pipeline(self):
        with open(GENERATED, encoding="utf-8") as f:
            data = json.load(f)
        got = [(p["group"], p["kind"], p["pattern"], p["needs_link"]) for p in data["patterns"]]
        want = [("sender", k, p.pattern, False) for k, p in fk.SENDER]
        want += [("lure", k, p.pattern, bool(n)) for k, n, p in fk.LURE]
        want += [("threat", "threat", fk.THREAT.pattern, False), ("fee", "fee", fk.FEE.pattern, False)]
        self.assertEqual(got, want, "frontend patterns are stale: run python3 tools/export_frontend_patterns.py")
        self.assertEqual(data["link"], fk.LINK.pattern)


if __name__ == "__main__":
    unittest.main()
