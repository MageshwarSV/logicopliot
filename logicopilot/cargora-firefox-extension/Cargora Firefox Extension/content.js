// Cargora AI - content script (every frame of the Live IMPEX site only).
// Keeps this frame's latest job-form values ready (Live IMPEX reloads its frames right after Save),
// and on a click on the ERP's own Save button tells the background at once. Never clicks Save and
// never types into the ERP: it only adds the "Job Buddy" button with its panel on the right, a
// message when a job did not go into the ERP,
// and the box to send the checklist to the client (opened from the panel).
(async () => {
  // The ERP's login page: nothing of Job Buddy there. What failed is told on the first page after the login.
  if (/\/(login|logon|signin)(\.aspx)?\/?$/i.test(location.pathname) || (location.pathname === "/" && document.querySelector("input[type=password]"))) return;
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

  // Someone is typing in this frame: Stacky stands still meanwhile.
  let typed = 0;
  document.addEventListener("keydown", () => {
    if (Date.now() - typed < 1000) return;
    typed = Date.now();
    try { window.top.document.dispatchEvent(new Event("cargora-typing")); } catch { /* a frame from another site */ }
  }, true);

  if (window.top === window) {
    // Checklist for approval (X2): opened by "Send checklist to client" in the panel. The box
    // shows the client, To (the saved contact, or typed - then remembered for this client), CC and the
    // subject; the operator drops in the checklist PDF Live IMPEX printed and presses Send. Cargora sends it
    // from the company's mailbox and marks the job "Checklist sent".
    const C = { blue: "#0a5bf5", ink: "#0b1b3f", sub: "#5b6b85", line: "#e3e9f3", green: "#16a34a", red: "#dc2626" };
    const css = (el, st) => Object.assign(el.style, st);
    let openJob = "", shownFor = "", jobElsewhere = false;
    const buddy = document.createElement("button");
    buddy.type = "button";
    buddy.id = "cargora-buddy-btn";
    buddy.title = "Open Job Buddy";
    // Stacky stands on the page with the name under the feet. A click opens the panel; dragging moves it.
    const stand = document.createElement("img");
    const pose = (p) => { const u = chrome.runtime.getURL("icons/stacky-stand.svg") + p; if (stand.src !== u) stand.src = u; };
    pose("");
    stand.alt = "";
    stand.draggable = false;
    css(stand, { display: "block", width: "72px", height: "62px", margin: "0 auto -2px" });
    const name = document.createElement("span");
    name.textContent = "Your Job Buddy";           // the character itself carries the Cargora AI name
    css(name, { display: "block", whiteSpace: "nowrap", background: "#09153a", color: "#fff", borderRadius: "999px", padding: "5px 10px",
      font: "700 11px/1 system-ui, sans-serif", boxShadow: "0 4px 12px rgba(9,21,58,.3)" });
    // How many jobs did not go into the ERP: a red number on the character, on every page.
    const badge = document.createElement("span");
    css(badge, { display: "none", position: "absolute", top: "-6px", right: "2px", minWidth: "20px", boxSizing: "border-box",
      padding: "4px 5px", borderRadius: "999px", background: "#dc2626", color: "#fff", border: "2px solid #fff",
      font: "700 11px/1 system-ui, sans-serif", textAlign: "center" });
    buddy.append(stand, name, badge);
    css(buddy, { position: "fixed", right: "88px", bottom: "48px", zIndex: 2147483646, display: "block", cursor: "pointer", width: "auto",
      background: "none", border: "0", padding: "0", margin: "0", touchAction: "none", userSelect: "none" });
    document.documentElement.appendChild(buddy);

    // The panel: the extension's own page in a frame, docked on the right. Not Chrome's side panel, which
    // does not exist in a pop-up window - and Live IMPEX always runs in one.
    const PANEL = 300;
    let panel = null;
    let grown = 0, spacer = null;
    // How far the ERP's own content reaches under the panel (its job form has a fixed width).
    const hidden = () => {
      let right = 0;
      for (const n of document.body.querySelectorAll("table, input, button, select, div")) {
        const b = n.getBoundingClientRect();
        if (b.width > 0 && b.height > 0 && b.right > right && b.right < window.innerWidth + 600) right = b.right;
      }
      return Math.ceil(right + window.scrollX - (window.innerWidth - PANEL));
    };
    // The ERP page makes room for the panel instead of being covered. A job window too narrow for both is
    // made wider, as far as the screen allows; what still does not fit can be reached by scrolling sideways.
    const keepRoom = async (on) => {
      document.body.style.marginRight = on ? `${PANEL}px` : "";
      spacer?.remove(); spacer = null;
      if (on && openJob && hidden() > 0) {
        grown = (await chrome.runtime.sendMessage({ type: "widen", by: hidden(), left: screen.availLeft || 0, max: screen.availWidth }).catch(() => 0)) || 0;
        await new Promise((ok) => setTimeout(ok, 300));
        const over = hidden();
        if (panel && over > 0) {
          spacer = document.createElement("div");
          css(spacer, { position: "absolute", top: "0", height: "1px", width: "1px", left: `${window.innerWidth + over - 1}px`, visibility: "hidden" });
          document.body.appendChild(spacer);
        }
      } else if (!on && grown) {
        chrome.runtime.sendMessage({ type: "widen", by: -grown }).catch(() => {});
        grown = 0;
      }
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
      showBuddy();
    };
    const closePanel = () => { panel?.remove(); panel = null; keepRoom(false); showBuddy(); };
    // Where it stands: above the ERP's Close button in a job window, elsewhere left of the ERP's own helper
    // (BoxyAI). Dragged somewhere else, it stays there: remembered apart for job windows and the other pages.
    let spots = {}, drag = null, dragged = false;
    const place = () => {
      const at = spots[openJob ? "job" : "page"] || (openJob ? { right: 10, bottom: 40 } : { right: 88, bottom: 48 });
      const keep = (v, room) => `${Math.max(0, Math.min(v, room))}px`;
      buddy.style.right = keep(at.right, window.innerWidth - buddy.offsetWidth);
      buddy.style.bottom = keep(at.bottom, window.innerHeight - buddy.offsetHeight);
      placeNews();
    };
    chrome.storage.local.get("buddySpots").then((x) => { spots = x.buddySpots || {}; place(); }).catch(() => {});
    window.addEventListener("resize", place);
    buddy.onpointerdown = (e) => {
      if (e.button !== 0) return;
      const b = buddy.getBoundingClientRect();
      dragged = false;
      drag = { x: e.clientX, y: e.clientY, right: window.innerWidth - b.right, bottom: window.innerHeight - b.bottom };
      buddy.setPointerCapture(e.pointerId);
    };
    buddy.onpointermove = (e) => {
      if (!drag || (!dragged && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6)) return;
      dragged = true;
      spots[openJob ? "job" : "page"] = { right: drag.right + drag.x - e.clientX, bottom: drag.bottom + drag.y - e.clientY };
      place();
    };
    buddy.onpointerup = buddy.onpointercancel = () => {
      if (drag && dragged) {
        spots[openJob ? "job" : "page"] = { right: parseFloat(buddy.style.right), bottom: parseFloat(buddy.style.bottom) };
        chrome.storage.local.set({ buddySpots: spots }).catch(() => {});
      }
      drag = null;
    };
    buddy.onmouseenter = () => pose("#wave");
    buddy.onmouseleave = () => pose("");
    let quiet = 0;
    document.addEventListener("cargora-typing", () => { pose("#still"); clearTimeout(quiet); quiet = setTimeout(() => pose(""), 4000); });
    buddy.onclick = () => {
      if (dragged) { dragged = false; return; }
      openPanel();
    };
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg.type === "close-panel") closePanel();
      if (msg.type === "job-windows") jobWindows(msg);
    });
    // Hidden while its panel is open, and on a page without a job while a job is open in another window.
    const away = () => !!panel || (jobElsewhere && !openJob);
    const showBuddy = () => { buddy.style.display = away() ? "none" : "block"; place(); showNews(); };
    const jobWindows = (s) => { if (s && !!s.open !== jobElsewhere) { jobElsewhere = !!s.open; showBuddy(); } };
    chrome.runtime.sendMessage({ type: "job-windows" }).then(jobWindows).catch(() => {});

    // A job that just failed: a small message beside the character, on whatever page the person is. It takes
    // no focus and covers little; closed, or once the list is opened, it does not come back for these jobs.
    let failedNow = { count: 0, fresh: [] };
    let news = null;
    const told = () => { failedNow = { ...failedNow, fresh: [] }; showNews(); chrome.runtime.sendMessage({ type: "failed-told" }).catch(() => {}); };
    const showNews = () => {
      const { count, fresh } = failedNow;
      badge.textContent = count > 99 ? "99+" : String(count);
      badge.style.display = count ? "block" : "none";
      buddy.title = count ? `Open Job Buddy - failed jobs: ${count}` : "Open Job Buddy";
      news?.remove(); news = null;
      if (!fresh.length || away()) return;
      const one = fresh.length === 1 ? fresh[0] : null;
      news = document.createElement("div");
      news.id = "cargora-failed-news";
      news.setAttribute("role", "status");
      css(news, { all: "initial", display: "block", position: "fixed", zIndex: 2147483646, width: "300px" });
      // Its own shadow root: the ERP's style sheet (which ran the heading and the text together) stays outside.
      const root = news.attachShadow({ mode: "open" });
      const style = document.createElement("style");
      style.textContent = `*{box-sizing:border-box;margin:0;padding:0}
        .box{background:#fff;color:${C.ink};border-radius:14px;overflow:hidden;box-shadow:0 8px 24px rgba(11,27,63,.3);font:14px/1.45 system-ui,sans-serif;text-align:left}
        .head{background:#be123c;color:#fff;padding:12px 16px;font-size:17px;font-weight:700} .body{padding:14px 16px 8px}
        button{display:block;width:100%;font:700 13px/1 system-ui,sans-serif;border-radius:9px;padding:11px;cursor:pointer;border:0}
        .main{margin-top:12px;background:#be123c;color:#fff} .main:hover{background:#9f1239} .later{margin-top:2px;background:none;color:${C.sub};font-weight:500;font-size:12px}
        button:focus-visible{outline:2px solid #2c65eb;outline-offset:2px}`;
      const text = (tag, cls, t) => { const e = document.createElement(tag); e.className = cls; e.textContent = t; return e; };
      const head = text("div", "head", `⚠ ${one ? "1 job" : `${fresh.length} jobs`} failed`);
      const button = (t, main) => { const b = text("button", main ? "main" : "later", t); b.type = "button"; return b; };
      const go = button("Correct now", true);
      const later = button("Later", false);
      go.onclick = () => {
        if (one) chrome.runtime.sendMessage({ type: "open-fix", jobId: one.job_id,
          screen: { left: screen.availLeft || 0, top: screen.availTop || 0, width: screen.availWidth, height: screen.availHeight } }).catch(() => {});
        else openPanel();
        told();
      };
      later.onclick = told;
      const box = text("div", "box", "");
      const body = text("div", "body", "");
      body.append(text("div", "", `Correct ${one ? "it" : "them"} now. Just click here.`), go, later);
      box.append(head, body);
      root.append(style, box);
      document.documentElement.appendChild(news);
      placeNews();
    };
    const placeNews = () => {
      if (!news) return;
      const b = buddy.getBoundingClientRect();
      const left = Math.max(8, Math.min(b.right - news.offsetWidth, window.innerWidth - news.offsetWidth - 8));
      const above = b.top - news.offsetHeight - 12;
      css(news, { left: `${left}px`, top: `${above >= 8 ? above : Math.min(b.bottom + 12, window.innerHeight - news.offsetHeight - 8)}px` });
    };
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg.type !== "failed") return;
      const next = { count: msg.count || 0, fresh: msg.fresh || [] };
      if (JSON.stringify(next) === JSON.stringify(failedNow)) return;
      failedNow = next;
      showNews();
    });
    chrome.runtime.sendMessage({ type: "failed-state" }).then((s) => { if (s && s.fresh) { failedNow = s; showNews(); } }).catch(() => {});
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg.type === "open-approval") { if (openJob && !document.getElementById("cargora-approval")) openApproval(); return; }
      if (msg.type !== "job-open" || !msg.jobNo) return;
      if (msg.jobNo !== openJob) { openJob = msg.jobNo; document.getElementById("cargora-approval")?.remove(); }
      // A job was opened: the panel opens by itself, once for each job. Closed with the cross, it stays closed
      // for this job and opens again with the next one. The job list and other pages get no panel by themselves.
      if (shownFor !== openJob) { shownFor = openJob; openPanel(); }
      showBuddy();
    });

    const el = (tag, text, st) => { const e = document.createElement(tag); if (text) e.textContent = text; if (st) css(e, st); return e; };
    const label = (t) => el("div", t, { fontSize: "11px", fontWeight: "700", color: C.sub, margin: "8px 0 3px", textTransform: "uppercase" });
    const input = (v, ph) => { const i = el("input"); i.value = v || ""; i.placeholder = ph || "";
      css(i, { width: "100%", boxSizing: "border-box", border: `1px solid ${C.line}`, borderRadius: "8px", padding: "7px 9px", font: "13px system-ui, sans-serif", color: C.ink });
      return i; };
    const readPdf = (file) => new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(file); });

    const openApproval = async () => {
      const jobNo = openJob;
      const box = el("div", "", { position: "fixed", right: "10px", bottom: "40px", zIndex: 2147483647, width: "340px",
        background: "#fff", color: C.ink, font: "13px/1.4 system-ui, sans-serif", border: `1px solid ${C.line}`,
        borderRadius: "14px", boxShadow: "0 12px 30px rgba(11,27,63,.2)", padding: "14px" });
      box.id = "cargora-approval";
      if (panel) box.style.right = `${PANEL + 10}px`;
      const head = el("div", "", { display: "flex", justifyContent: "space-between", alignItems: "center" });
      head.appendChild(el("div", "Send checklist to client", { fontWeight: "800", fontSize: "14px" }));
      const close = el("button", "✕", { border: "0", background: "transparent", cursor: "pointer", fontSize: "14px", color: C.sub });
      close.onclick = () => { box.remove(); };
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
        body.textContent = "";
        body.appendChild(el("div", "✓ Sent for approval", { color: C.green, fontWeight: "800", fontSize: "15px", marginTop: "6px" }));
        body.appendChild(el("div", `To ${r.to.join(", ")}${r.cc.length ? ` · CC ${r.cc.join(", ")}` : ""}`, { color: C.sub, marginTop: "4px" }));
        body.appendChild(el("div", "Marked \"Checklist sent\" - it moves to Sent today on the phone.", { color: C.sub, fontSize: "12px", marginTop: "4px" }));
        setTimeout(() => box.remove(), 6000);
      };
    };
  }
})();
