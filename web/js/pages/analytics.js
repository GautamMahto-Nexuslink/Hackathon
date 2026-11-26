import { api, getMeta } from "../api.js";
import { chartCard } from "../charts.js";
import { navigate } from "../main.js";
import { $, $$, downloadCSV, errorState, esc, fmtDate, fmtKpi, h, kpiCard, loading, openModal, table } from "../ui.js";
import { setPatientFilters } from "./patients.js";

const SECTIONS = [["demographics", "Demographics"], ["registrations", "Registrations"], ["diseases", "Diseases"], ["departments", "Departments"],
  ["doctors", "Doctors"], ["visits", "Visits"], ["admissions", "Admissions"], ["surgeries", "Surgeries"], ["labs", "Laboratory"],
  ["mortality", "Mortality"], ["medications", "Medications"], ["finance", "Financial"]];
const PRESETS = [["all", "All available years"], ["7d", "Last 7 days"], ["30d", "Last 30 days"], ["3m", "Last 3 months"], ["6m", "Last 6 months"], ["1y", "Last 1 year"], ["custom", "Custom range"]];
const state = { section: "demographics", preset: "all", date_from: "", date_to: "", department: "", gender: "", status: "", doctor_id: "" };

function presetRange(p, ref) {
  const end = new Date(ref + "T00:00:00");
  const back = { "7d": 6, "30d": 29, "3m": 91, "6m": 182, "1y": 364 }[p];
  if (back === undefined) return null;
  const s = new Date(end); s.setDate(s.getDate() - back);
  return [s.toISOString().slice(0, 10), ref];
}

function filters() {
  const f = {};
  ["date_from", "date_to", "department", "gender", "status", "doctor_id"].forEach((k) => { if (state[k]) f[k] = state[k]; });
  return f;
}

