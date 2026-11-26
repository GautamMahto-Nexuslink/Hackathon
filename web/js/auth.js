// Sign-in, doctor self-registration, password reset request, forced password change, pending-approval screen.
import { api } from "./api.js";
import { icon } from "./icons.js";
import { $, actionCard, errorList, esc, formData, h, markErrors, toast } from "./ui.js";

const BRAND = `<div class="brand"><div class="logo" aria-hidden="true">आ</div><div class="txt"><div class="name">Aarogya Saathi</div>
  <div class="sub">Aranya Multispeciality Hospital · synthetic demo</div></div></div>`;

function shell(html, wide = false) {
  const root = $("#auth");
  root.classList.remove("hidden");
  $("#app").classList.add("hidden");
  root.innerHTML = `<div class="auth-wrap"><div class="card auth-card ${wide ? "wide" : ""}">${BRAND}${html}</div></div>`;
  return root;
}

export function showLogin(onSignedIn, msg = "") {
  const root = shell(`<h1>Sign in</h1><div class="small muted">Super Admin, doctors and reception staff use their own accounts.</div>
    ${msg ? `<div class="banner info" style="margin-top:12px"><span>${icon("info", 16)}</span><div class="grow">${esc(msg)}</div></div>` : ""}
    <form id="loginForm" autocomplete="on">
      <label class="field">Username or email<input class="input" name="username" autocomplete="username" required autofocus></label>
      <label class="field">Password<input class="input" name="password" type="password" autocomplete="current-password" required></label>
      <div class="err-msg hidden" id="loginErr" role="alert"></div>
      <button class="btn primary" type="submit" style="height:40px;justify-content:center">${icon("login", 16)} Sign in</button>
    </form>
    <div class="auth-links"><a href="#" id="toRegister">Doctor? Register with your Gmail</a><a href="#" id="toForgot">Forgot password?</a></div>
    <div class="demo-box"><b>Demo environment (synthetic data)</b><br>Super Admin: <span class="mono">admin</span> / initial password from server config (default <span class="mono">12345</span>).<br>
      Doctors: <span class="mono">doc0001@example.com</span> … <span class="mono">doc0084@example.com</span>, initial password <span class="mono">12345</span> (must be changed at first sign-in).<br>
      Receptionists: accounts are created by the Super Admin (Users &amp; roles).</div>`);
  $("#loginForm", root).onsubmit = async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    const btn = e.target.querySelector("button");
    btn.disabled = true;
    try {
      await api.post("/api/auth/login", f);
      onSignedIn();
    } catch (err) {
      $("#loginErr", root).textContent = err.message;
      $("#loginErr", root).classList.remove("hidden");
    } finally { btn.disabled = false; }
  };
  $("#toRegister", root).onclick = (e) => { e.preventDefault(); showRegister(onSignedIn); };
  $("#toForgot", root).onclick = (e) => { e.preventDefault(); showForgot(onSignedIn); };
}

function showForgot(onSignedIn) {
  const root = shell(`<h1>Reset password</h1>
    <div class="small muted">This installation has no e-mail service. Your request goes to the Super Admin, who verifies your identity and gives you a temporary password.</div>
    <form id="fForm"><label class="field">Username or email<input class="input" name="username" required></label>
      <button class="btn primary" type="submit">Send request to the administrator</button></form>
    <div id="fMsg"></div><div class="auth-links"><a href="#" id="back">← Back to sign in</a></div>`);
  $("#fForm", root).onsubmit = async (e) => {
    e.preventDefault();
    try { const r = await api.post("/api/auth/forgot", formData(e.target)); $("#fMsg", root).innerHTML = `<div class="banner ok" style="margin-top:12px">${esc(r.message)}</div>`; }
    catch (err) { toast(err.message, "bad"); }
  };
  $("#back", root).onclick = (e) => { e.preventDefault(); showLogin(onSignedIn); };
}

