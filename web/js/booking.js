// Shared booking widgets: identify & verify a returning patient, show an explainable doctor recommendation, pick a slot.
import { api, getMeta } from "./api.js";
import { icon } from "./icons.js";
import { $, $$, esc, fmtDate, h, loading, todayISO, toast } from "./ui.js";

/** Returning-patient search (masked results) + verification with a second factor. */
export function identifyPanel(host, { onVerified, onNew }) {
  host.innerHTML = `<div class="fieldset"><div class="lg">Have you visited our hospital before? <span class="small muted">Search, then verify identity</span></div>
    <div class="form-grid">
      <label class="field">Patient ID<input class="input" id="idPid" placeholder="PAT000123"></label>
      <label class="field">Registered mobile<input class="input" id="idMob" placeholder="10-digit mobile" inputmode="tel"></label>
      <label class="field">Full name<input class="input" id="idName" placeholder="First and last name"></label>
      <label class="field">Date of birth (with name)<input class="input" type="date" id="idDob" max="${todayISO()}"></label></div>
    <div style="display:flex;gap:8px;margin-top:10px"><button class="btn primary sm" id="idGo">${icon("search", 13)} Search</button>${onNew ? `<button class="btn sm" id="idNew">${icon("user-plus", 13)} New patient instead</button>` : ""}</div>
    <div id="idRes" style="margin-top:10px"></div></div>`;
  const res = $("#idRes", host);
  $("#idGo", host).onclick = async () => {
    const body = { patient_id: $("#idPid", host).value.trim(), mobile: $("#idMob", host).value.trim(), name: $("#idName", host).value.trim(), date_of_birth: $("#idDob", host).value };
    res.innerHTML = loading("Searching…");
    const r = await api.post("/api/registration/identify", body).catch((e) => ({ ok: false, error: e.message }));
    showMatches(res, r, onVerified);
  };
  if (onNew) $("#idNew", host).onclick = onNew;
}

export function showMatches(res, r, onVerified) {
  if (!r.ok) { res.innerHTML = `<div class="err-msg">${esc(r.error)}</div>`; return; }
  res.innerHTML = `<div class="small ${r.matches.length > 1 ? "" : "muted"}" style="margin-bottom:6px">${esc(r.message)}</div>`;
  r.matches.forEach((m) => {
    const row = h(`<div class="match"><div><b>${esc(m.name)}</b> <span class="mono small">${esc(m.patient_id)}</span><div class="tiny muted">${esc(m.gender)} · ${esc(m.age)} y · ${esc(m.city)} · ${esc(m.phone)} · ${esc(m.status)}</div></div>
      <div style="display:flex;gap:6px;align-items:center"><select class="input" style="height:28px" data-f><option value="dob">Date of birth</option><option value="mobile">Mobile</option></select>
      <input class="input" style="height:28px;width:150px" data-v placeholder="Ask the patient" type="date"><button class="btn sm primary" data-go>Verify</button></div></div>`);
    const f = $("[data-f]", row), v = $("[data-v]", row);
    f.onchange = () => { v.type = f.value === "dob" ? "date" : "tel"; v.value = ""; };
    $("[data-go]", row).onclick = async () => {
      const body = { patient_id: m.patient_id, [f.value === "dob" ? "date_of_birth" : "mobile"]: v.value };
      const out = await api.post("/api/registration/verify", body).catch((e) => ({ ok: false, error: e.message }));
      if (out.verified) { toast(`Identity verified: ${out.patient.name}`, "ok"); onVerified(out); }
      else toast(out.message || out.error || "Details do not match", "bad");
    };
    res.append(row);
  });
}

