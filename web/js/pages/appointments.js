// Appointments: role-aware list, week calendar, today/arrivals, needs-review, Super Admin overview; detail view; status/reschedule actions.
import { api, getMeta } from "../api.js";
import { chartCard } from "../charts.js";
import { icon } from "../icons.js";
import { navigate } from "../main.js";
import { $, $$, addDays, can, errorState, esc, fmtDate, h, kpiCard, loading, num, openModal, pager, pill, proposeFlow, role, table, toast, todayISO } from "../ui.js";

const STATUSES = ["Pending Confirmation", "Confirmed", "Patient Arrived", "In Consultation", "Completed", "Cancelled", "No Show", "Rescheduled"];
const state = { view: "list", date_from: "", date_to: "", status: "", doctor_id: "", search: "", page: 1, size: 25, flag: "", week: "" };

/** Action buttons for one appointment row, by role and status. */
export function apptActions(r, reload) {
  const box = h(`<div style="display:flex;gap:4px;flex-wrap:wrap;justify-content:flex-end"></div>`);
  const btn = (label, ic, fn, cls = "") => { const b = h(`<button class="btn sm ${cls}">${icon(ic, 13)} ${esc(label)}</button>`); b.onclick = (e) => { e.stopPropagation(); fn(); }; box.append(b); };
  const st = (s, note = "") => proposeFlow(api.post(`/api/appointments/${r.appointment_id}/status`, { status: s, note }), { title: `Confirm: ${s}`, onDone: reload });
  const past = new Date(`${r.appt_date}T${r.appt_time}`) < new Date();
  const R = role();
  if (r.status === "Pending Confirmation" && R !== "doctor") btn("Confirm booking", "check", () => st("Confirmed"), "primary");
  if (["Confirmed", "Pending Confirmation"].includes(r.status)) {
    if (can("appointments.arrival") || R === "doctor") btn("Arrived", "login", () => st("Patient Arrived"), r.appt_date === todayISO() ? "primary" : "");
    if (R !== "doctor") btn("Reschedule", "calendar", () => rescheduleModal(r, reload));
    if (R !== "doctor") btn("Cancel", "x", () => { const note = prompt("Reason for cancellation (optional):") ?? null; if (note !== null) st("Cancelled", note); });
    if (past) btn("No-show", "alert", () => st("No Show"));
  }
  if (R !== "receptionist" && ["Patient Arrived", "In Consultation"].includes(r.status)) btn("Consult", "stethoscope", () => navigate(`#/consult/${r.appointment_id}`), "primary");
  return box;
}

