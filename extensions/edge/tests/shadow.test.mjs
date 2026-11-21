import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { JSDOM } from "jsdom";
import { validateReadResult } from "../capture.js";

// These names, dates, amounts and markers are independently invented fixtures.
// No bank page, screenshot, account, session or export supplied this content.
const source = await readFile(new URL("../reader.js", import.meta.url), "utf8");
const page = "https://apps.seb.se/cps/payments/payment-initiation/";

function createDocument(html = "<demo-shell></demo-shell>", url = page) {
  return new JSDOM(`<!doctype html><html><body>${html}</body></html>`, {
    url, runScripts: "outside-only",
  });
}

function openRoot(host, html) {
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = html;
  return root;
}

function read(dom) {
  const result = JSON.parse(JSON.stringify(dom.window.eval(source)));
  assert.deepEqual(validateReadResult(result), result, "reader result must satisfy the capture contract");
  return result;
}

function fixture(prepare, url = page) {
  const dom = createDocument(undefined, url);
  try {
    prepare(dom.window.document, dom.window);
    return read(dom);
  } finally { dom.window.close(); }
}

function invoice(name = "Demogläntans Tryck AB", date = "2037-10-22", amount = "468,19", status = "Underlag mottaget") {
  return `<tr><td>${name}</td><td>${date}</td><td>${amount}</td><td>${status}</td><td><button>Visa</button></td></tr>`;
}

function table(rows = [invoice()]) {
  return `<table><thead><tr><th>Mottagare</th><th>Förfallodatum</th><th>Belopp (SEK)</th><th>Status</th><th>Åtgärder</th></tr></thead><tbody>${rows.join("")}</tbody></table>`;
}

function actionRow(container, name, duplicateControls = false) {
  const host = container.ownerDocument.createElement("demo-invoice");
  container.append(host);
  const root = openRoot(host, "<demo-fields></demo-fields>");
  openRoot(root.querySelector("demo-fields"), `<span>${name}</span><span>2038-05-16</span><span>71,83 EUR</span>`);
  for (let index = 0; index < (duplicateControls ? 2 : 1); index += 1) {
    const control = container.ownerDocument.createElement("demo-action");
    control.setAttribute("role", "button");
    control.innerHTML = '<span slot="label">Visa</span>';
    root.append(control);
    openRoot(control, '<button><slot name="label">EXCLUDED_UNUSED_LABEL</slot></button>');
  }
  return host;
}

test("nested open roots preserve native-table headings and approved financial fields", () => {
  const result = fixture((document) => {
    const shell = openRoot(document.querySelector("demo-shell"), "<demo-list></demo-list>");
    const list = openRoot(shell.querySelector("demo-list"), table([
      '<tr><td><demo-payee></demo-payee></td><td><demo-date></demo-date></td><td><demo-amount></demo-amount></td><td><demo-status></demo-status></td><td><button>Visa</button></td></tr>',
    ]));
    const heading = list.querySelectorAll("th")[1];
    heading.innerHTML = "<demo-heading></demo-heading>";
    openRoot(heading.querySelector("demo-heading"), "<button>Betaldatum</button>");
    const payee = openRoot(list.querySelector("demo-payee"), "<span>Demogläntans</span><demo-name></demo-name>");
    openRoot(payee.querySelector("demo-name"), "<span>Tryck AB</span>");
    openRoot(list.querySelector("demo-date"), "<span>2037-10-22</span>");
    openRoot(list.querySelector("demo-amount"), "<span>468,19</span>");
    openRoot(list.querySelector("demo-status"), "<span>Underlag mottaget</span>");
    assert.equal(document.querySelectorAll("table,tr,td").length, 0, "fixture has no light-DOM financial table");
  });
  assert.equal(result.ok, true);
  assert.equal(result.observation.diagnostics.layout, "table");
  assert.deepEqual(result.observation.records, [{
    row_index: 1,
    counterparty: "Demogläntans Tryck AB",
    amount_minor: "46819",
    currency: "SEK",
    displayed_date: "2037-10-22",
    date_kind: "bank_payment_date",
    status_original: "Underlag mottaget",
    payment_state: "unknown",
    reference: null,
    source_record_id: null,
  }]);
});

