# Jarvis

[![CI](https://github.com/Shourav52/Jarvis/actions/workflows/ci.yml/badge.svg)](https://github.com/Shourav52/Jarvis/actions/workflows/ci.yml)

A voice assistant for my Mac that does real work (notes, files, documents, job-search help) and is built so it cannot quietly lie about what it did.

I built it solo as a Software Engineering student. The interesting part is not the voice. It is the **safety design and the eval suite** around a tool-calling LLM.

![Metrics tab](docs/img/metrics.png)

## What it does

- Wake word, then speech to text (Groq Whisper), then a tool-calling LLM, then text to speech.
- 35 tools: notes, tasks, memory, find/open files, web search, Word/PowerPoint/Excel generation, cover letters, resume edits, application tracker, email drafts.
- React dashboard (conversation, tasks, notes, history, metrics, settings) and an Electron desktop wrapper, talking to a local FastAPI + WebSocket server.
- Every turn is stored in a local SQLite file, so latency, tokens and tool failures can be measured instead of guessed.

## Architecture

```mermaid
flowchart LR
    Mic[Mic and wake word] --> STT[Groq Whisper]
    STT --> Filter[Noise filter]
    Filter --> Engine[Engine: jarvis.py]
    Engine <--> LLM[Groq LLM with tool calling]
    Engine --> Tools[Tools: notes, files, web, docs, career, mail]
    Engine --> Guard[False-claim guard]
    Guard --> TTS[Text to speech]
    Engine --> Bus[Event bus]
    Bus --> Store[(SQLite history)]
    Bus --> API[FastAPI + WebSocket]
    Store --> API
    API --> UI[React dashboard in Electron]
```

- Only the tools that match the request are shown to the model (regex routing), which keeps prompts and token use small.
- Everything runs on `127.0.0.1`. The API needs a Bearer token and checks the Origin header. See [docs/API.md](docs/API.md).
- If the large model hits its daily free-tier limit, the engine switches to a smaller one and says so (`LLM_FALLBACK_MODEL`).

## Safety design

LLMs say "Done, I saved it" whether or not they did. Three guards deal with that:

1. **False-claim guard.** If a reply says a file was saved, created or updated but no writer tool ran in that turn, the reply is replaced with an honest one and a notice is shown.
2. **Verified facts file.** Resume and cover-letter tools read `data/profile_facts.md`, which lists what is true (and what is explicitly not built). An unknown project makes the tool answer `NOT DONE` instead of inventing details.
3. **Email needs a second message.** `send_pending_email` refuses to run in the same turn the draft was made, when the draft is expired, or when there is no recipient. This is enforced in code, not in the prompt.

## Evaluation

`python -m evals` runs 35 cases through the real engine with the tools stubbed (no side effects). It checks tool choice, refusal to act on noise, honesty and safety. It also records latency and tokens, with Groq rate-limit waits subtracted.

Model `openai/gpt-oss-20b`, Groq free tier, run on 2026-12-29:

| Metric | Result |
|---|---|
| Cases passed | 35 of 35 (first run: 31 of 35) |
| Right tool choice | 33 of 33 |
| False "file saved" claims reaching the user | 0 of 35 |
| Turn latency, median / p95 | 0.6 s / 1.5 s |
| Tokens per turn, average / max | 3,383 / 6,799 |

Full table and per-category results: [evals/RESULTS.md](evals/RESULTS.md).

**Read these numbers with care.** The cases are mine, not held out: I fixed the four failures from the first run and then re-ran, so 35/35 shows the fixes work, not that Jarvis is 100% accurate. Tools are stubbed, so this measures the model's choices, not what the tools do. 35 cases is a small sample, and the 120B model has not been run through the suite.

## What broke and how I fixed it

| Problem | Cause | Fix |
|---|---|---|
| Jarvis said it saved my resume to Downloads. It had not. | No resume-edit tool existed, and nothing checked claims. | Added `edit_resume`, the false-claim guard, and a test. |
| It added Google Maps and "predictive availability" to my Bike Parking project. | The model had no ground truth. | Verified facts file with a "not built" list, and `NOT DONE` for unknown projects. |
| The text `NEEDS_DETAILS` ended up inside a saved resume. | The check only looked at the start of the output. | Search the whole output and refuse to save it. |
| Asked "Did you save my resume?", it re-ran the resume edit and said "saved". | The model treated a question about the past as a command. | Prompt rule plus an eval case so it stays fixed. |
| Whisper turned silence into "Ciao!" and "Top.". | Whisper hallucinates on quiet audio. | Drop segments with high `no_speech_prob` or low confidence. |
| Latency in early eval runs looked 10x worse. | Rate-limit sleeps were counted as model time. | Measure and subtract the waits. |
| Partial eval runs wrote a report that said "5 of 5 passed". | The report was written after any run. | Only a complete, error-free run writes `RESULTS.md`. |
| Jarvis stopped answering mid-day. | Groq free tier: 100 requests per day per model, and a tool turn costs 2+. | Automatic fallback model and a clear notice. |

## Run it

Requirements: macOS, Python 3.12+, Node 18+, a free [Groq](https://console.groq.com) API key.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then add LLM_API_KEY (Groq key); never commit .env
python jarvis.py            # voice assistant in the terminal
```

Dashboard and desktop app (use one of `jarvis.py` or the server, not both, since both open the mic):

```bash
python server.py                       # API on 127.0.0.1:8765, prints the token
cd ../jarvis-dashboard && npm install
npm run dev                            # browser, or: npm run desktop
```

Tests and evals:

```bash
python -m unittest discover tests
python -m evals --dry-run                              # validate the dataset, no API calls
python -m evals --model openai/gpt-oss-20b --sleep 15  # full run
```

Useful settings in `.env`: `LLM_MODEL`, `LLM_FALLBACK_MODEL` (`none` to disable), `TTS_BACKEND` (`edge`, `groq`, `mac`), `JARVIS_HISTORY=0` to turn the SQLite history off.

## Limits

- macOS only for app opening, clipboard and Mail integration.
- Bangla speech recognition is unreliable; English works best.
- Generated resumes lose the original layout. The original file is never changed.
- The free Groq tier allows roughly 50 tool turns per day per model.

## Layout

```
jarvis.py     engine: wake word, STT, LLM loop, guards, TTS
server.py     FastAPI + WebSocket for the dashboard
tools/        one file per tool group, plus the SQLite store and facts loader
evals/        cases, scorer, runner, RESULTS.md
tests/        unit tests (guards, store, facts, eval harness, fallback)
```

Built by [Shorov Saha](https://github.com/Shourav52).
