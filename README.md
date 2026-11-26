# Aarogya Saathi: multi-role hospital management system with voice AI

Aarogya Saathi is a hospital management and intelligence system for the fictional **Aranya Multispeciality Hospital**. It is built around a real-time, voice-to-voice AI assistant on the **Gemini Live API**, and works over a synthetic database of **10,000 patients covering 2006–2026**.

It has three roles, each with its own sign-in, menu and permissions (enforced on the server):

| Role | What they do |
|---|---|
| **Super Admin** | Everything below, plus doctors, receptionists, doctor approvals, user roles and extra permissions, all appointments (reschedule, reassign, cancel), departments, hospital settings, analytics and the audit log |
| **Doctor** | Signs in with Gmail. Personal dashboard, own appointments, own patients only (treating relationship), consultation workspace (notes, ICD-10 diagnoses, prescriptions with allergy checks, lab requests, referrals, follow-ups), availability, breaks and leave, a scoped AI assistant |
| **Receptionist** | AI voice patient registration, returning-patient identification and verification, explainable doctor and slot recommendation, bookings, arrivals, reschedules, cancellations, doctor availability board. No clinical records |

### Sign in (synthetic demo environment)

| Account | Username | Initial password |
|---|---|---|
| Super Admin | `admin` | `12345` (set `ADMIN_USERNAME` / `ADMIN_PASSWORD` in `.env` before first start to change) |
| Doctors (84 demo logins) | `doc0001@example.com` … `doc0084@example.com` | `12345`, change forced at first sign-in |
| Receptionists | created by the Super Admin in **Users & roles** | one-time temporary password, change forced at first sign-in |
| New doctors | self-register with a Gmail address on the sign-in page | their own password; locked until a Super Admin approves |

There is no e-mail service, so doctor e-mails stay **pending verification** and password resets are handled by the Super Admin (Forgot password → the admin verifies the person and issues a temporary password).

| Page | What you get |
|---|---|
| **Dashboard** | 8 KPI cards (with last-12-months vs previous-12-months comparisons where the data supports them), patient statistics, visit trends (daily, monthly or yearly), OPD/IPD/Emergency split, department visits, recent activity |
| **Patients** | All 10,000 patients with server-side search (ID, name, phone, email, city, doctor), multi-filters, sorting, paging and CSV export. Each patient profile has 13 tabs, a filterable medical timeline, and lab and blood-pressure trend charts |
| **Doctors** | Directory with filters, a profile view (workload, top diagnoses, upcoming operations, dependencies), and **add, update and remove with explicit confirmation**, safe deactivation and an audit log |
| **Analytics** | 12 sections: demographics, registrations, diseases, departments, doctors, visits, admissions, surgeries, labs, mortality, medications, finance. Global date presets and filters, click-to-drill-down, CSV and summary export, and a definition for every metric |
| **Hospital Operations** | Currently admitted patients, upcoming operation-theatre (OT) bookings, the OT weekly allocation, unavailable doctors, staffing, pending claims and outstanding balances |
| **AI Assistant** | Voice and text chat in English, Hindi, Hinglish, Marathi, Tamil, Telugu and Bengali, with language and voice selection, a stop-response button, saved history, suggested questions, inline charts, confirmation cards for doctor changes, a Sources panel (dataset, function, filters, record count, timing) and a Metrics panel |
| **AI Patient Registration** | Receptionist talks to the patient (English, Hindi, Hinglish); the assistant asks one question at a time and fills the visible form, which stays in sync both ways. Duplicate detection, masked identification and verification of returning patients, emergency escalation, doctor and slot recommendation, and a final **Confirm Registration** screen |
| **AI consultation scribe** | On the doctor's consultation page: the doctor dictates (English, Hindi, Hinglish) and the form fills in - notes, ICD-10 diagnoses, prescriptions, lab tests, referral, follow-up slot. Names are matched to the hospital catalogues (common abbreviations and brands such as URTI, T2DM, Dolo 650 understood); unclear names are offered as choices, never guessed; allergy warnings are spoken. It records only what the doctor says, never suggests a diagnosis or medicine, and nothing is saved until the doctor clicks **Confirm** (editing the form withdraws a prepared card) |
| **Appointments** | List, week calendar, today and arrivals, needs-reassignment and (admin) trends. Statuses: Pending Confirmation, Confirmed, Patient Arrived, In Consultation, Completed, Cancelled, No Show, Rescheduled |
| **Users & roles / Audit log** | Approvals, accounts, roles and permissions matrix, password resets; every sign-in, proposal, confirmation, cancellation, denial and record view |
| **Settings** | Theme, assistant defaults, hospital settings (slot length, booking window, reschedule limit…), system status |

