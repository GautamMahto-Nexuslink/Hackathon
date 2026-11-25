# Saathi: voice knowledge and action agent for the plant floor

Saathi is a real-time, voice-to-voice maintenance assistant built on the **Gemini Live API** (native audio-to-audio).
A technician standing at a machine asks a question in Hindi, Hinglish, Tamil, Tanglish or English. Saathi:

- searches English manuals, a Hindi wiki, a Tamil safety circular, past tickets and shift chats
- answers in the technician's own language, with citations
- **raises the work order, reserves the spare part or logs the fault** in the connected systems, after a spoken read-back and a "haan, kar do"

See [SUBMISSION.md](SUBMISSION.md) for the problem framing, action path, metrics and unit economics.

This repository also contains a separate **synthetic hospital dataset**: 10,000 patients with 20 years of interconnected records, for testing a medical-record chatbot. See [data/README.md](data/README.md).

## Run it

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Chrome or Edge, and headphones (recommended for clean barge-in).

```bash
cp .env.example .env          # add GEMINI_API_KEY (or the Vertex AI settings)
uv sync
uv run uvicorn server.app:app --port 8000
# open http://localhost:8000, tap the orb, and talk
```

Microphone access needs `localhost` or HTTPS. To demo on a phone, put the server behind HTTPS, for example `cloudflared tunnel --url http://localhost:8000`.

Other commands:

```bash
uv run python -m scripts.eval_retrieval   # cross-language retrieval benchmark (hit@k, MRR)
curl -X POST localhost:8000/api/reset     # reset the mock CMMS and stores to the seeded demo state
```

## What's where

| Path | What it does |
|---|---|
| [server/live.py](server/live.py) | Browser ↔ Gemini Live bridge: audio relay, barge-in, tool calls, VAD profiles, session resumption, cost metering |
| [server/tools.py](server/tools.py) | Function declarations and the **confirmation guard** (a write runs only after the user's own transcribed "yes" or a screen tap) |
| [server/knowledge.py](server/knowledge.py) | Multi-source, cross-language hybrid retrieval: Gemini multilingual embeddings + BM25 over an English pivot, fused with RRF |
| [server/systems.py](server/systems.py) | Mock enterprise systems on SQLite: CMMS (assets, work orders, fault log), stores (stock, reservations), knowledge review queue, metrics, audit log |
| [server/prompts.py](server/prompts.py) | Agent persona: language mirroring, voice style, grounding and action rules |
| [web/](web/) | Single-page client: AudioWorklet capture (16 kHz) and playback (24 kHz), noise injector, latency meter, sources, actions, live systems view, ROI tab |
| [data/knowledge/](data/knowledge/) | Demo corpus (fictional company): EN manuals and SOP, HI wiki, TA circular, Hinglish/Tanglish tickets and chats |

## Demo script (about 3 minutes)

1. Set **Environment** to *Plant floor* and move **Inject shop-floor noise** to "busy line".
2. *"Line 2 ki press pe E-21 aa raha hai, oil bahut garam hai, kya karun?"* Saathi cites the HP-200 manual, ticket MT-2291 and the wiki note that HP-200-02 runs hot.
3. While it is answering, **interrupt**: *"ruko ruko, filter stock mein hai kya?"* Playback stops instantly. The stores check shows HF-RT-10 at 0 in Chakan, with the approved alternate HF-RT-10A in bin B-14.
4. *"Theek hai, work order bana do aur ek filter reserve kar do."* Saathi reads the draft back. Reply *"haan, kar do"* and the WO and reservation numbers are spoken. The rows appear highlighted in the **Systems** tab.
5. Switch to Tanglish: *"Hosur R07 robot cell-kulla poganum, enna safety check pannanum?"* The answer comes from the **Tamil** circular.
6. Optional extension: *"Ek tip note kar lo — HP-200-02 ke cooler fan bearing ko har teen mahine grease karna padta hai."* The tip is structured, queued for review, and searchable right away.
7. Open the **ROI** tab to see p50/p95 latency, the action completion rate, cost per resolved query and the languages heard.

## Hospital records mode

Choose **Assistant → Aarogya Saathi - hospital records** in the left panel, then tap the mic. The agent answers questions about the synthetic hospital dataset ([data/README.md](data/README.md)): hospital totals, patients by ID or name, diagnoses, medicines, labs, surgeries, admissions, deaths, doctors and timings, the OT schedule, and fees and policies. It replies in the user's language.

The tools ([server/hospital.py](server/hospital.py)) are read-only queries against an indexed SQLite copy of the CSVs (`data/hospital.db`, about 230 MB, git-ignored). The server builds it automatically on first start (about 15 seconds), or you can build it yourself with `uv run python -m server.hospital --build`.

## Notes

- The default model is `gemini-3.8-live`; override it with `LIVE_MODEL`. Gemini 3.8 Live has affective dialog removed and proactive audio always on, so the config sets neither. VAD, transcription, tools, compression and resumption are all set explicitly.
- Without an API key the UI and the systems APIs still run, retrieval falls back to BM25, and the voice session shows a clear "no credentials" error.
- Tool results are sent with `scheduling=WHEN_IDLE` (Gemini 3.x Live runs function calls non-blocking), so a filler like "ek second, dekhta hoon" finishes before the answer starts. Set `TOOL_SCHEDULING=` (empty) to omit it.
- Token prices for the cost meter live in `.env`. Verify them against Google's current pricing page.
