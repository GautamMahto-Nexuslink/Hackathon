import { api } from "../api.js";
import { chartCard, renderInto } from "../charts.js";
import { navigate } from "../main.js";
import { $, $$, errorState, esc, fmtDate, fmtKpi, h, kpiCard, loading, num, pill } from "../ui.js";
import { drillModal } from "./analytics.js";

const TONES = { patients: "", active: "ok", inactive: "warn", deceased: "bad", visits: "teal", doctors: "", admissions: "warn", surgeries: "teal" };

export async function render(root) {
  root.innerHTML = `<div class="page-head"><div><h1>Hospital overview</h1><div class="sub" id="dSub">Live statistics computed from the hospital records</div></div></div>${loading("Computing hospital statistics…")}`;
  let d;
  try { d = await api.get("/api/dashboard/overview"); } catch (e) { root.innerHTML = errorState(e); return; }
  const cw = d.comparison_window;
  $("#dSub", root).textContent = `Records up to ${fmtDate(d.reference_date)} · comparisons: last 12 months (${fmtDate(cw.current[0])} – ${fmtDate(cw.current[1])}) vs the previous 12 months`;
  root.querySelector(".loading").remove();
  const cards = d.cards.map((c) => {
    let sub = c.definition ? esc(c.definition) : "";
    if (c.compare) {
      const p = c.compare.change_pct;
      const arrow = p === null ? "" : p >= 0 ? `<span class="up">▲ ${p}%</span>` : `<span class="down">▼ ${Math.abs(p)}%</span>`;
      sub = `${num(c.compare.last_12_months)} ${esc(c.compare_label)} in last 12 months ${arrow}`;
    }
    return kpiCard({ label: c.label, value: num(c.value), icon: c.icon, tone: TONES[c.key], sub, title: c.compare ? `Previous 12 months: ${num(c.compare.previous_12_months)}` : "" });
  }).join("");
  const drill = (kind, key, label) => (kind === "reg_year" ? null : drillModal(kind, key, label, {}));
  root.append(h(`<div class="kpis">${cards}</div>`));
  // live portal activity (appointments, approvals, reassignments) - separate from the historical dataset above
  Promise.all([api.get("/api/appointments/stats"), api.get("/api/users").catch(() => null)]).then(([s, u]) => {
    const pend = u ? u.items.filter((x) => x.status === "pending_approval").length : 0;
    const staff = u ? u.items.filter((x) => x.role === "receptionist" && x.status === "active").length : 0;
    const sec = h(`<div><div class="section-title"><h2>Today in the portal</h2><a href="#/appointments">All appointments →</a></div><div class="kpis">
      ${kpiCard({ label: "Appointments today", value: num(s.today), icon: "calendar", sub: `${num(s.arrived_today)} arrived · ${num(s.today_waiting)} waiting` })}
      ${kpiCard({ label: "Upcoming appointments", value: num(s.upcoming), icon: "clock", tone: "teal", sub: `${num(s.pending_confirmation)} pending confirmation` })}
      ${kpiCard({ label: "Need reassignment", value: num(s.needs_review), icon: "alert", tone: s.needs_review ? "bad" : "ok", sub: "Doctor on leave / unavailable" })}
      ${kpiCard({ label: "Doctor approvals waiting", value: num(pend), icon: "shield", tone: pend ? "warn" : "ok", sub: `${num(staff)} active receptionists` })}
      ${kpiCard({ label: "Portal appointments (all time)", value: num(s.total), icon: "list", sub: `${num(s.completed)} completed · ${num(s.cancelled)} cancelled · ${num(s.no_show)} no-show` })}</div></div>`);
    sec.querySelectorAll(".kpi")[2].onclick = () => navigate("#/appointments?flag=1");
    sec.querySelectorAll(".kpi")[3].onclick = () => navigate("#/users");
    root.querySelector(".kpis").after(sec);
  }).catch(() => {});

  root.append(h(`<div class="section-title"><h2>Patient statistics</h2><a href="#/analytics/demographics">Open demographics analytics →</a></div>`));
  const pg = h(`<div class="grid g3"></div>`);
  d.patient_charts.forEach((c, i) => pg.append(chartCard(c, { onDrill: drill, switchable: c.type !== "doughnut", compact: false })));
  root.append(pg);

  root.append(h(`<div class="section-title"><h2>Hospital visits</h2><a href="#/analytics/visits">Open visit analytics →</a></div>`));
  root.append(h(`<div class="kpis">${d.visit_kpis.map((k) => kpiCard({ label: k.label, value: fmtKpi(k), icon: "clipboard", tone: "teal", title: k.definition })).join("")}</div>`));
  const vt = h(`<div class="card chart-card" style="margin-top:16px"><div class="card-head"><h2>Visits over time</h2>
      <div class="seg" role="group" aria-label="Granularity"><button data-g="day">Daily</button><button data-g="month" class="on">Monthly</button><button data-g="year">Yearly</button></div></div>
      <div class="chart-wrap tall"></div><div class="chart-def"></div></div>`);
  root.append(vt);
  const drawTrend = (g) => {
    const spec = d.visit_trends[g];
    $$(".seg button", vt).forEach((b) => b.classList.toggle("on", b.dataset.g === g));
    renderInto($(".chart-wrap", vt), spec);
    $(".chart-def", vt).textContent = ({ day: "Last 90 days, by day. ", month: "Last 3 years, by month. ", year: "All years. " })[g] + spec.definition;
  };
  $$(".seg button", vt).forEach((b) => (b.onclick = () => drawTrend(b.dataset.g)));
  requestAnimationFrame(() => drawTrend("month"));
  const vg = h(`<div class="grid g2" style="margin-top:16px"></div>`);
  d.visit_charts.forEach((c) => vg.append(chartCard(c, { onDrill: drill })));
  root.append(vg);

  root.append(h(`<div class="section-title"><h2>Recent activity</h2><span class="small muted">Most recent records in the dataset</span></div>`));
  const r = d.recent;
  const list = (title, rows, fn) => `<div class="card"><div class="card-head"><h3>${title}</h3></div><div class="card-body">${rows.length ? rows.map(fn).join("") : `<div class="empty">None</div>`}</div></div>`;
  const plink = (x) => `<a href="#/patients/${esc(x.user_id)}"><b>${esc(x.name)}</b></a> <span class="tiny muted">${esc(x.user_id)}</span>`;
  const item = (main, sub, when) => `<div style="display:flex;gap:10px;padding:7px 0;border-bottom:1px solid var(--line-2)"><div class="grow">${main}<div class="tiny muted">${sub}</div></div><div class="tiny muted nowrap">${fmtDate(when)}</div></div>`;
  root.append(h(`<div class="grid g3">
    ${list("Latest registrations", r.registrations, (x) => item(plink(x), `${esc(x.age)} y · ${esc(x.gender)} · ${esc(x.city)}`, x.d))}
    ${list("Recent visits", r.visits, (x) => item(plink(x), `${esc(x.visit_type)} · ${esc(x.department)} · ${esc(x.diagnosis)}`, x.d))}
    ${list("Recent admissions", r.admissions, (x) => item(plink(x), `${esc(x.department)} · ${esc(x.diagnosis)} · ${pill(x.admission_status, x.admission_status.startsWith("Admitted") ? "info" : "muted-pill")}`, x.d))}
    ${list("Recently completed surgeries", r.surgeries, (x) => item(plink(x), `${esc(x.surgery_name)} · ${esc(x.recovery_status)}`, x.d))}
    ${list("Doctor record changes", r.doctor_changes, (x) => item(`<b>${esc(x.operation)}</b> ${esc(x.doctor_id || "")}`, `${esc(x.summary || "")} · ${pill(x.result, x.result === "success" ? "ok" : "muted-pill")}`, x.ts))}
  </div>`));
  root.querySelectorAll('a[href^="#/patients/"]').forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); navigate(a.getAttribute("href")); }));
}
