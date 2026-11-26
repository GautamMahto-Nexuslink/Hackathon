// Shared UI helpers and components (no framework).
import { api } from "./api.js";
import { icon } from "./icons.js";

export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => [...r.querySelectorAll(s)];
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export function h(html) { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; }

const nf = new Intl.NumberFormat("en-IN");
export const num = (v) => (v === null || v === undefined || v === "" || Number.isNaN(+v) ? (v ?? "–") : nf.format(+v));
export const inr = (v) => (v === null || v === undefined || v === "" ? "–" : "₹" + nf.format(Math.round(+v)));
export const dec = (v, d = 2) => (v === null || v === undefined ? "–" : (+v).toFixed(d));
export function fmtDate(s) {
  if (!s) return "–";
  const d = new Date(s.length <= 10 ? s + "T00:00:00" : s.replace(" ", "T"));
  return Number.isNaN(d.getTime()) ? s : d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}
export const fmtKpi = (k) => (k.format === "inr" ? inr(k.value) : k.format === "text" ? k.value : k.format === "decimal" ? dec(k.value) : num(k.value));
export const initials = (name) => (name || "?").replace(/^Dr\.\s*/, "").split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();

export function debounce(fn, ms = 300) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

export function pill(text, cls) {
  const c = cls || String(text || "").replace(/\s+/g, "-");
  return `<span class="pill ${esc(c)}">${esc(text)}</span>`;
}
export const flagPill = (f) => pill({ N: "Normal", H: "High", L: "Low", HH: "Critical high", LL: "Critical low", B: "Borderline", A: "Abnormal" }[f] || f, f);

export function toast(msg, kind = "") {
  const t = h(`<div class="toast ${kind}">${esc(msg)}</div>`);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), 4200);
}

export function loading(text = "Loading…") { return `<div class="loading"><div class="spinner"></div>${esc(text)}</div>`; }
export function emptyState(text) { return `<div class="empty">${esc(text)}</div>`; }
export function errorState(e) { return `<div class="empty" style="color:var(--bad)">Could not load data: ${esc(e.message || e)}</div>`; }

export function openModal({ title, body = "", foot = "", wide = false, onClose }) {
  const ov = h(`<div class="overlay" role="dialog" aria-modal="true"><div class="modal ${wide ? "wide" : ""}">
      <div class="modal-head"><h2>${esc(title)}</h2><button class="iconbtn" data-x aria-label="Close">${icon("x")}</button></div>
      <div class="modal-body"></div><div class="modal-foot"></div></div></div>`);
  const b = $(".modal-body", ov), f = $(".modal-foot", ov);
  typeof body === "string" ? (b.innerHTML = body) : b.append(body);
  typeof foot === "string" ? (f.innerHTML = foot) : f.append(foot);
  if (!foot) f.remove();
  const close = () => { ov.remove(); document.removeEventListener("keydown", onKey); onClose && onClose(); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onKey);
  ov.addEventListener("click", (e) => { if (e.target === ov || e.target.closest("[data-x]")) close(); });
  document.body.append(ov);
  return { el: ov, body: b, foot: f, close };
}

export function kpiCard({ label, value, icon: ic = "activity", tone = "", sub = "", title = "" }) {
  return `<div class="card kpi" title="${esc(title)}"><div class="ico ${tone}">${icon(ic)}</div>
    <div class="grow"><div class="lbl">${esc(label)}</div><div class="val">${value}</div>${sub ? `<div class="cmp">${sub}</div>` : ""}</div></div>`;
}

