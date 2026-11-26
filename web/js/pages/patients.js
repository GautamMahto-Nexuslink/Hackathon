import { api, getMeta, qs } from "../api.js";
import { lineChart } from "../charts.js";
import { icon } from "../icons.js";
import { navigate } from "../main.js";
import { $, $$, can, debounce, emptyState, errorState, esc, flagPill, fmtDate, formData, h, initials, inr, loading, markErrors, num, openModal, pager, pill, proposeFlow, role, table, tabs } from "../ui.js";
import { consultCard } from "./consult.js";

const st = { search: "", gender: "", min_age: "", max_age: "", blood_group: "", status: "", city: "", state: "", reg_from: "", reg_to: "", doctor: "", department: "", diagnosis: "",
  page: 1, page_size: 25, sort: "id", order: "asc" };
const FILTER_KEYS = ["search", "gender", "min_age", "max_age", "blood_group", "status", "city", "state", "reg_from", "reg_to", "doctor", "department", "diagnosis"];

export function setPatientFilters(f) { FILTER_KEYS.forEach((k) => (st[k] = "")); Object.assign(st, f, { page: 1 }); }

export async function render(root, args) {
  if (args[0]) return renderProfile(root, args[0]);
  const meta = await getMeta();
  const R = role(), clinical = R !== "receptionist";
  root.innerHTML = `<div class="page-head"><div><h1>${R === "doctor" ? "My patients" : R === "receptionist" ? "Patient search" : "Patients"}</h1><div class="sub">${R === "doctor"
    ? "Patients you are authorised to see: your primary-doctor patients, patients you have treated, and patients with an appointment with you."
    : R === "receptionist" ? "Find registered patients. You see identity, contact and appointment details; medical records stay with the treating doctor." : "Search and filter all registered patients. Paging and filtering run on the server."}</div></div>
    <div style="display:flex;gap:8px">${can("patients.create") ? `<a class="btn primary" href="#/register">${icon("user-plus", 15)} Register patient</a>` : ""}${can("patients.export") ? `<a class="btn" id="pExport">${icon("download", 15)} Export CSV</a>` : ""}</div></div>
    <div class="card"><div class="filters">
      <label class="field" style="flex:1;min-width:260px">Search<input class="input" id="pSearch" placeholder="Patient ID, name, phone, email, city, doctor…" value="${esc(st.search)}"></label>
      ${sel("gender", "Gender", meta.genders)}${sel("status", "Status", meta.statuses)}${sel("blood_group", "Blood group", meta.blood_groups)}
      <label class="field">Age from<input class="input" id="f_min_age" type="number" min="0" max="120" style="width:80px" value="${st.min_age}"></label>
      <label class="field">to<input class="input" id="f_max_age" type="number" min="0" max="120" style="width:80px" value="${st.max_age}"></label>
      ${sel("city", "City", meta.cities.slice(0, 40))}${sel("state", "State", meta.states)}
      <label class="field">Registered from<input class="input" type="date" id="f_reg_from" value="${st.reg_from}"></label>
      <label class="field">to<input class="input" type="date" id="f_reg_to" value="${st.reg_to}"></label>
      ${clinical && R === "admin" ? `<label class="field">Primary doctor<select class="input" id="f_doctor" style="max-width:200px"><option value="">Any</option>${meta.doctors.map((d) => `<option value="${d.doctor_id}" ${d.doctor_id === st.doctor ? "selected" : ""}>${esc(d.doctor_name)}</option>`).join("")}</select></label>` : ""}
      ${clinical ? sel("department", "Visited department", meta.departments) : ""}
      <label class="field">&nbsp;<button class="btn ghost" id="pClear">Clear filters</button></label>
    </div><div id="pChips" style="padding:0 16px 10px"></div><div id="pTable"></div></div>`;
  function sel(k, label, opts) {
    return `<label class="field">${label}<select class="input" id="f_${k}"><option value="">Any</option>${opts.map((o) => `<option ${o === st[k] ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></label>`;
  }
  const load = async () => {
    const tbl = $("#pTable", root);
    tbl.innerHTML = loading("Searching patients…");
    const params = Object.fromEntries(Object.entries(st).filter(([, v]) => v !== ""));
    if ($("#pExport", root)) $("#pExport", root).href = "/api/patients/export" + qs(Object.fromEntries(FILTER_KEYS.filter((k) => st[k]).map((k) => [k, st[k]])));
    $("#pChips", root).innerHTML = st.diagnosis ? `<span class="chip">Diagnosis code: ${esc(st.diagnosis)} <a href="#" id="xDx">✕</a></span>` : "";
    const x = $("#xDx", root); if (x) x.onclick = (e) => { e.preventDefault(); st.diagnosis = ""; st.page = 1; load(); };
    try {
      const r = await api.get("/api/patients", params);
      tbl.innerHTML = "";
      const sortKey = { id: "user_id", name: "name", age: "age", registration: "registration_date", city: "city" };
      const rev = Object.fromEntries(Object.entries(sortKey).map(([a, b]) => [b, a]));
      tbl.append(table([
        { key: "user_id", label: "Patient ID", sortable: true, render: (p) => `<span class="mono">${esc(p.user_id)}</span>` },
        { key: "name", label: "Name", sortable: true, render: (p) => `<div style="display:flex;gap:8px;align-items:center"><div class="avatar" style="width:28px;height:28px;font-size:10px">${initials(p.name)}</div><b>${esc(p.name)}</b></div>` },
        { key: "age", label: "Age", num: true, sortable: true }, { key: "gender", label: "Gender" }, ...(clinical ? [{ key: "blood_group", label: "Blood" }] : []),
        { key: "phone_number", label: "Phone", render: (p) => `<span class="nowrap">${esc(p.phone_number)}</span>` }, { key: "city", label: "City", sortable: true },
        { key: "registration_date", label: "Registered", sortable: true, render: (p) => `<span class="nowrap">${fmtDate(p.registration_date)}</span>` },
        { key: "patient_status", label: "Status", render: (p) => pill(p.patient_status) }, ...(clinical ? [{ key: "primary_doctor", label: "Primary doctor" }] : []),
        { key: "_a", label: "", render: () => `<span class="btn sm">View</span>` },
      ], r.rows, {
        onRow: (p) => navigate(`#/patients/${p.user_id}`), sort: { key: sortKey[st.sort], order: st.order },
        onSort: (k) => { const s = rev[k]; if (!s) return; st.order = st.sort === s && st.order === "asc" ? "desc" : "asc"; st.sort = s; st.page = 1; load(); },
        empty: "No patients match these filters.",
      }));
      tbl.append(pager({ total: r.total, page: r.page, size: r.page_size, onPage: (p) => { st.page = p; load(); }, onSize: (s) => { st.page_size = s; st.page = 1; load(); } }));
    } catch (e) { tbl.innerHTML = errorState(e); }
  };
  $("#pSearch", root).addEventListener("input", debounce((e) => { st.search = e.target.value.trim(); st.page = 1; load(); }, 300));
  ["gender", "status", "blood_group", "city", "state", "doctor", "department", "min_age", "max_age", "reg_from", "reg_to"].forEach((k) => {
    const el = $("#f_" + k, root);
    if (el) el.addEventListener("change", (e) => { st[k] = e.target.value; st.page = 1; load(); });
  });
  $("#pClear", root).onclick = () => { setPatientFilters({}); render(root, []); };
  load();
}

