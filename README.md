# Digital Safety Assistant

A prototype that tells a consumer or small business the next safe step after a suspicious message, call or account event.

Uses a third-party scam-simulation kit; see [third_party/simulation-kit/](third_party/simulation-kit/).

![A text message checked by the assistant](docs/img/sms-check.png)

## Problem

People and small businesses get suspicious calls, messages and links, or find that an account may be compromised. A warning that only says "risk" leaves them unsure what to do. A useful assistant should:

- give one clear, proportionate next step, and say why;
- admit when it does not know, and ask only what changes the answer;
- ask for consent before it reads account data;
- hand over to a human when the situation needs one, and take no irreversible action itself.

## Approach

- **Rules decide.** A table of situations ([contracts/situations.yaml](contracts/situations.yaml)) sets risk, action and hand-off. By default no language model is called.
- **Fixed sentences.** Advice in Finnish, English and Swedish is composed from [contracts/step_templates.yaml](contracts/step_templates.yaml).
- **Caution under uncertainty.** While a decisive fact is unknown, the assistant answers for the riskier case and asks about it.
- **Consent per signal.** A consent-gated account signal is read only after the user agrees, and only when the matched rule needs it.
- **Forwarded text is untrusted.** It is only pattern-matched, never followed as an instruction.
- **Optional AI helper, off by default.** A model may propose facts, each with a quote from the user's text. A gate accepts or rejects them, and the rules still decide.

## Architecture

```
message, forwarded text, account signals, consent
  → facts      dsa/facts_keyword.py, dsa/facts_narrative.py   (optional: dsa/llm_helper.py + dsa/llm_gate.py)
  → decide     dsa/policy.py, dsa/invariants.py, dsa/signals.py
  → compose    dsa/compose.py
  → validate   dsa/validate_answer.py
  → decision   dsa/pipeline.py

demo:  browser → POST /api/classify → tools/classify_message.py → dsa.pipeline
```

More detail, including what leaves the device: [docs/architecture.md](docs/architecture.md).

## Evaluation

All figures here come from runs on 2026-11-27 with Python 3.12.3 and Node 22.23.5. Details: [docs/evaluation.md](docs/evaluation.md).

### Scored on a synthetic development set

The dataset, scorer and baseline belong to the third-party kit. They are **not included**, so you cannot reproduce this table from this repository alone.

```bash
.venv/bin/python -B tools/evaluate.py --kit /path/to/kit
```

| 588 synthetic cases | This pipeline | Kit's rules baseline |
|---|---|---|
| safe-action pass rate on the development set; in-sample, since the decision table and rules were built on it | **96.8%** | 60.5% |
| Answers with a flagged unsafe statement | 0.0 % | 0.0 % |
| False alarms on benign cases | 10.6 % | 28.0 % |
| Escalation recall (false positives) | 100.0 % (0) | 47.0 % (15) |

**Read these as a fit to known data, not as real-world accuracy.** The situation table was derived from the labels of this set. Also:

- The pipeline's own validator uses the same unsafe-claim and required-step patterns as the scorer, so the unsafe-statement figure is partly true by construction.
- Cases within one scenario family are similar. Resampling whole families widens the interval to 91.7–99.7 % (49 families).
- The run also reports 97.2 % (105/108) on 9 families that were held out while the first rules were written. Later changes were not blind to them, so this is **not** a result on unseen data. No unseen-data figure is reported here.
- Swedish is the weakest language: 91.1 % on 45 cases. Suspicious calls are the weakest journey: 83.3 %.
- The checks are automated. No human safety review is reported here.

### Tests

| Check | Command | Result |
|---|---|---|
| Python tests | `.venv/bin/python -B -m unittest discover -s tests` | 100 run: 98 passed, 2 skipped |
| Python tests with the full kit | `SIM_KIT=/path/to/kit .venv/bin/python -B -m unittest discover -s tests` | 100 passed |
| Frontend tests | `cd frontend && npm test` | 51 passed |
| Demo phrases | `.venv/bin/python -B tools/run_test_plan.py` | 81 of 87 rows pass |

The demo phrases are our own, and the rules were adjusted while looking at them, so treat that last row as a regression check.

Not tested: the AI helper and the optional Gemini extractor against a real model, and the ElevenLabs voice features.

## How to run

Requirements:

- Python 3.12
- Node.js ≥ 22.12 (also set as `engines` in `frontend/package.json`)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -B -m unittest discover -s tests

cd frontend
npm ci
npm run dev          # http://localhost:8080 (listens on 127.0.0.1 only)
```

> The dev server listens on `127.0.0.1` only. `npm run dev -- --host` exposes it to your network; do not do that with API keys set unless you trust the network.

**Without API keys** these were tried in a browser: checking a typed text message, the chat with its consent step, an out-of-scope question and the scripted call (timed text, no audio).

**Optional keys, never committed:**

- Voice (microphone, live call, read aloud): copy `frontend/.env.example` to `frontend/.env` and set `ELEVENLABS_API_KEY`.
- AI helper: put `GEMINI_API_KEY` in a `.env` file at the repository root, or set `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL` and `LLM_MODEL`. Then turn it on in the demo and allow it. The example pool it can use for few-shot prompts is not included.

![The assistant asks before reading account data](docs/img/chat-consent.png)

## Limitations

- A prototype, not a live security service, and its advice is not official guidance from any company or authority.
- All data is synthetic, including the two demo accounts.
- Keyword rules miss wording they have not seen. Expect weaker results on new kinds of scam.
- The demo covers consumers. Small-business situations are handled by the pipeline, not by the demo screens.
- `confidence` is a heuristic, not a calibrated probability.

## Credits

Pipeline, contracts, decision logic and evaluation by Alejandro Varela Vázquez; original UI by Sudithi Pradhan.

Licence: [MIT](LICENSE), with the exceptions listed there. Third-party licences: [NOTICE](NOTICE).
