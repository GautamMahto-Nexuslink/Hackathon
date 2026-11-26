// Personal dashboards: Doctor (own appointments, patients, availability) and Receptionist (today's desk).
import { api } from "../api.js";
import { icon } from "../icons.js";
import { navigate } from "../main.js";
import { $, esc, fmtDate, h, kpiCard, loading, num, pill, role, session, table } from "../ui.js";
import { apptActions } from "./appointments.js";

export async function render(root) {
  root.innerHTML = loading();
  if (role() === "doctor") return doctorHome(root);
  return receptionHome(root);
}

const apptCols = (withDoctor) => [
  { key: "appt_time", label: "Time", render: (r) => `<b>${esc(r.appt_time)}</b><div class="tiny muted">${esc(fmtDate(r.appt_date))}</div>` },
  { key: "patient_name", label: "Patient", render: (r) => `${esc(r.patient_name)}<div class="tiny muted">${esc(r.patient_id)}</div>` },
  ...(withDoctor ? [{ key: "doctor_name", label: "Doctor", render: (r) => `${esc(r.doctor_name)}<div class="tiny muted">${esc(r.department)}</div>` }] : []),
  { key: "reason", label: "Reason", render: (r) => `${esc(r.reason)}<div class="tiny muted">${esc(r.appointment_type)}</div>` },
  { key: "status", label: "Status", render: (r) => pill(r.status) + (r.review_flag ? ` <span class="pill warn" title="${esc(r.review_reason || "")}">Review</span>` : "") },
];

async function doctorHome(root) {
  const d = await api.get("/api/home/doctor");
  const s = d.stats, av = d.availability_today;
  root.innerHTML = `<div class="page-head"><div><h1>Good ${new Date().getHours() < 12 ? "morning" : new Date().getHours() < 17 ? "afternoon" : "evening"}, ${esc(session.user.full_name)}</h1>
    <div class="sub">${esc(d.doctor.specialization)} · ${esc(d.doctor.department)} · ${esc(d.doctor.doctor_id)}</div></div>
    <div style="display:flex;gap:8px"><a class="btn" href="#/availability">${icon("clock", 14)} My availability</a><a class="btn primary" href="#/appointments">${icon("calendar", 14)} My appointments</a></div></div>
    ${session.user.email_verified ? "" : `<div class="banner info"><span>${icon("info", 16)}</span><div class="grow">Your email is <b>pending verification</b> (no e-mail service is configured in this installation).</div></div>`}
    <div class="kpis">
      ${kpiCard({ label: "Appointments today", value: num(s.today), icon: "calendar", sub: `${num(s.today_waiting)} waiting / in consultation` })}
      ${kpiCard({ label: "Upcoming appointments", value: num(s.upcoming), icon: "clock", tone: "teal", sub: `${num(s.pending_confirmation)} pending confirmation` })}
      ${kpiCard({ label: "Completed", value: num(s.completed), icon: "check", tone: "ok", sub: "Portal appointments" })}
      ${kpiCard({ label: "Cancelled / no-show", value: `${num(s.cancelled)} / ${num(s.no_show)}`, icon: "x", tone: "bad" })}
      ${kpiCard({ label: "Assigned patients", value: num(d.assigned_patients), icon: "users", sub: `${num(d.primary_patients)} as primary doctor · access policy: treating relationship`, title: "Primary-doctor patients, patients you treated in the hospital records, and patients with an appointment with you." })}
      ${kpiCard({ label: "Pending consultations", value: num(s.pending_consultations), icon: "stethoscope", tone: "warn", sub: "Arrived or in consultation" })}
      ${kpiCard({ label: "Availability today", value: av.working ? (av.accepting ? "Available" : "Not accepting") : "Off", icon: "activity", tone: av.working ? "ok" : "bad",
                  sub: av.working ? `${esc(av.hours)} · ${num(av.free)} free / ${num(av.booked)} booked slots` : esc(av.reason) })}
    </div>
    ${d.leaves.length ? `<div class="banner warn" style="margin-top:14px"><span>${icon("calendar", 16)}</span><div class="grow">Leave: ${d.leaves.map((l) => `${esc(l.date_from)} → ${esc(l.date_to)} (${esc(l.reason || "leave")})`).join(", ")}</div></div>` : ""}
    <div class="grid g2" style="margin-top:16px">
      <div class="card"><div class="card-head"><h2>Today's patients</h2><span class="small muted">${fmtDate(new Date().toISOString().slice(0, 10))}</span></div><div class="card-body" id="today"></div></div>
      <div class="card"><div class="card-head"><h2>Upcoming consultations</h2></div><div class="card-body" id="upcoming"></div></div>
    </div>
    <div class="small muted" style="margin-top:12px">In the historical records you have ${num(d.history_stats.consultations)} consultations with ${num(d.history_stats.patients_seen)} patients (synthetic data).</div>`;
  const open = (r) => navigate(`#/consult/${r.appointment_id}`);
  $("#today", root).append(table([...apptCols(false), { key: "x", label: "", render: () => `<span class="small" style="color:var(--primary)">Open →</span>` }], d.today, { onRow: open, empty: "No appointments today." }));
  $("#upcoming", root).append(table(apptCols(false), d.upcoming, { onRow: open, empty: "No upcoming appointments." }));
}

