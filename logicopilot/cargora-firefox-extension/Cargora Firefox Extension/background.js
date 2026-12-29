// Cargora AI - background worker: sign-in token, config, which ERP job each tab has open (for the side
// panel, Cargora AI Job Buddy), its data and files, and sending what was saved (queued and retried when
// the network or Cargora is down).
import { SERVERS, collectFrame, failureKeys, findJobNo, mergeFrames, newFailures } from "./lib/core.js";
import { UPDATE, askGitHub, managedByChrome, updateView } from "./lib/update-checker.js";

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
  await paintBadge();
  return next.n;
}

// The toolbar icon carries one mark: a red "!" for a new version, else today's number of learned saves.
async function paintBadge() {
  const { count } = await store.get("count");
  const today = count && count.day === new Date().toISOString().slice(0, 10) ? String(count.n) : "";
  const { badge } = await updateState();
  await chrome.action.setBadgeText({ text: badge ? "!" : today });
  await chrome.action.setBadgeBackgroundColor({ color: badge ? "#FF0000" : "#3730a3" });
}

// ---- A newer version on GitHub Releases (lib/update-checker.js).
const MANAGED = managedByChrome(chrome.runtime.getManifest());
async function updateState() {
  const { update = {} } = await store.get("update");
  return { ...updateView(MANAGED ? {} : update, VERSION), managed: MANAGED };
}
let checking = null;                                            // two events at once: one question to GitHub
const checkUpdate = (force) => (checking = checking || (async () => {
  if (!MANAGED) {
    const { update = {} } = await store.get("update");
    const next = await askGitHub(update, { force });
    const v = updateView(next, VERSION);
    const tell = v.available && next.notified !== v.latest.version;
    if (tell) next.notified = v.latest.version;                 // told once per version
    // read again: "Later" may have been pressed while GitHub was answering
    const { update: now = {} } = await store.get("update");
    await store.set({ update: { ...next, acknowledged: now.acknowledged, restartedFrom: now.restartedFrom } });
    if (tell) {
      await chrome.notifications.create("update", { type: "basic", iconUrl: "icons/icon128.png", title: "New Job Buddy version",
        message: `Version ${v.latest.version} is ready. Click the Cargora AI icon to see what is new and how to update.` }).catch(() => {});
    }
  }
  await paintBadge();
  return updateState();
})().finally(() => { checking = null; }));
async function noteUpdate(change) {
  const { update = {} } = await store.get("update");
  await store.set({ update: { ...update, ...change } });
  await paintBadge();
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
  await jobOpen(tabId, frame, frames);
}

// The job open in the ERP: kept per tab for the side panel, and told to the page ("Checklist for
// approval"). The frame that just changed wins: an older frame may still hold the job opened before it.
async function jobOpen(tabId, frame, frames) {
  const cfg = await config();
  if (!cfg.enabled) return;
  const jobNo = findJobNo({ [frame]: frames[frame] || {} }, cfg.job_no_ids) || findJobNo(frames, cfg.job_no_ids);
  if (!jobNo) return;
  const key = `j:${tabId}`;
  const { [key]: before } = await chrome.storage.session.get(key);
  if (before !== jobNo) await chrome.storage.session.set({ [key]: jobNo });
  chrome.tabs.sendMessage(tabId, { type: "job-open", jobNo }, { frameId: 0 }).catch(() => {});
}

// Is a job open in any Live IMPEX window? Then the pages without a job (the job list behind it) hide their
// character: one Job Buddy on the screen, the one beside the job.
async function jobWindows() {
  const tabs = await chrome.tabs.query({ url: "https://*.liveimpex.pro/*" });
  const held = await chrome.storage.session.get(tabs.map((t) => `j:${t.id}`));
  return { tabs, open: Object.keys(held).length > 0 };
}
chrome.storage.session.onChanged.addListener(async (c) => {
  if (!Object.keys(c).some((k) => k.startsWith("j:"))) return;
  const { tabs, open } = await jobWindows();
  for (const t of tabs) chrome.tabs.sendMessage(t.id, { type: "job-windows", open }, { frameId: 0 }).catch(() => {});
});