**All data is synthetic** (see [data/README.md](data/README.md)). Nothing here is clinical advice.

## Run it

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Chrome or Edge, and headphones (for voice barge-in).

```bash
cp .env.example .env          # add GEMINI_API_KEY (or the Vertex AI settings); optionally ADMIN_USERNAME / ADMIN_PASSWORD
uv sync
uv run uvicorn server.app:app --port 8000
# open http://localhost:8000
```

On the first start, or after a schema change, the server builds `data/hospital.db`. This is an indexed SQLite copy of the CSV files: about 1 minute to build, about 520 MB, git-ignored. It then pre-computes the unfiltered analytics in the background (about 15 seconds). To build it yourself: `uv run python -m server.hospital --build`.

Verification commands:

```bash
uv run python scripts/test_portal.py          # 124 role / RBAC / scribe / registration / allocation / scheduling / confirmation checks (isolated sandbox copy of the data)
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
every write: propose (validate) ─► pending action ─► explicit Confirm click by the same signed-in user (or Super Admin)
             ─► re-validate ─► transaction ─► audit log         (session cookie ─► server-side user & role ─► permission check)
data:  data/knowledge/*.csv ─► data/hospital.db (historical records; new patients and doctor changes are also written back to the CSVs)
       data/app_state.db   (users, sessions, appointments, availability, leave, consultations, intake, notifications, pending actions, audit)
```

| Path | What it does |
|---|---|
| [server/hospital.py](server/hospital.py) | Data layer (DB build, schema versioning, indexes, read pool, serialized writes) and the chatbot tools (role-scoped) |
| [server/auth.py](server/auth.py) · [server/access.py](server/access.py) | Passwords (scrypt), sessions, lockout, roles and permissions; the patient-record access policy |
| [server/actions.py](server/actions.py) | Universal confirm-before-write workflow: pending actions, permission and owner checks, expiry, run-once, audit |
| [server/scheduling.py](server/scheduling.py) | Availability, slots, leave, appointments, triage, reason-to-department routing and explainable doctor allocation |
| [server/registration.py](server/registration.py) · [server/clinical.py](server/clinical.py) | Patient registration / identification / updates; consultation workspace |
| [server/consult_assist.py](server/consult_assist.py) | AI consultation scribe: tools, catalogue matching and the server-side draft for one appointment (voice mode `consultation`) |
| [server/users_admin.py](server/users_admin.py) · [server/store.py](server/store.py) | Accounts, approvals, settings; the operational state database |
| [server/reg_assist.py](server/reg_assist.py) · [server/portal_api.py](server/portal_api.py) | Voice registration tools and server-side form draft; REST API for the portal |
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

Portal endpoints (all require a signed-in session; permission in brackets):

| Endpoint | Purpose |
|---|---|
| `POST /api/auth/login` · `/logout` · `GET /api/auth/me` · `POST /api/auth/change-password` · `/forgot` | Sessions, password change, reset request |
| `POST /api/auth/register-doctor` · `/register-doctor/confirm` | Public doctor self-registration (preview, then confirm with a one-time claim code) |
| `GET/POST /api/users` · `PUT /api/users/{id}` · `POST /api/users/{id}/approval` · `/reset-password` · `GET/PUT /api/settings` | Accounts, approvals, roles, permissions, settings [`users.manage`, `doctors.approve`, `settings.manage`] |
| `GET /api/appointments` · `/stats` · `/overview` · `/{id}` · `POST /api/appointments` · `/{id}/reschedule` · `/{id}/status` · `/{id}/consultation` | Appointments and consultations (doctors see only their own) |
| `GET /api/availability/board` · `/{doctor}` · `/{doctor}/slots` · `PUT /api/availability/{doctor}` · `POST /{doctor}/leave` · `DELETE /leave/{id}` | Availability and leave |
| `POST /api/allocation/recommend` | Explainable department / doctor / slot recommendation (or emergency protocol) |
| `GET /api/registration/options` · `POST /api/registration/validate` · `/identify` · `/verify` · `POST /api/registration` · `PUT /api/patients/{id}` | Registration, duplicate checks, masked identification, verification, demographic updates |
| `GET /api/home/doctor` · `/api/home/reception` · `/api/consultations` · `/api/clinical/catalogues` | Role dashboards; prescriptions and lab requests; ICD-10, formulary and lab catalogues |

