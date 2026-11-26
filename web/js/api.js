// Thin fetch wrapper. The session is an HttpOnly cookie; write calls carry the same-origin header the server requires.
const MUTATION_HEADERS = () => ({ "Content-Type": "application/json", "X-Requested-With": "aarogya-dashboard" });

async function handle(r) {
  if (r.status === 401 && !r.url.includes("/api/auth/")) window.dispatchEvent(new Event("as:signed-out"));
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { const j = await r.json(); msg = j.detail || j.error || msg; } catch {}
    const e = new Error(msg); e.status = r.status; throw e;
  }
  return r.json();
}

export const qs = (params) => {
  const p = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") p.set(k, Array.isArray(v) ? v.join(",") : v); });
  const s = p.toString();
  return s ? "?" + s : "";
};

export const api = {
  get: (url, params) => fetch(url + qs(params), { credentials: "same-origin" }).then(handle),
  post: (url, body) => fetch(url, { method: "POST", headers: MUTATION_HEADERS(), body: JSON.stringify(body || {}) }).then(handle),
  put: (url, body) => fetch(url, { method: "PUT", headers: MUTATION_HEADERS(), body: JSON.stringify(body || {}) }).then(handle),
  del: (url, params) => fetch(url + qs(params), { method: "DELETE", headers: MUTATION_HEADERS() }).then(handle),
};

let metaPromise = null;
export const getMeta = (refresh = false) => {
  if (!metaPromise || refresh) metaPromise = api.get("/api/meta").catch((e) => { metaPromise = null; throw e; });
  return metaPromise;
};
