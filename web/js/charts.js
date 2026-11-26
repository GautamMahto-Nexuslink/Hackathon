// Chart rendering from server chart specs: {id,title,type,labels,datasets,definition,drill,keys,unit,stacked,horizontal}
import { $, esc, h, num, downloadCSV, table, inr } from "./ui.js";
import { icon } from "./icons.js";

export const PALETTE = ["#2563eb", "#0d9488", "#f59e0b", "#8b5cf6", "#ef4444", "#10b981", "#64748b", "#ec4899", "#14b8a6", "#f97316", "#0ea5e9", "#a3a3a3"];
const charts = new WeakMap();

function cssVar(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }

export function exportSpec(spec) {
  const header = [spec.type === "table" ? "Label" : "Label", ...spec.datasets.map((d) => d.label)];
  const rows = spec.labels.map((l, i) => [l, ...spec.datasets.map((d) => d.data[i])]);
  downloadCSV(`${(spec.title || spec.id).replace(/[^\w]+/g, "_").toLowerCase()}.csv`, header, rows);
}

function fmtVal(spec, v) { return spec.unit === "₹" ? inr(v) : spec.unit === "%" ? `${v}%` : num(v); }

/** Card with title, definition, CSV export, optional type switch, click-to-drill. */
export function chartCard(spec, { onDrill, height, switchable = true, compact = false } = {}) {
  const card = h(`<div class="card chart-card">
    <div class="card-head"><h2>${esc(spec.title)}</h2><div class="chart-tools">
      ${switchable && spec.type !== "table" && spec.type !== "doughnut" ? `<button class="tool" data-t="bar" title="Bar chart">Bar</button><button class="tool" data-t="line" title="Line chart">Line</button>` : ""}
      <button class="tool" data-csv title="Export CSV">${icon("download", 13)} CSV</button></div></div>
    <div class="chart-wrap ${height === "tall" ? "tall" : ""}"></div>
    ${spec.definition && !compact ? `<div class="chart-def" title="Metric definition">${icon("info", 12)} ${esc(spec.definition)}${spec.drill ? " <b>Click a bar/slice to drill down.</b>" : ""}</div>` : ""}</div>`);
  $("[data-csv]", card).onclick = () => exportSpec(spec);
  const wrap = $(".chart-wrap", card);
  let type = spec.type;
  const draw = () => renderInto(wrap, { ...spec, type }, onDrill);
  card.querySelectorAll("[data-t]").forEach((b) => (b.onclick = () => { type = b.dataset.t; draw(); }));
  requestAnimationFrame(draw);
  return card;
}

export function renderInto(wrap, spec, onDrill) {
  const old = charts.get(wrap);
  if (old) old.destroy();
  wrap.innerHTML = "";
  if (!spec.labels.length) { wrap.innerHTML = `<div class="empty">No records match the selected filters.</div>`; return; }
  if (spec.type === "table") {
    const cols = [{ key: "_l", label: "Name" }, ...spec.datasets.map((d, i) => ({ key: "c" + i, label: d.label, num: typeof d.data[0] === "number" }))];
    const rows = spec.labels.map((l, r) => Object.fromEntries([["_l", l], ...spec.datasets.map((d, i) => ["c" + i, typeof d.data[r] === "number" ? num(d.data[r]) : d.data[r]]), ["_k", spec.keys ? spec.keys[r] : l]]));
    wrap.append(table(cols, rows, onDrill && spec.drill ? { onRow: (row) => onDrill(spec.drill, row._k, row._l) } : {}));
    wrap.style.minHeight = "0";
    return;
  }
  const canvas = document.createElement("canvas");
  wrap.append(canvas);
  const isPie = spec.type === "doughnut";
  const ink = cssVar("--ink-2"), line = cssVar("--line");
  const many = spec.datasets.length > 1;
  const cfg = {
    type: isPie ? "doughnut" : spec.type,
    data: {
      labels: spec.labels,
      datasets: spec.datasets.map((d, i) => ({
        label: d.label, data: d.data,
        backgroundColor: isPie ? PALETTE : (spec.type === "line" ? PALETTE[i % PALETTE.length] + "22" : PALETTE[i % PALETTE.length]),
        borderColor: isPie ? cssVar("--panel") : PALETTE[i % PALETTE.length], borderWidth: isPie ? 2 : (spec.type === "line" ? 2 : 0),
        borderRadius: spec.type === "bar" ? 4 : 0, fill: spec.type === "line" && !many, tension: 0.25, pointRadius: spec.labels.length > 60 ? 0 : 2,
        maxBarThickness: 38,
      })),
    },
    options: {
      responsive: true, maintainAspectRatio: false, indexAxis: spec.horizontal && spec.type === "bar" ? "y" : "x",
      animation: { duration: 250 },
      plugins: {
        legend: { display: isPie || many, position: isPie ? "right" : "top", labels: { color: ink, boxWidth: 12, font: { size: 11 } } },
        tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${fmtVal(spec, c.parsed.y ?? c.parsed.x ?? c.parsed)}` } },
      },
      scales: isPie ? {} : {
        x: { stacked: !!spec.stacked, ticks: { color: ink, font: { size: 11 }, maxRotation: 50, autoSkip: true }, grid: { display: false } },
        y: { stacked: !!spec.stacked, ticks: { color: ink, font: { size: 11 }, autoSkip: !spec.horizontal, callback(v) { const l = this.getLabelForValue ? this.getLabelForValue(v) : v; return spec.horizontal ? String(l).slice(0, 28) : num(v); } }, grid: { color: line } },
      },
      onClick: (evt, els) => {
        if (!els.length || !onDrill || !spec.drill) return;
        const i = els[0].index;
        onDrill(spec.drill, spec.keys ? spec.keys[i] : spec.labels[i], spec.labels[i]);
      },
      onHover: (evt, els) => { evt.native.target.style.cursor = els.length && spec.drill && onDrill ? "pointer" : "default"; },
    },
  };
  if (spec.horizontal && spec.type === "bar") {
    cfg.options.scales.x.ticks.callback = (v) => num(v);
    cfg.options.scales.y.ticks.callback = function (v) { return String(this.getLabelForValue(v)).slice(0, 30); };
    wrap.style.minHeight = Math.max(240, spec.labels.length * 24 + 40) + "px";
  }
  charts.set(wrap, new window.Chart(canvas, cfg));
}

export function lineChart(wrap, { labels, series, unit = "", refBand }) {
  const old = charts.get(wrap); if (old) old.destroy();
  wrap.innerHTML = "";
  const c = document.createElement("canvas"); wrap.append(c);
  const ink = cssVar("--ink-2"), line = cssVar("--line");
  charts.set(wrap, new window.Chart(c, {
    type: "line",
    data: { labels, datasets: series.map((s, i) => ({ label: s.label, data: s.data, borderColor: PALETTE[i], backgroundColor: PALETTE[i] + "22", tension: 0.25, pointRadius: 3, fill: false })) },
    options: { responsive: true, maintainAspectRatio: false, animation: { duration: 200 },
      plugins: { legend: { display: series.length > 1, labels: { color: ink } }, tooltip: { callbacks: { label: (x) => `${x.dataset.label}: ${x.parsed.y} ${unit}` } },
        annotation: refBand },
      scales: { x: { ticks: { color: ink, maxRotation: 45, autoSkip: true }, grid: { display: false } }, y: { ticks: { color: ink }, grid: { color: line } } } },
  }));
}
