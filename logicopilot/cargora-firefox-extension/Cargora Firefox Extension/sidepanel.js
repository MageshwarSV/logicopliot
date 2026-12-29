// Cargora AI Job Buddy - the panel inside the Live IMPEX page (content.js puts it there). Shows the job
// open on that page and follows it when another job is opened. The same page opens small from Chrome's
// toolbar, only to sign in (this is the Firefox copy). It changes only the values a person
// corrects: Submit to ERP sends a failed job again, Update in ERP changes the job that is open.
import { assumed, documentCounts, opensInTab, when } from "./lib/core.js";

const $ = (id) => document.getElementById(id);
const send = async (msg) => {
  try { return await chrome.runtime.sendMessage(msg); } catch (e) { return { ok: false, error: String(e.message || e) }; }
};
const inPage = window.top !== window;
// Firefox lets a person switch off an add-on's access to a site; nothing works without it, so it is asked for.
const SITES = { origins: chrome.runtime.getManifest().host_permissions };
// Sending the checklist to the client from the ERP is switched off for now (25 Dec 2026): people
// still mail it themselves. true brings the button and its box back.
const CHECKLIST_MAIL = false;
const room = () => ({ left: screen.availLeft || 0, top: screen.availTop || 0, width: screen.availWidth, height: screen.availHeight });
let tabId = null, jobNo = "", turn = 0;

// Every value is put in as text, never as HTML: names and file names come from customers' documents.
function el(tag, cls, ...kids) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  for (const k of kids) if (k !== null && k !== undefined && k !== "") e.append(k);
  return e;
}
const fail = (text) => { $("error").textContent = text || ""; $("error").hidden = !text; };
// Stacky, the Cargora AI character, shows where the job stands. It moves only when that changes.
const stacky = (mood, text) => { $("stacky").dataset.mood = mood; $("says").textContent = text; document.body.classList.remove("jobshown"); };
const empty = (title, text) => $("job").replaceChildren(el("div", "card empty", el("b", "", title), el("span", "muted", text)));

