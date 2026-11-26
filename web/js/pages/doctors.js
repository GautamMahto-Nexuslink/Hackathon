import { api, getMeta } from "../api.js";
import { chartCard } from "../charts.js";
import { icon } from "../icons.js";
import { $, $$, actionCard, debounce, errorState, esc, fmtDate, h, initials, loading, num, openModal, pager, pill, table, toast } from "../ui.js";

const st = { search: "", department: "", specialization: "", status: "", day: "", min_exp: "", max_exp: "", surgeons: "", page: 1, page_size: 25, sort: "doctor_id", order: "asc" };
let OPTS = null;

export async function render(root, args) {
  OPTS = OPTS || (await api.get("/api/doctors/options"));
  root.innerHTML = `<div class="page-head"><div><h1>Doctors</h1><div class="sub">Every change needs an explicit confirmation and is recorded in the audit log. Doctors with patient history can only be deactivated.</div></div>
    <button class="btn primary" id="addDoc">${icon("plus", 15)} Add doctor</button></div>
    <div class="kpis" id="docCounts"></div>
    <div class="card" style="margin-top:16px"><div class="filters">
      <label class="field" style="flex:1;min-width:220px">Search<input class="input" id="dSearch" placeholder="Name, ID, specialization, department…" value="${esc(st.search)}"></label>
      ${sel("department", "Department", OPTS.departments)}${sel("specialization", "Specialization", OPTS.specializations)}${sel("status", "Status", OPTS.statuses)}
      ${sel("day", "Available on", OPTS.days)}
      <label class="field">Experience ≥<input class="input" type="number" id="f_min_exp" min="0" max="60" style="width:80px" value="${st.min_exp}"></label>
      <label class="field">≤<input class="input" type="number" id="f_max_exp" min="0" max="60" style="width:80px" value="${st.max_exp}"></label>
      <label class="field">Surgeons<select class="input" id="f_surgeons"><option value="">All</option><option value="1" ${st.surgeons ? "selected" : ""}>Only surgeons</option></select></label>
      <label class="field">&nbsp;<button class="btn ghost" id="dClear">Clear filters</button></label></div><div id="dTable"></div></div>
    <details class="card" style="margin-top:16px" id="auditBox"><summary class="card-pad" style="cursor:pointer;font-weight:600">Audit log - doctor additions, updates, deactivations</summary><div id="audit"></div></details>`;
  function sel(k, label, opts) { return `<label class="field">${label}<select class="input" id="f_${k}" style="max-width:220px"><option value="">Any</option>${opts.map((o) => `<option ${o === st[k] ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></label>`; }
  const load = async () => {
    const t = $("#dTable", root);
    t.innerHTML = loading();
    try {
      const r = await api.get("/api/doctors", Object.fromEntries(Object.entries(st).filter(([, v]) => v !== "")));
      $("#docCounts", root).innerHTML = ["Active", "On Leave", "Inactive", "Retired", "Resigned"].filter((k) => r.counts[k]).map((k) =>
        `<div class="card kpi"><div class="ico ${k === "Active" ? "ok" : k === "On Leave" ? "warn" : ""}">${icon("stethoscope")}</div><div><div class="lbl">${k}</div><div class="val">${num(r.counts[k])}</div></div></div>`).join("");
      t.innerHTML = "";
      t.append(table([
        { key: "doctor_id", label: "ID", sortable: true, render: (d) => `<span class="mono">${esc(d.doctor_id)}</span>` },
        { key: "doctor_name", label: "Doctor", sortable: true, render: (d) => `<div style="display:flex;gap:8px;align-items:center"><div class="avatar" style="width:28px;height:28px;font-size:10px;background:var(--primary-soft);color:var(--primary)">${initials(d.doctor_name)}</div><b>${esc(d.doctor_name)}</b></div>` },
        { key: "specialization", label: "Specialization", sortable: true }, { key: "department", label: "Department", sortable: true }, { key: "qualification", label: "Qualification" },
        { key: "experience_years", label: "Exp.", num: true }, { key: "consultation_fee", label: "Fee", num: true, render: (d) => (+d.consultation_fee ? "₹" + num(d.consultation_fee) : "–") },
        { key: "availability_days", label: "OPD", render: (d) => `<div class="small">${esc(d.availability_days)}</div><div class="tiny muted">${esc(d.consultation_start_time)}–${esc(d.consultation_end_time)}${d.evening_consultation ? " · " + esc(d.evening_consultation) : ""}</div>` },
        { key: "emergency_availability", label: "Emergency", render: (d) => `<span class="small">${esc(d.emergency_availability)}</span>` },
        { key: "doctor_status", label: "Status", sortable: true, render: (d) => pill(d.doctor_status) },
        { key: "_a", label: "Actions", render: (d) => `<div style="display:flex;gap:4px" onclick="event.stopPropagation()"><button class="btn sm" data-e="${d.doctor_id}" title="Edit">${icon("edit", 13)}</button><button class="btn sm" data-r="${d.doctor_id}" title="Remove / deactivate">${icon("trash", 13)}</button></div>` },
      ], r.rows, {
        onRow: (d) => detail(d.doctor_id), sort: { key: st.sort, order: st.order },
        onSort: (k) => { st.order = st.sort === k && st.order === "asc" ? "desc" : "asc"; st.sort = k; load(); }, empty: "No doctors match these filters.",
      }));
      $$("[data-e]", t).forEach((b) => (b.onclick = (e) => { e.stopPropagation(); editForm(r.rows.find((x) => x.doctor_id === b.dataset.e), load); }));
      $$("[data-r]", t).forEach((b) => (b.onclick = (e) => { e.stopPropagation(); removeFlow(b.dataset.r, load); }));
      t.append(pager({ total: r.total, page: r.page, size: r.page_size, onPage: (p) => { st.page = p; load(); }, onSize: (s) => { st.page_size = s; st.page = 1; load(); } }));
    } catch (e) { t.innerHTML = errorState(e); }
  };
  $("#dSearch", root).addEventListener("input", debounce((e) => { st.search = e.target.value; st.page = 1; load(); }, 300));
  ["department", "specialization", "status", "day", "min_exp", "max_exp", "surgeons"].forEach((k) => ($("#f_" + k, root).onchange = (e) => { st[k] = e.target.value; st.page = 1; load(); }));
  $("#dClear", root).onclick = () => { Object.assign(st, { search: "", department: "", specialization: "", status: "", day: "", min_exp: "", max_exp: "", surgeons: "", page: 1 }); render(root, []); };
  $("#addDoc", root).onclick = () => editForm(null, load);
  $("#auditBox", root).addEventListener("toggle", async (e) => {
    if (!e.target.open) return;
    const r = await api.get("/api/audit", { limit: 50 });
    const box = $("#audit", root); box.innerHTML = "";
    box.append(table([{ key: "ts", label: "Time" }, { key: "operation", label: "Operation" }, { key: "doctor_id", label: "Doctor" }, { key: "origin", label: "Origin" },
      { key: "result", label: "Result", render: (a) => pill(a.result, a.result === "success" ? "ok" : a.result === "failed" ? "bad" : "muted-pill") },
      { key: "details", label: "Details", render: (a) => esc(a.details?.preview || a.details?.error || "") }, { key: "action_id", label: "Action ID", render: (a) => `<span class="mono">${esc(a.action_id)}</span>` }],
    r.items, { empty: "No doctor changes yet." }));
  });
  load();
  if (args[0]) detail(args[0]);
}

async function detail(id) {
  const m = openModal({ title: "Doctor profile", body: loading(), wide: true });
  try {
    const r = await api.get(`/api/doctors/${id}`);
    const d = r.doctor, s = r.stats;
    m.body.innerHTML = `<div style="display:flex;gap:14px;align-items:center"><div class="avatar lg" style="background:var(--primary-soft);color:var(--primary)">${initials(d.doctor_name)}</div>
      <div><h2>${esc(d.doctor_name)} ${pill(d.doctor_status)}</h2><div class="muted">${esc(d.doctor_id)} · ${esc(d.specialization)} · ${esc(d.department)} · ${esc(d.qualification)} · ${esc(d.experience_years)} years</div></div></div>
      <div class="grid g3" style="margin-top:14px">
        <div class="card card-pad small"><h3>Consultation</h3>Fee: <b>₹${num(d.consultation_fee)}</b><br>OPD: ${esc(d.availability_days)}, ${esc(d.consultation_start_time)}–${esc(d.consultation_end_time)}${d.evening_consultation ? `<br>Evening: ${esc(d.evening_consultation)}` : ""}<br>Emergency: ${esc(d.emergency_availability)}</div>
        <div class="card card-pad small"><h3>Operations</h3>${d.performs_surgery === "Yes" ? `${esc(d.operation_days)}, ${esc(d.operation_start_time)}–${esc(d.operation_end_time)}<br>Fee range: ${esc(d.operation_fee_range)}` : "Does not operate"}</div>
        <div class="card card-pad small"><h3>Employment</h3>Joined ${fmtDate(d.joining_date)}${d.exit_date ? `<br>Exit ${fmtDate(d.exit_date)}` : ""}<br>Gender: ${esc(d.gender)}</div></div>
      <div class="mini-kpis" style="margin:14px 0">${[["Patients seen", s.patients], ["Consultations", s.consultations], ["Admissions (attending)", s.admissions], ["Surgeries", s.surgeries], ["Prescriptions", s.prescriptions], ["Primary doctor for", s.primary_doctor_for]]
        .map(([l, v]) => `<div class="mini"><div class="v">${num(v)}</div><div class="l">${l}</div></div>`).join("")}</div>
      <div class="small muted">${esc(r.note)}</div><div class="grid g2" id="dd" style="margin-top:12px"></div>`;
    const dd = $("#dd", m.body);
    if (r.consultations_by_year.labels.length) dd.append(chartCard(r.consultations_by_year, { compact: true }));
    dd.append(h(`<div class="card card-pad"><h3>Most frequent diagnoses</h3>${r.top_diagnoses.map((x) => `<div class="small" style="display:flex;justify-content:space-between;padding:3px 0;border-bottom:1px solid var(--line-2)"><span>${esc(x.diagnosis)}</span><b>${num(x.n)}</b></div>`).join("") || '<div class="muted small">None</div>'}
      <h3 style="margin-top:12px">Upcoming operations</h3>${r.upcoming_operations.map((o) => `<div class="small">${fmtDate(o.operation_date)} ${esc(o.operation_start_time)} · ${esc(o.operation_type)} · ${esc(o.operation_theatre_id)}</div>`).join("") || '<div class="muted small">None scheduled</div>'}</div>`));
    m.foot && m.foot.remove();
    m.body.append(h(`<div style="display:flex;gap:8px;justify-content:flex-end;margin-top:14px"><button class="btn" data-ed>${icon("edit", 14)} Edit</button><button class="btn" data-rm>${icon("trash", 14)} Remove / deactivate</button></div>`));
    $("[data-ed]", m.body).onclick = () => { m.close(); editForm(d, () => location.reload()); };
    $("[data-rm]", m.body).onclick = () => { m.close(); removeFlow(d.doctor_id, () => location.reload()); };
  } catch (e) { m.body.innerHTML = errorState(e); }
}

const FIELDS = [["doctor_name", "Doctor name", "text", true], ["gender", "Gender", "gender"], ["department", "Department", "department", true], ["specialization", "Specialization", "spec", true],
  ["qualification", "Qualification", "text", true], ["experience_years", "Experience (years)", "number", true], ["consultation_fee", "Consultation fee (₹)", "number", true],
  ["operation_fee_range", "Operation fee range", "text"], ["availability_days", "OPD days", "days", true], ["consultation_start_time", "OPD start", "time", true],
  ["consultation_end_time", "OPD end", "time", true], ["evening_consultation", "Evening OPD (e.g. 17:00-19:00)", "text"], ["operation_days", "Operation days", "days"],
  ["operation_start_time", "Operation start", "time"], ["operation_end_time", "Operation end", "time"], ["emergency_availability", "Emergency availability", "emergency"], ["doctor_status", "Status", "status"]];

function editForm(doc, onDone) {
  const isNew = !doc;
  const v = (k) => (doc ? doc[k] ?? "" : { doctor_status: "Active", emergency_availability: "No" }[k] || "");
  const input = ([k, label, type, req]) => {
    let ctl;
    if (type === "days") {
      const cur = String(v(k)).split(", ");
      ctl = `<div class="days" data-days="${k}">${OPTS.days.map((d) => `<label><input type="checkbox" value="${d}" ${cur.includes(d) ? "checked" : ""}>${d}</label>`).join("")}</div>`;
    } else if (["gender", "department", "emergency", "status"].includes(type)) {
      const opts = { gender: OPTS.genders, department: OPTS.departments, emergency: OPTS.emergency, status: OPTS.statuses }[type];
      ctl = `<select class="input" name="${k}"><option value="">Select…</option>${opts.map((o) => `<option ${o === v(k) ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
    } else if (type === "spec") {
      ctl = `<input class="input" name="${k}" list="specList" value="${esc(v(k))}"><datalist id="specList">${OPTS.specializations.map((s) => `<option>${esc(s)}</option>`).join("")}</datalist>`;
    } else ctl = `<input class="input" name="${k}" type="${type === "time" ? "time" : type === "number" ? "number" : "text"}" value="${esc(v(k))}" ${type === "number" ? 'min="0"' : ""}>`;
    return `<label class="field ${type === "days" ? "full" : ""}"><span class="${req ? "req" : ""}">${esc(label)}</span>${ctl}<span class="err-msg" data-err="${k}"></span></label>`;
  };
  const m = openModal({ title: isNew ? "Add doctor" : `Edit ${doc.doctor_name} (${doc.doctor_id})`, wide: true,
    body: `<form class="form-grid" novalidate>${FIELDS.filter((f) => isNew || f[0] !== "doctor_status" || true).map(input).join("")}</form><div id="formMsg" class="small" style="margin-top:10px"></div>`,
    foot: `<button class="btn" data-x>Cancel</button><button class="btn primary" data-sub>${isNew ? "Review & add" : "Review changes"}</button>` });
  const collect = () => {
    const f = Object.fromEntries([...new FormData($("form", m.body)).entries()]);
    $$("[data-days]", m.body).forEach((g) => (f[g.dataset.days] = $$("input:checked", g).map((x) => x.value).join(", ")));
    return f;
  };
  const clientCheck = (f) => {
    const errs = {};
    FIELDS.filter((x) => x[3]).forEach(([k, label]) => { if (isNew && !String(f[k] || "").trim()) errs[k] = `${label} is required.`; });
    if (f.consultation_start_time && f.consultation_end_time && f.consultation_start_time >= f.consultation_end_time) errs.consultation_end_time = "Must be after the start time.";
    if (f.operation_days && (!f.operation_start_time || !f.operation_end_time)) errs.operation_start_time = "Operation days need start and end times.";
    if (f.operation_start_time && f.operation_end_time && f.operation_start_time >= f.operation_end_time) errs.operation_end_time = "Must be after the start time.";
    return errs;
  };
  const showErrs = (errs) => {
    $$("[data-err]", m.body).forEach((e) => (e.textContent = errs[e.dataset.err] || ""));
    $$(".input", m.body).forEach((i) => i.classList.toggle("err", !!errs[i.name]));
    $("#formMsg", m.body).innerHTML = errs._ ? `<span class="err-msg">${esc(errs._)}</span>` : "";
  };
  $("[data-sub]", m.foot).onclick = async (e) => {
    const f = collect();
    let payload = f;
    if (!isNew) payload = Object.fromEntries(Object.entries(f).filter(([k, val]) => String(doc[k] ?? "") !== String(val)));
    const errs = clientCheck(f);
    if (Object.keys(errs).length) return showErrs(errs);
    if (!isNew && !Object.keys(payload).length) return showErrs({ _: "Nothing changed." });
    e.target.disabled = true;
    try {
      const r = isNew ? await api.post("/api/doctors", payload) : await api.put(`/api/doctors/${doc.doctor_id}`, payload);
      e.target.disabled = false;
      if (!r.ok) {
        const errs2 = { ...(r.errors || {}) };
        (r.missing_fields || []).forEach((x) => (errs2[x.field] = `${x.label} is required.`));
        return showErrs(errs2);
      }
      m.close();
      confirmModal(r, onDone);
    } catch (err) { e.target.disabled = false; showErrs({ _: err.message }); }
  };
}

function confirmModal(preview, onDone) {
  const m = openModal({ title: preview.title, body: "", wide: false });
  m.body.append(actionCard(preview, {
    onConfirm: async (id) => {
      const r = await api.post(`/api/actions/${id}/confirm`);
      if (r.ok) { toast(`${r.result.doctor_name} ${r.result.operation} (${r.result.doctor_id})`, "ok"); window.dispatchEvent(new Event("as:data-changed")); setTimeout(() => { m.close(); onDone && onDone(); }, 700); }
      return r;
    },
    onCancel: async (id) => { await api.post(`/api/actions/${id}/cancel`); setTimeout(() => m.close(), 600); },
  }));
}

async function removeFlow(id, onDone) {
  try {
    const r = await api.del(`/api/doctors/${id}`);
    if (!r.ok) return toast(r.errors?._ || r.error || "Cannot remove this doctor", "bad");
    confirmModal(r, onDone);
  } catch (e) { toast(e.message, "bad"); }
}
