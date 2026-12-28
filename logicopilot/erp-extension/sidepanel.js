// Cargora AI Job Buddy - the panel inside the Live IMPEX page (content.js puts it there). Shows the job
// open on that page and follows it when another job is opened. The same page opens small from Chrome's
// toolbar, only to sign in. Read only: it changes nothing in Cargora or the ERP (a job that did not go in is
// corrected in Cargora's own small window, which it opens).
import { opensInTab, when } from "./lib/core.js";

const $ = (id) => document.getElementById(id);
const send = async (msg) => {
  try { return await chrome.runtime.sendMessage(msg); } catch (e) { return { ok: false, error: String(e.message || e) }; }
};
const inPage = window.top !== window;
// Sending the checklist to the client from the ERP is switched off for now (Senthil, 25 Dec 2026): people
// still mail it themselves. true brings the button and its box back.
const CHECKLIST_MAIL = false;
let tabId = null, jobNo = "", site = "", turn = 0;

// Every value is put in as text, never as HTML: names and file names come from customers' documents.
function el(tag, cls, ...kids) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  for (const k of kids) if (k !== null && k !== undefined && k !== "") e.append(k);
  return e;
}
const fail = (text) => { $("error").textContent = text || ""; $("error").hidden = !text; };
// Stacky, the Cargora AI character, shows where the job stands. It moves only when that changes.
const stacky = (mood, text) => { $("stacky").dataset.mood = mood; $("says").textContent = text; $("open").hidden = true; };
const empty = (title, text) => $("job").replaceChildren(el("div", "card empty", el("b", "", title), el("span", "muted", text)));

async function openFile(f, no, btn) {
  btn.disabled = true;
  fail("");
  const r = await send({ type: "job-file", jobNo: no, key: f.key });
  btn.disabled = false;
  if (!r || !r.ok) { fail(`${f.name}: ${(r && r.error) || "could not open."}`); return; }
  const bytes = Uint8Array.from(atob(r.data), (c) => c.charCodeAt(0));
  const inTab = opensInTab(r.type);
  const url = URL.createObjectURL(new Blob([bytes], { type: inTab ? r.type : "application/octet-stream" }));
  if (inTab) { await chrome.tabs.create({ url }); return; }     // the tab needs the link for as long as it is open
  const a = document.createElement("a");
  a.href = url; a.download = f.name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

const checkRow = (x) => el("li", "", el("b", "", x.where ? `${x.label} (${x.where})` : x.label),
  el("span", "value", x.value), el("span", "why", x.why));

function filesCard(j) {
  const card = el("section", "card", el("h2", "", "Documents", el("span", "count", String(j.files.length))));
  if (!j.files.length) card.append(el("p", "muted", "No files on this job."));
  for (const [group, title] of [["documents", ""], ["erp", "From the ERP"], ["mail", "As they came in the mail"]]) {
    const files = j.files.filter((f) => f.group === group);
    if (!files.length) continue;
    const list = el("ul");
    for (const f of files) {
      const b = el("button", "file", el("b", "", f.title || f.name), f.title && f.title !== f.name ? el("span", "why", f.name) : null);
      b.type = "button";
      b.onclick = () => openFile(f, j.erp_job_no, b);
      list.append(el("li", "", b));
    }
    if (group === "mail") card.append(el("details", "", el("summary", "muted", `${title} (${files.length})`), list));
    else card.append(title ? el("h3", "", title) : "", list);
  }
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
    empty(j.erp_job_no, j.reason === "no_access" ? "This job is not in your Cargora job list."
      : "This job is not linked to Cargora. It may have been made by hand in the ERP.");
    if (CHECKLIST_MAIL) $("job").append(approvalButton());
    return;
  }
  const facts = el("dl");
  for (const [k, v] of [[billName(j), j.bl_no],
    [j.invoices.length > 1 ? `Invoices (${j.invoices.length})` : "Invoice", j.invoices.join(", ")],
    ["Customer", j.customer], ["Shipment Type", j.shipment_type], ["Branch", j.branch], ["Received", when(j.received_at)], ["Into the ERP", when(j.in_erp_at)],
    ["Checklist sent", when(j.checklist_sent_at)]]) if (v) facts.append(el("dt", "", k), el("dd", "", v));
  const n = j.to_check.length;
  if (n) stacky("check", `Please check ${n} ${n === 1 ? "value" : "values"} on this job.`);
  else stacky("done", "Nothing is waiting for a check.");
  const head = el("section", "card", el("div", "no", j.erp_job_no),
    el("span", `pill ${n ? "amber" : "green"}`, n ? `${n} to check` : "Nothing to check"), facts);

  const work = el("section", "card", el("h2", "", "To check", n ? el("span", "count amber", String(n)) : null));
  if (n) {
    const list = el("ul");
    j.to_check.forEach((x) => list.append(checkRow(x)));
    work.append(el("p", "muted", "Cargora chose these values itself. Compare them with the documents."), list);
  } else work.append(el("p", "muted", "No value is waiting for a check."));
  if (j.filled.length) {
    const list = el("ul");
    j.filled.forEach((x) => list.append(checkRow(x)));
    work.append(el("details", "", el("summary", "muted", `Also worked out by Cargora (${j.filled.length})`), list));
  }

  $("open").hidden = false;
  $("open").onclick = async () => {                 // a one-time link, so Cargora does not ask for the login again
    $("open").disabled = true;
    const link = await chrome.runtime.sendMessage({ type: "open-link", jobNo: j.erp_job_no }).catch(() => null);
    const path = link && String(link.path || "").startsWith("/api/v1/auth/open-job?") ? link.path : `/jobs/${encodeURIComponent(j.job_id)}`;
    await chrome.tabs.create({ url: site + path });
    $("open").disabled = false;
  };
  $("job").replaceChildren(head, work, filesCard(j), ...(CHECKLIST_MAIL ? [approvalButton()] : []));
}

