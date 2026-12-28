// Self-test without Chrome: node selftest.js
import assert from "node:assert/strict";
import { collectFrame, failureKeys, findJobNo, isSaveTarget, mergeFrames, newFailures, opensInTab, when } from "./lib/core.js";

// a tiny fake DOM for collectFrame
const el = (tag, props) => ({ tagName: tag, ...props });
globalThis.window = {};
globalThis.window.top = globalThis.window;
globalThis.location = { pathname: "/Jobs/AirImport.aspx" };
globalThis.document = {
  querySelectorAll: () => [
    el("INPUT", { id: "txtJobNo", type: "text", value: " MAA/AI/36484/26-27 " }),
    el("INPUT", { id: "__VIEWSTATE", type: "hidden", value: "x".repeat(900) }),
    el("INPUT", { id: "txtPwd", type: "password", value: "secret" }),
    el("SELECT", { id: "puOrgAddress_ddlCodeTop", selectedIndex: 1, options: [{ text: "Select" }, { text: "CHENNAI NEW", value: "12" }] }),
    el("INPUT", { id: "chkA", type: "checkbox", checked: false, value: "1" }),
    el("INPUT", { id: "chkB", type: "checkbox", checked: true, value: "Y" }),
    el("TEXTAREA", { name: "remarks", type: "textarea", value: "y".repeat(800) }),
  ],
};
const r = collectFrame(2000, 500);
assert.equal(r.frame, "top");
assert.equal(r.fields.txtJobNo, "MAA/AI/36484/26-27");
assert.equal(r.fields.puOrgAddress_ddlCodeTop, "CHENNAI NEW");
assert.equal(r.fields.chkB, "Y");
assert.ok(!("__VIEWSTATE" in r.fields) && !("txtPwd" in r.fields) && !("chkA" in r.fields));   // never passwords
assert.equal(r.fields.remarks.length, 500);

const merged = mergeFrames([{ result: { frame: "top", fields: { a: "1" } } }, { result: { frame: "#ifrmInfo", fields: { b: "2" } } },
                            { result: { frame: "#ifrmInfo", fields: { c: "3" } } }, { result: null }]);
assert.deepEqual(Object.keys(merged), ["top", "#ifrmInfo", "#ifrmInfo#2"]);
assert.equal(findJobNo({ top: { txtJobNo: "maa/ai/36484/26-27" } }), "MAA/AI/36484/26-27");
assert.equal(findJobNo({ top: { txtJobNo: "" } }), "");

const btn = { id: "", parentElement: { id: "TaskButtons1_dvSave", parentElement: null } };
assert.equal(isSaveTarget(btn, ["TaskButtons1_dvSave"]), true);
assert.equal(isSaveTarget({ id: "other", parentElement: null }, ["TaskButtons1_dvSave"]), false);
// side panel: India time; only a PDF or a picture opens in a tab
assert.match(when("2026-12-24T12:35:00+00:00"), /24 Dec.*6:05/);
assert.equal(when(null), "");
assert.equal(when("nonsense"), "");
assert.ok(opensInTab("application/pdf") && opensInTab("image/PNG"));
assert.ok(!opensInTab("text/html") && !opensInTab("image/svg+xml") && !opensInTab(""));
// a failed job is told once - and again only when it fails again
const f1 = { job_id: "a", failed_at: "1" }, f2 = { job_id: "b", failed_at: "1" };
assert.deepEqual(newFailures([f1, f2], failureKeys([f1])), [f2]);
assert.deepEqual(newFailures([f1], []), [f1]);
assert.deepEqual(newFailures([{ ...f1, failed_at: "2" }], failureKeys([f1])).length, 1);
assert.deepEqual(newFailures(undefined, undefined), []);
// updates: versions are compared as numbers, only this repository's releases and links count
{
  const { askGitHub, isNewer, parseVersion, readRelease, repoPath, updateView } = await import("./lib/update-checker.js");
  const cfg = { repository: "https://github.com/o/r", includePrereleases: false, notAgainWithinMs: 1000 };
  assert.ok(isNewer("v1.10.0", "1.9.9") && isNewer("2.0.0", "1.99.99") && !isNewer("1.0.0", "1.0.0") && !isNewer("1.0.0", "1.0.1") && !isNewer("latest", "1.0.0"));
  assert.equal(parseVersion("v1.2"), null);
  assert.equal(parseVersion("v1.2.0-beta"), null);
  assert.equal(repoPath("https://github.com/o/r"), "o/r");
  assert.equal(repoPath("https://evil.test/o/r"), "");
  const rel = (tag, x = {}) => ({ tag_name: tag, name: "N", body: "notes", published_at: "2026-12-28T00:00:00Z", html_url: `https://github.com/o/r/releases/tag/${tag}`,
    assets: [{ name: "a.zip", browser_download_url: `https://github.com/o/r/releases/download/${tag}/a.zip` }], ...x });
  assert.equal(readRelease(rel("v1.0.1", { draft: true }), "o/r"), null);
  assert.equal(readRelease(rel("v1.0.1", { prerelease: true }), "o/r"), null);
  const bad = readRelease(rel("v1.0.1", { html_url: "https://evil.test/x", assets: [{ name: "a.zip", browser_download_url: "https://evil.test/a.zip" }] }), "o/r");
  assert.deepEqual([bad.url, bad.zip], ["https://github.com/o/r/releases", ""]);
  let asked = 0, last;
  const answer = (status, body, headers = {}) => async (u, o) => { asked += 1; last = o; return { status, ok: status === 200, headers: new Headers(headers), json: async () => body }; };
  let s = await askGitHub({}, { cfg, now: 1e6, get: answer(200, rel("v1.0.1"), { etag: "e1" }) });
  assert.equal(updateView(s, "1.0.0").badge, true);
  assert.equal(updateView(s, "1.0.1").available, false);                                  // installed: the mark goes
  assert.equal(updateView({ ...s, acknowledged: "1.0.1" }, "1.0.0").badge, false);
  await askGitHub(s, { cfg, now: 1e6 + 500, get: answer(500) });
  assert.equal(asked, 1);                                                                 // too soon: not asked
  const kept = await askGitHub(s, { cfg, now: 2e6, get: answer(304) });
  assert.ok(last.headers["If-None-Match"] === "e1" && kept.latest.version === "1.0.1");
  const limited = await askGitHub(s, { cfg, now: 2e6, get: answer(403, {}, { "x-ratelimit-reset": String(2e3 + 600) }) });
  assert.ok(limited.retryAt === 2e6 + 600e3 && limited.latest && limited.error);
  asked = 0;
  await askGitHub(limited, { cfg, now: 2e6 + 5000, force: true, get: answer(200, rel("v1.0.2")) });
  assert.equal(asked, 0);                                                                 // not before GitHub allows it
  const off = await askGitHub(s, { cfg, now: 2e6, get: async () => { throw new TypeError("offline"); } });
  assert.ok(off.latest.version === "1.0.1" && off.error);
  assert.ok((await askGitHub(s, { cfg, now: 2e6, get: answer(200, rel("nonsense")) })).error);
  assert.equal((await askGitHub(s, { cfg, now: 2e6, get: answer(404, {}) })).latest, null);
  const pre = await askGitHub({}, { cfg: { ...cfg, includePrereleases: true }, now: 1, force: true, get: answer(200, [rel("v1.1.0-beta", { prerelease: true }), rel("v1.0.9")]) });
  assert.equal(pre.latest.version, "1.1.0-beta");
}
console.log("selftest ok");