test("ARIA table, row and cell ownership survives separate component roots", () => {
  const result = fixture((document) => {
    const shell = openRoot(document.querySelector("demo-shell"), '<demo-grid role="grid"></demo-grid>');
    const grid = openRoot(shell.querySelector("demo-grid"), '<demo-header role="row"></demo-header><demo-row role="row"></demo-row>');
    for (const [selector, role, values] of [
      ["demo-header", "columnheader", ["Mottagare", "Förfallodatum", "Belopp", "Valuta", "Status"]],
      ["demo-row", "gridcell", ["Exempelkällans Verkstad AB", "2039-02-17", "39,62", "NOK", "Kontroll pågår"]],
    ]) {
      const row = openRoot(grid.querySelector(selector), values.map(() => `<demo-cell role="${role}"></demo-cell>`).join(""));
      [...row.querySelectorAll("demo-cell")].forEach((cell, index) => openRoot(cell, `<span>${values[index]}</span>`));
    }
  });
  assert.equal(result.ok, true);
  assert.equal(result.observation.diagnostics.layout, "roles");
  assert.deepEqual(result.observation.records.map((record) => [
    record.counterparty, record.displayed_date, record.date_kind, record.amount_minor, record.currency, record.status_original,
  ]), [["Exempelkällans Verkstad AB", "2039-02-17", "invoice_due_date", "3962", "NOK", "Kontroll pågår"]]);
});

test("slot composition preserves rendered order and distinct identical invoices without duplicate traversal", () => {
  const result = fixture((document) => {
    const shell = document.querySelector("demo-shell");
    // Light-DOM order is deliberately different from displayed slot order.
    shell.innerHTML = `<section slot="later">${table([invoice("Demotisteln AB"), invoice("Demotisteln AB")])}</section>
      <section slot="first">${table([invoice("Exempelrosen AB")])}</section>
      <section>${table([invoice("EXCLUDED_UNASSIGNED_INVOICE")])}</section>`;
    openRoot(shell, `<slot name="first">${table([invoice("EXCLUDED_UNUSED_FALLBACK")])}</slot>
      <slot name="later"></slot><slot name="later"></slot>
      <slot name="empty">${table([invoice("Fiktiva Eken AB")])}</slot>`);
  });
  assert.equal(result.ok, true);
  assert.deepEqual(result.observation.records.map((record) => record.counterparty), [
    "Exempelrosen AB", "Demotisteln AB", "Demotisteln AB", "Fiktiva Eken AB",
  ]);
  assert.deepEqual(result.observation.records.map((record) => record.row_index), [1, 2, 3, 4]);
  assert.deepEqual(result.observation.records[1], { ...result.observation.records[2], row_index: 2 });
  assert.doesNotMatch(JSON.stringify(result), /EXCLUDED_/u);
});

test("hidden, aria-hidden, inert and display-none hosts suppress nested shadow invoices", () => {
  for (const attribute of ["hidden", 'aria-hidden="true"', "inert", 'style="display:none"']) {
    const result = fixture((document) => {
      const shell = openRoot(document.querySelector("demo-shell"), `<demo-visible></demo-visible><demo-hidden ${attribute}></demo-hidden>`);
      openRoot(shell.querySelector("demo-visible"), table());
      const hidden = openRoot(shell.querySelector("demo-hidden"), "<demo-nested></demo-nested>");
      openRoot(hidden.querySelector("demo-nested"), table([invoice("EXCLUDED_HIDDEN_HOST")]));
    });
    assert.equal(result.ok, true, attribute);
    assert.equal(result.observation.records.length, 1, attribute);
    assert.equal(result.observation.records[0].counterparty, "Demogläntans Tryck AB", attribute);
    assert.doesNotMatch(JSON.stringify(result), /EXCLUDED_/u);
  }
});

test("assigned content inherits visibility from its shadow slot", () => {
  const result = fixture((document) => {
    const shell = document.querySelector("demo-shell");
    shell.innerHTML = `<section slot="visible">${table()}</section><section slot="concealed">${table([invoice("EXCLUDED_HIDDEN_SLOT")])}</section>`;
    openRoot(shell, '<slot name="concealed" aria-hidden="true"></slot><slot name="visible"></slot>');
  });
  assert.equal(result.ok, true);
  assert.equal(result.observation.records.length, 1);
  assert.doesNotMatch(JSON.stringify(result), /EXCLUDED_/u);
});

