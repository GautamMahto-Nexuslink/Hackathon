// App shell: session bootstrap, role-based navigation and routing, global search, notifications, account menu.
import { api, getMeta } from "./api.js";
import { hideAuth, showChangePassword, showLogin, showPending } from "./auth.js";
import { hydrateIcons, icon } from "./icons.js";
import { $, $$, debounce, esc, fmtDate, h, initials, session, toast } from "./ui.js";

const PAGES = {
  dashboard: () => import("./pages/dashboard.js"), home: () => import("./pages/home.js"), patients: () => import("./pages/patients.js"),
  doctors: () => import("./pages/doctors.js"), analytics: () => import("./pages/analytics.js"), operations: () => import("./pages/operations.js"),
  assistant: () => import("./pages/assistant.js"), settings: () => import("./pages/settings.js"), appointments: () => import("./pages/appointments.js"),
  consult: () => import("./pages/consult.js"), availability: () => import("./pages/availability.js"), register: () => import("./pages/registration.js"),
  book: () => import("./pages/book.js"), users: () => import("./pages/users.js"), audit: () => import("./pages/audit.js"),
  profile: () => import("./pages/profile.js"), departments: () => import("./pages/departments.js"), consultations: () => import("./pages/consultations.js"),
};
// role -> [route, label, icon] (null = group heading)
const NAV = {
  admin: [["Overview"], ["dashboard", "Admin Dashboard", "dashboard"], ["appointments", "Appointments", "calendar"], ["register", "Register Patient", "user-plus"],
    ["patients", "Patients", "users"], ["Management"], ["doctors", "Doctors", "stethoscope"], ["users", "Users & Roles", "shield"], ["departments", "Departments", "layers"],
    ["availability", "Doctor Availability", "clock"], ["Insights"], ["analytics", "Analytics", "chart"], ["operations", "Hospital Operations", "building"],
    ["assistant", "AI Assistant", "bot"], ["System"], ["audit", "Audit Log", "list"], ["settings", "Settings", "settings"]],
  doctor: [["home", "My Dashboard", "dashboard"], ["appointments", "My Appointments", "calendar"], ["patients", "My Patients", "users"],
    ["consultations", "Prescriptions & Labs", "pill"], ["availability", "My Availability", "clock"], ["assistant", "AI Assistant", "bot"],
    ["audit", "My Activity", "list"], ["profile", "My Profile", "user"]],
  receptionist: [["home", "Reception Dashboard", "dashboard"], ["register", "AI Patient Registration", "mic"], ["patients", "Patient Search", "search"],
    ["book", "New Appointment", "plus"], ["appointments", "Appointments", "calendar"], ["availability", "Doctor Availability", "clock"],
    ["audit", "My Activity", "list"], ["profile", "My Profile", "user"]],
};
const HOME = { admin: "dashboard", doctor: "home", receptionist: "home" };
const EXTRA = { admin: ["consult", "book", "profile", "home", "consultations"], doctor: ["consult"], receptionist: [] };   // reachable but not in the menu
let keptRoots = {};     // assistant / registration pages keep their DOM (and live voice session) across navigation
let renderSeq = 0;

export function navigate(hash) { if (location.hash === hash) route(); else location.hash = hash; }

function allowed(name) {
  const r = session.user?.role;
  return (NAV[r] || []).some((n) => n[0] === name && n.length > 1) || (EXTRA[r] || []).includes(name);
}

