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
  }
})();
