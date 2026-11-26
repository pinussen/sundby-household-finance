import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { JSDOM } from "jsdom";
import { captureActiveTab, sourceForUrl, validateReadResult } from "../capture.js";

// Independently invented structures and financial fields, not copied from a
// screenshot, export, page, person or account. These are adapter contract tests.
const script = await readFile(new URL("../provider-reader.js", import.meta.url), "utf8");
const origins = { kivra: "https://inbox.kivra.com", nordea: "https://netbank.nordea.se" };
function table({ heading = "Fakturor", status = "Obetald", date = "2032-04-13",
  dateLabel = "Förfallodatum", amount = "654,32", count = 1, extra = "" } = {}) {
  return '<main><h1>' + heading + '</h1><table><thead><tr><th>Avsändare</th><th>'
    + dateLabel + '</th><th>Belopp (SEK)</th><th>Status</th><th>OCR</th><th>Saldo</th></tr></thead><tbody>'
    + Array.from({ length: count }, () => '<tr><td>Exempelgläntan AB</td><td>' + date
      + '</td><td>' + amount + '</td><td>' + status + '</td><td>000801702</td><td>'
      + extra + '</td></tr>').join("") + '</tbody></table></main>';
}
function detail(extra = "") {
  return '<main><h1>Faktura</h1><dl><dt>Avsändare</dt><dd>Påhittad Fjällservice AB</dd>'
    + '<dt>Förfallodag</dt><dd>17 april 2033</dd><dt>Belopp</dt><dd>1 087,63 SEK</dd>'
    + '<dt>Referens</dt><dd>000407</dd><dt>Status</dt><dd>Hanterad</dd>' + extra + '</dl></main>';
}
function inspect(html, source = "kivra", setup = () => {}) {
  const dom = new JSDOM("<!doctype html><html><body>" + html + "</body></html>",
    { url: origins[source] || source, runScripts: "outside-only" });
  try {
    setup(dom.window);
    const result = JSON.parse(JSON.stringify(dom.window.eval(script)));
    if (result.ok) assert.equal(validateReadResult(result).ok, true);
    return result;
  } finally { dom.window.close(); }
}
test("Kivra labelled invoices preserve provenance, references and exact cents", () => {
  const result = inspect(table());
  assert.equal(result.ok, true);
  assert.equal(result.observation.source, "kivra");
  assert.equal(result.observation.evidence_scope, "kivra_invoices");
  assert.equal(result.observation.view_type, "invoices");
  assert.deepEqual(result.observation.records[0], { row_index: 1, counterparty: "Exempelgläntan AB",
    amount_minor: "65432", currency: "SEK", displayed_date: "2032-04-13",
    date_kind: "invoice_due_date", status_original: "Obetald", payment_state: "unknown",
    source_record_id: null, reference: "000801702" });
  assert.equal(result.observation.coverage.state, "partial");
});
test("invoice statuses from both providers never manufacture a bank payment", () => {
  for (const source of ["kivra", "nordea"]) for (const status of ["Hanterad", "Obetald", "Betald", "Schemalagd", "Godkänd för betalning"]) {
    const result = inspect(table({ heading: "Mottagna e-fakturor", status }), source);
    assert.equal(result.ok, true);
    assert.equal(result.observation.records[0].payment_state, "unknown");
    assert.equal(result.observation.records[0].status_original, status);
  }
});
test("Nordea upcoming requires an explicit labelled row status and payment date", () => {
  for (const [status, state] of [["Godkänd för betalning", "scheduled"], ["Schemalagd", "scheduled"],
    ["Avvisad", "failed"], ["Osignerad", "draft"], ["Makulerad", "cancelled"], ["Utförd", "booked"]]) {
    const result = inspect(table({ heading: "Kommande uppdrag", dateLabel: "Betalningsdatum", status }), "nordea");
    assert.equal(result.ok, true);
    assert.equal(result.observation.evidence_scope, "nordea_payments");
    assert.equal(result.observation.records[0].payment_state, state);
  }
  for (const status of ["Kommande", "Obetald", "Hanterad", "", "Inte godkänd", "Godkänd för betalning?"]) {
    assert.equal(inspect(table({ heading: "Kommande uppdrag", dateLabel: "Betalningsdatum", status }), "nordea").ok, false);
  }
  assert.equal(inspect(table({ heading: "Kommande uppdrag", status: "Signerad" }), "nordea").ok, false);
});
test("Kivra explicit description-list invoice is read without document/PDF extraction", () => {
  const result = inspect(detail());
  assert.equal(result.ok, true);
  assert.equal(result.observation.diagnostics.layout, "details");
  assert.equal(result.observation.records[0].amount_minor, "108763");
  assert.equal(result.observation.records[0].displayed_date, "2033-04-17");
  assert.equal(result.observation.records[0].payment_state, "unknown");
});
test("alternate amounts, two invoices and editable or unlabelled detail data fail closed", () => {
  assert.equal(inspect(detail("<dt>Att betala</dt><dd>200,00 SEK</dd>")).ok, false);
  assert.equal(inspect(detail() + detail()).ok, false);
  assert.equal(inspect(detail().replace("1 087,63 SEK", '<input value="1 087,63 SEK">')).ok, false);
  assert.equal(inspect('<main><h1>Faktura</h1><div>Exempel 654,32 2032-04-13</div></main>').ok, false);
});
test("account/balance, document text, private attributes, hidden fields and form values are never returned", () => {
  const result = inspect(table({ extra: "PRIVATE_BALANCE" }), "kivra", window => {
    const document = window.document;
    const last = document.querySelector("tbody td:last-child").firstChild;
    Object.defineProperty(last, "nodeValue", { get() { throw new Error("Balance must not be read"); } });
    document.querySelector("tbody td").setAttribute("data-id", "PRIVATE_PAGE_ID");
    document.querySelector("tbody td").insertAdjacentHTML("beforeend", '<span hidden>PRIVATE_HIDDEN</span><input value="PRIVATE_FORM">');
    document.body.insertAdjacentHTML("afterbegin", '<aside>PRIVATE_MAIL_BODY</aside><iframe srcdoc="PRIVATE_FRAME"></iframe>');
  });
  assert.equal(result.ok, true);
  assert.doesNotMatch(JSON.stringify(result), /PRIVATE_/u);
  assert.ok(result.observation.warnings.includes("IFRAMES_IGNORED"));
});
test("navigation headings, sibling headings, hidden invoice views and login pages cannot qualify a list", () => {
  assert.equal(inspect(table().replace("<h1>Fakturor</h1>", "<nav><h1>Fakturor</h1></nav>")).ok, false);
  assert.equal(inspect(table().replace("<h1>Fakturor</h1>", "<section><h1>Fakturor</h1></section>")).ok, false);
  assert.equal(inspect(table().replace("<main>", "<main hidden>")).ok, false);
  assert.equal(inspect("<h1>Logga in</h1>").ok, false);
  assert.equal(inspect(table(), "https://accounts.kivra.com").ok, false);
});
test("open shadow roots and assigned slots work while closed roots are not traversed", () => {
  const result = inspect('<example-invoices></example-invoices>', "kivra", window => {
    window.document.querySelector("example-invoices").attachShadow({ mode: "open" }).innerHTML = table();
  });
  assert.equal(result.ok, true);
  const slotted = inspect('<example-invoices>' + table() + '</example-invoices>', "kivra", window => {
    window.document.querySelector("example-invoices").attachShadow({ mode: "open" }).innerHTML = "<slot></slot>";
  });
  assert.equal(slotted.ok, true);
  const closed = inspect('<example-invoices></example-invoices>', "kivra", window => {
    window.document.querySelector("example-invoices").attachShadow({ mode: "closed" }).innerHTML = table();
  });
  assert.equal(closed.ok, false);
});
test("uncertain dates, negative invoices, conflicting currency and malformed amounts are not costs", () => {
  for (const date of ["13 april", "2031-02-29", "idag", "04/13/2032"]) assert.equal(inspect(table({ date })).ok, false);
  for (const amount of ["−654,32", "0,00", "654,32 EUR", "654,321", "6 54,32"]) assert.equal(inspect(table({ amount })).ok, false);
  for (const date of ["13/04/2032", "13.04.2032", "13 april 2032"]) assert.equal(inspect(table({ date })).ok, true);
});
test("same visible values in separate rows retain multiplicity and row limit", () => {
  const result = inspect(table({ count: 2 }));
  assert.equal(result.observation.records.length, 2);
  assert.deepEqual(result.observation.records.map(row => row.row_index), [1, 2]);
  const limited = inspect(table({ count: 201 }));
  assert.equal(limited.ok, true);
  assert.equal(limited.observation.records.length, 200);
  assert.equal(limited.observation.diagnostics.truncated, true);
});
test("multiple financial lists fail even if first has reached row limit", () => {
  assert.equal(inspect(table() + table()).ok, false);
  assert.equal(inspect(table({ count: 201 }) + table()).ok, false);
});
test("repeated headers or account group dividers cannot combine Nordea accounts", () => {
  const html = table({ heading: "Kommande uppdrag", dateLabel: "Betalningsdatum", status: "Signerad", count: 2 });
  const header = '<tr><th>Avsändare</th><th>Betalningsdatum</th><th>Belopp (SEK)</th><th>Status</th><th>OCR</th><th>Saldo</th></tr>';
  const repeated = html.replace("</td></tr><tr>", "</td></tr>" + header + "<tr>");
  assert.equal(inspect(repeated, "nordea").error, "MULTIPLE_ACCOUNT_LISTS");
  const grouped = html.replace("</td></tr><tr>", '</td></tr><tr><td colspan="6">Annat testkonto</td></tr><tr>');
  assert.equal(inspect(grouped, "nordea").error, "MULTIPLE_ACCOUNT_LISTS");
});
test("field overflow cannot turn a prefix into valid invoice evidence", () => {
  const result = inspect(table().replace("Exempelgläntan AB", "a".repeat(201)));
  assert.equal(result.ok, false);
  assert.equal(result.error, "LIST_NOT_RECOGNIZED");
  assert.equal(result.diagnostics.schema_version, "sundby-dom-counts-v1");
  assert.doesNotMatch(JSON.stringify(result), /aaaa|Exempelgläntan/u);
});
test("exact origins select one isolated main-frame reader; origin changes cannot spoof source", async () => {
  const result = inspect(table());
  const calls = [];
  const api = { tabs: { query: async () => [{ id: 9, url: origins.kivra + "/synthetic?private=never" }] },
    scripting: { executeScript: async value => { calls.push(value); return [{ frameId: 0, result }]; } } };
  assert.equal((await captureActiveTab(api)).ok, true);
  assert.deepEqual(calls[0], { target: { tabId: 9, frameIds: [0] }, world: "ISOLATED", files: ["provider-reader.js"] });
  assert.doesNotMatch(JSON.stringify(calls), /private|never/u);
  api.tabs.query = async () => [{ id: 9, url: origins.nordea }];
  assert.deepEqual(await captureActiveTab(api), { ok: false, error: "INVALID_RESULT" });
  for (const url of ["https://inbox.kivra.com.evil.test", "http://inbox.kivra.com",
    "https://inbox.kivra.com:444", "https://a:b@inbox.kivra.com", "https://accounts.kivra.com", "https://corporate.nordea.se"]) {
    assert.equal(sourceForUrl(url), null);
    assert.equal(inspect(table(), url).ok, false);
  }
});
test("new provider contract rejects incorrect evidence, type, source and manufactured status", () => {
  const result = inspect(table());
  for (const change of [
    value => { value.observation.source = "seb"; },
    value => { value.observation.view_type = "payments"; },
    value => { value.observation.evidence_scope = "nordea_invoices"; },
    value => { value.observation.records[0].payment_state = "booked"; },
    value => { value.observation.records[0].source_record_id = "made-up-bank-id"; },
    value => { value.observation.records[0].status_original = { text: "Betald" }; },
    value => { value.observation.records[0].displayed_date = null; },
    value => { value.observation.diagnostics.url = "not-allowed"; },
  ]) {
    const changed = structuredClone(result); change(changed);
    assert.equal(validateReadResult(changed).ok, false);
  }
});

