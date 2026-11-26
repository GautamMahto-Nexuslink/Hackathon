// Departments: doctors per department and status; assigning a doctor to another department goes through the doctor-update confirmation.
import { api, getMeta } from "../api.js";
import { icon } from "../icons.js";
import { $, esc, h, loading, num, openModal, pill, proposeFlow, table } from "../ui.js";

export async function render(root) {
  root.innerHTML = loading();
  const [meta, docs, appts] = await Promise.all([getMeta(), api.get("/api/doctors", { page_size: 200 }), api.get("/api/appointments/overview")]);
  const byDept = Object.fromEntries(meta.departments.map((d) => [d, []]));
  docs.rows.forEach((d) => (byDept[d.department] ||= []).push(d));
  const apptBy = Object.fromEntries(appts.by_department);
  root.innerHTML = `<div class="page-head"><div><h1>Departments</h1><div class="sub">${meta.departments.length} departments (from the hospital's synthetic policy file). Department definitions are part of the dataset and are not edited here; doctors can be reassigned.</div></div></div>
    <div class="card" id="dBody"></div>`;
  const rows = meta.departments.map((d) => ({ dept: d, total: byDept[d].length, active: byDept[d].filter((x) => x.doctor_status === "Active").length,
    specs: [...new Set(byDept[d].map((x) => x.specialization))].join(", "), appts: apptBy[d] || 0 }));
  $("#dBody", root).append(table([{ key: "dept", label: "Department", render: (r) => `<b>${esc(r.dept)}</b>` }, { key: "specs", label: "Specializations" },
    { key: "total", label: "Doctors", num: true }, { key: "active", label: "Active", num: true }, { key: "appts", label: "Portal appointments", num: true }], rows,
  { onRow: (r) => deptModal(r.dept, byDept[r.dept], meta) }));
}

function deptModal(dept, docs, meta) {
  const m = openModal({ title: dept, wide: true, body: "" });
  m.body.append(table([{ key: "doctor_name", label: "Doctor", render: (d) => `<b>${esc(d.doctor_name)}</b><div class="tiny muted">${esc(d.doctor_id)} · ${esc(d.specialization)}</div>` },
    { key: "doctor_status", label: "Status", render: (d) => pill(d.doctor_status) }, { key: "availability_days", label: "OPD days" },
    { key: "fee", label: "Fee", render: (d) => `₹${num(d.consultation_fee)}` }, { key: "a", label: "", render: () => "" }], docs, { empty: "No doctors in this department." }));
  m.body.querySelectorAll("tbody tr").forEach((tr, i) => {
    const d = docs[i];
    const b = h(`<button class="btn sm">${icon("edit", 12)} Assign to another department</button>`);
    b.onclick = () => {
      const sel = prompt(`Move ${d.doctor_name} to which department?\n${meta.departments.filter((x) => x !== dept).join(", ")}`);
      if (sel) { m.close(); proposeFlow(api.put(`/api/doctors/${d.doctor_id}`, { department: sel }), { title: "Confirm department assignment", onDone: () => location.reload() }); }
    };
    tr.lastElementChild.append(b);
  });
}
