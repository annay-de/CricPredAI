// Small shared helpers: API calls, job polling, local storage, navigation.

export async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
  });
  let data = null;
  try { data = await r.json(); } catch { data = null; }
  if (!r.ok) {
    const error = new Error((data && data.detail) || `Request failed (${r.status})`);
    error.status = r.status;
    throw error;
  }
  return data;
}

// Wait for a background job, reporting progress (0..1) as it goes.
export async function waitJob(id, onProgress) {
  let delay = 400;
  for (;;) {
    const job = await api(`/api/lab/jobs/${id}`);
    onProgress && onProgress(job.progress || 0);
    if (job.state === 'done') return job.result;
    if (job.state === 'error') throw new Error(job.error || 'The job failed');
    await new Promise(r => setTimeout(r, delay));
    delay = Math.min(1200, delay + 100);
  }
}

// localStorage that never throws (private windows, blocked storage).
export const store = {
  get(key, fallback) {
    try { const v = localStorage.getItem(key); return v == null ? fallback : JSON.parse(v); } catch { return fallback; }
  },
  set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* not kept */ } },
  drop(key) { try { localStorage.removeItem(key); } catch { /* nothing */ } },
};

const routeListeners = new Set();
export function navigate(path, { replace = false } = {}) {
  if (path === location.pathname + location.search) return;
  history[replace ? 'replaceState' : 'pushState']({}, '', path);
  routeListeners.forEach(fn => fn(location.pathname));
  if (!replace) window.scrollTo(0, 0);
}
export function onRoute(fn) { routeListeners.add(fn); return () => routeListeners.delete(fn); }
window.addEventListener('popstate', () => routeListeners.forEach(fn => fn(location.pathname)));

// Internal links go through the router; everything else loads normally.
export function linkClick(event) {
  const a = event.target.closest && event.target.closest('a[href]');
  if (!a || a.target || a.hasAttribute('download') || event.metaKey || event.ctrlKey || event.shiftKey) return;
  const url = new URL(a.href, location.href);
  if (url.origin !== location.origin) return;
  if (!/^\/($|results|matchups|model)/.test(url.pathname)) return;
  event.preventDefault();
  navigate(url.pathname + url.search);
}

let toastFn = null;
export function setToaster(fn) { toastFn = fn; }
export function toast(text) { toastFn && toastFn(text); }

// The last runs, newest first, kept in this browser: enough to rebuild each
// run on the server (same request, same seed, same matches).
const HISTORY = 'cpa_runs_v1';
export function runHistory() { return store.get(HISTORY, []); }
export function rememberRun(entry) {
  const list = runHistory().filter(x => x.id !== entry.id);
  list.unshift(entry);
  store.set(HISTORY, list.slice(0, 12));
}
export function forgetRuns() { store.drop(HISTORY); }