async function showRegister(onSignedIn) {
  let o = { departments: [], specializations: [], days: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], emergency: [], genders: ["Male", "Female", "Other"] };
  try { o = await api.get("/api/auth/register-options"); } catch {}
  const root = shell(`<h1>Doctor registration</h1>
    <div class="small muted">Register with your Gmail address. A Super Admin must approve your account before you can see patients or appointments.
    Email ownership cannot be verified automatically here (no e-mail service), so your account shows as <b>pending verification</b>.</div>
    <form id="rForm" class="form-grid" style="margin-top:14px">
      <label class="field"><span class="req">Full name</span><input class="input" name="full_name" placeholder="e.g. Anil Mehra"></label>
      <label class="field"><span class="req">Gmail address</span><input class="input" name="email" type="email" placeholder="name@gmail.com"></label>
      <label class="field"><span class="req">Mobile number</span><input class="input" name="mobile" inputmode="tel" placeholder="10-digit mobile"></label>
      <label class="field">Gender<select class="input" name="gender"><option value="">—</option>${o.genders.map((g) => `<option>${g}</option>`).join("")}</select></label>
      <label class="field"><span class="req">Specialization</span><input class="input" name="specialization" list="specList"><datalist id="specList">${o.specializations.map((s) => `<option>${esc(s)}</option>`).join("")}</datalist></label>
      <label class="field"><span class="req">Department</span><select class="input" name="department"><option value="">Choose…</option>${o.departments.map((d) => `<option>${esc(d)}</option>`).join("")}</select></label>
      <label class="field"><span class="req">Qualification</span><input class="input" name="qualification" placeholder="MBBS, MD (Medicine)"></label>
      <label class="field"><span class="req">Years of experience</span><input class="input" name="experience_years" type="number" min="0" max="60"></label>
      <label class="field">Medical registration number<input class="input" name="registration_number" placeholder="If available"></label>
      <label class="field"><span class="req">Consultation fee (₹)</span><input class="input" name="consultation_fee" type="number" min="0"></label>
      <div class="field full"><span class="req">Availability days</span><div class="days">${o.days.map((d) => `<label><input type="checkbox" value="${d}" data-day> ${d}</label>`).join("")}</div><input type="hidden" name="availability_days"></div>
      <label class="field"><span class="req">Consultation start</span><input class="input" name="consultation_start_time" type="time" value="10:00"></label>
      <label class="field"><span class="req">Consultation end</span><input class="input" name="consultation_end_time" type="time" value="14:00"></label>
      <label class="field">Emergency availability<select class="input" name="emergency_availability">${(o.emergency.length ? o.emergency : ["No"]).map((e) => `<option ${e === "No" ? "selected" : ""}>${esc(e)}</option>`).join("")}</select></label>
      <span></span>
      <label class="field"><span class="req">Password</span><input class="input" name="password" type="password" autocomplete="new-password" placeholder="8+ characters, letters and numbers"></label>
      <label class="field"><span class="req">Confirm password</span><input class="input" name="confirm_password" type="password" autocomplete="new-password"></label>
      <div class="full" style="display:flex;gap:8px"><button class="btn primary" type="submit">Review registration</button><button class="btn" type="button" id="back">Back to sign in</button></div>
    </form><div id="rConfirm" style="margin-top:14px"></div>`, true);
  const form = $("#rForm", root);
  $("#back", root).onclick = () => showLogin(onSignedIn);
  form.onsubmit = async (e) => {
    e.preventDefault();
    form.querySelector('[name="availability_days"]').value = [...form.querySelectorAll("[data-day]:checked")].map((x) => x.value).join(", ");
    const res = await api.post("/api/auth/register-doctor", formData(form)).catch((err) => ({ ok: false, error: err.message }));
    markErrors(form, res);
    if (!res.ok) { toast(errorList(res).slice(0, 2).join(" · ") || "Please check the form", "bad"); return; }
    const box = $("#rConfirm", root);
    box.innerHTML = "";
    box.append(actionCard({ ...res, title: "Confirm doctor registration" }, {
      onConfirm: (id) => api.post("/api/auth/register-doctor/confirm", { action_id: id, claim: res.claim }).then((r) => ({ ...r, result: { operation: "registration saved" } })),
      onCancel: async () => {},
      onDone: () => { showLogin(onSignedIn, "Registration saved. Sign in with your Gmail address - your data access starts after Super Admin approval."); },
    }));
    box.scrollIntoView({ behavior: "smooth" });
  };
}

export function showChangePassword(user, onDone, { forced = true } = {}) {
  const root = shell(`<h1>${forced ? "Set a new password" : "Change password"}</h1>
    <div class="small muted">${forced ? "You signed in with a temporary or default password. Choose your own password to continue." : ""}</div>
    <form id="pForm">
      <label class="field">Current password<input class="input" name="current_password" type="password" autocomplete="current-password" required></label>
      <label class="field">New password<input class="input" name="new_password" type="password" autocomplete="new-password" required placeholder="8+ characters, letters and numbers"></label>
      <label class="field">Repeat new password<input class="input" name="repeat" type="password" autocomplete="new-password" required></label>
      <div class="err-msg hidden" id="pErr"></div>
      <button class="btn primary" type="submit">Save password</button></form>
    <div class="auth-links"><span class="small muted">Signed in as ${esc(user.username)}</span><a href="#" id="out">Sign out</a></div>`);
  $("#pForm", root).onsubmit = async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    const err = $("#pErr", root);
    if (f.new_password !== f.repeat) { err.textContent = "The new passwords do not match."; err.classList.remove("hidden"); return; }
    const r = await api.post("/api/auth/change-password", f).catch((x) => ({ ok: false, error: x.message }));
    if (!r.ok) { err.textContent = r.error; err.classList.remove("hidden"); return; }
    toast("Password changed", "ok");
    onDone();
  };
  $("#out", root).onclick = async (e) => { e.preventDefault(); await api.post("/api/auth/logout").catch(() => {}); location.reload(); };
}

export function showPending(user) {
  const reg = user.registration?.doctor || {};
  const root = shell(`<h1>Awaiting approval</h1>
    <div class="banner warn" style="margin-top:12px"><span>${icon("clock", 16)}</span><div class="grow">Your doctor registration was received. A Super Admin must approve it before you can see patients and appointments.
      Your email address is <b>pending verification</b> (no e-mail service is configured).</div></div>
    <div class="small" style="display:grid;grid-template-columns:150px 1fr;gap:4px 10px">
      <span class="muted">Name</span><span>${esc(user.full_name)}</span><span class="muted">Gmail</span><span>${esc(user.email)}</span>
      <span class="muted">Department</span><span>${esc(reg.department || "")}</span><span class="muted">Specialization</span><span>${esc(reg.specialization || "")}</span></div>
    <div class="auth-links"><a href="#" id="re">Check again</a><a href="#" id="out">Sign out</a></div>`);
  $("#re", root).onclick = (e) => { e.preventDefault(); location.reload(); };
  $("#out", root).onclick = async (e) => { e.preventDefault(); await api.post("/api/auth/logout").catch(() => {}); location.reload(); };
}

export function hideAuth() {
  $("#auth").classList.add("hidden");
  $("#auth").innerHTML = "";
  $("#app").classList.remove("hidden");
}

export { h };