test("Nordea selected outgoing tab provides bounded status and date evidence", () => {
  for (const [tab, state] of [["Osignerade","draft"],["Kommande","scheduled"],["Avvisade","failed"]]) {
    const html = table({heading:"Betalningar",dateLabel:"Datum"})
      .replace("<h1>Betalningar</h1>", '<div role="tablist"><button role="tab" aria-selected="true">'+tab+'</button></div>')
      .replace("<th>Status</th>","").replace("<td>Obetald</td>","");
    const result = inspect(html, origins.nordea+"/payments/outgoing");
    assert.equal(result.ok,true);
    assert.equal(result.observation.records[0].payment_state,state);
    assert.equal(inspect(html, origins.nordea+"/other").ok,false);
    const empty = html.replace(/<tbody>.*?<\/tbody>/u,"<tbody></tbody>");
    assert.equal(inspect(empty, origins.nordea+"/payments/outgoing").error,"NO_OUTGOING_PAYMENTS");
  }
});
test("Kivra adjacent labelled fields preserve OCR and ignore document preview", () => {
  const pair=(label,value)=>"<div><span>"+label+"</span><span>"+value+"</span></div>";
  const html="<main><h1>Faktura</h1>"+pair("Avsändare","Exempel AB")+pair("Belopp","125,50 SEK")+pair("Förfallodag","2033-04-17")+pair("OCR","000123")+pair("Status","Ohanterad")+'<div role="document">'+pair("Belopp","999,00 SEK")+"</div></main>";
  const result=inspect(html);
  assert.equal(result.ok,true);
  assert.equal(result.observation.records[0].reference,"000123");
  assert.equal(result.observation.records[0].amount_minor,"12550");
  assert.equal(inspect(html.replace("</main>",pair("Belopp","20,00 SEK")+"</main>")).ok,false);
});

