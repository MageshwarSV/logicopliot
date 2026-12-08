// Cargora for Live IMPEX - content script (every frame of the Live IMPEX site only).
// Keeps this frame's latest job-form values ready (Live IMPEX reloads its frames right after Save),
// and on a click on the ERP's own Save button tells the background at once. Never clicks Save. Changes
// the page only for a small "Cargora" badge, and - when the operator clicks "Fill empty boxes" - the
// container tracking values (IGM no. / date / line, inward date) typed into boxes that are empty.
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

  let timer = null;
  const push = () => {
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

    // Container Tracking (T6): values found for the open job. Filled only when the operator clicks,
    // only into empty boxes; Save stays the operator's.
    const FIELD = { igm_no: "IGM no.", igm_date: "IGM date", line_no: "Line no.", inward_date: "Inward date" };
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg.type !== "fill-offer" || !msg.items || !msg.items.length) return;
      document.getElementById("cargora-fill")?.remove();
      const box = document.createElement("div");
      box.id = "cargora-fill";
      Object.assign(box.style, { position: "fixed", right: "10px", bottom: "40px", zIndex: 2147483647, width: "280px",
        background: "#fff", color: "#0f172a", font: "13px/1.4 system-ui, sans-serif", border: "1px solid #e2e8f0",
        borderRadius: "12px", boxShadow: "0 10px 25px rgba(0,0,0,.15)", padding: "12px" });
      const title = document.createElement("div");
      title.textContent = `Cargora found for ${msg.jobNo}`;
      Object.assign(title.style, { fontWeight: "600", marginBottom: "6px" });
      box.appendChild(title);
      for (const it of msg.items) {
        const row = document.createElement("div");
        row.textContent = `${FIELD[it.field] || it.field}: ${it.value}${(it.ids || []).length ? "" : "  (box not known)"}`;
        box.appendChild(row);
      }
      const note = document.createElement("div");
      Object.assign(note.style, { color: "#64748b", fontSize: "12px", margin: "6px 0 8px" });
      note.textContent = "Fills empty boxes only. You press Save.";
      box.appendChild(note);
      const btn = (text, primary) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = text;
        Object.assign(b.style, { marginRight: "6px", padding: "6px 10px", borderRadius: "8px", cursor: "pointer", font: "600 12px system-ui, sans-serif",
          border: primary ? "0" : "1px solid #e2e8f0", background: primary ? "#2563eb" : "#fff", color: primary ? "#fff" : "#334155" });
        box.appendChild(b);
        return b;
      };
      const fill = btn("Fill empty boxes", true);
      const later = btn("Not now", false);
      later.onclick = () => box.remove();
      fill.onclick = async () => {
        fill.disabled = true;
        const r = await chrome.runtime.sendMessage({ type: "fill" }).catch(() => null);
        note.textContent = !r || !r.ok ? ((r && r.error) || "Could not fill.")
          : [r.filled && `${r.filled} filled - press Save`, r.same && `${r.same} already in the ERP`,
             r.different && `${r.different} different in the ERP (not changed)`, r.missing && `${r.missing} box not on this screen`]
            .filter(Boolean).join(" · ");
        fill.remove();
        later.textContent = "Close";
      };
      document.documentElement.appendChild(box);
    });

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
    const showLauncher = () => {
      if (!openJob || document.getElementById("cargora-approval")) { launcher.style.display = "none"; return; }
      launcher.textContent = sentJobs.has(openJob) ? `✓ Checklist sent · ${openJob}` : `✉ Checklist for approval · ${openJob}`;
      launcher.style.background = sentJobs.has(openJob) ? C.green : C.blue;
      launcher.style.display = "block";
    };
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg.type !== "job-open" || !msg.jobNo) return;
      if (msg.jobNo !== openJob) { openJob = msg.jobNo; document.getElementById("cargora-approval")?.remove(); }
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
