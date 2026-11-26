// New appointment for a registered patient: identify -> verify -> reason -> explainable recommendation -> confirm.
import { api, getMeta } from "../api.js";
import { identifyPanel, manualPicker, patientContext, renderAllocation } from "../booking.js";
import { icon } from "../icons.js";
import { navigate } from "../main.js";
import { $, esc, fmtDate, h, loading, proposeFlow, todayISO, toast } from "../ui.js";

export async function render(root, args, query) {
  const meta = await getMeta();
  const st = { ctx: null, alloc: null, sel: null };
  root.innerHTML = `<div class="page-head"><div><h1>New appointment</h1><div class="sub">For registered patients. New patients: use <a href="#/register">AI Patient Registration</a>.</div></div></div>
    <div class="grid g2"><div><div id="bId"></div><div id="bCtx"></div>
      <div class="fieldset hidden" id="bVisit"><div class="lg">Reason for visit</div>
        <div class="form-grid">
          <label class="field full"><span class="req">What brings the patient in today? (in their words)</span><input class="input" id="bReason" placeholder="e.g. diabetes follow-up, chest discomfort"></label>
          <label class="field">Follow-up of a previous condition?<select class="input" id="bFu"><option value="">No - new problem / not sure</option></select></label>
          <label class="field">Department (optional)<select class="input" id="bDept"><option value="">Decide from the reason</option>${meta.departments.map((d) => `<option>${esc(d)}</option>`).join("")}</select></label>
          <label class="field">Preferred date<input class="input" type="date" id="bDate" min="${todayISO()}" value="${todayISO()}"></label>
          <label class="field">Preferred time<input class="input" type="time" id="bTime"></label></div>
        <button class="btn primary" style="margin-top:12px" id="bFind">${icon("search", 14)} Recommend doctor & slot</button></div></div>
      <div><div class="card card-pad"><h2>Doctor & slot</h2><div id="bAlloc" style="margin-top:10px"><div class="empty">Verify the patient and enter the reason for the visit.</div></div>
        <div id="bSel" style="margin-top:12px"></div></div></div></div>`;
  const showSel = () => {
    const box = $("#bSel", root);
    if (!st.sel) { box.innerHTML = ""; return; }
    box.innerHTML = `<div class="confirm-card"><div class="t">Selected: ${esc(st.sel.doctor_name)} · ${fmtDate(st.sel.appt_date)} ${esc(st.sel.appt_time)}</div><div class="small">${esc(st.sel.department)} · ${esc(st.sel.allocation_reason || "")}</div>
      <div class="row"><button class="btn primary sm" id="bBook">${icon("check", 14)} Review & book</button></div></div>`;
    $("#bBook", box).onclick = () => proposeFlow(api.post("/api/appointments", {
      patient_id: st.ctx.patient.patient_id, doctor_id: st.sel.doctor_id, appt_date: st.sel.appt_date, appt_time: st.sel.appt_time, reason: $("#bReason", root).value,
      appointment_type: st.sel.visit_type || (st.sel.follow_up_code ? "Follow-up" : "New consultation"), previous_diagnosis_code: st.sel.follow_up_code || "",
      previous_diagnosis: st.sel.previous_diagnosis || "", allocation_reason: st.sel.allocation_reason }), { title: "Confirm appointment", onDone: (r) => navigate(`#/appointments/${r.appointment_id}`) });
  };
  const onSelect = (s) => { st.sel = s; renderAllocation($("#bAlloc", root), st.alloc, onSelect, st.sel); showSel(); };
  const verified = (ctx) => {
    st.ctx = ctx;
    $("#bId", root).innerHTML = "";
    const c = patientContext(ctx);
    const ch = h(`<button class="btn sm ghost">Change patient</button>`); ch.onclick = () => render(root, args, query);
    c.querySelector(".lg").append(ch);
    $("#bCtx", root).replaceChildren(c);
    $("#bFu", root).innerHTML = `<option value="">No - new problem / not sure</option>` + ctx.previous_conditions.map((x) => `<option value="${esc(x.code)}">${esc(x.diagnosis)} (${esc(x.department)})</option>`).join("");
    $("#bVisit", root).classList.remove("hidden");
    if (query?.get("doctor")) {
      $("#bAlloc", root).innerHTML = `<div class="small muted" style="margin-bottom:6px">Booking with the doctor you selected:</div><div data-m></div>`;
      manualPicker($("[data-m]", root), "", (s) => { st.sel = s; showSel(); }, query.get("doctor"));
    }
  };
  identifyPanel($("#bId", root), { onVerified: verified, onNew: () => navigate("#/register") });
  $("#bFind", root).onclick = async () => {
    const reason = $("#bReason", root).value.trim();
    if (!reason && !$("#bFu", root).value) { toast("Enter the reason for the visit", "bad"); return; }
    $("#bAlloc", root).innerHTML = loading("Checking previous doctors, specializations and free slots…");
    st.alloc = await api.post("/api/allocation/recommend", { patient_id: st.ctx.patient.patient_id, reason: reason || $("#bFu", root).selectedOptions[0].text,
      follow_up_code: $("#bFu", root).value, department: $("#bDept", root).value, preferred_date: $("#bDate", root).value, preferred_time: $("#bTime", root).value }).catch((e) => ({ ok: false, error: e.message }));
    st.sel = null;
    if (st.alloc.ok && st.alloc.recommendation) { const rc = st.alloc.recommendation; onSelect({ doctor_id: rc.doctor.doctor_id, doctor_name: rc.doctor.doctor_name, department: rc.doctor.department,
      appt_date: rc.date, appt_time: rc.time, allocation_reason: st.alloc.reason, follow_up_code: st.alloc.matched_condition?.code || "", previous_diagnosis: st.alloc.matched_condition?.diagnosis || "", visit_type: st.alloc.visit_type }); }
    else { renderAllocation($("#bAlloc", root), st.alloc, onSelect, null); showSel(); }
  };
  const pre = query?.get("patient");
  if (pre) { $("#idPid", root).value = pre; }
}
