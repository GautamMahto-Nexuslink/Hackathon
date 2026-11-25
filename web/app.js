// Saathi browser client: mic -> WS -> Gemini Live (via server) -> speakers, plus grounding/action UI.
const $ = (s) => document.querySelector(s);
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html !== undefined) e.innerHTML = html; return e; };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const LANG = { hi: "हिन्दी", ta: "தமிழ்", hinglish: "Hinglish", tanglish: "Tanglish", en: "English", mr: "मराठी" };

const S = {
  ws: null, running: false, capCtx: null, playCtx: null, cap: null, player: null, stream: null,
  noiseFloor: 0.01, voicedFrames: 0, lastVoice: 0, awaiting: false, agentLevel: 0,
  lat: [], partial: { user: null, agent: null }, seenRows: new Set(), firstState: true, sessionUsd: 0,
};

// ---------------------------------------------------------------- session lifecycle
async function start() {
  const health = await fetch("/api/health").then((r) => r.json()).catch(() => null);
  if (health) $("#model").textContent = `${health.model} · ${health.backend}${health.dense_retrieval ? " · dense+BM25" : " · BM25"}`;
  try {
    S.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (e) { setStatus("error", "mic blocked"); return; }

  S.capCtx = new AudioContext();
  S.playCtx = new AudioContext({ sampleRate: 24000 });
  await S.capCtx.audioWorklet.addModule("/static/worklets.js");
  await S.playCtx.audioWorklet.addModule("/static/worklets.js");
  S.cap = new AudioWorkletNode(S.capCtx, "capture");
  S.capCtx.createMediaStreamSource(S.stream).connect(S.cap);
  S.cap.connect(S.capCtx.destination); // only outputs the injected-noise monitor
  S.player = new AudioWorkletNode(S.playCtx, "player");
  S.player.connect(S.playCtx.destination);
  S.player.port.onmessage = (e) => { S.agentLevel = e.data.level; $("#agentLvl").style.width = Math.min(100, e.data.level * 400) + "%"; };
  setNoise();

  const proto = location.protocol === "https:" ? "wss" : "ws";
  S.ws = new WebSocket(`${proto}://${location.host}/ws`);
  S.ws.binaryType = "arraybuffer";
  S.ws.onopen = () => S.ws.send(JSON.stringify({ profile: $("#profile").value, voice: $("#voice").value, domain: $("#domain").value }));
  S.ws.onmessage = onMessage;
  S.ws.onclose = () => { if (S.running) stop(); setStatus("idle", "offline"); };
  S.cap.port.onmessage = onMicChunk;

  S.running = true;
  $("#orb").classList.add("on");
  $("#orbLabel").textContent = "Listening — just talk. Interrupt any time. Tap to end.";
  if ($("#log .empty")) $("#log").innerHTML = "";
}

function stop() {
  S.running = false;
  try { S.ws?.readyState === 1 && S.ws.send(JSON.stringify({ type: "stop" })); S.ws?.close(); } catch {}
  S.stream?.getTracks().forEach((t) => t.stop());
  S.capCtx?.close(); S.playCtx?.close();
  $("#orb").classList.remove("on");
  $("#orbLabel").textContent = "Tap to start · hands-free after that";
  $("#micLvl").style.width = "0"; $("#agentLvl").style.width = "0";
}

$("#orb").onclick = () => (S.running ? stop() : start());

// ---------------------------------------------------------------- mic + client-side VAD for latency
function onMicChunk(e) {
  const { pcm, rms } = e.data;
  if (S.ws?.readyState === 1) S.ws.send(pcm);
  $("#micLvl").style.width = Math.min(100, rms * 600) + "%";
  $("#ring").style.transform = `scale(${1 + Math.min(0.25, rms * 3)})`;
  // adaptive threshold: speech must stand clear of the room's noise floor (and of any echo leak while Saathi talks)
  const thr = Math.max(0.018, S.noiseFloor * 2.8) * (S.agentLevel > 0.01 ? 1.6 : 1);
  if (rms > thr) {
    S.voicedFrames++;
    S.lastVoice = performance.now();
    if (S.voicedFrames >= 4) S.awaiting = true; // >=160 ms of speech = a real utterance
  } else {
    S.voicedFrames = 0;
    S.noiseFloor = S.noiseFloor * 0.97 + rms * 0.03;
  }
}

function measureLatency() {
  if (!S.awaiting) return;
  S.awaiting = false;
  const ms = Math.round(performance.now() - S.lastVoice);
  if (ms < 0 || ms > 20000) return;
  S.lat.push(ms);
  S.ws?.send(JSON.stringify({ type: "latency", ms, noise: +$("#noise").value }));
  const k = $("#latLast").parentElement;
  $("#latLast").textContent = ms;
  k.className = "kpi " + (ms < 1000 ? "good" : ms < 1800 ? "mid" : "slow");
  const sorted = [...S.lat].sort((a, b) => a - b);
  const pct = (p) => sorted[Math.min(sorted.length - 1, Math.round((p / 100) * (sorted.length - 1)))];
  $("#latP50").textContent = pct(50); $("#latP95").textContent = pct(95); $("#latN").textContent = S.lat.length;
  drawSpark();
}

function drawSpark() {
  const c = $("#spark"), ctx = c.getContext("2d");
  const w = (c.width = c.clientWidth * devicePixelRatio), h = (c.height = 44 * devicePixelRatio);
  ctx.clearRect(0, 0, w, h);
  const data = S.lat.slice(-30); if (!data.length) return;
  const max = Math.max(2000, ...data);
  const css = getComputedStyle(document.documentElement);
  ctx.strokeStyle = css.getPropertyValue("--line"); ctx.setLineDash([4, 4]);
  const y1 = h - (1000 / max) * (h - 6) - 3; ctx.beginPath(); ctx.moveTo(0, y1); ctx.lineTo(w, y1); ctx.stroke(); ctx.setLineDash([]);
  const bw = w / 30;
  data.forEach((v, i) => {
    ctx.fillStyle = v < 1000 ? css.getPropertyValue("--ok") : v < 1800 ? css.getPropertyValue("--warn") : css.getPropertyValue("--bad");
    const bh = (v / max) * (h - 6);
    ctx.fillRect(i * bw + 1, h - bh, bw - 2, bh);
  });
}

// ---------------------------------------------------------------- server messages
function onMessage(ev) {
  if (ev.data instanceof ArrayBuffer) {
    S.player?.port.postMessage(ev.data, [ev.data]);
    return;
  }
  const m = JSON.parse(ev.data);
  switch (m.type) {
    case "agent_audio_start": measureLatency(); break; // first audio of a new agent turn
    case "hello": S.domain = m.domain; sys(`Connected to ${m.domain === "hospital" ? "Aarogya Saathi - hospital records" : "Saathi - plant maintenance"} (session ${m.session_id})`); break;
    case "status": setStatus(m.state, m.state === "live" ? `live · ${S.domain === "hospital" ? "hospital" : "plant"}${m.resumed ? " · resumed" : ""}` : m.state, m.message); if (m.model) $("#model").textContent = m.model; break;
    case "error": setStatus("error", "error"); sys(m.message, "blocked"); break;
    case "transcript": transcript(m); break;
    case "interrupted": S.player?.port.postMessage("clear"); break;
    case "turn_complete": refreshMetrics(); break;
    case "tool_call": toolCall(m); break;
    case "tool_result": toolResult(m); break;
    case "tool_cancelled": sys("tool call cancelled (user interrupted)"); break;
    case "action_pending": actionPending(m); break;
    case "action_executed": actionExecuted(m); break;
    case "action_cancelled": actionCancelled(m); break;
    case "guard_blocked": guardBlocked(m); break;
    case "knowledge_captured": sys(`Field note saved → ${m.note.note_id} (review queue, searchable now)`, "done"); break;
    case "state_changed": refreshState(); break;
    case "usage": S.sessionUsd = m.session_usd; renderCost(m); break;
  }
}

function setStatus(state, label, title) {
  const p = $("#status"); p.className = "pill " + state; p.textContent = label; p.title = title || "";
}

// ---------------------------------------------------------------- conversation log
function scrollLog() { $("#log .empty")?.remove(); const l = $("#log"); l.scrollTop = l.scrollHeight; }

function transcript(m) {
  const role = m.role;
  let b = S.partial[role];
  if (!b) {
    b = el("div", `msg ${role} partial`);
    b.append(el("div", "meta"), el("div", "body"));
    $("#log").append(b);
    S.partial[role] = b;
  }
  const meta = role === "user"
    ? `You${m.typed ? " (typed)" : ""}${m.lang ? ` <span class="lang">${LANG[m.lang] || m.lang}</span>` : ""}`
    : "Saathi";
  b.querySelector(".meta").innerHTML = meta;
  b.querySelector(".body").textContent = m.text;
  if (role === "user" && m.lang) $("#langNow").textContent = LANG[m.lang] || m.lang;
  if (m.final) {
    b.classList.remove("partial");
    if (m.interrupted) { b.classList.add("cut"); b.querySelector(".meta").innerHTML += ` <span class="cutnote">· interrupted</span>`; }
    S.partial[role] = null;
  }
  scrollLog();
}

function sys(text, cls = "") { const r = el("div", "toolrow " + cls); r.textContent = text; $("#log").append(r); scrollLog(); }

const TOOL_LABEL = {
  search_knowledge: "Searching knowledge", get_asset_status: "CMMS asset status", check_inventory: "Checking stores",
  draft_work_order: "Drafting work order", draft_fault_log: "Drafting fault log", draft_part_reservation: "Drafting reservation",
  confirm_action: "Executing confirmed action", cancel_action: "Cancelling", capture_knowledge: "Capturing field note",
  hospital_overview: "Hospital statistics", find_patients: "Searching patients", patient_summary: "Patient summary",
  patient_details: "Patient records", doctor_lookup: "Doctor directory", operation_schedule: "OT schedule", hospital_policy: "Hospital policy",
  vaccination_stats: "Vaccination statistics", department_info: "Departments", run_sql: "Analytics query (SQL)",
};
const HOSPITAL_TOOLS = new Set(["hospital_overview", "find_patients", "patient_summary", "patient_details", "doctor_lookup", "operation_schedule", "hospital_policy",
  "vaccination_stats", "department_info", "run_sql"]);
const toolRows = {};

function toolCall(m) {
  const r = el("div", "toolrow");
  const arg = m.args.query_en || m.args.part_query || m.args.asset_id || m.args.title || m.args.draft_id ||
    [m.args.patient_id, m.args.section, m.args.filter, m.args.name, m.args.department, m.args.day, m.args.year, m.args.condition, m.args.topic, m.args.status, m.args.date_from,
     m.args.vaccine, m.args.query]
      .filter(Boolean).join(" · ");
  r.innerHTML = `<b>${TOOL_LABEL[m.name] || m.name}</b> <span>${esc(arg)}</span> <span class="ms">…</span>`;
  $("#log").append(r); toolRows[m.id] = r; scrollLog();
  if (m.name === "search_knowledge") {
    $("#trace").innerHTML = `<div class="q"><div class="muted small">Heard intent → search</div>
      <div>${esc(m.args.query)}</div><div><code>EN pivot: ${esc(m.args.query_en)}</code></div>
      ${m.args.asset_id ? `<div><code>asset: ${esc(m.args.asset_id)}</code></div>` : ""}</div>`;
    $("#sources").innerHTML = `<div class="empty">Retrieving…</div>`;
    showTab("sources");
  }
}

function toolResult(m) {
  const r = toolRows[m.id];
  if (r) {
    r.querySelector(".ms").textContent = `${m.ms} ms`;
    if (m.result?.status === "blocked") r.classList.add("blocked");
    if (m.result?.status === "executed") r.classList.add("done");
  }
  if (m.name === "search_knowledge") renderSources(m.result.results || [], m.ms);
  if (m.name === "check_inventory" || m.name === "get_asset_status") renderLookup(m);
  if (HOSPITAL_TOOLS.has(m.name)) renderHospital(m);
}

function renderHospital(m) {
  const box = $("#sources");
  if (box.querySelector(".empty")) box.innerHTML = "";
  const args = Object.entries(m.args || {}).map(([k, v]) => `${k}=${v}`).join(", ");
  let body = JSON.stringify(m.result, null, 1);
  if (body.length > 6000) body = body.slice(0, 6000) + "\n…";
  const c = el("div", "src");
  c.innerHTML = `<div class="hd"><span class="cite">DB</span><span class="stype">${esc(TOOL_LABEL[m.name] || m.name)} · ${m.ms} ms</span></div>
    <div class="args">${esc(args)}</div>${m.result?.error ? `<div class="small" style="color:var(--bad)">${esc(m.result.error)}</div>` : ""}<pre>${esc(body)}</pre>`;
  box.prepend(c);
  while (box.children.length > 8) box.lastChild.remove();
  $("#trace").innerHTML = `<div class="q"><div class="muted small">Heard intent → hospital database</div><div><code>${esc(m.name)}(${esc(args)})</code></div></div>`;
  showTab("sources");
}

// ---------------------------------------------------------------- assistant (domain) switch
const SCRIPTS = {
  plant: $("#script").innerHTML,
  hospital: `<summary>Demo script</summary><ol>
    <li><b>Totals:</b> "How many patients have visited the hospital in total? And how many died?"</li>
    <li><b>Hinglish, by ID:</b> "Patient number 18 ki medical history batao." Then interrupt: "ruko, unki death kaise hui?"</li>
    <li><b>By name:</b> "Mrunal Chavan ki details chahiye." (3 patients share this name, so the agent asks which one)</li>
    <li><b>Labs:</b> "PAT005271 ka HbA1c saal dar saal kaisa raha?"</li>
    <li><b>Doctors / OT:</b> "Which surgeons operate on Monday?" or "What operations are scheduled next week?"</li>
    <li><b>Policy:</b> "ICU ka ek din ka charge kitna hai?" or "What are the visiting hours?"</li></ol>`,
};
function applyDomain() {
  const d = $("#domain").value;
  $("#script").innerHTML = SCRIPTS[d];
  $("#brandName").textContent = d === "hospital" ? "Aarogya Saathi" : "Saathi";
  document.title = d === "hospital" ? "Aarogya Saathi · Hospital Records Voice Assistant" : "Saathi · Voice Maintenance Agent";
  $("#tagline").textContent = d === "hospital" ? "Voice records assistant · Aranya Multispeciality Hospital (synthetic data)"
                                               : "Voice knowledge & action agent · Vayu Auto Components";
  try { localStorage.setItem("saathi.domain", d); } catch {}
}
$("#domain").onchange = () => {
  applyDomain();
  if (S.running) { stop(); sys("Assistant changed - tap the mic to start a new session."); }
};
try { const d = localStorage.getItem("saathi.domain"); if (d) $("#domain").value = d; } catch {}
{ const qd = new URLSearchParams(location.search).get("assistant"); if (qd === "hospital" || qd === "plant") $("#domain").value = qd; }
applyDomain();

function renderSources(hits, ms) {
  const box = $("#sources");
  box.innerHTML = hits.length ? "" : `<div class="empty">No matching sources.</div>`;
  const langs = new Set(hits.map((h) => h.language));
  $("#trace").insertAdjacentHTML("beforeend", `<div class="muted small">${hits.length} sources · ${[...langs].map((l) => LANG[l] || l).join(", ")} · ${ms} ms</div>`);
  for (const h of hits) {
    const c = el("div", "src");
    c.innerHTML = `<div class="hd"><span class="cite">${h.cite}</span><span class="stype">${esc(h.source)} · ${esc(LANG[h.language] || h.language)}${h.status ? " · " + esc(h.status) : ""}</span></div>
      <div class="ttl">${esc(h.title)}${h.section ? ` — <span class="muted">${esc(h.section)}</span>` : ""}</div>
      <div class="txt">${esc(h.text)}</div>
      ${h.english_gloss ? `<div class="gl">EN: ${esc(h.english_gloss)}</div>` : ""}
      <div class="url">${esc(h.id)} · ${esc(h.url)}</div>`;
    box.append(c);
  }
}

function renderLookup(m) {
  const res = m.result;
  let html = "";
  if (m.name === "check_inventory" && res.items) {
    html = `<div class="src"><div class="hd"><span class="cite">STORES</span><span class="stype">live inventory · ${m.ms} ms</span></div>
      <table><tr><th>Part</th><th>Store</th><th>Bin</th><th>Avail</th></tr>
      ${res.items.map((i) => `<tr><td>${esc(i.part_number)}</td><td>${esc(i.store)}</td><td>${esc(i.bin)}</td><td>${i.available}</td></tr>`).join("")}
      ${(res.approved_alternates_in_stock || []).map((i) => `<tr><td>${esc(i.part_number)} <span class="muted">(alt)</span></td><td>${esc(i.store)}</td><td>${esc(i.bin)}</td><td>${i.available}</td></tr>`).join("")}
      </table></div>`;
  } else if (m.name === "get_asset_status" && res.asset) {
    html = `<div class="src"><div class="hd"><span class="cite">CMMS</span><span class="stype">asset status · ${m.ms} ms</span></div>
      <div class="ttl">${esc(res.asset.asset_id)} — ${esc(res.asset.name)} (${esc(res.asset.status)})</div>
      <div class="txt">Open WOs: ${res.open_work_orders.map((w) => esc(w.wo_id + " " + w.title)).join("; ") || "none"}
Recent faults: ${res.recent_faults.map((f) => esc(f.fault_code + " " + f.symptom)).join("; ") || "none"}</div></div>`;
  }
  if (html) $("#sources").insertAdjacentHTML("afterbegin", html);
}

// ---------------------------------------------------------------- actions (confirm-gated writes)
const KIND = { work_order: "Work order", fault_log: "Fault log", part_reservation: "Part reservation" };
function actionPending(m) {
  const c = el("div", "action pending"); c.id = "act-" + m.draft_id;
  c.innerHTML = `<div class="muted small">${KIND[m.kind] || m.kind} · draft ${m.draft_id} · awaiting your “yes”</div>
    <div class="rb">${esc(m.readback)}</div>
    ${m.fields.description ? `<div class="small">${esc(m.fields.description)}</div>` : ""}
    ${m.fields.citations?.length ? `<div class="small muted">Grounded in: ${esc(m.fields.citations.join(", "))}</div>` : ""}
    <div class="row" style="margin-top:10px"><button class="btn ok">Confirm</button><button class="btn no">Cancel</button></div>`;
  c.querySelector(".ok").onclick = () => S.ws?.send(JSON.stringify({ type: "confirm", draft_id: m.draft_id }));
  c.querySelector(".no").onclick = () => S.ws?.send(JSON.stringify({ type: "cancel", draft_id: m.draft_id }));
  $("#pending").prepend(c);
  bumpBadge(); showTab("actions");
}

function actionExecuted(m) {
  const c = $("#act-" + m.draft_id); c?.remove();
  const r = m.result;
  const refs = [r.work_order?.wo_id, ...(r.reservations || []).map((x) => x.res_id), r.fault?.fault_id, r.reservation?.res_id].filter(Boolean);
  const d = el("div", "action done");
  d.innerHTML = `<div class="muted small">${KIND[m.kind] || m.kind} · confirmed by ${m.via === "voice" ? "spoken yes" : "screen tap"} · ${new Date().toLocaleTimeString()}</div>
    <div class="ref">${refs.map(esc).join(" · ")}</div><pre>${esc(JSON.stringify(r, null, 1))}</pre>`;
  if ($("#executed .empty")) $("#executed").innerHTML = "";
  $("#executed").prepend(d);
  sys(`Executed: ${refs.join(", ")}`, "done");
  showTab("actions");
}

function actionCancelled(m) { const c = $("#act-" + m.draft_id); if (c) { c.className = "action cancelled"; c.querySelector(".row")?.remove(); } }

function guardBlocked(m) {
  const c = $("#act-" + m.draft_id);
  if (c) c.insertAdjacentHTML("beforeend", `<div class="small" style="color:var(--bad);margin-top:6px">Safety guard: no spoken confirmation heard${m.heard ? ` (heard: “${esc(m.heard)}”)` : ""}. Say “haan / yes / sari” or tap Confirm.</div>`);
  sys("Guard blocked execution — waiting for an explicit yes", "blocked");
}

function bumpBadge() { const b = $("#actBadge"); b.hidden = false; b.textContent = $("#pending").children.length; }

// ---------------------------------------------------------------- systems + ROI
function table(rows, cols, key) {
  if (!rows.length) return `<div class="muted small">empty</div>`;
  return `<table><tr>${cols.map((c) => `<th>${c[1]}</th>`).join("")}</tr>${rows.map((r) => {
    const id = key + ":" + r[key]; const isNew = !S.firstState && !S.seenRows.has(id); S.seenRows.add(id);
    return `<tr class="${isNew ? "new" : ""}">${cols.map((c) => `<td>${esc(r[c[0]])}</td>`).join("")}</tr>`;
  }).join("")}</table>`;
}

async function refreshState() {
  const s = await fetch("/api/state").then((r) => r.json());
  $("#sysWo").innerHTML = table(s.work_orders, [["wo_id", "WO"], ["asset_id", "Asset"], ["title", "Title"], ["priority", "Pri"], ["status", "Status"], ["created_via", "Via"], ["language", "Lang"]], "wo_id");
  $("#sysRes").innerHTML = table(s.reservations, [["res_id", "Res"], ["part_number", "Part"], ["qty", "Qty"], ["store", "Store"], ["wo_id", "WO"]], "res_id");
  $("#sysParts").innerHTML = table(s.parts.map((p) => ({ ...p, key: p.part_number + "@" + p.store })), [["part_number", "Part"], ["store", "Store"], ["bin", "Bin"], ["qty", "On hand"], ["reserved", "Reserved"]], "key");
  $("#sysFaults").innerHTML = table(s.faults, [["fault_id", "Fault"], ["asset_id", "Asset"], ["fault_code", "Code"], ["symptom", "Symptom"], ["logged_via", "Via"]], "fault_id");
  $("#sysNotes").innerHTML = table(s.knowledge_notes, [["note_id", "Note"], ["asset_id", "Asset"], ["title", "Title"], ["language", "Lang"], ["status", "Status"]], "note_id");
  S.firstState = false;
}

async function refreshMetrics() {
  const m = await fetch("/api/metrics").then((r) => r.json());
  const f = (v, s = "") => (v === null || v === undefined ? "–" : v + s);
  const tiles = [
    [f(m.latency_p50_ms, " ms"), "Voice latency p50"], [f(m.latency_p95_ms, " ms"), "Voice latency p95"],
    [f(m.tool_latency_p50_ms, " ms"), "Tool / retrieval p50"], [m.grounded_answers, "Grounded answers"],
    [`${m.actions_executed}/${m.actions_proposed}`, "Actions executed / proposed"], [m.action_completion_rate === null ? "–" : Math.round(m.action_completion_rate * 100) + "%", "Action completion"],
    [m.cost_per_resolved_query_inr === null ? "–" : "₹" + m.cost_per_resolved_query_inr, "Cost per resolved query"], [m.languages.map((l) => LANG[l] || l).join(", ") || "–", "Languages heard"],
  ];
  $("#kpis").innerHTML = tiles.map(([v, l]) => `<div class="kp"><div class="v">${esc(v)}</div><div class="l">${esc(l)}</div></div>`).join("");
}

function renderCost(m) {
  const t = m.tokens;
  $("#costNote").textContent = `This session: $${m.session_usd.toFixed(4)} (₹${(m.session_usd * m.usd_inr).toFixed(2)}) · audio in ${t.audio_in} / out ${t.audio_out} tok · text in ${t.text_in} / out ${t.text_out} tok. Prices from server config — verify against current Gemini pricing.`;
}

// ---------------------------------------------------------------- misc UI
function showTab(name) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  document.querySelectorAll(".tabpane").forEach((p) => p.classList.toggle("active", p.id === "tab-" + name));
  if (name === "systems") refreshState();
  if (name === "metrics") refreshMetrics();
  if (name === "actions") $("#actBadge").hidden = true;
}
document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => showTab(t.dataset.tab)));

