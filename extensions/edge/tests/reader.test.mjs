import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { JSDOM } from "jsdom";
import { validateReadResult } from "../capture.js";

// Every name, date, amount and identifier below was invented for these tests.
// No real banking page, screenshot, account, session or export supplied the fixtures.
const source = await readFile(new URL("../reader.js", import.meta.url), "utf8");
const page = "https://apps.seb.se/cps/payments/payment-initiation/";

function createDocument(html, url = page) {
  return new JSDOM(`<!doctype html><html><body>${html}</body></html>`, { url, runScripts: "outside-only" });
}

function probe(html, url = page) {
  const dom = createDocument(html, url);
  try {
    const result = JSON.parse(JSON.stringify(dom.window.eval(source)));
    if (result.ok) assert.equal(validateReadResult(result).ok, true, "reader success must pass the capture contract");
    return result;
  }
  finally { dom.window.close(); }
}

function table(rows, headers = ["Mottagare", "Förfallodatum", "Belopp (SEK)", "Status", "Åtgärder"]) {
  return `<table><thead><tr>${headers.map((heading) => `<th>${heading}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table>`;
}

function row(name = "Exempellunden Värme AB", date = "2028-02-29", amount = "1 234,56", status = "Avvaktar granskning") {
  return `<tr><td>${name}</td><td>${date}</td><td>${amount}</td><td>${status}</td><td><button>Visa</button><button>Ändra</button><button>Ta bort</button></td></tr>`;
}

function flex(name = "Demoljus El AB", date = "2028-04-12", amount = "92,07", actions = "<button>Visa</button>") {
  return `<div class="invented-row"><div>${name}</div><div>${date}</div><div>${amount}</div><div>${actions}</div></div>`;
}

test("semantic table returns only the approved observation fields", () => {
  const result = probe(table([row()]));
  assert.equal(result.ok, true);
  const observation = result.observation;
  assert.equal(observation.schema_version, "sundby-seb-read-v2");
  assert.equal(observation.parser_version, "seb-dom-probe-v2");
  assert.equal(observation.view_type, "unclassified");
  assert.deepEqual(observation.coverage, { state: "partial", rows_observed: 1, displayed_total: null, pagination_state: "unknown" });
  assert.deepEqual(observation.records[0], {
    row_index: 1,
    counterparty: "Exempellunden Värme AB",
    amount_minor: "123456",
    currency: "SEK",
    displayed_date: "2028-02-29",
    date_kind: "invoice_due_date",
    status_original: "Avvaktar granskning",
    payment_state: "unknown",
    reference: null,
    source_record_id: null,
  });
  assert.equal(observation.diagnostics.layout, "table");
  assert.ok(Number.isFinite(Date.parse(observation.observed_at)));
});

test("semantic ARIA rows retain column labels and bank payment date meaning", () => {
  const result = probe(`<div role="grid"><div role="row"><span role="columnheader">Mottagare</span><span role="columnheader">Betalningsdatum</span><span role="columnheader">Belopp</span><span role="columnheader">Valuta</span></div><div role="row"><span role="cell">Fiktiv Molntjänst AB</span><span role="cell">2027-03-11</span><span role="cell">12,34</span><span role="cell">EUR</span></div></div>`);
  assert.equal(result.ok, true);
  assert.equal(result.observation.diagnostics.layout, "roles");
  assert.equal(result.observation.records[0].date_kind, "bank_payment_date");
  assert.equal(result.observation.records[0].currency, "EUR");
});

test("explicit row status distinguishes unsigned, scheduled, completed and failed payments", () => {
  const examples = [
    ["Ej inlagd för betalning", "not_scheduled"],
    ["Ej signerad", "draft"], ["Osignerad", "draft"], ["Väntar på signering", "draft"], ["Att signera", "draft"],
    ["Signerad", "scheduled"], ["Signerad – väntar", "scheduled"], ["Signerad - väntar", "scheduled"],
    ["Godkänd för betalning", "scheduled"],
    ["Bokförd", "booked"], ["Betald", "booked"], ["Genomförd", "booked"], ["Utförd", "booked"],
    ["Misslyckad", "failed"], ["Avvisad", "failed"], ["Kunde inte genomföras", "failed"],
    ["Avbruten", "cancelled"], ["Makulerad", "cancelled"], ["Annullerad", "cancelled"],
  ];
  const result = probe(table(examples.map(([label]) => row("Fiktiv Statusmottagare AB", "2034-06-12", "427,12", label))));
  assert.equal(result.ok, true);
  assert.deepEqual(result.observation.records.map(item => [item.status_original, item.payment_state]), examples);
  const spaces = probe(table([row("Fiktiv Rad AB", "2034-06-12", "427,12", "  GODKÄND\u00a0 FÖR\n BETALNING ")]));
  assert.equal(spaces.observation.records[0].payment_state, "scheduled");
});

test("handled, unpaid, generic and negated status labels do not claim a payment outcome", () => {
  const labels = ["Obetald", "Behandlad", "Planerad", "Registrerad", "Godkänd", "Ej betald", "Inte bokförd",
    "Betald?", "Inte signerad ännu", "Genomförd delvis", "Signerad men stoppad", "Betald 2034-06-12"];
  const result = probe(table(labels.map(label => row("Fiktiv Kontroll AB", "2034-06-12", "427,12", label))));
  assert.ok(result.observation.records.every(item => item.payment_state === "unknown"));
  assert.deepEqual(result.observation.records.map(item => item.status_original), labels);
});

test("section headings, payee text, controls and hidden text cannot supply row payment status", () => {
  const result = probe(`<section><h2>Behandlade e-fakturor</h2><h3>Signerade betalningar</h3>${table([
    row("Betald", "2034-06-12", "427,12", "<button>Betald</button><span hidden>Bokförd</span>"),
    row("Signerad", "2034-06-12", "427,12", ""),
  ])}</section>`);
  assert.ok(result.observation.records.every(item => item.payment_state === "unknown" && item.status_original === null));
  const duplicate = probe(table([
    '<tr><td>Fiktiv Kontroll AB</td><td>2034-06-12</td><td>427,12</td><td>Betald</td><td>Betald</td></tr>',
  ], ["Mottagare", "Betaldatum", "Belopp (SEK)", "Status", "Betalningsstatus"]));
  assert.equal(duplicate.observation.records[0].payment_state, "unknown");
  assert.equal(duplicate.observation.records[0].status_original, null);
  assert.ok(duplicate.observation.warnings.includes("AMBIGUOUS_FIELDS"));
});

test("only explicitly labeled reference cells are captured, preserving leading zeros", () => {
  for (const label of ["OCR", "OCR-nummer", "Referens", "Fakturanummer", "Invoice number"]) {
    const result = probe(table([
      '<tr data-record-id="PRIVATE_ID_SENTINEL"><td>Fiktiv Referens AB</td><td>2034-06-12</td><td>427,12</td><td>000271-008<span hidden>PRIVATE_REFERENCE_SENTINEL</span><input value="PRIVATE_FORM_SENTINEL"></td></tr>',
    ], ["Mottagare", "Betaldatum", "Belopp (SEK)", label]));
    assert.equal(result.observation.records[0].reference, "000271-008");
    assert.equal(result.observation.records[0].source_record_id, null);
    assert.doesNotMatch(JSON.stringify(result), /PRIVATE_/u);
  }
  const unlabeled = probe(table([
    '<tr><td>Fiktiv Referens AB</td><td>2034-06-12</td><td>427,12</td><td>000271</td></tr>',
  ], ["Mottagare", "Betaldatum", "Belopp (SEK)", "Ej godkänd kolumn"]));
  assert.equal(unlabeled.observation.records[0].reference, null);
});

test("ambiguous, hidden or overlong reference values cannot become partial identities", () => {
  const multiple = probe(table([
    '<tr><td>Fiktiv Referens AB</td><td>2034-06-12</td><td>427,12</td><td>000271</td><td>INV-871</td></tr>',
  ], ["Mottagare", "Betaldatum", "Belopp (SEK)", "OCR", "Fakturanummer"]));
  assert.equal(multiple.observation.records[0].reference, null);
  assert.ok(multiple.observation.warnings.includes("AMBIGUOUS_FIELDS"));
  for (const reference of ['<span hidden>PRIVATE_REFERENCE_SENTINEL</span>', "0".repeat(161)]) {
    const result = probe(table([
      `<tr><td>Fiktiv Referens AB</td><td>2034-06-12</td><td>427,12</td><td>${reference}</td></tr>`,
    ], ["Mottagare", "Betaldatum", "Belopp (SEK)", "OCR"]));
    assert.equal(result.observation.records[0].reference, null);
  }
});

test("Betaldatum heading supplies payment date without detectable action controls", () => {
  for (const action of ["", "<example-action>Visa</example-action>"]) {
    const result = probe(`<table><thead><tr><th>Mottagare</th><th>Betaldatum</th><th>Belopp</th><th></th></tr></thead><tbody><tr><td>Påhittad Skogsservice AB</td><td>2032-06-18</td><td>847,29</td><td>${action}</td></tr></tbody></table>`);
    assert.equal(result.ok, true);
    assert.equal(result.observation.records.length, 1);
    assert.equal(result.observation.records[0].displayed_date, "2032-06-18");
    assert.equal(result.observation.records[0].date_kind, "bank_payment_date");
    assert.equal(result.observation.records[0].amount_minor, "84729");
    assert.equal(result.observation.records[0].currency, null);
    assert.equal(result.observation.records[0].payment_state, "unknown");
  }
});

test("THEAD selection cells and sortable button labels keep column positions", () => {
  const result = probe(`<table><thead><tr><td><input type="checkbox"></td><th><button><span>Mottagare</span></button></th><th><button>Betaldatum</button></th><th><button>Belopp (SEK)</button></th><td></td></tr></thead><tbody><tr><td><input type="checkbox" value="PRIVATE_SELECTION"></td><td>Fiktiv Maskinservice AB<button>PRIVATE_CONTROL_LABEL</button></td><td>2032-07-14</td><td>572,48</td><td><example-action>Visa</example-action></td></tr></tbody></table>`);
  assert.equal(result.ok, true);
  const observed = result.observation.records[0];
  assert.equal(observed.counterparty, "Fiktiv Maskinservice AB");
  assert.equal(observed.amount_minor, "57248");
  assert.equal(observed.displayed_date, "2032-07-14");
  assert.equal(observed.date_kind, "bank_payment_date");
  assert.equal(observed.currency, "SEK");
  assert.doesNotMatch(JSON.stringify(result), /PRIVATE_/u);
});

test("action rows handle wrapped payees, all three actions and Visa-only records", () => {
  const result = probe(`<section>${flex("<div>Fiktiva Fjärden</div><div>Vatten AB</div>", "2027-12-30", "2\u00a0345,67 SEK", "<button>Visa</button><button>Ändra</button><button>Ta bort</button>")}${flex("Demoviken Hyra AB")}</section>`);
  assert.equal(result.ok, true);
  assert.equal(result.observation.records.length, 2);
  assert.equal(result.observation.records[0].counterparty, "Fiktiva Fjärden Vatten AB");
  assert.equal(result.observation.records[0].amount_minor, "234567");
  assert.equal(result.observation.records[0].currency, "SEK");
  assert.equal(result.observation.records[1].currency, null);
  assert.ok(result.observation.records.every((entry) => entry.status_original === null && entry.payment_state === "unknown" && entry.date_kind === "unknown"));
  assert.ok(result.observation.warnings.includes("UNLABELED_ACTION_ROWS"));
});

test("plain row text remains bounded and invalid fallback fields stay unknown", () => {
  const result = probe(`<div>Exempelmoln AB 2028-01-11 12,34 SEK <button>Visa</button></div>${flex("Fiktiva Soluret AB", "2027-02-29", "12 34,56 SEK")}`);
  assert.equal(result.ok, true);
  assert.equal(result.observation.records.length, 2);
  assert.equal(result.observation.records[0].counterparty, "Exempelmoln AB");
  assert.equal(result.observation.records[0].amount_minor, "1234");
  assert.equal(result.observation.records[1].amount_minor, null);
  assert.equal(result.observation.records[1].displayed_date, null);
  assert.equal(result.observation.records[1].date_kind, "unknown");
});

test("keeps duplicate financial rows as distinct observed DOM rows", () => {
  const result = probe(table([row(), row()]));
  assert.equal(result.observation.records.length, 2);
  assert.deepEqual(result.observation.records.map((item) => item.row_index), [1, 2]);
  assert.equal(result.observation.records[0].amount_minor, result.observation.records[1].amount_minor);
  assert.equal(result.observation.records[0].source_record_id, null);
});

test("accepts generic Datum without inventing its meaning or currency", () => {
  const result = probe(table([row()], ["Mottagare", "Datum", "Belopp", "Status", "Åtgärder"]));
  assert.equal(result.observation.records[0].date_kind, "unknown");
  assert.equal(result.observation.records[0].currency, null);
  assert.ok(result.observation.warnings.includes("UNKNOWN_DATE_KIND"));
  assert.ok(result.observation.warnings.includes("CURRENCY_UNKNOWN"));
});

test("invalid dates and amounts become null without losing a recognizable row", () => {
  const result = probe(table([
    row("Syntetisk Tjänst Ett AB", "2027-02-29", "12 34,56"),
    row("Syntetisk Tjänst Två AB", "2028-04-31", "1,234"),
    row("Syntetisk Tjänst Tre AB", "2028-01-01", "1e4"),
  ]));
  assert.equal(result.ok, true);
  assert.equal(result.observation.records.length, 3);
  assert.equal(result.observation.records[0].displayed_date, null);
  assert.equal(result.observation.records[1].displayed_date, null);
  assert.ok(result.observation.records.every((entry) => entry.amount_minor === null));
  assert.ok(result.observation.warnings.includes("MISSING_OR_INVALID_FIELDS"));
});

test("amounts use exact bounded integer arithmetic", () => {
  const result = probe(table([
    row("Tal Ett AB", "2028-01-01", "90 071 992 547 409,91"),
    row("Tal Två AB", "2028-01-01", "−12,34"),
    row("Tal Tre AB", "2028-01-01", "92 233 720 368 547 758,07"),
    row("Tal Fyra AB", "2028-01-01", "92 233 720 368 547 758,08"),
    row("Tal Fem AB", "2028-01-01", "-0,00"),
  ]));
  assert.deepEqual(result.observation.records.map((entry) => entry.amount_minor), ["9007199254740991", null, "9223372036854775807", null, null]);
});

test("unsupported or conflicting explicit currency cannot imply hundredths", () => {
  const result = probe(table([
    row("Valuta Ett AB", "2028-01-01", "1 000,00 JPY"),
    row("Valuta Två AB", "2028-01-01", "1 000,00 EUR"),
  ]));
  assert.deepEqual(result.observation.records.map((entry) => [entry.amount_minor, entry.currency]), [[null, null], [null, null]]);
  assert.ok(result.observation.warnings.includes("UNSUPPORTED_CURRENCY"));
  assert.ok(result.observation.warnings.includes("AMBIGUOUS_FIELDS"));
});

test("kr does not choose one of the possible crown currencies", () => {
  const result = probe(flex("Påhittad Krona AB", "2028-01-01", "10,00 kr"));
  assert.equal(result.observation.records[0].amount_minor, "1000");
  assert.equal(result.observation.records[0].currency, null);
});

test("hidden fields, controls, inputs and hidden rows never enter approved text", () => {
  const result = probe(table([
    row('Exempelskog AB<span hidden>PRIVATE_HIDDEN_SENTINEL</span><span aria-hidden="true">PRIVATE_ARIA_SENTINEL</span><span style="display:none">PRIVATE_CSS_SENTINEL</span><input value="PRIVATE_INPUT_SENTINEL"><textarea>PRIVATE_TEXTAREA_SENTINEL</textarea><script>PRIVATE_SCRIPT_SENTINEL</script>', "2028-01-01", "100,00"),
    `<tr style="visibility:hidden"><td>PRIVATE_ROW_SENTINEL</td><td>2028-01-02</td><td>200,00</td><td>PRIVATE_STATUS_SENTINEL</td><td><button>Visa</button></td></tr>`,
    `<tr aria-hidden="true"><td>PRIVATE_ARIA_ROW</td><td>2028-01-02</td><td>200,00</td><td></td><td><button>Visa</button></td></tr>`,
  ]));
  assert.equal(result.observation.records.length, 1);
  assert.equal(result.observation.records[0].counterparty, "Exempelskog AB");
  assert.doesNotMatch(JSON.stringify(result), /PRIVATE_/u);
});

test("hidden header and data cells do not shift semantic indexes", () => {
  const result = probe(`<table><tr><th hidden>Extra</th><th>Mottagare</th><th>Datum</th><th>Belopp (SEK)</th></tr><tr><td hidden>DO_NOT_RETURN</td><td>Demostad AB</td><td>2028-01-12</td><td>75,00</td></tr></table>`);
  assert.equal(result.observation.records[0].counterparty, "Demostad AB");
  assert.equal(result.observation.records[0].amount_minor, "7500");
  assert.doesNotMatch(JSON.stringify(result), /DO_NOT_RETURN/u);
});

test("offscreen loaded nodes count, closed details and opacity-zero rows do not", () => {
  const result = probe(`<div style="position:absolute;left:-10000px">${flex()}</div><details>${flex("PRIVATE_CLOSED_DETAILS")}</details><div style="opacity:0">${flex("PRIVATE_TRANSPARENT")}</div>`);
  assert.equal(result.observation.records.length, 1);
  assert.doesNotMatch(JSON.stringify(result), /PRIVATE_/u);
});

test("rejects other origins and requires upcoming evidence on nonlegacy paths", () => {
  for (const [url, error] of [
    ["https://example.invalid/cps/payments/payment-initiation/", "UNSUPPORTED_PAGE"],
    ["http://apps.seb.se/cps/payments/payment-initiation/", "UNSUPPORTED_PAGE"],
    ["https://apps.seb.se.evil.invalid/cps/payments/payment-initiation/", "UNSUPPORTED_PAGE"],
  ]) {
    const result = probe(table([row()]), url);
    assert.deepEqual(result, { ok: false, error });
  }
  for (const url of ["https://apps.seb.se/cps/payments/payment-initiation/extra", "https://apps.seb.se/cps/payments/other/"]) {
    const result = probe(table([row("PRIVATE_UNSUPPORTED_ROW")]), url);
    assert.equal(result.ok, false);
    assert.equal(result.error, "LIST_NOT_RECOGNIZED");
    assert.doesNotMatch(JSON.stringify(result), /PRIVATE_|https:\/\//u);
  }
  assert.equal(probe(table([row()]), page.slice(0, -1)).ok, true);
});

test("never succeeds with an empty or unrelated payment page", () => {
  for (const html of ["", "<h1>Betalningar</h1><p>Inga tillgängliga rader</p>", "<p>Kontakt 2028-01-01 och 25,00 SEK</p><button>Visa</button>"]) {
    const result = probe(html);
    assert.equal(result.ok, false);
    assert.equal(result.error, "LIST_NOT_RECOGNIZED");
    assert.deepEqual(Object.keys(result.diagnostics).sort(), ["action_controls", "cells", "iframes", "open_shadow_roots", "rows", "scan_limited", "schema_version", "tables"]);
    assert.equal(result.diagnostics.schema_version, "sundby-dom-counts-v1");
  }
});

test("failure diagnostics expose only bounded structure counts including open components", () => {
  const dom = createDocument('<example-container data-value="PRIVATE_ATTRIBUTE"></example-container><iframe title="PRIVATE_FRAME"></iframe><input value="PRIVATE_VALUE"><button>PRIVATE_LABEL</button>', `${page}?session=PRIVATE_QUERY`);
  try {
    const host = dom.window.document.querySelector('example-container');
    host.attachShadow({ mode: 'open' }).innerHTML = table([]) + '<p>PRIVATE_SHADOW_FIELD</p>';
    const result = JSON.parse(JSON.stringify(dom.window.eval(source)));
    assert.equal(result.error, "LIST_NOT_RECOGNIZED");
    assert.deepEqual(result.diagnostics, {
      schema_version: "sundby-dom-counts-v1", tables: 1, rows: 1, cells: 5,
      action_controls: 1, open_shadow_roots: 1, iframes: 1, scan_limited: false,
    });
    assert.doesNotMatch(JSON.stringify(result), /PRIVATE_|session=|https?:/u);
  } finally { dom.window.close(); }
});

test("failure structure scan is bounded even when a page has many unrelated nodes", () => {
  const result = probe('<span></span>'.repeat(10005));
  assert.equal(result.error, "LIST_NOT_RECOGNIZED");
  assert.equal(result.diagnostics.scan_limited, true);
  for (const [name, value] of Object.entries(result.diagnostics)) {
    if (name !== 'schema_version' && name !== 'scan_limited') assert.ok(Number.isInteger(value) && value >= 0 && value <= 10000);
  }
});

test("one detached action group cannot combine multiple financial rows", () => {
  const result = probe(`<section><div><span>Demofirma Ett AB</span><span>2028-01-01</span><span>10,00</span></div><div><span>Demofirma Två AB</span><span>2028-01-02</span><span>20,00</span></div><div><button>Visa</button><button>Ändra</button></div></section>`);
  assert.equal(result.ok, false);
  assert.equal(result.error, "LIST_NOT_RECOGNIZED");
});

test("an outer action cannot recapture an already selected inner row", () => {
  const result = probe(`<div class="invented-list"><div class="invented-row"><span>Exempelvåg AB</span><span>2028-09-18</span><span>12,34 SEK</span><button>Visa</button></div><button>Ändra</button></div>`);
  assert.equal(result.ok, true);
  assert.equal(result.observation.records.length, 1);
  assert.equal(result.observation.records[0].amount_minor, "1234");
});

test("ambiguous multiple dates or amounts and duplicated controls are rejected", () => {
  for (const html of [
    `<section><span>Demorad AB</span><span>2028-01-01</span><span>2028-01-02</span><span>10,00</span><button>Visa</button></section>`,
    `<section><span>Demorad AB</span><span>2028-01-01</span><span>10,00</span><span>20,00</span><button>Visa</button></section>`,
    `<section><span>Demorad AB</span><span>2028-01-01</span><span>10,00</span><button>Visa</button><button>Visa</button></section>`,
  ]) assert.equal(probe(html).ok, false);
});

test("duplicate labelled columns become unknown instead of choosing a convenient value", () => {
  const result = probe(`<table><tr><th>Mottagare</th><th>Förfallodatum</th><th>Betalningsdatum</th><th>Belopp (SEK)</th></tr><tr><td>Syntetisk Dubbel AB</td><td>2028-01-01</td><td>2028-01-02</td><td>10,00</td></tr></table>`);
  assert.equal(result.ok, true);
  assert.equal(result.observation.records[0].displayed_date, null);
  assert.equal(result.observation.records[0].date_kind, "unknown");
  assert.ok(result.observation.warnings.includes("AMBIGUOUS_FIELDS"));
});

test("spanned or misaligned semantic rows fail closed and are not retried as flex rows", () => {
  const result = probe(table([
    row(),
    `<tr><td colspan="2">FELAKTIG_RAD</td><td>2028-01-01</td><td>10,00</td><td><button>Visa</button></td></tr>`,
  ]));
  assert.equal(result.observation.records.length, 1);
  assert.equal(result.observation.diagnostics.rejected_rows, 1);
  assert.doesNotMatch(JSON.stringify(result), /FELAKTIG_RAD/u);
});

test("mixed semantic and flex candidates return document order without duplicate capture", () => {
  const result = probe(flex("Första Exemplet AB") + table([row("Andra Exemplet AB")]));
  assert.equal(result.observation.diagnostics.layout, "mixed");
  assert.deepEqual(result.observation.records.map((entry) => entry.counterparty), ["Första Exemplet AB", "Andra Exemplet AB"]);
});

test("bounded output returns at most 200 rows and warns that it was truncated", () => {
  const result = probe(table(Array.from({ length: 205 }, (_, index) => row(`Demoleverantör ${index + 1}`))));
  assert.equal(result.ok, true);
  assert.equal(result.observation.records.length, 200);
  assert.equal(result.observation.coverage.rows_observed, 200);
  assert.equal(result.observation.diagnostics.recognized_rows, 200);
  assert.equal(result.observation.diagnostics.truncated, true);
  assert.ok(result.observation.warnings.includes("TRUNCATED"));
});

test("oversized approved fields are null, never silently truncated", () => {
  const result = probe(table([row("X".repeat(201))]));
  assert.equal(result.ok, true);
  assert.equal(result.observation.records[0].counterparty, null);
  assert.ok(result.observation.warnings.includes("FIELD_TOO_LONG"));
});

test("iframes are reported without accessing their documents", () => {
  const result = probe(table([row()]) + '<iframe title="Synthetic frame"></iframe>');
  assert.equal(result.observation.diagnostics.has_iframes, true);
  assert.ok(result.observation.warnings.includes("IFRAMES_IGNORED"));
});

test("the reader refuses execution inside a child frame", () => {
  const dom = createDocument("<iframe></iframe>");
  try {
    const result = dom.window.document.querySelector("iframe").contentWindow.eval(source);
    assert.equal(result.ok, false);
    assert.equal(result.error, "UNSUPPORTED_FRAME");
  } finally { dom.window.close(); }
});

test("side-effect traps verify no network, writes, sensitive getters or lasting globals", async () => {
  const dom = createDocument(table([row('Demo AB <a href="https://example.invalid/PRIVATE_LINK">Public name</a>')]) + '<input value="PRIVATE_INPUT"><div data-private="PRIVATE_ATTRIBUTE"></div>', `${page}?session=PRIVATE_SESSION#PRIVATE_FRAGMENT`);
  const { window } = dom;
  const forbidden = () => { throw new Error("Forbidden API accessed by reader"); };
  window.fetch = forbidden;
  window.XMLHttpRequest = forbidden;
  window.WebSocket = forbidden;
  window.navigator.sendBeacon = forbidden;
  window.HTMLElement.prototype.click = forbidden;
  Object.defineProperty(window.document, "cookie", { get: forbidden, set: forbidden });
  for (const property of ["localStorage", "sessionStorage"]) Object.defineProperty(window, property, { get: forbidden });
  Object.defineProperty(window.HTMLInputElement.prototype, "value", { get: forbidden, set: forbidden });
  Object.defineProperty(window.HTMLTextAreaElement.prototype, "value", { get: forbidden, set: forbidden });
  for (const property of ["innerHTML", "outerHTML"]) Object.defineProperty(window.Element.prototype, property, { get: forbidden, set: forbidden });
  const before = new Set(Reflect.ownKeys(window));
  const changes = [];
  const observer = new window.MutationObserver((entries) => changes.push(...entries));
  observer.observe(window.document, { subtree: true, childList: true, attributes: true, characterData: true });
  const result = JSON.parse(JSON.stringify(window.eval(source)));
  await Promise.resolve();
  observer.disconnect();
  assert.equal(result.ok, true);
  assert.deepEqual(changes, []);
  assert.deepEqual(Reflect.ownKeys(window).filter((key) => !before.has(key)), []);
  assert.doesNotMatch(JSON.stringify(result), /PRIVATE_|session=|https?:/u);
  dom.window.close();
});