export async function rescheduleModal(r, reload) {
  const meta = await getMeta();
  const admin = role() === "admin";
  const docs = meta.doctors.filter((d) => d.department === r.department && d.doctor_status === "Active");
  const m = openModal({ title: `${admin ? "Reschedule / reassign" : "Reschedule"} ${r.appointment_id}`, body: `
    <div class="small muted" style="margin-bottom:10px">${esc(r.patient_name)} · currently ${esc(r.doctor_name)} on ${fmtDate(r.appt_date)} at ${esc(r.appt_time)}. Rescheduled ${num(r.reschedule_count || 0)} time(s).</div>
    <div class="form-grid"><label class="field">Doctor<select class="input" id="rsDoc" ${admin ? "" : "disabled"}>${docs.map((d) => `<option value="${d.doctor_id}" ${d.doctor_id === r.doctor_id ? "selected" : ""}>${esc(d.doctor_name)}</option>`).join("")}</select></label>
    <label class="field">New date<input class="input" type="date" id="rsDate" min="${todayISO()}" value="${r.appt_date >= todayISO() ? r.appt_date : todayISO()}"></label></div>
    ${admin ? "" : `<div class="tiny muted" style="margin-top:4px">Only the Super Admin can reassign to another doctor.</div>`}
    <div class="field" style="margin-top:12px">Free slots<div class="slots" id="rsSlots"></div></div>
    <label class="field" style="margin-top:10px">Reason (optional)<input class="input" id="rsWhy"></label>`, foot: `<button class="btn" data-x>Close</button><button class="btn primary" id="rsGo" disabled>Review change</button>` });
  let chosen = null;
  const load = async () => {
    const box = $("#rsSlots", m.el);
    box.innerHTML = loading();
    const s = await api.get(`/api/availability/${$("#rsDoc", m.el).value}/slots`, { day: $("#rsDate", m.el).value });
    chosen = null; $("#rsGo", m.el).disabled = true;
    box.innerHTML = s.working ? "" : `<span class="small muted">${esc(s.reason)}</span>`;
    s.slots.forEach((x) => { const b = h(`<button class="slot" ${x.available ? "" : "disabled"} title="${esc(x.reason)}">${x.time}</button>`); b.onclick = () => { $$(".slot", box).forEach((y) => y.classList.remove("on")); b.classList.add("on"); chosen = x.time; $("#rsGo", m.el).disabled = false; }; box.append(b); });
  };
  $("#rsDoc", m.el).onchange = load; $("#rsDate", m.el).onchange = load;
  load();
  $("#rsGo", m.el).onclick = () => { const body = { appt_date: $("#rsDate", m.el).value, appt_time: chosen, reason: $("#rsWhy", m.el).value }; if (admin) body.doctor_id = $("#rsDoc", m.el).value; m.close();
    proposeFlow(api.post(`/api/appointments/${r.appointment_id}/reschedule`, body), { title: "Confirm reschedule", onDone: reload }); };
}

export async function render(root, args, query) {
  if (args[0]) return detail(root, args[0]);
  if (query?.get("flag") === "1") { state.view = "review"; }
  const meta = await getMeta();
  const R = role();
  root.innerHTML = `<div class="page-head"><div><h1>${R === "doctor" ? "My appointments" : "Appointments"}</h1><div class="sub">${R === "doctor" ? "Appointments booked with you. Open one to see the patient's relevant history and record the consultation."
    : "Every booking, status change and reschedule is confirmed before it is saved and recorded in the audit log."}</div></div>
    ${R !== "doctor" ? `<a class="btn primary" href="#/book">${icon("plus", 14)} New appointment</a>` : ""}</div>
    <div class="card" style="padding:0 8px;margin-bottom:14px"><div class="tabs" id="vTabs">${[["list", "List / history"], ["today", R === "doctor" ? "Today's patients" : "Today & arrivals"], ["calendar", "Week calendar"], ["review", "Needs reassignment"], ...(R === "admin" ? [["overview", "Overview & trends"]] : [])]
      .map(([k, l]) => `<button class="tab ${state.view === k ? "on" : ""}" data-k="${k}">${l}</button>`).join("")}</div></div>
    <div class="card filters" id="aF">
      <label class="field">From<input class="input" type="date" name="date_from" value="${state.date_from}"></label>
      <label class="field">To<input class="input" type="date" name="date_to" value="${state.date_to}"></label>
      <label class="field">Status<select class="input" name="status"><option value="">All</option>${STATUSES.map((s) => `<option ${s === state.status ? "selected" : ""}>${s}</option>`).join("")}</select></label>
      ${R !== "doctor" ? `<label class="field">Doctor<select class="input" name="doctor_id" style="max-width:220px"><option value="">All doctors</option>${meta.doctors.filter((d) => d.doctor_status === "Active").map((d) => `<option value="${d.doctor_id}" ${d.doctor_id === state.doctor_id ? "selected" : ""}>${esc(d.doctor_name)} (${esc(d.department)})</option>`).join("")}</select></label>` : ""}
      <label class="field">Search<input class="input" name="search" placeholder="Patient, ID, appointment" value="${esc(state.search)}"></label>
      <button class="btn ghost" id="aClear">Clear</button></div>
    <div id="aBody" style="margin-top:14px"></div>`;
  $$("#vTabs .tab", root).forEach((b) => (b.onclick = () => { state.view = b.dataset.k; state.page = 1; $$("#vTabs .tab", root).forEach((x) => x.classList.toggle("on", x === b)); load(); }));
  $$("#aF [name]", root).forEach((el) => (el.onchange = () => { state[el.name] = el.value; state.page = 1; load(); }));
  $("#aClear", root).onclick = () => { Object.assign(state, { date_from: "", date_to: "", status: "", doctor_id: "", search: "", page: 1 }); render(root, [], null); };
  const load = async () => {
    const body = $("#aBody", root);
    $("#aF", root).classList.toggle("hidden", state.view === "overview");
    body.innerHTML = loading();
    try {
      if (state.view === "overview") return overview(body);
      if (state.view === "calendar") return calendar(body, load);
      const p = { date_from: state.date_from, date_to: state.date_to, status: state.status, doctor_id: state.doctor_id, search: state.search, page: state.page, page_size: state.size };
      if (state.view === "today") { p.date_from = p.date_to = todayISO(); p.page_size = 200; }
      if (state.view === "review") p.flag = "1";
      const r = await api.get("/api/appointments", p);
      body.innerHTML = "";
      body.append(h(`<div class="small muted" style="margin:0 2px 8px">${Object.entries(r.counts).map(([k, v]) => `${pill(k)} ${num(v)}`).join(" &nbsp; ") || "No appointments match."}</div>`));
      const card = h(`<div class="card"></div>`);
      card.append(table(listCols(load), r.rows, { onRow: (x) => navigate(`#/appointments/${x.appointment_id}`), empty: state.view === "review" ? "No appointments need reassignment." : "No appointments match these filters." }));
      $$("tbody tr", card).forEach((tr, i) => tr.lastElementChild.append(apptActions(r.rows[i], load)));
      if (state.view === "list") card.append(pager({ total: r.total, page: r.page, size: r.page_size, onPage: (pg) => { state.page = pg; load(); }, onSize: (s) => { state.size = s; state.page = 1; load(); } }));
      body.append(card);
    } catch (e) { body.innerHTML = errorState(e); }
  };
  load();
}

