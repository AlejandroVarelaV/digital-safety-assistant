"""The evaluation path (tools/evaluate.py --predict) never loads the AI helper or any other model code.

Runs on a few synthetic cases written for this test (tests/fixtures/eval_cases.jsonl); no dataset or kit needed.
The child process has a model key set and networking disabled, so a model path could not stay unnoticed.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVALUATE = os.path.join(ROOT, "tools", "evaluate.py")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "eval_cases.jsonl")
MODEL_CODE = ("dsa.llm_client", "dsa.llm_helper", "dsa.llm_gate", "dsa.similar_cases", "dsa.facts_llm")

CHILD = """
import json, runpy, socket, sys

def blocked(*args, **kwargs):
    raise RuntimeError("network access during evaluation")

socket.socket.connect = socket.create_connection = socket.getaddrinfo = blocked
script, cases, out = sys.argv[1:4]
sys.argv = [script, "--predict", cases, out]
runpy.run_path(script, run_name="__main__")
print(json.dumps(sorted(sys.modules)))
"""


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class Isolation(unittest.TestCase):
    def test_evaluation_never_loads_the_ai_helper(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "answers.jsonl")
            env = dict(os.environ, GEMINI_API_KEY="dummy-not-a-key", LLM_PROVIDER="gemini")
            run = subprocess.run([sys.executable, "-B", "-c", CHILD, EVALUATE, FIXTURE, out],
                                 capture_output=True, text=True, cwd=ROOT, env=env)
            self.assertEqual(run.returncode, 0, run.stderr)
            modules = json.loads(run.stdout.strip().splitlines()[-1])
            answers = read_jsonl(out)
        # the pipeline really ran: one answer with advice per case
        self.assertIn("dsa.pipeline", modules)
        self.assertEqual([a["case_id"] for a in answers], [c["case_id"] for c in read_jsonl(FIXTURE)])
        self.assertTrue(all(a["advice_text"] for a in answers))
        self.assertEqual([m for m in MODEL_CODE if m in modules], [])


if __name__ == "__main__":
    unittest.main()