function setNoise() {
  const v = +$("#noise").value;
  $("#noiseVal").textContent = v === 0 ? "off" : v < 35 ? "light" : v < 70 ? "busy line" : "press shop";
  S.cap?.port.postMessage({ noiseGain: (v / 100) * 0.09 });
}
$("#noise").oninput = setNoise;

$("#textForm").onsubmit = (e) => {
  e.preventDefault();
  const t = $("#textIn").value.trim();
  if (!t || S.ws?.readyState !== 1) return;
  S.ws.send(JSON.stringify({ type: "text", text: t }));
  S.lastVoice = performance.now(); S.awaiting = true;
  $("#textIn").value = "";
};

$("#resetBtn").onclick = async () => {
  if (!confirm("Reset work orders, reservations, faults and notes to the seeded demo state?")) return;
  await fetch("/api/reset", { method: "POST" });
  S.seenRows.clear(); S.firstState = true; refreshState(); refreshMetrics();
};

refreshState(); refreshMetrics();
fetch("/api/health").then((r) => r.json()).then((h) => {
  $("#model").textContent = `${h.model} · ${h.backend}`;
  if (!h.credentials) setStatus("error", "no API key", "Set GEMINI_API_KEY in .env and restart the server");
});

// ---------------------------------------------------------------- UI preview (?preview=1)
// Feeds SIMULATED events through the real renderers so the UI can be checked without an API key.
// Sources come from the real retriever. Clearly bannered; never used in the live demo.
if (new URLSearchParams(location.search).has("preview")) {
  document.body.prepend(el("div", "preview-banner", "UI PREVIEW: simulated events, no live model"));
  (async () => {
    const hits = await fetch("/api/search?q=" + encodeURIComponent("Line 2 ki press pe E-21") + "&q_en=" + encodeURIComponent("HP-200 E-21 oil temperature high") + "&asset=HP-200-02").then((r) => r.json());
    const inv = { found: true, items: [{ part_number: "HF-RT-10", store: "Chakan-Main", bin: "B-12", available: 0 }, { part_number: "HF-RT-10", store: "Hosur-Main", bin: "R-03", available: 6 }], approved_alternates_in_stock: [{ part_number: "HF-RT-10A", store: "Chakan-Main", bin: "B-14", available: 2 }] };
    const ev = [
      { type: "status", state: "live" },
      { type: "transcript", role: "user", text: "Line 2 ki press pe E-21 aa raha hai, oil bahut garam hai, kya karun?", final: true, lang: "hinglish" },
      { type: "tool_call", id: "p1", name: "search_knowledge", args: { query: "Line 2 ki press pe E-21 aa raha hai", query_en: "HP-200 E-21 oil temperature high", asset_id: "HP-200-02" } },
      { type: "tool_result", id: "p1", name: "search_knowledge", ms: 212, result: { results: hits } },
      { type: "transcript", role: "agent", text: "E-21 ka matlab hai oil temperature 60 degree se upar. HP-200 manual aur pichhle mahine ke ticket MT-2291 ke hisaab se sabse common reason choked return filter hai. Pehle LOTO lagao, phir filter ka", final: true, interrupted: true },
      { type: "transcript", role: "user", text: "ruko ruko, filter stock mein hai kya?", final: true, lang: "hinglish" },
      { type: "tool_call", id: "p2", name: "check_inventory", args: { part_query: "HF-RT-10" } },
      { type: "tool_result", id: "p2", name: "check_inventory", ms: 6, result: inv },
      { type: "transcript", role: "agent", text: "Chakan store mein HF-RT-10 khatam hai, lekin approved alternate HF-RT-10A bin B-14 mein do piece hain.", final: true },
      { type: "transcript", role: "user", text: "Theek hai, work order bana do aur ek filter reserve kar do.", final: true, lang: "hinglish" },
      { type: "tool_call", id: "p3", name: "draft_work_order", args: { title: "E-21 return filter choked" } },
      { type: "action_pending", draft_id: "D1A2B3", kind: "work_order", readback: "Create P2 work order on HP-200-02: 'E-21 oil temp high - return filter choked' and reserve 1 x HF-RT-10A.", fields: { description: "E-21 at 63 C. Filter indicator red. Replace return-line filter with approved alternate HF-RT-10A (ECN-2291).", citations: ["MAN-HP200#1", "MT-2291", "WIKI-KNOWN-ISSUES#1"] } },
      { type: "tool_result", id: "p3", name: "draft_work_order", ms: 9, result: { status: "awaiting_user_confirmation" } },
    ];
    for (const m of ev) { onMessage({ data: JSON.stringify(m) }); await new Promise((r) => setTimeout(r, 60)); }
    [820, 640, 910, 700, 1150, 760].forEach((ms) => { S.awaiting = true; S.lastVoice = performance.now() - ms; measureLatency(); });
    if (new URLSearchParams(location.search).get("preview") === "sources") showTab("sources");
  })();
}