test("action fallback crosses component boundaries and distinguishes overlapping from separate controls", () => {
  const result = fixture((document) => {
    const shell = openRoot(document.querySelector("demo-shell"), "<section></section>");
    const list = shell.querySelector("section");
    actionRow(list, "Demoflödets Bokbinderi AB");
    actionRow(list, "EXCLUDED_AMBIGUOUS_SIBLING_ACTIONS", true);
  });
  assert.equal(result.ok, true);
  assert.equal(result.observation.diagnostics.layout, "action_rows");
  assert.deepEqual(result.observation.records.map((record) => [record.counterparty, record.displayed_date, record.amount_minor, record.currency]), [
    ["Demoflödets Bokbinderi AB", "2038-05-16", "7183", "EUR"],
  ]);
  assert.ok(result.observation.warnings.includes("UNLABELED_ACTION_ROWS"));
  assert.doesNotMatch(JSON.stringify(result), /EXCLUDED_/u);
});

test("bounded action fallback reaches the invoice through nested action components", () => {
  const result = fixture((document) => {
    const root = openRoot(document.querySelector("demo-shell"), "<div><span>Fiktiva Almens Bokhandel AB</span><span>2038-08-21</span><span>54,76 SEK</span><demo-actions></demo-actions></div>");
    let actions = openRoot(root.querySelector("demo-actions"), "");
    for (let index = 0; index < 7; index += 1) {
      const wrapper = document.createElement("demo-wrapper");
      actions.append(wrapper);
      actions = openRoot(wrapper, "");
    }
    actions.innerHTML = "<button>Visa</button>";
  });
  assert.equal(result.ok, true);
  assert.equal(result.observation.records.length, 1);
  assert.equal(result.observation.records[0].counterparty, "Fiktiva Almens Bokhandel AB");
  assert.equal(result.observation.records[0].amount_minor, "5476");
});

test("unrecognized composed structure returns only the existing bounded count schema", () => {
  const result = fixture((document) => {
    const shell = document.querySelector("demo-shell");
    shell.setAttribute("data-private", "EXCLUDED_ATTRIBUTE");
    const root = openRoot(shell, '<demo-grid role="grid"></demo-grid><table><tr><td>EXCLUDED_UNRECOGNIZED_TEXT</td></tr></table><iframe title="EXCLUDED_FRAME_TITLE"></iframe><button>EXCLUDED_LABEL</button>');
    const grid = openRoot(root.querySelector("demo-grid"), '<div role="row"><span role="columnheader">EXCLUDED_HEADING</span></div><demo-row role="row"></demo-row>');
    openRoot(grid.querySelector("demo-row"), '<span role="cell">EXCLUDED_CELL</span><button>EXCLUDED_CONTROL</button>');
  }, `${page}?synthetic=EXCLUDED_QUERY#EXCLUDED_FRAGMENT`);
  assert.deepEqual(result, {
    ok: false,
    error: "LIST_NOT_RECOGNIZED",
    diagnostics: {
      schema_version: "sundby-dom-counts-v1",
      tables: 2, rows: 3, cells: 3, action_controls: 2,
      open_shadow_roots: 3, iframes: 1, scan_limited: false,
    },
  });
  assert.doesNotMatch(JSON.stringify(result), /EXCLUDED_|https?:/u);
});

test("open-root reads leave both trees untouched and never enter closed roots or frame documents", async () => {
  const dom = createDocument("<demo-shell></demo-shell><demo-closed></demo-closed><iframe></iframe>");
  const { window } = dom;
  const changes = [];
  const observer = new window.MutationObserver((entries) => changes.push(...entries));
  try {
    const root = openRoot(window.document.querySelector("demo-shell"), table());
    const closed = window.document.querySelector("demo-closed").attachShadow({ mode: "closed" });
    closed.innerHTML = table([invoice("EXCLUDED_CLOSED_ROOT")]);
    const frame = window.document.querySelector("iframe");
    frame.contentDocument.body.innerHTML = table([invoice("EXCLUDED_FRAME_DOCUMENT")]);
    const forbidden = () => { throw new Error("Forbidden side effect or boundary access"); };
    for (const property of ["contentDocument", "contentWindow"]) Object.defineProperty(frame, property, { get: forbidden });
    for (const prototype of [window.Element.prototype, window.ShadowRoot.prototype]) {
      Object.defineProperty(prototype, "innerHTML", { get: forbidden, set: forbidden });
    }
    window.fetch = forbidden;
    window.HTMLElement.prototype.click = forbidden;
    window.Element.prototype.attachShadow = forbidden;
    for (const node of [window.document, root, closed]) {
      observer.observe(node, { subtree: true, childList: true, attributes: true, characterData: true });
    }
    const before = new Set(Reflect.ownKeys(window));
    const result = read(dom);
    await Promise.resolve();
    assert.equal(result.ok, true);
    assert.equal(result.observation.records.length, 1);
    assert.equal(result.observation.records[0].counterparty, "Demogläntans Tryck AB");
    assert.equal(result.observation.diagnostics.has_iframes, true);
    assert.ok(result.observation.warnings.includes("IFRAMES_IGNORED"));
    assert.doesNotMatch(JSON.stringify(result), /EXCLUDED_/u);
    assert.deepEqual(changes, []);
    assert.deepEqual(Reflect.ownKeys(window).filter((key) => !before.has(key)), []);
  } finally {
    observer.disconnect();
    dom.window.close();
  }
});

