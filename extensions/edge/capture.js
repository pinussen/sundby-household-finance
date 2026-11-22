// Bank access is granted by the user's click on the extension action, never by
// a background observer. Neither tab URLs nor raw browser errors leave here.
const ERRORS = new Set([
  "UNSUPPORTED_PAGE", "UNSUPPORTED_VIEW", "UNSUPPORTED_FRAME",
  "LIST_NOT_RECOGNIZED", "READ_FAILED", "PERMISSION_DENIED",
  "NO_ACTIVE_TAB", "INVALID_RESULT", "MULTIPLE_ACCOUNT_LISTS", "NO_OUTGOING_PAYMENTS",
]);
const CURRENCIES = new Set(["SEK", "EUR", "USD", "GBP", "NOK", "DKK"]);
const DATE_KINDS = new Set(["invoice_due_date", "bank_payment_date", "unknown"]);
const LAYOUTS = new Set(["table", "roles", "action_rows", "mixed"]);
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

function validDiagnostics(value) {
  return keysAre(value, ["layout", "recognized_rows", "rejected_rows", "has_iframes", "truncated"])
    && LAYOUTS.has(value.layout)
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

// The reader returns only the narrow probe schema. Reject accidental expansion
// (for example a diagnostic containing HTML or a tab URL) at the UI boundary.
export function validateReadResult(result) {
  const invalid = { ok: false, error: "INVALID_RESULT" };
  if (result?.ok === false) {
    const failure = { ok: false, error: ERRORS.has(result.error) ? result.error : "READ_FAILED" };
    if (failure.error === "LIST_NOT_RECOGNIZED") {
      const diagnostics = failureDiagnostics(result.diagnostics);
      if (diagnostics) failure.diagnostics = diagnostics;
    }
    return failure;
  }
  if (!keysAre(result, ["ok", "observation"]) || result.ok !== true) return invalid;
  const value = result.observation;
  const upcoming = value?.schema_version === "sundby-seb-read-v3";
  if (!keysAre(value, ["schema_version", "source", "parser_version", "observed_at",
    "view_type", "coverage", "records", "warnings", "diagnostics", ...(upcoming ? ["evidence_scope"] : [])])) return invalid;
  const legacy = value.schema_version === "sundby-seb-read-v1";
  if ((!legacy && !upcoming && value.schema_version !== "sundby-seb-read-v2") || value.source !== "seb"
    || value.parser_version !== (legacy ? "seb-dom-probe-v1" : upcoming ? "seb-dom-probe-v3" : "seb-dom-probe-v2")
    || value.view_type !== (upcoming ? "payments" : "unclassified")
    || (upcoming && value.evidence_scope !== "seb_upcoming_domestic")
    || typeof value.observed_at !== "string"
    || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/u.test(value.observed_at)
    || !Number.isFinite(Date.parse(value.observed_at))
    || new Date(value.observed_at).toISOString() !== value.observed_at) return invalid;
  if (!Array.isArray(value.records) || value.records.length < 1 || value.records.length > 200) return invalid;
  if (!keysAre(value.coverage, ["state", "rows_observed", "displayed_total", "pagination_state"])
    || value.coverage.state !== "partial" || value.coverage.rows_observed !== value.records.length
    || value.coverage.displayed_total !== null || value.coverage.pagination_state !== "unknown") return invalid;
  if (!validDiagnostics(value.diagnostics)
    || value.diagnostics.recognized_rows !== value.records.length) return invalid;
  if (!Array.isArray(value.warnings) || value.warnings.length > 30
    || !value.warnings.every((warning) => typeof warning === "string"
      && /^[A-Z][A-Z0-9_]{0,79}$/u.test(warning))) return invalid;
  for (const [index, row] of value.records.entries()) {
    const fields = ["row_index", "counterparty", "amount_minor", "currency", "displayed_date",
      "date_kind", "status_original", "payment_state", "source_record_id"];
    if (!legacy) fields.push("reference");
    if (!keysAre(row, fields)
      || row.row_index !== index + 1 || !textOrNull(row.counterparty, 200)
      || !validAmount(row.amount_minor) || (row.currency !== null && !CURRENCIES.has(row.currency))
      || !validDate(row.displayed_date) || !DATE_KINDS.has(row.date_kind)
      || (row.displayed_date === null && row.date_kind !== "unknown")
      || !textOrNull(row.status_original, 300)
      || row.payment_state !== (legacy ? "unknown" : upcoming ? "scheduled" : stateFromStatus(row.status_original))
      || (!legacy && !textOrNull(row.reference, 160))
      || row.source_record_id !== null) return invalid;
    // Upcoming payments derive their scheduled state from the explicitly
    // identified domestic view, never from a fabricated status-cell label.
    if (upcoming && (row.counterparty === null || row.amount_minor === null || row.amount_minor === "0"
      || row.displayed_date === null || row.date_kind !== "bank_payment_date"
      || row.status_original !== null)) return invalid;
  }
  return result;
}

function checkPage(rawUrl) {
  try {
    const url = new URL(rawUrl);
    if (url.origin !== "https://apps.seb.se" || url.username || url.password) return "UNSUPPORTED_PAGE";
    return null;
  } catch {
    return "UNSUPPORTED_PAGE";
  }
}

export async function captureActiveSebTab(api = globalThis.chrome) {
  if (!api?.tabs?.query || !api?.scripting?.executeScript) return { ok: false, error: "READ_FAILED" };
  try {
    const tabs = await api.tabs.query({ active: true, currentWindow: true });
    if (tabs.length !== 1 || !Number.isInteger(tabs[0]?.id) || tabs[0].id < 0) {
      return { ok: false, error: "NO_ACTIVE_TAB" };
    }
    const tab = tabs[0];
    const error = checkPage(tab.url);
    if (error) return { ok: false, error };
    if (tab.pendingUrl) return { ok: false, error: "READ_FAILED" };
    const results = await api.scripting.executeScript({
      target: { tabId: tab.id, frameIds: [0] },
      world: "ISOLATED",
      files: ["reader.js"],
    });
    // The reader repeats the origin check in the destination document. The
    // legacy parser stays on its exact route; other routes require the strict
    // upcoming-domestic DOM identity and its distinct v3 contract.
    if (!Array.isArray(results) || results.length !== 1 || results[0].frameId !== 0) {
      return { ok: false, error: "INVALID_RESULT" };
    }
    const result = validateReadResult(results[0].result);
    if (result.ok && result.observation.schema_version !== "sundby-seb-read-v3"
      && !/^\/cps\/payments\/payment-initiation\/?$/u.test(new URL(tab.url).pathname)) {
      return { ok: false, error: "INVALID_RESULT" };
    }
    return result;
  } catch {
    return { ok: false, error: "READ_FAILED" };
  }
}
