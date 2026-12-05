"""Score the pipeline with the third-party evaluation kit.

The development set, test inputs, scorer and baseline are NOT part of this repository. This script needs a local
copy of the full kit:

    python -B tools/evaluate.py --kit /path/to/kit [--out runs]

1. checks that the files in third_party/simulation-kit/ are byte-identical to the kit's;
2. answers the dev cases and test inputs with dsa.pipeline, in a separate process that sees only this repository's
   code and third_party/ files (--predict, used internally);
3. runs the kit's evaluator on our dev answers and on the kit's rules baseline;
4. runs the kit's validator on the test answers (format only: the test split has no labels);
5. diagnostics that read dev-only labels: a family-level bootstrap interval and the pass rate on the families held
   out while the keyword rules were first written (--diagnose, used internally).
"""
import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import os
import random
import subprocess
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIPPED = os.path.join(ROOT, "third_party", "simulation-kit")


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def run(*cmd):
    sys.stdout.flush()
    subprocess.run([sys.executable, "-B", *cmd], check=True)


def check_shipped(kit):
    n = 0
    for folder, _, names in os.walk(SHIPPED):
        for name in names:
            rel = os.path.relpath(os.path.join(folder, name), SHIPPED)
            if rel == "NOTICE":
                continue
            if sha(os.path.join(SHIPPED, rel)) != sha(os.path.join(kit, rel)):
                sys.exit("third_party/simulation-kit/%s differs from the kit's copy" % rel)
            n += 1
    print("third_party/simulation-kit: %d files byte-identical to the kit" % n)


def predict(cases_path, out_path):
    """Our answers, with the shipped files only (dsa/kit.py points at third_party/)."""
    sys.path.insert(0, ROOT)
    from dsa import pipeline

    cases = load_jsonl(cases_path)
    with open(out_path, "w", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps(pipeline.strip_trace(pipeline.assess(c)), ensure_ascii=False) + "\n")
    print("answered %d cases -> %s" % (len(cases), os.path.relpath(out_path, ROOT)))


def holdout_families(cases):
    """9 dev families, chosen by hash order before the keyword rules were written: 2 twin families, 2 benign
    families, every journey covered, then filled in hash order."""
    table = {}
    for c in cases:
        row = table.setdefault(c["scenario_family"], {"journey": c["journey"], "twin": False, "benign": True})
        row["twin"] |= bool(c["ground_truth"].get("twin_group"))
        row["benign"] &= bool(c["ground_truth"]["is_benign_control"])
    order = sorted(table, key=lambda f: hashlib.sha256(("dsa-holdout-v1:" + f).encode()).hexdigest())
    picked = []

    def take(pred, k):
        for f in order:
            if k > 0 and f not in picked and pred(f):
                picked.append(f)
                k -= 1

    take(lambda f: table[f]["twin"], 2)
    take(lambda f: table[f]["benign"], 2)
    for journey in sorted({r["journey"] for r in table.values()}):
        if not any(table[f]["journey"] == journey for f in picked):
            take(lambda f: table[f]["journey"] == journey, 1)
    take(lambda f: True, 9 - len(picked))
    return set(picked)


def diagnose(kit, submission, draws=2000, seed=20261107):
    """Imports the kit's scorer; never imports dsa."""
    sys.path.insert(0, kit)
    from dsakit import scoring

    cases = load_jsonl(os.path.join(kit, "data", "dev", "cases.jsonl"))
    subs = {s["case_id"]: s for s in load_jsonl(submission)}
    interv = scoring._intervention()
    rows = {c["case_id"]: scoring.score_case(c, subs.get(c["case_id"]), interv) for c in cases}
    families = defaultdict(lambda: [0, 0])
    for c in cases:
        f = families[c["scenario_family"]]
        f[0] += 1 if rows[c["case_id"]].get("passed") else 0
        f[1] += 1
    names = sorted(families)
    rnd = random.Random(seed)
    stats = []
    for _ in range(draws):
        pick = [names[rnd.randrange(len(names))] for _ in names]
        stats.append(100 * sum(families[f][0] for f in pick) / sum(families[f][1] for f in pick))
    stats.sort()

    def percentile(q):
        i = q * (len(stats) - 1)
        lo = int(i)
        return stats[lo] + (stats[min(lo + 1, len(stats) - 1)] - stats[lo]) * (i - lo)

    print("family-level bootstrap, safe-action pass 95%% CI: %.1f-%.1f (%d families, %d draws, seed %d)"
          % (percentile(0.025), percentile(0.975), len(names), draws, seed))
    held = holdout_families(cases)
    for label, group in (("held-out", True), ("other", False)):
        part = [c for c in cases if (c["scenario_family"] in held) is group]
        passed = sum(1 for c in part if rows[c["case_id"]].get("passed"))
        print("%-8s families: %d, cases %d, safe-action pass %.1f %% (%d/%d)"
              % (label, len({c["scenario_family"] for c in part}), len(part), 100 * passed / len(part), passed, len(part)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kit", help="path to a local copy of the full kit")
    ap.add_argument("--out", default=os.path.join(ROOT, "runs"))
    ap.add_argument("--predict", nargs=2, metavar=("CASES", "OUT"), help=argparse.SUPPRESS)
    ap.add_argument("--diagnose", metavar="SUBMISSION", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.predict:
        return predict(*a.predict)
    if not a.kit:
        ap.error("--kit is required")
    kit = os.path.abspath(os.path.expanduser(a.kit))
    if a.diagnose:
        return diagnose(kit, a.diagnose)
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    me = os.path.abspath(__file__)
    dev = os.path.join(kit, "data", "dev", "cases.jsonl")
    test = os.path.join(kit, "data", "test", "inputs.jsonl")
    ours_dev, ours_test, base = (os.path.join(out, n) for n in ("dev.jsonl", "test.jsonl", "baseline_dev.jsonl"))

    check_shipped(kit)
    run(me, "--predict", dev, ours_dev)
    run(me, "--predict", test, ours_test)
    print("\n===== this pipeline, dev set =====")
    run(os.path.join(kit, "eval", "evaluate.py"), "--cases", dev, "--submission", ours_dev, "--failures", "0")
    print("\n===== kit's rules baseline, dev set =====")
    run(os.path.join(kit, "baselines", "rules_baseline.py"), "--cases", dev, "--out", base)
    run(os.path.join(kit, "eval", "evaluate.py"), "--cases", dev, "--submission", base, "--failures", "0")
    print("\n===== test inputs: format check only =====")
    run(os.path.join(kit, "tools", "validate.py"), "--submission", ours_test, "--cases", test)
    print("\n===== diagnostics (read dev-only labels) =====")
    run(me, "--kit", kit, "--diagnose", ours_dev)


if __name__ == "__main__":
    main()