// ---------------------------------------------------------------- profile
const PTABS = [["overview", "Overview"], ["portal", "Appointments & portal entries"], ["history", "Medical History"], ["diagnoses", "Diagnoses"], ["prescriptions", "Prescriptions"], ["labs", "Lab Reports"],
  ["admissions", "Admissions"], ["surgeries", "Surgeries"], ["imaging", "Imaging"], ["allergies", "Allergies"], ["vaccinations", "Vaccinations"],
  ["family", "Family History"], ["billing", "Billing & Insurance"], ["notes", "Clinical Notes"]];

async function renderProfile(root, pid) {
  root.innerHTML = loading("Loading patient record…");
  let d;
  try { d = await api.get(`/api/patients/${encodeURIComponent(pid)}`); } catch (e) { root.innerHTML = e.status === 404 ? emptyState(`Patient ${pid} was not found.`) : e.status === 403 ? emptyState(e.message) : errorState(e); return; }
  if (d.restricted) return basicProfile(root, d);
  const p = d.patient, s = d.stats;
  const kv = (k, v) => `<div class="kv"><div class="k">${k}</div><div class="v">${v || "–"}</div></div>`;
  root.innerHTML = `<div class="page-head"><div><a href="#/patients" class="small">${icon("back", 13)} All patients</a><h1 style="margin-top:4px">${esc(p.first_name)} ${esc(p.last_name)}</h1>
      <div class="sub">${esc(p.user_id)} · ${pill(p.patient_status)} · Synthetic record - not real patient data and not clinical advice</div></div>
      <div style="display:flex;gap:8px">${can("appointments.book") && role() !== "doctor" ? `<a class="btn" href="#/book?patient=${esc(p.user_id)}">${icon("calendar", 14)} Book appointment</a>` : ""}
      ${can("patients.update_demographics") ? `<button class="btn" id="pEdit">${icon("edit", 14)} Edit patient</button>` : ""}</div></div>
    <div class="card"><div class="profile-head"><div class="avatar lg">${initials(p.first_name + " " + p.last_name)}</div><div class="meta">
      ${kv("Age", `${esc(p.age)} years${p.patient_status === "Deceased" ? " (at death)" : ""}`)}${kv("Date of birth", fmtDate(p.date_of_birth))}${kv("Gender", esc(p.gender))}
      ${kv("Blood group", esc(p.blood_group))}${kv("Phone", esc(p.phone_number))}${kv("Email", esc(p.email))}${kv("Address", `${esc(p.city)}, ${esc(p.state)} ${esc(p.postal_code)}`)}
      ${kv("Marital status", esc(p.marital_status))}${kv("Occupation", esc(p.occupation))}${kv("Registered", fmtDate(p.registration_date))}
      ${kv("Primary doctor", `${esc(p.primary_doctor_name || "")} <span class="tiny muted">${esc(p.primary_doctor_id)}</span>`)}${kv("Insurance", `${esc(p.insurance_provider)} <span class="tiny muted">${esc(p.insurance_policy_id)}</span>`)}
      ${kv("Emergency contact", esc(p.emergency_contact))}${kv("Preferred language", esc(p.preferred_language))}${p.deceased_date ? kv("Date of death", fmtDate(p.deceased_date)) : ""}
    </div></div></div>
    <div class="mini-kpis" style="margin:14px 0">${[["Hospital visits", s.visits], ["Admissions", s.admissions], ["Diagnoses", s.diagnoses], ["Chronic conditions", s.chronic_conditions],
      ["Current medications", s.current_medications], ["Surgeries", s.surgeries], ["Abnormal lab results", s.abnormal_lab_results], ["Latest visit", fmtDate(s.latest_visit)]]
      .map(([l, v]) => `<div class="mini"><div class="v">${typeof v === "number" ? num(v) : v}</div><div class="l">${l}</div></div>`).join("")}</div>
    <div class="card" style="padding:0 8px" id="ptabs"></div><div id="pbody" style="margin-top:14px"></div>`;
  const body = $("#pbody", root);
  $("#ptabs", root).append(tabs(PTABS, "overview", (k) => showTab(k)));
  const showTab = (k) => (k === "overview" ? overview(body, d) : k === "portal" ? portal(body, d) : records(body, d, k));
  showTab("overview");
  const eb = $("#pEdit", root);
  if (eb) eb.onclick = () => editPatient(p, () => renderProfile(root, pid));
}