export async function render(root, args) {
  if (args[0] && SECTIONS.some(([k]) => k === args[0])) state.section = args[0];
  const meta = await getMeta();
  root.innerHTML = `<div class="page-head"><div><h1>Hospital analytics</h1><div class="sub">Every figure is calculated live from the synthetic records. Dataset ends ${fmtDate(meta.reference_date)}.</div></div>
    <button class="btn" id="exportSummary">Export section summary</button></div>
    <div class="card filters" id="aFilters">
      <label class="field">Date range<select class="input" id="fPreset">${PRESETS.map(([k, l]) => `<option value="${k}" ${k === state.preset ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="field">From<input class="input" type="date" id="fFrom" min="2006-01-01" max="${meta.reference_date}" value="${state.date_from}"></label>
      <label class="field">To<input class="input" type="date" id="fTo" min="2006-01-01" max="${meta.reference_date}" value="${state.date_to}"></label>
      <label class="field">Department<select class="input" id="fDept"><option value="">All departments</option>${meta.range.departments.map((d) => `<option ${d === state.department ? "selected" : ""}>${esc(d)}</option>`).join("")}</select></label>
      <label class="field">Gender<select class="input" id="fGender"><option value="">All</option>${meta.genders.map((g) => `<option ${g === state.gender ? "selected" : ""}>${g}</option>`).join("")}</select></label>
      <label class="field">Patient status<select class="input" id="fStatus"><option value="">All</option>${meta.statuses.map((g) => `<option ${g === state.status ? "selected" : ""}>${g}</option>`).join("")}</select></label>
      <label class="field">Doctor<select class="input" id="fDoctor" style="max-width:220px"><option value="">All doctors</option>${meta.doctors.map((d) => `<option value="${d.doctor_id}" ${d.doctor_id === state.doctor_id ? "selected" : ""}>${esc(d.doctor_name)} (${esc(d.department)})</option>`).join("")}</select></label>
      <button class="btn ghost" id="fClear">Clear filters</button>
    </div>
    <div class="small muted" id="rangeLabel" style="margin:10px 2px"></div>
    <div id="secTabs"></div><div id="secBody" style="margin-top:16px"></div>`;
  $("#secTabs", root).append(h(`<div class="card" style="padding:0 8px"></div>`));
  const tabsHost = $("#secTabs .card", root);
  const t = h(`<div class="tabs">${SECTIONS.map(([k, l]) => `<button class="tab ${k === state.section ? "on" : ""}" data-k="${k}">${l}</button>`).join("")}</div>`);
  tabsHost.append(t);
  $$(".tab", t).forEach((b) => (b.onclick = () => { state.section = b.dataset.k; $$(".tab", t).forEach((x) => x.classList.toggle("on", x === b)); history.replaceState(null, "", `#/analytics/${state.section}`); load(); }));
  const sync = () => {
    $("#fFrom", root).disabled = $("#fTo", root).disabled = state.preset !== "custom";
    if (state.preset !== "custom") {
      const r = presetRange(state.preset, meta.reference_date);
      state.date_from = r ? r[0] : ""; state.date_to = r ? r[1] : "";
      $("#fFrom", root).value = state.date_from; $("#fTo", root).value = state.date_to;
    }
  };
  $("#fPreset", root).onchange = (e) => { state.preset = e.target.value; sync(); load(); };
  $("#fFrom", root).onchange = (e) => { state.date_from = e.target.value; load(); };
  $("#fTo", root).onchange = (e) => { state.date_to = e.target.value; load(); };
  [["#fDept", "department"], ["#fGender", "gender"], ["#fStatus", "status"], ["#fDoctor", "doctor_id"]].forEach(([s, k]) => ($(s, root).onchange = (e) => { state[k] = e.target.value; load(); }));
  $("#fClear", root).onclick = () => { Object.assign(state, { preset: "all", date_from: "", date_to: "", department: "", gender: "", status: "", doctor_id: "" }); render(root, [state.section]); };
  sync();
  let last = null;
  $("#exportSummary", root).onclick = () => {
    if (!last) return;
    const rows = [["Section", last.section], ...Object.entries(last.filters).map(([k, v]) => ["Filter: " + k, v]), ...last.kpis.map((k) => [k.label, k.value])];
    last.charts.forEach((c) => { rows.push(["", ""], [c.title, c.definition || ""]); c.labels.forEach((l, i) => rows.push([l, ...c.datasets.map((d) => `${d.label}: ${d.data[i]}`)])); });
    downloadCSV(`analytics_${last.section}_summary.csv`, ["Item", "Value"], rows);
  };
  async function load() {
    const body = $("#secBody", root);
    const f = filters();
    $("#rangeLabel", root).innerHTML = `Selected range: <b>${f.date_from ? fmtDate(f.date_from) : "start of records (2006)"}</b> → <b>${f.date_to ? fmtDate(f.date_to) : fmtDate(meta.reference_date)}</b>`
      + (f.department ? ` · Department <b>${esc(f.department)}</b>` : "") + (f.gender ? ` · ${esc(f.gender)}` : "") + (f.status ? ` · ${esc(f.status)} patients` : "")
      + (f.doctor_id ? ` · Doctor <b>${esc(f.doctor_id)}</b>` : "") + " · <span class='chip synthetic' style='height:20px'>Synthetic data</span>";
    body.innerHTML = loading("Calculating " + state.section + "…");
    try {
      const r = await api.get(`/api/analytics/${state.section}`, f);
      last = r;
      body.innerHTML = "";
      body.append(h(`<div class="kpis">${r.kpis.map((k) => kpiCard({ label: k.label, value: fmtKpi(k), icon: "chart", tone: "teal", title: k.definition, sub: k.definition ? esc(k.definition.slice(0, 110)) + (k.definition.length > 110 ? "…" : "") : "" })).join("")}</div>`));
      const g = h(`<div class="grid g2" style="margin-top:16px"></div>`);
      r.charts.forEach((c) => {
        const card = chartCard(c, { onDrill: (kind, key, label) => drillModal(kind, key, label, f), height: c.labels.length > 18 && !c.horizontal ? "tall" : undefined });
        if (c.type === "table" || (c.horizontal && c.labels.length > 14) || c.id === "trend") card.classList.add("span-all");
        g.append(card);
      });
      body.append(g);
    } catch (e) { body.innerHTML = errorState(e); }
  }
  load();
}

/** Drill-down modal: unique patients vs records, yearly trend, breakdown, patient list, open in Patients. */
export async function drillModal(kind, key, label, f = {}) {
  const m = openModal({ title: `Drill-down: ${label}`, body: loading(), wide: true });
  try {
    const d = await api.get("/api/analytics/drill", { kind, key, ...f });
    if (d.error) { m.body.innerHTML = `<div class="empty">${esc(d.error)}</div>`; return; }
    m.body.innerHTML = `<div class="small muted" style="margin-bottom:10px">${esc(d.title)} · ${kind}</div><div class="kpis">${d.kpis.map((k) => kpiCard({ label: k.label, value: fmtKpi(k), icon: "users", title: k.definition || "" })).join("")}</div>`;
    const g = h(`<div class="grid g2" style="margin-top:14px"></div>`);
    d.charts.forEach((c) => c.labels.length && g.append(chartCard(c, { compact: true })));
    m.body.append(g);
    if (d.patients?.length) {
      m.body.append(h(`<div class="section-title"><h3>Patients (first ${d.patients.length})</h3>${Object.keys(d.patient_filter || {}).length ? `<button class="btn sm primary" data-open>Open all in Patients</button>` : ""}</div>`));
      m.body.append(table([{ key: "user_id", label: "ID" }, { key: "name", label: "Name" }, { key: "age", label: "Age", num: true }, { key: "gender", label: "Gender" },
        { key: "city", label: "City" }, { key: "patient_status", label: "Status" }], d.patients, { onRow: (r) => { m.close(); navigate(`#/patients/${r.user_id}`); } }));
      const open = m.body.querySelector("[data-open]");
      if (open) open.onclick = () => { setPatientFilters(d.patient_filter); m.close(); navigate("#/patients"); };
    }
  } catch (e) { m.body.innerHTML = errorState(e); }
}
