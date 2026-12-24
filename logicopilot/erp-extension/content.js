// Cargora AI - content script (every frame of the Live IMPEX site only).
// Keeps this frame's latest job-form values ready (Live IMPEX reloads its frames right after Save),
// and on a click on the ERP's own Save button tells the background at once. Never clicks Save and
// never types into the ERP: it only adds a small badge, the "Job Buddy" button with its panel on the right,
// and the "Checklist for approval" button with its box.
(async () => {
  const cfg = await chrome.runtime.sendMessage({ type: "config" }).catch(() => null);
  if (!cfg || !cfg.enabled) return;
  const MAX_FIELDS = cfg.max_fields || 2000;
  const MAX_VALUE = cfg.max_value || 500;
  const saveIds = new Set(cfg.save_ids || []);
  const SKIP = new Set(["password", "file", "button", "submit", "image", "reset"]);

  const frameName = () => {
    try {
      if (window.top === window) return "top";
      return window.frameElement && window.frameElement.id ? `#${window.frameElement.id}` : location.pathname;
    } catch (e) { return location.pathname; }
  };

  // same rules as lib/core.js collectFrame (kept in step; tested there)
  const collect = () => {
    const fields = {};
    let n = 0;
    for (const el of document.querySelectorAll("input, select, textarea")) {
      if (n >= MAX_FIELDS) break;
      const type = (el.type || "").toLowerCase();
      if (SKIP.has(type)) continue;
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
      fields[key] = String(value).slice(0, MAX_VALUE);
      n += 1;
    }
    return fields;
  };

  // The job list (ImpDocList.aspx) has a search box with the same id as a job's number: not an open job.
  const isList = /List\.aspx$/i.test(location.pathname);
  let timer = null;
  const push = () => {
    if (isList) return;
    clearTimeout(timer);
    timer = setTimeout(() => {
      chrome.runtime.sendMessage({ type: "frame", frame: frameName(), fields: collect() }).catch(() => {});
    }, 800);
  };
  if (document.querySelector("input, select, textarea")) push();             // the form as it opened
  document.addEventListener("input", push, true);
  document.addEventListener("change", push, true);

  const isSave = (el) => {
    for (let i = 0, cur = el; cur && i < 6; i += 1, cur = cur.parentElement) if (cur.id && saveIds.has(cur.id)) return true;
    return false;
  };
  document.addEventListener("click", (e) => {
    if (!isSave(e.target)) return;
    // Capture phase, before the ERP posts the form: this frame's values go with the message itself.
    chrome.runtime.sendMessage({ type: "save", page: location.pathname, frame: frameName(), fields: collect() }).catch(() => {});
  }, true);

  if (window.top === window) {
    const badge = document.createElement("div");
    badge.textContent = "● Cargora learning";
    badge.title = "Cargora reads the job form when you press Save - nothing else.";
    Object.assign(badge.style, { position: "fixed", right: "10px", bottom: "10px", zIndex: 2147483647, pointerEvents: "none",
      background: "#3730a3", color: "#fff", font: "600 11px/1 system-ui, sans-serif", padding: "6px 9px", borderRadius: "999px",
      opacity: "0.85", boxShadow: "0 2px 6px rgba(0,0,0,.2)" });
    document.documentElement.appendChild(badge);

    // Checklist for approval (X2): the job open in the ERP -> a "Checklist for approval" button. The panel
    // shows the client, To (the saved contact, or typed - then remembered for this client), CC and the
    // subject; the operator drops in the checklist PDF Live IMPEX printed and presses Send. Cargora sends it
    // from the company's mailbox and marks the job "Checklist sent".
    const C = { blue: "#0a5bf5", ink: "#0b1b3f", sub: "#5b6b85", line: "#e3e9f3", green: "#16a34a", red: "#dc2626" };
    const css = (el, st) => Object.assign(el.style, st);
    const sentJobs = new Set();
    let openJob = "";
    const launcher = document.createElement("button");
    launcher.type = "button";
    launcher.id = "cargora-approval-btn";
    css(launcher, { position: "fixed", right: "10px", bottom: "40px", zIndex: 2147483646, display: "none", cursor: "pointer",
      background: C.blue, color: "#fff", border: "0", borderRadius: "999px", padding: "8px 14px",
      font: "700 12px/1 system-ui, sans-serif", boxShadow: "0 4px 12px rgba(10,91,245,.35)" });
    document.documentElement.appendChild(launcher);
    const buddy = document.createElement("button");
    buddy.type = "button";
    buddy.id = "cargora-buddy-btn";
    buddy.textContent = "Job Buddy";
    buddy.title = "Open Cargora AI Job Buddy for this job";
    css(buddy, { position: "fixed", right: "10px", bottom: "78px", zIndex: 2147483646, display: "none", cursor: "pointer",
      background: "#09153a", color: "#fff", border: "0", borderRadius: "999px", padding: "8px 14px",
      font: "700 12px/1 system-ui, sans-serif", boxShadow: "0 4px 12px rgba(9,21,58,.3)" });
    document.documentElement.appendChild(buddy);

    // The panel: the extension's own page in a frame, docked on the right. Not Chrome's side panel, which
    // does not exist in a pop-up window - and Live IMPEX always runs in one. Open or closed is remembered.
    const PANEL = 360;
    let panel = null;
    const keepRoom = (on) => {                      // the ERP page makes room instead of being covered
      document.body.style.marginRight = on ? `${PANEL}px` : "";
      window.dispatchEvent(new Event("resize"));
    };
    const openPanel = () => {
      if (panel) return;
      panel = document.createElement("iframe");
      panel.id = "cargora-buddy";
      panel.title = "Cargora AI Job Buddy";
      panel.src = chrome.runtime.getURL("sidepanel.html");
      css(panel, { position: "fixed", top: "0", right: "0", width: `${PANEL}px`, height: "100vh", border: "0",
        borderLeft: "1px solid #e2e8f0", zIndex: 2147483645, background: "#f8fafc", boxShadow: "-4px 0 16px rgba(9,21,58,.12)" });
      document.documentElement.appendChild(panel);
      keepRoom(true);
      dock();
    };
    const closePanel = () => { panel?.remove(); panel = null; keepRoom(false); dock(); };
    const dock = () => { for (const b of [badge, launcher, buddy]) b.style.right = panel ? `${PANEL + 10}px` : "10px"; showLauncher(); };
    buddy.onclick = () => { openPanel(); chrome.storage.local.set({ panelOpen: true }).catch(() => {}); };
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg.type === "close-panel") { closePanel(); chrome.storage.local.set({ panelOpen: false }).catch(() => {}); }
    });
    const showLauncher = () => {
      buddy.style.display = openJob && !panel ? "block" : "none";
      if (!openJob || document.getElementById("cargora-approval")) { launcher.style.display = "none"; return; }
      launcher.textContent = sentJobs.has(openJob) ? `✓ Checklist sent · ${openJob}` : `✉ Checklist for approval · ${openJob}`;
      launcher.style.background = sentJobs.has(openJob) ? C.green : C.blue;
      launcher.style.display = "block";
    };
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg.type === "open-approval") { if (openJob && !document.getElementById("cargora-approval")) launcher.click(); return; }
      if (msg.type !== "job-open" || !msg.jobNo) return;
      if (msg.jobNo !== openJob) { openJob = msg.jobNo; document.getElementById("cargora-approval")?.remove(); }
      // Left open last time: open it again, but only in a window with a job in it - Live IMPEX opens each job
      // in a window of its own, and the job list needs no panel.
      chrome.storage.local.get("panelOpen").then((x) => { if (x.panelOpen) openPanel(); }).catch(() => {});
      showLauncher();
    });

    const el = (tag, text, st) => { const e = document.createElement(tag); if (text) e.textContent = text; if (st) css(e, st); return e; };
    const label = (t) => el("div", t, { fontSize: "11px", fontWeight: "700", color: C.sub, margin: "8px 0 3px", textTransform: "uppercase" });
    const input = (v, ph) => { const i = el("input"); i.value = v || ""; i.placeholder = ph || "";
      css(i, { width: "100%", boxSizing: "border-box", border: `1px solid ${C.line}`, borderRadius: "8px", padding: "7px 9px", font: "13px system-ui, sans-serif", color: C.ink });
      return i; };
    const readPdf = (file) => new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(file); });

    launcher.onclick = async () => {
      const jobNo = openJob;
      launcher.style.display = "none";
      const box = el("div", "", { position: "fixed", right: "10px", bottom: "40px", zIndex: 2147483647, width: "340px",
        background: "#fff", color: C.ink, font: "13px/1.4 system-ui, sans-serif", border: `1px solid ${C.line}`,
        borderRadius: "14px", boxShadow: "0 12px 30px rgba(11,27,63,.2)", padding: "14px" });
      box.id = "cargora-approval";
      if (panel) box.style.right = `${PANEL + 10}px`;
      const head = el("div", "", { display: "flex", justifyContent: "space-between", alignItems: "center" });
      head.appendChild(el("div", "Checklist for approval", { fontWeight: "800", fontSize: "14px" }));
      const close = el("button", "✕", { border: "0", background: "transparent", cursor: "pointer", fontSize: "14px", color: C.sub });
      close.onclick = () => { box.remove(); showLauncher(); };
      head.appendChild(close);
      box.appendChild(head);
      const body = el("div", "Loading…", { color: C.sub, marginTop: "6px" });
      box.appendChild(body);
      document.documentElement.appendChild(box);

      const pv = await chrome.runtime.sendMessage({ type: "approval-preview", jobNo }).catch((e) => ({ ok: false, error: String(e) }));
      body.textContent = "";
      if (!pv || pv.ok === false || !pv.facts) { body.textContent = (pv && pv.error) || "Could not reach Cargora."; return; }
      const f = pv.facts;
      body.appendChild(el("div", jobNo, { fontWeight: "800", color: C.ink }));
      body.appendChild(el("div", [f.client || "Client not known", f.shipment_type, f.invoice_no && `Inv ${f.invoice_no}`].filter(Boolean).join(" · "), { color: C.sub }));
      if (!pv.ready) { body.appendChild(el("div", "Checklist mails are switched off - ask your Tenant Admin (Checklist Approval > Mail settings).", { color: C.red, marginTop: "8px" })); return; }
      body.appendChild(label(pv.needs_contact ? "To - no contact saved, type it (remembered for this client)" : "To"));
      const to = input(pv.to.join(", "), "client@company.com");
      body.appendChild(to);
      body.appendChild(label("CC"));
      const cc = input(pv.cc.join(", "), "");
      body.appendChild(cc);
      body.appendChild(el("div", `Subject: ${pv.subject}`, { color: C.sub, fontSize: "12px", marginTop: "6px" }));
      body.appendChild(label("Checklist PDF"));
      const drop = el("label", "Drop the checklist PDF here, or click to choose", { display: "block", border: `2px dashed ${C.line}`,
        borderRadius: "10px", padding: "14px", textAlign: "center", color: C.sub, cursor: "pointer" });
      const file = el("input");
      file.type = "file"; file.accept = "application/pdf"; file.style.display = "none";
      drop.appendChild(file);
      body.appendChild(drop);
      let pdf = null;
      const take = (fl) => {
        if (!fl) return;
        if (fl.type !== "application/pdf" && !/\.pdf$/i.test(fl.name)) { drop.textContent = "That is not a PDF - choose the checklist PDF"; drop.appendChild(file); return; }
        pdf = fl; drop.textContent = `📄 ${fl.name}`; drop.style.borderColor = C.blue; drop.style.color = C.ink; drop.appendChild(file); send.disabled = false;
      };
      file.onchange = () => take(file.files && file.files[0]);
      drop.ondragover = (e) => { e.preventDefault(); drop.style.borderColor = C.blue; };
      drop.ondrop = (e) => { e.preventDefault(); take(e.dataTransfer.files && e.dataTransfer.files[0]); };
      const note = el("div", "", { fontSize: "12px", marginTop: "8px" });
      const send = el("button", "Send for approval", { marginTop: "10px", width: "100%", padding: "9px", border: "0", borderRadius: "10px",
        background: C.blue, color: "#fff", font: "800 13px system-ui, sans-serif", cursor: "pointer" });
      send.disabled = true;
      body.appendChild(send);
      body.appendChild(note);
      send.onclick = async () => {
        if (!pdf || !to.value.trim()) { note.textContent = "Attach the PDF and give a To address."; note.style.color = C.red; return; }
        send.disabled = true; send.textContent = "Sending…"; note.textContent = "";
        const changed = to.value.trim() !== pv.to.join(", ") || cc.value.trim() !== pv.cc.join(", ");
        const r = await chrome.runtime.sendMessage({ type: "approval-send", jobNo, to: changed ? to.value : "", cc: changed ? cc.value : "",
          remember: pv.needs_contact, filename: pdf.name, pdf: await readPdf(pdf) }).catch((e) => ({ ok: false, error: String(e) }));
        if (!r || r.ok === false || !r.id) {
          note.textContent = (r && r.error) || "Could not send."; note.style.color = C.red;
          send.disabled = false; send.textContent = "Send for approval";
          return;
        }
        sentJobs.add(jobNo);
        body.textContent = "";
        body.appendChild(el("div", "✓ Sent for approval", { color: C.green, fontWeight: "800", fontSize: "15px", marginTop: "6px" }));
        body.appendChild(el("div", `To ${r.to.join(", ")}${r.cc.length ? ` · CC ${r.cc.join(", ")}` : ""}`, { color: C.sub, marginTop: "4px" }));
        body.appendChild(el("div", "Marked \"Checklist sent\" - it moves to Sent today on the phone.", { color: C.sub, fontSize: "12px", marginTop: "4px" }));
        setTimeout(() => { box.remove(); showLauncher(); }, 6000);
      };
    };
  }
})();