const listCols = () => [
  { key: "appointment_id", label: "ID", render: (r) => `<span class="mono">${esc(r.appointment_id)}</span><div class="tiny muted">${esc(r.booking_source)}</div>` },
  { key: "appt_date", label: "When", render: (r) => `<b>${fmtDate(r.appt_date)}</b><div class="tiny muted">${esc(r.appt_time)} · ${num(r.duration_min)} min</div>` },
  { key: "patient_name", label: "Patient", render: (r) => `${esc(r.patient_name)}<div class="tiny muted">${esc(r.patient_id)}</div>` },
  ...(role() !== "doctor" ? [{ key: "doctor_name", label: "Doctor", render: (r) => `${esc(r.doctor_name)}<div class="tiny muted">${esc(r.department)}</div>` }] : []),
  { key: "reason", label: "Reason", render: (r) => `${esc(r.reason)}<div class="tiny muted">${esc(r.appointment_type)}${r.previous_diagnosis ? ` · prev: ${esc(r.previous_diagnosis)}` : ""}</div>` },
  { key: "status", label: "Status", render: (r) => pill(r.status) + (r.review_flag && ["Confirmed", "Pending Confirmation"].includes(r.status) ? `<div class="tiny" style="color:var(--warn)">${icon("alert", 11)} ${esc(r.review_reason || "Needs review")}</div>` : "") },
  { key: "actions", label: "", render: () => "" },
];

