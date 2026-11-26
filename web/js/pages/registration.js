// AI Patient Registration Assistant: voice conversation (Gemini Live) + a synchronised registration form,
// returning-patient identification, explainable doctor allocation and a final confirmation screen.
import { api } from "../api.js";
import { patientContext, renderAllocation, showMatches, identifyPanel } from "../booking.js";
import { icon } from "../icons.js";
import { navigate } from "../main.js";
import { $, $$, actionCard, debounce, errorList, esc, fmtDate, h, loading, markErrors, showEmergency, todayISO, toast } from "../ui.js";
import { VoiceSession } from "../voice.js";

const LANGS = ["Auto", "English", "Hindi", "Hinglish", "Marathi"];
const VISIT = ["reason_for_visit", "preferred_department", "preferred_doctor", "preferred_date", "preferred_time"];
let R = null;   // page state

export async function render(root) {
  const o = await api.get("/api/registration/options");
  R = { root, o, mode: "new", ctx: null, alloc: null, sel: null, voice: null, partial: {}, done: null };
  root.innerHTML = `<div class="page-head"><div><h1>AI Patient Registration</h1><div class="sub">The assistant asks the patient one question at a time (English, Hindi, Hinglish) and fills the form. You can type or correct anything; nothing is saved until you click <b>Confirm Registration</b>.</div></div>
    <button class="btn" id="rNext">${icon("user-plus", 14)} Next patient</button></div>
    <div class="reg">
      <div class="card voice">
        <div class="voice-hero"><button class="mic" id="rMic" aria-label="Start voice registration">${icon("mic", 26)}</button>
          <div class="small" id="rMicLbl">Tap to start the voice assistant</div><div style="width:140px"><div class="meter"><i id="rLvl"></i></div></div>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;justify-content:center"><span class="pill muted-pill" id="rStatus">offline</span>
            <select class="input" id="rLang" style="height:28px">${LANGS.map((l) => `<option>${l}</option>`).join("")}</select>
            <button class="btn sm hidden" id="rStop">${icon("stop", 12)} Stop</button><button class="btn sm" id="rEnd">End</button></div></div>
        <div class="chat-log" id="rLog" aria-live="polite"><div class="sysrow">Use headphones at the desk so the assistant does not hear itself.</div></div>
        <div class="chat-input"><input id="rText" placeholder="Type what the patient says…" autocomplete="off"><button class="btn primary" id="rSend">${icon("send", 14)}</button></div>
      </div>
      <div>
        <div class="card" style="padding:0 8px;margin-bottom:14px"><div class="tabs"><button class="tab on" data-m="new">New patient</button><button class="tab" data-m="existing">Returning patient</button></div></div>
        <div id="rExisting" class="hidden"></div>
        <form id="rForm" autocomplete="off">${formHtml(o)}</form>
        <div class="fieldset" id="rVisitBox"><div class="lg">Reason for visit & appointment</div>
          <div class="form-grid">
            <label class="field full">Reason for visit (patient's words)<input class="input" name="reason_for_visit" form="rForm" placeholder="e.g. chest discomfort since two days"></label>
            <label class="field">Preferred department<select class="input" name="preferred_department" form="rForm"><option value="">Decide from the reason</option>${o.departments.map((d) => `<option>${esc(d)}</option>`).join("")}</select></label>
            <label class="field">Preferred doctor (optional)<input class="input" name="preferred_doctor" form="rForm" placeholder="Name or DOC ID"></label>
            <label class="field">Preferred date<input class="input" type="date" name="preferred_date" form="rForm" min="${todayISO()}" value="${todayISO()}"></label>
            <label class="field">Preferred time<input class="input" type="time" name="preferred_time" form="rForm"></label></div>
          <button class="btn" type="button" id="rFind" style="margin-top:10px">${icon("search", 14)} Find doctor & slot</button>
          <div id="rAlloc" style="margin-top:12px"></div></div>
        <div class="fieldset" id="rDup" style="display:none"></div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><button class="btn primary" id="rReview" type="button">${icon("check", 14)} Review &amp; confirm</button>
          <label class="small" style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="rWithAppt" checked> Book the selected appointment too</label>
          <span class="small muted" id="rMissing"></span></div>
        <div id="rConfirm" style="margin-top:14px"></div>
      </div>
    </div>`;
  wire();
}

