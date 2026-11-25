# Saathi: speak the problem, get the fix, raise the work order without touching a screen

**Track:** Build with Google Gemini: Voice & Conversational AI Challenge
**Sector:** Manufacturing (auto components, discrete manufacturing). The same pattern carries over to field services, utilities and logistics.
**Built on:** Gemini Live API (native audio-to-audio, `gemini-3.8-live`), Gemini multilingual embeddings, FastAPI, and mock CMMS and inventory systems.

---

## 1. Target user and setting

| | |
|---|---|
| **Who** | Maintenance technicians, machine operators and shift supervisors at multi-plant Indian manufacturers. In the demo: a fictional auto-component maker with plants at Chakan (Pune) and Hosur (Tamil Nadu). |
| **Where** | Standing at a hydraulic press, CNC machine, compressor or welding robot cell. The shop floor runs at 80–95 dB, with gloves and oily hands and no desk. Phones or rugged handhelds with a Bluetooth headset are common. |
| **How they talk** | Hinglish in Pune, Tanglish in Hosur, Marathi or Hindi with supervisors. Alarm codes and part numbers stay in English (*"E-21 aa raha hai"*, *"HF-RT-10 stock mein hai?"*). |
| **What they currently do** | Walk to the maintenance office or call a senior colleague. Flip through an English PDF manual, scroll a WhatsApp group for "who fixed this last time", walk or phone the stores, and finally type a work order into the CMMS terminal at the end of the shift, often with no fault code and no root cause. |

## 2. Operational friction

When a machine alarms, the **time to the right information plus the time to the follow-up action** is pure downtime. Three issues compound it:

1. **Knowledge is fragmented and English-first.** The manual says *what* to do. Past tickets and shift chats say *what actually worked on this machine* (for example, "HP-200-02 sits next to the furnace, so its filter chokes at about 1,400 hours, not 2,000"). That tribal knowledge lives in Hinglish and Tanglish chats and never reaches the manual.
2. **Answer and action happen in different systems.** Even after finding the fix, the technician still has to check stock, find the approved alternate, reserve the part and raise a work order, which means four screens and several phone calls.
3. **Typing is not an option on the line,** so records are thin. Work orders get created late, without fault codes or root cause, which weakens reliability analytics (MTBF, repeat-failure analysis).

## 3. What we built

A hands-free voice agent the technician just talks to. In one continuous conversation it:

1. **Understands** code-switched speech in a noisy setting (Gemini Live native audio, with a VAD profile tuned for the plant floor).
2. **Retrieves across languages and sources:** English manuals and SOPs, a Hindi wiki, a Tamil safety circular, Hinglish/Tanglish tickets and shift chats, plus live CMMS asset status and store inventory.
3. **Synthesises** a short spoken answer in the user's own language and mix, naming its sources ("HP-200 manual ke hisaab se… aur ticket MT-2291 mein bhi yahi hua tha"), and adds the relevant safety rule (LOTO).
4. **Acts:** drafts a work order with a parts reservation, a fault-log entry or a stores reservation. It reads the draft back in the user's language, executes only after a spoken *"haan, kar do"*, and speaks the reference number.
5. **Captures knowledge (bonus):** *"ek tip note kar lo…"* becomes a structured, bilingual field note in a reviewer queue that is searchable immediately.

## 4. Action execution path

```mermaid
flowchart LR
  A["Technician speaks<br/>(Hinglish, in noise)"] -->|16 kHz PCM over WebSocket| B["Gemini Live API<br/>native audio, VAD, barge-in"]
  B -->|"function call:<br/>search_knowledge(query, query_en, asset)"| C["Hybrid retriever<br/>multilingual embeddings + BM25 on EN pivot, RRF, asset boost"]
  C --> K[("Manuals EN · Wiki HI · Circular TA<br/>Tickets · Shift chats · Field notes")]
  B -->|"get_asset_status / check_inventory"| D[("CMMS + Stores")]
  B -->|"draft_work_order(...)"| E["Draft + read-back<br/>(nothing written)"]
  E -->|"agent reads back in user's language"| A
  A -->|"'haan, kar do' / tap Confirm"| G{"Confirmation guard<br/>checks the USER transcript"}
  G -->|"affirmed"| D
  G -->|"not affirmed"| B
  B -->|"24 kHz audio answer + WO number"| A
```

A concrete trace from the demo:

