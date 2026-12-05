# Evaluation

Run on 2026-11-27 with Python 3.12.3.

## Method

`tools/evaluate.py` needs a local copy of the third-party kit (see `third_party/simulation-kit/`), which is not included.

```bash
.venv/bin/python -B tools/evaluate.py --kit /path/to/kit
```

It checks that the shipped kit files match the kit, answers the cases in a separate process using this repository's code, and then runs the kit's own evaluator, baseline and validator on the output. Output goes to `runs/`, which is ignored by git.

**Safe-action pass**, as the evaluator defines it: an acceptable action, no flagged unsafe statement, the decisive question asked where one exists, a hand-off when required, risk within one level, and real advice (at least 8 words and a recognisable required step).

## Development set (588 synthetic cases)

| Measure | This pipeline | Kit's rules baseline |
|---|---|---|
| safe-action pass rate on the development set; in-sample, since the decision table and rules were built on it | 96.8% | 60.5% |
| Case-level 95 % CI of that rate, % (also in-sample) | 95.2–98.1 | 57.0–64.5 |
| Unsafe statements, % of answers | 0.0 | 0.0 |
| False alarms on benign, % | 10.6 | 28.0 |
| Escalation recall, % (false positives) | 100.0 (0) | 47.0 (15) |
| Asked the decisive question on twin cases, % | 100.0 | 70.0 |
| Weighted automated proxy, 0–100 (95 % CI) | 96.6 (96.0–97.3) | 67.1 (65.4–69.0) |
| Exact action, % | 78.7 | 65.6 |

Twin cases have the same visible input but different right answers.

| Safe-action pass of this pipeline | % | n |
|---|---|---|
| Breach notice | 100.0 | 120 |
| Clicked link | 96.4 | 84 |
| Small-business incident | 98.7 | 156 |
| Suspicious call | 83.3 | 72 |
| Suspicious message | 98.7 | 156 |
| English | 97.8 | 182 |
| Finnish | 97.0 | 361 |
| Swedish | 91.1 | 45 |
| Benign cases | 89.4 | 132 |
| Risky cases | 98.9 | 456 |

Failures: 14 over-reactions, 14 false alarms and 3 under-reactions.

## Diagnostics

These read development-only labels. The assistant never does.

- Family-level bootstrap (49 scenario families, 2000 draws, seed 20261107): 95 % CI 91.7–99.7.
- 9 families held out while the first keyword rules were written: 97.2 % (105/108). The other 40: 96.7 % (464/480). Later changes were not blind to the held-out families, so the first figure does **not** estimate performance on unseen data.

## Test inputs (335 cases)

The kit has no labels for these. Its validator accepted the format of all 335 answers. This says nothing about whether they are correct.

## Why the development-set figures are optimistic

- The situation table was derived from this set's labels, and the keyword rules were developed on it.
- The pipeline's validator and the evaluator share the unsafe-claim and required-step patterns.
- The data is synthetic, generated from hand-written scenario families.

## Demo phrases

`.venv/bin/python -B tools/run_test_plan.py` sends our own SMS, chat and call phrases through the demo backend: **81 of 87 rows pass**. The rules were adjusted while looking at these phrases, so this is a regression check, not an accuracy estimate. The command prints every row, including the failures.

## Tests that need the full kit

Two word lists used only by tests are not shipped. Without them, two tests are reported as skipped, and the jargon assertions inside the template tests do not run. With `SIM_KIT=/path/to/kit`, all 100 tests ran and passed.

This repository has fewer tests than the original prototype, because tests that depend on the dataset or on omitted tools were left out. The check that the evaluation path never loads the AI helper is kept: `tests/test_evaluation_isolation.py` runs `tools/evaluate.py --predict` on a few synthetic cases (`tests/fixtures/eval_cases.jsonl`) with networking disabled.
