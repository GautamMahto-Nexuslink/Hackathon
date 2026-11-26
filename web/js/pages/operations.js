import { api } from "../api.js";
import { errorState, esc, fmtDate, h, inr, kpiCard, loading, num, pill, table } from "../ui.js";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export async function render(root) {
  root.innerHTML = `<div class="page-head"><div><h1>Hospital operations</h1><div class="sub">Current admissions, operation theatres, staffing and billing status as of the dataset's last day.</div></div></div>${loading()}`;
  let d;
  try { d = await api.get("/api/operations"); } catch (e) { root.innerHTML = errorState(e); return; }
  root.querySelector(".loading").remove();
  const cl = d.claims || {};
  root.append(h(`<div class="kpis">
    ${kpiCard({ label: "Currently admitted", value: num(d.current_admissions.length), icon: "bed", tone: "warn", sub: `as of ${fmtDate(d.reference_date)}` })}
    ${kpiCard({ label: "Upcoming scheduled operations", value: num(d.operations_by_status.Scheduled || 0), icon: "scalpel", tone: "teal", sub: "future OT bookings" })}
    ${kpiCard({ label: "Operations completed (last 30 days)", value: num(d.last_30_days.completed_operations), icon: "check", tone: "ok" })}
    ${kpiCard({ label: "Admissions (last 30 days)", value: num(d.last_30_days.admissions), icon: "bed" })}
    ${kpiCard({ label: "Visits (last 30 days)", value: num(d.last_30_days.visits), icon: "clipboard" })}
    ${kpiCard({ label: "Insurance claims pending", value: num(cl.Pending?.count || 0), icon: "alert", tone: "warn", sub: cl.Pending ? inr(cl.Pending.claimed) + " claimed" : "" })}
    ${kpiCard({ label: "Invoices with balance due", value: num(d.outstanding.invoices), icon: "rupee", tone: "bad", sub: inr(d.outstanding.amount) + " outstanding" })}
  </div>`));
  const g = h(`<div class="grid g2" style="margin-top:16px"></div>`);
  const card = (title, node, extra = "") => { const c = h(`<div class="card ${extra}"><div class="card-head"><h2>${title}</h2></div><div class="card-body"></div></div>`); c.lastChild.append(node); return c; };
  g.append(card("Currently admitted patients", table([{ key: "user_id", label: "Patient", render: (r) => `<a href="#/patients/${esc(r.user_id)}">${esc(r.name)}</a><div class="tiny muted">${esc(r.user_id)}</div>` },
    { key: "admission_date", label: "Since", render: (r) => fmtDate(r.admission_date) }, { key: "department", label: "Department" }, { key: "diagnosis", label: "Diagnosis" },
    { key: "ward_type", label: "Ward" }, { key: "doctor_name", label: "Attending" }], d.current_admissions, { empty: "No ongoing admissions." })));
  g.append(card("Upcoming operation schedule", table([{ key: "operation_date", label: "Date", render: (r) => `<span class="nowrap">${fmtDate(r.operation_date)}</span><div class="tiny muted">${esc(r.operation_start_time)}–${esc(r.operation_end_time)}</div>` },
    { key: "operation_type", label: "Operation" }, { key: "doctor_name", label: "Surgeon", render: (r) => `${esc(r.doctor_name)}<div class="tiny muted">${esc(r.specialization)}</div>` },
    { key: "operation_theatre_id", label: "Theatre" }, { key: "user_id", label: "Patient", render: (r) => `<a href="#/patients/${esc(r.user_id)}">${esc(r.user_id)}</a>` }], d.upcoming_operations, { empty: "No future bookings." })));
  root.append(g);
  const grid = `<div class="table-wrap"><table class="tbl"><thead><tr><th>Theatre</th>${DAYS.map((x) => `<th>${x}</th>`).join("")}</tr></thead><tbody>${d.theatres.map((t) =>
    `<tr><td><b>${esc(t.id)}</b><div class="tiny muted">${esc(t.name)}</div></td>${DAYS.map((x) => `<td class="small">${t.allocation[x] ? esc(t.allocation[x]) : '<span class="muted">Closed</span>'}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  root.append(h(`<div class="card" style="margin-top:16px"><div class="card-head"><h2>Operation theatre weekly allocation</h2></div><div class="card-body">${grid}</div></div>`));
  const g2 = h(`<div class="grid g3" style="margin-top:16px"></div>`);
  g2.append(card("Doctors not currently active", table([{ key: "doctor_name", label: "Doctor", render: (r) => `<a href="#/doctors/${esc(r.doctor_id)}">${esc(r.doctor_name)}</a>` },
    { key: "department", label: "Department" }, { key: "doctor_status", label: "Status", render: (r) => pill(r.doctor_status) }], d.doctors_unavailable, { empty: "All doctors active." })));
  g2.append(card("Staff by role", table([{ key: "role", label: "Role" }, { key: "n", label: "Total", num: true }, { key: "active", label: "Active", num: true }], d.staff)));
  g2.append(card("Beds & visiting hours", h(`<div class="small">${Object.entries(d.beds).map(([k, v]) => `<div style="display:flex;justify-content:space-between;border-bottom:1px solid var(--line-2);padding:3px 0"><span>${esc(k.replace(/_/g, " "))}</span><b>${num(v)}</b></div>`).join("")}
    <h3 style="margin:12px 0 4px">Visiting hours</h3>${Object.entries(d.visiting_hours).map(([k, v]) => `<div><b>${esc(k.replace(/_/g, " "))}:</b> ${esc(v)}</div>`).join("")}
    <p class="tiny muted">Synthetic hospital information.</p></div>`)));
  root.append(g2);
}