/** Generic table. columns: [{key,label,render?(row),num?,sortable?}] */
export function table(columns, rows, { onRow, sort, onSort, empty = "No records" } = {}) {
  if (!rows || !rows.length) return h(`<div>${emptyState(empty)}</div>`);
  const wrap = h(`<div class="table-wrap"><table class="tbl"><thead><tr>${columns.map((c) =>
    `<th class="${c.num ? "num" : ""} ${c.sortable ? "sortable" : ""}" data-k="${c.key}">${esc(c.label)}${sort && sort.key === c.key ? (sort.order === "desc" ? " ↓" : " ↑") : ""}</th>`).join("")}</tr></thead><tbody></tbody></table></div>`);
  const tb = $("tbody", wrap);
  rows.forEach((r, i) => {
    const tr = document.createElement("tr");
    if (onRow) { tr.className = "click"; tr.tabIndex = 0; tr.onclick = () => onRow(r, i); tr.onkeydown = (e) => { if (e.key === "Enter") onRow(r, i); }; }
    tr.innerHTML = columns.map((c) => `<td class="${c.num ? "num" : ""}">${c.render ? c.render(r) : esc(r[c.key] ?? "")}</td>`).join("");
    tb.append(tr);
  });
  if (onSort) $$("th.sortable", wrap).forEach((th) => (th.onclick = () => onSort(th.dataset.k)));
  return wrap;
}

export function pager({ total, page, size, onPage, onSize, sizes = [25, 50, 100] }) {
  const pages = Math.max(1, Math.ceil(total / size));
  const from = total ? (page - 1) * size + 1 : 0, to = Math.min(total, page * size);
  const el = h(`<div class="pager"><div>Showing <b>${num(from)}–${num(to)}</b> of <b>${num(total)}</b></div>
    <div class="ctl"><select class="input" style="height:28px" aria-label="Rows per page">${sizes.map((s) => `<option ${s === size ? "selected" : ""}>${s}</option>`).join("")}</select>
    <button class="btn sm" data-p="first" ${page <= 1 ? "disabled" : ""}>«</button><button class="btn sm" data-p="prev" ${page <= 1 ? "disabled" : ""}>‹ Prev</button>
    <span>Page ${num(page)} / ${num(pages)}</span>
    <button class="btn sm" data-p="next" ${page >= pages ? "disabled" : ""}>Next ›</button><button class="btn sm" data-p="last" ${page >= pages ? "disabled" : ""}>»</button></div></div>`);
  $$("button", el).forEach((b) => (b.onclick = () => onPage({ first: 1, prev: page - 1, next: page + 1, last: pages }[b.dataset.p])));
  $("select", el).onchange = (e) => onSize && onSize(+e.target.value);
  return el;
}