function formHtml(o) {
  const inp = (n, l, attrs = "", req = false) => `<label class="field"><span class="${req ? "req" : ""}">${l}</span><input class="input" name="${n}" ${attrs}></label>`;
  const sel = (n, l, opts, req = false, empty = "—") => `<label class="field"><span class="${req ? "req" : ""}">${l}</span><select class="input" name="${n}"><option value="">${empty}</option>${opts.map((x) => `<option>${esc(x)}</option>`).join("")}</select></label>`;
  return `<div class="fieldset"><div class="lg">Personal information</div><div class="form-grid">
      ${inp("first_name", "First name", "", true)}${inp("last_name", "Last name", "", true)}
      ${inp("date_of_birth", "Date of birth", `type="date" max="${todayISO()}"`, true)}${sel("gender", "Gender", o.genders, true)}
      ${sel("blood_group", "Blood group", o.blood_groups, false, "Not provided")}${sel("marital_status", "Marital status", o.marital)}
      ${inp("occupation", "Occupation")}${sel("preferred_language", "Preferred language", o.languages)}</div></div>
    <div class="fieldset"><div class="lg">Contact & address</div><div class="form-grid">
      ${inp("phone_number", "Mobile number", 'inputmode="tel" placeholder="10-digit mobile"', true)}${inp("email", "Email", 'type="email"')}
      <label class="field full">Address<input class="input" name="address_line" placeholder="House, street, area"></label>
      ${inp("city", "City", "", true)}<label class="field"><span class="req">State</span><input class="input" name="state" list="stList"><datalist id="stList">${o.states.map((s) => `<option>${esc(s)}</option>`).join("")}</datalist></label>
      ${inp("postal_code", "PIN code", 'inputmode="numeric" maxlength="6"')}${inp("emergency_contact", "Emergency contact", 'placeholder="Name (relation) - phone"')}
      <label class="field">Insurance provider<input class="input" name="insurance_provider" list="insList"><datalist id="insList">${o.insurers.map((s) => `<option>${esc(s)}</option>`).join("")}</datalist></label>
      ${inp("insurance_policy_id", "Insurance policy ID")}</div></div>
    <div class="fieldset"><div class="lg"><span>Medical information <span class="reported-tag">patient-reported · not verified</span></span><span class="tiny muted">optional</span></div><div class="form-grid">
      ${inp("known_conditions", "Existing conditions / previous diagnoses")}${inp("allergies", "Allergies")}${inp("current_medications", "Current medications")}
      ${inp("previous_surgeries", "Previous surgeries")}<label class="field full">Other relevant history<input class="input" name="medical_history_notes"></label></div></div>`;
}

function formValues(onlyPatient = false) {
  const f = $("#rForm", R.root);
  const out = {};
  $$("[name]", R.root).forEach((el) => { if (el.form === f || el.closest("#rForm")) { if (!onlyPatient || !VISIT.includes(el.name)) out[el.name] = el.value.trim(); } });
  return out;
}

function setField(name, value, flash = true) {
  const el = R.root.querySelector(`[name="${name}"]`);
  if (!el || value === undefined || value === null) return;
  if (el.tagName === "SELECT" && value && ![...el.options].some((o) => o.value === value)) el.append(new Option(value, value));
  if (el.value === String(value)) return;
  el.value = value;
  if (flash) { el.classList.add("filled"); setTimeout(() => el.classList.remove("filled"), 1800); }
}

function setMode(m) {
  R.mode = m;
  $$(".tabs .tab[data-m]", R.root).forEach((t) => t.classList.toggle("on", t.dataset.m === m));
  $("#rForm", R.root).classList.toggle("hidden", m === "existing");
  $("#rExisting", R.root).classList.toggle("hidden", m !== "existing");
  $("#rWithAppt", R.root).parentElement.classList.toggle("hidden", m === "existing");
  if (m === "existing" && !R.ctx && !$("#rExisting", R.root).innerHTML) identifyPanel($("#rExisting", R.root), { onVerified: verified, onNew: () => { setMode("new"); R.voice?.send({ type: "reg_event", event: "new_patient" }); } });
}

function verified(ctx, fromVoice = false) {
  R.ctx = ctx;
  setMode("existing");
  const host = $("#rExisting", R.root);
  host.innerHTML = "";
  const c = patientContext(ctx);
  const ch = h(`<button class="btn sm ghost" type="button">Change</button>`);
  ch.onclick = () => { R.ctx = null; host.innerHTML = ""; setMode("existing"); };
  c.querySelector(".lg").append(ch);
  host.append(c);
  if (!fromVoice) R.voice?.send({ type: "reg_event", event: "verified", patient_id: ctx.patient.patient_id });
}

