import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { JSDOM } from "jsdom";
import { validateReadResult } from "../capture.js";

// Independently invented fixtures. The route is deliberately fictitious:
// upcoming recognition must depend on page semantics, not a guessed bank URL.
const reader = await readFile(new URL("../reader.js", import.meta.url), "utf8");
const path = "https://apps.seb.se/invented-reader-fixture/";
const headers = ["Datum", "Text/mottagare", "Belopp", "Saldo", "Mer"];
const head = () => `<tr>${headers.map(label => `<th>${label}</th>`).join("")}</tr>`;
const bankRow = (name = "Fiktiv Björkdunge Tjänst", amount = "-427,19", day = "2039-02-17") =>
  `<tr><td>${day}</td><td>${name}</td><td>${amount}</td><td data-never-read>PRIVATE_BALANCE_SENTINEL</td><td><button>Mer</button></td></tr>`;
const table = (rows = [bankRow()]) => `<table><thead>${head()}</thead><tbody>${rows.join("")}</tbody></table>`;
const tabs = `<div role="tablist"><button role="tab" id="invented-domestic" aria-selected="true" aria-controls="invented-panel">Inrikes</button><button role="tab" aria-selected="false">Utlands</button></div>`;
const view = (body = table()) => `<main><h1>Kommande transaktioner</h1>${tabs}<section role="tabpanel" id="invented-panel"><h2 data-never-read>PRIVATE_ACCOUNT_HEADING_SENTINEL</h2>${body}</section></main>`;

function create(html, url = path) {
  return new JSDOM(`<!doctype html><html><body>${html}</body></html>`, { url, runScripts: "outside-only" });
}

function read(dom) {
  const result = JSON.parse(JSON.stringify(dom.window.eval(reader)));
  if (result.ok) assert.equal(validateReadResult(result).ok, true, "reader output must pass capture validation");
  return result;
}

function probe(html, url = path) {
  const dom = create(html, url);
  try { return read(dom); } finally { dom.window.close(); }
}

function forbiddenText(root) {
  for (const node of root.childNodes) {
    if (node.nodeType === 3) Object.defineProperty(node, "nodeValue", { get() { throw new Error("forbidden private text"); } });
    else forbiddenText(node);
  }
}