async function overview(body, d) {
  const p = d.patient;
  body.innerHTML = `<div class="grid g2">
    <div class="card card-pad"><h2>Medical history summary</h2><p>${esc(d.summary)}</p>
      <h3 style="margin-top:12px">Currently active conditions</h3><div>${d.active_conditions.length ? d.active_conditions.map((c) => pill(c, "info")).join(" ") : '<span class="muted">None</span>'}</div>
      <h3 style="margin-top:12px">Current medications (${d.current_medications.length})</h3>
      <div class="small">${d.current_medications.map((m) => `<div>• <b>${esc(m.medication_name)} ${esc(m.strength)}</b> - ${esc(m.frequency)} <span class="muted">(${esc(m.reason_for_prescription)}, since ${fmtDate(m.start_date)})</span></div>`).join("") || '<span class="muted">None</span>'}</div>
      <h3 style="margin-top:12px">Allergies</h3><div class="small">${d.allergies.map((a) => `<div>• ${esc(a.allergen)} - ${esc(a.reaction)} (${esc(a.severity)}, ${esc(a.current_status)})</div>`).join("") || '<span class="muted">No known allergies</span>'}</div>
      ${d.death ? `<h3 style="margin-top:12px;color:var(--bad)">Death record</h3><div class="small">${fmtDate(d.death.date_of_death)} · age ${esc(d.death.age_at_death)} · ${esc(d.death.primary_cause)} · ${esc(d.death.death_type)}<br>${esc(d.death.death_summary)}</div>` : ""}
    </div>
    <div class="card chart-card"><div class="card-head"><h2>Trends</h2><select class="input" id="trendSel" style="height:30px;max-width:230px"></select></div>
      <div class="chart-wrap" id="trendWrap"></div><div class="chart-def" id="trendDef"></div></div>
  </div>
  <div class="card" style="margin-top:16px"><div class="card-head"><h2>Medical journey timeline</h2><div style="display:flex;gap:8px;flex-wrap:wrap">
      <select class="input" id="tlYear" style="height:30px"><option value="">All years</option></select><select class="input" id="tlDept" style="height:30px"><option value="">All departments</option></select>
      <select class="input" id="tlType" style="height:30px"><option value="">All visit types</option></select></div></div>
    <div class="card-body"><div class="small muted" style="margin-bottom:8px">● <span style="color:var(--primary)">new diagnosis</span> ● <span style="color:var(--warn)">admission</span> ● <span style="color:var(--teal)">surgery</span> ● <span style="color:var(--bad)">death</span></div><div id="tl"></div></div></div>`;
  // trends
  const prefer = ["HbA1c", "Fasting blood glucose", "Serum creatinine", "eGFR", "Haemoglobin", "TSH", "LDL cholesterol", "Platelet count"];
  const params = ["Blood pressure", ...prefer.filter((x) => d.trend_parameters.some((t) => t.parameter === x)), ...d.trend_parameters.map((t) => t.parameter).filter((x) => !prefer.includes(x))];
  const sel = $("#trendSel", body);
  sel.innerHTML = params.map((x) => `<option>${esc(x)}</option>`).join("");
  const firstLab = params.find((x) => x !== "Blood pressure");
  sel.value = firstLab && ["HbA1c", "Fasting blood glucose", "Serum creatinine", "eGFR"].includes(firstLab) ? firstLab : params[0];
  const drawTrend = async () => {
    const wrap = $("#trendWrap", body);
    wrap.innerHTML = loading();
    const t = await api.get(`/api/patients/${p.user_id}/trend`, { parameter: sel.value });
    if (!t.points.length) { wrap.innerHTML = emptyState("No numeric measurements for this parameter."); $("#trendDef", body).textContent = ""; return; }
    const series = [{ label: `${t.parameter}${t.points[0].value2 !== undefined ? " (systolic)" : ""}`, data: t.points.map((x) => x.value) }];
    if (t.points[0].value2 !== undefined) series.push({ label: "Diastolic", data: t.points.map((x) => x.value2) });
    lineChart(wrap, { labels: t.points.map((x) => x.date), series, unit: t.unit });
    $("#trendDef", body).textContent = `${t.points.length} measurements · unit: ${t.unit || "–"} · reference range: ${t.reference_range || "n/a"} · Synthetic values, not clinical advice.`;
  };
  sel.onchange = drawTrend;
  if (params.length) drawTrend();
  // timeline
  const tl = $("#tl", body);
  const loadTl = async () => {
    tl.innerHTML = loading();
    const r = await api.get(`/api/patients/${p.user_id}/timeline`, { year: $("#tlYear", body).value, department: $("#tlDept", body).value, visit_type: $("#tlType", body).value });
    const fill = (id, vals) => { const el = $(id, body); if (el.options.length === 1) el.insertAdjacentHTML("beforeend", vals.map((v) => `<option>${esc(v)}</option>`).join("")); };
    fill("#tlYear", r.filters.years); fill("#tlDept", r.filters.departments); fill("#tlType", r.filters.visit_types);
    tl.innerHTML = r.years.length ? `<div class="timeline">${r.years.map((y) => `<div class="tl-year"><span>${y.year}</span><span class="muted small" style="background:none;color:var(--muted)">${y.events.length} encounter(s)</span></div>
      ${y.events.map((e) => `<div class="tl-ev ${e.tags[0] || ""}"><div class="d">${fmtDate(e.d)} · ${esc(e.visit_type)} · ${esc(e.department)}</div>
        <div><b>${esc(e.diagnosis)}</b> <span class="tiny muted">${esc(e.diagnosis_code)}</span> ${e.tags.includes("new_diagnosis") ? pill("New", "info") : ""} ${e.tags.includes("admission") ? pill("Admission", "warn") : ""} ${e.tags.includes("death") ? pill("Death", "bad") : ""} <span class="small muted">${esc(e.condition_status)}</span></div>
        ${e.surgery ? `<div class="small">${icon("scalpel", 12)} ${esc(e.surgery.surgery_name)} (${fmtDate(e.surgery.surgery_date)}) - complications: ${esc(e.surgery.complications)}</div>` : ""}
        ${e.medication_changes.length ? `<div class="small" style="color:var(--warn)">${icon("pill", 12)} ${e.medication_changes.map(esc).join("; ")}</div>` : ""}
        ${e.treatment_plan ? `<div class="small muted">${esc(e.treatment_plan)}</div>` : ""}</div>`).join("")}`).join("")}</div>` : emptyState("No encounters match these filters.");
  };
  ["#tlYear", "#tlDept", "#tlType"].forEach((s) => ($(s, body).onchange = loadTl));
  loadTl();
}

