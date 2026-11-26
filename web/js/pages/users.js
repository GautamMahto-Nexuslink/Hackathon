// Super Admin: doctor approvals, receptionist accounts, doctor logins, roles & extra permissions, password resets.
import { api } from "../api.js";
import { icon } from "../icons.js";
import { navigate } from "../main.js";
import { $, $$, errorState, esc, formData, h, loading, markErrors, openModal, pill, proposeFlow, table } from "../ui.js";

let tab = "pending";

export async function render(root) {
  root.innerHTML = loading();
  let d;
  try { d = await api.get("/api/users"); } catch (e) { root.innerHTML = errorState(e); return; }
  const reload = () => render(root);
  const pending = d.items.filter((u) => u.status === "pending_approval");
  root.innerHTML = `<div class="page-head"><div><h1>Users & roles</h1><div class="sub">Every account change is confirmed before it is saved and recorded in the audit log.</div></div>
    <div style="display:flex;gap:8px"><button class="btn" id="newDocLogin">${icon("stethoscope", 14)} Doctor login</button><button class="btn primary" id="newRec">${icon("user-plus", 14)} New receptionist</button></div></div>
    <div class="card" style="padding:0 8px"><div class="tabs" id="uTabs">${[["pending", `Doctor approvals (${pending.length})`], ["receptionist", "Receptionists"], ["doctor", "Doctor accounts"], ["admin", "Super Admins"],
      ["resets", `Password resets (${d.resets.length})`], ["roles", "Roles & permissions"]].map(([k, l]) => `<button class="tab ${k === tab ? "on" : ""}" data-k="${k}">${l}</button>`).join("")}</div></div>
    <div class="card" style="margin-top:14px" id="uBody"></div>`;
  $$("#uTabs .tab", root).forEach((b) => (b.onclick = () => { tab = b.dataset.k; render(root); }));
  $("#newRec", root).onclick = () => createModal("receptionist", d, reload);
  $("#newDocLogin", root).onclick = () => createModal("doctor", d, reload);
  const body = $("#uBody", root);
  const cols = [{ key: "full_name", label: "Name", render: (u) => `<b>${esc(u.full_name || "")}</b><div class="tiny muted">${esc(u.user_id)} · ${esc(u.username)}</div>` },
    { key: "role_label", label: "Role", render: (u) => `${esc(u.role_label)}${u.doctor_id ? `<div class="tiny muted">${esc(u.doctor_id)}</div>` : ""}` },
    { key: "status", label: "Status", render: (u) => pill(u.status.replace("_", " "), u.status === "active" ? "ok" : u.status === "pending_approval" ? "warn" : "muted-pill") + (u.must_change_password ? `<div class="tiny muted">must change password</div>` : "") },
    { key: "email", label: "Email", render: (u) => `${esc(u.email || "–")}${u.email ? `<div class="tiny ${u.email_verified ? "" : "muted"}">${u.email_verified ? "verified" : "pending verification"}</div>` : ""}` },
    { key: "last_login_at", label: "Last sign-in", render: (u) => esc(u.last_login_at || "never") },
    { key: "appointments_booked", label: "Bookings", num: true }, { key: "a", label: "", render: () => "" }];
  if (tab === "pending") {
    body.append(table([{ key: "full_name", label: "Applicant", render: (u) => `<b>${esc(u.full_name)}</b><div class="tiny muted">${esc(u.email)} · ${esc(u.mobile || "")}</div>` },
      { key: "reg", label: "Department / specialization", render: (u) => `${esc(u.registration?.doctor?.department || "")}<div class="tiny muted">${esc(u.registration?.doctor?.specialization || "")}</div>` },
      { key: "q", label: "Qualification · experience", render: (u) => `${esc(u.registration?.doctor?.qualification || "")}<div class="tiny muted">${esc(u.registration?.doctor?.experience_years || "")} years · reg. no. ${esc(u.registration?.registration_number || "not provided")}</div>` },
      { key: "created_at", label: "Registered" }, { key: "a", label: "", render: () => "" }], pending, { empty: "No doctor registrations are waiting for approval." }));
    $$("tbody tr", body).forEach((tr, i) => {
      const u = pending[i];
      const ap = h(`<button class="btn sm primary">${icon("check", 12)} Approve</button>`), rj = h(`<button class="btn sm">Reject</button>`);
      ap.onclick = () => proposeFlow(api.post(`/api/users/${u.user_id}/approval`, { decision: "approve" }), { title: "Approve doctor", onDone: reload });
      rj.onclick = () => proposeFlow(api.post(`/api/users/${u.user_id}/approval`, { decision: "reject" }), { title: "Reject registration", onDone: reload });
      tr.lastElementChild.append(ap, " ", rj);
    });
  } else if (tab === "resets") {
    body.append(table([{ key: "full_name", label: "User" }, { key: "username", label: "Username" }, { key: "role", label: "Role" }, { key: "requested_at", label: "Requested" }, { key: "a", label: "", render: () => "" }],
      d.resets, { empty: "No open password-reset requests." }));
    $$("tbody tr", body).forEach((tr, i) => { const b = h(`<button class="btn sm primary">${icon("key", 12)} Issue temporary password</button>`); b.onclick = () => proposeFlow(api.post(`/api/users/${d.resets[i].user_id}/reset-password`), { onDone: reload }); tr.lastElementChild.append(b); });
  } else if (tab === "roles") {
    const roles = Object.keys(d.role_permissions);
    body.append(h(`<div class="card-body"><div class="small muted" style="margin-bottom:8px">Permissions are enforced on the server for every request. The Super Admin can grant extra permissions to individual accounts (Edit → Extra permissions).</div>
      <div class="table-wrap"><table class="tbl"><thead><tr><th>Permission</th>${roles.map((r) => `<th>${esc(r)}</th>`).join("")}</tr></thead><tbody>
      ${Object.entries(d.permissions).map(([p, l]) => `<tr><td><b class="mono">${esc(p)}</b><div class="tiny muted">${esc(l)}</div></td>${roles.map((r) => `<td>${d.role_permissions[r].includes(p) ? icon("check", 14) : ""}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div>`));
  } else {
    const rows = d.items.filter((u) => u.role === tab && u.status !== "pending_approval");
    body.append(table(cols, rows, { empty: "No accounts." }));
    $$("tbody tr", body).forEach((tr, i) => {
      const u = rows[i];
      const e = h(`<button class="btn sm">${icon("edit", 12)} Edit</button>`), r = h(`<button class="btn sm">${icon("key", 12)} Reset password</button>`), a = h(`<button class="btn sm ghost">Activity</button>`);
      e.onclick = () => editModal(u, d, reload);
      r.onclick = () => proposeFlow(api.post(`/api/users/${u.user_id}/reset-password`), { onDone: reload });
      a.onclick = () => navigate(`#/audit?user=${u.user_id}`);
      tr.lastElementChild.append(e, " ", r, " ", a);
    });
  }
}

function createModal(role, d, reload) {
  const docOpts = d.doctors_without_login.map((x) => `<option value="${x.doctor_id}">${esc(x.doctor_name)} · ${esc(x.department)} (${x.doctor_id})</option>`).join("");
  const m = openModal({ title: role === "doctor" ? "Create a doctor login" : "New receptionist account", body: `<form id="cu" class="form-grid">
    ${role === "doctor" ? `<label class="field full"><span class="req">Doctor record</span><select class="input" name="doctor_id"><option value="">Choose…</option>${docOpts}</select></label>
      <label class="field full"><span class="req">Doctor's Gmail address</span><input class="input" name="email" type="email" placeholder="name@gmail.com"></label>
      <div class="full small muted">The initial password is the default doctor password from server configuration; the doctor must change it at first sign-in. The email shows as pending verification.</div>`
    : `<label class="field"><span class="req">Full name</span><input class="input" name="full_name"></label><label class="field"><span class="req">Username</span><input class="input" name="username" placeholder="e.g. priya.nair"></label>
      <label class="field">Email (optional)<input class="input" name="email" type="email"></label><label class="field">Mobile (optional)<input class="input" name="mobile"></label>
      <div class="full small muted">A one-time temporary password is generated after you confirm; the receptionist must change it at first sign-in.</div>`}</form>`,
  foot: `<button class="btn" data-x>Close</button><button class="btn primary" id="cuGo">Review</button>` });
  $("#cuGo", m.el).onclick = async () => {
    const form = $("#cu", m.el);
    const res = await api.post("/api/users", { role, ...formData(form) }).catch((e) => ({ ok: false, error: e.message }));
    markErrors(form, res);
    if (res.ok) { m.close(); proposeFlow(Promise.resolve(res), { onDone: reload }); }
  };
}

function editModal(u, d, reload) {
  const m = openModal({ title: `Edit ${u.full_name || u.username}`, body: `<form id="eu" class="form-grid">
    <label class="field">Full name<input class="input" name="full_name" value="${esc(u.full_name || "")}"></label>
    <label class="field">Email<input class="input" name="email" value="${esc(u.email || "")}"></label>
    <label class="field">Mobile<input class="input" name="mobile" value="${esc(u.mobile || "")}"></label>
    <label class="field">Status<select class="input" name="status"><option ${u.status === "active" ? "selected" : ""}>active</option><option ${u.status === "inactive" ? "selected" : ""}>inactive</option></select></label>
    ${u.role !== "doctor" ? `<label class="field">Role<select class="input" name="role"><option value="receptionist" ${u.role === "receptionist" ? "selected" : ""}>Receptionist</option><option value="admin" ${u.role === "admin" ? "selected" : ""}>Super Admin</option></select></label>` : ""}
    <label class="field" style="flex-direction:row;gap:8px;align-items:center"><input type="checkbox" name="email_verified" ${u.email_verified ? "checked" : ""}> Email verified (checked manually)</label>
    <div class="field full">Extra permissions (in addition to the role)<div class="days" style="margin-top:4px">${d.grantable.map((p) => `<label title="${esc(d.permissions[p])}"><input type="checkbox" name="perm" value="${p}" ${u.extra_permissions.includes(p) ? "checked" : ""} ${u.permissions.includes(p) && !u.extra_permissions.includes(p) ? "disabled" : ""}> ${esc(p)}</label>`).join("")}</div></div></form>`,
  foot: `<button class="btn" data-x>Close</button><button class="btn primary" id="euGo">Review changes</button>`, wide: true });
  $("#euGo", m.el).onclick = async () => {
    const f = $("#eu", m.el);
    const body = { full_name: f.full_name.value, email: f.email.value, mobile: f.mobile.value, status: f.status.value, email_verified: f.email_verified.checked,
      extra_permissions: [...f.querySelectorAll('[name="perm"]:checked')].map((x) => x.value) };
    if (f.role) body.role = f.role.value;
    const res = await api.put(`/api/users/${u.user_id}`, body).catch((e) => ({ ok: false, error: e.message }));
    markErrors(f, res);
    if (res.ok) { m.close(); proposeFlow(Promise.resolve(res), { onDone: reload }); } else if (res.errors?._) markErrors(f, res);
  };
}
