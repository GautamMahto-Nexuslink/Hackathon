// My profile: account details and password change.
import { api } from "../api.js";
import { icon } from "../icons.js";
import { $, esc, formData, pill, session, toast } from "../ui.js";

export async function render(root) {
  const u = session.user;
  root.innerHTML = `<div class="page-head"><div><h1>My profile</h1><div class="sub">${esc(u.role_label)} account</div></div></div>
    <div class="grid g2"><div class="card card-pad"><h2>Account</h2><div class="small" style="display:grid;grid-template-columns:150px 1fr;gap:6px 10px;margin-top:10px">
      <span class="muted">Name</span><span>${esc(u.full_name || "")}</span><span class="muted">Username</span><span class="mono">${esc(u.username)}</span>
      <span class="muted">Email</span><span>${esc(u.email || "–")} ${u.email ? (u.email_verified ? pill("verified", "ok") : pill("pending verification", "warn")) : ""}</span>
      <span class="muted">Role</span><span>${esc(u.role_label)}</span>${u.doctor ? `<span class="muted">Doctor record</span><span>${esc(u.doctor.doctor_name)} · ${esc(u.doctor.specialization)} · ${esc(u.doctor.department)} (${esc(u.doctor.doctor_id)})</span>` : ""}
      <span class="muted">Status</span><span>${pill(u.status, u.status === "active" ? "ok" : "warn")}</span><span class="muted">Last sign-in</span><span>${esc(u.last_login_at || "")}</span>
      <span class="muted">Permissions</span><span>${u.permissions.map((p) => `<span class="pill info" style="margin:0 4px 4px 0">${esc(p)}</span>`).join("")}</span></div>
      ${u.default_password_in_use ? `<div class="banner warn" style="margin-top:12px"><span>${icon("alert", 16)}</span><div class="grow">This account still uses the default demo password. Change it below.</div></div>` : ""}</div>
    <div class="card card-pad"><h2>Change password</h2><form id="pw" style="display:grid;gap:10px;margin-top:10px">
      <label class="field">Current password<input class="input" type="password" name="current_password" autocomplete="current-password" required></label>
      <label class="field">New password<input class="input" type="password" name="new_password" autocomplete="new-password" required placeholder="8+ characters, letters and numbers"></label>
      <label class="field">Repeat new password<input class="input" type="password" name="repeat" autocomplete="new-password" required></label>
      <div class="err-msg" id="pwErr"></div><button class="btn primary" type="submit">Save new password</button>
      <div class="tiny muted">Changing your password signs you out on other devices.</div></form></div></div>`;
  $("#pw", root).onsubmit = async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    if (f.new_password !== f.repeat) { $("#pwErr", root).textContent = "The new passwords do not match."; return; }
    const r = await api.post("/api/auth/change-password", f).catch((x) => ({ ok: false, error: x.message }));
    $("#pwErr", root).textContent = r.ok ? "" : r.error;
    if (r.ok) { toast("Password changed", "ok"); e.target.reset(); }
  };
}
