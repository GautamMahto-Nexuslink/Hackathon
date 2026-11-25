# Aarogya Saathi: hospital-records voice assistant

Aarogya Saathi is a real-time, voice-to-voice assistant for hospital staff, built on the **Gemini Live API** (native audio-to-audio). Doctors, nurses, front-desk staff and administrators ask questions out loud in English, Hindi, Hinglish, Marathi, Tamil, Telugu or Bengali. The assistant answers in the same language, using a hospital database of **10,000 synthetic patients covering 2006–2026**.

What it answers:
- **Hospital-wide numbers:** patients, visits, admissions, operations and deaths, by year or by disease
- **Individual patients**, by ID or by name: history, diagnoses, medicines, lab trends, surgeries, admissions, allergies, vaccinations, cause of death
- **Vaccination statistics**, for example how many patients completed dose 1 and dose 2
- **Departments, doctors, fees and OPD timings**, and the operation-theatre schedule
- **Hospital policies:** visiting hours, charges, registration, surgery rules, insurance, emergency
- **Any other statistic**, through a read-only analytics query the assistant writes itself

Every database lookup is shown in the **Sources** panel, so each answer can be checked. The assistant is read-only. All data is synthetic; see [data/README.md](data/README.md).

## Run it

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Chrome or Edge, and headphones (recommended for clean barge-in).

```bash
cp .env.example .env          # add GEMINI_API_KEY (or the Vertex AI settings)
uv sync
uv run uvicorn server.app:app --port 8000
# open http://localhost:8000, tap the mic and ask a question
```

On first start the server builds `data/hospital.db`, an indexed SQLite copy of the CSV files (about 15 seconds, about 230 MB, git-ignored). You can also build it yourself with `uv run python -m server.hospital --build`.

Microphone access needs `localhost` or HTTPS. To use it from a phone, put the server behind HTTPS, for example `cloudflared tunnel --url http://localhost:8000`.

The dataset's large files are stored with Git LFS. After cloning, run `git lfs pull`, or regenerate an identical dataset with `uv run python scripts/generate_hospital_data.py`.

## What's where

| Path | What it does |
|---|---|
| [server/live.py](server/live.py) | Browser ↔ Gemini Live bridge: audio relay, barge-in, tool calls, VAD profiles (quiet room or noisy ward), session resumption, cost metering |
| [server/hospital.py](server/hospital.py) | Hospital tools: overview, patient search, summary and details, doctors, OT schedule, policies, vaccination stats, departments, read-only SQL analytics |
| [server/prompts.py](server/prompts.py) | Assistant behaviour: language mirroring, voice style, which tool to use for which question |
| [server/metrics.py](server/metrics.py) | Latency, lookup time, cost per answer and languages heard (shown in the Metrics tab) |
| [server/app.py](server/app.py) | FastAPI app: UI, WebSocket, `/api/health`, `/api/metrics` |
| [web/](web/) | Single-page client: AudioWorklet capture (16 kHz) and playback (24 kHz), latency meter, conversation, sources, metrics |
| [scripts/hospital/](scripts/hospital/) | Synthetic dataset generator, validator, patient-record library and chatbot test queries |
| [scripts/generate_hospital_data.py](scripts/generate_hospital_data.py) · [validate_dataset.py](scripts/validate_dataset.py) · [generate_patient_report.py](scripts/generate_patient_report.py) | Generate, validate, and print a full report for one patient |
| [data/knowledge/](data/knowledge/) | The dataset: 25 CSV/JSON files plus `metadata/` |

## Try asking

- "How many patients have visited the hospital in total? And how many died?"
- "Patient number 18 ki medical history batao." Then, while it is answering: "ruko, unki death kaise hui?"
- "Mrunal Chavan ki details chahiye." Three patients share this name, so the assistant asks which one.
- "PAT005271 ka HbA1c saal dar saal kaisa raha?"
- "How many patients took both dose 1 and dose 2 of the COVID vaccine?"
- "Hospital mein kaun kaun se departments hain?" or "Which surgeons operate on Monday?"
- "Which year had the most admissions?" or "How many women over 60 have hypertension?"
- "ICU ka ek din ka charge kitna hai?" or "What are the visiting hours?"

## Notes

- The default model is `gemini-3.8-live`; override it with `LIVE_MODEL`. The Gemini Developer API serves Live on `v1beta` (`GEMINI_API_VERSION`).
- Tool results are sent with `scheduling=WHEN_IDLE`, so the assistant finishes a filler phrase before giving the answer.
- Token prices for the cost meter are set in `.env`. Verify them against Google's current pricing page.
- The earlier factory-maintenance version (Saathi for Vayu Auto Components) is preserved on the branch `archive/full-project-with-vayu-saathi`.