async function route() {
  if (!session.user) return;
  const seq = ++renderSeq;
  const raw = location.hash.replace(/^#\/?/, "");
  const [path, query] = raw.split("?");
  const parts = (path || HOME[session.user.role]).split("/");
  let name = PAGES[parts[0]] && allowed(parts[0]) ? parts[0] : HOME[session.user.role];
  if (parts[0] && PAGES[parts[0]] && !allowed(parts[0])) toast("That page is not available for your role.", "bad");
  $$(".nav").forEach((n) => n.classList.toggle("active", n.dataset.route === name));
  const label = (NAV[session.user.role].find((n) => n[0] === name) || [, name])[1];
  document.title = `${label} · Aarogya Saathi`;
  $("#app").classList.remove("mobile-open");
  const main = $("#main");
  Object.values(keptRoots).forEach((r) => r.classList.add("hidden"));
  if (name === "assistant" || name === "register") {
    [...main.children].forEach((c) => !Object.values(keptRoots).includes(c) && c.remove());
    if (!keptRoots[name]) {
      keptRoots[name] = h(`<div></div>`);
      main.append(keptRoots[name]);
      await (await PAGES[name]()).render(keptRoots[name], parts.slice(1));
      hydrateIcons(keptRoots[name]);
    } else keptRoots[name].classList.remove("hidden");
    return;
  }
  [...main.children].forEach((c) => !Object.values(keptRoots).includes(c) && c.remove());
  const host = h(`<div></div>`);
  main.append(host);
  main.scrollTop = 0;
  try {
    const mod = await PAGES[name]();
    if (seq !== renderSeq) return;
    await mod.render(host, parts.slice(1).map(decodeURIComponent), new URLSearchParams(query || ""));
    hydrateIcons(host);
  } catch (e) {
    console.error(e);
    host.innerHTML = `<div class="empty" style="color:var(--bad)">This page failed to load: ${esc(e.message)}</div>`;
  }
}

function buildNav() {
  const r = session.user.role;
  $("#sidebar").innerHTML = NAV[r].map((n) => (n.length === 1 ? `<div class="nav-group">${esc(n[0])}</div>`
    : `<a class="nav" href="#/${n[0]}" data-route="${n[0]}"><span>${icon(n[2])}</span><span class="lbl">${esc(n[1])}</span></a>`)).join("")
    + `<div class="side-foot">Synthetic dataset · not real patient data.<br>Signed in as <b>${esc(session.user.role_label)}</b>.</div>`;
  const u = session.user;
  $("#meAvatar").textContent = initials(u.full_name || u.username);
  $("#meName").textContent = u.full_name || u.username;
  $("#meRole").textContent = u.role_label + (u.doctor_id ? ` · ${u.doctor_id}` : "");
  $("#searchInput").placeholder = r === "doctor" ? "Search my patients (ID, name, phone)…" : r === "receptionist" ? "Find a patient (ID, name, phone)…" : "Search patients (ID, name, phone) or doctors…";
  $("#profileMenu").innerHTML = `<div class="small" style="padding:6px 10px"><b>${esc(u.full_name || u.username)}</b><div class="tiny muted">${esc(u.username)}</div></div>
    <a href="#/profile">${icon("user", 15)} My profile & password</a><button id="logoutBtn">${icon("logout", 15)} Sign out</button>`;
  $("#logoutBtn").onclick = logout;
}

async function logout() {
  try { await api.post("/api/auth/logout"); } catch {}
  location.hash = "";
  location.reload();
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
      const docs = session.user.role === "admin" ? r.doctors : [];
      items = [...r.patients.map((p) => ({ href: `#/patients/${p.user_id}`, html: `<div class="avatar" style="width:26px;height:26px;font-size:10px">${esc(p.name.split(" ").map((w) => w[0]).join(""))}</div><div><div><b>${esc(p.name)}</b> <span class="muted small">${esc(p.user_id)}</span></div><div class="tiny muted">${esc(p.age)} y · ${esc(p.gender)} · ${esc(p.city)} · ${esc(p.patient_status)}</div></div>` })),
        ...docs.map((d) => ({ href: `#/doctors/${d.doctor_id}`, html: `<div class="avatar" style="width:26px;height:26px;font-size:10px;background:var(--primary-soft);color:var(--primary)">Dr</div><div><div><b>${esc(d.doctor_name)}</b> <span class="muted small">${esc(d.doctor_id)}</span></div><div class="tiny muted">${esc(d.department)} · ${esc(d.doctor_status)}</div></div>` }))];
      box.innerHTML = items.length
        ? (r.patients.length ? `<div class="grp">Patients</div>` : "") + items.slice(0, r.patients.length).map((it, i) => `<div class="item" data-i="${i}">${it.html}</div>`).join("")
          + (docs.length ? `<div class="grp">Doctors</div>` : "") + items.slice(r.patients.length).map((it, i) => `<div class="item" data-i="${i + r.patients.length}">${it.html}</div>`).join("")
        : `<div class="empty" style="padding:14px">No match for “${esc(q)}”${session.user.role === "doctor" ? " among your patients" : ""}.</div>`;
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
  document.addEventListener("keydown", (e) => { if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) { e.preventDefault(); input.focus(); } });
}

