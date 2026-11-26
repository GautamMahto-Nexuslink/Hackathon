// App shell: router, sidebar, global search, notifications.
import { api, getMeta } from "./api.js";
import { hydrateIcons, icon } from "./icons.js";
import { $, $$, debounce, esc, fmtDate, h } from "./ui.js";

const PAGES = {
  dashboard: () => import("./pages/dashboard.js"),
  patients: () => import("./pages/patients.js"),
  doctors: () => import("./pages/doctors.js"),
  analytics: () => import("./pages/analytics.js"),
  operations: () => import("./pages/operations.js"),
  assistant: () => import("./pages/assistant.js"),
  settings: () => import("./pages/settings.js"),
};
const TITLES = { dashboard: "Dashboard", patients: "Patients", doctors: "Doctors", analytics: "Analytics", operations: "Hospital Operations", assistant: "AI Assistant", settings: "Settings" };
let assistantRoot = null;      // the assistant keeps its DOM (and live voice session) across navigation
let renderSeq = 0;

export function navigate(hash) { if (location.hash === hash) route(); else location.hash = hash; }

async function route() {
  const seq = ++renderSeq;
  const parts = (location.hash.replace(/^#\/?/, "") || "dashboard").split("/");
  const name = PAGES[parts[0]] ? parts[0] : "dashboard";
  $$(".nav").forEach((n) => n.classList.toggle("active", n.dataset.route === name));
  document.title = `${TITLES[name]} · Aarogya Saathi`;
  $("#app").classList.remove("mobile-open");
  const main = $("#main");
  if (name === "assistant") {
    [...main.children].forEach((c) => c !== assistantRoot && c.remove());
    if (!assistantRoot) {
      assistantRoot = h(`<div></div>`);
      main.append(assistantRoot);
      (await PAGES.assistant()).render(assistantRoot, parts.slice(1));
    } else { assistantRoot.classList.remove("hidden"); if (!assistantRoot.isConnected) main.append(assistantRoot); }
    return;
  }
  if (assistantRoot) { assistantRoot.classList.add("hidden"); }
  [...main.children].forEach((c) => c !== assistantRoot && c.remove());
  const host = h(`<div></div>`);
  main.append(host);
  main.scrollTop = 0;
  try {
    const mod = await PAGES[name]();
    if (seq !== renderSeq) return;
    await mod.render(host, parts.slice(1).map(decodeURIComponent));
    hydrateIcons(host);
  } catch (e) {
    console.error(e);
    host.innerHTML = `<div class="empty" style="color:var(--bad)">This page failed to load: ${esc(e.message)}</div>`;
  }
}

// ---------------------------------------------------------------- global search
function initSearch() {
  const input = $("#searchInput"), box = $("#searchResults");
  let items = [], idx = -1;
  const close = () => { box.classList.add("hidden"); idx = -1; };
  const run = debounce(async () => {
    const q = input.value.trim();
    if (q.length < 2) return close();
    try {
      const r = await api.get("/api/search", { q });
      items = [...r.patients.map((p) => ({ href: `#/patients/${p.user_id}`, html: `<div class="avatar" style="width:26px;height:26px;font-size:10px">${esc(p.name.split(" ").map((w) => w[0]).join(""))}</div><div><div><b>${esc(p.name)}</b> <span class="muted small">${esc(p.user_id)}</span></div><div class="tiny muted">${esc(p.age)} y · ${esc(p.gender)} · ${esc(p.city)} · ${esc(p.patient_status)}</div></div>` })),
        ...r.doctors.map((d) => ({ href: `#/doctors/${d.doctor_id}`, html: `<div class="avatar" style="width:26px;height:26px;font-size:10px;background:var(--primary-soft);color:var(--primary)">Dr</div><div><div><b>${esc(d.doctor_name)}</b> <span class="muted small">${esc(d.doctor_id)}</span></div><div class="tiny muted">${esc(d.department)} · ${esc(d.doctor_status)}</div></div>` }))];
      box.innerHTML = items.length
        ? (r.patients.length ? `<div class="grp">Patients</div>` : "") + items.slice(0, r.patients.length).map((it, i) => `<div class="item" data-i="${i}">${it.html}</div>`).join("")
          + (r.doctors.length ? `<div class="grp">Doctors</div>` : "") + items.slice(r.patients.length).map((it, i) => `<div class="item" data-i="${i + r.patients.length}">${it.html}</div>`).join("")
        : `<div class="empty" style="padding:14px">No patient or doctor matches “${esc(q)}”.</div>`;
      box.classList.remove("hidden");
      $$(".item", box).forEach((el) => (el.onmousedown = () => { navigate(items[+el.dataset.i].href); input.value = ""; close(); }));
    } catch { close(); }
  }, 250);
  input.addEventListener("input", run);
  input.addEventListener("keydown", (e) => {
    const els = $$(".item", box);
    if (e.key === "ArrowDown") { idx = Math.min(els.length - 1, idx + 1); } else if (e.key === "ArrowUp") { idx = Math.max(0, idx - 1); }
    else if (e.key === "Enter" && idx >= 0) { navigate(items[idx].href); input.value = ""; close(); return; } else if (e.key === "Escape") { close(); return; } else return;
    els.forEach((x, i) => x.classList.toggle("active", i === idx));
    e.preventDefault();
  });
  input.addEventListener("blur", () => setTimeout(close, 150));
  document.addEventListener("keydown", (e) => { if (e.key === "/" && document.activeElement.tagName !== "INPUT" && document.activeElement.tagName !== "TEXTAREA") { e.preventDefault(); input.focus(); } });
}

// ---------------------------------------------------------------- notifications
async function loadNotifications() {
  try {
    const r = await api.get("/api/notifications");
    const btn = $("#notifBtn");
    btn.querySelector(".badge-dot")?.remove();
    const n = r.items.filter((i) => i.type === "pending").length;
    if (r.items.length) btn.insertAdjacentHTML("beforeend", `<span class="badge-dot">${n || r.items.length}</span>`);
    $("#notifList").innerHTML = r.items.length ? r.items.map((i) => `<div class="item" ${i.link ? `data-l="${esc(i.link)}"` : ""}>
        <span style="color:var(--${i.type === "warn" ? "warn" : i.type === "pending" ? "bad" : "primary"})">${icon(i.type === "pending" ? "alert" : "info", 16)}</span>
        <div><div><b>${esc(i.title)}</b></div><div class="tiny muted">${esc(i.detail)}</div></div></div>`).join("") : `<div class="empty" style="padding:14px">No notifications</div>`;
    $$("#notifList .item").forEach((el) => (el.onclick = () => { if (el.dataset.l) navigate(el.dataset.l); $("#notifList").classList.add("hidden"); }));
  } catch {}
}

function init() {
  hydrateIcons();
  $("#todayChip").innerHTML = `${icon("calendar", 13)} ${new Date().toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short", year: "numeric" })}`;
  $("#navToggle").onclick = () => {
    if (window.innerWidth <= 900) $("#app").classList.toggle("mobile-open");
    else { $("#app").classList.toggle("collapsed"); try { localStorage.setItem("as.sidebar", $("#app").classList.contains("collapsed") ? "c" : ""); } catch {} }
  };
  try { if (localStorage.getItem("as.sidebar") === "c") $("#app").classList.add("collapsed"); } catch {}
  $("#notifBtn").onclick = (e) => { e.stopPropagation(); $("#notifList").classList.toggle("hidden"); loadNotifications(); };
  document.addEventListener("click", (e) => { if (!e.target.closest("#notifList") && !e.target.closest("#notifBtn")) $("#notifList").classList.add("hidden"); });
  initSearch();
  window.addEventListener("hashchange", route);
  window.addEventListener("as:data-changed", () => { getMeta(true).catch(() => {}); loadNotifications(); });
  getMeta().then((m) => { $("#todayChip").title = `Dataset reference date: ${fmtDate(m.reference_date)}`; }).catch(() => {});
  loadNotifications();
  setInterval(loadNotifications, 60000);
  route();
}
init();