test("shadow support retains exact origin, view and main-frame gates before traversal", () => {
  for (const [url, error] of [
    ["http://apps.seb.se/cps/payments/payment-initiation/", "UNSUPPORTED_PAGE"],
    ["https://apps.seb.se:8443/cps/payments/payment-initiation/", "UNSUPPORTED_PAGE"],
    ["https://apps.seb.se.example.invalid/cps/payments/payment-initiation/", "UNSUPPORTED_PAGE"],
    ["https://apps.seb.se/cps/payments/payment-initiation/extra", "UNSUPPORTED_VIEW"],
  ]) {
    const result = fixture((document) => {
      const host = document.querySelector("demo-shell");
      openRoot(host, table());
      Object.defineProperty(host, "shadowRoot", { get() { throw new Error("Must reject before scanning roots"); } });
    }, url);
    assert.deepEqual(result, { ok: false, error });
  }
  const dom = createDocument("<iframe></iframe>");
  try {
    const frame = dom.window.document.querySelector("iframe").contentWindow;
    const host = frame.document.createElement("demo-shell");
    frame.document.body.append(host);
    openRoot(host, table());
    const result = JSON.parse(JSON.stringify(frame.eval(source)));
    assert.deepEqual(result, { ok: false, error: "UNSUPPORTED_FRAME" });
  } finally { dom.window.close(); }
});

test("open-root discovery is bounded and reports truncation for successful and failed reads", () => {
  for (const recognizedFirst of [false, true]) {
    const result = fixture((document) => {
      const padding = "<span></span>".repeat(10005);
      const html = recognizedFirst ? table() + padding : padding + table([invoice("EXCLUDED_AFTER_LIMIT")]);
      openRoot(document.querySelector("demo-shell"), html);
    });
    if (recognizedFirst) {
      assert.equal(result.ok, true);
      assert.equal(result.observation.records.length, 1);
      assert.equal(result.observation.diagnostics.truncated, true);
      assert.ok(result.observation.warnings.includes("TRUNCATED"));
    } else {
      assert.equal(result.error, "LIST_NOT_RECOGNIZED");
      assert.equal(result.diagnostics.scan_limited, true);
      for (const [key, value] of Object.entries(result.diagnostics)) {
        if (key !== "schema_version" && key !== "scan_limited") assert.ok(Number.isInteger(value) && value >= 0 && value <= 10000);
      }
      assert.doesNotMatch(JSON.stringify(result), /EXCLUDED_/u);
    }
  }
});

test("a discovery cutoff cannot turn an incomplete shadow field into a valid amount", () => {
  const result = fixture((document) => {
    const root = openRoot(document.querySelector("demo-shell"), table([
      invoice("Fiktiv Sekvens AB", "2039-07-13", "<demo-amount></demo-amount>"),
    ]));
    openRoot(root.querySelector("demo-amount"), `<span>46,90</span>${"<i></i>".repeat(10005)}<span>99</span>`);
  });
  if (result.ok) {
    assert.equal(result.observation.diagnostics.truncated, true);
    assert.ok(result.observation.warnings.includes("TRUNCATED"));
    assert.ok(result.observation.records.every((record) => record.amount_minor === null));
  } else {
    assert.equal(result.error, "LIST_NOT_RECOGNIZED");
    assert.equal(result.diagnostics.scan_limited, true);
  }
});

test("the 200-row output cap applies inside an open root", () => {
  const result = fixture((document) => {
    openRoot(document.querySelector("demo-shell"), table(Array.from({ length: 205 }, (_, index) => invoice(`Demokvarter ${index + 1} AB`))));
  });
  assert.equal(result.ok, true);
  assert.equal(result.observation.records.length, 200);
  assert.equal(result.observation.coverage.rows_observed, 200);
  assert.equal(result.observation.diagnostics.recognized_rows, 200);
  assert.equal(result.observation.diagnostics.truncated, true);
  assert.equal(result.observation.records.at(-1).counterparty, "Demokvarter 200 AB");
  assert.ok(result.observation.warnings.includes("TRUNCATED"));
});
