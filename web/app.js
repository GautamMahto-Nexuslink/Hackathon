// Aarogya Saathi browser client: mic -> WS -> Gemini Live (via server) -> speakers, plus database-lookup trace.
const $ = (s) => document.querySelector(s);
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html !== undefined) e.innerHTML = html; return e; };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const LANG = { hi: "हिन्दी", ta: "தமிழ்", hinglish: "Hinglish", tanglish: "Tanglish", en: "English", mr: "मराठी" };

const S = {
  ws: null, running: false, capCtx: null, playCtx: null, cap: null, player: null, stream: null,
  noiseFloor: 0.01, voicedFrames: 0, lastVoice: 0, awaiting: false, agentLevel: 0,
  lat: [], partial: { user: null, agent: null },
};

// ---------------------------------------------------------------- session lifecycle
async function start() {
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
  S.cap.connect(S.capCtx.destination); // keeps the worklet scheduled in every browser; it outputs silence
  S.player = new AudioWorkletNode(S.playCtx, "player");
  S.player.connect(S.playCtx.destination);
  S.player.port.onmessage = (e) => { S.agentLevel = e.data.level; $("#agentLvl").style.width = Math.min(100, e.data.level * 400) + "%"; };

  const proto = location.protocol === "https:" ? "wss" : "ws";
  S.ws = new WebSocket(`${proto}://${location.host}/ws`);
  S.ws.binaryType = "arraybuffer";
  S.ws.onopen = () => S.ws.send(JSON.stringify({ profile: $("#profile").value, voice: $("#voice").value }));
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
  S.ws?.send(JSON.stringify({ type: "latency", ms }));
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
    case "hello": sys(`Connected to Aarogya Saathi (session ${m.session_id})`); break;
    case "status": setStatus(m.state, m.state === "live" ? (m.resumed ? "live · resumed" : "live") : m.state, m.message); if (m.model) $("#model").textContent = m.model; break;
    case "error": setStatus("error", "error"); sys(m.message, "blocked"); break;
    case "transcript": transcript(m); break;
    case "interrupted": S.player?.port.postMessage("clear"); break;
    case "turn_complete": refreshMetrics(); break;
    case "tool_call": toolCall(m); break;
    case "tool_result": toolResult(m); break;
    case "tool_cancelled": sys("lookup cancelled (user interrupted)"); break;
    case "usage": renderCost(m); break;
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
    : "Aarogya Saathi";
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
  hospital_overview: "Hospital statistics", find_patients: "Searching patients", patient_summary: "Patient summary",
  patient_details: "Patient records", doctor_lookup: "Doctor directory", operation_schedule: "OT schedule", hospital_policy: "Hospital policy",
  vaccination_stats: "Vaccination statistics", department_info: "Departments", run_sql: "Analytics query (SQL)",
};
const toolRows = {};

function argSummary(a) {
  return [a.patient_id, a.section, a.filter, a.name, a.department, a.day, a.year, a.condition, a.topic, a.status, a.date_from, a.vaccine, a.query]
    .filter(Boolean).join(" · ");
}

function toolCall(m) {
  const r = el("div", "toolrow");
  r.innerHTML = `<b>${TOOL_LABEL[m.name] || m.name}</b> <span>${esc(argSummary(m.args || {}))}</span> <span class="ms">…</span>`;
  $("#log").append(r); toolRows[m.id] = r; scrollLog();
}

function toolResult(m) {
  const r = toolRows[m.id];
  if (r) {
    r.querySelector(".ms").textContent = `${m.ms} ms`;
    r.classList.add(m.result?.error ? "blocked" : "done");
  }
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

// ---------------------------------------------------------------- metrics
async function refreshMetrics() {
  const m = await fetch("/api/metrics").then((r) => r.json()).catch(() => null);
  if (!m) return;
  const f = (v, s = "") => (v === null || v === undefined ? "–" : v + s);
  const tiles = [
    [f(m.latency_p50_ms, " ms"), "Voice latency p50"], [f(m.latency_p95_ms, " ms"), "Voice latency p95"],
    [f(m.tool_latency_p50_ms, " ms"), "Database lookup p50"], [m.database_answers, "Answers from the database"],
    [m.cost_per_answer_inr === null ? "–" : "₹" + m.cost_per_answer_inr, "Cost per answer"], [m.sessions, "Sessions"],
    [m.languages.map((l) => LANG[l] || l).join(", ") || "–", "Languages heard"],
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
  if (name === "metrics") refreshMetrics();
}
document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => showTab(t.dataset.tab)));

$("#textForm").onsubmit = (e) => {
  e.preventDefault();
  const t = $("#textIn").value.trim();
  if (!t || S.ws?.readyState !== 1) return;
  S.ws.send(JSON.stringify({ type: "text", text: t }));
  S.lastVoice = performance.now(); S.awaiting = true;
  $("#textIn").value = "";
};

refreshMetrics();
fetch("/api/health").then((r) => r.json()).then((h) => {
  $("#model").textContent = `${h.model} · ${h.backend}`;
  if (!h.credentials) setStatus("error", "no API key", "Set GEMINI_API_KEY in .env and restart the server");
  else if (h.hospital_db && !h.hospital_db.ready) setStatus("connecting", "preparing database", h.hospital_db.error || "Building hospital database (about 15 s)");
});
