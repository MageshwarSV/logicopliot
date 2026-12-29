// Pure parts of the extension (tested by selftest.js without Chrome).

export const SERVERS = {
  production: "https://cargora.axioralabs.ai",
  sit: "https://cargorasit.axioralabs.ai",
};
export const JOB_NO = /\b[A-Z]{2,5}\/[A-Z]{1,4}\/\d{2,6}\/\d{2}-\d{2}\b/;

// Runs INSIDE each ERP frame (chrome.scripting.executeScript serialises it): the frame's form fields
// as {frame, fields: {element id: value}}. Self-contained - uses nothing from outside.
export function collectFrame(maxFields = 2000, maxValue = 500) {
  if (location.protocol === "moz-extension:") return null;      // Firefox runs this in Job Buddy's own panel too: not the ERP's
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

// ---------------------------------------------------------------- the values AI assumed on the open job
// What the server says about how a value was chosen -> a few words for the person who checks it.
const WHY = [
  [/^learned from (\d+) job/i, (m) => `Same as in ${m[1]} earlier ${m[1] === "1" ? "job" : "jobs"}`],
  [/^learned: went into the ERP with this branch (\d+)/i, (m) => `Used ${m[1]} ${m[1] === "1" ? "time" : "times"} before`],
  [/most used on this template/i, () => "Not in the documents. The most used value"],
  [/^address nearest/i, () => "Nearest address, not an exact match"],
  [/document address matches/i, () => "The address in the documents matches"],
  [/^first branch/i, () => "No address matched. The first branch"],
  [/^nearest name to/i, () => "Nearest name, not an exact match"],
  [/^(AI match|close match) for ("[^"]*")/i, (m) => `Matched by AI from ${m[2]}`],
  [/not printed - the shipper's country/i, () => "Not in the documents. The shipper's country"],
  [/not on the invoice/i, () => "Not written on the invoice"],
  [/tariff's unit for CTH/i, () => "The unit in the customs tariff for this CTH"],
];
export function plainWhy(why) {
  for (const [re, say] of WHY) { const m = re.exec(why || ""); if (m) return say(m); }
  return String(why || "").replace(/ \([\d.]+\)$/, "");
}

// "invoice 11", "invoice 2" ... -> "all 15 invoices"; "line 1", "line 2" -> "line 1, 2".
export function places(where, invoices) {
  const all = [...new Set(where.filter(Boolean))];
  for (const word of ["invoice", "line"]) {
    const nos = all.map((w) => (new RegExp(`^${word} (\\d+)$`).exec(w) || [])[1]).filter(Boolean).map(Number).sort((a, b) => a - b);
    if (!nos.length || nos.length !== all.length) continue;
    if (word === "invoice" && nos.length > 1 && nos.length === invoices) return `all ${invoices} invoices`;
    return `${word} ${nos.slice(0, 5).join(", ")}${nos.length > 5 ? ` and ${nos.length - 5} more` : ""}`;
  }
  return all.slice(0, 3).join(", ") + (all.length > 3 ? ` and ${all.length - 3} more` : "");
}

// [{label, value, why, where}] to check: the values waiting for a check, and those AI guessed that the server
// lists apart (nearest tariff code, country of origin, matched party). Equal ones become one row. `rest` is
// what Cargora worked out without a guess.
export function assumed(job) {
  const rows = [], rest = [], n = (job.invoices || []).length;
  const add = (label, value, why, where, fields = []) => {
    const same = rows.find((r) => r.label === label && r.value === value && r.why === why);
    if (same) { same.at.push(where); same.fields.push(...fields); } else rows.push({ label, value, why, at: [where], fields: [...fields] });
  };
  for (const x of job.to_check || []) add(x.label, x.value, plainWhy(x.why), x.where, x.fields);
  for (const x of job.filled || []) {
    const cth = /AI's nearest tariff code on ([^;]+?)(?:;| - |$)/.exec(x.why || "");
    const none = /^No tariff CTH could be found on (.+?)(?: - |$)/.exec(x.why || "");
    if (cth) add("CTH", "", "AI took the nearest tariff code", cth[1], x.fields);
    else if (none) add("CTH", "", "No tariff code was found. Fill it in", none[1], x.fields);
    else if (/^AI match|^close match|not printed - the shipper/i.test(x.why || "")) add(x.label, x.value, plainWhy(x.why), x.where, x.fields);
    else rest.push(x);
  }
  return { rows: rows.map(({ at, ...r }) => ({ ...r, where: places(at, n) })), rest };
}

// The documents by kind, with how many came: "Invoice 1" ... "Invoice 15" are 15 of "Invoice".
export function documentCounts(files, missing) {
  const kinds = [];
  for (const f of (files || []).filter((x) => x.group !== "mail")) {
    const name = (f.title || f.name).replace(/ \d+$/, "");
    const kind = kinds.find((k) => k.name === name);
    if (kind) kind.files.push(f); else kinds.push({ name, files: [f] });
  }
  for (const name of missing || []) if (!kinds.some((k) => k.name === name)) kinds.push({ name, files: [] });
  return kinds;
}
