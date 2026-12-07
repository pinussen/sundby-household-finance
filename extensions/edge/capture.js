// Bank access is granted by the user's click on the extension action, never by
// a background observer. Neither tab URLs nor raw browser errors leave here.
const ERRORS = new Set([
  "UNSUPPORTED_PAGE", "UNSUPPORTED_VIEW", "UNSUPPORTED_FRAME",
  "LIST_NOT_RECOGNIZED", "READ_FAILED", "PERMISSION_DENIED",
  "ACCOUNT_LIST_CHANGED", "CHOOSE_ACCOUNT_LIST", "NO_ACTIVE_TAB", "INVALID_RESULT", "MULTIPLE_ACCOUNT_LISTS", "NO_OUTGOING_PAYMENTS", "OPEN_KIVRA_INVOICE", "KIVRA_DUPLICATE_TABS", "KIVRA_NO_DETAIL_TABS",
]);
const CURRENCIES = new Set(["SEK", "EUR", "USD", "GBP", "NOK", "DKK"]);
const DATE_KINDS = new Set(["invoice_due_date", "bank_payment_date", "unknown"]);
const LAYOUTS = new Set(["table", "roles", "action_rows", "mixed"]);
const PROVIDER_SCOPES = new Map([
  ["nordea_invoices", ["nordea", "invoices"]],
  ["nordea_payments", ["nordea", "payments"]],
  ["kivra_invoices", ["kivra", "invoices"]],
]);
const MAX_AMOUNT = 9223372036854775807n;
const FAILURE_COUNT_FIELDS = ["tables", "rows", "cells", "action_controls", "open_shadow_roots", "iframes"];
// Match only whole semantic status labels. A familiar word inside arbitrary
// bank text must not promote an invoice to a signed or completed payment.
const PAYMENT_STATUSES = new Map([
  ["ej inlagd för betalning", "not_scheduled"],
  ...["ej signerad", "osignerad", "väntar på signering", "att signera"].map(label => [label, "draft"]),
  ...["signerad", "signerad – väntar", "signerad - väntar", "godkänd för betalning"].map(label => [label, "scheduled"]),
  ...["bokförd", "betald", "genomförd", "utförd"].map(label => [label, "booked"]),
  ...["misslyckad", "avvisad", "kunde inte genomföras"].map(label => [label, "failed"]),
  ...["avbruten", "makulerad", "annullerad"].map(label => [label, "cancelled"]),
]);

function stateFromStatus(value) {
  return PAYMENT_STATUSES.get((value || "").replace(/\s+/gu, " ").trim().toLowerCase()) || "unknown";
}

function keysAre(value, names) {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    && Object.keys(value).length === names.length
    && names.every((name) => Object.hasOwn(value, name));
}

function textOrNull(value, max) {
  return value === null || (typeof value === "string" && value.trim().length > 0
    && value.length <= max && !/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/u.test(value));
}

