// Cargora AI - content script (every frame of the Live IMPEX site only).
// Keeps this frame's latest job-form values ready (Live IMPEX reloads its frames right after Save),
// and on a click on the ERP's own Save button tells the background at once. Never clicks Save and
// never types into the ERP: it only adds the "Job Buddy" button with its panel on the right, a
// message when a job did not go into the ERP,
// and the box to send the checklist to the client (opened from the panel).
(async () => {
  // The ERP's login page: nothing of Job Buddy there. What failed is told on the first page after the login.
  if (/\/(login|logon|signin)(\.aspx)?\/?$/i.test(location.pathname) || (location.pathname === "/" && document.querySelector("input[type=password]"))) return;
  const [cfg, saved] = await Promise.all([chrome.runtime.sendMessage({ type: "config" }).catch(() => null),
    chrome.storage.local.get(["buddySpots", "buddyPanel"]).catch(() => ({}))]);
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

    // The panel: the extension's own page in a frame, with a slim bar above it. Not Chrome's side panel, which
    // does not exist in a pop-up window - and Live IMPEX always runs in one.
    // Pinned (as it starts): beside the ERP page, which makes room, so no ERP button is ever under it.
    // Not pinned: a window of its own that is moved by its bar. Both ways its left edge changes the width.
    // What the person chose is remembered on this computer and used for every job.
    const look = { pinned: true, width: 300, left: null, top: 56, height: 0, ...(saved.buddyPanel || {}) };
    const remember = () => chrome.storage.local.set({ buddyPanel: look }).catch(() => {});
    const between = (v, a, b) => Math.max(a, Math.min(v, Math.max(a, b)));
    const panelWidth = () => between(look.width, 260, Math.min(560, window.innerWidth * 0.6));
    let panel = null;
    let grown = 0, spacer = null, turn = 0;
    // How far the ERP's own content reaches under the panel (its job form has a fixed width).
    const hidden = () => {
      let right = 0;
      for (const n of document.body.querySelectorAll("table, input, button, select, div, iframe")) {
        if (n === spacer) continue;
        const b = n.getBoundingClientRect();
        if (b.width > 0 && b.height > 0 && b.right > right && b.right < window.innerWidth + 600) right = b.right;
      }
      return Math.ceil(right + window.scrollX - (window.innerWidth - panelWidth()));
    };
    // The ERP page makes room for the pinned panel. A job window too narrow for both is made wider, as far as
    // the screen allows; what still does not fit is shown a little smaller, so every button stays in sight.
    const keepRoom = async (on, widen = true) => {
      const mine = ++turn, body = document.body, late = () => mine !== turn;
      const fit = (zoom) => { body.style.zoom = zoom < 1 ? zoom : ""; body.style.marginRight = `${panelWidth() / zoom}px`; };
      spacer?.remove(); spacer = null;
      if (!on) {
        body.style.zoom = body.style.marginRight = "";
        if (grown) chrome.runtime.sendMessage({ type: "widen", by: -grown }).catch(() => {});
        grown = 0;
      } else {
        fit(1);
        if (openJob && widen && hidden() > 0) {
          grown += (await chrome.runtime.sendMessage({ type: "widen", by: hidden(), left: screen.availLeft || 0, max: screen.availWidth }).catch(() => 0)) || 0;
          await new Promise((ok) => setTimeout(ok, 300));
          if (late()) return;
        }
        let zoom = 1;
        for (let k = 0; k < 3 && hidden() > 0 && zoom > 0.7; k += 1) {
          const space = window.innerWidth - panelWidth();
          zoom = Math.max(0.7, Math.floor(zoom * space / (space + hidden()) * 1000) / 1000);
          fit(zoom);
        }
        const over = hidden();
        if (over > 0) {                            // a very small screen: the rest is reached by scrolling sideways
          spacer = document.createElement("div");
          css(spacer, { position: "absolute", top: "0", height: "1px", width: "1px", left: `${(window.innerWidth + over - 1) / zoom}px`, visibility: "hidden" });
          body.appendChild(spacer);
        }
      }
      resizing = true;
      window.dispatchEvent(new Event("resize"));   // the ERP lays its page out again
      resizing = false;
    };
    let resizing = false, frame = null, pin = null;
    const lay = () => {
      if (!panel) return;
      const w = panelWidth(), h = between(look.height || window.innerHeight - 150, 240, window.innerHeight);
      css(panel, look.pinned
        ? { left: "auto", right: "0", top: "0", width: `${w}px`, height: "100vh", borderRadius: "0" }
        : { right: "auto", left: `${between(look.left ?? window.innerWidth - w - 16, 0, window.innerWidth - w)}px`,
          top: `${between(look.top, 0, window.innerHeight - h)}px`, width: `${w}px`, height: `${h}px`, borderRadius: "12px" });
      pin.textContent = look.pinned ? "Unpin" : "Pin to the side";
      pin.title = look.pinned ? "Let it move freely over the page" : "Keep it beside the page, never over a button";
    };
    // Follow the mouse from a press on `grip` until it is let go; the panel's own page must not swallow it.
    const pull = (grip, start, move) => {
      let from = null;
      grip.onpointerdown = (e) => {
        if (e.button !== 0 || e.target === pin) return;
        from = { x: e.clientX, y: e.clientY, moved: false, ...start() };
        frame.style.pointerEvents = "none";
        grip.setPointerCapture(e.pointerId);
      };
      grip.onpointermove = (e) => {
        if (!from || (!from.moved && Math.hypot(e.clientX - from.x, e.clientY - from.y) < 5)) return;
        from.moved = true;
        move(from, e.clientX - from.x, e.clientY - from.y);
        lay();
      };
      grip.onpointerup = grip.onpointercancel = () => {
        if (!from) return;
        const { moved } = from;
        from = null;
        frame.style.pointerEvents = "";
        if (moved) { remember(); keepRoom(look.pinned); }
      };
    };
    const openPanel = () => {
      if (panel) return;
      panel = document.createElement("div");
      panel.id = "cargora-buddy-panel";
      css(panel, { all: "initial", display: "block", position: "fixed", zIndex: 2147483645, overflow: "hidden", background: "#f8fafc",
        boxShadow: "0 0 16px rgba(9,21,58,.25)" });
      // Its own shadow root: the ERP's style sheet stays outside.
      const root = panel.attachShadow({ mode: "open" });
      const style = document.createElement("style");
      style.textContent = `*{box-sizing:border-box;margin:0;padding:0}
        .all{display:flex;flex-direction:column;height:100%}
        .bar{flex:none;height:26px;display:flex;align-items:center;justify-content:space-between;padding:0 8px 0 12px;background:#09153a;color:#fff;cursor:move;touch-action:none;user-select:none;font:12px/1 system-ui,sans-serif}
        .dots{letter-spacing:2px;opacity:.7} .pin{border:1px solid rgba(255,255,255,.45);background:none;color:#fff;border-radius:6px;padding:3px 8px;font:600 11px/1.2 system-ui,sans-serif;cursor:pointer}
        .pin:hover{background:rgba(255,255,255,.15)} .pin:focus-visible{outline:2px solid #7096f1;outline-offset:1px}
        iframe{flex:1;width:100%;border:0;display:block;background:#f8fafc}
        .edge{position:absolute;left:0;top:0;bottom:0;width:7px;cursor:ew-resize;touch-action:none} .edge:hover{background:rgba(44,101,235,.45)}
        .foot{position:absolute;left:0;right:0;bottom:0;height:7px;cursor:ns-resize;touch-action:none} .foot:hover{background:rgba(44,101,235,.45)}`;
      const part = (tag, cls, text) => { const e = document.createElement(tag); e.className = cls; if (text) e.textContent = text; return e; };
      const all = part("div", "all"), bar = part("div", "bar"), dots = part("span", "dots", "⠿"), edge = part("div", "edge"), foot = part("div", "foot");
      bar.title = "Drag to move";
      edge.title = "Drag to change the width";
      foot.title = "Drag to change the height";
      pin = part("button", "pin");
      pin.type = "button";
      pin.onclick = () => { look.pinned = !look.pinned; foot.hidden = look.pinned; lay(); remember(); keepRoom(look.pinned); };
      frame = document.createElement("iframe");
      frame.id = "cargora-buddy";
      frame.title = "Cargora AI Job Buddy";
      frame.src = chrome.runtime.getURL("sidepanel.html");
      foot.hidden = look.pinned;
      const box = () => panel.getBoundingClientRect();
      pull(bar, () => ({ left: box().left, top: box().top }), (f, x, y) => {
        if (look.pinned) { look.pinned = false; foot.hidden = false; keepRoom(false); }
        look.left = between(f.left + x, 0, window.innerWidth - panelWidth());
        look.top = between(f.top + y, 0, window.innerHeight - 60);
      });
      pull(edge, () => ({ left: box().left, width: box().width }), (f, x) => {
        look.width = between(f.width - x, 260, Math.min(560, window.innerWidth * 0.6));
        if (!look.pinned) look.left = f.left + f.width - look.width;
      });
      pull(foot, () => ({ height: box().height }), (f, x, y) => { look.height = between(f.height + y, 240, window.innerHeight - look.top); });
      bar.append(dots, pin);
      all.append(bar, frame);
      root.append(style, all, edge, foot);
      document.documentElement.appendChild(panel);
      lay();
      keepRoom(look.pinned);
      showBuddy();
    };
    const closePanel = () => { panel?.remove(); panel = null; keepRoom(false); showBuddy(); };
    let settle = 0;
    window.addEventListener("resize", () => {
      if (resizing || !panel) return;
      lay();
      clearTimeout(settle);
      if (look.pinned) settle = setTimeout(() => { if (panel && look.pinned) keepRoom(true, false); }, 250);
    });
    // Where it stands: at the bottom right in a job window, elsewhere left of the ERP's own helper (BoxyAI), and
    // higher up where that would be over a button or a box of the ERP. Dragged somewhere else, it stays there:
    // remembered apart for job windows and the other pages.
    const clear = (right, bottom) => {
      const w = buddy.offsetWidth, h = buddy.offsetHeight, used = [];
      if (!w) return bottom;
      const x = window.innerWidth - right - w;
      for (const n of document.body.querySelectorAll("input, button, select, textarea, a")) {
        const b = n.getBoundingClientRect();
        if (b.width > 0 && b.height > 0 && b.right > x - 6 && b.left < x + w + 6) used.push(b);
      }
      for (let up = bottom; up < window.innerHeight * 0.6; up += 8) {
        const low = window.innerHeight - up, top = low - h;
        if (!used.some((b) => b.bottom > top - 6 && b.top < low + 6)) return up;
      }
      return bottom;
    };
    let spots = saved.buddySpots || {}, drag = null, dragged = false;
    const place = () => {
      const start = openJob ? { right: 10, bottom: 40 } : { right: 88, bottom: 48 };
      const at = spots[openJob ? "job" : "page"] || { right: start.right, bottom: clear(start.right, start.bottom) };
      const keep = (v, room) => `${Math.max(0, Math.min(v, room))}px`;
      buddy.style.right = keep(at.right, window.innerWidth - buddy.offsetWidth);
      buddy.style.bottom = keep(at.bottom, window.innerHeight - buddy.offsetHeight);
      placeNews();
    };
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
        openPanel();                               // the values are asked for there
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
    place();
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
      if (panel && look.pinned) box.style.right = `${panelWidth() + 10}px`;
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
