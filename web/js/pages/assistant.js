// AI Assistant: Gemini Live voice + text chat over the hospital database, with sources, metrics and confirm-gated doctor actions.
import { api } from "../api.js";
import { chartCard, lineChart } from "../charts.js";
import { icon } from "../icons.js";
import { $, $$, actionCard, esc, h, num, role, toast } from "../ui.js";

const LANG_BADGE = { hi: "हिन्दी", ta: "தமிழ்", hinglish: "Hinglish", tanglish: "Tanglish", en: "English", mr: "मराठी" };
const TOOL_LABEL = {
  hospital_overview: "Hospital statistics", find_patients: "Patient search", patient_summary: "Patient summary", patient_details: "Patient records",
  doctor_lookup: "Doctor directory", operation_schedule: "OT schedule", hospital_policy: "Hospital policy", vaccination_stats: "Vaccination statistics",
  department_info: "Departments", run_sql: "Analytics query (SQL)", hospital_analytics: "Analytics", propose_add_doctor: "Prepare doctor addition",
  propose_update_doctor: "Prepare doctor update", propose_remove_doctor: "Prepare doctor removal",
};
const SECTION_TABLE = { visits: "medical_history", diagnoses: "medical_history", medications: "medications", labs: "lab_reports", surgeries: "surgeries", admissions: "admissions",
  allergies: "patient_allergies", family_history: "family_history", family_members: "patient_relationships", vaccinations: "vaccination_records", imaging: "imaging_reports",
  procedures: "patient_procedures", referrals: "referrals", insurance_claims: "insurance_claims", death: "mortality_records" };
const ANALYTICS_TABLES = { demographics: "patient_index", registrations: "patient_index, medical_history", diseases: "medical_history, diagnoses", departments: "medical_history, admissions, surgeries",
  doctors: "doctors, medical_history, admissions, surgeries, medications", visits: "medical_history", admissions: "admissions", surgeries: "surgeries, operation_schedule", labs: "lab_reports",
  mortality: "mortality_records", medications: "medications", finance: "billing_records, insurance_claims" };
const SUGGESTIONS = ["How many patients visited the hospital in 2025?", "Find patient PAT000001", "Patient number 18 ki medical history batao", "Compare PAT005271's HbA1c levels",
  "Show all cardiologists", "Which doctors are available on Monday?", "What are the most common diseases?", "Show the monthly patient registration trend for 2025",
  "Which department received the most patients?", "How many insurance claims were rejected?", "Which operations are scheduled next week?",
  "Add a new cardiologist named Dr. Rahul Sharma", "Kitne logon ko diabetes hai?"];

const DOCTOR_SUGGESTIONS = ["Who are my patients today?", "Show my appointments for tomorrow", "Summarise the medical history of my patient PAT000013",
  "Latest HbA1c results of PAT000013", "Which doctors are available on Monday in Cardiology?", "What is the hospital's cancellation policy?"];
const S = {
  ws: null, connected: false, micOn: false, capCtx: null, playCtx: null, cap: null, player: null, stream: null, sessionId: "",
  noiseFloor: 0.01, voicedFrames: 0, lastVoice: 0, awaiting: false, agentLevel: 0, speaking: false,
  lat: [], turns: [], partial: { user: null, agent: null }, toolRows: {}, history: [], root: null,
};
const pref = (k, d) => { try { return localStorage.getItem(k) || d; } catch { return d; } };

