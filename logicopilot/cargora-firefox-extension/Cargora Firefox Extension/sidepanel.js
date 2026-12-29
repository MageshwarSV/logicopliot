// Cargora AI Job Buddy - the panel inside the Live IMPEX page (content.js puts it there). Shows the job
// open on that page and follows it when another job is opened. The same page opens small from Chrome's
// toolbar, only to sign in (this is the Firefox copy). It changes one thing only: the values a
// person corrects on a job that did not go into the ERP, sent with Submit to ERP.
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

const checkRow = (x) => el("li", "", el("span", "why", x.where ? `${x.label} · ${x.where}` : x.label),
  el("span", "value", x.value || "Check it in the ERP"), el("span", "why", x.why));

// How many of each document came, so a missing bill is seen at once. A kind with one file opens it; with
// more, its files are listed below it.
function filesCard(j) {
  const mail = j.files.filter((f) => f.group === "mail");
  const card = el("section", "card", el("h2", "", "Documents",
    mail.length ? el("span", "side", `${mail.length} ${mail.length === 1 ? "file" : "files"} in the mail`) : null));
  const fileRow = (f) => {
    const b = el("button", "file", f.name);
    b.type = "button";
    b.onclick = () => openFile(f, j.erp_job_no, b);
    return el("li", "", b);
  };
  const kinds = documentCounts(j.files, j.missing), list = el("ul", "kinds");
  for (const k of kinds) {
    const row = [el("b", "", k.name), el("span", k.files.length ? "count" : "count miss", k.files.length ? String(k.files.length) : "0 · missing")];
    if (!k.files.length) { list.append(el("li", "", el("div", "kind none", ...row))); continue; }
    const b = el("button", "kind", ...row), more = el("ul", "", ...k.files.map(fileRow));
    b.type = "button";
    more.hidden = true;
    if (k.files.length > 1) b.setAttribute("aria-expanded", "false");
    b.onclick = () => {
      if (k.files.length === 1) { openFile(k.files[0], j.erp_job_no, b); return; }
      more.hidden = !more.hidden;
      b.setAttribute("aria-expanded", String(!more.hidden));
    };
    list.append(el("li", "", b, more));
  }
  card.append(kinds.length ? list : el("p", "muted", "No files on this job."));
  if (mail.length) card.append(el("details", "", el("summary", "muted", "As they came in the mail"), el("ul", "", ...mail.map(fileRow))));
  return card;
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
  const { rows, rest } = assumed(j);
  const fix = el("button", "primary", "Quick Fix in Cargora ↗");
  fix.onclick = async () => {                       // the job in a window of its own, on its documents
    fix.disabled = true;
    fail("");
    const r = await send({ type: "open-fix", jobId: j.job_id, jobNo: j.erp_job_no, screen: room() });
    fix.disabled = false;
    if (!r || !r.ok) fail((r && r.error) || "Could not open this job.");
  };
  const head = el("section", "jobhead", el("div", "no", j.erp_job_no), el("div", "muted", j.customer),
    el("div", "muted", [j.shipment_type, j.branch, j.bl_no && `${billName(j)} ${j.bl_no}`].filter(Boolean).join(" · ")),
    fix, el("p", "muted", "Document missing or value wrong? Fix it there."));

  const ai = rows.length
    ? el("section", "ai", el("div", "aihead", el("h2", "", "AI assumed these", el("span", "count", String(rows.length))),
      el("p", "", "Please double check with the documents")), el("ul", "", ...rows.map(checkRow)))
    : el("section", "card allok", el("b", "", "AI assumed nothing on this job"), el("span", "", "No value is waiting for a check."));

  const facts = el("dl");
  for (const [k, v] of [[j.invoices.length > 1 ? `Invoices (${j.invoices.length})` : "Invoice", j.invoices.join(", ")],
    ["Received", when(j.received_at)], ["Into the ERP", when(j.in_erp_at)], ["Checklist sent", when(j.checklist_sent_at)]]) {
    if (v) facts.append(el("dt", "", k), el("dd", "", v));
  }
  const more = el("details", "card", el("summary", "", "Job details"), facts,
    rest.length ? el("h3", "", "Also worked out by Cargora") : null, rest.length ? el("ul", "", ...rest.map(checkRow)) : null);
  $("job").replaceChildren(head, filesCard(j), ai, more, ...(CHECKLIST_MAIL ? [approvalButton()] : []));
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
// values the ERP refused and sends the job again; what cannot be asked here opens in the job's own window.
// While a job is open the list is folded; with none open it is all the panel shows.
function openFull(j, text, cls) {
  const b = el("button", cls, text);
  b.type = "button";
  b.setAttribute("aria-label", `${text}: ${j.reference}`);
  b.onclick = async () => {
    b.disabled = true;
    fail("");
    const r = await send({ type: "open-fix", jobId: j.job_id, screen: room() });
    b.disabled = false;
    if (!r || !r.ok) fail(`${j.reference}: ${(r && r.error) || "could not open."}`);
  };
  return b;
}
function failedCard(j) {
  const errors = j.errors || [j.why], n = j.error_count || errors.length;
  const pill = el("span", `pill ${j.check_erp ? "amber" : "red"}`, j.check_erp ? "Check ERP first" : `${n} ${n === 1 ? "error" : "errors"}`);
  const body = el("div", "fbody",
    el("ul", j.check_erp ? "errs amber" : "errs", ...errors.map((x) => el("li", "", x)),
      n > errors.length ? el("li", "more", `${n - errors.length} more in the job`) : null),
    openFull(j, j.check_erp ? "Open job" : "Open full job", "primary"));
  const card = el("li", "card fjob",
    el("div", "ftop", el("b", "", j.customer || j.reference), pill),
    el("span", "why", [j.customer && j.reference, j.invoice_no && `Inv ${j.invoice_no}`].filter(Boolean).join(" · ")),
    el("span", "why", [j.shipment_type, j.branch, when(j.failed_at)].filter(Boolean).join(" · ")), body);
  if (!j.check_erp) onSight(card, async () => {
    const r = await send({ type: "fix-view", jobId: j.job_id });
    const f = r && r.ok && r.fix;
    if (f && f.can_fix) body.replaceChildren(fixForm(j, f, card, pill, body));
    else if (f && f.reason) body.insertBefore(el("p", "muted", f.reason), body.lastChild);
  });
  return card;
}
// Asked for when the card is seen, not for the whole list at once.
const sights = new Map();
const watcher = new IntersectionObserver((seen) => {
  for (const x of seen) if (x.isIntersecting && sights.has(x.target)) { const go = sights.get(x.target); sights.delete(x.target); watcher.unobserve(x.target); go(); }
});
const onSight = (card, go) => { sights.set(card, go); watcher.observe(card); };

function pageIcon() {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "M14 3v5h5M7 3h7l5 5v13H7zM10 13h6M10 17h6");
  svg.append(path);
  return svg;
}
function fixField(j, x) {
  const id = `v-${x.id}`, many = x.options.length > 30 || (x.options.length > 0 && !x.only_options);
  let input;
  if (x.options.length && !many) {
    input = el("select", "", ...[{ value: "", label: "Choose" }, ...x.options].map((o) => new Option(o.label, o.value)));
    input.value = x.options.some((o) => o.value === x.value) ? x.value : "";
  } else {
    input = el("input");
    input.type = x.type === "date" ? "date" : "text";
    input.autocomplete = "off";
    input.value = x.value;
  }
  input.id = id;
  input.dataset.id = x.id;
  input.setAttribute("aria-describedby", `${id}-e`);
  const label = el("label", "", x.label);
  label.htmlFor = id;
  let paper = null;
  if (x.source) {
    paper = el("button", "paper", pageIcon(), x.source.title);
    paper.type = "button";
    paper.title = `Open this page of the ${x.source.title}`;
    paper.onclick = async () => {
      const s = x.source;
      const r = await send({ type: "open-page", screen: room(), page: { job: j.job_id, doc: s.document_id, page: s.page, pages: s.pages,
        title: s.title, name: j.reference, ...(s.box ? { box: s.box.join(",") } : {}) } });
      if (!r || !r.ok) fail((r && r.error) || "Could not open this page.");
    };
  } else if (x.missing_document) paper = el("span", "lost", `${x.missing_document} missing`);
  const box = el("div", "ask", el("div", "asktop", label, paper), x.where ? el("span", "why", x.where) : null, input);
  if (many) {
    const list = el("datalist", "", ...x.options.map((o) => new Option(o.label, o.value)));
    list.id = `${id}-l`;
    input.setAttribute("list", list.id);
    box.append(list);
  }
  const need = el("p", "need", [x.needs, x.example && `Example: ${x.example}`].filter(Boolean).join(" "));
  need.id = `${id}-e`;
  box.append(need);
  if (x.suggest && x.suggest !== x.value) {
    const use = el("button", "link", "Use this");
    use.type = "button";
    use.onclick = () => { input.value = x.suggest; };
    box.append(el("p", "tip", "AI suggests ", el("b", "", x.suggest), " ", use));
  }
  return box;
}
function fixForm(j, f, card, pill, body) {
  const wrong = el("p", "error"), go = el("button", "primary", "Submit to ERP");
  wrong.hidden = true;
  wrong.setAttribute("role", "alert");
  const form = el("form", "fix", ...f.fields.map((x) => fixField(j, x)), wrong, go, openFull(j, "Open full job", "link"));
  form.noValidate = true;
  const say = (text) => { wrong.textContent = text; wrong.hidden = !text; };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const inputs = [...form.querySelectorAll("[data-id]")];
    const empty = inputs.find((i) => !i.value.trim());
    if (empty) { say(`Enter ${f.fields.find((x) => x.id === empty.dataset.id).label}.`); empty.focus(); return; }
    say("");
    go.disabled = true;
    go.textContent = "Sending…";
    following.set(j.job_id, card);
    const r = await send({ type: "fix-submit", jobId: j.job_id, values: inputs.map((i) => ({ id: i.dataset.id, value: i.value })) });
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
