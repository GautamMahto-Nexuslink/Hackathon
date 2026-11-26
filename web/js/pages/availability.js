// Doctor availability: board for reception / admin, and availability + leave management (own for doctors, any for Super Admin).
import { api, getMeta } from "../api.js";
import { icon } from "../icons.js";
import { navigate } from "../main.js";
import { $, $$, errorState, esc, fmtDate, h, loading, num, pill, proposeFlow, role, session, table, todayISO } from "../ui.js";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export async function render(root, args) {
  if (role() === "doctor") return manage(root, session.user.doctor_id);
  if (args[0]) return manage(root, args[0]);
  return board(root);
}

async function board(root) {
  const meta = await getMeta();
  root.innerHTML = `<div class="page-head"><div><h1>Doctor availability</h1><div class="sub">OPD hours from the doctor records plus availability changes, leave, booked appointments and operation-theatre sessions.</div></div></div>
    <div class="card filters"><label class="field">Date<input class="input" type="date" id="bDate" value="${todayISO()}" min="${todayISO()}"></label>
      <label class="field">Department<select class="input" id="bDept"><option value="">All departments</option>${meta.departments.map((d) => `<option>${esc(d)}</option>`).join("")}</select></label>
      <label class="field">Show<select class="input" id="bShow"><option value="">All doctors</option><option value="w">Working that day</option><option value="f">With free slots</option></select></label></div>
    <div class="card" style="margin-top:14px" id="bBody"></div>`;
  const load = async () => {
    const body = $("#bBody", root);
    body.innerHTML = loading();
    try {
      const r = await api.get("/api/availability/board", { day: $("#bDate", root).value, department: $("#bDept", root).value });
      const show = $("#bShow", root).value;
      const rows = r.doctors.filter((d) => (show === "w" ? d.working : show === "f" ? d.free > 0 : true));
      body.innerHTML = "";
      body.append(table([{ key: "doctor_name", label: "Doctor", render: (d) => `<b>${esc(d.doctor_name)}</b><div class="tiny muted">${esc(d.doctor_id)} · ${esc(d.specialization)}</div>` },
        { key: "department", label: "Department" }, { key: "working", label: "On " + fmtDate(r.date), render: (d) => (d.working ? pill("Working", "ok") : `${pill("Off", "muted-pill")}<div class="tiny muted">${esc(d.note)}</div>`) },
        { key: "free", label: "Free", num: true }, { key: "booked", label: "Booked", num: true },
        { key: "next_free", label: "Next free slot", render: (d) => (d.next_free ? `<b>${esc(d.next_free)}</b>` : d.next_day ? `${fmtDate(d.next_day.date)} ${esc(d.next_day.time)}` : "–") },
        { key: "consultation_fee", label: "Fee", render: (d) => `₹${esc(d.consultation_fee)}` }, { key: "a", label: "", render: () => "" }],
      rows, { onRow: (d) => navigate(`#/availability/${d.doctor_id}`), empty: "No doctors match." }));
      if (role() !== "admin") $$("tbody tr", body).forEach((tr, i) => { const b = h(`<a class="btn sm" href="#/book?doctor=${rows[i].doctor_id}">${icon("plus", 12)} Book</a>`); b.onclick = (e) => e.stopPropagation(); tr.lastElementChild.append(b); });
    } catch (e) { body.innerHTML = errorState(e); }
  };
  ["#bDate", "#bDept", "#bShow"].forEach((s) => ($(s, root).onchange = load));
  load();
}