export function render(root) {
  S.root = root;
  root.innerHTML = `<div class="page-head"><div><h1>AI Assistant</h1><div class="sub">Ask by voice or text in English, Hindi, Hinglish, Marathi, Tamil, Telugu or Bengali. Answers come only from the hospital database${role() === "doctor" ? " - limited to your own patients and schedule" : ""}.</div></div></div>
  <div class="assistant">
    <div class="card chat">
      <div class="chat-toolbar">
        <span class="pill muted-pill" id="aStatus">offline</span><span class="mono muted" id="aModel"></span>
        <label class="field" style="flex-direction:row;align-items:center;gap:6px">Language<select class="input" id="aLang" style="height:30px">${["Auto", "English", "Hindi", "Hinglish", "Marathi", "Tamil", "Telugu", "Bengali", "Kannada", "Gujarati"].map((l) => `<option ${l === pref("as.lang", "Auto") ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="field" style="flex-direction:row;align-items:center;gap:6px">Voice<select class="input" id="aVoice" style="height:30px">${["Kore", "Puck", "Aoede", "Charon", "Leda"].map((l) => `<option ${l === pref("as.voice", "Kore") ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="field" style="flex-direction:row;align-items:center;gap:6px">Environment<select class="input" id="aProfile" style="height:30px"><option value="quiet">Quiet room</option><option value="noisy" ${pref("as.profile", "quiet") === "noisy" ? "selected" : ""}>Noisy area</option></select></label>
        <span class="grow"></span>
        <button class="btn sm hidden" id="aStop" title="Stop the current spoken answer">${icon("stop", 13)} Stop response</button>
        <button class="btn sm" id="aEnd" title="End the voice session">End session</button>
        <button class="btn sm ghost" id="aClear" title="Clear conversation">${icon("trashcan", 14)} Clear</button>
      </div>
      <div class="chat-log" id="aLog" aria-live="polite"></div>
      <div class="suggest" id="aSuggest">${(role() === "doctor" ? DOCTOR_SUGGESTIONS : SUGGESTIONS).map((s) => `<button>${esc(s)}</button>`).join("")}</div>
      <div class="chat-input">
        <button class="mic" id="aMic" aria-label="Start voice input" title="Voice: tap to talk hands-free">${icon("mic", 20)}</button>
        <div style="width:90px" title="Microphone level"><div class="meter"><i id="aMicLvl"></i></div><div class="tiny muted" id="aMicLbl">mic off</div></div>
        <input id="aText" placeholder="Type a question, or tap the mic and speak…" autocomplete="off" aria-label="Message" />
        <button class="btn primary" id="aSend">${icon("send", 14)} Send</button>
      </div>
    </div>
    <div class="card side-panel">
      <div class="tabs" style="padding:0 8px"><button class="tab on" data-p="sources">Sources</button><button class="tab" data-p="metrics">Metrics</button><button class="tab" data-p="pending">Pending actions</button></div>
      <div class="pane" id="p-sources"><div class="empty">Every database lookup the assistant makes is listed here with its dataset, filters, record count and timing.</div></div>
      <div class="pane hidden" id="p-metrics"></div>
      <div class="pane hidden" id="p-pending"></div>
    </div>
  </div>`;
  $$(".side-panel .tab", root).forEach((b) => (b.onclick = () => showPane(b.dataset.p)));
  $("#aMic", root).onclick = () => (S.micOn ? stopMic() : startMic());
  $("#aSend", root).onclick = sendText;
  $("#aText", root).addEventListener("keydown", (e) => { if (e.key === "Enter") sendText(); });
  $$("#aSuggest button", root).forEach((b) => (b.onclick = () => { $("#aText", root).value = b.textContent; sendText(); }));
  $("#aClear", root).onclick = () => { S.history = []; saveHistory(); $("#aLog", root).innerHTML = ""; welcome(); };
  $("#aEnd", root).onclick = () => endSession();
  $("#aStop", root).onclick = stopResponse;
  $("#aLang", root).onchange = (e) => { try { localStorage.setItem("as.lang", e.target.value); } catch {} if (S.connected) S.ws.send(JSON.stringify({ type: "set_language", language: e.target.value })); sys(`Reply language: ${e.target.value}`); };
  $("#aVoice", root).onchange = (e) => { try { localStorage.setItem("as.voice", e.target.value); } catch {} if (S.connected) sys("Voice change applies to the next session (End session, then talk again)."); };
  $("#aProfile", root).onchange = (e) => { try { localStorage.setItem("as.profile", e.target.value); } catch {} };
  loadHistory();
  renderMetrics();
  fetch("/api/health").then((r) => r.json()).then((hh) => { $("#aModel", root).textContent = hh.model; if (!hh.credentials) setStatus("bad", "no API key"); });
  window.addEventListener("beforeunload", () => endSession());
}

function showPane(p) {
  $$(".side-panel .tab", S.root).forEach((t) => t.classList.toggle("on", t.dataset.p === p));
  ["sources", "metrics", "pending"].forEach((x) => $("#p-" + x, S.root).classList.toggle("hidden", x !== p));
  if (p === "metrics") renderMetrics();
  if (p === "pending") renderPending();
}

// ---------------------------------------------------------------- session
async function connect() {
  if (S.connected && S.ws?.readyState === 1) return;
  if (!S.playCtx) {
    S.playCtx = new AudioContext({ sampleRate: 24000 });
    await S.playCtx.audioWorklet.addModule("/static/worklets.js");
    S.player = new AudioWorkletNode(S.playCtx, "player");
    S.player.connect(S.playCtx.destination);
    S.player.port.onmessage = (e) => { S.agentLevel = e.data.level; const sp = e.data.queuedMs > 0 || e.data.level > 0.005; if (sp !== S.speaking) { S.speaking = sp; $("#aStop", S.root).classList.toggle("hidden", !sp); } };
  }
  await new Promise((resolve, reject) => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    S.ws = new WebSocket(`${proto}://${location.host}/ws`);
    S.ws.binaryType = "arraybuffer";
    S.ws.onopen = () => {
      S.ws.send(JSON.stringify({ mode: "assistant", profile: $("#aProfile", S.root).value, voice: $("#aVoice", S.root).value, language: $("#aLang", S.root).value }));
      S.connected = true; resolve();
    };
    S.ws.onerror = () => reject(new Error("Could not connect to the voice server"));
    S.ws.onmessage = onMessage;
    S.ws.onclose = () => { S.connected = false; stopMic(); setStatus("muted-pill", "offline"); };
  });
}

function endSession() {
  stopMic();
  try { if (S.ws?.readyState === 1) { S.ws.send(JSON.stringify({ type: "stop" })); S.ws.close(); } } catch {}
  S.connected = false;
  S.player?.port.postMessage("clear");
}

async function startMic() {
  try {
    await connect();
    S.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
  } catch (e) { toast(e.message || "Microphone blocked", "bad"); return; }
  S.capCtx = new AudioContext();
  await S.capCtx.audioWorklet.addModule("/static/worklets.js");
  S.cap = new AudioWorkletNode(S.capCtx, "capture");
  S.capCtx.createMediaStreamSource(S.stream).connect(S.cap);
  S.cap.connect(S.capCtx.destination);
  S.cap.port.onmessage = onMicChunk;
  S.micOn = true;
  $("#aMic", S.root).classList.add("on"); $("#aMicLbl", S.root).textContent = "listening…";
}

function stopMic() {
  S.micOn = false;
  S.stream?.getTracks().forEach((t) => t.stop());
  try { S.capCtx?.close(); } catch {}
  S.capCtx = null; S.stream = null;
  if (S.root) { $("#aMic", S.root).classList.remove("on"); $("#aMicLbl", S.root).textContent = "mic off"; $("#aMicLvl", S.root).style.width = "0"; }
}

async function sendText() {
  const input = $("#aText", S.root);
  const t = input.value.trim();
  if (!t) return;
  input.value = "";
  try { await connect(); } catch (e) { toast(e.message, "bad"); return; }
  S.ws.send(JSON.stringify({ type: "text", text: t }));
  S.lastVoice = performance.now(); S.awaiting = true;
}

function stopResponse() {
  S.player?.port.postMessage("clear");
  if (S.ws?.readyState === 1) S.ws.send(JSON.stringify({ type: "stop_response" }));
}

function onMicChunk(e) {
  const { pcm, rms } = e.data;
  if (S.ws?.readyState === 1) S.ws.send(pcm);
  $("#aMicLvl", S.root).style.width = Math.min(100, rms * 600) + "%";
  const thr = Math.max(0.018, S.noiseFloor * 2.8) * (S.agentLevel > 0.01 ? 1.6 : 1);
  if (rms > thr) { S.voicedFrames++; S.lastVoice = performance.now(); if (S.voicedFrames >= 4) S.awaiting = true; }
  else { S.voicedFrames = 0; S.noiseFloor = S.noiseFloor * 0.97 + rms * 0.03; }
}

function measureLatency() {
  if (!S.awaiting) return;
  S.awaiting = false;
  const ms = Math.round(performance.now() - S.lastVoice);
  if (ms < 0 || ms > 30000) return;
  S.lat.push(ms);
  S.ws?.send(JSON.stringify({ type: "latency", ms }));
  renderMetrics();
}

// ---------------------------------------------------------------- server messages
function onMessage(ev) {
  if (ev.data instanceof ArrayBuffer) { S.player?.port.postMessage(ev.data, [ev.data]); return; }
  const m = JSON.parse(ev.data);
  switch (m.type) {
    case "hello": S.sessionId = m.session_id; break;
    case "status": setStatus(m.state === "live" ? "ok" : m.state === "error" ? "bad" : "warn", m.state === "live" ? (m.resumed ? "live · resumed" : "live") : m.state); break;
    case "error": setStatus("bad", "error"); sys(m.message, "bad"); break;
    case "agent_audio_start": measureLatency(); break;
    case "transcript": transcript(m); break;
    case "interrupted": S.player?.port.postMessage("clear"); break;
    case "response_stopped": sys("Response stopped"); break;
    case "tool_call": toolCall(m); break;
    case "tool_result": toolResult(m); break;
    case "tool_cancelled": sys("Lookup cancelled (interrupted)"); break;
    case "turn_timing": S.turns.push(m); renderMetrics(); break;
    case "usage": S.usage = m; break;
  }
}

function setStatus(cls, text) { const p = $("#aStatus", S.root); p.className = "pill " + cls; p.textContent = text; }
function scroll() { const l = $("#aLog", S.root); l.scrollTop = l.scrollHeight; }
function sys(text, cls = "") { const r = h(`<div class="sysrow ${cls}">${esc(text)}</div>`); $("#aLog", S.root).append(r); scroll(); return r; }

function bubble(role, text, meta = "") {
  const b = h(`<div class="msg ${role}"><div class="meta">${meta}</div><div class="body"></div></div>`);
  $(".body", b).textContent = text;
  $("#aLog", S.root).append(b);
  scroll();
  return b;
}

function transcript(m) {
  $("#aSuggest", S.root).classList.add("hidden");
  const role = m.role;
  let b = S.partial[role];
  const meta = role === "user" ? `You${m.typed ? " (typed)" : " (voice)"}${m.lang ? ` · ${LANG_BADGE[m.lang] || m.lang}` : ""}` : "Aarogya Saathi";
  if (!b) { b = bubble(role, m.text, meta); b.classList.add("partial"); S.partial[role] = b; }
  $(".meta", b).textContent = meta;
  $(".body", b).textContent = m.text;
  if (m.final) {
    b.classList.remove("partial");
    if (m.interrupted) { b.classList.add("cut"); $(".meta", b).textContent += " · interrupted"; }
    S.partial[role] = null;
    S.history.push({ role, text: m.text, meta, ts: Date.now() });
    saveHistory();
  }
  scroll();
}

function argSummary(a) {
  return [a.patient_id, a.section, a.filter, a.name, a.doctor, a.doctor_name, a.department, a.day, a.year, a.condition, a.topic, a.status, a.date_from, a.vaccine, a.query]
    .filter(Boolean).join(" · ");
}

function toolCall(m) {
  const r = sys(`${TOOL_LABEL[m.name] || m.name}: ${argSummary(m.args || {})} …`);
  S.toolRows[m.id] = r;
}

function datasetsFor(name, args, result) {
  if (name === "patient_details") return SECTION_TABLE[args.section] || "patient records";
  if (name === "run_sql") return [...new Set([...(args.query || "").matchAll(/\b(?:from|join)\s+([a-z_]+)/gi)].map((x) => x[1]))].join(", ") || "hospital.db";
  if (name === "hospital_analytics") return ANALYTICS_TABLES[args.section] || "hospital.db";
  return { hospital_overview: "patient_index, medical_history, admissions, surgeries, mortality_records, doctors", find_patients: "patient_index, medical_history",
    patient_summary: "patient_index, medical_history, medications, patient_allergies, mortality_records", doctor_lookup: "doctors", operation_schedule: "operation_schedule",
    hospital_policy: "hospital_policies.json", vaccination_stats: "vaccination_records", department_info: "doctors, medical_history, admissions",
    propose_add_doctor: "doctors", propose_update_doctor: "doctors", propose_remove_doctor: "doctors + all tables referencing doctors" }[name] || "hospital.db";
}

function recordCount(res) {
  if (!res || res.error) return 0;
  for (const k of ["total", "total_matches", "count", "results_found", "row_count_shown"]) if (typeof res[k] === "number") return res[k];
  for (const v of Object.values(res)) if (Array.isArray(v)) return v.length;
  return 1;
}

function toolResult(m) {
  const res = m.result || {};
  const row = S.toolRows[m.id];
  if (row) { row.textContent = `${TOOL_LABEL[m.name] || m.name}: ${argSummary(m.args || {})} · ${m.ms} ms`; row.classList.add(res.error ? "bad" : "done"); }
  // Sources panel
  const pane = $("#p-sources", S.root);
  pane.querySelector(".empty")?.remove();
  const filters = Object.entries(m.args || {}).filter(([k]) => k !== "query").map(([k, v]) => `${k}=${v}`).join(", ") || "none";
  const card = h(`<div class="src"><div class="hd"><b>${esc(TOOL_LABEL[m.name] || m.name)}</b><span class="pill ${res.error ? "bad" : "ok"}">${res.error ? "error" : "ok"}</span></div>
    <div class="kv2"><div>Dataset</div><div>${esc(datasetsFor(m.name, m.args || {}, res))}</div><div>Function</div><div class="mono">${esc(m.name)}()</div>
    <div>Filters</div><div>${esc(filters)}</div><div>Records</div><div>${num(recordCount(res))}</div><div>Execution</div><div>${m.ms} ms</div>
    ${m.args?.query ? `<div>SQL</div><div class="mono" style="white-space:pre-wrap">${esc(m.args.query)}</div>` : ""}</div>
    ${res.error ? `<div class="small" style="color:var(--bad);margin-top:4px">${esc(res.error)}</div>` : ""}
    <details class="raw"><summary>Raw result</summary><pre>${esc(JSON.stringify(res, null, 1).slice(0, 8000))}</pre></details></div>`);
  pane.prepend(card);
  while (pane.children.length > 25) pane.lastChild.remove();
  // Inline charts for analytics answers
  const log = $("#aLog", S.root);
  if (m.name === "hospital_analytics" && res.charts?.length) {
    res.charts.slice(0, 2).forEach((c) => { const w = h(`<div class="inline-chart"></div>`); w.append(chartCard(c, { compact: true })); log.append(w); });
  } else if (m.name === "run_sql" && Array.isArray(res.rows) && res.rows.length >= 2 && res.rows.length <= 40) {
    const keys = Object.keys(res.rows[0]);
    if (keys.length === 2 && res.rows.every((r) => typeof r[keys[1]] === "number")) {
      const spec = { id: "sql", title: "Query result", type: "bar", labels: res.rows.map((r) => String(r[keys[0]])), datasets: [{ label: keys[1], data: res.rows.map((r) => r[keys[1]]) }],
        definition: "Computed by the assistant's SQL query (see Sources).", horizontal: res.rows.length > 8 };
      const w = h(`<div class="inline-chart"></div>`); w.append(chartCard(spec, { compact: true })); log.append(w);
    }
  }
  // Confirmation card for doctor management
  if (m.name.startsWith("propose_") && res.ok && res.action_id) {
    const w = h(`<div class="inline-chart"></div>`);
    w.append(actionCard(res, { onConfirm: confirmAction, onCancel: cancelAction }));
    log.append(w);
  } else if (m.name.startsWith("propose_") && res.matches) {
    sys(`Several doctors match: ${res.matches.map((d) => `${d.doctor_name} (${d.doctor_id}, ${d.department})`).join("; ")}`);
  }
  scroll();
}

async function confirmAction(id) {
  const r = await api.post(`/api/actions/${id}/confirm`);
  if (r.ok) { toast(`${r.result.doctor_name} ${r.result.operation} (${r.result.doctor_id})`, "ok"); window.dispatchEvent(new Event("as:data-changed")); }
  renderPending();
  return r;
}
async function cancelAction(id) { await api.post(`/api/actions/${id}/cancel`); renderPending(); }

async function renderPending() {
  const pane = $("#p-pending", S.root);
  try {
    const r = await api.get("/api/actions/pending");
    pane.innerHTML = r.items.length ? "" : `<div class="empty">No actions awaiting confirmation. Doctor changes requested in chat appear here until you confirm or cancel them (they expire after 10 minutes).</div>`;
    r.items.forEach((a) => { const c = actionCard({ ...a.preview, action_id: a.action_id }, { onConfirm: confirmAction, onCancel: cancelAction }); c.style.marginBottom = "10px"; pane.append(c); });
  } catch (e) { pane.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

// ---------------------------------------------------------------- metrics
async function renderMetrics() {
  const pane = $("#p-metrics", S?.root || document);
  if (!pane) return;
  const sorted = [...S.lat].sort((a, b) => a - b);
  const pct = (p) => (sorted.length ? sorted[Math.min(sorted.length - 1, Math.round((p / 100) * (sorted.length - 1)))] : null);
  const last = S.lat[S.lat.length - 1];
  const t = S.turns[S.turns.length - 1] || {};
  let server = {};
  try { server = await api.get("/api/metrics"); } catch {}
  const f = (v) => (v === null || v === undefined ? "–" : `${num(v)} ms`);
  pane.innerHTML = `<h3>End of speech → first audio (this session)</h3>
    <div style="display:flex;align-items:flex-end;gap:14px;margin:6px 0 10px"><div class="lat-big ${last ? (last < 1000 ? "good" : last < 1800 ? "mid" : "slow") : ""}">${last ? num(last) : "–"}<span class="small muted"> ms</span></div>
      <div class="small">p50 <b>${f(pct(50))}</b><br>p95 <b>${f(pct(95))}</b><br>turns <b>${S.lat.length}</b></div></div>
    <div class="chart-wrap" id="latTrend" style="min-height:140px;padding:0"></div>
    <h3 style="margin-top:14px">Last turn breakdown (server-side)</h3>
    <div class="src"><div class="kv2"><div>Time to first text</div><div>${f(t.first_text_ms)}</div><div>Time to first audio</div><div>${f(t.first_audio_ms)}</div>
      <div>LLM processing before tool</div><div>${f(t.model_before_tool_ms)}</div><div>Tool / database time</div><div>${f(t.tool_ms)}</div>
      <div>LLM after tool → audio</div><div>${f(t.model_after_tool_ms)}</div><div>Total turn</div><div>${f(t.total_ms)}</div></div>
      <div class="tiny muted" style="margin-top:6px">Server-side timings start at the last transcribed (or typed) user input. "First text" is the first transcript of the spoken reply, which is not the same as a model text token. The client figure above starts at the end of your speech as detected by the browser.</div></div>
    <h3 style="margin-top:14px">All sessions</h3>
    <div class="src"><div class="kv2"><div>Voice latency p50 / p95</div><div>${f(server.latency_p50_ms)} / ${f(server.latency_p95_ms)}</div><div>Database lookup p50</div><div>${f(server.tool_latency_p50_ms)}</div>
      <div>First audio p50 (server)</div><div>${f(server.server_turn_p50?.first_audio_ms)}</div><div>Answers from DB</div><div>${num(server.database_answers)}</div>
      <div>Cost per answer</div><div>${server.cost_per_answer_inr ? "₹" + server.cost_per_answer_inr : "–"}</div><div>Sessions</div><div>${num(server.sessions)}</div></div></div>
    ${S.usage ? `<div class="tiny muted">This session: $${S.usage.session_usd.toFixed(4)} (₹${(S.usage.session_usd * S.usage.usd_inr).toFixed(2)}). Prices from server config.</div>` : ""}`;
  const pts = S.lat.slice(-30);
  if (pts.length) lineChart($("#latTrend", pane), { labels: pts.map((_, i) => `#${S.lat.length - pts.length + i + 1}`), series: [{ label: "Latency (ms)", data: pts }], unit: "ms" });
  else $("#latTrend", pane).innerHTML = `<div class="empty" style="padding:10px">Latency trend appears after the first spoken answer.</div>`;
}

// ---------------------------------------------------------------- history
const HKEY = () => `as.chat.${(window.__asUser || "") || "anon"}`;
function saveHistory() { try { localStorage.setItem(HKEY(), JSON.stringify(S.history.slice(-150))); } catch {} }
function welcome() { sys(role() === "doctor" ? "Ask about your appointments and your patients' records. Other patients' records are not accessible." : "Ask about any patient, doctor, department or hospital statistic. Doctor changes always need your click on Confirm."); }
function loadHistory() {
  try { S.history = JSON.parse(localStorage.getItem(HKEY()) || "[]"); } catch { S.history = []; }
  if (S.history.length) {
    S.history.forEach((m) => bubble(m.role, m.text, m.meta || ""));
    sys("↑ Earlier conversation (saved in this browser; the assistant does not remember it in a new session)");
    $("#aSuggest", S.root).classList.add("hidden");
  }
  welcome();
}