test("Nordea numeric tab badge and single account group do not leak account heading or confuse recipient", () => {
  const url = origins.nordea+"/payments/outgoing";
  const html = '<main><div role="tablist"><button role="tab" aria-selected="true">Osignerade <span>4</span></button><button role="tab" aria-selected="false">Kommande <span>1</span></button></div>'
    + '<table><thead><tr><th></th><th>Betalningsdag</th><th>Mottagare</th><th>Belopp</th></tr></thead><tbody>'
    + '<tr><td colspan="4">SYNTHETIC_PRIVATE_ACCOUNT_HEADING</td></tr>'
    + '<tr><td><input type="checkbox"></td><td>2033-01-15</td><td><div>Invented Merchant</div><div>123-4567</div></td><td>234,56 SEK</td></tr>'
    + '</tbody></table></main>';
  const result = inspect(html,url);
  assert.equal(result.ok,true);
  assert.equal(result.observation.records[0].payment_state,"draft");
  assert.equal(result.observation.records[0].status_original,"Osignerade");
  assert.equal(result.observation.records[0].counterparty,"Invented Merchant");
  assert.doesNotMatch(JSON.stringify(result),/SYNTHETIC_PRIVATE_ACCOUNT_HEADING|123-4567/u);
  assert.equal(inspect(html.replace("</tbody>",'<tr><td colspan="4">second group</td></tr></tbody>'),url).error,"MULTIPLE_ACCOUNT_LISTS");
  assert.equal(inspect(html.replace('colspan="4"','colspan="3"'),url).error,"MULTIPLE_ACCOUNT_LISTS");
  assert.equal(inspect(html.replace('aria-selected="false"','aria-selected="true"'),url).ok,false);
  assert.equal(inspect(html.replace('aria-selected="true"','aria-selected="false"'),url).ok,false);
});
test("Kivra payment overview requires separately labelled card fields, never shares total", () => {
  const pair=(label,value)=>"<div><span>"+label+"</span><span>"+value+"</span></div>";
  const card=(name,amount)=>"<li>"+pair("Avsändare",name)+pair("Belopp",amount)+pair("Förfallodag","2033-04-17")+"</li>";
  const html="<main><h1>Betalning</h1><ul>"+card("Invented A","12,34 SEK")+card("Invented B","56,78 SEK")+"</ul>"+pair("Totalbelopp","69,12 SEK")+"</main>";
  const result=inspect(html);
  assert.equal(result.ok,true);
  assert.deepEqual(result.observation.records.map(r=>r.amount_minor),["1234","5678"]);
  const missing="<main><h1>Betalning</h1><ul><li>Faktura Invented A</li><li>Faktura Invented B</li></ul>"+pair("Belopp","69,12 SEK")+"</main>";
  assert.equal(inspect(missing).error,"OPEN_KIVRA_INVOICE");
});