function selectSlot(s, fromVoice = false) {
  R.sel = s;
  renderAllocation($("#rAlloc", R.root), R.alloc, (x) => selectSlot(x), R.sel);
  if (!fromVoice) R.voice?.send({ type: "reg_event", event: "slot", doctor_id: s.doctor_id, date: s.appt_date, time: s.appt_time, allocation_reason: s.allocation_reason });
}

const validate = debounce(async () => {
  if (R.mode !== "new") return;
  const v = formValues(true);
  if (!Object.values(v).some(Boolean)) { $("#rMissing", R.root).textContent = ""; $("#rDup", R.root).style.display = "none"; return; }
  const r = await api.post("/api/registration/validate", { fields: v }).catch(() => null);
  if (!r) return;
  $("#rMissing", R.root).textContent = r.missing.length ? `Still needed: ${r.missing.map((m) => m.label).join(", ")}` : (Object.keys(r.errors).length ? "Please fix the highlighted fields" : "Required details complete");
  markErrors($("#rForm", R.root), { errors: r.errors });
  const dup = $("#rDup", R.root);
  const list = [...r.duplicates.exact.map((d) => ({ ...d, match: "same name and date of birth - ALREADY REGISTERED" })), ...r.duplicates.possible];
  dup.style.display = list.length ? "" : "none";
  dup.innerHTML = list.length ? `<div class="lg" style="color:var(--${r.duplicates.exact.length ? "bad" : "warn"})">${icon("alert", 14)} ${r.duplicates.exact.length ? "This person is already registered - do not create a duplicate" : "Possible existing records (same mobile / email - could be family)"}</div>
    ${list.map((d) => `<div class="match"><div><b>${esc(d.name)}</b> <span class="mono small">${esc(d.patient_id)}</span><div class="tiny muted">${esc(d.gender)} · ${esc(d.age)} y · ${esc(d.city)} · ${esc(d.phone)} · ${esc(d.match)}</div></div><button class="btn sm" type="button" data-use="${esc(d.patient_id)}">Use returning-patient flow</button></div>`).join("")}` : "";
  $$("[data-use]", dup).forEach((b) => (b.onclick = () => { setMode("existing"); $("#idPid", R.root).value = b.dataset.use; $("#idGo", R.root).click(); }));
}, 600);

const patchVoice = debounce((fields) => R.voice?.send({ type: "form_patch", fields }), 700);
let pendingPatch = {};

function wire() {
  const root = R.root;
  $$(".tabs .tab[data-m]", root).forEach((t) => (t.onclick = () => setMode(t.dataset.m)));
  root.addEventListener("change", (e) => {
    const el = e.target;
    if (!el.name || !(el.closest("#rForm") || el.getAttribute("form") === "rForm")) return;
    pendingPatch[el.name] = el.value.trim();
    patchVoice({ ...pendingPatch });
    pendingPatch = {};
    validate();
  });
  $("#rMic", root).onclick = toggleMic;
  $("#rSend", root).onclick = sendText;
  $("#rText", root).addEventListener("keydown", (e) => { if (e.key === "Enter") sendText(); });
  $("#rEnd", root).onclick = () => { R.voice?.end(); micUi(false); };
  $("#rStop", root).onclick = () => R.voice?.stopResponse();
  $("#rLang", root).onchange = (e) => R.voice?.send({ type: "set_language", language: e.target.value });
  $("#rNext", root).onclick = () => { R.voice?.send({ type: "reg_event", event: "reset" }); const v = R.voice; render(root).then(() => { R.voice = v; if (v) { v.onEvent = onVoiceEvent; v.onStatus = onStatus; micUi(v.micOn); } }); };
  $("#rFind", root).onclick = findDoctor;
  $("#rReview", root).onclick = review;
}

function micUi(on) {
  $("#rMic", R.root).classList.toggle("on", on);
  $("#rMicLbl", R.root).textContent = on ? "Listening… speak naturally" : "Tap to start the voice assistant";
  if (!on) $("#rLvl", R.root).style.width = "0";
}

function onStatus(m) {
  const p = $("#rStatus", R.root);
  p.className = "pill " + (m.state === "live" ? "ok" : m.state === "error" ? "bad" : m.state === "offline" ? "muted-pill" : "warn");
  p.textContent = m.state === "live" ? "live" : m.state;
  if (m.state === "offline") micUi(false);
}

async function ensureVoice() {
  if (!R.voice) R.voice = new VoiceSession({ mode: "registration", onEvent: onVoiceEvent, onStatus, opts: () => ({ language: $("#rLang", R.root).value, profile: "noisy" }) });
  await R.voice.connect();
  // seed the assistant with what is already on the form
  const v = formValues();
  if (Object.values(v).some(Boolean)) R.voice.send({ type: "form_patch", fields: v });
}