async function openFile(f, no, btn) {
  btn.disabled = true;
  fail("");
  const r = await send({ type: "job-file", jobNo: no, key: f.key });
  btn.disabled = false;
  if (!r || !r.ok) { fail(`${f.name}: ${(r && r.error) || "could not open."}`); return; }
  const bytes = Uint8Array.from(atob(r.data), (c) => c.charCodeAt(0));
  const inTab = opensInTab(r.type);
  // A link made inside the ERP's page may not open in a tab of its own in Firefox: file.html fetches it there.
  if (inTab) { await send({ type: "show-file", jobNo: no, key: f.key }); return; }
  const url = URL.createObjectURL(new Blob([bytes], { type: "application/octet-stream" }));
  const a = document.createElement("a");
  a.href = url; a.download = f.name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

const checkRow = (x, j) => el("li", "", el("div", "asktop", el("span", "why", x.where ? `${x.label} · ${x.where}` : x.label),
  x.fields && x.fields.length ? paperOf(j, x.fields.find((f) => f.source) || x.fields[0]) : null),
  el("span", "value", x.value || "Check it in the ERP"), el("span", "why", x.why));

// The documents on one line: how many of each kind came, so a missing one is seen at once. A kind with one
// file opens it; with more, its files are listed below the line.
function filesLine(j) {
  const mail = j.files.filter((f) => f.group === "mail");
  const box = el("section", "docs"), line = el("div", "docline"), below = el("ul", "docfiles");
  below.hidden = true;
  let open = null;
  const fileRow = (f) => {
    const b = el("button", "file", f.name);
    b.type = "button";
    b.onclick = () => openFile(f, j.erp_job_no, b);
    return el("li", "", b);
  };
  for (const k of [...documentCounts(j.files, j.missing), ...(mail.length ? [{ name: "Mail", files: mail, list: true }] : [])]) {
    if (!k.files.length) { line.append(el("span", "doc miss", `${k.name} 0`)); continue; }
    const b = el("button", "doc", `${k.name} ${k.files.length}`), many = k.list || k.files.length > 1;
    b.type = "button";
    if (many) b.setAttribute("aria-expanded", "false");
    b.onclick = () => {
      if (!many) { openFile(k.files[0], j.erp_job_no, b); return; }
      if (open) open.setAttribute("aria-expanded", "false");
      open = open === b ? null : b;
      if (open) { b.setAttribute("aria-expanded", "true"); below.replaceChildren(...k.files.map(fileRow)); }
      below.hidden = !open;
    };
    line.append(b);
  }
  box.append(line.childNodes.length ? line : el("p", "muted", "No files on this job."), below);
  return box;
}

// Air shipments have air waybills (HAWB / MAWB), sea shipments bills of lading (HBL / MBL), whatever the
// template calls its field.
function billName(j) {
  const mode = /\bair\b/i.test(j.shipment_type) ? "AWB" : /\bsea\b/i.test(j.shipment_type) ? "BL" : "";
  const name = j.bl_label || "BL / AWB";
  return mode && /^[HM]?(BL|AWB)$/.test(name) ? name.replace(/(BL|AWB)$/, mode) : name;
}
function show(j) {
  if (!j.linked) {
    stacky("think", "I have no details for this job.");
    empty(j.erp_job_no, j.reason === "no_access" ? "Cargora entered this job, but your login is not set for its Shipment Type or branch."
      : "This job is not linked to Cargora. It may have been made by hand in the ERP.");
    if (CHECKLIST_MAIL) $("job").append(approvalButton());
    return;
  }
  // The mascot makes room: what to do comes first.
  document.body.classList.add("jobshown");
  const { rows, rest } = assumed(j), edits = new Map(), can = !j.no_update;
  const head = el("section", "jobhead", el("div", "no", j.erp_job_no), el("div", "muted", j.customer),
    el("div", "muted", [j.shipment_type, j.branch, j.bl_no && `${billName(j)} ${j.bl_no}`].filter(Boolean).join(" · ")));

  // Each value has its box right here; one that is no value of the job (a document not received) is only told.
  const row = (x) => (can && x.fields && x.fields.length
    ? el("li", "", ...groups(x.fields).map((g) => group(j, g, edits)), el("span", "why", x.why))
    : checkRow(x, j));
  const ai = rows.length
    ? el("section", "ai", el("div", "aihead", el("h2", "", "AI assumed these", el("span", "count", String(rows.length))),
      el("p", "", can ? "Wrong? Correct it here." : "Please double check with the documents")), el("ul", "", ...rows.map(row)))
    : el("section", "card allok", el("b", "", "AI assumed nothing on this job"), el("span", "", "No value is waiting for a check."));

  const facts = el("dl");
  for (const [k, v] of [[j.invoices.length > 1 ? `Invoices (${j.invoices.length})` : "Invoice", j.invoices.join(", ")],
    ["Received", when(j.received_at)], ["Into the ERP", when(j.in_erp_at)], ["Checklist sent", when(j.checklist_sent_at)]]) {
    if (v) facts.append(el("dt", "", k), el("dd", "", v));
  }
  const more = el("details", "card", el("summary", "", "Job details"), facts,
    rest.length ? el("h3", "", "Also worked out by Cargora") : null, rest.length ? el("ul", "", ...rest.map((x) => checkRow(x, j))) : null);
  const fix = can ? [el("section", "card", el("h2", "", "Correct another value"), another(j, edits)), updateBar(j, edits)]
    : [el("p", "muted note", j.no_update)];
  $("job").replaceChildren(head, filesLine(j), ai, ...fix, more, ...(CHECKLIST_MAIL ? [approvalButton()] : []));
}

// The corrected values go into this same ERP job, after a clear yes; what people changed there stays.
function updateBar(j, edits) {
  const go = el("button", "primary", "Update in ERP"), said = el("div"), bar = el("section", "", go, said);
  said.setAttribute("role", "status");
  const say = (cls, text) => said.replaceChildren(text ? el("p", cls, text) : "");
  const watch = async () => {
    const r = await send({ type: "job-update-state", jobId: j.job_id });
    if (!bar.isConnected && bar.dataset.shown) return;
    bar.dataset.shown = "1";
    const s = (r && r.ok && r.update) || {};
    go.disabled = s.state === "sending";
    if (s.state === "sending") { say("muted", "Cargora is updating this ERP job. It takes a few minutes. Keep this job closed until then."); setTimeout(watch, 10000); }
    if (s.state === "failed") say("error", `Not updated in the ERP. ${s.error}`);
    if (s.state === "done") say("sent", `Updated in the ERP${when(s.at) ? `, ${when(s.at)}` : ""}.`);
  };
  go.onclick = async () => {
    const changes = [...edits.values()];
    if (!changes.length) { say("error", "Correct a value first."); return; }
    if (changes.some((c) => !c.value.trim())) { say("error", "A value is empty. Enter it first."); return; }
    if (!await sure(j, changes)) return;
    go.disabled = true;
    say("muted", "Saving…");
    const r = await send({ type: "job-update", jobId: j.job_id, values: changes.map((c) => ({ id: c.id, value: c.value })) });
    if (!r || !r.ok) { go.disabled = false; say("error", (r && r.error) || "Could not send. Try again."); return; }
    edits.clear();
    watch();
  };
  watch();
  return bar;
}
function sure(j, changes) {
  return new Promise((answer) => {
    const yes = el("button", "primary", "Yes, update"), no = el("button", "secondary", "No");
    const list = el("ul", "", ...changes.slice(0, 8).map((c) => el("li", "", el("span", "why", [c.label, c.where].filter(Boolean).join(", ")),
      el("span", "value", `${c.wasShown || "empty"} → ${c.shown || c.value}`))), changes.length > 8 ? el("li", "muted", `and ${changes.length - 8} more`) : null);
    const box = el("dialog", "sure", el("h2", "", "Update this ERP job?"), el("p", "no", j.erp_job_no), list,
      el("p", "muted", "Only these values change. No new job is made."),
      el("p", "warn", "First save your own changes in the ERP. After you press Yes, close this job there."), yes, no);
    box.setAttribute("aria-label", "Update this ERP job?");
    yes.onclick = () => box.close("yes");
    no.onclick = () => box.close("");
    box.onclose = () => { box.remove(); answer(box.returnValue === "yes"); };
    document.body.append(box);
    box.showModal();
    no.focus();
  });
}

function approvalButton() {
  const b = el("button", "primary", "Send checklist to client");
  b.onclick = async () => {
    fail("");
    const r = await send({ type: "to-page", what: "open-approval" });
    if (!r || !r.ok) fail("Reload the Live IMPEX page, then try again.");
  };
  return b;
}

// Failed jobs: they have no page in Live IMPEX, so they are listed here on every page. The card asks for the
// values the ERP refused and sends the job again; any other value is found by its name.
// While a job is open the list is folded; with none open it is all the panel shows.
function failedCard(j) {
  const errors = j.errors || [j.why], n = j.error_count || errors.length;
  const pill = el("span", `pill ${j.check_erp ? "amber" : "red"}`, j.check_erp ? "Check ERP first" : `${n} ${n === 1 ? "error" : "errors"}`);
  const body = el("div", "fbody", errorList(errors, j.check_erp));
  const card = el("li", "card fjob",
    el("div", "ftop", el("b", "", j.customer || j.reference), pill),
    el("span", "why", [j.customer && j.reference, j.invoice_no && `Inv ${j.invoice_no}`].filter(Boolean).join(" · ")),
    el("span", "why", [j.shipment_type, j.branch, when(j.failed_at)].filter(Boolean).join(" · ")), body);
  const load = async () => {
    const r = await send({ type: "fix-view", jobId: j.job_id });
    const f = r && r.ok && r.fix;
    if (f && f.state === "failed") { body.replaceChildren(f.check_erp ? askErp(j, f, card, pill, body) : fixForm(j, f, card, pill, body)); return; }
    if (f) return;
    const again = el("button", "secondary", "Try again");
    again.type = "button";
    again.onclick = () => { again.disabled = true; load(); };
    body.replaceChildren(errorList(errors, j.check_erp), el("p", "muted", (r && r.error) || "Could not read this job."), again);
  };
  onSight(card, load);
  return card;
}
const errorList = (errors, amber) => el("ul", amber ? "errs amber" : "errs", ...errors.map((x) => el("li", "", x)));
// Asked for when the card is seen, not for the whole list at once.
const sights = new Map();
const watcher = new IntersectionObserver((seen) => {
  for (const x of seen) if (x.isIntersecting && sights.has(x.target)) { const go = sights.get(x.target); sights.delete(x.target); watcher.unobserve(x.target); go(); }
});
const onSight = (card, go) => { sights.set(card, go); watcher.observe(card); };

// The entry stopped halfway: the person looks in the ERP, so the job never goes in twice.
function askErp(j, f, card, pill, body) {
  const yes = el("button", "primary", "Yes, it is in the ERP"), no = el("button", "secondary", "No, send it again"), wrong = el("p", "error");
  yes.type = no.type = "button";
  wrong.hidden = true;
  const box = el("div", "", errorList(f.errors && f.errors.length ? f.errors : j.errors || [j.why], true),
    el("p", "asked", "Look in the ERP. Is this job there?"), yes, no, wrong);
  yes.onclick = async () => {
    yes.disabled = no.disabled = true;
    const r = await send({ type: "fix-in-erp", jobId: j.job_id });
    if (r && r.ok) return;                                  // it leaves the list by itself
    yes.disabled = no.disabled = false;
    wrong.textContent = (r && r.error) || "Could not save. Try again.";
    wrong.hidden = false;
  };
  no.onclick = () => body.replaceChildren(fixForm(j, { ...f, errors: [] }, card, pill, body, true));
  return box;
}

function pageIcon() {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "M14 3v5h5M7 3h7l5 5v13H7zM10 13h6M10 17h6");
  svg.append(path);
  return svg;
}
// The document a value comes from: only that page opens, in a small window.
function paperOf(j, x) {
  if (!x.source) return x.missing_document ? el("span", "lost", `${x.missing_document} missing`) : null;
  const s = x.source, b = el("button", "paper", pageIcon(), s.title);
  b.type = "button";
  b.title = `Open this page of the ${s.title}`;
  b.onclick = async () => {
    const r = await send({ type: "open-page", screen: room(), page: { job: j.job_id, doc: s.document_id, page: s.page, pages: s.pages,
      title: s.title, name: j.reference || j.erp_job_no, ...(s.box ? { box: s.box.join(",") } : {}) } });
    if (!r || !r.ok) fail((r && r.error) || "Could not open this page.");
  };
  return b;
}
const shownAs = (x, value) => (x.options.find((o) => o.value === value) || { label: value }).label;
let boxes = 0;
// The box itself: typed, a date, or chosen from its list. What is typed is kept in `edits` when it differs
// from the job's own value, so it is still there when the box is drawn again.
function inputFor(j, x, edits) {
  const id = `v${++boxes}`, many = x.search || x.options.length > 30 || (x.options.length > 0 && !x.only_options);
  let input;
  if (x.options.length && !many) {
    const known = x.options.some((o) => o.value === x.value);
    input = el("select", "", ...[{ value: "", label: x.value && !known ? `${x.value} (not in the list)` : "Choose" }, ...x.options].map((o) => new Option(o.label, o.value)));
  } else {
    input = el("input");
    input.type = x.type === "date" ? "date" : "text";
    input.autocomplete = "off";
  }
  const first = input.matches("select") && !x.options.some((o) => o.value === x.value) ? "" : x.value;
  input.value = edits.has(x.id) ? edits.get(x.id).value : first;
  input.id = id;
  input.dataset.id = x.id;
  const note = () => {
    if (input.value === first) edits.delete(x.id);
    else edits.set(x.id, { id: x.id, label: x.label, where: x.where, value: input.value, shown: shownAs(x, input.value), wasShown: shownAs(x, x.value) });
  };
  input.addEventListener("input", note);
  input.addEventListener("change", note);
  input.put = (v) => { input.value = v; note(); };
  if (!many) return { id, input, list: null };
  const list = el("datalist", "", ...x.options.map((o) => new Option(o.label, o.value)));
  list.id = `${id}-l`;
  input.setAttribute("list", list.id);
  if (x.search) {                                           // a long list (parties, ports): asked for as it is typed
    let timer = 0;
    input.placeholder = "Type to search the list";
    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const typed = input.value, r = await send({ type: "choices", jobId: j.job_id, id: x.id, q: typed });
        if (r && r.ok && typed === input.value) list.replaceChildren(...r.options.map((o) => new Option(o.label, o.value)));
      }, 300);
    });
  }
  return { id, input, list };
}
function fixField(j, x, edits) {
  const { id, input, list } = inputFor(j, x, edits);
  input.setAttribute("aria-describedby", `${id}-e`);
  const label = el("label", "", x.label);
  label.htmlFor = id;
  const need = el("p", "need", [x.needs, x.example && `Example: ${x.example}`].filter(Boolean).join(" "));
  need.id = `${id}-e`;
  const box = el("div", "ask", el("div", "asktop", label, paperOf(j, x)), x.where ? el("span", "why", x.where) : null, input, list, need);
  if (x.suggest && x.suggest !== x.value) {
    const use = el("button", "link", "Use this");
    use.type = "button";
    use.onclick = () => input.put(x.suggest);
    box.append(el("p", "tip", "AI suggests ", el("b", "", shownAs(x, x.suggest)), " ", use));
  }
  return box;
}
// The same value on many lines is one block: a value for all of them, then the lines.
function groups(fields) {
  const by = new Map();
  for (const x of fields) by.set(x.label, [...(by.get(x.label) || []), x]);
  return [...by.values()];
}
const LINES = 3;
function group(j, fields, edits) {
  if (fields.length === 1) return fixField(j, fields[0], edits);
  const x = fields[0], inputs = [];
  const rows = fields.map((f, i) => {
    const { id, input, list } = inputFor(j, f, edits);
    const label = el("label", "", f.where || `${i + 1}`);
    label.htmlFor = id;
    label.title = f.where;
    if (f.suggest && f.suggest !== f.value && !input.matches("select")) input.placeholder = `AI: ${f.suggest}`;
    inputs.push(input);
    const r = el("div", "lrow", label, input, list);
    r.hidden = i >= LINES;
    return r;
  });
  const all = inputFor(j, { ...x, id: "", value: "", suggest: "" }, new Map()), use = el("button", "secondary", "Fill all");
  delete all.input.dataset.id;
  all.input.setAttribute("aria-label", `${x.label}: same value for all lines`);
  if (!all.input.matches("select")) all.input.placeholder = "Same value for all lines";
  use.type = "button";
  use.onclick = () => { if (all.input.value.trim()) for (const i of inputs) i.put(all.input.value); };
  const box = el("div", "ask", el("div", "asktop", el("b", "glabel", `${x.label}, ${fields.length} lines`), paperOf(j, fields.find((f) => f.source) || x)),
    x.needs ? el("p", "need", x.needs) : null, el("div", "allrow", all.input, use, all.list), ...rows);
  if (fields.length > LINES) {
    const more = el("button", "link", `Show ${fields.length - LINES} more lines`);
    more.type = "button";
    more.onclick = () => { for (const r of rows) r.hidden = false; more.remove(); };
    box.append(more);
  }
  box.reveal = () => { for (const r of rows) r.hidden = false; };
  return box;
}
// Any other value of the job, found by its name.
function another(j, edits) {
  const q = el("input"), out = el("div");
  q.type = "search";
  q.placeholder = "Type its name, like net weight";
  q.setAttribute("aria-label", "Find a value by its name");
  let timer = 0;
  const look = async () => {
    const words = q.value.trim();
    if (words.length < 2) { out.replaceChildren(); return; }
    const r = await send({ type: "values", jobId: j.job_id, q: words });
    if (words !== q.value.trim()) return;
    if (!r || !r.ok) { out.replaceChildren(el("p", "error", (r && r.error) || "Could not search.")); return; }
    out.replaceChildren(...groups(r.fields).map((g) => group(j, g, edits)),
      r.fields.length ? (r.more ? el("p", "muted", `${r.more} more. Type more of the name.`) : "") : el("p", "muted", "No value with this name."));
  };
  q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(look, 350); });
  q.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(timer); look(); } });
  return el("div", "another", q, out);
}
function fixForm(j, f, card, pill, body, notInErp) {
  const wrong = el("p", "error"), go = el("button", "primary", "Submit to ERP"), edits = new Map();
  wrong.hidden = true;
  wrong.setAttribute("role", "alert");
  const blocks = groups(f.fields).map((g) => group(j, g, edits));
  // What has no box of its own is looked for by its name; else the search waits behind a small link.
  const find = el("details", "find", el("summary", "", "Correct another value"), another(j, edits));
  find.open = !f.fields.length && !notInErp;
  const form = el("form", "fix", f.errors && f.errors.length ? errorList(f.errors) : null, ...blocks, find, wrong, go);
  form.noValidate = true;
  const say = (text) => { wrong.textContent = text; wrong.hidden = !text; };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const asked = blocks.flatMap((b) => [...b.querySelectorAll("[data-id]")]);
    const empty = asked.find((i) => !i.value.trim());
    if (empty) {
      for (const b of blocks) if (b.reveal && b.contains(empty)) b.reveal();
      say(`Enter ${f.fields.find((x) => x.id === empty.dataset.id).label}.`);
      empty.focus();
      return;
    }
    if ([...edits.values()].some((c) => !c.value.trim())) { say("A value is empty. Enter it first."); return; }
    say("");
    go.disabled = true;
    go.textContent = "Sending…";
    following.set(j.job_id, card);
    const values = new Map([...edits.values()].map((c) => [c.id, c.value]));
    for (const i of asked) values.set(i.dataset.id, i.value);
    const r = await send({ type: "fix-submit", jobId: j.job_id, notInErp: !!notInErp, values: [...values].map(([id, value]) => ({ id, value })) });
    if (!r || !r.ok) {
      following.delete(j.job_id);
      go.disabled = false;
      go.textContent = "Submit to ERP";
      say((r && r.error) || "Could not send. Try again.");
      return;
    }
    pill.className = "pill amber";
    pill.textContent = "Sending";
    body.replaceChildren(el("p", "muted", "The values are saved. Cargora is entering the job in the ERP; it takes a few minutes. You can go on working."));
    follow(j, card, pill, body);
  };
  return form;
}
// The jobs sent from here stay on screen until their result is known, though they are off the failed list.
const following = new Map();
async function follow(j, card, pill, body) {
  await new Promise((r) => setTimeout(r, 10000));
  const r = await send({ type: "fix-view", jobId: j.job_id });
  const f = r && r.ok && r.fix;
  if (!f || f.state === "sending") { follow(j, card, pill, body); return; }
  if (f.state === "failed") {                               // refused again: a new card asks for what is left
    following.delete(j.job_id);
    for (const [k, c] of cards) if (c === card) cards.delete(k);
    await send({ type: "failed-check" });
    showFailed();
    return;
  }
  pill.className = "pill green";
  pill.textContent = "In the ERP";
  const ok = el("button", "secondary", "OK");
  ok.type = "button";
  ok.onclick = () => { following.delete(j.job_id); showFailed(); };
  body.replaceChildren(el("p", "sent", f.erp_job_no || "The job is in the ERP."), ok);
}