test("Nordea NWCC desktop structure retains mapping across two-cell account header", () => {
  const head = value => '<nwcc-td3 role="columnheader"><div>'+value+'</div></nwcc-td3>';
  const cell = (label, value) => '<nwcc-td3 role="cell"><span>'+label+'</span><div>'+value+'</div></nwcc-td3>';
  const row = content => '<div role="row"><span></span><div>'+content+'</div></div>';
  const group = row(head("SYNTHETIC_PRIVATE_GROUP")+head("SYNTHETIC_PRIVATE_BALANCE"));
  const payment = row(head('<input type="checkbox">')+cell("Betalningsdag","2033-01-15")
    +cell("Mottagare","<div><span>Invented Shop</span><span>123-4567</span></div>")
    +cell("Belopp","234,56 SEK")+cell("Hantera",'<button>Hantera</button>'));
  const html = '<button role="tab" aria-selected="true">Osignerade <span>2</span></button>'
    +'<button role="tab" aria-selected="false">Kommande <span>1</span></button>'
    +'<main><nwcc-table3 role="table">'
    +row(["","Betalningsdag","Mottagare","Belopp",""].map(head).join(""))
    +group+payment+payment+'</nwcc-table3></main>';
  const url=origins.nordea+"/payments/outgoing";
  const result=inspect(html,url,window=>{
    for (const node of window.document.querySelectorAll("nwcc-td3[role=columnheader]")) {
      if(node.textContent.startsWith("SYNTHETIC_PRIVATE")) {
        const secret=node.querySelector("div").firstChild;
        Object.defineProperty(secret,"nodeValue",{get(){throw Error("Group contents must not be read");}});
      }
    }
  });
  assert.equal(result.ok,true);
  assert.equal(result.observation.records.length,2);
  assert.equal(result.observation.records[0].counterparty,"Invented Shop");
  assert.equal(result.observation.records[0].displayed_date,"2033-01-15");
  assert.equal(result.observation.records[0].amount_minor,"23456");
  assert.equal(result.observation.records[0].payment_state,"draft");
  assert.doesNotMatch(JSON.stringify(result),/SYNTHETIC_PRIVATE|123-4567/);
  assert.equal(inspect(html.replace(group,group+group),url).error,"MULTIPLE_ACCOUNT_LISTS");
  assert.equal(inspect(html.replace(payment,payment+group),url).error,"MULTIPLE_ACCOUNT_LISTS");
});