async function toggleMic() {
  try {
    if (R.voice?.micOn) { R.voice.stopMic(); micUi(false); return; }
    await ensureVoice();
    await R.voice.startMic();
    micUi(true);
  } catch (e) { toast(e.message || "Microphone blocked", "bad"); }
}

async function sendText() {
  const t = $("#rText", R.root).value.trim();
  if (!t) return;
  $("#rText", R.root).value = "";
  try { await ensureVoice(); R.voice.send({ type: "text", text: t }); } catch (e) { toast(e.message, "bad"); }
}

function log(el) { const l = $("#rLog", R.root); l.append(el); l.scrollTop = l.scrollHeight; }
const sys = (t, cls = "") => log(h(`<div class="sysrow ${cls}">${esc(t)}</div>`));
const TOOL = { update_registration_form: "Updating form", identify_patient: "Searching patient records", verify_patient: "Verifying identity", recommend_doctor: "Finding doctor & slot",
  choose_slot: "Selecting slot", check_doctor_availability: "Checking availability", prepare_confirmation: "Preparing confirmation", hospital_policy: "Hospital policy" };

function onVoiceEvent(m) {
  switch (m.type) {
    case "mic_level": $("#rLvl", R.root).style.width = Math.min(100, m.rms * 600) + "%"; break;
    case "speaking": $("#rStop", R.root).classList.toggle("hidden", !m.value); break;
    case "error": sys(m.message, "bad"); break;
    case "transcript": {
      let b = R.partial[m.role];
      if (!b) { b = h(`<div class="msg ${m.role} partial"><div class="meta">${m.role === "user" ? "Patient / desk" : "Aarogya Saathi"}</div><div class="body"></div></div>`); R.partial[m.role] = b; log(b); }
      $(".body", b).textContent = m.text;
      if (m.final) { b.classList.remove("partial"); R.partial[m.role] = null; }
      $("#rLog", R.root).scrollTop = 1e9;
      break;
    }
    case "tool_call": sys(`${TOOL[m.name] || m.name}…`); break;
    case "form_update":
      if (m.switched) {   // a different person: start from an empty form
        $$("[name]", R.root).forEach((el) => { if (el.closest("#rForm") || el.getAttribute("form") === "rForm") el.value = el.name === "preferred_date" ? todayISO() : ""; });
        R.ctx = null; R.alloc = null; R.sel = null;
        $("#rExisting", R.root).innerHTML = ""; $("#rAlloc", R.root).innerHTML = ""; $("#rConfirm", R.root).innerHTML = "";
        sys("Different person - the form was cleared and a new registration started");
      }
      if (m.patient_type === "new" && R.mode !== "new") { R.ctx = null; $("#rExisting", R.root).innerHTML = ""; setMode("new"); }
      Object.entries(m.fields || {}).forEach(([k, v]) => setField(k, v));
      Object.entries(m.visit || {}).forEach(([k, v]) => setField(k, v));
      validate();
      break;
    case "identify_result":
      setMode("existing");
      if (!$("#idRes", R.root)) identifyPanel($("#rExisting", R.root), { onVerified: verified });
      showMatches($("#idRes", R.root), m, verified);
      break;
    case "patient_verified": verified(m.context, true); break;
    case "verify_failed": sys("Identity not verified - details did not match", "bad"); break;
    case "allocation":
      R.alloc = m.result;
      Object.entries(m.visit || {}).forEach(([k, v]) => setField(k, v));
      if (m.result?.status === "emergency") showEmergency(m.result);
      R.sel = m.selected;
      renderAllocation($("#rAlloc", R.root), R.alloc, (x) => selectSlot(x), R.sel);
      break;
    case "slot_selected": R.sel = m.selected; renderAllocation($("#rAlloc", R.root), R.alloc, (x) => selectSlot(x), R.sel); break;
    case "pending_action": showCard(m.action, true); break;
    case "prepare_failed": $("#rMissing", R.root).textContent = errorList(m.result).join(" · "); break;
    case "turn_complete": break;
  }
}

