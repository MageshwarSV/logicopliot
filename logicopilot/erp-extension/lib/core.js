// Pure parts of the extension (tested by selftest.js without Chrome).

export const SERVERS = {
  production: "https://cargora.axioralabs.ai",
  sit: "https://cargorasit.axioralabs.ai",
};
export const JOB_NO = /\b[A-Z]{2,5}\/[A-Z]{1,4}\/\d{2,6}\/\d{2}-\d{2}\b/;

// Runs INSIDE each ERP frame (chrome.scripting.executeScript serialises it): the frame's form fields
// as {frame, fields: {element id: value}}. Self-contained - uses nothing from outside.
export function collectFrame(maxFields = 2000, maxValue = 500) {
  const skip = new Set(["password", "file", "button", "submit", "image", "reset"]);
  const fields = {};
  let n = 0;
  for (const el of document.querySelectorAll("input, select, textarea")) {
    if (n >= maxFields) break;
    const type = (el.type || "").toLowerCase();
    if (skip.has(type)) continue;
    const key = el.id || el.name;
    if (!key || key.startsWith("__")) continue;
    let value;
    if (el.tagName === "SELECT") {
      const opt = el.selectedIndex >= 0 ? el.options[el.selectedIndex] : null;
      value = opt ? (opt.text || opt.value || "").trim() : "";
    } else if (type === "checkbox" || type === "radio") {
      if (!el.checked) continue;
      value = el.value || "on";
    } else {
      value = (el.value || "").trim();
    }
    fields[key] = String(value).slice(0, maxValue);
    n += 1;
  }
  let frame = "top";
  try {
    if (window.top !== window) frame = window.frameElement && window.frameElement.id ? `#${window.frameElement.id}` : location.pathname;
  } catch (e) { frame = location.pathname; }
  return { frame, fields };
}

// executeScript results -> {frame: fields}; two frames with the same name are numbered.
export function mergeFrames(results) {
  const out = {};
  for (const r of results || []) {
    const v = r && r.result;
    if (!v || !v.fields) continue;
    let key = v.frame || "frame";
    let i = 2;
    while (out[key]) key = `${v.frame}#${i++}`;
    out[key] = v.fields;
  }
  return out;
}

export function findJobNo(frames, jobNoIds = ["txtJobNo"]) {
  for (const f of Object.values(frames || {})) {
    for (const id of jobNoIds) {
      const m = String(f[id] || "").toUpperCase().match(JOB_NO);
      if (m) return m[0];
    }
  }
  return "";
}

// Is the clicked element (or one of its 5 nearest parents) a Save button?
export function isSaveTarget(el, saveIds) {
  const ids = new Set(saveIds || []);
  for (let i = 0, cur = el; cur && i < 6; i += 1, cur = cur.parentElement) {
    if (cur.id && ids.has(cur.id)) return true;
  }
  return false;
}

// ---------------------------------------------------------------- side panel (Cargora AI Job Buddy)
// "24 Dec, 6:05 pm" in India time, "" when there is no date.
export function when(iso) {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

// Only a PDF or a picture is shown in a tab; anything else (a mail attachment can be HTML) is saved as a
// file, so nothing a customer sent can ever run inside the extension.
export function opensInTab(type) {
  return ["application/pdf", "image/png", "image/jpeg"].includes(String(type || "").toLowerCase());
}

// Which failed jobs have not been told to the person yet. `told` = job ids shown before; a job that left the
// list is forgotten, so it is told again if it fails once more.
export function newFailures(jobs, told) {
  const known = new Set(told || []);
  return (jobs || []).filter((j) => !known.has(`${j.job_id}|${j.failed_at}`));
}
export const failureKeys = (jobs) => (jobs || []).map((j) => `${j.job_id}|${j.failed_at}`);