function validDate(value) {
  if (value === null) return true;
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/u.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

function validAmount(value) {
  return value === null || (typeof value === "string"
    && /^(?:0|[1-9]\d{0,18})$/u.test(value) && BigInt(value) <= MAX_AMOUNT);
}

function validDiagnostics(value, provider = false) {
  return keysAre(value, ["layout", "recognized_rows", "rejected_rows", "has_iframes", "truncated"])
    && (LAYOUTS.has(value.layout) || (provider && value.layout === "details"))
    && Number.isInteger(value.recognized_rows) && value.recognized_rows >= 0
    && value.recognized_rows <= 200
    && Number.isInteger(value.rejected_rows) && value.rejected_rows >= 0
    && value.rejected_rows <= 100000
    && typeof value.has_iframes === "boolean" && typeof value.truncated === "boolean";
}

function failureDiagnostics(value) {
  const names = ["schema_version", ...FAILURE_COUNT_FIELDS, "scan_limited"];
  if (!keysAre(value, names) || Reflect.ownKeys(value).length !== names.length) return null;
  // Copy data properties only. No page-provided strings, accessors, or extra
  // properties may accompany these bounded structural counts into the popup.
  const clean = {};
  for (const name of names) {
    const descriptor = Object.getOwnPropertyDescriptor(value, name);
    if (!descriptor || !Object.hasOwn(descriptor, "value")) return null;
    clean[name] = descriptor.value;
  }
  if (clean.schema_version !== "sundby-dom-counts-v1" || typeof clean.scan_limited !== "boolean"
    || !FAILURE_COUNT_FIELDS.every(name => Number.isInteger(clean[name])
      && clean[name] >= 0 && clean[name] <= 10000)) return null;
  return clean;
}

const TRACE_CODES = new Set(["route.outgoing","page.structure","page.heading","nordea.tab","nordea.panel_mismatch","table.context","table.row","nordea.account_group","table.header","nordea.cell","nordea.columns","nordea.value","nordea.visual","nordea.value_node","kivra.summary_candidates","kivra.summary_element","kivra.summary_scope","kivra.list_structure","kivra.list_link","record.fields","record.parse","record.status","table.record","kivra.headings","kivra.sender","kivra.amount_date","kivra.summary_count","kivra.status_ocr_count","reader.exception","kivra.fail.duplicate_details","kivra.fail.unique_headings","kivra.fail.detail_container","kivra.fail.common_scope","kivra.fail.title_shape","kivra.fail.sender_shape","kivra.fail.sender_received","kivra.fail.amount_heading_count","kivra.fail.amount_date_parse","kivra.fail.summary_count","kivra.fail.status_ocr_count","kivra.fail.status_pair","kivra.fail.ocr_pair"]);
export function cleanFailureTrace(value) {
  if (!keysAre(value, ["schema_version","source","limited","events"])
      || value.schema_version !== "sundby-reader-trace-v1"
      || !["nordea","kivra","unknown"].includes(value.source)
      || typeof value.limited !== "boolean" || !Array.isArray(value.events) || value.events.length > 250) return null;
  const events = [];
  for (const event of value.events) {
    if (!Array.isArray(event) || event.length < 1 || event.length > 18 || !TRACE_CODES.has(event[0])
        || event.slice(1).some(x => typeof x !== "boolean" && (!Number.isSafeInteger(x) || x < 0 || x > 100000))) return null;
    events.push([...event]);
  }
  return {schema_version:"sundby-reader-trace-v1",source:value.source,limited:value.limited,events};
}

// The reader returns only the narrow probe schema. Reject accidental expansion
// (for example a diagnostic containing HTML or a tab URL) at the UI boundary.
export function validateReadResult(result) {
  const invalid = { ok: false, error: "INVALID_RESULT" };
  if (result?.ok === false) {
    const failure = { ok: false, error: ERRORS.has(result.error) ? result.error : "READ_FAILED" };
    if (failure.error === "CHOOSE_ACCOUNT_LIST") {
      if (!Number.isInteger(result.account_count) || result.account_count < 2 || result.account_count > 25) return invalid;
      failure.account_count = result.account_count;
    }
    if (failure.error === "LIST_NOT_RECOGNIZED") {
      if (["columns","group","group_size","withdrawals"].includes(result.account_step)) failure.account_step = result.account_step;
      const diagnostics = failureDiagnostics(result.diagnostics);
      if (diagnostics) failure.diagnostics = diagnostics;
    }
    const trace = cleanFailureTrace(result.trace);
    if (trace) failure.trace = trace;
    return failure;
  }
  if (!keysAre(result, ["ok", "observation"]) || result.ok !== true) return invalid;
  const value = result.observation;
  const upcoming = value?.schema_version === "sundby-seb-read-v3";
  const provider = value?.schema_version === "sundby-provider-read-v1";
  if (!keysAre(value, ["schema_version", "source", "parser_version", "observed_at",
    "view_type", "coverage", "records", "warnings", "diagnostics", ...(upcoming || provider ? ["evidence_scope"] : [])])) return invalid;
  const legacy = value.schema_version === "sundby-seb-read-v1";
  if (provider) {
    const expected = PROVIDER_SCOPES.get(value.evidence_scope);
    if (!expected || value.source !== expected[0] || value.view_type !== expected[1]
      || value.parser_version !== "provider-dom-probe-v1"
      || (value.diagnostics?.layout === "details" && value.source !== "kivra")) return invalid;
  } else if ((!legacy && !upcoming && value.schema_version !== "sundby-seb-read-v2") || value.source !== "seb"
    || value.parser_version !== (legacy ? "seb-dom-probe-v1" : upcoming ? "seb-dom-probe-v3" : "seb-dom-probe-v2")
    || value.view_type !== (upcoming ? "payments" : "unclassified")
    || (upcoming && !["seb_upcoming_domestic", "seb_account_upcoming"].includes(value.evidence_scope))) return invalid;
  if (typeof value.observed_at !== "string"
    || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/u.test(value.observed_at)
    || !Number.isFinite(Date.parse(value.observed_at))
    || new Date(value.observed_at).toISOString() !== value.observed_at) return invalid;
  if (!Array.isArray(value.records) || value.records.length < 1 || value.records.length > 200) return invalid;
  if (!keysAre(value.coverage, ["state", "rows_observed", "displayed_total", "pagination_state"])
    || value.coverage.state !== "partial" || value.coverage.rows_observed !== value.records.length
    || value.coverage.displayed_total !== null || value.coverage.pagination_state !== "unknown") return invalid;
  if (!validDiagnostics(value.diagnostics, provider)
    || value.diagnostics.recognized_rows !== value.records.length) return invalid;
  if (!Array.isArray(value.warnings) || value.warnings.length > 30
    || !value.warnings.every((warning) => typeof warning === "string"
      && /^[A-Z][A-Z0-9_]{0,79}$/u.test(warning))) return invalid;
  for (const [index, row] of value.records.entries()) {
    const fields = ["row_index", "counterparty", "amount_minor", "currency", "displayed_date",
      "date_kind", "status_original", "payment_state", "source_record_id"];
    if (!legacy) fields.push("reference");
    const providerPayment = provider && value.view_type === "payments";
    const providerStatus = typeof row?.status_original === "string" ? row.status_original : "";
    const providerState = providerPayment
      ? (new Map([
        ["schemalagd", "scheduled"], ["kommande", "scheduled"], ["inlagd för betalning", "scheduled"],
        ["osignerade", "draft"], ["förberedd – ej signerad", "draft"], ["förberedd - ej signerad", "draft"],
        ["avvisade", "failed"]
      ]).get(providerStatus.replace(/\s+/gu, " ").trim().toLowerCase()) || stateFromStatus(providerStatus))
      : "unknown";
    if (!keysAre(row, fields)
      || row.row_index !== index + 1 || !textOrNull(row.counterparty, 200)
      || !validAmount(row.amount_minor) || (row.currency !== null && !CURRENCIES.has(row.currency))
      || !validDate(row.displayed_date) || !DATE_KINDS.has(row.date_kind)
      || (row.displayed_date === null && row.date_kind !== "unknown")
      || !textOrNull(row.status_original, 300)
      || row.payment_state !== (provider ? providerState : legacy ? "unknown" : upcoming ? "scheduled" : stateFromStatus(row.status_original))
      || (!legacy && !textOrNull(row.reference, 160))
      || row.source_record_id !== null) return invalid;
    // Upcoming payments derive their scheduled state from the explicitly
    // identified domestic view, never from a fabricated status-cell label.
    if (upcoming && (row.counterparty === null || row.amount_minor === null || row.amount_minor === "0"
      || row.displayed_date === null || row.date_kind !== "bank_payment_date"
      || row.status_original !== null)) return invalid;
    if (provider && (row.counterparty === null || row.amount_minor === null || row.amount_minor === "0"
      || row.displayed_date === null || row.date_kind === "unknown"
      || (providerPayment && (providerState === "unknown" || row.status_original === null
        || row.date_kind !== "bank_payment_date")))) return invalid;
  }
  return result;
}

export function sourceForUrl(rawUrl) {
  try {
    const url = new URL(rawUrl);
    if (url.username || url.password) return null;
    return ({
      "https://apps.seb.se": "seb",
      "https://netbank.nordea.se": "nordea",
      "https://inbox.kivra.com": "kivra",
    })[url.origin] || null;
  } catch {
    return null;
  }
}

let pendingPicker = null;

export async function captureActiveTab(api = globalThis.chrome, accountIndex = null) {
  const previous = pendingPicker;
  pendingPicker = null;
  if (!api?.tabs?.query || !api?.scripting?.executeScript) return { ok: false, error: "READ_FAILED" };
  try {
    const tabs = await api.tabs.query({ active: true, currentWindow: true });
    if (tabs.length !== 1 || !Number.isInteger(tabs[0]?.id) || tabs[0].id < 0) {
      return { ok: false, error: "NO_ACTIVE_TAB" };
    }
    const tab = tabs[0];
    const source = sourceForUrl(tab.url);
    if (!source) return { ok: false, error: "UNSUPPORTED_PAGE" };
    if (tab.pendingUrl) return { ok: false, error: "READ_FAILED" };
    let injection = {
      target: { tabId: tab.id, frameIds: [0] },
      world: "ISOLATED",
      files: [source === "seb" ? "reader.js" : "provider-reader.js"],
    };
    if (accountIndex !== null) {
      if (!previous || source !== "seb" || previous.tabId !== tab.id || !Number.isInteger(accountIndex)
          || accountIndex < 0 || accountIndex >= previous.count) return {ok:false,error:"ACCOUNT_LIST_CHANGED"};
      injection = {
        target: {tabId:tab.id, documentIds:[previous.documentId]}, world:"ISOLATED",
        args:[previous.token, accountIndex],
        func: (token, index) => {
          const menu = globalThis.sundbySebPicker;
          if (!menu || menu.token !== token || Date.now() - menu.created > 120000)
            return {ok:false,error:"ACCOUNT_LIST_CHANGED"};
          delete globalThis.sundbySebPicker;
          return menu.read({headers:menu.headers,index});
        },
      };
    }
    const results = await api.scripting.executeScript(injection);
    // The reader repeats the origin check in the destination document. The
    // legacy parser stays on its exact route; other routes require the strict
    // upcoming-domestic DOM identity and its distinct v3 contract.
    if (!Array.isArray(results) || results.length !== 1 || results[0].frameId !== 0) {
      return { ok: false, error: "INVALID_RESULT" };
    }
    const result = validateReadResult(results[0].result);
    if (result.error === "CHOOSE_ACCOUNT_LIST") {
      const {documentId, result:raw} = results[0];
      if (source !== "seb" || accountIndex !== null || !documentId ||
          !/^[0-9a-f-]{36}$/iu.test(raw.picker_token)) return {ok:false,error:"INVALID_RESULT"};
      pendingPicker = {tabId:tab.id, documentId, token:raw.picker_token, count:result.account_count};
    }
    if (!result.ok && result.trace && result.trace.source !== source) delete result.trace;
    if (result.ok && result.observation.source !== source) return { ok: false, error: "INVALID_RESULT" };
    if (result.ok && source === "seb" && result.observation.schema_version !== "sundby-seb-read-v3"
      && !/^\/cps\/payments\/payment-initiation\/?$/u.test(new URL(tab.url).pathname)) {
      return { ok: false, error: "INVALID_RESULT" };
    }
    return result;
  } catch {
    return { ok: false, error: "READ_FAILED" };
  }
}

// Existing clients/tests keep their entry point; dispatch is still origin-bound.
export const captureActiveSebTab = captureActiveTab;

const KIVRA_ORIGIN = "https://inbox.kivra.com/*";
export function mergeKivraDetails(results, truncated = false) {
  const details = [], identities = new Set();
  let rejected = 0;
  for (const raw of results) {
    const result = validateReadResult(raw);
    if (!result.ok || result.observation.source !== "kivra"
        || result.observation.evidence_scope !== "kivra_invoices"
        || result.observation.diagnostics.layout !== "details"
        || result.observation.records.length !== 1
        || result.observation.records[0].date_kind !== "invoice_due_date") {
      rejected++;
      continue;
    }
    const row = result.observation.records[0];
    const key = JSON.stringify([row.counterparty.normalize("NFKC").trim().toLowerCase(),
      row.amount_minor,row.currency,row.displayed_date,row.reference]);
    // With no stable document ID, equal visible rows across multiple tabs
    // could be the same invoice twice. Require a manual distinction rather
    // than silently collapsing or importing a duplicate.
    if (identities.has(key)) return {ok:false,error:"KIVRA_DUPLICATE_TABS"};
    identities.add(key);
    details.push(result.observation);
  }
  if (!details.length) return results.map(validateReadResult).find(x=>!x.ok && x.trace?.source==="kivra")
    || {ok:false,error:"KIVRA_NO_DETAIL_TABS"};
  const records = details.map((o,index)=>({...o.records[0],row_index:index+1}));
  return validateReadResult({ok:true,observation:{
    schema_version:"sundby-provider-read-v1",parser_version:"provider-dom-probe-v1",source:"kivra",
    evidence_scope:"kivra_invoices",view_type:"invoices",
    observed_at:details.map(o=>o.observed_at).sort().at(-1),
    coverage:{state:"partial",rows_observed:records.length,displayed_total:null,pagination_state:"unknown"},
    records, warnings:[...new Set(["PARTIAL_COVERAGE","KIVRA_OPEN_TABS",
      ...(rejected?["ROWS_REJECTED"]:[]),...(truncated?["TRUNCATED"]:[])])],
    diagnostics:{layout:"details",recognized_rows:records.length,rejected_rows:rejected,
      has_iframes:details.some(o=>o.diagnostics.has_iframes),truncated}
  }});
}

// Explicit button gesture only. No navigation, page clicks, background
// observer, other-window scanning, or upload. The existing detail parser
// independently verifies every document and its origin.
export async function captureKivraTabs(api=globalThis.chrome) {
  const grant={origins:[KIVRA_ORIGIN]};
  if (!api?.permissions?.request || !api?.permissions?.contains || !api?.permissions?.remove
      || !api?.tabs?.query || !api?.scripting?.executeScript) return {ok:false,error:"READ_FAILED"};
  let temporary=false;
  try {
    // Invoke request before the first await to preserve the user gesture.
    const prior=api.permissions.contains(grant);
    const request=api.permissions.request(grant);
    const [had,allowed]=await Promise.all([prior,request]);
    if (!allowed) return {ok:false,error:"PERMISSION_DENIED"};
    temporary=!had;
    const tabs=await api.tabs.query({currentWindow:true,url:KIVRA_ORIGIN});
    const candidates=tabs.filter(t=>Number.isInteger(t.id) && t.id>=0 && !t.pendingUrl
      && sourceForUrl(t.url)==="kivra");
    const limit=40, results=[];
    for (const tab of candidates.slice(0,limit)) {
      try {
        const result=await api.scripting.executeScript({target:{tabId:tab.id,frameIds:[0]},
          world:"ISOLATED",files:["provider-reader.js"]});
        results.push(Array.isArray(result) && result.length===1 && result[0].frameId===0
          ? result[0].result : {ok:false,error:"INVALID_RESULT"});
      } catch { results.push({ok:false,error:"READ_FAILED"}); }
    }
    return mergeKivraDetails(results,candidates.length>limit);
  } catch { return {ok:false,error:"READ_FAILED"}; }
  finally { if(temporary) { try { await api.permissions.remove(grant); } catch {} } }
}