// ---------------------------------------------------------------- notifications
async function loadNotifications() {
  if (!session.user) return;
  try {
    const r = await api.get("/api/notifications");
    const btn = $("#notifBtn");
    btn.querySelector(".badge-dot")?.remove();
    if (r.unread) btn.insertAdjacentHTML("beforeend", `<span class="badge-dot">${r.unread}</span>`);
    $("#notifList").innerHTML = (r.items.length ? r.items.map((i) => `<div class="item" ${i.link ? `data-l="${esc(i.link)}"` : ""} ${i.id ? `data-id="${i.id}"` : ""}>
        <span style="color:var(--${i.type === "warn" ? "warn" : i.type === "pending" ? "bad" : "primary"})">${icon(i.type === "pending" ? "alert" : "info", 16)}</span>
        <div class="grow"><div><b>${esc(i.title)}</b></div><div class="tiny muted">${esc(i.detail || "")}${i.ts ? ` · ${esc(i.ts)}` : ""}</div></div></div>`).join("")
      : `<div class="empty" style="padding:14px">No notifications</div>`) + (r.items.some((i) => i.personal) ? `<div style="padding:6px;text-align:right"><button class="btn sm ghost" id="markRead">Mark all read</button></div>` : "");
    $$("#notifList .item").forEach((el) => (el.onclick = async () => {
      if (el.dataset.id) api.post("/api/notifications/read", { ids: [el.dataset.id] }).then(loadNotifications).catch(() => {});
      if (el.dataset.l) navigate(el.dataset.l);
      $("#notifList").classList.add("hidden");
    }));
    const mr = $("#markRead");
    if (mr) mr.onclick = async (e) => { e.stopPropagation(); await api.post("/api/notifications/read", {}); loadNotifications(); };
  } catch {}
}

let shellReady = false;
function initShell() {
  if (shellReady) return;
  shellReady = true;
  hydrateIcons();
  $("#todayChip").innerHTML = `${icon("calendar", 13)} ${new Date().toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short", year: "numeric" })}`;
  $("#navToggle").onclick = () => {
    if (window.innerWidth <= 900) $("#app").classList.toggle("mobile-open");
    else { $("#app").classList.toggle("collapsed"); try { localStorage.setItem("as.sidebar", $("#app").classList.contains("collapsed") ? "c" : ""); } catch {} }
  };
  try { if (localStorage.getItem("as.sidebar") === "c") $("#app").classList.add("collapsed"); } catch {}
  $("#notifBtn").onclick = (e) => { e.stopPropagation(); $("#notifList").classList.toggle("hidden"); loadNotifications(); };
  $("#profileBtn").onclick = (e) => { if (!e.target.closest("#profileMenu")) $("#profileMenu").classList.toggle("hidden"); };
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#notifList") && !e.target.closest("#notifBtn")) $("#notifList").classList.add("hidden");
    if (!e.target.closest("#profileBtn")) $("#profileMenu").classList.add("hidden");
  });
  initSearch();
  window.addEventListener("hashchange", route);
  window.addEventListener("as:data-changed", () => { getMeta(true).catch(() => {}); loadNotifications(); });
  setInterval(loadNotifications, 30000);
}

async function boot() {
  let me;
  try { me = await api.get("/api/auth/me"); } catch { showLogin(boot); return; }
  session.user = me;
  window.__asUser = me.user_id;          // per-user key for locally saved chat history
  if (me.status === "pending_approval") { showPending(me); return; }
  if (me.must_change_password) { showChangePassword(me, boot); return; }
  hideAuth();
  initShell();
  buildNav();
  getMeta().then((m) => { $("#todayChip").title = `Dataset reference date: ${fmtDate(m.reference_date)}`; }).catch(() => {});
  loadNotifications();
  route();
}

window.addEventListener("as:signed-out", () => {
  if (!session.user) return;
  session.user = null;
  keptRoots = {};
  $("#main").innerHTML = "";
  showLogin(boot, "Your session ended. Please sign in again.");
});
boot();
