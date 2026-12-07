// Self-test without Chrome: node selftest.js
import assert from "node:assert/strict";
import { collectFrame, fillFrame, findJobNo, isSaveTarget, mergeFill, mergeFrames } from "./lib/core.js";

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
// Container Tracking fill: empty box filled (events fired), a box with a value never changed
const fired = [];
const box = (id, value, extra = {}) => ({ id, value, dispatchEvent: (e) => fired.push(`${id}:${e.type}`), focus() {}, ...extra });
const page = { txtIGMNo: box("txtIGMNo", ""), txtIGMDate: box("txtIGMDate", "26-Nov-2026"), txtLine: box("txtLine", "99"),
               txtRO: box("txtRO", "", { readOnly: true }) };
globalThis.document.getElementById = (id) => page[id] || null;
const filled = fillFrame([
  { id: "a", field: "igm_no", value: "1224002", ids: ["nope", "txtIGMNo"] },
  { id: "b", field: "igm_date", value: "26-Nov-2026", ids: ["txtIGMDate"] },
  { id: "c", field: "line_no", value: "143/1", ids: ["txtLine"] },
  { id: "d", field: "inward_date", value: "05-Dec-2026", ids: ["txtRO"] },
  { id: "e", field: "inward_date", value: "05-Dec-2026", ids: [] },
]);
assert.deepEqual(filled.map((x) => x.outcome), ["filled", "same", "different", "missing", "missing"]);
assert.equal(page.txtIGMNo.value, "1224002");
assert.equal(page.txtLine.value, "99");                                   // never overwritten
assert.deepEqual(fired, ["txtIGMNo:input", "txtIGMNo:change", "txtIGMNo:blur"]);
const m = mergeFill([{ result: [{ id: "a", outcome: "missing" }] }, { result: [{ id: "a", outcome: "filled" }] }, { result: null }]);
assert.deepEqual(m, [{ id: "a", outcome: "filled" }]);
console.log("selftest ok");