let noJobOpen = false, foldedByHand = null, drawn = "";
const cards = new Map();                                    // kept, so what was typed stays when the list is drawn again
const typing = () => $("failed").contains(document.activeElement) && document.activeElement.matches("input, select");
$("failed").addEventListener("focusout", () => setTimeout(() => { if (!typing()) showFailed(); }, 1000));
async function showFailed() {
  const failed = await send({ type: "session", key: "failed" });
  const list = (failed && failed.jobs) || [], signedIn = inPage && !$("logout").hidden;
  const key = (j) => `${j.job_id}|${j.failed_at}`;
  const now = new Map();
  for (const [id, card] of following) now.set(id, card);
  for (const j of list) if (!following.has(j.job_id)) now.set(key(j), cards.get(key(j)) || failedCard(j));
  const count = ((failed && failed.count) || 0) + [...following.keys()].filter((id) => !list.some((j) => j.job_id === id)).length;
  const shown = signedIn && now.size > 0;
  const next = JSON.stringify([shown, noJobOpen, count, [...now.keys()]]);
  if (next === drawn || (shown && drawn && typing())) return;
  drawn = next;
  cards.clear();
  for (const [k, c] of now) cards.set(k, c);
  $("failed").hidden = !shown;
  document.body.classList.toggle("onlyfailed", shown && noJobOpen);
  if (!shown) { $("failed").replaceChildren(); return; }
  const title = ["Failed jobs", el("span", "count red", String(count))];
  const all = el("ul", "fjobs", ...now.values());
  const rest = count > now.size ? el("p", "muted", `The newest ${now.size} are shown.`) : "";
  if (noJobOpen) { $("failed").replaceChildren(el("h1", "", ...title), all, rest); return; }
  const box = el("details", "strip", el("summary", "", el("b", "", `${count} ${count === 1 ? "job" : "jobs"} pending`), el("span", "fixit", "Fix errors")),
    el("div", "", all, rest));
  box.open = foldedByHand === false;
  box.querySelector("summary").onclick = () => { foldedByHand = box.open; };
  $("failed").replaceChildren(box);
}