export function patientContext(ctx) {
  const p = ctx.patient;
  return h(`<div class="fieldset"><div class="lg"><span>${icon("check", 14)} Verified: ${esc(p.name)} <span class="mono small">${esc(p.patient_id)}</span></span><span class="small muted">${esc(p.gender)} · ${esc(p.age)} y · ${esc(p.city)}</span></div>
    <div class="small muted" style="margin-bottom:6px">${esc(ctx.note)}</div>
    ${ctx.previous_conditions.length ? `<div class="small"><b>Previous conditions</b></div>${ctx.previous_conditions.slice(0, 8).map((c) => `<div class="small">• ${esc(c.diagnosis)} <span class="mono tiny">${esc(c.code)}</span> - ${esc(c.department)}, last ${fmtDate(c.last_visit)}, ${esc(c.doctor_name || "")}${c.doctor_status && c.doctor_status !== "Active" ? ` (${esc(c.doctor_status)})` : ""}</div>`).join("")}` : `<div class="small muted">No previous diagnoses recorded.</div>`}
    ${ctx.appointments.length ? `<div class="small" style="margin-top:6px"><b>Appointments</b> ${ctx.appointments.slice(0, 4).map((a) => `${esc(a.appt_date)} ${esc(a.doctor_name)} (${esc(a.status)})`).join(" · ")}</div>` : ""}</div>`);
}

