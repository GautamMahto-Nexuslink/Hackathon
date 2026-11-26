import { api } from "../api.js";
import { $, esc, fmtDate, h, num, toast } from "../ui.js";

const get = (k, d) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } };
const set = (k, v) => { try { localStorage.setItem(k, v); } catch {} };

export async function render(root) {
  const [health, meta] = await Promise.all([api.get("/api/health"), api.get("/api/meta").catch(() => null)]);
  root.innerHTML = `<div class="page-head"><div><h1>Settings</h1><div class="sub">Preferences are stored in this browser only.</div></div></div>
  <div class="grid g2">
    <div class="card card-pad"><h2>Appearance</h2>
      <label class="field" style="margin-top:10px">Theme<select class="input" id="sTheme"><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label></div>
    <div class="card card-pad"><h2>AI Assistant defaults</h2>
      <div class="form-grid" style="margin-top:10px">
      <label class="field">Reply language<select class="input" id="sLang">${["Auto", "English", "Hindi", "Hinglish", "Marathi", "Tamil", "Telugu", "Bengali", "Kannada", "Gujarati"].map((l) => `<option>${l}</option>`).join("")}</select></label>
      <label class="field">Voice<select class="input" id="sVoice">${["Kore", "Puck", "Aoede", "Charon", "Leda"].map((l) => `<option>${l}</option>`).join("")}</select></label>
      <label class="field">Environment<select class="input" id="sProfile"><option value="quiet">Quiet room</option><option value="noisy">Noisy area (OPD/ward)</option></select></label></div>
      <button class="btn" id="sClear" style="margin-top:12px">Clear saved conversation history</button></div>
    <div class="card card-pad"><h2>Doctor management access</h2>
      <p class="small muted">${health.admin_token_required ? "This server requires an admin token for doctor changes. Enter it below (kept for this browser tab only)." : "No admin token is configured on the server (set ADMIN_TOKEN in .env to require one). All changes still need explicit confirmation and are audited."}</p>
      <div style="display:flex;gap:8px"><input class="input grow" id="sToken" type="password" placeholder="Admin token" ${health.admin_token_required ? "" : "disabled"}><button class="btn" id="sSaveToken" ${health.admin_token_required ? "" : "disabled"}>Save</button></div></div>
    <div class="card card-pad"><h2>System</h2><div class="small" style="display:grid;grid-template-columns:160px 1fr;gap:4px 10px;margin-top:8px">
      <span class="muted">Voice model</span><span>${esc(health.model)} (${esc(health.backend)})</span>
      <span class="muted">Gemini credentials</span><span>${health.credentials ? "Configured" : "Missing - set GEMINI_API_KEY"}</span>
      <span class="muted">Hospital database</span><span>${health.hospital_db.ready ? "Ready" : health.hospital_db.building ? "Building…" : esc(health.hospital_db.error || "Not ready")}</span>
      ${meta ? `<span class="muted">Dataset ends</span><span>${fmtDate(meta.reference_date)}</span><span class="muted">Records range</span><span>${fmtDate(meta.range.encounters.min)} – ${fmtDate(meta.range.encounters.max)}</span>
      <span class="muted">Doctors</span><span>${num(meta.doctors.length)}</span>` : ""}</div>
      <p class="small muted" style="margin-top:12px">All data is synthetic, for demonstration only. A real deployment would need authentication, role-based access control and healthcare data-protection controls.</p></div>
  </div>`;
  const theme = $("#sTheme", root); theme.value = get("as.theme", "system");
  theme.onchange = () => { set("as.theme", theme.value); if (theme.value === "system") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = theme.value; };
  [["#sLang", "as.lang", "Auto"], ["#sVoice", "as.voice", health.voice || "Kore"], ["#sProfile", "as.profile", "quiet"]].forEach(([s, k, d]) => {
    const el = $(s, root); el.value = get(k, d); el.onchange = () => { set(k, el.value); toast("Saved - applies to the next assistant session", "ok"); };
  });
  $("#sClear", root).onclick = () => { try { localStorage.removeItem("as.chat"); } catch {} toast("Conversation history cleared", "ok"); };
  $("#sSaveToken", root).onclick = () => { try { sessionStorage.setItem("as.adminToken", $("#sToken", root).value); } catch {} toast("Token saved for this tab", "ok"); };
}