// A newer version is on GitHub: what is new, and the steps. A person replaces the files - Chrome does not let
// an extension do that itself - and "Restart Job Buddy" then loads them.
let stepsOpen = false;
async function showUpdate(state) {
  const u = state || await send({ type: "update-state" });
  if (!u || !u.installed) return;
  const line = $("version");
  line.replaceChildren(`Version ${u.installed}`);
  if (!u.managed) {
    if (!u.available) line.append(u.error ? ` · ${u.error} ` : u.latest ? ` · Latest ${u.latest.version} · You are using the latest version. ` : " ");
    const again = el("button", "link", "Check for updates");
    again.onclick = async () => { again.disabled = true; again.textContent = "Checking…"; await showUpdate(await send({ type: "update-check" })); };
    if (!u.available) line.append(again);
  }
  $("update").hidden = !u.available;
  if (!u.available) return;
  const { version, name, notes, published, url, zip } = u.latest;
  const link = (text, href, cls) => { const a = el("a", cls, text); a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer"; return a; };
  const facts = el("dl", "", el("dt", "", "You have"), el("dd", "", u.installed), el("dt", "", "New version"), el("dd", "", version));
  if (when(published)) facts.append(el("dt", "", "Released"), el("dd", "", when(published)));
  const restart = el("button", "secondary", "Restart Job Buddy");
  restart.onclick = async () => { restart.disabled = true; await send({ type: "update-restart" }); };
  const steps = el("div", "steps",
    el("ol", "",
      el("li", "", zip ? link("Download the new version", zip) : link("Open the download page", url), zip ? el("span", "why", "Not working? ", link("Open the download page", url)) : null),
      el("li", "", "Open the zip and copy the “Cargora AI” folder inside it."),
      el("li", "", "Paste it where your “Cargora AI” folder is now, and choose Replace."),
      el("li", "", "Press Restart Job Buddy, then reload the Live IMPEX page.")),
    restart);
  steps.hidden = !(stepsOpen || u.notReplaced);
  const how = el("button", "primary", "Update steps");
  how.onclick = () => { stepsOpen = steps.hidden; steps.hidden = !stepsOpen; };
  const later = el("button", "link", "Later");
  later.onclick = async () => { stepsOpen = false; await send({ type: "update-later" }); $("update").hidden = true; };
  $("update").replaceChildren(el("h2", "", "Update available", el("span", "count red", version)), el("p", "value", name), facts,
    ...(notes ? [el("p", "notes", notes)] : []), ...(u.notReplaced ? [el("p", "error", `Job Buddy started again but is still ${u.installed}. The files went to another folder: do step 3 again.`)] : []),
    how, steps, later);
}

// Which job is in front: the active tab of this window, and the job number its page reported.
async function refresh(force) { await look(force); await showFailed(); }
async function look(force) {
  const mine = ++turn;                                   // a slower, older answer never replaces a newer one
  const s = await send({ type: "status" });
  if (mine !== turn) return;
  const signedIn = !!(s && s.user && s.cfg && s.cfg.signedIn);
  if (!signedIn || !s.cfg.enabled) noJobOpen = false;
  $("signin").hidden = signedIn;
  $("logout").hidden = !signedIn;
  $("who").textContent = signedIn ? `${s.user}${s.server === "sit" ? " · SIT (testing)" : ""}` : "";
  $("foot").textContent = signedIn ? `Saves learned today: ${s.today}${s.waiting ? ` · waiting to send: ${s.waiting}` : ""}` : "";
  if (!signedIn) { stacky("hi", "Hello! Sign in and I will help with your jobs."); jobNo = ""; $("job").replaceChildren(); return; }
  if (!s.cfg.enabled) { stacky("think", "I am not ready yet."); jobNo = ""; empty("Not ready", s.cfg.error || "Cargora AI is not switched on for your company."); return; }

  if (!inPage) { stacky("hi", "Hello!"); empty("Signed in", "Reload the Live IMPEX page once, open a job there and press Cargora AI Job Buddy."); return; }
  const id = await send({ type: "my-tab" });
  const held = await send({ type: "session", key: `j:${id}` });
  const no = typeof held === "string" ? held : "";
  if (mine !== turn) return;
  if (!force && id === tabId && no && no === jobNo) return;
  tabId = id;
  jobNo = no;
  noJobOpen = !no;
  fail("");
  showFailed();
  if (!no) { stacky("hi", "Hello! Open a job and I will look at it."); empty("No job open", "Open a job in Live IMPEX and it shows here by itself."); return; }
  stacky("think", "Reading this job…");
  empty(no, "Loading…");
  const r = await send({ type: "job", jobNo: no });
  if (mine !== turn) return;
  if (r && r.ok && r.job) { show(r.job); return; }
  stacky("think", "I could not read this job.");
  jobNo = "";                                            // so the next look tries again
  $("job").replaceChildren();
  fail((r && r.error) || "Could not reach Cargora.");
  const again = el("button", "secondary", "Try again");
  again.onclick = () => refresh(true);
  $("job").append(again);
}

$("signin").addEventListener("submit", async (e) => {
  e.preventDefault();
  fail("");
  $("login").disabled = true;
  const r = await send({ type: "login", server: $("server").value, email: $("email").value.trim(), password: $("password").value });
  $("login").disabled = false;
  $("password").value = "";
  if (!r || !r.ok) { fail((r && r.error) || "Could not sign in."); return; }
  await refresh(true);
});
$("logout").addEventListener("click", async () => { await send({ type: "logout" }); await refresh(true); });
chrome.storage.local.onChanged.addListener((c) => {
  const keys = (c.sessionChanged && c.sessionChanged.newValue && c.sessionChanged.newValue.keys) || [];
  if (keys.includes("failed")) showFailed();
  if (keys.some((k) => k.startsWith("j:"))) refresh();
});
chrome.storage.local.onChanged.addListener((c) => { if (c.token || c.count) refresh(); if (c.update && !$("update").contains(document.activeElement)) showUpdate(); });
$("close").hidden = !inPage;
$("close").addEventListener("click", async () => {
  await send({ type: "to-page", what: "close-panel" });
});
if (!inPage) {
  document.body.classList.add("small");
  $("allow").onclick = async () => { $("access").hidden = await chrome.permissions.request(SITES); refresh(true); };
  chrome.permissions.contains(SITES).then((ok) => { $("access").hidden = ok; });
}
else send({ type: "failed-told" });                       // the list is on screen now: no message for these jobs
showUpdate();
refresh(true);