// The panel cannot watch the session storage in Firefox: what changed there is told through the local one.
chrome.storage.session.onChanged.addListener((c) => {
  const keys = Object.keys(c).filter((k) => k === "failed" || k.startsWith("j:"));
  if (keys.length) store.set({ sessionChanged: { keys, at: Date.now() } });
});

// ---- Jobs the ERP did not take (for this person: their Shipment Types and branches, decided by Cargora).
// Looked at once a minute; kept in session storage for the panel, and told to every open Live IMPEX page.
async function checkFailed() {
  const cfg = await config();
  let list = { count: 0, jobs: [] };
  if (cfg.enabled) {
    try { list = await api("GET", "/ext/failed"); } catch (e) {
      if ((await store.get("token")).token) return;            // offline: keep what was known
    }
  }
  const { failed: before } = await chrome.storage.session.get("failed");
  if (JSON.stringify(before) !== JSON.stringify(list)) await chrome.storage.session.set({ failed: list });
  const tabs = await chrome.tabs.query({ url: "https://*.liveimpex.pro/*" });
  const state = await failedState();
  for (const t of tabs) chrome.tabs.sendMessage(t.id, { type: "failed", ...state }, { frameId: 0 }).catch(() => {});
}

async function failedState() {
  const { failed = { count: 0, jobs: [] } } = await chrome.storage.session.get("failed");
  const { told = [] } = await store.get("told");
  return { count: failed.count || 0, fresh: newFailures(failed.jobs, told) };
}

// The message was read (closed, or the list opened): not shown again for these jobs.
async function failedTold() {
  const { failed = { jobs: [] } } = await chrome.storage.session.get("failed");
  await store.set({ told: failureKeys(failed.jobs) });
  await checkFailed();
}

// One small window per job, without the browser's menus; the same job again = its window comes to the front.
let opening = Promise.resolve();
// A failed job is asked for by its Cargora id, the job open in the ERP by its ERP number.
// It gets the screen's size in numbers: "maximized" came out one pixel wide on a Mac (29 Dec 2026), a window
// that was there but could not be seen.
const openFix = (jobId, erpJobNo, screen) => (opening = opening.catch(() => {}).then(async () => {
  const { fixWindows = {} } = await chrome.storage.session.get("fixWindows");
  const { left, top, width, height } = screen || {};
  const size = width > 400 && height > 300 ? { left, top, width, height } : { left: 0, top: 0, width: 1280, height: 800 };
  const seen = async (w) => { if (w.width < 400 || w.height < 300) await chrome.windows.update(w.id, { ...size, state: "normal" }); };
  if (fixWindows[jobId]) {
    const there = await chrome.windows.update(fixWindows[jobId], { focused: true }).catch(() => null);
    if (there) { if (there.state !== "minimized") await seen(there); return { ok: true }; }
  }
  const link = erpJobNo ? await api("POST", "/ext/open-link", { erp_job_no: erpJobNo, window: true })
    : await api("POST", "/ext/fix-link", { job_id: jobId });
  if (!String(link.path || "").startsWith("/api/v1/auth/open-job?")) throw new Error("Could not open this job.");
  // The whole job screen (papers beside the values), in a window of its own that fills the screen.
  const w = await chrome.windows.create({ url: (await server()) + link.path, type: "popup", focused: true, ...size });
  fixWindows[jobId] = w.id;
  await chrome.storage.session.set({ fixWindows });
  await seen(await chrome.windows.get(w.id));
  return { ok: true };
}));
chrome.windows.onRemoved.addListener(async (id) => {
  const { fixWindows = {} } = await chrome.storage.session.get("fixWindows");
  const job = Object.keys(fixWindows).find((k) => fixWindows[k] === id);
  if (!job) return;
  delete fixWindows[job];
  await chrome.storage.session.set({ fixWindows });
  checkFailed();                                                // corrected and sent: off the list at once
});

