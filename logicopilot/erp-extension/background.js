// Cargora for Live IMPEX - background worker: sign-in token, config, sending what was saved
// (queued and retried when the network or Cargora is down).
import { SERVERS, collectFrame, fillFrame, findJobNo, mergeFill, mergeFrames } from "./lib/core.js";

const VERSION = chrome.runtime.getManifest().version;
const CONFIG_TTL = 10 * 60 * 1000;
let cache = { at: 0, cfg: null };

const store = {
  get: (keys) => chrome.storage.local.get(keys),
  set: (obj) => chrome.storage.local.set(obj),
};

async function server() {
  const { server: s } = await store.get("server");
  return SERVERS[s] || SERVERS.production;
}

async function api(method, path, body) {
  const { token } = await store.get("token");
  const res = await fetch(`${await server()}/api/v1${path}`, {
    method,
    headers: { "Content-Type": "application/json", "X-Requested-With": "cargora-erp-extension",
               ...(token ? { "X-Cargora-Ext-Token": token } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401) { await store.set({ token: "", user: "" }); cache = { at: 0, cfg: null }; }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

async function config() {
  const { token } = await store.get("token");
  if (!token) return { enabled: false, signedIn: false };
  if (cache.cfg && Date.now() - cache.at < CONFIG_TTL) return cache.cfg;
  try {
    cache = { at: Date.now(), cfg: { ...(await api("GET", "/ext/config")), signedIn: true } };
  } catch (e) {
    return { enabled: false, signedIn: !!(await store.get("token")).token, error: String(e.message || e) };
  }
  return cache.cfg;
}

async function bumpCount() {
  const day = new Date().toISOString().slice(0, 10);
  const { count = { day, n: 0 } } = await store.get("count");
  const next = count.day === day ? { day, n: count.n + 1 } : { day, n: 1 };
  await store.set({ count: next });
  chrome.action.setBadgeText({ text: String(next.n) });
  chrome.action.setBadgeBackgroundColor({ color: "#3730a3" });
  return next.n;
}

async function send(payload) {
  try {
    await api("POST", "/ext/observe", payload);
    return true;
  } catch (e) {
    const { queue = [] } = await store.get("queue");
    queue.push({ payload, at: Date.now() });
    await store.set({ queue: queue.slice(-200) });          // never more than 200 waiting
    return false;
  }
}

async function flushQueue() {
  const { queue = [] } = await store.get("queue");
  if (!queue.length) return;
  const left = [];
  for (const item of queue) {
    try { await api("POST", "/ext/observe", item.payload); } catch (e) { left.push(item); }
  }
  await store.set({ queue: left });
}

// Each frame's latest form values, per tab (kept in session storage: the worker may sleep).
async function rememberFrame(tabId, frame, fields) {
  const key = `f:${tabId}`;
  const { [key]: frames = {} } = await chrome.storage.session.get(key);
  frames[frame] = fields;
  await chrome.storage.session.set({ [key]: frames });
  await maybeOffer(tabId, frames);
  await tellJobOpen(tabId, frames);
}

// Checklist for approval (X2): the job open in the ERP -> the page shows "Checklist for approval".
async function tellJobOpen(tabId, frames) {
  const cfg = await config();
  if (!cfg.enabled) return;
  const jobNo = findJobNo(frames, cfg.job_no_ids);
  if (jobNo) chrome.tabs.sendMessage(tabId, { type: "job-open", jobNo }, { frameId: 0 }).catch(() => {});
}

// Container Tracking (T6): a job open in the ERP that has values to fill (IGM no. / date / line, inward
// date) -> a small panel in the page; the operator decides. Asked once per job per tab.
async function maybeOffer(tabId, frames) {
  const cfg = await config();
  if (!cfg.enabled) return;
  const jobNo = findJobNo(frames, cfg.job_no_ids);
  if (!jobNo) return;
  const key = `o:${tabId}`;
  const { [key]: last } = await chrome.storage.session.get(key);
  if (last && last.jobNo === jobNo && Date.now() - last.at < 10 * 60 * 1000) return;
  await chrome.storage.session.set({ [key]: { jobNo, at: Date.now(), items: [] } });
  let items = [];
  try { items = (await api("GET", `/ext/tracking/offer?erp_job_no=${encodeURIComponent(jobNo)}`)).items || []; } catch (e) { return; }
  if (!items.length) return;
  await chrome.storage.session.set({ [key]: { jobNo, at: Date.now(), items } });
  chrome.tabs.sendMessage(tabId, { type: "fill-offer", jobNo, items }, { frameId: 0 }).catch(() => {});
}

async function doFill(tabId) {
  const key = `o:${tabId}`;
  const { [key]: offer } = await chrome.storage.session.get(key);
  if (!offer || !offer.items || !offer.items.length) return { ok: false, error: "Nothing to fill." };
  const targets = offer.items.filter((x) => (x.ids || []).length);
  const ran = targets.length
    ? await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, func: fillFrame, args: [targets] }).catch(() => [])
    : [];
  const got = mergeFill(ran);
  const seen = new Set(got.map((x) => x.id));
  for (const x of offer.items) if (!seen.has(x.id)) got.push({ id: x.id, outcome: "missing", existing: "" });
  try { await api("POST", "/ext/tracking/result", { results: got }); } catch (e) { /* shown below anyway */ }
  await chrome.storage.session.set({ [key]: { ...offer, items: [] } });
  const n = (o) => got.filter((x) => x.outcome === o).length;
  return { ok: true, filled: n("filled"), same: n("same"), different: n("different"), missing: n("missing") };
}

async function freshRead(tabId, cfg) {
  // Best effort: the frames may already be reloading after Save - never wait more than 1.5 s.
  const read = chrome.scripting.executeScript({
    target: { tabId, allFrames: true }, func: collectFrame, args: [cfg.max_fields || 2000, cfg.max_value || 500],
  }).then(mergeFrames).catch(() => ({}));
  return Promise.race([read, new Promise((r) => setTimeout(() => r({}), 1500))]);
}

async function onSave(tabId, page, clickedFrame, clickedFields) {
  const cfg = await config();
  if (!cfg.enabled) return { ok: false };
  const key = `f:${tabId}`;
  const { [key]: kept = {} } = await chrome.storage.session.get(key);
  // kept values (updated as people type) < a fresh read < the clicked frame's values at the click
  const fields = { ...kept, ...(await freshRead(tabId, cfg)) };
  if (clickedFrame && clickedFields) fields[clickedFrame] = clickedFields;
  const payload = { event: "save", page, erp_job_no: findJobNo(fields, cfg.job_no_ids) || null, fields };
  const sent = await send(payload);
  const n = await bumpCount();
  return { ok: true, sent, count: n, jobNo: payload.erp_job_no };
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (async () => {
    if (msg.type === "config") return config();
    if (msg.type === "frame" && sender.tab) return rememberFrame(sender.tab.id, msg.frame || "frame", msg.fields || {});
    if (msg.type === "save" && sender.tab) return onSave(sender.tab.id, msg.page || "", msg.frame, msg.fields);
    if (msg.type === "fill" && sender.tab) return doFill(sender.tab.id);
    if (msg.type === "approval-preview") return api("GET", `/ext/approval/preview?erp_job_no=${encodeURIComponent(msg.jobNo || "")}`);
    if (msg.type === "approval-send") {
      return api("POST", "/ext/approval/send", { erp_job_no: msg.jobNo, to: msg.to || "", cc: msg.cc || "",
        remember: !!msg.remember, filename: msg.filename || "", pdf_base64: msg.pdf || "" });
    }
    if (msg.type === "status") {
      const s = await store.get(["user", "server", "count", "queue"]);
      return { user: s.user || "", server: s.server || "production", today: (s.count && s.count.day === new Date().toISOString().slice(0, 10)) ? s.count.n : 0,
               waiting: (s.queue || []).length, version: VERSION, cfg: await config() };
    }
    if (msg.type === "login") {
      await store.set({ server: msg.server || "production" });
      const r = await api("POST", "/ext/login", { email: msg.email, password: msg.password, label: "Chrome", version: VERSION });
      await store.set({ token: r.token, user: r.user });
      cache = { at: 0, cfg: null };
      return { ok: true, user: r.user };
    }
    if (msg.type === "logout") {
      try { await api("POST", "/ext/logout"); } catch (e) { /* already gone */ }
      await store.set({ token: "", user: "" });
      cache = { at: 0, cfg: null };
      return { ok: true };
    }
    return null;
  })().then(reply, (e) => reply({ ok: false, error: String(e.message || e) }));
  return true;   // answer asynchronously
});

chrome.tabs.onRemoved.addListener((tabId) => chrome.storage.session.remove([`f:${tabId}`, `o:${tabId}`]));
chrome.alarms.create("flush", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === "flush") flushQueue(); });