test("upcoming page context identifies scheduled negative outgoings without reading balance or account names", () => {
  const dom = create(view(table([
    bankRow("Fiktiv Räkning AB", "-427,19"), bankRow("Fiktiv Låneavgift", "−1 082,07 SEK"),
    bankRow("Fiktiv Inkomst", "+9 100,00"), bankRow("Fiktiv Nollrad", "−0,00"),
  ])));
  try {
    for (const node of dom.window.document.querySelectorAll("[data-never-read]")) forbiddenText(node);
    dom.window.fetch = () => { throw new Error("no network"); };
    dom.window.HTMLElement.prototype.click = () => { throw new Error("no bank action"); };
    const result = read(dom);
    assert.equal(result.ok, true);
    const value = result.observation;
    assert.equal(value.schema_version, "sundby-seb-read-v3");
    assert.equal(value.parser_version, "seb-dom-probe-v3");
    assert.equal(value.view_type, "payments");
    assert.equal(value.evidence_scope, "seb_upcoming_domestic");
    assert.deepEqual(value.records.map(row => [row.counterparty, row.amount_minor, row.currency]), [
      ["Fiktiv Räkning AB", "42719", null], ["Fiktiv Låneavgift", "108207", "SEK"],
    ]);
    assert.ok(value.records.every(row => row.payment_state === "scheduled" && row.status_original === null
      && row.reference === null && row.source_record_id === null && row.date_kind === "bank_payment_date"));
    assert.ok(value.warnings.includes("INCOMING_OR_ZERO_IGNORED"));
    assert.equal(value.coverage.state, "partial");
    assert.doesNotMatch(JSON.stringify(result), /PRIVATE_|invented-reader-fixture|https:\/\//u);
  } finally { dom.window.close(); }
});

test("positive, zero and empty lists never produce outgoing payment rows", () => {
  for (const rows of [[], [bankRow("Fiktiv Inkomst", "427,19")], [bankRow("Fiktiv Nollrad", "0,00")]]) {
    assert.deepEqual(probe(view(table(rows))), { ok: false, error: "NO_OUTGOING_PAYMENTS" });
  }
});

test("signed amounts keep exact integer precision and reject malformed or unsupported values", () => {
  const result = probe(view(table([
    bankRow("Fiktivt Maxbelopp", "−92 233 720 368 547 758,07"),
    bankRow("Fiktiv Prefixvaluta", "SEK -14,01"),
    bankRow("Fiktivt För Stort", "-92 233 720 368 547 758,08"),
    bankRow("Fiktivt Felgrupperat", "-1 23,45"),
    bankRow("Fiktiv Annan Valuta", "-12,00 JPY"),
    bankRow("Fiktivt Tomt Datum", "-12,00", ""),
    bankRow("Fiktivt Dubbelt Tecken", "-+100,00"),
    bankRow("Fiktivt Dubbelt Minustecken", "--100,00"),
    bankRow("Fiktivt Valutatecken", "-SEK +100,00"),
  ])));
  assert.equal(result.ok, true);
  assert.deepEqual(result.observation.records.map(row => row.amount_minor), ["9223372036854775807", "1401"]);
  assert.equal(result.observation.diagnostics.rejected_rows, 7);
  assert.ok(result.observation.warnings.includes("ROWS_REJECTED"));
});

test("history, inactive domestic tabs and incomplete column evidence fail before row extraction", () => {
  const variants = [
    view().replace("Kommande transaktioner", "Betalningshistorik"),
    view().replace('aria-selected="true"', 'aria-selected="false"'),
    view().replace('aria-selected="false"', 'aria-selected="true"'),
    view().replace('role="tab"', 'role="button"'),
    view().replace("<th>Saldo</th>", "<th>Annan kolumn</th>"),
    view().replace("<h1>", "<h2>").replace("</h1>", "</h2>"),
    view().replace('aria-controls="invented-panel"', 'aria-controls="missing-panel"'),
  ];
  for (const html of variants) {
    const result = probe(html);
    assert.equal(result.ok, false);
    assert.equal(result.error, "LIST_NOT_RECOGNIZED");
    assert.equal(result.diagnostics.schema_version, "sundby-dom-counts-v1");
    assert.doesNotMatch(JSON.stringify(result), /PRIVATE_/u);
  }
});

test("two visible account lists or repeated full headers stop the entire read", () => {
  for (const body of [table() + table(), `<table><tbody>${head()}${bankRow()}${head()}${bankRow()}</tbody></table>`]) {
    const dom = create(view(body));
    try {
      for (const cell of dom.window.document.querySelectorAll("td")) forbiddenText(cell);
      const result = read(dom);
      assert.equal(result.error, dom.window.document.querySelectorAll("table").length === 2 ? "CHOOSE_ACCOUNT_LIST" : "MULTIPLE_ACCOUNT_LISTS");
    } finally { dom.window.close(); }
  }
});

test("a bounded header-read failure cannot hide a second account list", () => {
  for (const second of [
    table().replace("<th>Datum</th>", `<th>Datum${"<span></span>".repeat(260)}</th>`),
    table().replace("<th>Datum</th>", `<th>Datum${"x".repeat(100)}</th>`),
  ]) {
    const dom = create(view(table() + second));
    try {
      for (const cell of dom.window.document.querySelectorAll("td")) forbiddenText(cell);
      const result = read(dom);
      assert.equal(result.ok, false);
      assert.equal(result.error, "LIST_NOT_RECOGNIZED");
      assert.equal(result.diagnostics.scan_limited, false);
      assert.doesNotMatch(JSON.stringify(result), /PRIVATE_/u);
    } finally { dom.window.close(); }
  }
});

test("the selected visible tabpanel excludes hidden domestic lists and unrelated history", () => {
  const html = view(table() + `<section hidden>${table()}</section>`)
    + `<section role="tabpanel" aria-hidden="true">${table()}</section>`
    + `<section>${table([bankRow("Unrelated History", "-1,00")])}</section>`;
  const result = probe(html);
  assert.equal(result.ok, true);
  assert.equal(result.observation.records.length, 1);
  assert.equal(result.observation.records[0].counterparty, "Fiktiv Björkdunge Tjänst");
});

test("a simple explicit tab strip can share one page region without guessed class names", () => {
  const html = view().replace(' aria-controls="invented-panel"', '').replace(' id="invented-domestic"', '');
  assert.equal(probe(html).ok, true);
});

test("native rows across open roots and assigned slots retain view and column boundaries", () => {
  const dom = create('<invented-app></invented-app>');
  try {
    const host = dom.window.document.querySelector("invented-app");
    const root = host.attachShadow({ mode: "open" });
    root.innerHTML = `<main><invented-heading role="heading" aria-level="1"></invented-heading>
      <div role="tablist"><invented-tab role="tab" aria-selected="true" aria-controls="invented-panel"></invented-tab></div>
      <section role="tabpanel" id="invented-panel"><slot name="account-list"></slot></section></main>`;
    root.querySelector("invented-heading").attachShadow({ mode: "open" }).innerHTML = "<h1>Kommande transaktioner</h1>";
    root.querySelector("invented-tab").attachShadow({ mode: "open" }).innerHTML = '<button role="tab" aria-selected="true">Inrikes</button>';
    host.innerHTML = '<invented-list slot="account-list"></invented-list>';
    const listRoot = host.querySelector("invented-list").attachShadow({ mode: "open" });
    listRoot.innerHTML = table([bankRow("Fiktiv Skuggrad", "−784,02")]);
    for (const cell of listRoot.querySelectorAll("[data-never-read]")) forbiddenText(cell);
    const result = read(dom);
    assert.equal(result.ok, true);
    assert.equal(result.observation.records[0].amount_minor, "78402");
    assert.equal(result.observation.records[0].counterparty, "Fiktiv Skuggrad");
  } finally { dom.window.close(); }
});

test("ARIA-only table and duplicate semantic wrappers still represent one set of five columns", () => {
  const html = `<div role="grid"><div role="row">${headers.map(label => `<span role="columnheader"><span role="columnheader">${label}</span></span>`).join("")}</div>
    <div role="row"><span role="cell">2039-02-17</span><span role="cell">Fiktiv Rollrad</span><span role="cell">−68,09</span><span role="cell" data-never-read>PRIVATE_BALANCE_SENTINEL</span><span role="cell"><button>Mer</button></span></div></div>`;
  const dom = create(view(html));
  try {
    for (const node of dom.window.document.querySelectorAll("[data-never-read]")) forbiddenText(node);
    const result = read(dom);
    assert.equal(result.ok, true);
    assert.equal(result.observation.diagnostics.layout, "roles");
    assert.equal(result.observation.records[0].amount_minor, "6809");
  } finally { dom.window.close(); }
});

test("explicit column and row roles can work without a table or grid role", () => {
  const html = `<invented-list><invented-header>${headers.map(label => `<span role="columnheader">${label}</span>`).join("")}</invented-header>
    <invented-body><div role="row"><span role="cell">2039-02-17</span><span role="cell">Fiktiv Komponentrad</span><span role="cell">-31,42</span><span role="cell" data-never-read>PRIVATE_BALANCE_SENTINEL</span><span role="cell"><button>Mer</button></span></div></invented-body></invented-list>`;
  const dom = create(view(html));
  try {
    for (const node of dom.window.document.querySelectorAll("[data-never-read]")) forbiddenText(node);
    const result = read(dom);
    assert.equal(result.ok, true);
    assert.equal(result.observation.records[0].amount_minor, "3142");
  } finally { dom.window.close(); }
});

test("unmarked five-branch layouts are not guessed from whole rows containing balances", () => {
  const raw = `<div>${headers.map(label => `<span>${label}</span>`).join("")}</div><div>${Array.from({ length: 5 }, () =>
    '<div data-never-read>2039-02-17 Fiktiv Rad -12,00 PRIVATE_BALANCE_SENTINEL Mer</div>').join("")}</div>`;
  const dom = create(view(raw));
  try {
    for (const node of dom.window.document.querySelectorAll("[data-never-read]")) forbiddenText(node);
    const result = read(dom);
    assert.equal(result.ok, false);
    assert.equal(result.error, "LIST_NOT_RECOGNIZED");
  } finally { dom.window.close(); }
});

test("an incomplete tree cannot certify that only one account block exists", () => {
  const result = probe(view() + "<span></span>".repeat(10005));
  assert.equal(result.ok, false);
  assert.equal(result.error, "LIST_NOT_RECOGNIZED");
  assert.equal(result.diagnostics.scan_limited, true);
});

test("all account headers are counted before the 200-row output cap", () => {
  const many = Array.from({ length: 205 }, (_, index) => bankRow(`Fiktiv Utgift ${index + 1}`));
  const limited = probe(view(table(many)));
  assert.equal(limited.ok, true);
  assert.equal(limited.observation.records.length, 200);
  assert.equal(limited.observation.diagnostics.truncated, true);
  assert.equal(probe(view(table(many) + table())).account_count, 2);
});

test("legacy payment initiation remains v2 without the explicit upcoming heading", () => {
  const html = `<h1>Betala och överföra</h1><table><tr><th>Mottagare</th><th>Betaldatum</th><th>Belopp</th></tr><tr><td>Fiktiv Legacyrad</td><td>2039-02-17</td><td>427,19</td></tr></table>`;
  const result = probe(html, "https://apps.seb.se/cps/payments/payment-initiation/");
  assert.equal(result.ok, true);
  assert.equal(result.observation.schema_version, "sundby-seb-read-v2");
  assert.ok(result.observation.records.every(row => row.payment_state === "unknown"));
  assert.ok(!Object.hasOwn(result.observation, "evidence_scope"));
});

test("SPA upcoming view on legacy path must meet v3 context and never fall back to invoice interpretation", () => {
  const legacyPath = "https://apps.seb.se/cps/payments/payment-initiation/";
  const result = probe(view(), legacyPath);
  assert.equal(result.ok, true);
  assert.equal(result.observation.schema_version, "sundby-seb-read-v3");
  for (const html of [view().replace('aria-selected="true"', 'aria-selected="false"'),
    view().replace("<th>Saldo</th>", "<th>Ej rätt kolumn</th>")]) {
    const rejected = probe(html, legacyPath);
    assert.equal(rejected.ok, false);
    assert.equal(rejected.error, "LIST_NOT_RECOGNIZED");
  }
});

test("popup can pick either account without reading another table's data cells", () => {
  for (const index of [0,1]) {
    const names = ["Invented first","Invented second"];
    const dom = create(view(names.map(name => table([bankRow(name)])).join("")));
    try {
      const tables = dom.window.document.querySelectorAll("table");
      for (const cell of tables[1-index].querySelectorAll("td")) forbiddenText(cell);
      const result = read(dom);
      assert.equal(result.account_count, 2);
      const menu = dom.window.sundbySebPicker;
      const chosen = menu.read({headers:menu.headers,index});
      assert.deepEqual(Array.from(chosen.observation.records, row => row.counterparty), [names[index]]);
      tables[1].before(tables[0].cloneNode(true));
      assert.equal(menu.read({headers:menu.headers,index}).error, "ACCOUNT_LIST_CHANGED");
    } finally { dom.window.close(); }
  }
});

const detailHeader = "<tr>"+["Datum","Kontotext","Insättning","Uttag","Saldo",""].map(s=>"<th>"+s+"</th>").join("")+"</tr>";
const group = label => '<tr><td colspan="2"><button>'+label+'</button></td><td></td><td data-never-read>−123,45</td><td></td><td></td></tr>';
const detailRow = (payee,deposit,withdrawal) => '<tr><td>2042-03-06</td><td>'+payee+'</td><td>'+deposit+'</td><td>'+withdrawal+'</td><td data-never-read>PRIVATE_BALANCE</td><td></td></tr>';
const detailView = (count=2) => '<main><h2>Transaktioner</h2><table>'+detailHeader+group('Kommande transaktioner ('+count+')')+
  detailRow("Invented membership","0","−74,16")+detailRow("Invented income","250,00","0")+group("Reserverade belopp (1)")+
  detailRow("Reserved","0","−33,22")+group("Historik")+detailRow("History","0","−54,32")+'</table></main>';

test("account detail reads dated upcoming withdrawals and excludes totals, credit, reserved and history rows",()=>{
  const dom=create(detailView());
  try {
    for(const el of dom.window.document.querySelectorAll("[data-never-read],tr:nth-last-child(3) td,tr:last-child td")) forbiddenText(el);
    const value=read(dom).observation;
    assert.equal(value.evidence_scope,"seb_account_upcoming");
    assert.deepEqual(value.records.map(r=>[r.counterparty,r.amount_minor,r.payment_state]),[["Invented membership","7416","scheduled"]]);
  } finally { dom.window.close(); }
});

test("wrong group, inconsistent group length and missing debit column cannot import ledger history",()=>{
  for (const html of [detailView(3),detailView(1),detailView().replace("Kommande transaktioner","Historik"),
    detailView().replace("<th>Uttag</th>","<th>Saldo</th>"),detailView().replace(detailRow("Invented membership","0","−74,16"),"")]) {
    assert.equal(probe(html).ok,false);
  }
});

test("account ledger accepts plain cells on the account route, split group counts and native row headings", () => {
  const html = detailView().replace(detailHeader, detailHeader.replaceAll("<th>","<td>").replaceAll("</th>","</td>").replace("<td></td>", "<td>Mer</td>"))
    .replace("transaktioner (2)", "transaktioner (<span>2</span>)")
    .replace(/<td>2042-03-06<\/td>/g, '<th scope="row">2042-03-06</th>');
  const result = probe(html, "https://apps.seb.se/cps/payments/accounts/#/demo");
  assert.deepEqual(result.observation.records.map(row => row.amount_minor), ["7416"]);
  assert.equal(probe(html).ok, false);
  assert.equal(probe(html.replace("<td>Uttag</td>", "<td>Mer</td>"), "https://apps.seb.se/cps/payments/accounts/").account_step, "columns");
});
