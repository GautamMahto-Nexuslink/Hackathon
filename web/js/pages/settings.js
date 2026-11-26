import { api } from "../api.js";
import { $, can, esc, fmtDate, h, num, proposeFlow, toast } from "../ui.js";

const get = (k, d) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } };
const set = (k, v) => { try { localStorage.setItem(k, v); } catch {} };

export async function render(root) {
  const [health, meta, hs] = await Promise.all([api.get("/api/health"), api.get("/api/meta").catch(() => null), api.get("/api/settings").catch(() => null)]);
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
    ${hs ? `<div class="card card-pad"><h2>Hospital settings</h2><div class="small muted" style="margin:4px 0 10px">${hs.editable ? "Changes are confirmed before they are saved and recorded in the audit log." : "Read-only for your role."}</div>
      <form id="hsForm" class="form-grid">${Object.entries(hs.settings).map(([k, v]) => `<label class="field">${esc(v.label)}<input class="input" type="number" name="${k}" min="${v.min}" max="${v.max}" value="${esc(v.value)}" ${hs.editable ? "" : "disabled"}></label>`).join("")}</form>
      ${hs.editable ? `<button class="btn primary" id="hsSave" style="margin-top:10px">Review changes</button>` : ""}</div>` : ""}
    <div class="card card-pad"><h2>System</h2><div class="small" style="display:grid;grid-template-columns:160px 1fr;gap:4px 10px;margin-top:8px">
      <span class="muted">Voice model</span><span>${esc(health.model)} (${esc(health.backend)})</span>
      <span class="muted">Gemini credentials</span><span>${health.credentials ? "Configured" : "Missing - set GEMINI_API_KEY"}</span>
      <span class="muted">Hospital database</span><span>${health.hospital_db.ready ? "Ready" : health.hospital_db.building ? "Building…" : esc(health.hospital_db.error || "Not ready")}</span>
      ${meta ? `<span class="muted">Dataset ends</span><span>${fmtDate(meta.reference_date)}</span><span class="muted">Records range</span><span>${fmtDate(meta.range.encounters.min)} – ${fmtDate(meta.range.encounters.max)}</span>
      <span class="muted">Doctors</span><span>${num(meta.doctors.length)}</span>` : ""}</div>
      <p class="small muted" style="margin-top:12px">All data is synthetic, for demonstration only. Sign-in, roles and permissions are enforced by the server; a real deployment would still need HTTPS, an e-mail/SSO identity provider and healthcare data-protection controls.</p></div>
  </div>`;
  const theme = $("#sTheme", root); theme.value = get("as.theme", "system");
  theme.onchange = () => { set("as.theme", theme.value); if (theme.value === "system") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = theme.value; };
  [["#sLang", "as.lang", "Auto"], ["#sVoice", "as.voice", health.voice || "Kore"], ["#sProfile", "as.profile", "quiet"]].forEach(([s, k, d]) => {
    const el = $(s, root); el.value = get(k, d); el.onchange = () => { set(k, el.value); toast("Saved - applies to the next assistant session", "ok"); };
  });
  $("#sClear", root).onclick = () => { try { localStorage.removeItem(`as.chat.${window.__asUser || "anon"}`); localStorage.removeItem("as.chat"); } catch {} toast("Conversation history cleared", "ok"); };
  const hsSave = $("#hsSave", root);
  if (hsSave) hsSave.onclick = () => proposeFlow(api.put("/api/settings", Object.fromEntries([...$("#hsForm", root).querySelectorAll("input")].map((i) => [i.name, i.value]))), { title: "Confirm settings change", onDone: () => render(root) });
}