function observedKivraDetail() {
  // Invented financial values; only the structural shapes are observed.
  return '<div><div><div><h1>Faktura</h1><div><p>Invented Optics</p><p>Inkommet 2033-04-02</p></div></div><div><button>Mer</button></div></div>'
    +'<div><div><div><div><div><h2>125,50 kr</h2></div><div></div></div><div><button>Betala</button></div></div><p>Förfallodag 17 april 2033</p></div>'
    +'<div><h3>Status</h3><div><span>Ohanterad</span></div></div></div>'
    +'<div><h2>Fakturadetaljer</h2><ul><li><div><h3>OCR</h3><p>0001234567</p></div></li><li><div><h3>Bankgiro</h3><p>123-4567</p></div></li></ul><div></div><div></div><div></div></div>'
    +'<div role="document"><h2>999,00 kr</h2><p>Förfallodag 18 april 2033</p><h3>OCR</h3><p>9999999</p></div></div>';
}
test("Kivra real detail structure binds sender, amount, due date, status and OCR, not received date or bankgiro", () => {
  const result=inspect(observedKivraDetail());
  assert.equal(result.ok,true);
  assert.equal(result.observation.records.length,1);
  assert.deepEqual(result.observation.records[0],{row_index:1,counterparty:"Invented Optics",amount_minor:"12550",currency:"SEK",
    displayed_date:"2033-04-17",date_kind:"invoice_due_date",status_original:"Ohanterad",payment_state:"unknown",source_record_id:null,reference:"0001234567"});
  assert.doesNotMatch(JSON.stringify(result),/123-4567|9999999|2033-04-02/);
});
test("Kivra detail refuses ambiguous or missing financial evidence", () => {
  const html=observedKivraDetail();
  assert.equal(inspect(html.replace("Förfallodag 17 april 2033","Inkommet 17 april 2033")).ok,false);
  assert.equal(inspect(html.replace("125,50 kr","Total 125,50 kr")).ok,false);
  assert.equal(inspect(html.replace("<h3>OCR</h3>","<h3>OCR</h3><h3>OCR</h3>")).ok,false);
  assert.equal(inspect(html.replace("0001234567","unknown")).ok,false);
  assert.equal(inspect(html+html).ok,false);
  const noOcr=inspect(html.replace("<h3>OCR</h3><p>0001234567</p>","<h3>Fakturanummer</h3><p>0001234567</p>"));
  assert.equal(noOcr.ok,true);
  assert.equal(noOcr.observation.records[0].reference,null);
});

