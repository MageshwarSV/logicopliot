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
console.log("selftest ok");