export function downloadCSV(filename, header, rows) {
  const q = (v) => { const s = String(v ?? ""); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  const csv = [header, ...rows].map((r) => r.map(q).join(",")).join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" }));
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export function tabs(names, active, onChange) {
  const el = h(`<div class="tabs" role="tablist">${names.map(([k, l]) => `<button class="tab ${k === active ? "on" : ""}" data-k="${k}" role="tab">${esc(l)}</button>`).join("")}</div>`);
  $$(".tab", el).forEach((b) => (b.onclick = () => { $$(".tab", el).forEach((x) => x.classList.toggle("on", x === b)); onChange(b.dataset.k); }));
  return el;
}

// ---------------------------------------------------------------- session (set by main.js after /api/auth/me)
export const session = { user: null };
export const can = (perm) => !!session.user && (session.user.permissions || []).includes(perm);
export const role = () => session.user?.role || "";

/** Human summary of an executed action's result. */
export function resultText(r = {}) {
  const bits = [];
  if (r.operation) bits.push(r.operation[0].toUpperCase() + r.operation.slice(1));
  if (r.patient_name) bits.push(r.patient_name);
  if (r.doctor_name && !r.patient_name) bits.push(r.doctor_name);
  if (r.patient_id) bits.push(r.patient_id);
  if (r.doctor_id && !r.patient_id) bits.push(r.doctor_id);
  if (r.appointment_id) bits.push(`appointment ${r.appointment_id}`);
  if (r.username) bits.push(r.username);
  if (r.follow_up_appointment_id) bits.push(`follow-up ${r.follow_up_appointment_id}`);
  if (r.flagged_appointments) bits.push(`${r.flagged_appointments} appointment(s) flagged for reassignment`);
  return bits.join(" · ");
}

function confirmLabel(a) {
  const t = (a.title || "").toLowerCase();
  if (t.includes("registration")) return "Confirm Registration";
  if (t.includes("delet")) return "Confirm deletion";
  if (t.includes("deactiv")) return "Confirm deactivation";
  if (t.includes("appointment")) return "Confirm Appointment";
  return "Confirm";
}

/** Confirmation card for ANY pending action (doctor, patient, appointment, clinical, availability, user, settings). */
export function actionCard(a, { onConfirm, onCancel, onDone, onEdit } = {}) {
  const rows = (list) => (list || []).map((f) => `<tr><td>${esc(f.label)}</td><td>${esc(f.value)}</td></tr>`).join("");
  const changes = (a.changes || []).map((c) => `<tr><td>${esc(c.label)}</td><td><span class="old">${esc(c.old || "—")}</span> → <span class="new">${esc(c.new)}</span></td></tr>`).join("");
  const deps = a.dependencies ? Object.entries(a.dependencies.references || {}).map(([k, v]) => `<li>${esc(k)}: ${num(v)}</li>`).join("") : "";
  const ttl = Math.max(1, Math.round((a.expires_in_seconds || 600) / 60));
  const card = h(`<div class="confirm-card" data-action="${esc(a.action_id)}">
    <div class="t">${esc(a.title || "Confirm action")}</div><div class="small">${esc(a.summary || "")}</div>
    ${a.operation ? `<div class="tiny muted">Operation: ${esc(a.operation)}</div>` : ""}
    ${changes ? `<table><tbody>${changes}</tbody></table>` : ""}
    ${!changes && (a.fields || a.doctor) ? `<table><tbody>${rows(a.fields || a.doctor)}</tbody></table>` : ""}
    ${a.reported?.length ? `<h4>Patient-reported medical information <span class="reported-tag">not clinically verified</span></h4><table><tbody>${rows(a.reported)}</tbody></table>` : ""}
    ${a.appointment?.length ? `<h4>Appointment</h4><table><tbody>${rows(a.appointment)}</tbody></table>` : ""}
    ${a.impact ? `<div class="small"><b>Impact</b><ul>${a.impact.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
    ${a.warnings?.length ? `<div class="small"><b>Warnings</b><ul class="warn-list">${a.warnings.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
    ${a.affected?.length ? `<details class="raw"><summary>Affected appointments (${a.affected.length})</summary><ul>${a.affected.map((x) => `<li>${esc(x.appointment_id)} · ${esc(x.patient_name)} · ${esc(x.appt_date)} ${esc(x.appt_time)}</li>`).join("")}</ul></details>` : ""}
    ${deps ? `<details class="raw"><summary>Historical references (${num(a.dependencies.total_references)})</summary><ul>${deps}</ul></details>` : ""}
    ${a.note ? `<div class="small muted">${esc(a.note)}</div>` : ""}
    <div class="row"><button class="btn primary sm" data-c>${icon("check", 14)} ${esc(confirmLabel(a))}</button>
      ${onEdit ? `<button class="btn sm" data-e>${icon("edit", 13)} Edit information</button>` : ""}
      <button class="btn sm" data-n>Cancel</button><span class="small muted grow right" data-s>Nothing is saved until you confirm · expires in ${ttl} min · ${esc(a.action_id)}</span></div>
    <div data-r></div></div>`);
  const status = (cls, text) => {
    card.className = "confirm-card " + cls;
    $$(".row button", card).forEach((b) => { b.style.display = "none"; b.disabled = true; });
    $("[data-s]", card).textContent = text;
  };
  $("[data-c]", card).onclick = async (e) => {
    e.target.disabled = true;
    try {
      const r = onConfirm ? await onConfirm(a.action_id) : await api.post(`/api/actions/${a.action_id}/confirm`);
      if (r.ok) {
        status("done", `Saved: ${resultText(r.result)}`);
        if (r.result?.temporary_password) {
          $("[data-r]", card).innerHTML = `<div class="banner warn" style="margin:10px 0 0"><span>${icon("key", 16)}</span><div class="grow">Temporary password (shown once - give it to the user in person): <b class="mono" style="font-size:14px">${esc(r.result.temporary_password)}</b>. They must change it at first sign-in.</div></div>`;
        }
        toast(`Saved: ${resultText(r.result)}`, "ok");
        window.dispatchEvent(new Event("as:data-changed"));
        if (onDone) onDone(r.result);
      } else { status("failed", r.error || "Failed"); toast(r.error || "Failed", "bad"); }
    } catch (err) { e.target.disabled = false; toast(err.message, "bad"); }
  };
  $("[data-n]", card).onclick = async () => {
    try { if (onCancel) await onCancel(a.action_id); else await api.post(`/api/actions/${a.action_id}/cancel`); status("cancelled", "Cancelled - nothing was changed."); }
    catch (err) { toast(err.message, "bad"); }
  };
  if (onEdit) {
    $("[data-e]", card).onclick = async () => {
      try { await api.post(`/api/actions/${a.action_id}/cancel`); } catch {}
      status("cancelled", "Returned for editing - nothing was saved.");
      onEdit();
    };
  }
  return card;
}

/** Format validation errors returned by a proposal. */
export function errorList(res) {
  const errs = Object.entries(res.errors || {}).map(([k, v]) => (k === "_" ? v : `${k.replace(/_/g, " ")}: ${v}`));
  (res.missing_fields || []).forEach((m) => errs.push(`${m.label} is required`));
  if (res.error) errs.push(res.error);
  return errs;
}

export function showEmergency(e) {
  openModal({ title: "Emergency - do not book an OPD slot", body: `<div class="rec-card emergency"><div class="t">${icon("alert", 16)} Possible emergency</div>
    <p class="small">${esc(e.message)}</p><b class="small">Emergency process</b><ul class="steps-list">${(e.protocol || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    <div class="small" style="margin-top:8px">Emergency Department: <b>${esc(e.contacts?.emergency_department || "")}</b> · Ambulance: <b>${esc(e.contacts?.ambulance || "")}</b></div></div>` });
}

/** Run a proposal request; on success show its confirmation card in a modal. Returns the proposal response. */
export async function proposeFlow(promise, { onDone, title = "Review and confirm", onEdit } = {}) {
  let res;
  try { res = await promise; } catch (e) { toast(e.message, "bad"); return { ok: false, error: e.message }; }
  if (!res.ok) {
    if (res.emergency) showEmergency(res.emergency);
    else toast(errorList(res).slice(0, 3).join(" · ") || "Please check the details", "bad");
    return res;
  }
  const m = openModal({ title, body: "" });
  m.body.append(actionCard(res, { onDone, onEdit: onEdit ? () => { m.close(); onEdit(); } : null }));
  return res;
}

/** Show field errors next to inputs named like the error keys inside a form element. */
export function markErrors(form, res) {
  $$(".err-msg", form).forEach((e) => e.remove());
  $$(".input.err", form).forEach((e) => e.classList.remove("err"));
  Object.entries(res.errors || {}).forEach(([k, v]) => {
    const el = form.querySelector(`[name="${k}"]`);
    if (el) { el.classList.add("err"); el.insertAdjacentHTML("afterend", `<div class="err-msg">${esc(v)}</div>`); }
  });
  (res.missing_fields || []).forEach((m) => {
    const el = form.querySelector(`[name="${m.field}"]`);
    if (el) { el.classList.add("err"); el.insertAdjacentHTML("afterend", `<div class="err-msg">Required</div>`); }
  });
}

export const formData = (form) => Object.fromEntries([...new FormData(form).entries()].map(([k, v]) => [k, typeof v === "string" ? v.trim() : v]));
export const todayISO = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
export const addDays = (iso, n) => { const d = new Date(iso + "T00:00:00"); d.setDate(d.getDate() + n); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