test("Kivra invoice side panel is allowed only for the identified invoice, not other asides or document previews", () => {
  const html=observedKivraDetail()
    .replace('<div><div><div><div><div><h2>125,50 kr','<aside><div><div><div><div><div><h2>125,50 kr')
    .replace('<div role="document">','</aside><aside><h2>888,00 kr</h2><p>Förfallodag 19 april 2033</p></aside><div role="document">');
  const result=inspect(html);
  assert.equal(result.ok,true);
  assert.equal(result.observation.records.length,1);
  assert.equal(result.observation.records[0].amount_minor,"12550");
  assert.equal(result.observation.records[0].reference,"0001234567");
  assert.equal(inspect(html.replace('<aside><h2>888,00 kr</h2>','<aside><h2>Fakturadetaljer</h2>')).ok,false);
  assert.equal(inspect(html.replace('<aside><div><div><div><div><div><h2>125,50 kr','<aside role="document"><div><div><div><div><div><h2>125,50 kr')).ok,false);
});

test("provider failure trace identifies a Kivra rule without disclosing page values",()=>{
  const html=observedKivraDetail().replace("Inkommet 2033-04-02","SYNTHETIC_PRIVATE_MARKER");
  const result=inspect(html);
  assert.equal(result.ok,false);
  assert.equal(result.trace.source,"kivra");
  assert.ok(result.trace.events.some(e=>e[0]==="kivra.fail.sender_received"));
  assert.doesNotMatch(JSON.stringify(result),/SYNTHETIC_PRIVATE_MARKER|Invented Optics|125,50|0001234567/);
  assert.deepEqual(validateReadResult(result).trace,result.trace);
});

