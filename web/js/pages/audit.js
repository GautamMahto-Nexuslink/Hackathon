// Audit log (Super Admin: everything, filterable) / My activity (doctors, receptionists).
import { api } from "../api.js";
import { $, errorState, esc, h, loading, pill, role, table } from "../ui.js";

const DOMAINS = ["", "auth", "patient", "appointment", "clinical", "availability", "doctor", "user", "settings", "security"];

export async function render(root, args, query) {
  const admin = role() === "admin";
  const user = query?.get("user") || "";
  root.innerHTML = `<div class="page-head"><div><h1>${admin ? "Audit log" : "My activity"}</h1><div class="sub">${admin ? "Sign-ins, every proposed / confirmed / cancelled / failed change, denied access attempts and record views."
    : "Your registrations, bookings, changes and sign-ins."}</div></div></div>
    <div class="card filters"><label class="field">Area<select class="input" id="aDom">${DOMAINS.map((d) => `<option value="${d}">${d || "All"}</option>`).join("")}</select></label>
      ${admin ? `<label class="field">User ID<input class="input" id="aUser" value="${esc(user)}" placeholder="USR0001"></label>` : ""}
      <label class="field">Limit<select class="input" id="aLim"><option>100</option><option>250</option><option>500</option></select></label></div>
    <div class="card" style="margin-top:14px" id="aBody"></div>`;
  const load = async () => {
    const body = $("#aBody", root);
    body.innerHTML = loading();
    try {
      const r = await api.get("/api/audit", { domain: $("#aDom", root).value, limit: $("#aLim", root).value, user_id: admin ? $("#aUser", root).value.trim() : "" });
      body.innerHTML = "";
      body.append(table([{ key: "ts", label: "Time", render: (a) => `<span class="nowrap">${esc(a.ts)}</span>` },
        { key: "username", label: "User", render: (a) => `${esc(a.username || "–")}<div class="tiny muted">${esc(a.role || "")}</div>` },
        { key: "operation", label: "Operation", render: (a) => `<span class="mono">${esc(a.operation)}</span>${a.action_id ? `<div class="tiny muted">${esc(a.action_id)}</div>` : ""}` },
        { key: "result", label: "Result", render: (a) => pill(a.result, { success: "ok", failed: "bad", denied: "bad", cancelled: "muted-pill", expired: "muted-pill", proposed: "info", mismatch: "warn" }[a.result] || "teal") },
        { key: "target_id", label: "Target", render: (a) => esc(a.target_id || a.doctor_id || "") },
        { key: "details", label: "Details", render: (a) => esc((a.details?.summary || a.details?.error || a.details?.reason || (a.details?.path ? `${a.details.method} ${a.details.path}` : "") || "").slice(0, 160)) }],
      r.items, { empty: "No entries." }));
    } catch (e) { body.innerHTML = errorState(e); }
  };
  ["#aDom", "#aLim", "#aUser"].forEach((s) => { const el = $(s, root); if (el) el.onchange = load; });
  load();
  void h;
}
