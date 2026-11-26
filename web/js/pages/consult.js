// Consultation workspace: relevant history, previous prescriptions & labs, and the doctor's entry form
// (notes, diagnoses, prescriptions, lab requests, referral, follow-up) - saved only after confirmation.
import { api, getMeta } from "../api.js";
import { icon } from "../icons.js";
import { navigate } from "../main.js";
import { $, $$, actionCard, addDays, can, debounce, errorList, errorState, esc, flagPill, fmtDate, h, loading, openModal, pill, table, toast } from "../ui.js";
import { VoiceSession } from "../voice.js";
import { apptActions } from "./appointments.js";

let CAT = null;
let V = null;          // live AI-scribe session: { voice, apptId, ui } - survives the page re-render after a save
const LANGS = ["Auto", "English", "Hindi", "Hinglish"];

window.addEventListener("hashchange", () => {   // leaving the consultation ends the scribe (mic off, socket closed)
  if (V && !location.hash.startsWith(`#/consult/${V.apptId}`)) { V.voice.end(); V = null; }
});

export async function render(root, args) {
  const id = args[0];
  if (!id) { navigate("#/appointments"); return; }
  root.innerHTML = loading("Opening consultation…");
  let d;
  try { [d, CAT] = await Promise.all([api.get(`/api/appointments/${id}`), CAT ? Promise.resolve(CAT) : api.get("/api/clinical/catalogues")]); }
  catch (e) { root.innerHTML = errorState(e); return; }
  const a = d.appointment, c = d.clinical, p = d.patient;
  if (!c) { root.innerHTML = `<div class="empty">You are not authorised to see this patient's medical records.</div>`; return; }
  const reload = () => render(root, args);
  const editable = ["Patient Arrived", "In Consultation"].includes(a.status);
  root.innerHTML = `<div class="page-head"><div><a href="#/appointments" class="small">${icon("back", 13)} Appointments</a>
      <h1>${esc(a.patient_name)} <span class="muted small mono">${esc(a.patient_id)}</span></h1>
      <div class="sub">${esc(p.gender)}, ${esc(p.age)} y · ${esc(a.appointment_type)} · ${fmtDate(a.appt_date)} ${esc(a.appt_time)} · Reason: <b>${esc(a.reason)}</b> ${pill(a.status)}</div></div>
      <div style="display:flex;gap:8px;align-items:center"><span id="cAct"></span><a class="btn" href="#/patients/${esc(a.patient_id)}">${icon("file", 14)} Full medical history</a></div></div>
    ${c.allergies.length ? `<div class="banner bad"><span>${icon("alert", 16)}</span><div class="grow"><b>Allergies:</b> ${c.allergies.map((x) => `${esc(x.allergen)} (${esc(x.reaction)}, ${esc(x.severity)})`).join("; ")}</div></div>` : ""}
    ${c.intake ? `<div class="banner warn"><span>${icon("info", 16)}</span><div class="grow"><b>Patient-reported at registration (not verified):</b> ${Object.entries(c.intake.reported).filter(([, v]) => v).map(([k, v]) => `${esc(k.replace(/_/g, " "))}: ${esc(v)}`).join(" · ") || "nothing reported"}</div></div>` : ""}
    <div class="grid g2">
      <div>
        <div class="card card-pad"><h2>Relevant history</h2>
          ${c.relevant_conditions.length ? `<div class="small" style="margin:6px 0">Matches today's reason / previous diagnosis:</div>${c.relevant_conditions.map((x) => `<div class="match"><div><b>${esc(x.diagnosis)}</b> <span class="mono tiny">${esc(x.code)}</span><div class="tiny muted">${esc(x.department)} · last ${fmtDate(x.last_visit)} · ${esc(x.visits)} visit(s) · ${esc(x.doctor_name || "")}</div></div></div>`).join("")}`
            : `<div class="small muted" style="margin:6px 0">No previous condition matches today's reason.</div>`}
          <details class="raw" style="margin-top:8px"><summary>All recorded conditions (${c.conditions.length})</summary><div id="cConds"></div></details></div>
        <div class="card card-pad" style="margin-top:14px"><h2>Active medications</h2><div id="cMeds" style="margin-top:6px"></div>
          <details class="raw" style="margin-top:8px"><summary>Previous prescriptions</summary><div id="cRx"></div></details></div>
        <div class="card card-pad" style="margin-top:14px"><h2>Recent lab results</h2><div id="cLabs" style="margin-top:6px"></div></div>
        <div class="card card-pad" style="margin-top:14px"><h2>Recent visits</h2><div id="cVisits" style="margin-top:6px"></div></div>
        ${c.portal_consultations.length ? `<div class="card card-pad" style="margin-top:14px"><h2>Portal consultations</h2><div id="cPortal"></div></div>` : ""}
      </div>
      <div class="card card-pad" id="cForm">${editable ? "" : `<div class="banner info"><span>${icon("info", 16)}</span><div class="grow">${a.status === "Completed" ? "This consultation is completed." : "Mark the patient as arrived to start recording the consultation."}</div></div>`}</div>
    </div>`;
  $("#cAct", root).append(apptActions(a, reload));
  $("#cConds", root).append(table([{ key: "diagnosis", label: "Condition" }, { key: "code", label: "ICD-10" }, { key: "department", label: "Dept" }, { key: "last_visit", label: "Last", render: (r) => fmtDate(r.last_visit) }], c.conditions));
  $("#cMeds", root).append(table([{ key: "medication_name", label: "Medicine", render: (r) => `${esc(r.medication_name)} ${esc(r.strength)}` }, { key: "frequency", label: "Frequency" }, { key: "reason_for_prescription", label: "For" }], c.active_medications, { empty: "No active medication in the records." }));
  $("#cRx", root).append(table([{ key: "start_date", label: "Start", render: (r) => fmtDate(r.start_date) }, { key: "medication_name", label: "Medicine" }, { key: "medication_status", label: "Status" }], c.recent_prescriptions));
  $("#cLabs", root).append(table([{ key: "test_date", label: "Date", render: (r) => fmtDate(r.test_date) }, { key: "parameter", label: "Parameter", render: (r) => `${esc(r.parameter)}<div class="tiny muted">${esc(r.test_name)}</div>` },
    { key: "result_value", label: "Result", render: (r) => `${esc(r.result_value)} ${esc(r.unit)}` }, { key: "abnormal_flag", label: "Flag", render: (r) => flagPill(r.abnormal_flag) }], c.recent_labs, { empty: "No lab results." }));
  $("#cVisits", root).append(table([{ key: "visit_date", label: "Date", render: (r) => fmtDate(r.visit_date) }, { key: "department", label: "Dept" }, { key: "diagnosis", label: "Diagnosis" }], c.recent_visits));
  if (c.portal_consultations.length) $("#cPortal", root).append(...c.portal_consultations.map(consultCard));
  if (editable) consultForm($("#cForm", root), a, reload);
  else {
    if (d.consultations?.length) $("#cForm", root).append(...d.consultations.map(consultCard));
    if (V && V.apptId === a.appointment_id) { const v = V; V = null; setTimeout(() => v.voice.end(), 8000); }   // let it say "saved", then hang up
  }
}

export function consultCard(cn) {
  return h(`<div class="note-card"><div class="small"><b>${esc(cn.consultation_id)}</b> · ${esc(cn.created_at)} · ${esc(cn.doctor_name || cn.doctor_id)} · appointment ${esc(cn.appointment_id)}</div>
    ${cn.notes ? `<div style="margin:6px 0;white-space:pre-wrap">${esc(cn.notes)}</div>` : ""}
    ${cn.diagnoses.map((x) => `<div class="small">${icon("clipboard", 12)} ${esc(x.name)} <span class="mono tiny">${esc(x.code)}</span> · ${esc(x.status)}</div>`).join("")}
    ${cn.prescriptions.map((x) => `<div class="small">${icon("pill", 12)} ${esc(x.medication_name)} ${esc(x.strength)} · ${esc(x.dosage)} · ${esc(x.frequency)} · ${esc(x.duration_days)} days</div>`).join("")}
    ${cn.lab_requests.map((x) => `<div class="small">${icon("flask", 12)} ${esc(x.test_name)} (${esc(x.urgency)}) - ${esc(x.status)}</div>`).join("")}
    ${cn.referral ? `<div class="small">${icon("login", 12)} Referred to ${esc(cn.referral.to_department)} ${esc(cn.referral.to_doctor_name || "")}: ${esc(cn.referral.reason)}</div>` : ""}
    ${cn.follow_up_appointment_id ? `<div class="small">${icon("calendar", 12)} Follow-up <a href="#/appointments/${esc(cn.follow_up_appointment_id)}">${esc(cn.follow_up_appointment_id)}</a></div>` : ""}</div>`);
}

async function consultForm(box, a, reload) {
  const meta = await getMeta();
  const scribe = can("clinical.write");
  box.innerHTML = `<h2>Consultation</h2><div class="small muted" style="margin-bottom:10px">Entries are validated (ICD-10 catalogue, formulary, lab tests, allergies) and saved only after you confirm.</div>
    ${scribe ? `<div class="scribe" id="sBox">
      <div class="scribe-head"><button class="mic" id="sMic" aria-label="Dictate with the AI scribe">${icon("mic", 20)}</button>
        <div class="grow"><div><b>AI scribe</b> <span class="pill muted-pill" id="sStatus">offline</span></div>
          <div class="tiny muted" id="sLbl">Tap the mic and dictate - findings, diagnosis, medicines, tests, referral, follow-up. The form fills in; you confirm before anything is saved.</div>
          <div class="meter" style="margin-top:6px;max-width:220px"><i id="sLvl"></i></div></div>
        <div class="scribe-ctl"><select class="input" id="sLang" style="height:28px">${LANGS.map((l) => `<option>${l}</option>`).join("")}</select>
          <button class="btn sm hidden" id="sStop">${icon("stop", 12)} Stop</button><button class="btn sm" id="sEnd">End</button></div></div>
      <div class="chat-log scribe-log hidden" id="sLog" aria-live="polite"></div>
      <div class="chat-input"><input id="sText" placeholder="Or type, e.g. 'Viral fever. Dolo 650 TDS for 3 days, CBC routine. Review in 1 week.'" autocomplete="off"><button class="btn primary" id="sSend" aria-label="Send">${icon("send", 14)}</button></div>
    </div>` : ""}
    <datalist id="dxList">${CAT.diagnoses.map((x) => `<option value="${esc(x.code)}">${esc(x.name)}</option>`).join("")}</datalist>
    <datalist id="rxList">${CAT.medications.map((x) => `<option value="${esc(x.name)}">${esc(x.generic || "")} ${esc(x.strength || "")}</option>`).join("")}</datalist>
    <datalist id="labList">${CAT.lab_tests.map((x) => `<option value="${esc(x.name)}">${esc(x.code)}</option>`).join("")}</datalist>
    <label class="field">Consultation notes<textarea class="input" id="fNotes" rows="5" placeholder="History, examination, assessment, plan…"></textarea></label>
    <div class="fieldset" style="margin-top:12px"><div class="lg">Diagnoses <button class="btn sm" data-add="dx">${icon("plus", 12)} Add</button></div><div id="fDx"></div></div>
    <div class="fieldset"><div class="lg">Prescriptions <button class="btn sm" data-add="rx">${icon("plus", 12)} Add</button></div><div id="fRx"></div></div>
    <div class="fieldset"><div class="lg">Lab requests <button class="btn sm" data-add="lab">${icon("plus", 12)} Add</button></div><div id="fLab"></div></div>
    <div class="fieldset"><div class="lg">Referral (optional)</div><div class="form-grid">
      <label class="field">To department<select class="input" id="refDept"><option value="">—</option>${CAT.departments.map((x) => `<option>${esc(x)}</option>`).join("")}</select></label>
      <label class="field">To doctor (optional)<select class="input" id="refDoc"><option value="">Any doctor in department</option></select></label>
      <label class="field full">Reason<input class="input" id="refWhy"></label></div></div>
    <div class="fieldset"><div class="lg">Follow-up (optional)</div><div class="form-grid">
      <label class="field">Date<input class="input" type="date" id="fuDate" min="${addDays(a.appt_date, 1)}"></label><div></div></div>
      <div class="slots" id="fuSlots" style="margin-top:8px"></div></div>
    <label style="display:flex;gap:8px;align-items:center;margin:6px 0 12px"><input type="checkbox" id="fDone" checked> Mark the consultation as completed</label>
    <div class="err-msg" id="fErr"></div>
    <button class="btn primary" id="fSave">${icon("check", 14)} Review and save</button>`;
  const dxName = (v) => { const x = CAT.diagnoses.find((d) => d.code.toLowerCase() === (v || "").toLowerCase() || d.name.toLowerCase() === (v || "").toLowerCase()); return x ? x.name : ""; };
  const rowTpl = {
    dx: () => `<div style="margin-bottom:6px"><div class="form-grid"><input class="input" list="dxList" data-k="code" placeholder="ICD-10 code or name"><select class="input" data-k="status"><option>Provisional</option><option>Confirmed</option></select></div><div class="tiny muted" data-hint></div></div>`,
    rx: () => `<div style="display:grid;grid-template-columns:2fr 0.8fr 1fr 1.3fr 0.7fr auto;gap:6px;margin-bottom:6px"><input class="input" list="rxList" data-k="medication_name" placeholder="Medicine">
      <input class="input" data-k="strength" placeholder="Strength"><input class="input" data-k="dosage" placeholder="Dose e.g. 1 tablet"><select class="input" data-k="frequency"><option value="">Frequency…</option>${CAT.frequencies.map((f) => `<option>${f}</option>`).join("")}</select>
      <input class="input" type="number" min="1" max="365" data-k="duration_days" placeholder="Days"><button class="btn sm ghost" data-rm>${icon("x", 12)}</button>
      <input class="input" data-k="instructions" placeholder="Instructions (optional)" style="grid-column:1/-1"></div>`,
    lab: () => `<div class="form-grid" style="margin-bottom:6px"><input class="input" list="labList" data-k="test_name" placeholder="Lab test"><select class="input" data-k="urgency">${CAT.urgency.map((u) => `<option>${u}</option>`).join("")}</select></div>`,
  };
  const hosts = { dx: $("#fDx", box), rx: $("#fRx", box), lab: $("#fLab", box) };
  const addRow = (kind, vals = {}) => {
    const el = h(rowTpl[kind]());
    const rm = el.querySelector("[data-rm]");
    if (rm) rm.onclick = () => { el.remove(); changed(); };
    Object.entries(vals).forEach(([k, v]) => { const i = el.querySelector(`[data-k="${k}"]`); if (i && v != null) i.value = v; });
    const hint = el.querySelector("[data-hint]");
    if (hint) { const upd = () => (hint.textContent = dxName(el.querySelector("[data-k=code]").value)); el.querySelector("[data-k=code]").addEventListener("input", upd); upd(); }
    hosts[kind].append(el);
    return el;
  };
  $$("[data-add]", box).forEach((b) => (b.onclick = () => addRow(b.dataset.add)));
  const fillDocs = (dept, sel = "") => { $("#refDoc", box).innerHTML = `<option value="">Any doctor in department</option>` + meta.doctors.filter((x) => x.department === dept && x.doctor_status === "Active").map((x) => `<option value="${x.doctor_id}" ${x.doctor_id === sel ? "selected" : ""}>${esc(x.doctor_name)}</option>`).join(""); };
  $("#refDept", box).onchange = (e) => fillDocs(e.target.value);
  let fuTime = null;
  const loadSlots = async (day, pick = null) => {
    fuTime = null;
    const host = $("#fuSlots", box);
    host.innerHTML = "";
    if (!day) return;
    const s = await api.get(`/api/availability/${a.doctor_id}/slots`, { day });
    host.innerHTML = s.working ? "" : `<span class="small muted">${esc(s.reason)}</span>`;
    s.slots.forEach((x) => {
      const b = h(`<button class="slot" ${x.available ? "" : "disabled"}>${x.time}</button>`);
      b.onclick = () => { $$(".slot", host).forEach((y) => y.classList.remove("on")); b.classList.add("on"); fuTime = x.time; changed(); };
      if (pick && x.time === pick && x.available) { b.classList.add("on"); fuTime = x.time; }
      host.append(b);
    });
  };
  $("#fuDate", box).onchange = (e) => loadSlots(e.target.value);
  const rows = (host) => [...host.children].map((r) => Object.fromEntries([...r.querySelectorAll("[data-k]")].map((i) => [i.dataset.k, i.value.trim()])));
  const readForm = () => {
    const f = { notes: $("#fNotes", box).value.trim(), diagnoses: rows(hosts.dx).filter((x) => x.code), prescriptions: rows(hosts.rx).filter((x) => x.medication_name),
      lab_requests: rows(hosts.lab).filter((x) => x.test_name), complete: $("#fDone", box).checked };
    if ($("#refDept", box).value) f.referral = { to_department: $("#refDept", box).value, to_doctor_id: $("#refDoc", box).value, reason: $("#refWhy", box).value.trim() };
    if ($("#fuDate", box).value) f.follow_up = { appt_date: $("#fuDate", box).value, appt_time: fuTime || "" };
    return f;
  };
  const fillForm = (st) => {   // the AI scribe's server-side draft -> visible form
    $("#fNotes", box).value = st.notes || "";
    Object.values(hosts).forEach((x) => (x.innerHTML = ""));
    (st.diagnoses || []).forEach((d) => addRow("dx", { code: d.code, status: d.status }));
    (st.prescriptions || []).forEach((m) => addRow("rx", { medication_name: m.medication_name, strength: m.strength, dosage: m.dosage, frequency: m.frequency, duration_days: m.duration_days, instructions: m.instructions }));
    (st.lab_requests || []).forEach((t) => addRow("lab", { test_name: t.test_name, urgency: t.urgency }));
    const r = st.referral || {};
    $("#refDept", box).value = r.to_department || ""; fillDocs(r.to_department || "", r.to_doctor_id || ""); $("#refWhy", box).value = r.reason || "";
    const fu = st.follow_up || {};
    if ($("#fuDate", box).value !== (fu.appt_date || "") || fuTime !== (fu.appt_time || null)) { $("#fuDate", box).value = fu.appt_date || ""; loadSlots(fu.appt_date, fu.appt_time); }
    $("#fDone", box).checked = st.complete !== false;
    box.querySelectorAll(".flash").forEach((e) => e.classList.remove("flash"));
  };
  // ---- confirmation card (manual "Review and save" and the scribe's prepare_consultation share it)
  let modal = null;
  const showCard = (res, fromVoice) => {
    modal?.close();
    modal = openModal({ title: "Confirm consultation record", body: "", onClose: () => (modal = null) });
    modal.body.append(actionCard(res, { onDone: () => { modal?.close(); reload(); }, onEdit: () => modal?.close() }));
    if (!fromVoice) V?.voice.send({ type: "consult_event", event: "prepared", action_id: res.action_id });
  };
  $("#fSave", box).onclick = async () => {
    const body = readForm();
    if (body.follow_up && !body.follow_up.appt_time) { toast("Choose a follow-up time slot", "bad"); return; }
    let res;
    try { res = await api.post(`/api/appointments/${a.appointment_id}/consultation`, body); } catch (e) { toast(e.message, "bad"); return; }
    $("#fErr", box).innerHTML = res.ok ? "" : errorList(res).map(esc).join("<br>");
    if (res.ok) showCard(res, false);
  };
  // ---- doctor's own edits -> the scribe's draft
  const sendPatch = debounce(() => V?.apptId === a.appointment_id && V.voice.send({ type: "consult_patch", form: readForm() }), 600);
  function changed() { sendPatch(); }
  box.addEventListener("change", (e) => { if (!e.target.closest("#sBox")) changed(); });
  if (!scribe) return;

  // ---- AI scribe (Gemini Live, mode "consultation", bound to this appointment on the server)
  const ui = {
    log(el) { const l = $("#sLog", box); l.classList.remove("hidden"); l.append(el); l.scrollTop = l.scrollHeight; },
    sys(t, cls = "") { ui.log(h(`<div class="sysrow ${cls}">${esc(t)}</div>`)); },
    partial: {},
    mic(on) { $("#sMic", box).classList.toggle("on", on); $("#sLbl", box).textContent = on ? "Listening… dictate naturally. Say \"save it\" when done." : "Mic off. Tap to continue dictating, or type below."; if (!on) $("#sLvl", box).style.width = "0"; },
  };
  const TOOL = { patient_context: "Reading patient history", update_consultation: "Updating form", search_catalogue: "Searching catalogue", follow_up_slots: "Checking your free slots", prepare_consultation: "Preparing confirmation" };
  const onStatus = (m) => {
    const p = $("#sStatus", box); if (!p) return;
    p.className = "pill " + (m.state === "live" ? "ok" : m.state === "error" ? "bad" : m.state === "offline" ? "muted-pill" : "warn");
    p.textContent = m.state;
    if (m.state === "offline") ui.mic(false);
  };
  const onEvent = (m) => {
    switch (m.type) {
      case "mic_level": $("#sLvl", box).style.width = Math.min(100, m.rms * 600) + "%"; break;
      case "speaking": $("#sStop", box).classList.toggle("hidden", !m.value); break;
      case "error": ui.sys(m.message, "bad"); break;
      case "transcript": {
        let b = ui.partial[m.role];
        if (!b) { b = h(`<div class="msg ${m.role} partial"><div class="meta">${m.role === "user" ? "Doctor" : "AI scribe"}</div><div class="body"></div></div>`); ui.partial[m.role] = b; ui.log(b); }
        $(".body", b).textContent = m.text;
        if (m.final) { b.classList.remove("partial"); ui.partial[m.role] = null; }
        $("#sLog", box).scrollTop = 1e9;
        break;
      }
      case "tool_call": ui.sys(`${TOOL[m.name] || m.name}…`); break;
      case "consult_form":
        fillForm(m.state);
        if (m.withdrawn && modal) { modal.close(); toast("The entry changed - the confirmation card was withdrawn", "bad"); }
        (m.notes || []).filter((n) => n.ALLERGY_WARNING).forEach((n) => ui.sys("Allergy: " + n.ALLERGY_WARNING, "bad"));
        break;
      case "pending_action": showCard(m.action, true); break;
      case "prepare_failed": $("#fErr", box).innerHTML = errorList(m.result).map(esc).join("<br>"); break;
    }
  };
  const ensure = async () => {
    if (!V || V.apptId !== a.appointment_id) {
      V?.voice.end();
      V = { apptId: a.appointment_id, voice: new VoiceSession({ mode: "consultation", onEvent, onStatus, opts: () => ({ appointment_id: a.appointment_id, language: $("#sLang", box)?.value || "Auto", profile: "noisy" }) }) };
    }
    const fresh = !V.voice.connected;
    await V.voice.connect();
    if (fresh) { const f = readForm(); if (f.notes || f.diagnoses.length || f.prescriptions.length || f.lab_requests.length || f.referral || f.follow_up) V.voice.send({ type: "consult_patch", form: f }); }
  };
  if (V && V.apptId === a.appointment_id) {   // page re-rendered (e.g. after a status change) - keep talking to the same session
    Object.assign(V.voice, { onEvent, onStatus });
    ui.mic(V.voice.micOn); onStatus({ state: V.voice.connected ? "live" : "offline" });
    if (V.voice.connected) V.voice.send({ type: "consult_patch", form: readForm() });
  }
  $("#sMic", box).onclick = async () => {
    try {
      if (V?.voice.micOn) { V.voice.stopMic(); ui.mic(false); return; }
      await ensure(); await V.voice.startMic(); ui.mic(true);
    } catch (e) { toast(e.message || "Microphone blocked", "bad"); }
  };
  const sendText = async () => {
    const t = $("#sText", box).value.trim(); if (!t) return;
    $("#sText", box).value = "";
    try { await ensure(); V.voice.send({ type: "text", text: t }); } catch (e) { toast(e.message, "bad"); }
  };
  $("#sSend", box).onclick = sendText;
  $("#sText", box).addEventListener("keydown", (e) => { if (e.key === "Enter") sendText(); });
  $("#sStop", box).onclick = () => V?.voice.stopResponse();
  $("#sEnd", box).onclick = () => { V?.voice.end(); V = null; ui.mic(false); onStatus({ state: "offline" }); };
  $("#sLang", box).onchange = (e) => V?.voice.send({ type: "set_language", language: e.target.value });
}
