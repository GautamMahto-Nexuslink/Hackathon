// Prescriptions & lab requests issued through the portal (doctor: own; Super Admin: all).
import { api } from "../api.js";
import { navigate } from "../main.js";
import { $, esc, fmtDate, loading, role, table } from "../ui.js";

export async function render(root) {
  root.innerHTML = loading();
  const r = await api.get("/api/consultations");
  const rx = r.items.flatMap((c) => c.prescriptions.map((p) => ({ ...p, patient: c.patient_name, patient_id: c.patient_id, date: c.created_at, appointment_id: c.appointment_id })));
  const labs = r.items.flatMap((c) => c.lab_requests.map((t) => ({ ...t, patient: c.patient_name, patient_id: c.patient_id, date: c.created_at, appointment_id: c.appointment_id })));
  root.innerHTML = `<div class="page-head"><div><h1>Prescriptions & lab requests</h1><div class="sub">${role() === "doctor" ? "Issued by you" : "All portal entries"} through the consultation workspace (${r.items.length} consultations). Historical prescriptions are in each patient's record.</div></div></div>
    <div class="grid g2"><div class="card"><div class="card-head"><h2>Prescriptions (${rx.length})</h2></div><div class="card-body" id="cRx"></div></div>
    <div class="card"><div class="card-head"><h2>Lab requests (${labs.length})</h2></div><div class="card-body" id="cLab"></div></div>
    <div class="card span-all"><div class="card-head"><h2>Consultations</h2></div><div class="card-body" id="cAll"></div></div></div>`;
  const open = (x) => navigate(`#/consult/${x.appointment_id}`);
  $("#cRx", root).append(table([{ key: "date", label: "Date", render: (x) => fmtDate(x.date) }, { key: "patient", label: "Patient", render: (x) => `${esc(x.patient)}<div class="tiny muted">${esc(x.patient_id)}</div>` },
    { key: "medication_name", label: "Medicine", render: (x) => `${esc(x.medication_name)} ${esc(x.strength)}<div class="tiny muted">${esc(x.dosage)} · ${esc(x.frequency)} · ${esc(x.duration_days)} d</div>` }], rx, { onRow: open, empty: "No prescriptions yet." }));
  $("#cLab", root).append(table([{ key: "date", label: "Date", render: (x) => fmtDate(x.date) }, { key: "patient", label: "Patient" }, { key: "test_name", label: "Test" },
    { key: "urgency", label: "Urgency" }, { key: "status", label: "Status" }], labs, { onRow: open, empty: "No lab requests yet." }));
  $("#cAll", root).append(table([{ key: "created_at", label: "Date" }, { key: "patient_name", label: "Patient" }, { key: "appointment_id", label: "Appointment" },
    { key: "diagnoses", label: "Diagnoses", render: (x) => esc(x.diagnoses.map((d) => `${d.name} (${d.code})`).join("; ")) },
    { key: "notes", label: "Notes", render: (x) => esc((x.notes || "").slice(0, 120)) }], r.items, { onRow: open, empty: "No consultations recorded in the portal yet." }));
}