async function calendar(body, reload) {
  const start = state.week || (() => { const d = new Date(); const dow = (d.getDay() + 6) % 7; return addDays(todayISO(), -dow); })();
  state.week = start;
  const end = addDays(start, 6);
  const r = await api.get("/api/appointments", { date_from: start, date_to: end, doctor_id: state.doctor_id, status: state.status, search: state.search, page_size: 200 });
  body.innerHTML = `<div style="display:flex;gap:8px;align-items:center;margin-bottom:10px"><button class="btn sm" id="wPrev">‹ Previous week</button><b>${fmtDate(start)} – ${fmtDate(end)}</b>
    <button class="btn sm" id="wNext">Next week ›</button><button class="btn sm ghost" id="wToday">This week</button><span class="small muted">${num(r.total)} appointments</span></div><div class="cal" id="cal"></div>`;
  const cal = $("#cal", body);
  for (let i = 0; i < 7; i++) {
    const d = addDays(start, i);
    const evs = r.rows.filter((x) => x.appt_date === d).sort((a, b) => a.appt_time.localeCompare(b.appt_time));
    const col = h(`<div class="day ${d === todayISO() ? "today" : ""}"><h4><span>${new Date(d + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}</span><span class="muted">${evs.length}</span></h4></div>`);
    evs.forEach((x) => { const e = h(`<div class="ev ${x.status.replace(/\s+/g, "-")}" title="${esc(x.status)} · ${esc(x.reason)}"><b>${esc(x.appt_time)}</b> ${esc(x.patient_name)}<div class="tiny muted">${role() === "doctor" ? esc(x.appointment_type) : esc(x.doctor_name)}</div></div>`); e.onclick = () => navigate(`#/appointments/${x.appointment_id}`); col.append(e); });
    cal.append(col);
  }
  $("#wPrev", body).onclick = () => { state.week = addDays(start, -7); reload(); };
  $("#wNext", body).onclick = () => { state.week = addDays(start, 7); reload(); };
  $("#wToday", body).onclick = () => { state.week = ""; reload(); };
}

async function overview(body) {
  const [o, s] = await Promise.all([api.get("/api/appointments/overview"), api.get("/api/appointments/stats")]);
  body.innerHTML = `<div class="kpis">${kpiCard({ label: "All appointments", value: num(o.total), icon: "calendar" })}${kpiCard({ label: "Today", value: num(s.today), icon: "clock", tone: "teal" })}
    ${kpiCard({ label: "Upcoming", value: num(s.upcoming), icon: "list" })}${kpiCard({ label: "Completed", value: num(s.completed), icon: "check", tone: "ok" })}
    ${kpiCard({ label: "Cancelled / no-show", value: `${num(s.cancelled)} / ${num(s.no_show)}`, icon: "x", tone: "bad" })}
    ${kpiCard({ label: "Scheduling conflicts", value: num(o.conflicts.length + o.double_booked_slots.length), icon: "alert", tone: o.conflicts.length ? "warn" : "ok", sub: "Flagged for reassignment + double-booked slots" })}</div>
    <div class="grid g2" style="margin-top:16px" id="ovCharts"></div>
    <div class="card" style="margin-top:16px"><div class="card-head"><h2>Scheduling conflicts</h2></div><div class="card-body" id="ovConf"></div></div>`;
  const g = $("#ovCharts", body);
  const spec = (id, title, pairs, horizontal = true) => ({ id, title, type: "bar", horizontal, labels: pairs.map((p) => p[0]), datasets: [{ label: "Appointments", data: pairs.map((p) => p[1]) }], definition: "Portal appointments excluding cancelled and rescheduled entries." });
  g.append(chartCard({ ...spec("trend", "Appointments per day", [], false), type: "line", labels: o.trend.labels, datasets: [{ label: "Appointments", data: o.trend.data }] }));
  g.append(chartCard(spec("dept", "Department-wise appointments", o.by_department)));
  g.append(chartCard(spec("doc", "Doctor-wise appointments (top 12)", o.by_doctor)));
  g.append(chartCard({ ...spec("status", "By status", o.by_status, false), type: "doughnut", definition: "All portal appointments including cancelled and rescheduled." }));
  $("#ovConf", body).append(table([{ key: "appointment_id", label: "Appointment" }, { key: "doctor_name", label: "Doctor" }, { key: "appt_date", label: "Date" }, { key: "appt_time", label: "Time" },
    { key: "status", label: "Status", render: (r) => pill(r.status) }], o.conflicts, { onRow: (r) => navigate(`#/appointments/${r.appointment_id}`), empty: "No conflicts: no booked appointment falls on a doctor's leave or outside availability." }));
}