Every write endpoint only **proposes** a change; `POST /api/actions/{id}/confirm` executes it. Write endpoints also require the `X-Requested-With: aarogya-dashboard` header (CSRF defence together with the SameSite=Strict session cookie).

## Confirmation and security safeguards

- Every insert, update, delete, reschedule, cancellation, status change, availability change, clinical entry, account change and setting goes through the same pending-action workflow: validate → preview (old vs new values, impact, warnings) → **explicit Confirm click** → re-validate → transaction → audit.
- Only the user who prepared an action (or a Super Admin) can confirm it, and only while their role still allows the operation. Actions expire (10 minutes by default), run at most once, and fail safely if the record changed in between.
- The language models can only prepare actions. There is no confirm tool, a spoken "yes" never executes anything, and the registration and doctor assistants have no SQL tool.
- The user and role always come from the server-side session (HttpOnly, SameSite=Strict cookie; only a SHA-256 of the token is stored). Passwords are hashed with scrypt. Five failed sign-ins lock an account for 10 minutes.
- Doctors see a patient's records only with a treating relationship: primary doctor, an encounter in the hospital records, or an appointment. Receptionists see identity, contact and appointment details only. Every clinical view and every denied attempt is audited.
- Returning patients are searched with masked results (no date of birth, masked phone) and opened only after a second factor is verified. Same-name matches are never auto-selected.
- Allocation never diagnoses. The reported reason is mapped to a department (keyword rules, then the symptom lists in `diagnoses.csv`), red-flag phrases trigger the emergency protocol instead of a slot, and every recommendation states its reason. Priority: previous treating doctor for the same condition → same specialization → same department → alternative date → manual Super Admin escalation.
- Doctor leave or reduced hours never delete appointments: affected bookings are flagged for reassignment, and reception and the Super Admin are notified.
- Registration together with an appointment is all-or-nothing: if the slot is taken by the time of confirmation, nothing is saved.

## Doctor management safeguards

- A spoken or typed "yes" never executes anything. Only a **Confirm click** calls `/api/actions/{id}/confirm`, and the chatbot has no confirm tool.
- Pending actions expire after 10 minutes. Cancel discards them, and confirming twice does not run the change again.
- Before running, the server re-checks that the record hasn't changed since the change was proposed.
- Duplicate name + department combinations are rejected. Times, days, fees and experience are validated.
- A doctor referenced by any history (visits, prescriptions, labs, surgeries, schedules, primary-doctor links) can only be **deactivated**. Permanent deletion is allowed only when there are no references.
- Every change, cancellation, expiry and failure is written to the audit log (`data/app_state.db`).

## Notes and limitations

- A production deployment would still need HTTPS, a real identity provider or e-mail service (for verification and password reset), rate limiting at the proxy, backups, and healthcare data-protection controls. The demo default passwords (`12345`) must be changed.
- Appointments, consultations, availability and users live in `data/app_state.db`. Portal consultations (diagnoses, prescriptions, lab requests) are shown in the patient record and doctor views but are not merged into the historical analytics tables. New patients are written to `patient_index.csv`, so they do appear in patient analytics.
- Lab requests are recorded as requests; there is no laboratory workflow producing results. Referrals notify the receiving doctor but do not auto-book.
- Department definitions come from the dataset's policy file and are not editable in the app; doctors can be reassigned between departments.
- Reason-to-department routing is a transparent rule set, not a clinical triage system.
- Medication categories and costs per department are not in the dataset, so those metrics are not shown. Finance figures come only from `billing_records.csv` and `insurance_claims.csv`.
- Server-side "time to first text" is the first transcript of the spoken reply. The Live API does not expose a separate first-text-token time for audio responses.
- The default model is `gemini-3.8-live` (`LIVE_MODEL`). The Developer API serves Live on `v1beta` (`GEMINI_API_VERSION`).
- The earlier factory-maintenance version is preserved on the branch `archive/full-project-with-vayu-saathi`.
