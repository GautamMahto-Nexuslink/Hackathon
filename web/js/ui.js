// Shared UI helpers and components (no framework).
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

/** Confirmation card for a pending doctor action (shared by Doctors page and AI Assistant). */
export function actionCard(a, { onConfirm, onCancel } = {}) {
  const rows = (a.fields || a.doctor || []).map((f) => `<tr><td>${esc(f.label)}</td><td>${esc(f.value)}</td></tr>`).join("");
  const changes = (a.changes || []).map((c) => `<tr><td>${esc(c.label)}</td><td><span class="old">${esc(c.old || "—")}</span> → <span class="new">${esc(c.new)}</span></td></tr>`).join("");
  const deps = a.dependencies ? Object.entries(a.dependencies.references || {}).map(([k, v]) => `<li>${esc(k)}: ${num(v)}</li>`).join("") : "";
  const card = h(`<div class="confirm-card" data-action="${esc(a.action_id)}">
    <div class="t">${esc(a.title || "Confirm action")}</div><div class="small">${esc(a.summary || "")}</div>
    ${changes ? `<table><tbody>${changes}</tbody></table>` : ""}
    ${!changes && rows ? `<table><tbody>${rows}</tbody></table>` : ""}
    ${a.impact ? `<div class="small"><b>Impact</b><ul>${a.impact.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
    ${deps ? `<details class="raw"><summary>Historical references (${num(a.dependencies.total_references)})</summary><ul>${deps}</ul></details>` : ""}
    ${a.note ? `<div class="small muted">${esc(a.note)}</div>` : ""}
    <div class="row"><button class="btn primary sm" data-c>${icon("check", 14)} ${esc(/delet/i.test(a.title || "") ? "Confirm deletion" : /deactiv/i.test(a.title || "") ? "Confirm deactivation" : /update/i.test(a.title || "") ? "Confirm update" : "Confirm addition")}</button>
      <button class="btn sm" data-n>Cancel</button><span class="small muted grow right" data-s>Expires in 10 min · ${esc(a.action_id)}</span></div></div>`);
  const status = (cls, text) => { card.className = "confirm-card " + cls; $$(".row button", card).forEach((b) => b.remove()); $("[data-s]", card).textContent = text; };
  $("[data-c]", card).onclick = async (e) => {
    e.target.disabled = true;
    try { const r = await onConfirm(a.action_id); r.ok ? status("done", `Done: ${r.result.operation} ${r.result.doctor_name} (${r.result.doctor_id})`) : (status("failed", r.error), toast(r.error, "bad")); }
    catch (err) { e.target.disabled = false; toast(err.message, "bad"); }
  };
  $("[data-n]", card).onclick = async () => { try { await onCancel(a.action_id); status("cancelled", "Cancelled - nothing was changed."); } catch (err) { toast(err.message, "bad"); } };
  return card;
}