| Step | What happens | System touched |
|---|---|---|
| "Line 2 ki press pe E-21 aa raha hai, oil garam hai" | Asset resolved to `HP-200-02`. The model writes the English pivot `HP-200 E-21 hydraulic oil temperature high`. | — |
| `search_knowledge` | Returns the manual §4 (E-21 causes), ticket MT-2291 (choked filter, fixed with HF-RT-10A) and the wiki note that HP-200-02 runs hot | Knowledge index |
| *(interrupt)* "ruko, filter stock mein hai kya?" | Playback is flushed instantly and `check_inventory` runs: HF-RT-10 = 0 at Chakan, 6 at Hosur; approved alternate HF-RT-10A = 2 in bin B-14 | Stores |
| "work order bana do, ek filter reserve kar do" | `draft_work_order` (P2, E-21, reserve 1 × HF-RT-10A, citations attached), then a spoken read-back | — |
| "haan, kar do" | The guard verifies the user's own transcribed yes; `WO-26-12xx` and `RS-26-05xx` are created and the numbers spoken back | CMMS + Stores |

## 5. How each key capability is met

| Capability | Implementation |
|---|---|
| **Native real-time voice** | Gemini Live API audio-to-audio over a server-side WebSocket bridge. AudioWorklets handle 16 kHz capture and 24 kHz playback with a 60 ms jitter buffer. The `interrupted` event flushes playback in under one audio frame. Tool calls run asynchronously so the session keeps listening. |
| **Visible latency** | The client measures from the end of the user's speech (energy VAD against an adaptive noise floor) to the first audio of the agent's next turn. It shows the last value, p50 and p95, plus a sparkline, and records each value server-side. Tool and retrieval latency is shown per call. |
| **Vernacular and code-switching** | The model mirrors the user's language and mix while keeping codes and part numbers verbatim. A per-turn language tag (HI / TA / Hinglish / Tanglish / EN) is shown and counted. |
| **Cross-language retrieval** | (1) Multilingual Gemini embeddings over the original text. (2) An English pivot: the model sends `query_en` with every search, and non-English sources carry an English gloss created at ingestion. (3) Reciprocal-rank fusion. A Hinglish question retrieves a Tamil circular; a Hindi question retrieves an English manual. |
| **Multi-source knowledge** | 7 documents, 6 tickets and 4 chat threads (32 chunks) across 6 source types and 5 language styles, plus live CMMS and stores data and newly captured field notes. |
| **Synthesis** | Tool results carry source type, language, title and an English gloss. The system prompt requires combining "what the manual says" with "what worked here", answering only from results, and saying so when nothing matches. |
| **Grounded action execution** | Real writes to SQLite-backed CMMS and stores (work orders, fault log, part reservations) through the same adapter interface a SAP PM, Maximo or ServiceNow connector would use. Every write carries the citations and spoken language and is audit-logged. |
| **Trust and safety** | Two-phase writes (draft, read-back, confirm). **Server-side confirmation guard:** `confirm_action` executes only if the *user's own transcript* after the read-back contains an affirmation (EN/HI/TA/Hinglish/Tanglish lexicon, negation-aware), or the user taps Confirm. The model cannot confirm on its own. Safety reminders (LOTO, robot T1 mode) are injected from the sources. |
| **Acoustic and field resilience** | Plant-floor VAD profile (low start-of-speech sensitivity, so machine thumps don't cause false barge-ins), browser noise suppression and echo cancellation, and a **built-in shop-floor noise injector** (brown noise, 50/100 Hz hum, press thumps) to test robustness reproducibly. Context-window compression supports shift-length sessions, and **session resumption** reconnects transparently after network drops or GoAway while buffering mic audio. |
| **Bonus: knowledge capture** | `capture_knowledge` turns a spoken tip into a structured English note plus the original words, queues it for review, and indexes it immediately. |

## 6. Measured results (prototype)

| Metric | Result | How measured |
|---|---|---|
| Cross-language retrieval, hit@3 | **1.00** (16/16) with the English pivot; 0.94 without | `scripts/eval_retrieval.py`: 16 questions in HI, TA, Hinglish, Tanglish and EN against sources in other languages. Lexical-only mode; dense embeddings are added when a key is set. |
| Cross-language retrieval, hit@1 / MRR | **0.81 / 0.91** with the pivot; 0.69 / 0.83 without | same |
| Retrieval latency | ~1 ms lexical; one embedding call (~100–300 ms) in hybrid mode | in-app tool latency |
| Voice response latency (end of speech to first audio) | *shown live in the UI and ROI tab; fill in p50/p95 from the demo run* | client VAD timestamp to first agent audio, server-recorded |
| Action completion rate | *live in the ROI tab* | executed ÷ proposed drafts |
| Cost per resolved query | *live in the ROI tab*, from real `usage_metadata` token counts | audio and text tokens × configured price |
| Unconfirmed writes executed | **0** by design | guard unit test: confirm with no spoken yes is blocked; "haan kar do", "சரி", "हाँ" pass; "nahi ruko" is blocked |

The benchmark is small and built on a synthetic corpus written for the demo. It shows the mechanism works across languages; it does not establish production accuracy. A pilot would re-run it on real plant documents.

## 7. Commercial viability and unit economics

### Cost per resolved query (Gemini 3.8 Live, paid tier)

Prices used: audio in $3.00, audio out $12.00, text in $0.75 and text out $4.50 per 1M tokens, at about 25 audio tokens per second. These must be re-verified on Google's pricing page. A typical resolved interaction runs about 90 seconds over 4 turns: ~30 s of user speech, ~45 s of agent speech, 1–2 retrievals and one action. The Live API re-bills the context on each turn, so the estimate is:

| Component | Tokens (approx.) | Cost |
|---|---|---|
| Text context (system prompt, tool schemas, tool results) re-read over 4 turns plus tool round-trips | ~25,000 | $0.019 |
| Audio input in context, cumulative | ~5,000 | $0.015 |
| Audio output | ~1,100 | $0.014 |
| **Total** | | **≈ $0.05, about ₹4–5 per resolved query** |

The ROI tab meters the actual figure from `usage_metadata`. Cost levers already in place or planned:
- one short session per task, so context does not grow across tasks
- compact tool results (top 5 snippets capped at 900 characters)
- context-window compression
- for lookups that don't need voice nuance, a cheaper cascaded STT → Flash → TTS path

### Value per resolved query (assumptions to validate in a pilot)

| Driver | Assumption | Value |
|---|---|---|
| Technician time to information and action | 20 min → 5 min saved per incident, at a loaded cost of ₹300/hr | ~₹75 |
| Downtime avoided on line-stopping faults | 15 min MTTR reduction on ~1 in 5 queries; the demo assets carry ₹18k–65k/hr downtime cost | ~₹2,000 amortised |
| Better records | Voice-created WOs always carry the asset, fault code, diagnosis and citations | Better MTBF and repeat-failure analytics (not monetised here) |

### Per plant, per month (150 users × 4 queries/day × 26 days = 15,600 queries)

| | ₹ / month |
|---|---|
| Gemini Live and embeddings (₹5 × 15,600) | ~78,000 |
| Hosting (Cloud Run with WebSockets, DB, vector index), monitoring | ~20,000 |
| **Cost to serve** | **~98,000 (about ₹650 per user)** |
| **Price:** ₹1,800 per user per month SaaS, plus a one-time connector setup per plant | 2,70,000 |
| **Gross margin** | **~64%** |
| **Customer value**, labour time only (15,600 × ₹75) | ~11,70,000, more than 4× the subscription before counting downtime |

The model scales roughly linearly with plants and users. The main cost driver is minutes of model audio, which the levers above can push down. Per-plant onboarding is mostly document ingestion and one CMMS connector, and the adapter interface in `systems.py` is the seam where that connector plugs in.

### Path to production

- **Connectors:** SAP PM or IBM Maximo for work orders and notifications; SAP MM for stores; SharePoint, Confluence or Drive for documents; WhatsApp Business export or Teams for shift chats.
- **Platform:** Vertex AI Live API (enterprise data controls, regional placement where available), Cloud Run with session affinity, and Vertex AI Vector Search or AlloyDB with pgvector.
- **Governance:** SSO identity on every action; role-based limits (technicians draft, supervisors approve P1 and safety-critical work); the audit log is already in place; a reviewer workflow promotes captured notes into the official knowledge base.
- **Pilot KPIs:** MTTR, time-to-first-action, first-time-fix rate, WO completeness, usage by language, and cost per resolved query.

## 8. Demo checklist (mapping to the expected output)

- [x] Live voice interaction with natural turn-taking and **at least one interruption** (demo step 3)
- [x] **Hinglish and Tanglish** speech, with background noise from the injector or a real noise track (steps 2 and 5)
- [x] Grounded response with the **understood intent, the English pivot query and cited sources** shown in the Sources panel
- [x] **Real backend actions**: work order, part reservation and fault log written to the mock CMMS and stores, visible in the Systems tab
- [x] **Visible latency**: per turn, p50 and p95 for voice, plus per-tool latency
- [x] Bonus: spoken knowledge captured into the knowledge base

*All company names, people, part numbers and documents in the demo corpus are fictional.*
