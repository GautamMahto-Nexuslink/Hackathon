# Aarogya Saathi: Hospital Intelligence Dashboard and voice assistant

Aarogya Saathi is a hospital management and intelligence dashboard for the fictional **Aranya Multispeciality Hospital**. It is built around a real-time, voice-to-voice AI assistant on the **Gemini Live API**, and works over a synthetic database of **10,000 patients covering 2006–2026**.

| Page | What you get |
|---|---|
| **Dashboard** | 8 KPI cards (with last-12-months vs previous-12-months comparisons where the data supports them), patient statistics, visit trends (daily, monthly or yearly), OPD/IPD/Emergency split, department visits, recent activity |
| **Patients** | All 10,000 patients with server-side search (ID, name, phone, email, city, doctor), multi-filters, sorting, paging and CSV export. Each patient profile has 13 tabs, a filterable medical timeline, and lab and blood-pressure trend charts |
| **Doctors** | Directory with filters, a profile view (workload, top diagnoses, upcoming operations, dependencies), and **add, update and remove with explicit confirmation**, safe deactivation and an audit log |
| **Analytics** | 12 sections: demographics, registrations, diseases, departments, doctors, visits, admissions, surgeries, labs, mortality, medications, finance. Global date presets and filters, click-to-drill-down, CSV and summary export, and a definition for every metric |
| **Hospital Operations** | Currently admitted patients, upcoming operation-theatre (OT) bookings, the OT weekly allocation, unavailable doctors, staffing, pending claims and outstanding balances |
| **AI Assistant** | Voice and text chat in English, Hindi, Hinglish, Marathi, Tamil, Telugu and Bengali, with language and voice selection, a stop-response button, saved history, suggested questions, inline charts, confirmation cards for doctor changes, a Sources panel (dataset, function, filters, record count, timing) and a Metrics panel |
| **Settings** | Theme, assistant defaults, admin token, system status |

**All data is synthetic** (see [data/README.md](data/README.md)). Nothing here is clinical advice.

## Run it

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Chrome or Edge, and headphones (for voice barge-in).

```bash
cp .env.example .env          # add GEMINI_API_KEY (or the Vertex AI settings); optionally ADMIN_TOKEN
uv sync
uv run uvicorn server.app:app --port 8000
# open http://localhost:8000
```

On the first start, or after a schema change, the server builds `data/hospital.db`. This is an indexed SQLite copy of the CSV files: about 1 minute to build, about 520 MB, git-ignored. It then pre-computes the unfiltered analytics in the background (about 15 seconds). To build it yourself: `uv run python -m server.hospital --build`.

Verification commands:

```bash
uv run python scripts/verify_analytics.py     # 33 dashboard/analytics figures vs direct pandas calculations on the CSVs
uv run python scripts/validate_dataset.py     # dataset integrity (keys, dates, ages, schedules, codes...)
uv run python scripts/generate_patient_report.py PAT000001 [--format json]
```

The dataset's large files are stored with Git LFS (`git lfs pull` after cloning). You can also regenerate an identical dataset with `uv run python scripts/generate_hospital_data.py`.

## Architecture

```
browser (vanilla JS modules, Chart.js stored locally - no build step)
  ├─ REST  /api/...  ─► server/api.py ─► analytics.py · doctor_admin.py · hospital.py ─► data/hospital.db (SQLite, indexed)
  └─ WS    /ws       ─► server/live.py ─► Gemini Live (native audio) ─► tool calls ─► hospital.py (same data layer)
doctor writes: pending action ─► explicit click ─► SQLite transaction ─► atomic export to data/knowledge/doctors.csv ─► audit log
```

