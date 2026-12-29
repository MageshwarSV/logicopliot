// One document of a job, in a tab of its own (opened by sidepanel.js). Only a PDF or a picture is ever shown.
import { opensInTab } from "./lib/core.js";

const q = new URLSearchParams(location.search);
const say = (t) => { document.getElementById("msg").textContent = t; };
try {
  const r = await chrome.runtime.sendMessage({ type: "job-file", jobNo: q.get("job") || "", key: q.get("key") || "" });
  if (!r || !r.ok) say((r && r.error) || "Could not open this document.");
  else if (!opensInTab(r.type)) say("This kind of file cannot be shown here.");
  else location.replace(URL.createObjectURL(new Blob([Uint8Array.from(atob(r.data), (c) => c.charCodeAt(0))], { type: r.type })));
} catch (e) { say(String(e.message || e)); }