const COLS = {
  history: [["visit_date", "Date", "date"], ["visit_type", "Type"], ["department", "Department"], ["chief_complaint", "Complaint"], ["diagnosis", "Diagnosis"], ["condition_status", "Status"],
    ["blood_pressure", "BP"], ["doctor_name", "Doctor"], ["treatment_plan", "Plan"]],
  prescriptions: [["start_date", "Start", "date"], ["end_date", "End", "date"], ["medication_name", "Medication"], ["strength", "Strength"], ["frequency", "Frequency"],
    ["medication_status", "Status", "pill"], ["status_reason", "Reason for change"], ["reason_for_prescription", "Indication"], ["prescribed_by_doctor_name", "Prescribed by"]],
  labs: [["test_date", "Date", "date"], ["test_name", "Test"], ["parameter", "Parameter"], ["result_value", "Result"], ["unit", "Unit"], ["reference_range", "Reference"],
    ["abnormal_flag", "Flag", "flag"], ["interpretation", "Interpretation"]],
  admissions: [["admission_date", "Admitted", "date"], ["discharge_date", "Discharged", "date"], ["admission_type", "Type"], ["department", "Department"], ["diagnosis", "Diagnosis"],
    ["icu_stay", "ICU"], ["length_of_stay_days", "LOS (days)"], ["discharge_condition", "Discharge condition"], ["admission_status", "Status"], ["attending_doctor_name", "Attending"]],
  surgeries: [["surgery_date", "Date", "date"], ["surgery_name", "Operation"], ["reason_for_surgery", "Indication"], ["priority", "Priority"], ["surgeon_name", "Surgeon"],
    ["anesthesia_type", "Anaesthesia"], ["operation_theatre_id", "Theatre"], ["complications", "Complications"], ["recovery_status", "Recovery"]],
  imaging: [["study_date", "Date", "date"], ["study_name", "Study"], ["indication", "Indication"], ["findings", "Findings"], ["impression", "Impression"]],
  allergies: [["allergen", "Allergen"], ["allergy_type", "Type"], ["reaction", "Reaction"], ["severity", "Severity"], ["diagnosis_date", "Diagnosed", "date"], ["current_status", "Status"]],
  vaccinations: [["vaccination_date", "Date", "date"], ["vaccine_name", "Vaccine"], ["dose", "Dose"], ["age_at_vaccination", "Age"], ["source", "Source"], ["adverse_event", "Adverse event"]],
  family: [["relationship", "Relationship"], ["condition", "Condition"], ["age_at_diagnosis", "Age at diagnosis"], ["notes", "Notes"]],
  billing: [["invoice_date", "Date", "date"], ["invoice_id", "Invoice"], ["services", "Services"], ["gross_amount", "Billed", "inr"], ["insurance_covered", "Insurance", "inr"],
    ["amount_paid", "Paid", "inr"], ["outstanding_balance", "Outstanding", "inr"], ["payment_status", "Status"]],
  claims: [["claim_date", "Date", "date"], ["claim_id", "Claim"], ["insurance_provider", "Insurer"], ["claimed_amount", "Claimed", "inr"], ["approved_amount", "Approved", "inr"],
    ["claim_status", "Status"], ["rejection_reason", "Reason"]],
};

