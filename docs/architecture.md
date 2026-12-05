# Architecture

## Decision flow

```mermaid
flowchart TD
  A["User message, forwarded text,<br/>visible signals, consent"] --> C["Facts<br/>keyword and narrative rules (fi, en, sv)<br/>text addressed to an AI is flagged, never followed"]
  C --> H{"AI helper on, allowed,<br/>and needed? (off by default)"}
  H -- yes --> G["Model proposes facts with quotes<br/>the gate accepts or rejects them"]
  H -- no --> D
  G --> D["Situation rules and safety invariants<br/>riskier case while a decisive fact is unknown"]
  D --> E{"Would a consent-gated signal<br/>change a fact the rule tests?"}
  E -- yes --> F["Ask for consent for that signal;<br/>if granted, read it and decide again"]
  E -- no --> I
  F --> I["Compose from fixed sentences:<br/>action first, steps, question, hand-off"]
  I --> J{"Validator: unsafe claims,<br/>language, required steps"}
  J -- fail --> K["Template-only fallback"]
  J -- pass --> L["Decision and trace"]
  K --> L
```

## Code map

| Path | Role |
|---|---|
| `dsa/pipeline.py` | `assess(case) -> decision`. No model call unless one is passed in |
| `dsa/facts_keyword.py`, `dsa/facts_narrative.py` | Facts from text, including what the user says they did |
| `dsa/policy.py`, `dsa/invariants.py`, `dsa/signals.py` | Situation matching, safety invariants, consent-aware signal reads |
| `dsa/compose.py`, `dsa/validate_answer.py` | Answer text and its checks |
| `dsa/llm_helper.py`, `dsa/llm_gate.py`, `dsa/llm_client.py`, `dsa/similar_cases.py` | Optional AI helper |
| `dsa/facts_llm.py` | Older optional Gemini fact extractor, not used by the demo |
| `contracts/` | Situation table, step sentences and schemas |
| `third_party/simulation-kit/` | Third-party text checks and reference vocabularies, under their own licences |
| `tools/classify_message.py` | Demo backend |
| `tools/export_frontend_patterns.py` | Copies the keyword patterns to the UI, which underlines risky words |
| `frontend/` | Phone-style demo (TanStack Start, React) |

## Demo API

`frontend/src/routes/api/classify.ts` starts `tools/classify_message.py` and passes the request on standard input. It uses `.venv/bin/python` at the repository root if present, otherwise `python3`; set `PYTHON_BIN` to change it. Types for the response are in `frontend/src/lib/decision.ts`.

After editing the patterns in `dsa/facts_keyword.py`, run `python3 -B tools/export_frontend_patterns.py`. A test fails if the two are out of step.

## What leaves the device

This table describes the code. In the keyless browser run, the browser contacted only the local server and Google Fonts. The voice and model paths were not exercised.

| Data | Goes to | When |
|---|---|---|
| Submitted text and answers | The demo's own server | On each check |
| Demo account signals | Read on that server from a synthetic profile | Consent-gated ones only after **Yes, check** |
| Advice text on a card | ElevenLabs text-to-speech | Only on **Read aloud**, with a key set |
| Microphone audio | ElevenLabs speech-to-text | Only after **Allow**, with a key set |
| The user's own text | The configured model provider (a local one is possible) | Only with the AI helper on, allowed and triggered |

## Using the pipeline elsewhere

`pipeline.assess(case)` takes a dictionary (message, language, audience, signals, consent) and returns a decision. A service around it would supply the signals, show the consent request and the questions, and route `escalation_target` to a human. None of that integration is built.
