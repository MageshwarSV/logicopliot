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

// ---------------------------------------------------------------- Container Tracking fill (T6)
// Runs INSIDE each ERP frame (executeScript serialises it). targets: [{id, field, value, ids: [element ids]}].
// Types a value only into an EMPTY box, fires the events the ERP listens to, never clicks Save.
// Returns [{id, outcome: filled|same|different|missing, existing}] for this frame.
export function fillFrame(targets) {
  const norm = (v) => String(v || "").replace(/\s+/g, "").toUpperCase();
  const out = [];
  for (const t of targets || []) {
    let res = { id: t.id, outcome: "missing", existing: "" };
    for (const eid of t.ids || []) {
      const el = document.getElementById(eid);
      if (!el || !("value" in el)) continue;
      const now = String(el.value || "").trim();
      if (!now) {
        if (el.disabled || el.readOnly) { res = { id: t.id, outcome: "missing", existing: "" }; continue; }
        el.focus();
        el.value = t.value;
        for (const ev of ["input", "change", "blur"]) el.dispatchEvent(new Event(ev, { bubbles: true }));
        res = { id: t.id, outcome: "filled", existing: "" };
      } else {
        res = { id: t.id, outcome: norm(now) === norm(t.value) ? "same" : "different", existing: now.slice(0, 200) };
      }
      break;
    }
    out.push(res);
  }
  return out;
}

// executeScript results of fillFrame -> one outcome per value (a box is in one frame only):
// filled > same > different > missing.
export function mergeFill(results) {
  const rank = { filled: 4, same: 3, different: 2, missing: 1 };
  const best = {};
  for (const r of results || []) {
    for (const x of (r && r.result) || []) {
      if (!best[x.id] || rank[x.outcome] > rank[best[x.id].outcome]) best[x.id] = x;
    }
  }
  return Object.values(best);
}