// The page of a document a value comes from, in one small window beside the panel; the next page uses the same one.
const openPage = async (q, screen) => {
  const url = chrome.runtime.getURL(`page.html?${new URLSearchParams(q)}`);
  const { pageWindow } = await chrome.storage.session.get("pageWindow");
  if (pageWindow) {
    const [tab] = await chrome.tabs.query({ windowId: pageWindow }).catch(() => []);
    if (tab) {
      await chrome.tabs.update(tab.id, { url });
      await chrome.windows.update(pageWindow, { focused: true, state: "normal" });
      return { ok: true };
    }
  }
  const { left = 0, top = 0, width = 1280, height = 800 } = screen || {};
  const w = await chrome.windows.create({ url, type: "popup", focused: true, left, top,
    width: Math.max(480, Math.min(820, Math.round(width * 0.55))), height: Math.max(400, height) });
  await chrome.storage.session.set({ pageWindow: w.id });
  return { ok: true };
};

// One file of the open job, or one page of a failed job, for the panel (data URL: messages carry text only).
const jobFile = (jobNo, key) => getFile("job/file", { erp_job_no: jobNo, key });
async function getFile(path, query) {
  const { token } = await store.get("token");
  const res = await fetch(`${await server()}/api/v1/ext/${path}?${new URLSearchParams(query)}`,
    { headers: { "X-Requested-With": "cargora-erp-extension", "X-Cargora-Ext-Token": token || "" } });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `HTTP ${res.status}`);
  const bytes = new Uint8Array(await res.arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return { ok: true, type: (res.headers.get("content-type") || "").split(";")[0], data: btoa(bin) };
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

// Make a job's pop-up window wider for the panel (by < 0: back again). Returns how much it grew.
async function widen(tab, { by, left = 0, max = 0 }) {
  const w = await chrome.windows.get(tab.windowId);
  if (w.type !== "popup" || w.state !== "normal" || !by) return 0;
  const width = by > 0 ? Math.max(w.width, Math.min(w.width + by, max)) : w.width + by;
  const over = by > 0 ? Math.max(0, w.left + width - (left + max)) : 0;      // past the screen's right edge
  if (width !== w.width) await chrome.windows.update(w.id, { width, left: w.left - over });
  return width - w.width;
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (async () => {
    if (msg.type === "config") return config();
    // In Firefox the panel inside the ERP page has no chrome.tabs and no chrome.storage.session: it asks here.
    if (msg.type === "my-tab") return sender.tab ? sender.tab.id : null;
    if (msg.type === "session") return (await chrome.storage.session.get(msg.key))[msg.key] ?? null;
    if (msg.type === "to-page" && sender.tab) { await chrome.tabs.sendMessage(sender.tab.id, { type: msg.what }, { frameId: 0 }); return { ok: true }; }
    if (msg.type === "show-file") {
      await chrome.tabs.create({ url: chrome.runtime.getURL(`file.html?job=${encodeURIComponent(msg.jobNo || "")}&key=${encodeURIComponent(msg.key || "")}`) });
      return { ok: true };
    }
    if (msg.type === "frame" && sender.tab) return rememberFrame(sender.tab.id, msg.frame || "frame", msg.fields || {});
    if (msg.type === "save" && sender.tab) return onSave(sender.tab.id, msg.page || "", msg.frame, msg.fields);
    if (msg.type === "widen" && sender.tab) return widen(sender.tab, msg);
    if (msg.type === "job") return { ok: true, job: await api("GET", `/ext/job?erp_job_no=${encodeURIComponent(msg.jobNo || "")}`) };
    if (msg.type === "job-file") return jobFile(msg.jobNo || "", msg.key || "");
    if (msg.type === "approval-preview") return api("GET", `/ext/approval/preview?erp_job_no=${encodeURIComponent(msg.jobNo || "")}`);
    if (msg.type === "approval-send") {
      return api("POST", "/ext/approval/send", { erp_job_no: msg.jobNo, to: msg.to || "", cc: msg.cc || "",
        remember: !!msg.remember, filename: msg.filename || "", pdf_base64: msg.pdf || "" });
    }
    if (msg.type === "update-state") return updateState();
    if (msg.type === "update-check") return checkUpdate(true);
    if (msg.type === "update-later") { await noteUpdate({ acknowledged: (await updateState()).latest?.version }); return updateState(); }
    if (msg.type === "update-restart") { await noteUpdate({ restartedFrom: VERSION }); chrome.runtime.reload(); return { ok: true }; }
    if (msg.type === "failed-state") return failedState();
    if (msg.type === "job-windows") return { open: (await jobWindows()).open };
    if (msg.type === "failed-told") return failedTold();
    if (msg.type === "failed-check") return checkFailed();
    if (msg.type === "fix-view") return { ok: true, fix: await api("GET", `/ext/failed/fix?job_id=${encodeURIComponent(msg.jobId || "")}`) };
    if (msg.type === "fix-submit") {
      const sent = await api("POST", "/ext/failed/submit", { job_id: msg.jobId, values: msg.values || [] });
      checkFailed();
      return sent;
    }
    if (msg.type === "open-page") return openPage(msg.page || {}, msg.screen);
    if (msg.type === "page-image") return getFile("failed/page", { job_id: msg.job || "", document_id: msg.doc || "", page: msg.page || 1 });
    if (msg.type === "open-fix") return openFix(String(msg.jobId || ""), String(msg.jobNo || ""), msg.screen);
    if (msg.type === "status") {
      const s = await store.get(["user", "server", "count", "queue"]);
      return { user: s.user || "", server: s.server || "production", today: (s.count && s.count.day === new Date().toISOString().slice(0, 10)) ? s.count.n : 0,
               waiting: (s.queue || []).length, version: VERSION, site: await server(), cfg: await config() };
    }
    if (msg.type === "login") {
      await store.set({ server: msg.server || "production" });
      const r = await api("POST", "/ext/login", { email: msg.email, password: msg.password, label: "Firefox", version: VERSION });
      await store.set({ token: r.token, user: r.user });
      cache = { at: 0, cfg: null };
      await store.set({ told: [] });
      checkFailed();
      return { ok: true, user: r.user };
    }
    if (msg.type === "logout") {
      try { await api("POST", "/ext/logout"); } catch (e) { /* already gone */ }
      await store.set({ token: "", user: "" });
      cache = { at: 0, cfg: null };
      await checkFailed();
      return { ok: true };
    }
    return null;
  })().then(reply, (e) => reply({ ok: false, error: String(e.message || e) }));
  return true;   // answer asynchronously
});