test("Nordea desktop ignores extra ARIA row cell and handles both observed widths", () => {
  const head = value => '<nwcc-td3 role="columnheader"><div>'+value+'</div></nwcc-td3>';
  const cell = (label,value) => '<nwcc-td3 role="cell"><span>'+label+'</span><div>'+value+'</div></nwcc-td3>';
  const row = content => '<div role="row"><span role="cell">SYNTHETIC_PRIVATE_AUX</span><div>'+content+'</div></div>';
  const group = row(head("SYNTHETIC_PRIVATE_GROUP")+head("SYNTHETIC_PRIVATE_BALANCE"));
  for (const [tab, draft] of [["Osignerade",true],["Kommande",false]]) {
    const header = row((draft?["","Betalningsdag","Mottagare","Belopp",""]:["Betalningsdag","Mottagare","Belopp",""]).map(head).join(""));
    const payment = row((draft?head('<input type="checkbox">'):"")+cell("Betalningsdag","2033-01-15")+cell("Mottagare","Invented Merchant")+cell("Belopp","234,56 SEK")+cell("Hantera","<button>Hantera</button>"));
    const html='<main><button role="tab" aria-selected="true">'+tab+' <span>1</span></button><nwcc-table3 role="table">'+header+group+payment+'</nwcc-table3></main>';
    const url=origins.nordea+"/payments/outgoing";
    const result=inspect(html,url);
    assert.equal(result.ok,true);
    assert.equal(result.observation.records.length,1);
    assert.equal(result.observation.records[0].payment_state,draft?"draft":"scheduled");
    assert.equal(result.observation.records[0].amount_minor,"23456");
    assert.doesNotMatch(JSON.stringify(result),/SYNTHETIC_PRIVATE/);
    assert.equal(inspect(html.replace(group,group+group),url).error,"MULTIPLE_ACCOUNT_LISTS");
  }
});
test("Kivra unique amount and due date survive different summary wrappers",()=>{
  const html=observedKivraDetail()
    .replace('<p>Förfallodag 17 april 2033</p>','<div><p>Förfallodag 17 april 2033</p></div>')
    .replace('<h2>125,50 kr</h2>','<h2>125,50 kr</h2><span></span>');
  const result=inspect(html);
  assert.equal(result.ok,true);
  assert.equal(result.observation.records[0].amount_minor,"12550");
  assert.equal(result.observation.records[0].displayed_date,"2033-04-17");
  assert.equal(inspect(html.replace('<h2>125,50 kr</h2>','<h2>125,50 kr</h2><h2>99,00 kr</h2>')).ok,false);
  assert.equal(inspect(html.replace('<p>Förfallodag 17 april 2033</p>','<p>Förfallodag 17 april 2033</p><p>Förfallodag 18 april 2033</p>')).ok,false);
});

test("NWCC amount and date support split punctuation and equivalent repeated representations",()=>{
  const head=v=>'<nwcc-td3 role="columnheader"><div>'+v+'</div></nwcc-td3>';
  const cell=(label,v)=>'<nwcc-td3 role="cell"><span>'+label+'</span><div>'+v+'</div></nwcc-td3>';
  const row=v=>'<div role="row"><span role="cell"></span><div>'+v+'</div></div>';
  const html='<main><button role="tab" aria-selected="true">Kommande 1</button><nwcc-table3 role="table">'
    +row(["Betalningsdag","Mottagare","Belopp",""].map(head).join(""))
    +row(head("Invented group")+head("Invented balance"))
    +row(cell("Betalningsdag","<span>2033</span><span>-</span><span>01</span><span>-</span><span>15</span>")
        +cell("Mottagare","Invented Merchant")+cell("Belopp","<span>234</span><span>,</span><span>56</span><span>SEK</span>")+cell("Hantera",""))+'</nwcc-table3></main>';
  const url=origins.nordea+"/payments/outgoing";
  const result=inspect(html,url);
  assert.equal(result.ok,true);
  assert.equal(result.observation.records[0].displayed_date,"2033-01-15");
  assert.equal(result.observation.records[0].amount_minor,"23456");
  const repeated=html.replace("<span>2033</span><span>-</span><span>01</span><span>-</span><span>15</span>","2033-01-15 15 januari 2033")
    .replace("<span>234</span><span>,</span><span>56</span><span>SEK</span>","234,56 SEK 234,56 SEK");
  assert.equal(inspect(repeated,url).ok,true);
  assert.equal(inspect(repeated.replace("15 januari 2033","16 januari 2033"),url).ok,false);
  assert.equal(inspect(repeated.replace("234,56 SEK 234,56 SEK","234,56 SEK 345,67 SEK"),url).ok,false);
  const accessible=html.replace("<span>2033</span><span>-</span><span>01</span><span>-</span><span>15</span>","Betalningsdag: 2033-01-15")
    .replace("<span>234</span><span>,</span><span>56</span><span>SEK</span>","Belopp: 234,56 SEK");
  assert.equal(inspect(accessible,url).ok,true);
});