async function receptionHome(root) {
  const d = await api.get("/api/home/reception");
  const s = d.stats;
  root.innerHTML = `<div class="page-head"><div><h1>Reception desk</h1><div class="sub">${new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" })} · ${num(d.doctors_working_today)} OPD doctors working today</div></div>
    <div style="display:flex;gap:8px"><a class="btn primary" href="#/register">${icon("mic", 14)} AI patient registration</a><a class="btn" href="#/book">${icon("plus", 14)} New appointment</a></div></div>
    <div class="kpis">
      ${kpiCard({ label: "Today's appointments", value: num(s.today), icon: "calendar" })}
      ${kpiCard({ label: "Arrived today", value: num(s.arrived_today), icon: "login", tone: "teal" })}
      ${kpiCard({ label: "Pending confirmations", value: num(s.pending_confirmation), icon: "clock", tone: "warn" })}
      ${kpiCard({ label: "Upcoming", value: num(s.upcoming), icon: "list" })}
      ${kpiCard({ label: "Need reassignment", value: num(s.needs_review), icon: "alert", tone: s.needs_review ? "bad" : "ok", sub: "Doctor on leave / unavailable" })}
      ${kpiCard({ label: "Registered today", value: num(d.registered_today), icon: "user-plus", tone: "ok", sub: `My totals: ${num(d.my_activity.registrations)} registrations · ${num(d.my_activity.bookings)} bookings` })}
    </div>
    <div class="grid g2" style="margin-top:16px">
      <div class="card span-all"><div class="card-head"><h2>Today's appointments & arrivals</h2><a class="small" href="#/appointments">All appointments →</a></div><div class="card-body" id="today"></div></div>
      <div class="card"><div class="card-head"><h2>Pending confirmations</h2></div><div class="card-body" id="pending"></div></div>
      <div class="card"><div class="card-head"><h2>Flagged for reassignment</h2></div><div class="card-body" id="flagged"></div></div>
      <div class="card span-all"><div class="card-head"><h2>Doctors available now</h2><a class="small" href="#/availability">Availability board →</a></div><div class="card-body" id="avail"></div></div>
    </div>`;
  const reload = () => render(root);
  const act = (r) => apptActions(r, reload);
  $("#today", root).append(table([...apptCols(true), { key: "a", label: "", render: () => "" }], d.today, { empty: "No appointments today." }));
  $("#today tbody", root)?.querySelectorAll("tr").forEach((tr, i) => tr.lastElementChild.append(act(d.today[i])));
  $("#pending", root).append(table(apptCols(true), d.pending, { onRow: (r) => navigate(`#/appointments/${r.appointment_id}`), empty: "Nothing to confirm." }));
  $("#flagged", root).append(table(apptCols(true), d.flagged, { onRow: (r) => navigate(`#/appointments/${r.appointment_id}`), empty: "No appointments need reassignment." }));
  $("#avail", root).append(table([{ key: "doctor_name", label: "Doctor", render: (r) => `<b>${esc(r.doctor_name)}</b><div class="tiny muted">${esc(r.specialization)}</div>` },
    { key: "department", label: "Department" }, { key: "free", label: "Free slots", num: true }, { key: "booked", label: "Booked", num: true },
    { key: "next_free", label: "Next free", render: (r) => `<b>${esc(r.next_free || "–")}</b>` }, { key: "consultation_fee", label: "Fee", render: (r) => `₹${esc(r.consultation_fee)}` }],
  d.available_now, { onRow: (r) => navigate(`#/book?doctor=${r.doctor_id}`), empty: "No doctor has free slots for the rest of today." }));
  void h;
}
