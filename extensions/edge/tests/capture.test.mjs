import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { captureActiveSebTab, captureKivraTabs, mergeKivraDetails, validateReadResult } from "../capture.js";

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

function sampleV2(status = null, state = "unknown") {
  const value = sample();
  value.observation.schema_version = "sundby-seb-read-v2";
  value.observation.parser_version = "seb-dom-probe-v2";
  Object.assign(value.observation.records[0], {
    reference: "000271-008", status_original: status, payment_state: state,
  });
  return value;
}

function sampleV3() {
  const value = sampleV2();
  Object.assign(value.observation, { schema_version: "sundby-seb-read-v3", parser_version: "seb-dom-probe-v3",
    view_type: "payments", evidence_scope: "seb_upcoming_domestic" });
  Object.assign(value.observation.records[0], { date_kind: "bank_payment_date", payment_state: "scheduled" });
  return value;
}

function domCounts(overrides = {}) {
  return { schema_version: "sundby-dom-counts-v1", tables: 0, rows: 12, cells: 48,
    action_controls: 7, open_shadow_roots: 2, iframes: 1, scan_limited: false, ...overrides };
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

test("unrelated origins never receive injected code", async () => {
  for (const url of ["https://apps.seb.se.example.test/cps/payments/payment-initiation/",
    "http://apps.seb.se/cps/payments/payment-initiation/", "https://apps.seb.se:8443/cps/payments/payment-initiation/",
    "https://user:secret@apps.seb.se/cps/payments/payment-initiation/",
    "https://bank.example.test/", "edge://extensions", undefined]) {
    const api = browser();
    api.tabs.query = async () => [{ id: 42, url }];
    assert.equal((await captureActiveSebTab(api)).ok, false);
    assert.equal(api.calls.length, 0);
  }
});

test("other SEB routes defer to the strict upcoming reader and cannot return legacy observations", async () => {
  const url = "https://apps.seb.se/synthetic-upcoming-route?synthetic-private#hidden";
  const api = browser(url, sampleV3());
  assert.deepEqual(await captureActiveSebTab(api), sampleV3());
  assert.equal(api.calls.length, 2);
  assert.doesNotMatch(JSON.stringify(api.calls), /synthetic-private/);
  for (const value of [sample(), sampleV2()]) {
    assert.deepEqual(await captureActiveSebTab(browser(url, value)), { ok: false, error: "INVALID_RESULT" });
  }
  const unknown = browser("https://apps.seb.se/synthetic-unsupported", { ok: false, error: "UNSUPPORTED_VIEW" });
  assert.deepEqual(await captureActiveSebTab(unknown), { ok: false, error: "UNSUPPORTED_VIEW" });
  assert.equal(unknown.calls.length, 2);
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

test("v2 accepts only exact status evidence while preserving legacy reads", () => {
  for (const [status, state] of [[null, "unknown"], ["Behandlad", "unknown"], ["Obetald", "unknown"],
    ["Ej signerad", "draft"], ["Signerad", "scheduled"], ["Godkänd\u00a0för betalning", "scheduled"],
    ["Betald", "booked"], ["Avvisad", "failed"], ["Makulerad", "cancelled"]]) {
    const value = sampleV2(status, state);
    assert.deepEqual(validateReadResult(value), value);
  }
  const legacy = sample();
  legacy.observation.records[0].status_original = "Betald";
  assert.deepEqual(validateReadResult(legacy), legacy);
});

test("v2 rejects unsupported evidence, mixed versions and expanded references", () => {
  const changes = [
    value => { value.observation.records[0].payment_state = "booked"; },
    value => { value.observation.records[0].status_original = "Inte betald"; value.observation.records[0].payment_state = "booked"; },
    value => { value.observation.records[0].status_original = "Signerad"; value.observation.records[0].payment_state = "booked"; },
    value => { value.observation.records[0].status_original = "Betald"; },
    value => { value.observation.records[0].reference = "x".repeat(161); },
    value => { value.observation.records[0].reference = 271; },
    value => { value.observation.records[0].reference = ""; },
    value => { delete value.observation.records[0].reference; },
    value => { value.observation.records[0].status_source = "guessed-heading"; },
    value => { value.observation.parser_version = "seb-dom-probe-v1"; },
    value => { value.observation.schema_version = "sundby-seb-read-v1"; },
  ];
  for (const change of changes) {
    const value = sampleV2();
    change(value);
    assert.deepEqual(validateReadResult(value), { ok: false, error: "INVALID_RESULT" });
  }
  const legacy = sample();
  legacy.observation.records[0].reference = null;
  assert.deepEqual(validateReadResult(legacy), { ok: false, error: "INVALID_RESULT" });
});

test("v3 requires domestic-upcoming provenance and exact outgoing payment records", () => {
  const value = sampleV3();
  assert.deepEqual(validateReadResult(value), value);
  value.observation.records[0].reference = null;
  assert.deepEqual(validateReadResult(value), value);
  for (const mutate of [
    input => { delete input.observation.evidence_scope; },
    input => { input.observation.evidence_scope = "synthetic-account-number"; },
    input => { input.observation.view_type = "unclassified"; },
    input => { input.observation.view_type = "invoices"; },
    input => { input.observation.parser_version = "seb-dom-probe-v2"; },
    input => { input.observation.schema_version = "sundby-seb-read-v2"; },
    input => { input.observation.records[0].counterparty = null; },
    input => { input.observation.records[0].amount_minor = null; },
    input => { input.observation.records[0].amount_minor = "0"; },
    input => { input.observation.records[0].amount_minor = "-246875"; },
    input => { input.observation.records[0].displayed_date = null; },
    input => { input.observation.records[0].displayed_date = "2031-02-29"; },
    input => { input.observation.records[0].date_kind = "unknown"; },
    input => { input.observation.records[0].date_kind = "invoice_due_date"; },
    input => { input.observation.records[0].payment_state = "unknown"; },
    input => { input.observation.records[0].payment_state = "booked"; },
    input => { input.observation.records[0].status_original = "Signerad"; },
    input => { input.observation.records[0].direction = "out"; },
    input => { input.observation.records[0].balance = "99999"; },
    input => { input.observation.account_number = "synthetic-private"; },
  ]) {
    const invalid = sampleV3(); mutate(invalid);
    assert.deepEqual(validateReadResult(invalid), { ok: false, error: "INVALID_RESULT" });
  }
  for (const legacy of [sample(), sampleV2()]) {
    legacy.observation.evidence_scope = "seb_upcoming_domestic";
    assert.deepEqual(validateReadResult(legacy), { ok: false, error: "INVALID_RESULT" });
  }
});

test("upcoming view failures expose fixed codes without account or balance diagnostics", () => {
  for (const error of ["MULTIPLE_ACCOUNT_LISTS", "NO_OUTGOING_PAYMENTS"]) {
    assert.deepEqual(validateReadResult({ ok: false, error, diagnostics: { account: "synthetic-private" },
      balance: "99999", html: "synthetic-private" }), { ok: false, error });
  }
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

test("an unrecognized list can return only copied, bounded structural counts", async () => {
  const diagnostics = domCounts({ cells: 10000, scan_limited: true });
  const input = { ok: false, error: "LIST_NOT_RECOGNIZED", diagnostics,
    raw_html: "<p>synthetic-private</p>", url: "https://example.test/synthetic-private" };
  const result = validateReadResult(input);
  assert.deepEqual(result, { ok: false, error: "LIST_NOT_RECOGNIZED", diagnostics });
  assert.notEqual(result.diagnostics, diagnostics);
  assert.doesNotMatch(JSON.stringify(result), /synthetic-private/);
  assert.deepEqual(await captureActiveSebTab(browser(undefined, input)), result);
  for (const error of ["UNSUPPORTED_PAGE", "UNSUPPORTED_VIEW", "UNSUPPORTED_FRAME", "READ_FAILED",
    "PERMISSION_DENIED", "NO_ACTIVE_TAB", "INVALID_RESULT", "synthetic-private"]) {
    assert.deepEqual(validateReadResult({ ok: false, error, diagnostics }),
      { ok: false, error: error === "synthetic-private" ? "READ_FAILED" : error });
  }
});

test("malformed or expanded failure diagnostics are discarded in full", () => {
  const mutations = [
    value => { value.html = "<img src=synthetic-private>"; },
    value => { value.url = "https://example.test/synthetic-private"; },
    value => { value.schema_version = "<script>synthetic-private</script>"; },
    value => { value.scan_limited = "https://example.test/synthetic-private"; },
    value => { delete value.iframes; },
    value => { value[Symbol("synthetic-private")] = "hidden"; },
    value => { Object.defineProperty(value, "hidden", { value: "synthetic-private" }); },
    value => { Object.defineProperty(value, "rows", { get() { throw new Error("must not read accessors"); } }); },
  ];
  for (const field of ["tables", "rows", "cells", "action_controls", "open_shadow_roots", "iframes"]) {
    for (const invalid of [-1, 10001, 1.5, NaN, Infinity, "12", null, true,
      "<img src=synthetic-private>", "https://example.test/synthetic-private"]) {
      mutations.push(value => { value[field] = invalid; });
    }
  }
  const invalidValues = [null, undefined, [], "synthetic-private", ...mutations.map(mutate => {
    const value = domCounts();
    mutate(value);
    return value;
  })];
  for (const diagnostics of invalidValues) {
    assert.deepEqual(validateReadResult({ ok: false, error: "LIST_NOT_RECOGNIZED", diagnostics }),
      { ok: false, error: "LIST_NOT_RECOGNIZED" });
  }
});

test("manifest keeps bank access transient and makes panel host access optional", async () => {
  const manifest = JSON.parse(await readFile(new URL("../manifest.json", import.meta.url), "utf8"));
  assert.equal(manifest.manifest_version, 3);
  assert.deepEqual(manifest.permissions, ["activeTab", "scripting", "storage"]);
  assert.deepEqual(manifest.optional_host_permissions, ["https://*/*"]);
  for (const field of ["host_permissions", "content_scripts", "background", "externally_connectable", "web_accessible_resources"]) {
    assert.ok(!Object.hasOwn(manifest, field), field);
  }
  assert.match(manifest.content_security_policy.extension_pages, /connect-src https:/);
  assert.doesNotMatch(manifest.content_security_policy.extension_pages, /unsafe-inline|unsafe-eval|http:/);
});

test("failure trace accepts only fixed event codes and bounded numbers or booleans",()=>{
  const trace={schema_version:"sundby-reader-trace-v1",source:"nordea",limited:false,events:[["table.header",0,3,1,2],["record.parse",true,false]]};
  assert.deepEqual(validateReadResult({ok:false,error:"LIST_NOT_RECOGNIZED",trace}).trace,trace);
  for(const events of [[["table.header","SYNTHETIC_PRIVATE"]],[["SYNTHETIC_PRIVATE",1]],[["table.row",100001]],Array.from({length:251},()=>["reader.exception"])]) {
    assert.equal(validateReadResult({ok:false,error:"LIST_NOT_RECOGNIZED",trace:{...trace,events}}).trace,undefined);
  }
});

function kivraDetail(reference="12345") {
  const value=sampleV2();
  Object.assign(value.observation,{schema_version:"sundby-provider-read-v1",source:"kivra",
    parser_version:"provider-dom-probe-v1",view_type:"invoices",evidence_scope:"kivra_invoices"});
  Object.assign(value.observation.records[0],{reference,date_kind:"invoice_due_date",currency:"SEK"});
  value.observation.diagnostics.layout="details";
  return value;
}

test("Kivra bulk combines only verified single detail records, never duplicates",()=>{
  const merged=mergeKivraDetails([kivraDetail("12345"),kivraDetail("67890"),sample()]);
  assert.equal(merged.ok,true);
  assert.equal(merged.observation.records.length,2);
  assert.equal(merged.observation.records[1].row_index,2);
  assert.equal(merged.observation.diagnostics.rejected_rows,1);
  assert.equal(merged.observation.coverage.state,"partial");
  assert.equal(mergeKivraDetails([kivraDetail(),kivraDetail()]).error,"KIVRA_DUPLICATE_TABS");
  assert.equal(mergeKivraDetails([sample()]).error,"KIVRA_NO_DETAIL_TABS");
});

test("bulk requests only Kivra permission, reads current-window main frames and removes temporary grant",async()=>{
  const calls=[];
  const api={permissions:{
    contains:async p=>{calls.push(["contains",p]);return false;},
    request:async p=>{calls.push(["request",p]);return true;},
    remove:async p=>{calls.push(["remove",p]);return true;}
  },tabs:{query:async q=>{calls.push(["query",q]);return [
    {id:1,url:"https://inbox.kivra.com/synthetic-a"},
    {id:2,url:"https://inbox.kivra.com/synthetic-b"},
    {id:3,url:"https://example.invalid/"},
    {id:4,url:"https://inbox.kivra.com/synthetic-c",pendingUrl:"https://example.invalid/"}
  ];}},scripting:{executeScript:async q=>{calls.push(["script",q]);return [{frameId:0,result:kivraDetail(String(q.target.tabId))}];}}};
  const result=await captureKivraTabs(api);
  assert.equal(result.ok,true);
  assert.equal(result.observation.records.length,2);
  assert.deepEqual(calls[1],["request",{origins:["https://inbox.kivra.com/*"]}]);
  assert.deepEqual(calls[2],["query",{currentWindow:true,url:"https://inbox.kivra.com/*"}]);
  assert.deepEqual(calls.filter(x=>x[0]==="script").map(x=>x[1].target),[{tabId:1,frameIds:[0]},{tabId:2,frameIds:[0]}]);
  assert.equal(calls.at(-1)[0],"remove");
  api.permissions.request=async()=>false;
  calls.length=0;
  assert.equal((await captureKivraTabs(api)).error,"PERMISSION_DENIED");
  assert.equal(calls.some(x=>x[0]==="script"),false);
});

test("SEB account picker binds the popup choice to its tab and original document", async () => {
  const url = "https://apps.seb.se/invented-route";
  const api = browser(url);
  // Independently invented popup-choice identifier, never a bank/session token.
  const token = "00000000-0000-4000-8000-000000000001";
  const injections = [];
  api.scripting.executeScript = async args => {
    injections.push(args);
    return [{frameId:0,documentId:"doc-42",result:args.files ?
        {ok:false,error:"CHOOSE_ACCOUNT_LIST",account_count:2,picker_token:token} : sampleV3()}];
  };
  const menu = await captureActiveSebTab(api);
  assert.deepEqual(menu, {ok:false,error:"CHOOSE_ACCOUNT_LIST",account_count:2});
  assert.equal((await captureActiveSebTab(api, 1)).ok, true);
  assert.deepEqual(injections[1].target, {tabId:42,documentIds:["doc-42"]});
  assert.deepEqual(injections[1].args, [token,1]);
  assert.equal((await captureActiveSebTab(api, 1)).error, "ACCOUNT_LIST_CHANGED");
  await captureActiveSebTab(api);
  api.tabs.query = async () => [{id:43,url}];
  assert.equal((await captureActiveSebTab(api, 0)).error, "ACCOUNT_LIST_CHANGED");
  assert.equal(injections.length, 3);
});