test("Kivra amount and due date use rendered text when split node text does not parse",()=>{
  const html=observedKivraDetail().replace("125,50 kr","<span>125</span><span>,</span><span>50</span><span>kr</span>")
    .replace("Förfallodag 17 april 2033","<span>Förfallo</span><span>dag</span><span>17 april 2033</span>");
  const result=inspect(html,"kivra",window=>{
    const nodes=window.document.querySelectorAll("h2,p");
    for(const node of nodes){
      if(node.textContent==="125,50kr") Object.defineProperty(node,"innerText",{value:"125,50 kr"});
      if(node.textContent==="Förfallodag17 april 2033") Object.defineProperty(node,"innerText",{value:"Förfallodag 17 april 2033"});
    }
  });
  assert.equal(result.ok,true);
  assert.equal(result.observation.records[0].amount_minor,"12550");
  assert.equal(result.observation.records[0].displayed_date,"2033-04-17");
});
test("Kivra does not depend on title or details DOM ordering inside the invoice aside",()=>{
  const html=observedKivraDetail();
  const result=inspect(html,"kivra",window=>{
    const d=window.document;
    const amount=d.querySelector("h2"), details=[...d.querySelectorAll("h2")].find(n=>n.textContent==="Fakturadetaljer");
    const summary=amount.parentElement.parentElement.parentElement.parentElement;
    const status=[...d.querySelectorAll("h3")].find(n=>n.textContent==="Status").parentElement.parentElement;
    const aside=d.createElement("aside"), outer=details.parentElement.parentElement;
    outer.prepend(aside);
    aside.append(details.parentElement,summary,status);
  });
  assert.equal(result.ok,true);
  assert.equal(result.observation.records[0].reference,"0001234567");
});

test("NWCC uses physical value instead of clipped accessibility narration in mapped cells",()=>{
  const head=v=>'<nwcc-td3 role="columnheader"><div>'+v+'</div></nwcc-td3>';
  const cell=(label,v)=>'<nwcc-td3 role="cell"><span>'+label+'</span><div>'+v+'</div></nwcc-td3>';
  const row=v=>'<div role="row"><span role="cell"></span><div>'+v+'</div></div>';
  const dual=(shown,description)=>'<span style="position:absolute;width:1px;height:1px;overflow:hidden">'+description+'</span><span aria-hidden="true">'+shown+'</span>';
  const html='<main><button role="tab" aria-selected="true">Kommande 1</button><nwcc-table3 role="table">'
    +row(["Betalningsdag","Mottagare","Belopp",""].map(head).join(""))
    +row(head("Invented group")+head("Invented balance"))
    +row(cell("Betalningsdag",dual("2033-01-15","Invented long accessibility date description"))
      +cell("Mottagare","Invented Merchant")+cell("Belopp",dual("234,56 SEK","Invented long accessibility amount description"))
      +cell("Hantera",""))+'</nwcc-table3></main>';
  const url=origins.nordea+"/payments/outgoing";
  const result=inspect(html,url);
  assert.equal(result.ok,true);
  assert.equal(result.observation.records[0].displayed_date,"2033-01-15");
  assert.equal(result.observation.records[0].amount_minor,"23456");
  // An explicit, conflicting representation must not be overridden.
  assert.equal(inspect(html.replace("Invented long accessibility date description","2033-01-16"),url).ok,false);
  assert.equal(inspect(html.replace("Invented long accessibility amount description","345,67 SEK"),url).ok,false);
  const failed=inspect(html.replace("234,56 SEK","Invented nonfinancial label"),url);
  assert.equal(failed.ok,false);
  assert.ok(failed.trace.events.some(e=>e[0]==="nordea.value_node"));
  assert.doesNotMatch(JSON.stringify(failed),/Invented long|Invented nonfinancial|2033-01-15/);
});