/** Render an allocation result; calls onSelect({doctor_id, doctor_name, department, appt_date, appt_time, allocation_reason, ...}). */
export function renderAllocation(host, r, onSelect, selected = null) {
  host.innerHTML = "";
  if (!r) return;
  if (!r.ok) { host.innerHTML = `<div class="err-msg">${esc(r.error)}</div>`; return; }
  if (r.status === "emergency") {
    host.append(h(`<div class="rec-card emergency"><div class="t">${icon("alert", 16)} Possible emergency - send to the Emergency Department now</div><p class="small">${esc(r.message)}</p>
      <ul class="steps-list">${r.protocol.map((x) => `<li>${esc(x)}</li>`).join("")}</ul><div class="small">Emergency: <b>${esc(r.contacts.emergency_department)}</b> · Ambulance: <b>${esc(r.contacts.ambulance)}</b></div></div>`));
    return;
  }
  const rec = r.recommendation;
  const sel = (doc, date, time, why) => onSelect({ doctor_id: doc.doctor_id, doctor_name: doc.doctor_name, department: doc.department, appt_date: date, appt_time: time,
    allocation_reason: why, follow_up_code: r.matched_condition?.code || "", previous_diagnosis: r.matched_condition?.diagnosis || "", visit_type: r.visit_type });
  const isSel = (id, d, t) => selected && selected.doctor_id === id && selected.appt_date === d && selected.appt_time === t;
  const card = h(`<div class="rec-card">
    <div class="small muted">${esc(r.visit_type)} · Department for assessment: <b>${esc(r.department)}</b></div>
    ${rec ? `<div class="t" style="margin-top:4px">${esc(rec.doctor.doctor_name)} · ${new Date(rec.date + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })} at ${esc(rec.time)}</div>
      <div class="small">${esc(rec.doctor.specialization)} · fee ₹${esc(rec.doctor.consultation_fee)}</div>` : `<div class="t" style="margin-top:4px">No suitable slot found</div>`}
    <div class="small" style="margin-top:6px"><b>Why:</b> ${esc(r.reason || r.manual_message)}</div>
    <div class="small muted" style="margin-top:2px">${esc(r.route.explanation)}</div>
    ${r.steps.length ? `<ul class="steps-list">${r.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}
    ${r.status === "alternative_date" ? `<div class="banner warn" style="margin:8px 0 0">No slot on the requested date - showing the earliest alternative.</div>` : ""}
    ${r.status === "manual" ? `<div style="margin-top:8px"><button class="btn sm" data-esc>${icon("alert", 13)} Notify Super Admin for manual scheduling</button></div>` : ""}
    <div class="tiny muted" style="margin-top:6px">${esc(r.disclaimer)}</div>
    ${rec ? `<div style="margin-top:10px"><button class="btn sm ${isSel(rec.doctor.doctor_id, rec.date, rec.time) ? "primary" : ""}" data-rec>${isSel(rec.doctor.doctor_id, rec.date, rec.time) ? `${icon("check", 13)} Selected` : "Select this appointment"}</button></div>` : ""}</div>`);
  if (rec) $("[data-rec]", card).onclick = () => sel(rec.doctor, rec.date, rec.time, r.reason);
  const escBtn = card.querySelector("[data-esc]");
  if (escBtn) escBtn.onclick = async () => { await api.post("/api/appointments/escalate", { summary: `${r.department}: ${r.manual_message}` }); toast("Super Admin notified", "ok"); escBtn.disabled = true; };
  host.append(card);
  if (r.alternatives.length) {
    host.append(h(`<div class="small" style="margin:12px 0 6px"><b>Other options</b> (choose another doctor or time)</div>`));
    r.alternatives.forEach((a) => {
      const opts = [];
      if (a.slot_on_date) opts.push({ date: r.requested.date, time: a.slot_on_date });
      a.next_available.forEach((n) => opts.push({ date: n.date, time: n.time }));
      const row = h(`<div class="alt"><div><b>${esc(a.doctor.doctor_name)}</b> <span class="small muted">${esc(a.doctor.specialization)} · ₹${esc(a.doctor.consultation_fee)}</span>
        <div class="tiny muted">${esc(a.why)}${a.blocked ? ` · ${esc(a.blocked)}` : ""}</div></div><div class="slots"></div></div>`);
      opts.forEach((o) => {
        const b = h(`<button class="slot ${isSel(a.doctor.doctor_id, o.date, o.time) ? "on" : ""}">${o.date === r.requested.date ? "" : fmtDate(o.date) + " "}${o.time}</button>`);
        b.onclick = () => sel(a.doctor, o.date, o.time, `Chosen alternative: ${a.doctor.doctor_name} (${a.doctor.specialization}). ${a.why}`);
        $(".slots", row).append(b);
      });
      if (!opts.length) $(".slots", row).append(h(`<span class="tiny muted">No free slot in the next 2 weeks</span>`));
      host.append(row);
    });
  }
  const manual = h(`<details class="raw" style="margin-top:10px"><summary>Pick any doctor and time manually</summary><div style="margin-top:8px" data-m></div></details>`);
  manual.addEventListener("toggle", () => { if (manual.open && !manual.dataset.done) { manual.dataset.done = 1; manualPicker($("[data-m]", manual), r.department, (s) => onSelect({ ...s, visit_type: r.visit_type, follow_up_code: r.matched_condition?.code || "", previous_diagnosis: r.matched_condition?.diagnosis || "" })); } });
  host.append(manual);
}

export async function manualPicker(host, department, onSelect, preselectDoctor = "") {
  const meta = await getMeta();
  host.innerHTML = `<div class="form-grid"><label class="field">Department<select class="input" data-d>${meta.departments.map((d) => `<option ${d === department ? "selected" : ""}>${esc(d)}</option>`).join("")}</select></label>
    <label class="field">Doctor<select class="input" data-doc></select></label><label class="field">Date<input class="input" type="date" data-date min="${todayISO()}" value="${todayISO()}"></label></div>
    <div class="slots" data-s style="margin-top:8px"></div>`;
  const fill = () => {
    const docs = meta.doctors.filter((d) => d.department === $("[data-d]", host).value && d.doctor_status === "Active");
    $("[data-doc]", host).innerHTML = docs.map((d) => `<option value="${d.doctor_id}" ${d.doctor_id === preselectDoctor ? "selected" : ""}>${esc(d.doctor_name)}</option>`).join("");
    slots();
  };
  const slots = async () => {
    const did = $("[data-doc]", host).value, box = $("[data-s]", host);
    if (!did) { box.innerHTML = `<span class="small muted">No active doctor in this department.</span>`; return; }
    const s = await api.get(`/api/availability/${did}/slots`, { day: $("[data-date]", host).value });
    box.innerHTML = s.working ? "" : `<span class="small muted">${esc(s.reason)}</span>`;
    s.slots.forEach((x) => {
      const b = h(`<button class="slot" ${x.available ? "" : "disabled"} title="${esc(x.reason)}">${x.time}</button>`);
      b.onclick = () => { $$(".slot", box).forEach((y) => y.classList.remove("on")); b.classList.add("on");
        const d = meta.doctors.find((y) => y.doctor_id === did);
        onSelect({ doctor_id: did, doctor_name: d.doctor_name, department: d.department, appt_date: $("[data-date]", host).value, appt_time: x.time, allocation_reason: `Chosen manually: ${d.doctor_name}.` }); };
      box.append(b);
    });
  };
  if (preselectDoctor) { const d = meta.doctors.find((y) => y.doctor_id === preselectDoctor); if (d) $("[data-d]", host).value = d.department; }
  $("[data-d]", host).onchange = fill; $("[data-doc]", host).onchange = slots; $("[data-date]", host).onchange = slots;
  fill();
}
