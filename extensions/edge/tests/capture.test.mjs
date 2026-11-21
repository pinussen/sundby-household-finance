import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { captureActiveSebTab, validateReadResult } from "../capture.js";

function sample() {
  return { ok: true, observation: {
    schema_version: "sundby-seb-read-v1", source: "seb", parser_version: "seb-dom-probe-v1",
    observed_at: "2031-03-08T10:30:00.000Z", view_type: "unclassified",
    coverage: { state: "partial", rows_observed: 1, displayed_total: null, pagination_state: "unknown" },
    records: [{ row_index: 1, counterparty: "Påhittad tjänst", amount_minor: "246875", currency: null,
      displayed_date: "2031-03-19", date_kind: "unknown", status_original: null,
      payment_state: "unknown", source_record_id: null }],
    warnings: ["PARTIAL_DOM_VIEW"],
    diagnostics: { layout: "table", recognized_rows: 1, rejected_rows: 0, has_iframes: false, truncated: false },
  } };
}

function browser(url = "https://apps.seb.se/cps/payments/payment-initiation/", result = sample()) {
  const calls = [];
  return { calls, tabs: { query: async (query) => {
    calls.push({ query }); return [{ id: 42, url }];
  } }, scripting: { executeScript: async (injection) => {
    calls.push({ injection }); return [{ frameId: 0, result }];
  } } };
}

test("action access injects only the isolated main frame reader", async () => {
  const api = browser();
  assert.deepEqual(await captureActiveSebTab(api), sample());
  assert.deepEqual(api.calls, [
    { query: { active: true, currentWindow: true } },
    { injection: { target: { tabId: 42, frameIds: [0] }, world: "ISOLATED", files: ["reader.js"] } },
  ]);
});

test("unrelated origins and views never receive injected code", async () => {
  for (const url of ["https://apps.seb.se.example.test/cps/payments/payment-initiation/",
    "http://apps.seb.se/cps/payments/payment-initiation/", "https://apps.seb.se:8443/cps/payments/payment-initiation/",
    "https://user:secret@apps.seb.se/cps/payments/payment-initiation/", "https://apps.seb.se/login",
    "https://apps.seb.se/cps/payments/payment-initiation/other", "https://bank.example.test/", "edge://extensions", undefined]) {
    const api = browser();
    api.tabs.query = async () => [{ id: 42, url }];
    assert.equal((await captureActiveSebTab(api)).ok, false);
    assert.equal(api.calls.length, 0);
  }
});

test("URL query is neither forwarded to reader nor returned", async () => {
  const api = browser("https://apps.seb.se/cps/payments/payment-initiation/?synthetic-secret=never-return#hidden");
  const result = await captureActiveSebTab(api);
  assert.equal(result.ok, true);
  assert.ok(!JSON.stringify({ calls: api.calls, result }).includes("never-return"));
});

test("navigation failure and thrown browser errors return fixed codes only", async () => {
  const api = browser();
  api.tabs.query = async () => [{ id: 42, url: "https://apps.seb.se/cps/payments/payment-initiation/", pendingUrl: "https://example.test/" }];
  assert.deepEqual(await captureActiveSebTab(api), { ok: false, error: "READ_FAILED" });
  assert.equal(api.calls.length, 0);
  api.tabs.query = async () => { throw new Error("synthetic private session detail"); };
  assert.deepEqual(await captureActiveSebTab(api), { ok: false, error: "READ_FAILED" });
  assert.deepEqual(await captureActiveSebTab({}), { ok: false, error: "READ_FAILED" });
});

test("missing tab and unexpected frame results fail closed", async () => {
  const api = browser();
  api.tabs.query = async () => [];
  assert.deepEqual(await captureActiveSebTab(api), { ok: false, error: "NO_ACTIVE_TAB" });
  for (const results of [[], [{ frameId: 1, result: sample() }], [{ frameId: 0, result: sample() }, { frameId: 1, result: sample() }]]) {
    const scoped = browser();
    scoped.scripting.executeScript = async () => results;
    assert.deepEqual(await captureActiveSebTab(scoped), { ok: false, error: "INVALID_RESULT" });
  }
});

test("partial data preserves duplicates and exact large amounts", () => {
  const value = sample();
  value.observation.records[0].amount_minor = "9223372036854775807";
  value.observation.records.push({ ...value.observation.records[0], row_index: 2 });
  value.observation.coverage.rows_observed = 2;
  value.observation.diagnostics.recognized_rows = 2;
  assert.deepEqual(validateReadResult(value), value);
});

test("empty, overclaiming or expanded captures do not reach the popup", () => {
  const changes = [
    (v) => { v.observation.raw_html = "synthetic extra"; },
    (v) => { v.observation.diagnostics.url = "https://example.test/"; },
    (v) => { v.observation.records = []; v.observation.coverage.rows_observed = 0; },
    (v) => { v.observation.coverage.state = "complete"; },
    (v) => { v.observation.records[0].payment_state = "scheduled"; },
    (v) => { v.observation.records[0].source_record_id = "invented-identity"; },
    (v) => { v.observation.records[0].amount_minor = 246875; },
    (v) => { v.observation.records[0].amount_minor = "9223372036854775808"; },
    (v) => { v.observation.records[0].displayed_date = "2031-02-29"; },
    (v) => { v.observation.records[0].currency = "JPY"; },
    (v) => { v.observation.records[0].counterparty = "x".repeat(201); },
    (v) => { v.observation.warnings.push("contains bank text"); },
  ];
  for (const change of changes) {
    const value = sample(); change(value);
    assert.deepEqual(validateReadResult(value), { ok: false, error: "INVALID_RESULT" });
  }
});

test("reader failures cannot forward raw diagnostic text", () => {
  assert.deepEqual(validateReadResult({ ok: false, error: "LIST_NOT_RECOGNIZED", diagnostics: { html: "private" } }),
    { ok: false, error: "LIST_NOT_RECOGNIZED" });
  assert.deepEqual(validateReadResult({ ok: false, error: "private" }), { ok: false, error: "READ_FAILED" });
});

test("manifest keeps transient action permissions and disables popup network", async () => {
  const manifest = JSON.parse(await readFile(new URL("../manifest.json", import.meta.url), "utf8"));
  assert.equal(manifest.manifest_version, 3);
  assert.deepEqual(manifest.permissions, ["activeTab", "scripting"]);
  for (const field of ["host_permissions", "optional_host_permissions", "content_scripts", "background", "externally_connectable", "web_accessible_resources"]) {
    assert.ok(!Object.hasOwn(manifest, field), field);
  }
  assert.match(manifest.content_security_policy.extension_pages, /connect-src 'none'/);
});