function columns(section) {
  return (COLS[section] || []).map(([k, label, t]) => ({ key: k, label, num: t === "inr",
    render: (r) => (t === "date" ? `<span class="nowrap">${fmtDate(r[k])}</span>` : t === "pill" ? pill(r[k]) : t === "flag" ? flagPill(r[k]) : t === "inr" ? inr(r[k]) : esc(r[k] ?? "")) }));
}

async function records(body, d, section) {
  const pid = d.patient.user_id;
  if (section === "diagnoses") {
    body.innerHTML = `<div class="card">${""}</div>`;
    body.firstChild.append(table([{ key: "diagnosis", label: "Diagnosis" }, { key: "code", label: "ICD-10" }, { key: "type", label: "Type" },
      { key: "first_recorded", label: "First recorded", render: (r) => fmtDate(r.first_recorded) }, { key: "last_recorded", label: "Last recorded", render: (r) => fmtDate(r.last_recorded) },
      { key: "encounters", label: "Encounters", num: true }, { key: "latest_status", label: "Latest status" }], d.conditions, { empty: "No diagnoses recorded." }));
    return;
  }
  const state = { page: 1, page_size: 25, search: "", flag: "", year: "" };
  body.innerHTML = `<div class="card"><div class="filters" id="rf"></div><div id="rt"></div></div>${section === "billing" ? `<div class="card" style="margin-top:16px"><div class="card-head"><h2>Insurance claims</h2></div><div id="claims"></div></div>` : ""}
    ${section === "family" ? `<div class="card" style="margin-top:16px"><div class="card-head"><h2>Registered family members</h2></div><div id="fam"></div></div>` : ""}`;
  const rf = $("#rf", body);
  if (["history", "prescriptions", "labs", "imaging"].includes(section)) rf.insertAdjacentHTML("beforeend", `<label class="field" style="min-width:240px">Search<input class="input" id="rs" placeholder="Search…"></label>`);
  if (section === "labs") rf.insertAdjacentHTML("beforeend", `<label class="field">Result flag<select class="input" id="rflag"><option value="">All</option><option value="abnormal">Abnormal only</option><option value="HH">Critical high</option><option value="LL">Critical low</option><option value="B">Borderline</option></select></label>`);
  if (!rf.children.length) rf.remove();
  const load = async () => {
    const rt = $("#rt", body);
    rt.innerHTML = loading();
    try {
      const r = await api.get(`/api/patients/${pid}/records/${section}`, state);
      rt.innerHTML = "";
      if (section === "notes") {
        if (!r.rows.length) { rt.innerHTML = emptyState("No clinical notes."); return; }
        r.rows.forEach((n) => rt.append(h(`<div class="note-card" style="margin:12px"><div class="small muted">${fmtDate(n.note_date)} · ${esc(n.note_type)} · ${esc(n.department)} · ${esc(n.author_doctor_id)}</div>
          <div class="orig"><span class="tiny muted">Patient's words (${esc(n.statement_language)}${n.informant !== "Self" ? ", via " + esc(n.informant) : ""})</span><div>${esc(n.patient_statement_original)}</div></div>
          <div class="small"><b>S:</b> ${esc(n.subjective)}<br><b>O:</b> ${esc(n.objective)}<br><b>A:</b> ${esc(n.assessment)}<br><b>P:</b> ${esc(n.plan)}</div></div>`)));
      } else {
        rt.append(table(columns(section), r.rows, { empty: "No records in this section.", onRow: section === "admissions" ? (a) => showSummary(a) : undefined }));
        if (section === "admissions" && r.rows.length) rt.prepend(h(`<div class="small muted" style="padding:8px 14px">Click an admission to read its discharge summary.</div>`));
      }
      if (r.total > r.page_size || r.page > 1) rt.append(pager({ total: r.total, page: r.page, size: r.page_size, onPage: (p) => { state.page = p; load(); }, onSize: (s) => { state.page_size = s; state.page = 1; load(); } }));
    } catch (e) { rt.innerHTML = errorState(e); }
  };
  const rs = $("#rs", body); if (rs) rs.addEventListener("input", debounce((e) => { state.search = e.target.value; state.page = 1; load(); }, 300));
  const fl = $("#rflag", body); if (fl) fl.onchange = (e) => { state.flag = e.target.value; state.page = 1; load(); };
  load();
  if (section === "billing") api.get(`/api/patients/${pid}/records/claims`, { page_size: 50 }).then((r) => $("#claims", body).append(table(columns("claims"), r.rows, { empty: "No insurance claims." })));
  if (section === "family") api.get(`/api/patients/${pid}/records/family_members`, { page_size: 50 }).then((r) => $("#fam", body).append(table([
    { key: "name", label: "Name", render: (x) => `<a href="#/patients/${esc(x.related_user_id)}">${esc(x.name)}</a>` }, { key: "related_user_id", label: "Patient ID" }, { key: "relationship", label: "Relationship" }], r.rows, { empty: "No registered family members." })));
}