async function manage(root, doctorId) {
  root.innerHTML = loading();
  let d;
  try { d = await api.get(`/api/availability/${doctorId}`); } catch (e) { root.innerHTML = errorState(e); return; }
  const av = d.availability, edit = d.editable;
  const reload = () => manage(root, doctorId);
  root.innerHTML = `<div class="page-head"><div>${role() !== "doctor" ? `<a class="small" href="#/availability">${icon("back", 13)} Availability board</a>` : ""}
      <h1>${role() === "doctor" ? "My availability" : esc(av.doctor_name)}</h1><div class="sub">${esc(av.specialization)} · ${esc(av.department)} · ${esc(av.doctor_id)} · ${pill(av.doctor_status)} · source: ${esc(av.source)}</div></div>
      ${role() === "receptionist" ? `<a class="btn primary" href="#/book?doctor=${esc(doctorId)}">${icon("plus", 14)} Book with this doctor</a>` : ""}</div>
    ${!av.accepting ? `<div class="banner warn"><span>${icon("alert", 16)}</span><div class="grow">Not accepting new appointments${av.note ? `: ${esc(av.note)}` : ""}.</div></div>` : ""}
    <div class="grid g2">
      <div class="card card-pad"><h2>Working hours</h2>
        <form id="avForm" style="margin-top:10px">
          <div class="field">Working days<div class="days">${DAYS.map((x) => `<label><input type="checkbox" name="wd" value="${x}" ${av.working_days.includes(x) ? "checked" : ""} ${edit ? "" : "disabled"}> ${x}</label>`).join("")}</div></div>
          <div class="form-grid" style="margin-top:10px">
            <label class="field">Consultation start<input class="input" type="time" name="start_time" value="${esc(av.start_time)}" ${edit ? "" : "disabled"}></label>
            <label class="field">Consultation end<input class="input" type="time" name="end_time" value="${esc(av.end_time)}" ${edit ? "" : "disabled"}></label>
            <label class="field">Break start<input class="input" type="time" name="break_start" value="${esc(av.break_start)}" ${edit ? "" : "disabled"}></label>
            <label class="field">Break end<input class="input" type="time" name="break_end" value="${esc(av.break_end)}" ${edit ? "" : "disabled"}></label>
            <label class="field">Evening session (optional)<input class="input" name="evening" placeholder="17:00-19:00" value="${esc(av.evening)}" ${edit ? "" : "disabled"}></label>
            <label class="field">Slot length<select class="input" name="slot_minutes" ${edit ? "" : "disabled"}>${[10, 15, 20, 30, 45, 60].map((m) => `<option ${m === av.slot_minutes ? "selected" : ""}>${m}</option>`).join("")}</select></label>
            <label class="field full" style="flex-direction:row;align-items:center;gap:8px"><input type="checkbox" name="accepting" ${av.accepting ? "checked" : ""} ${edit ? "" : "disabled"}> Accepting appointments (switch off to mark yourself unavailable)</label>
            <label class="field full">Note<input class="input" name="note" value="${esc(av.note)}" placeholder="e.g. attending a conference" ${edit ? "" : "disabled"}></label>
          </div>
          ${edit ? `<button class="btn primary" style="margin-top:12px" type="submit">Review changes</button><div class="tiny muted" style="margin-top:6px">Booked appointments that fall outside the new hours are never deleted: they are flagged for reassignment.</div>` : ""}
        </form></div>
      <div class="card card-pad"><h2>Leave</h2>
        ${edit ? `<form id="lvForm" class="form-grid" style="margin-top:10px"><label class="field">From<input class="input" type="date" name="date_from" min="${todayISO()}" required></label>
          <label class="field">To<input class="input" type="date" name="date_to" min="${todayISO()}" required></label><label class="field full">Reason<input class="input" name="reason" placeholder="Leave, conference, training…"></label>
          <div class="full"><button class="btn" type="submit">${icon("calendar", 14)} Apply leave</button></div></form>` : ""}
        <div id="lvList" style="margin-top:12px"></div>
        <h2 style="margin-top:18px">Next 14 days</h2><div id="wk" style="margin-top:8px"></div></div>
    </div>
    <div class="card card-pad" style="margin-top:16px"><div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><h2>Slots on</h2><input class="input" type="date" id="sDay" value="${todayISO()}" min="${todayISO()}" style="width:170px">
      <span class="small muted" id="sSum"></span></div><div class="slots" id="sSlots" style="margin-top:10px"></div>
      <div class="tiny muted" style="margin-top:6px">Struck-through slots are booked, in a break, in the operation theatre or already past. Overlapping bookings are impossible.</div></div>`;
  $("#lvList", root).append(table([{ key: "date_from", label: "From", render: (l) => fmtDate(l.date_from) }, { key: "date_to", label: "To", render: (l) => fmtDate(l.date_to) }, { key: "reason", label: "Reason" },
    { key: "x", label: "", render: () => "" }], d.leaves, { empty: "No upcoming leave." }));
  if (edit) $$("#lvList tbody tr", root).forEach((tr, i) => { const b = h(`<button class="btn sm">Cancel leave</button>`); b.onclick = () => proposeFlow(api.del(`/api/availability/leave/${d.leaves[i].leave_id}`), { onDone: reload }); tr.lastElementChild.append(b); });
  $("#wk", root).append(table([{ key: "date", label: "Date", render: (w) => new Date(w.date + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" }) },
    { key: "working", label: "", render: (w) => (w.working ? pill("Working", "ok") : `<span class="small muted">${esc(w.reason)}</span>`) }, { key: "free", label: "Free", num: true }, { key: "booked", label: "Booked", num: true }], d.week));
  const slots = async () => {
    const s = await api.get(`/api/availability/${doctorId}/slots`, { day: $("#sDay", root).value });
    const box = $("#sSlots", root);
    box.innerHTML = s.working ? "" : `<span class="small muted">${esc(s.reason)}</span>`;
    $("#sSum", root).textContent = s.working ? `${num(s.free)} free · ${num(s.booked)} booked · ${s.slot_minutes}-minute slots` : "";
    s.slots.forEach((x) => box.append(h(`<button class="slot" ${x.available ? "" : "disabled"} title="${esc(x.reason || "free")}">${x.time}</button>`)));
  };
  $("#sDay", root).onchange = slots;
  slots();
  if (edit) {
    $("#avForm", root).onsubmit = (e) => {
      e.preventDefault();
      const f = e.target;
      const body = { working_days: [...f.querySelectorAll('[name="wd"]:checked')].map((x) => x.value), start_time: f.start_time.value, end_time: f.end_time.value,
        break_start: f.break_start.value, break_end: f.break_end.value, evening: f.evening.value, slot_minutes: +f.slot_minutes.value, accepting: f.accepting.checked, note: f.note.value };
      proposeFlow(api.put(`/api/availability/${doctorId}`, body), { title: "Confirm availability change", onDone: reload });
    };
    $("#lvForm", root).onsubmit = (e) => {
      e.preventDefault();
      const f = e.target;
      proposeFlow(api.post(`/api/availability/${doctorId}/leave`, { date_from: f.date_from.value, date_to: f.date_to.value, reason: f.reason.value }), { title: "Confirm leave", onDone: reload });
    };
  }
}