function approvalButton() {
  const b = el("button", "primary", "Send checklist to client");
  b.onclick = async () => {
    fail("");
    await chrome.tabs.sendMessage(tabId, { type: "open-approval" }, { frameId: 0 })
      .catch(() => fail("Reload the Live IMPEX page, then try again."));
  };
  return b;
}

// Jobs that did not go into the ERP: they have no page in Live IMPEX, so they are listed here on every page.
// A click opens the small window to correct the value and send the job again. Folded while a job is open.
let foldedByHand = null;
async function showFailed() {
  const { failed } = await chrome.storage.session.get("failed");
  const jobs = (failed && failed.jobs) || [];
  const signedIn = !$("logout").hidden;
  $("failed").hidden = !inPage || !signedIn || !jobs.length;
  if ($("failed").hidden) return;
  const list = el("ul");
  for (const j of jobs) {
    const b = el("button", "file", el("b", "", j.reference), el("span", "value", j.customer),
      el("span", "why", [j.shipment_type, j.branch, j.invoice_no && `Inv ${j.invoice_no}`, when(j.failed_at)].filter(Boolean).join(" · ")),
      el("span", "value", j.why));
    b.type = "button";
    b.onclick = async () => {
      b.disabled = true;
      fail("");
      const r = await send({ type: "open-fix", jobId: j.job_id });
      b.disabled = false;
      if (!r || !r.ok) fail(`${j.reference}: ${(r && r.error) || "could not open."}`);
    };
    list.append(el("li", "", b));
  }
  const box = el("details", "", el("summary", "", "Not in the ERP ", el("span", "count red", String(failed.count))),
    el("p", "muted", "Open a job, correct it and submit it again."), list);
  box.open = foldedByHand === null ? !jobNo : !foldedByHand;
  box.querySelector("summary").onclick = () => { foldedByHand = box.open; };
  if (failed.count > jobs.length) box.append(el("p", "muted", `The newest ${jobs.length} are shown.`));
  $("failed").replaceChildren(box);
}

// Which job is in front: the active tab of this window, and the job number its page reported.
async function refresh(force) { await look(force); await showFailed(); }
async function look(force) {
  const mine = ++turn;                                   // a slower, older answer never replaces a newer one
  const s = await send({ type: "status" });
  if (mine !== turn) return;
  const signedIn = !!(s && s.user && s.cfg && s.cfg.signedIn);
  $("signin").hidden = signedIn;
  $("logout").hidden = !signedIn;
  $("who").textContent = signedIn ? `${s.user}${s.server === "sit" ? " · SIT (testing)" : ""}` : "";
  $("foot").textContent = signedIn ? `Saves learned today: ${s.today}${s.waiting ? ` · waiting to send: ${s.waiting}` : ""} · Version ${s.version}` : "";
  site = (s && s.site) || "";
  if (!signedIn) { stacky("hi", "Hello! Sign in and I will help with your jobs."); jobNo = ""; $("job").replaceChildren(); return; }
  if (!s.cfg.enabled) { stacky("think", "I am not ready yet."); jobNo = ""; empty("Not ready", s.cfg.error || "Cargora AI is not switched on for your company."); return; }

  if (!inPage) { stacky("hi", "Hello!"); empty("Signed in", "Reload the Live IMPEX page once, open a job there and press Cargora AI Job Buddy."); return; }
  const tab = await chrome.tabs.getCurrent();
  const id = tab ? tab.id : null;
  const key = `j:${id}`;
  const no = (await chrome.storage.session.get(key))[key] || "";
  if (mine !== turn) return;
  if (!force && id === tabId && no && no === jobNo) return;
  tabId = id;
  jobNo = no;
  fail("");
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
chrome.storage.session.onChanged.addListener((c) => { if (c.failed) showFailed(); if (Object.keys(c).some((k) => k.startsWith("j:"))) refresh(); });
chrome.storage.local.onChanged.addListener((c) => { if (c.token || c.count) refresh(); });
$("close").hidden = !inPage;
$("close").addEventListener("click", async () => {
  const tab = await chrome.tabs.getCurrent();
  if (tab) chrome.tabs.sendMessage(tab.id, { type: "close-panel" }, { frameId: 0 }).catch(() => {});
});
if (!inPage) document.body.classList.add("small");
else send({ type: "failed-told" });                       // the list is on screen now: no message for these jobs
refresh(true);