async function findDoctor() {
  const v = formValues();
  if (!v.reason_for_visit) { toast("Enter the reason for the visit first", "bad"); return; }
  $("#rAlloc", R.root).innerHTML = loading("Checking departments, doctors and free slots…");
  const body = { reason: v.reason_for_visit, department: v.preferred_department, preferred_date: v.preferred_date, preferred_time: v.preferred_time };
  if (R.mode === "existing" && R.ctx) body.patient_id = R.ctx.patient.patient_id; else body.date_of_birth = v.date_of_birth;
  R.alloc = await api.post("/api/allocation/recommend", body).catch((e) => ({ ok: false, error: e.message }));
  R.sel = null;
  if (R.alloc.ok && R.alloc.recommendation) {
    const rc = R.alloc.recommendation;
    selectSlot({ doctor_id: rc.doctor.doctor_id, doctor_name: rc.doctor.doctor_name, department: rc.doctor.department, appt_date: rc.date, appt_time: rc.time, allocation_reason: R.alloc.reason,
      follow_up_code: R.alloc.matched_condition?.code || "", previous_diagnosis: R.alloc.matched_condition?.diagnosis || "", visit_type: R.alloc.visit_type });
  } else renderAllocation($("#rAlloc", R.root), R.alloc, (x) => selectSlot(x), null);
}

async function review() {
  const v = formValues();
  let res;
  if (R.mode === "existing") {
    if (!R.ctx) { toast("Identify and verify the returning patient first", "bad"); return; }
    if (!R.sel) { toast("Choose a doctor and slot first", "bad"); return; }
    res = await api.post("/api/appointments", { patient_id: R.ctx.patient.patient_id, doctor_id: R.sel.doctor_id, appt_date: R.sel.appt_date, appt_time: R.sel.appt_time,
      reason: v.reason_for_visit, appointment_type: R.sel.visit_type || "New consultation", previous_diagnosis_code: R.sel.follow_up_code || "",
      previous_diagnosis: R.sel.previous_diagnosis || "", allocation_reason: R.sel.allocation_reason }).catch((e) => ({ ok: false, error: e.message }));
  } else {
    const withAppt = $("#rWithAppt", R.root).checked;
    if (withAppt && !R.sel) { toast("Find a doctor & slot first, or untick 'Book the selected appointment'", "bad"); return; }
    res = await api.post("/api/registration", { fields: formValues(true), appointment: withAppt ? { ...R.sel, reason: v.reason_for_visit } : null }).catch((e) => ({ ok: false, error: e.message }));
    markErrors($("#rForm", R.root), res);
  }
  if (!res.ok) {
    if (res.emergency) showEmergency(res.emergency);
    $("#rConfirm", R.root).innerHTML = `<div class="banner bad"><span>${icon("alert", 16)}</span><div class="grow">${errorList(res).map(esc).join("<br>")}</div></div>`;
    return;
  }
  showCard(res, false);
}

function showCard(a, fromVoice) {
  const box = $("#rConfirm", R.root);
  box.innerHTML = "";
  box.append(actionCard(a, {
    onDone: (r) => success(r),
    onEdit: () => { box.innerHTML = `<div class="banner info"><span>${icon("edit", 16)}</span><div class="grow">Edit the form, then click Review &amp; confirm again.</div></div>`; $("#rForm [name]", R.root)?.focus(); },
  }));
  if (!fromVoice) R.voice?.send({ type: "reg_event", event: "prepared", action_id: a.action_id });
  box.scrollIntoView({ behavior: "smooth", block: "center" });
}

function success(r) {
  const box = $("#rConfirm", R.root);
  const card = box.querySelector("[data-action]");
  if (card) R.voice?.send({ type: "reg_event", event: "confirmed", action_id: card.dataset.action });
  const pid = r.patient_id || R.ctx?.patient.patient_id;
  const ap = r.appointment || (r.appointment_id ? { doctor_name: r.doctor_name, appt_date: r.appt_date, appt_time: r.appt_time, department: r.department } : null);
  box.append(h(`<div class="banner ok" style="margin-top:12px"><span>${icon("check", 18)}</span><div class="grow"><b>${r.operation === "registered" ? `Registered - Patient ID ${esc(r.patient_id)}` : "Appointment booked"}</b>
    ${ap ? `<div>Appointment <b>${esc(r.appointment_id)}</b>: ${esc(ap.doctor_name)} (${esc(ap.department || "")}) on ${fmtDate(ap.appt_date)} at ${esc(ap.appt_time)}. The doctor has been notified.</div>` : "<div>No appointment was booked.</div>"}
    <div style="margin-top:6px;display:flex;gap:8px">${pid ? `<a class="btn sm" href="#/patients/${esc(pid)}">Open patient</a>` : ""}${r.appointment_id ? `<a class="btn sm" href="#/appointments/${esc(r.appointment_id)}">Open appointment</a>` : ""}</div></div></div>`));
  void navigate;
}