chrome.tabs.onRemoved.addListener((tabId) => chrome.storage.session.remove([`f:${tabId}`, `j:${tabId}`]));
// The page itself moved on (another screen, signed out): no job is open until a form says so again.
chrome.tabs.onUpdated.addListener((tabId, info) => { if (info.url) chrome.storage.session.remove(`j:${tabId}`); });
chrome.alarms.create("flush", { periodInMinutes: 1 });
// Made once: this worker starts again all day, and a new alarm each time would never come to its 6 hours.
chrome.alarms.get("update").then((a) => { if (!a) chrome.alarms.create("update", { periodInMinutes: UPDATE.everyMinutes }); });
chrome.alarms.onAlarm.addListener((a) => {
  if (a.name === "flush") { flushQueue(); checkFailed(); }
  if (a.name === "update") checkUpdate();
});
chrome.runtime.onStartup.addListener(() => checkUpdate());
chrome.runtime.onInstalled.addListener(() => checkUpdate(true));
chrome.notifications.onClicked.addListener(async (id) => {
  if (id !== "update") return;
  chrome.notifications.clear(id);
  const { latest } = await updateState();
  if (latest) await chrome.tabs.create({ url: chrome.runtime.getURL("sidepanel.html") });
});
paintBadge();
checkFailed();