async function detail(root, id) {
  root.innerHTML = loading();
  let d;
  try { d = await api.get(`/api/appointments/${id}`); } catch (e) { root.innerHTML = errorState(e); return; }
  const a = d.appointment;
  const reload = () => detail(root, id);
  root.innerHTML = `<div class="page-head"><div><a href="#/appointments" class="small">${icon("back", 13)} Appointments</a><h1>Appointment ${esc(a.appointment_id)}</h1>
    <div class="sub">${esc(a.patient_name)} (${esc(a.patient_id)}) with ${esc(a.doctor_name)} · ${fmtDate(a.appt_date)} ${esc(a.appt_time)}</div></div><div id="dAct"></div></div>
    ${a.review_flag && ["Confirmed", "Pending Confirmation"].includes(a.status) ? `<div class="banner warn"><span>${icon("alert", 16)}</span><div class="grow"><b>Needs reassignment:</b> ${esc(a.review_reason || "")}. The appointment was not deleted; reschedule or reassign it.</div></div>` : ""}
    <div class="grid g2"><div class="card card-pad"><h2>Details</h2><div class="small" style="display:grid;grid-template-columns:170px 1fr;gap:5px 10px;margin-top:10px">
      ${[["Status", pill(a.status)], ["Patient", `<a href="#/patients/${esc(a.patient_id)}">${esc(a.patient_name)} (${esc(a.patient_id)})</a>`], ["Doctor", `${esc(a.doctor_name)} · ${esc(a.department)}`],
         ["Date / time", `${fmtDate(a.appt_date)} ${esc(a.appt_time)} (${num(a.duration_min)} min)`], ["Type", esc(a.appointment_type)], ["Reason for visit", esc(a.reason)],
         ["Previous diagnosis", a.previous_diagnosis ? `${esc(a.previous_diagnosis)} (${esc(a.previous_diagnosis_code)})` : "–"], ["Why this doctor", esc(a.allocation_reason || "–")],
         ["Booking source", esc(a.booking_source)], ["Created", `${esc(a.created_at)} by ${esc(a.created_by)} (${esc(a.created_by_role)})`], ["Confirmed", esc(a.confirmed_at || "–")],
         ["Arrived", esc(a.arrived_at || "–")], ["Completed", esc(a.completed_at || "–")], ["Rescheduled from", a.rescheduled_from ? `<a href="#/appointments/${esc(a.rescheduled_from)}">${esc(a.rescheduled_from)}</a>` : "–"],
         ["Notes", esc(a.notes || "–")]].map(([k, v]) => `<span class="muted">${k}</span><span>${v}</span>`).join("")}</div></div>
      <div class="card card-pad"><h2>Patient's appointment history</h2><div id="dHist" style="margin-top:8px"></div>
        ${d.clinical ? `<div style="margin-top:14px"><a class="btn primary" href="#/consult/${esc(a.appointment_id)}">${icon("stethoscope", 14)} Open consultation workspace</a></div>` : `<div class="small muted" style="margin-top:12px">${icon("shield", 13)} Medical records are visible only to the treating doctor and the Super Admin.</div>`}</div></div>`;
  $("#dAct", root).append(apptActions(a, reload));
  $("#dHist", root).append(table([{ key: "appointment_id", label: "ID" }, { key: "appt_date", label: "Date", render: (r) => `${fmtDate(r.appt_date)} ${esc(r.appt_time)}` },
    { key: "doctor_name", label: "Doctor" }, { key: "status", label: "Status", render: (r) => pill(r.status) }], d.history, { onRow: (r) => navigate(`#/appointments/${r.appointment_id}`) }));
  void toast;
}