function showSummary(a) {
  import("../ui.js").then(({ openModal }) => {
    const s = a.discharge_summary;
    if (!s) return openModal({ title: "Discharge summary", body: emptyState(a.admission_status === "Admitted (ongoing)" ? "The patient is still admitted - no discharge summary yet." : "No discharge summary recorded.") });
    const sec = (t, v) => `<h3 style="margin:12px 0 4px">${t}</h3><div>${Array.isArray(v) ? `<ul style="margin:0;padding-left:18px">${v.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : esc(v || "–")}</div>`;
    openModal({ title: `Discharge summary · ${s.admission_id}`, wide: true, body: `<div class="small muted">${fmtDate(s.admission_date)} → ${fmtDate(s.discharge_date)} · ${esc(s.department)} · ${esc(s.admission_type)} · ${esc(s.responsible_doctor_name)}</div>
      ${sec("Presenting complaints", s.presenting_complaints)}${sec("Relevant previous history", s.relevant_previous_medical_history)}${sec("Examination", s.examination_findings)}
      ${sec("Investigations", s.investigations_performed)}${sec("Confirmed diagnosis", s.confirmed_diagnosis)}${sec("Treatment", s.treatment_provided)}${sec("Hospital course", s.hospital_course)}
      ${sec("Condition at discharge", `${s.condition_at_discharge} (${s.discharge_disposition})`)}${sec("Discharge medications", s.discharge_medications.length ? s.discharge_medications : ["None"])}
      ${sec("Follow-up", s.follow_up_instructions + (s.follow_up_date ? ` · review on ${s.follow_up_date}` : ""))}<p class="small muted">${esc(s.record_note)}</p>` });
  });
}

// ---------------------------------------------------------------- portal data, restricted view, editing
function apptTable(rows) {
  return table([{ key: "appointment_id", label: "Appointment", render: (a) => `<span class="mono">${esc(a.appointment_id)}</span>` },
    { key: "appt_date", label: "When", render: (a) => `${fmtDate(a.appt_date)} ${esc(a.appt_time)}` }, { key: "doctor_name", label: "Doctor", render: (a) => `${esc(a.doctor_name)}<div class="tiny muted">${esc(a.department || "")}</div>` },
    { key: "reason", label: "Reason" }, { key: "status", label: "Status", render: (a) => pill(a.status) }], rows, { onRow: (a) => navigate(`#/appointments/${a.appointment_id}`), empty: "No portal appointments." });
}

function portal(body, d) {
  body.innerHTML = `<div class="grid g2"><div class="card"><div class="card-head"><h2>Appointments</h2></div><div class="card-body" id="pa"></div></div>
    <div class="card card-pad"><h2>Registration intake</h2><div id="pi" style="margin-top:8px"></div></div>
    <div class="card card-pad span-all"><h2>Consultations recorded in the portal</h2><div id="pc" style="margin-top:8px"></div></div></div>`;
  $("#pa", body).append(apptTable(d.appointments || []));
  const it = d.intake;
  $("#pi", body).innerHTML = it ? `<div class="small"><span class="reported-tag">${esc(it.label)}</span><div style="margin-top:6px">${it.address_line ? `Address: ${esc(it.address_line)}<br>` : ""}
    ${Object.entries(it.reported).map(([k, v]) => `${esc(k.replace(/_/g, " "))}: <b>${esc(v || "–")}</b>`).join("<br>")}</div><div class="tiny muted" style="margin-top:6px">Registered ${esc(it.registered_at)} by ${esc(it.registered_by)} (${esc(it.source)})</div></div>`
    : `<div class="small muted">Registered before the portal existed (no intake record).</div>`;
  const pc = $("#pc", body);
  if (d.portal_consultations?.length) d.portal_consultations.forEach((c) => pc.append(consultCard(c))); else pc.innerHTML = `<div class="small muted">No portal consultations yet.</div>`;
}

function basicProfile(root, d) {
  const p = d.patient;
  const kv = (k, v) => `<div class="kv"><div class="k">${k}</div><div class="v">${v || "–"}</div></div>`;
  root.innerHTML = `<div class="page-head"><div><a href="#/patients" class="small">${icon("back", 13)} Patient search</a><h1 style="margin-top:4px">${esc(p.first_name)} ${esc(p.last_name)}</h1>
      <div class="sub">${esc(p.user_id)} · ${pill(p.patient_status)}</div></div>
      <div style="display:flex;gap:8px">${can("appointments.book") ? `<a class="btn primary" href="#/book?patient=${esc(p.user_id)}">${icon("calendar", 14)} Book appointment</a>` : ""}
      ${can("patients.update_contact") ? `<button class="btn" id="pEdit">${icon("edit", 14)} Update contact details</button>` : ""}</div></div>
    <div class="banner info"><span>${icon("shield", 16)}</span><div class="grow">${esc(d.note)}</div></div>
    <div class="card"><div class="profile-head"><div class="avatar lg">${initials(p.first_name + " " + p.last_name)}</div><div class="meta">
      ${kv("Age", `${esc(p.age)} years`)}${kv("Date of birth", fmtDate(p.date_of_birth))}${kv("Gender", esc(p.gender))}${kv("Phone", esc(p.phone_number))}${kv("Email", esc(p.email))}
      ${kv("Address", `${esc(p.city)}, ${esc(p.state)} ${esc(p.postal_code)}`)}${kv("Emergency contact", esc(p.emergency_contact))}${kv("Preferred language", esc(p.preferred_language))}${kv("Registered", fmtDate(p.registration_date))}
    </div></div></div>
    <div class="card" style="margin-top:14px"><div class="card-head"><h2>Appointment history</h2></div><div class="card-body" id="pa"></div></div>`;
  $("#pa", root).append(apptTable(d.appointments));
  const eb = $("#pEdit", root);
  if (eb) eb.onclick = () => editPatient(p, () => renderProfile(root, p.user_id));
}

async function editPatient(p, reload) {
  const meta = await getMeta();
  const full = can("patients.update_demographics");
  const f = (k, l, attrs = "") => `<label class="field">${l}<input class="input" name="${k}" value="${esc(p[k] ?? "")}" ${attrs}></label>`;
  const sel = (k, l, opts) => `<label class="field">${l}<select class="input" name="${k}"><option value="">—</option>${opts.map((o) => `<option ${o === p[k] ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></label>`;
  const m = openModal({ title: `Update ${p.first_name} ${p.last_name} (${p.user_id})`, wide: true, body: `<form id="pe" class="form-grid">
    ${full ? f("first_name", "First name") + f("last_name", "Last name") + f("date_of_birth", "Date of birth", 'type="date"') + sel("gender", "Gender", meta.genders)
      + sel("blood_group", "Blood group", meta.blood_groups_valid) + sel("marital_status", "Marital status", ["Single", "Married", "Widowed", "Divorced", "Not applicable (minor)"]) + f("occupation", "Occupation") : ""}
    ${f("phone_number", "Mobile number")}${f("email", "Email")}${f("city", "City")}${f("state", "State")}${f("postal_code", "PIN code")}${f("emergency_contact", "Emergency contact")}${f("preferred_language", "Preferred language")}
    ${full ? f("insurance_provider", "Insurance provider") + f("insurance_policy_id", "Insurance policy ID") : ""}
    ${can("patients.manage_status") && p.patient_status !== "Deceased" ? `<label class="field">Patient status<select class="input" name="patient_status"><option ${p.patient_status === "Active" ? "selected" : ""}>Active</option><option ${p.patient_status === "Inactive" ? "selected" : ""}>Inactive</option></select></label>` : ""}
    </form><div class="small muted" style="margin-top:8px">${full ? "Only changed fields are submitted." : "Reception staff can update contact details only; identity changes need the Super Admin."}</div>`,
  foot: `<button class="btn" data-x>Close</button><button class="btn primary" id="peGo">Review changes</button>` });
  $("#peGo", m.el).onclick = async () => {
    const form = $("#pe", m.el);
    const v = formData(form);
    const changes = Object.fromEntries(Object.entries(v).filter(([k, val]) => String(p[k] ?? "") !== val));
    if (!Object.keys(changes).length) { m.close(); return; }
    const res = await api.put(`/api/patients/${p.user_id}`, changes).catch((e) => ({ ok: false, error: e.message }));
    markErrors(form, res);
    if (res.ok) { m.close(); proposeFlow(Promise.resolve(res), { title: "Confirm patient update", onDone: reload }); }
    else if (res.errors?._) markErrors(form, { errors: {} }), alert(res.errors._);
  };
}