| Path | What it does |
|---|---|
| [server/hospital.py](server/hospital.py) | Data layer (DB build, schema versioning, indexes, read pool, serialized writes) and the 14 chatbot tools |
| [server/analytics.py](server/analytics.py) | All analytics as SQL over the real records. Returns chart specs with definitions; results are cached and the cache is cleared on any change |
| [server/doctor_admin.py](server/doctor_admin.py) | Doctor validation, dependency checks, pending actions (ID, 10-minute expiry, re-validation, protection against running twice), atomic CSV export, audit log |
| [server/api.py](server/api.py) | REST endpoints (below) |
| [server/live.py](server/live.py) | Browser ↔ Gemini Live bridge: audio, barge-in, stop-response, language preference, per-turn timing, tool calls, session resumption, cost metering |
| [server/prompts.py](server/prompts.py) | Assistant behaviour: language mirroring, tool routing, doctor-management rules |
| [server/metrics.py](server/metrics.py) · [server/cache.py](server/cache.py) | Latency and cost metrics; aggregate cache |
| [web/](web/) | `index.html` shell, `css/app.css` design system, `js/main.js` router, `js/pages/*` (7 pages), `js/charts.js`, `js/ui.js`, `worklets.js` (16 kHz capture, 24 kHz playback) |
| [scripts/](scripts/) | Dataset generator, validator, patient report, analytics verification |

### REST API

| Endpoint | Purpose |
|---|---|
| `GET /api/health` · `/api/meta` · `/api/search?q=` · `/api/notifications` | Status, filter options, global search, notifications |
| `GET /api/dashboard/overview` | Dashboard cards, charts, recent activity |
| `GET /api/patients` (`search`, `gender`, `min_age`, `max_age`, `blood_group`, `status`, `city`, `state`, `reg_from`, `reg_to`, `doctor`, `department`, `diagnosis`, `page`, `page_size`, `sort`, `order`) · `/api/patients/export` | Paginated patient list; CSV export (no contact fields) |
| `GET /api/patients/{id}` · `/timeline` · `/records/{section}` · `/trend?parameter=` | Profile, timeline, the 13 record tabs, lab/BP trends |
| `GET /api/doctors` · `/api/doctors/options` · `/api/doctors/{id}` | Directory, form options, profile, workload and dependencies |
| `POST /api/doctors` · `PUT /api/doctors/{id}` · `DELETE /api/doctors/{id}?mode=auto\|deactivate\|delete` | **Propose** add, update or remove. Returns a pending action and changes nothing |
| `POST /api/actions/{id}/confirm` · `/cancel` · `GET /api/actions/pending` · `/api/audit` | Explicit confirmation or cancellation; pending list; audit log |
| `GET /api/analytics/{section}` · `/api/analytics/drill?kind=&key=` · `/api/analytics/range` | Analytics sections, drill-down, data ranges |
| `GET /api/operations` · `/api/metrics` | Operations overview; voice metrics |

Write endpoints require the `X-Requested-With: aarogya-dashboard` header. They also require `X-Admin-Token` if `ADMIN_TOKEN` is set.

## Doctor management safeguards

- A spoken or typed "yes" never executes anything. Only a **Confirm click** calls `/api/actions/{id}/confirm`, and the chatbot has no confirm tool.
- Pending actions expire after 10 minutes. Cancel discards them, and confirming twice does not run the change again.
- Before running, the server re-checks that the record hasn't changed since the change was proposed.
- Duplicate name + department combinations are rejected. Times, days, fees and experience are validated.
- A doctor referenced by any history (visits, prescriptions, labs, surgeries, schedules, primary-doctor links) can only be **deactivated**. Permanent deletion is allowed only when there are no references.
- Every change, cancellation, expiry and failure is written to the audit log (`data/app_state.db`).

## Notes and limitations

- Deployed for real, this would need authentication, role-based access control and healthcare data-protection controls. The optional admin token is only a basic guard.
- Medication categories and costs per department are not in the dataset, so those metrics are not shown. Finance figures come only from `billing_records.csv` and `insurance_claims.csv`.
- Server-side "time to first text" is the first transcript of the spoken reply. The Live API does not expose a separate first-text-token time for audio responses.
- The default model is `gemini-3.8-live` (`LIVE_MODEL`). The Developer API serves Live on `v1beta` (`GEMINI_API_VERSION`).
- The earlier factory-maintenance version is preserved on the branch `archive/full-project-with-vayu-saathi`.
