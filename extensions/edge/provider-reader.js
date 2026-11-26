/* Bounded, read-only semantic adapters. Fixtures are invented, not captured DOM.
 * Explicit field labels establish meaning. No URLs, forms, PDFs or sessions
 * are exported; authentication and payment actions remain with the user. */
(() => {
  "use strict";
  const ORIGINS = new Map([
    ["https://netbank.nordea.se", "nordea"], ["https://inbox.kivra.com", "kivra"],
  ]);
  const TABLES = 'table,[role="table"],[role="grid"]';
  const ROWS = 'tr,[role="row"]';
  const CELLS = 'th,td,[role="columnheader"],[role="rowheader"],[role="cell"],[role="gridcell"]';
  const HEADINGS = 'h1,h2,h3,[role="heading"],[role="tab"][aria-selected="true"]';
  const SECTIONS = 'section,article,main,[role="main"],[role="region"],[role="tabpanel"],[role="dialog"]';
  const EXCLUDED = 'nav,header,footer,aside,[role="navigation"],[role="banner"],[role="contentinfo"]';
  const IGNORED = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "INPUT", "TEXTAREA",
    "SELECT", "OPTION", "IFRAME", "OBJECT", "EMBED", "SVG", "CANVAS", "AUDIO", "VIDEO"]);
  const CURRENCIES = new Set(["SEK", "EUR", "USD", "GBP", "NOK", "DKK"]);
  const MAX_ROWS = 200;
  const MAX_MINOR = 9223372036854775807n;
  const PAYMENT_STATUSES = new Map([
    ["ej inlagd för betalning", "not_scheduled"],
    ...["förberedd – ej signerad", "förberedd - ej signerad", "ej signerad", "osignerad", "väntar på signering", "att signera"].map(x => [x, "draft"]),
    ...["inlagd för betalning", "signerad", "signerad – väntar", "signerad - väntar", "godkänd för betalning", "schemalagd"].map(x => [x, "scheduled"]),
    ...["bokförd", "betald", "genomförd", "utförd"].map(x => [x, "booked"]),
    ...["misslyckad", "avvisad", "kunde inte genomföras"].map(x => [x, "failed"]),
    ...["avbruten", "makulerad", "annullerad"].map(x => [x, "cancelled"]),
  ]);
  const normalize = value => value.replace(/\s+/gu, " ").trim();
  const labelText = value => normalize(value).replace(/:$/u, "").toLocaleLowerCase("sv-SE");
  const warnings = new Set(["PARTIAL_COVERAGE"]);
  let counts = null, truncated = false, readNodes = 0, textLimitReached = false;
  // Only static event codes and structural numbers/booleans leave the reader.
  const events = [];
  let traceLimited = false;
  const mark = (code, ...values) => {
    if (events.length >= 250) { traceLimited = true; return; }
    events.push([code, ...values]);
  };
  let traceSource = "unknown";
  const fail = error => ({ ok: false, error,
    ...(error === "LIST_NOT_RECOGNIZED" && counts ? {diagnostics:counts} : {}),
    trace: {schema_version:"sundby-reader-trace-v1", source:traceSource, limited:traceLimited, events} });

  try {
    if (window.top !== window) return fail("UNSUPPORTED_FRAME");
    const location = new URL(window.location.href);
    if (location.username || location.password) return fail("UNSUPPORTED_PAGE");
    const source = ORIGINS.get(window.location.origin);
    if (!source) return fail("UNSUPPORTED_PAGE");
    traceSource = source;
    // Index composed structure without reading text/data attributes. No frames
    // or closed roots are entered. Hidden financial fields are not read.
    counts = { schema_version: "sundby-dom-counts-v1", tables: 0, rows: 0, cells: 0,
      action_controls: 0, open_shadow_roots: 0, iframes: 0, scan_limited: false };
    const tree = new WeakMap(), elements = [];
    let nodeCount = 0;
    function enter(node, parent, depth) {
      const entry = { parent, children: [], index: elements.length, end: 0 };
      tree.set(node, entry); nodeCount += 1;
      if (parent) tree.get(parent).children.push(node);
      let children = [];
      if (node.nodeType === 1) {
        elements.push(node);
        if (node.matches(TABLES)) counts.tables += 1;
        if (node.matches(ROWS)) counts.rows += 1;
        if (node.matches(CELLS)) counts.cells += 1;
        if (node.matches('button,[role="button"],a')) counts.action_controls += 1;
        if (node.tagName === "IFRAME") counts.iframes += 1;
        const shadow = node.shadowRoot;
        if (shadow) counts.open_shadow_roots += 1;
        if (!IGNORED.has(node.tagName)) {
          if (shadow) children = shadow.childNodes;
          else if (node.tagName === "SLOT") {
            const assigned = node.assignedNodes();
            children = assigned.length ? assigned : node.childNodes;
          } else children = node.childNodes;
        }
      }
      if (depth >= 256 && children.length) counts.scan_limited = true;
      return { node, entry, children, next: 0, depth };
    }
    const stack = document.documentElement ? [enter(document.documentElement, null, 0)] : [];
    while (stack.length && !counts.scan_limited) {
      const frame = stack[stack.length - 1];
      if (frame.next < frame.children.length) {
        if (nodeCount >= 40000 || elements.length >= 10000) { counts.scan_limited = true; break; }
        const child = frame.children[frame.next++];
        if (!tree.has(child)) stack.push(enter(child, frame.node, frame.depth + 1));
      } else { frame.entry.end = elements.length; stack.pop(); }
    }
    if (counts.scan_limited) return fail("LIST_NOT_RECOGNIZED");
    if (counts.iframes) warnings.add("IFRAMES_IGNORED");
    const parentOf = node => tree.get(node)?.parent || null;
    const childrenOf = node => tree.get(node)?.children || [];
    const closest = (node, selector) => {
      for (let at = node; at; at = parentOf(at)) if (at.nodeType === 1 && at.matches(selector)) return at;
      return null;
    };
    const contains = (outer, inner) => {
      for (let at = inner; at; at = parentOf(at)) if (at === outer) return true;
      return false;
    };
    const descendants = (node, selector) => {
      const entry = tree.get(node);
      return entry ? elements.slice(entry.index + 1, entry.end).filter(item => item.matches(selector)) : [];
    };
    const visibility = new WeakMap();
    function visible(node) {
      if (!node || node.nodeType !== 1) return true;
      if (visibility.has(node)) return visibility.get(node);
      const parent = parentOf(node);
      let result = !node.hidden && !node.hasAttribute("inert")
        && node.getAttribute("aria-hidden")?.toLowerCase().trim() !== "true" && (!parent || visible(parent));
      if (result && parent?.tagName === "DETAILS" && !parent.open && node.tagName !== "SUMMARY") result = false;
      if (result) {
        const style = window.getComputedStyle(node);
        result = style.display !== "none" && style.visibility !== "hidden"
          && style.visibility !== "collapse" && style.contentVisibility !== "hidden" && style.opacity !== "0";
      }
      visibility.set(node, result); return result;
    }
    function text(node, maximum, controls = false) {
      const pieces = [];
      let length = 0, visited = 0, invalid = false;
      function visit(item) {
        if (invalid) return;
        visited += 1; readNodes += 1;
        if (visited > 250 || readNodes > 40000) {
          invalid = true; truncated = true;
          if (readNodes > 40000) textLimitReached = true;
          return;
        }
        if (item.nodeType === 3) {
          const value = normalize(item.nodeValue || "");
          if (value) {
            length += value.length + (pieces.length ? 1 : 0);
            if (length > maximum) invalid = true;
            else pieces.push(value);
          }
        } else if (item.nodeType === 1 && !IGNORED.has(item.tagName) && visible(item)
          && (controls || !item.matches('button,[role="button"]'))) {
          if (item !== node && item.matches(TABLES)) return;
          for (const child of childrenOf(item)) visit(child);
        }
      }
      if (node && visible(node)) visit(node);
      if (invalid) { warnings.add("FIELD_TOO_LONG"); return null; }
      const result = pieces.join(" ");
      return result && !/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/u.test(result) ? result : null;
    }
    function descriptor(value) {
      const label = labelText(value || "");
      if (["mottagare", "betalningsmottagare", "fakturautställare", "leverantör", "avsändare"].includes(label)) return { field: "counterparty" };
      const amount = label.match(/^(?:belopp|summa|att betala|belopp att betala)(?:\s*(?:\(([a-z]{3})\)|([a-z]{3})))?$/u);
      if (amount) return { field: "amount", currency: (amount[1] || amount[2] || "").toUpperCase() || null };
      if (["förfallodatum", "förfallodag", "sista betalningsdag"].includes(label)) return { field: "date", kind: "invoice_due_date" };
      if (["betalningsdatum", "betaldatum", "betalningsdag", "utförandedatum"].includes(label)) return { field: "date", kind: "bank_payment_date" };
      if (label === "datum") return { field: "date", kind: "unknown" };
      if (["status", "betalningsstatus", "betalstatus"].includes(label)) return { field: "status" };
      if (["ocr", "ocr-nummer", "ocr nummer", "referens", "referensnummer", "fakturanummer", "faktura-nr"].includes(label)) return { field: "reference" };
      if (label === "valuta") return { field: "currency" };
      return null;
    }
    function parseDate(value) {
      if (!value) return null;
      let year, month, day, match;
      if ((match = value.match(/^(\d{4})-(\d{2})-(\d{2})$/u))) [, year, month, day] = match;
      else if ((match = value.match(/^(\d{1,2})[/.](\d{1,2})[/.](\d{4})$/u))) [, day, month, year] = match;
      else {
        const months = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober", "november", "december"];
        match = value.toLocaleLowerCase("sv-SE").match(/^(\d{1,2}) ([a-zåäö]+) (\d{4})$/u);
        if (!match || !months.includes(match[2])) return null;
        day = match[1]; month = String(months.indexOf(match[2]) + 1); year = match[3];
      }
      const iso = year + "-" + String(month).padStart(2, "0") + "-" + String(day).padStart(2, "0");
      const parsed = new Date(iso + "T00:00:00Z");
      return Number(year) > 0 && Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === iso ? iso : null;
    }
    function parseAmount(value, currencies, payment) {
      if (!value) return null;
      const match = value.match(/^(?:(SEK|EUR|USD|GBP|NOK|DKK|kr)\s*)?([−+-]?)(\d+(?:[ .]\d{3})*)(?:,(\d{2}))?(?:\s*(SEK|EUR|USD|GBP|NOK|DKK|kr))?$/iu);
      if (!match) return null;
      const codes = [...currencies, match[1], match[5]].filter(Boolean).map(x => x.toUpperCase()).filter(x => x !== "KR");
      if (codes.some(x => !CURRENCIES.has(x)) || new Set(codes).size > 1) return null;
      if (!payment && ["-", "−"].includes(match[2])) { warnings.add("CREDIT_NOTE_IGNORED"); return null; }
      const digits = match[3].replace(/[ .]/gu, "");
      if (digits.length > 17) return null;
      const minor = BigInt(digits) * 100n + BigInt(match[4] || "0");
      if (minor <= 0n || minor > MAX_MINOR) return null;
      return { amount_minor: String(minor), currency: codes[0] || null };
    }
    const headingValues = new Map();
    for (const heading of elements.filter(node => node.matches(HEADINGS) && visible(node) && !closest(node, EXCLUDED))) {
      const value = text(heading, 90, true);
      if (value) headingValues.set(heading, labelText(value));
    }
    const outgoing = source === "nordea" && /^\/payments\/outgoing\/?$/u.test(location.pathname);
    mark("route.outgoing", outgoing);
    mark("page.structure", elements.length, counts.tables, counts.rows, counts.cells, counts.open_shadow_roots, counts.iframes);
    // Heading flags are structural only: exact allowlisted labels, never text.
    const headingCodes = new Map([["faktura",1],["fakturadetaljer",2],["status",3],["ocr",4],["bankgiro",5],["betalning",6]]);
    for (const node of elements.filter(n => n.matches("h1,h2,h3"))) {
      if (!visible(node)) continue;
      const value = text(node,90,true);
      mark("page.heading", Number(node.tagName[1]), headingCodes.get(labelText(value || "")) || 0,
        !!closest(node,"aside"), !!closest(node,EXCLUDED), !!closest(node,'[role="document"]'));
    }
    const tabStates = new Map([["osignerade", "draft"], ["kommande", "scheduled"], ["avvisade", "failed"]]);
    // A visible tab can include a numeric badge. Strip only a complete
    // trailing integer from these three allowlisted labels, not arbitrary text.
    function paymentTabLabel(value) {
      const match = labelText(value || "").match(/^(osignerade|kommande|avvisade)(?:\s*\(?[0-9]{1,6}\)?)?$/u);
      return match ? match[1] : null;
    }
    function selectedPaymentTab(container) {
      if (!outgoing) return null;
      const scope = container.tagName === "NWCC-TABLE3" ? document.body : (closest(container, 'main,[role="main"]') || document.body);
      const selected = descendants(scope, '[role="tab"][aria-selected="true"],[aria-current="page"],button[aria-pressed="true"]')
        .filter(node => visible(node) && !closest(node, EXCLUDED) && paymentTabLabel(text(node, 90, true)));
      mark("nordea.tab", selected.length, descendants(scope,'[role="tab"][aria-selected="true"]').filter(visible).length);
      if (selected.length !== 1) return null;
      const tab = selected[0], label = paymentTabLabel(text(tab, 90, true)), state = tabStates.get(label);
      if (!state) return null;
      const panel = closest(container, '[role="tabpanel"]');
      if (panel && tab.getAttribute("aria-controls") && panel.id !== tab.getAttribute("aria-controls")) { mark("nordea.panel_mismatch"); return null; }
      return {state, label: {osignerade:"Osignerade",kommande:"Kommande",avvisade:"Avvisade"}[label]};
    }
    function contexts(container) {
      const candidates = new Set();
      if (selectedPaymentTab(container)) candidates.add("payments");
      // Closest semantic section wins. A navigation label or sibling invoice
      // section cannot qualify an unrelated financial table.
      for (let scope = closest(container, SECTIONS) || document.body; scope; scope = closest(parentOf(scope), SECTIONS)) {
        for (const [heading, value] of headingValues) {
          if (!contains(scope, heading)) continue;
          const headingSection = closest(heading, SECTIONS);
          if (headingSection !== scope && headingSection !== null) continue;
          if (["e-faktura", "e-fakturor", "mottagna e-fakturor", "fakturor", "faktura", "obetalda fakturor"].includes(value)) candidates.add("invoices");
          if (source === "nordea" && ["kommande uppdrag", "kommande betalningar"].includes(value)) candidates.add("payments");
        }
        if (candidates.size || scope === document.body) break;
      }
      return candidates;
    }
    function makeRecord(fields, view, tab = null) {
      const payee = fields.get("counterparty"), amount = fields.get("amount"), date = fields.get("date");
      mark("record.fields", !!payee?.value, !!amount?.value, !!date?.value);
      if (!payee?.value || !amount?.value || !date?.value) return null;
      const displayed = parseDate(date.value);
      const money = parseAmount(amount.value, [amount.currency, fields.get("currency")?.value], view === "payments");
      mark("record.parse", !!displayed, !!money);
      if (!displayed || !money) return null;
      const explicitStatus = fields.get("status")?.value || null;
      const status = explicitStatus || tab?.label || null;
      const state = view === "payments" ? (explicitStatus ? PAYMENT_STATUSES.get(labelText(explicitStatus)) : tab?.state) : "unknown";
      if (view === "payments") mark("record.status", !!state, !tab || state === tab.state, date.kind === "bank_payment_date" || !!(tab && date.kind === "unknown"));
      if (view === "payments" && (!state || (tab && state !== tab.state) || (date.kind !== "bank_payment_date" && !(tab && date.kind === "unknown")))) return null;
      if (view === "invoices" && date.kind === "unknown") return null;
      if (!money.currency) warnings.add("CURRENCY_UNKNOWN");
      return { row_index: 0, counterparty: payee.value, ...money, displayed_date: displayed,
        date_kind: tab && view === "payments" && date.kind === "unknown" ? "bank_payment_date" : date.kind, status_original: status, payment_state: state,
        source_record_id: null, reference: fields.get("reference")?.value || null };
    }
    const candidates = [], matchedTables = [];
    let rejected = 0, scannedRows = 0;
    function cellsFor(row, table) {
      const cells = descendants(row, CELLS).filter(cell => closest(cell, ROWS) === row && closest(cell, TABLES) === table);
      // The live NWCC table exposes an additional ARIA cell outside its
      // NWCC-TD3 columns. It is not a payment column (including on the group
      // row). Only use the observed native component columns in this view.
      if (outgoing && table.tagName === "NWCC-TABLE3") {
        const components = cells.filter(cell => cell.tagName === "NWCC-TD3");
        mark("nordea.columns", cells.length, components.length);
        return components;
      }
      return cells;
    }
    function hasSpans(cells) {
      return cells.some(cell => ["colspan", "rowspan", "aria-colspan", "aria-rowspan"]
        .some(attr => ![null, "1"].includes(cell.getAttribute(attr))));
    }
    function payeeCellText(cell, read = text) {
      const full = read(cell, 200);
      // Some Nordea rows show the recipient plus a separate bankgiro line.
      // Only remove a distinct trailing numeric bankgiro/postgiro-shaped
      // sibling; never reinterpret it as OCR or include it in the output.
      const parts = childrenOf(cell).filter(node => node.nodeType === 1 && visible(node) && !node.matches('button,[role="button"]'));
      if (parts.length === 2) {
        const first = read(parts[0], 200), second = read(parts[1], 60);
        if (first && second && /^[0-9]{3,4}-[0-9]{1,4}$/u.test(second) && full === first + " " + second) return first;
      }
      // NWCC recipient content may have an extra wrapper around the two
      // lines. Remove only an independently rendered numeric giro line.
      if (cell.tagName === "DIV" && full) {
        const leaves = descendants(cell, "div,span,p").filter(node => visible(node) && !childrenOf(node).some(child => child.nodeType === 1));
        const last = leaves[leaves.length - 1];
        const suffix = last && read(last, 60);
        if (suffix && /^[0-9]{3,7}-[0-9]{1,4}$/u.test(suffix) && full.endsWith(" " + suffix))
          return full.slice(0, -suffix.length - 1);
      }
      return full;
    }
    // The visual value may be split across inline nodes, or repeated in a
    // screen-reader representation inside the NWCC value DIV. Never search
    // for an arbitrary number substring: require complete, unambiguous
    // date/amount representations within the already mapped column.
    // A value cell can expose a visually rendered representation with
    // aria-hidden=true, alongside a clipped screen-reader-only description.
    // This is intentionally limited to the already identified NWCC value
    // DIV, never the surrounding account group, labels or arbitrary page.
    function nordeaVisualText(root, maximum) {
      if (!visible(root)) return null;
      const pieces = [];
      let length = 0, visited = 0, clipped = 0, aria = 0, invalid = false;
      function visit(node) {
        if (invalid) return;
        if (++visited > 250 || ++readNodes > 40000) {
          invalid = true;
          if (readNodes > 40000) textLimitReached = true;
          return;
        }
        if (node.nodeType === 3) {
          const value = normalize(node.nodeValue || "");
          if (value) {
            length += value.length + (pieces.length ? 1 : 0);
            if (length > maximum) { invalid = true; return; }
            pieces.push(value);
          }
          return;
        }
        if (node.nodeType !== 1 || IGNORED.has(node.tagName)
            || node.hidden || node.hasAttribute("inert")
            || node.matches('button,[role="button"],a,[contenteditable],[role="document"]')) return;
        const style = window.getComputedStyle(node);
        if (style.display === "none" || ["hidden","collapse"].includes(style.visibility)
            || style.contentVisibility === "hidden" || style.opacity === "0") return;
        const clip = (style.clip || "").replace(/\s+/gu,"");
        const clipPath = (style.clipPath || "").replace(/\s+/gu,"");
        const dimension = value => /^\d+(?:\.\d+)?px$/u.test(value || "") && parseFloat(value) <= 1;
        const screenReaderOnly = /^rect\((?:0(?:px)?[,]?){4}\)$/u.test(clip)
          || /^inset\((?:50|100)%\)$/u.test(clipPath)
          || (["absolute","fixed"].includes(style.position)
              && dimension(style.width) && dimension(style.height)
              && ["hidden","clip"].includes(style.overflow));
        if (screenReaderOnly) { clipped++; return; }
        if (node.getAttribute("aria-hidden")?.toLowerCase() === "true") aria++;
        for (const child of childrenOf(node)) visit(child);
      }
      visit(root);
      mark("nordea.visual",visited,clipped,aria,invalid);
      const value = pieces.join(" ");
      return !invalid && value && !/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/u.test(value) ? value : null;
    }
    function nordeaValue(cell, field, maximum) {
      const raw = text(cell, maximum);
      const rendered = typeof cell.innerText === "string" && cell.innerText.length <= maximum
        && !descendants(cell,"input,textarea,select,[contenteditable]").length
        ? normalize(cell.innerText) : null;
      const visual = nordeaVisualText(cell,maximum);
      const variants = [...new Set([raw,rendered,visual].filter(Boolean))];
      const accepted = new Map();
      const labels = field.field === "date"
        ? /^(?:betalningsdag|betalningsdatum|betaldatum|datum)\s*:?\s+/iu
        : /^(?:belopp(?:\s*\(SEK\))?)\s*:?\s+/iu;
      function clean(value) {
        let v = normalize(value.replace(/[\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]/gu,""));
        v = v.replace(labels,"");
        if (field.field === "date") v = v.replace(/(?<=\d)\s*([\-/.])\s*(?=\d)/gu,"$1");
        else v = v.replace(/(?<=\d)\s*,\s*(?=\d)/gu,",");
        return v;
      }
      const decode = v => {
        if (field.field === "date") {
          const iso = parseDate(v);
          return iso ? {key:iso,value:iso} : null;
        }
        const amount = parseAmount(v,[field.currency],true);
        return amount ? {key:amount.amount_minor,value:v,currency:amount.currency} : null;
      };
      function combine(items) {
        if (!items.length || items.some(x => x.key !== items[0].key)) return null;
        const currencies = new Set(items.map(x=>x.currency).filter(Boolean));
        if (currencies.size > 1) return null;
        return items.find(x=>x.currency) || items[0];
      }
      function decodeVariant(value) {
        const v = clean(value);
        const full = decode(v);
        if (full) return full;
        // Only a completely consumed sequence of equivalent values is
        // accepted, e.g. desktop and accessibility dates. No partial match.
        const words = v.split(" ");
        if (words.length > 20) return null;
        const possibilities = [];
        function walk(index, items) {
          if (possibilities.length > 32 || items.length > 4) return;
          if (index === words.length) {
            if (items.length > 1) possibilities.push(items);
            return;
          }
          for (let end=index+1; end<=Math.min(index+8,words.length); end++) {
            const item = decode(clean(words.slice(index,end).join(" ")));
            if (item) walk(end,[...items,item]);
          }
        }
        walk(0,[]);
        if (!possibilities.length || possibilities.length > 32 || possibilities.some(items=>!combine(items))) return null;
        return combine(possibilities.map(combine));
      }
      for (const variant of variants) {
        const decoded = decodeVariant(variant);
        if (decoded) accepted.set(variant,decoded);
      }
      // Even when no text parses, emit only counts and structural flags.
      // No raw date, amount, arbitrary text or DOM attributes leave the page.
      mark("nordea.value",field.field === "date" ? 1 : 2,
        variants.length,accepted.size,raw?.length || 0,rendered?.length || 0,
        !!raw && labels.test(raw),!!raw && /[\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]/u.test(raw),
        !!raw && /\d\s+[-,/.]\s*\d|\d[-,/.]\s+\d/u.test(raw));
      // Do not use the rendered variant to override conflicting explicit
      // complete values. A non-parsing raw representation may contain
      // accessibility labels; the rendered value is still confined to this
      // already mapped financial cell.
      const result = combine([...accepted.values()]);
      // If none of the whole representations is usable, describe the
      // bounded value subtree structurally. Only fixed tag codes, lengths,
      // counts and classification flags are retained, never actual values.
      if (!result) {
        const tagCodes = ["DIV","SPAN","P","TIME","STRONG","B","SMALL","NWCC-TD3"];
        for (const node of descendants(cell,"*").slice(0,24)) {
          const value = text(node,maximum);
          const shape = value ? clean(value) : "";
          mark("nordea.value_node",field.field === "date" ? 1 : 2,
            tagCodes.indexOf(node.tagName)+1,childrenOf(node).filter(n=>n.nodeType===1).length,
            !!closest(node,'[aria-hidden="true"]'),visible(node),value?.length||0,
            !!decode(shape),/\d/u.test(shape),/[a-zåäö]/iu.test(shape));
        }
      }
      return result?.value || null;
    }
    function readFields(mapping, cells, tab = null) {
      const fields = new Map();
      for (const [index, field] of mapping.entries()) {
        if (!field) continue;
        if (fields.has(field.field)) return null;
        const maximum = field.field === "counterparty" ? 200 : field.field === "status" ? 300 : field.field === "reference" ? 160 : 100;
        let cell = cells[index];
        if (tab && cell.tagName === "NWCC-TD3" && cell.getAttribute("role") === "cell") {
          // The observed component has a SPAN for the responsive column
          // label and one DIV for its actual value. Never concatenate them.
          const children = childrenOf(cell).filter(node => node.nodeType === 1);
          const content = children.filter(node => node.tagName === "DIV" && visible(node));
          mark("nordea.cell", index, content.length, children.length, children.filter(n => n.tagName === "SPAN").length);
          if (content.length !== 1 || children.some(node => !["DIV", "SPAN"].includes(node.tagName))) return null;
          cell = content[0];
        }
        const nwcc = tab && cells[index].tagName === "NWCC-TD3";
        const value = nwcc && ["date","amount"].includes(field.field)
          ? nordeaValue(cell,field,maximum)
          : tab && field.field === "counterparty" ? payeeCellText(cell) : text(cell,maximum);
        fields.set(field.field, { ...field, value });
      }
      return fields;
    }
    const visibleTables = elements.filter(node => node.matches(TABLES) && visible(node) && !closest(node, EXCLUDED));
    if (visibleTables.length > 25) return fail("LIST_NOT_RECOGNIZED");
    for (const table of visibleTables) {
      const context = contexts(table);
      mark("table.context", table.tagName === "NWCC-TABLE3", context.has("payments"), context.has("invoices"));
      if (context.size !== 1) continue;
      const view = [...context][0];
      const tab = view === "payments" ? selectedPaymentTab(table) : null;
      if (outgoing && view === "payments" && !tab) continue;
      let mapping = null, recognized = false, groupSeen = false, dataSeen = false;
      for (const row of descendants(table, ROWS).filter(node => closest(node, TABLES) === table && visible(node))) {
        scannedRows += 1;
        if (scannedRows > 1000) { counts.scan_limited = true; return fail("LIST_NOT_RECOGNIZED"); }
        const cells = cellsFor(row, table);
        mark("table.row", cells.length, ...cells.slice(0,16).map(c => c.getAttribute("role") === "columnheader" ? 1 : c.getAttribute("role") === "cell" ? 2 : 0));
        if (!cells.length || cells.length > 16) continue;
        // Nordea inserts a single account heading above the actual data.
        // A full-width cell is a structural boundary, not a transaction.
        // Do not read its text (which can contain the account ID and balance).
        // A second group, a separator after data, or an arbitrary span fails closed.
        if (mapping && tab && cells.length === 1 && hasSpans(cells)) {
          const cell = cells[0];
          const colspan = cell.getAttribute("colspan") || cell.getAttribute("aria-colspan");
          const rowspan = cell.getAttribute("rowspan") || cell.getAttribute("aria-rowspan");
          if (groupSeen || dataSeen || colspan !== String(mapping.length) || (rowspan && rowspan !== "1"))
            return fail("MULTIPLE_ACCOUNT_LISTS");
          groupSeen = true;
          continue;
        }
        const header = closest(row, "thead") !== null
          || cells.every(cell => cell.tagName === "TH" || cell.getAttribute("role") === "columnheader");
        // Real Nordea desktop: five NWCC-TD3 columnheaders, then two
        // columnheaders for the account group, then five cells per payment
        // (first cell is itself a columnheader). The group has no colspan.
        // Do not read account-group content, and never merge multiple groups.
        if (table.tagName === "NWCC-TABLE3" && tab && mapping && header
            && [4,5].includes(mapping.length) && cells.length === 2
            && cells.every(cell => cell.tagName === "NWCC-TD3" && cell.getAttribute("role") === "columnheader")) {
          if (groupSeen || dataSeen) return fail("MULTIPLE_ACCOUNT_LISTS");
          groupSeen = true;
          mark("nordea.account_group");
          continue;
        }
        if (header) {
          if (recognized && table.tagName === "NWCC-TABLE3" && tab) return fail("MULTIPLE_ACCOUNT_LISTS");
          const proposed = hasSpans(cells) ? [] : cells.map(cell => descriptor(text(cell, 100, true)));
          const fields = proposed.filter(Boolean).map(field => field.field);
          mark("table.header", ...proposed.map(f => ["counterparty","amount","date","status","reference","currency"].indexOf(f?.field) + 1));
          mapping = ["counterparty", "amount", "date"].every(field => fields.includes(field))
            && fields.length === new Set(fields).size
            && (view !== "payments" || fields.includes("status") || tab) ? proposed : null;
          if (mapping && recognized) return fail("MULTIPLE_ACCOUNT_LISTS");
          if (mapping) recognized = true;
          continue;
        }
        if (!mapping) continue;
        dataSeen = true;
        // Keep scanning headers in every table after the output limit so a
        // second account cannot be hidden behind a long first list.
        if (candidates.length >= MAX_ROWS) { truncated = true; continue; }
        if (hasSpans(cells) && source === "nordea" && view === "payments") return fail("MULTIPLE_ACCOUNT_LISTS");
        if (cells.length !== mapping.length || hasSpans(cells)) { rejected += 1; continue; }
        const fields = readFields(mapping, cells, tab), record = fields && makeRecord(fields, view, tab);
        mark("table.record", !!fields, !!record);
        if (record) candidates.push({ record, view, layout: table.tagName === "TABLE" ? "table" : "roles", table });
        else rejected += 1;
      }
      if (recognized) matchedTables.push(table);
    }
    if (matchedTables.length > 1) return fail("MULTIPLE_ACCOUNT_LISTS");
    if (new Set(candidates.map(item => item.view)).size > 1) return fail("LIST_NOT_RECOGNIZED");
    // Observed Kivra detail layout: title plus sender/received-date pair,
    // amount heading inside the due-date card, status pair, and OCR under a
    // separate details heading. Bind by structural ownership, not page text
    // or coordinates. Never use the received date as a payment due date.
    function kivraDetail() {
      // Kivra renders the actual invoice summary and details in an ASIDE.
      // Only this adapter may opt in to one such panel, identified by an
      // exact visible Fakturadetaljer heading. Other ASIDEs and document
      // preview regions remain excluded, including inside the chosen panel.
      const excluded = 'nav,header,footer,[role="navigation"],[role="banner"],[role="contentinfo"],[role="document"],iframe,object,embed,table,[role="table"],[role="grid"]';
      const baseEligible = node => visible(node) && !closest(node, excluded);
      const matchingHeadings = (tag, label) => elements.filter(n => n.tagName === tag && baseEligible(n) && labelText(text(n,90,true) || "") === label);
      const detailCandidates = matchingHeadings("H2","fakturadetaljer");
      const panel = detailCandidates.length === 1 ? closest(detailCandidates[0],"aside") : null;
      const eligible = node => baseEligible(node) && (!closest(node,"aside") || closest(node,"aside") === panel);
      const kids = node => childrenOf(node).filter(n => n.nodeType === 1 && visible(n));
      const headings = (tag, label) => matchingHeadings(tag,label).filter(eligible);
      const titles = headings("H1","faktura"), details = headings("H2","fakturadetaljer");
      mark("kivra.headings", titles.length, details.length, !!panel);
      if (detailCandidates.length > 1) { mark("kivra.fail.duplicate_details"); return {recognized:true,record:null}; }
      if (!titles.length || !details.length) {
        // Safe structural inventory for the unsupported list, not financial
        // values, URLs, IDs or navigation actions.
        const links=elements.filter(n=>n.matches('a[href]') && visible(n));
        const buttons=elements.filter(n=>n.matches('button,[role="button"],[role="link"]') && visible(n));
        mark("kivra.list_structure",links.length,buttons.length,
          elements.filter(n=>n.matches('li,[role="listitem"]') && visible(n)).length);
        const routeWords=["inbox","mail","message","messages","invoice","invoices","payment","payments","document","documents","letter","letters","bills","bill","pay"];
        for(const link of links.slice(0,40)) {
          try {
            const url=new URL(link.getAttribute("href"),location.origin);
            if(url.origin!==location.origin || url.username || url.password) continue;
            const parts=url.pathname.split("/").filter(Boolean).slice(0,10);
            const codes=parts.map(part=>routeWords.includes(part.toLowerCase())?routeWords.indexOf(part.toLowerCase())+1
              : /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/iu.test(part)?30
              : /^\d+$/u.test(part)?31:32);
            mark("kivra.list_link",!!url.search,!!url.hash,...codes);
          } catch {}
        }
        return {recognized:false};
      }
      const invalid = {recognized:true, record:null};
      if (titles.length !== 1 || details.length !== 1) return (mark("kivra.fail.unique_headings"), invalid);
      const title = titles[0], detail = details[0], detailBox = parentOf(detail);
      if (!detailBox || detailBox.tagName !== "DIV") return (mark("kivra.fail.detail_container"), invalid);
      // Locate the invoice's common containing view.
      let scope = parentOf(title);
      while (scope && !contains(scope, detail)) scope = parentOf(scope);
      if (!scope || !eligible(scope)) return (mark("kivra.fail.common_scope"), invalid);
      const titleBox = kids(parentOf(title));
      if (titleBox.length !== 2 || titleBox[0] !== title || titleBox[1].tagName !== "DIV") return (mark("kivra.fail.title_shape"), invalid);
      const senderPair = kids(titleBox[1]);
      if (senderPair.length !== 2 || senderPair.some(n => n.tagName !== "P")) return (mark("kivra.fail.sender_shape"), invalid);
      const received = text(senderPair[1], 100);
      const sender = text(senderPair[0], 200);
      mark("kivra.sender", !!sender, !!received, /inkommet/iu.test(received || ""));
      if (!sender || !received || !/^(?:[•·]\s*)?inkommet\s*:?[\s]+/iu.test(received)) return (mark("kivra.fail.sender_received"), invalid);
      // Only the identified invoice view may supply values. A visible
      // summary may be a separate sibling ASIDE, and DOM order can differ
      // from visual order. Require exactly one amount heading, one explicit
      // due-date paragraph and one status heading in the same summary scope.
      // Exclude the details block, document previews and unrelated asides.
      const cleanValue = value => normalize(value.replace(/[\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]/gu,""));
      function representations(node) {
        const raw = text(node,100);
        const rendered = typeof node.innerText === "string" && node.innerText.length <= 100
          && !descendants(node,'[role="document"],iframe,object,embed,table,input,textarea,select,[contenteditable]').length
          ? node.innerText : null;
        return [...new Set([raw,rendered].filter(Boolean).map(cleanValue))];
      }
      function summary(root) {
        const inSummary = node => baseEligible(node) && !contains(detailBox,node)
          && (root.tagName === "ASIDE" ? closest(node,"aside") === root : !closest(node,"aside"));
        const dateNodes = [], amountNodes = [];
        const statuses = matchingHeadings("H3","status").filter(n=>contains(root,n) && inSummary(n));
        for (const node of descendants(root,"p,h2")) {
          const permitted = inSummary(node);
          if (!permitted) {
            if (node.tagName === "H2" && !contains(detailBox,node)) mark("kivra.summary_element",2,false,false,false,0);
            continue;
          }
          const values = representations(node);
          if (node.tagName === "P") {
            const candidates = values.map(v=>v.match(/^förfallodag\s*:?\s*(?=\d)(.+)$/iu)).filter(Boolean);
            if (!candidates.length) continue;
            const parsed = candidates.map(x=>parseDate(x[1]));
            mark("kivra.summary_element",1,true,true,parsed.every(Boolean),values.length);
            if (parsed.some(x=>!x) || new Set(parsed).size !== 1) return {invalid:true};
            dateNodes.push(parsed[0]);
          } else {
            const candidates = values.filter(v=>/(?:kr|SEK)$/iu.test(v)).map(v=>({raw:v,parsed:parseAmount(v,["SEK"],false)}));
            const parsed = candidates.filter(x=>x.parsed);
            mark("kivra.summary_element",2,true,candidates.length>0,parsed.length>0,values.length);
            if (parsed.length && new Set(parsed.map(x=>x.parsed.amount_minor)).size !== 1) return {invalid:true};
            if (parsed.length) amountNodes.push(parsed[0].raw);
          }
        }
        mark("kivra.summary_scope",root.tagName==="ASIDE",dateNodes.length,amountNodes.length,statuses.length);
        return {dates:dateNodes,amounts:amountNodes,statuses};
      }
      const primary = summary(panel || scope);
      if (primary.invalid) return (mark("kivra.fail.amount_date_parse"), invalid);
      let chosen = primary, chosenRoot = panel || scope;
      // A distinct summary ASIDE is only eligible if the detail ASIDE has
      // no financial summary at all, and exactly one other ASIDE in the
      // invoice's common view contains the complete, unambiguous summary.
      if (panel && !primary.dates.length && !primary.amounts.length && !primary.statuses.length) {
        const others = descendants(scope,"aside").filter(n=>n!==panel && !contains(n,panel) && !contains(panel,n) && baseEligible(n));
        if (others.length > 12) return (mark("kivra.fail.summary_count"), invalid);
        const candidates = others.map(root=>({root,report:summary(root)})).filter(({report})=>report.invalid || (report.dates.length && report.amounts.length && report.statuses.length));
        if (candidates.length === 1 && !candidates[0].report.invalid) {
          chosen = candidates[0].report;
          chosenRoot = candidates[0].root;
        } else if (candidates.length) return (mark("kivra.fail.summary_count"), invalid);
      }
      mark("kivra.summary_candidates",chosen.dates.length,chosen.amounts.length);
      const summaries = chosen.dates.length === 1 && chosen.amounts.length === 1
        ? [{date:chosen.dates[0],amount:chosen.amounts[0]}] : [];
      mark("kivra.summary_count",summaries.length);
      if (summaries.length !== 1) return (mark("kivra.fail.summary_count"), invalid);
      mark("kivra.amount_date",true,true,true);
      const statusNodes = chosen.statuses;
      const ocrNodes = headings("H3","ocr").filter(n => contains(detailBox,n));
      mark("kivra.status_ocr_count", statusNodes.length, ocrNodes.length);
      if (statusNodes.length !== 1 || ocrNodes.length > 1) return (mark("kivra.fail.status_ocr_count"), invalid);
      function paired(heading, tag, max, root = null) {
        const siblings = kids(parentOf(heading));
        const value = siblings[1];
        if (siblings.length !== 2 || siblings[0] !== heading || value.tagName !== tag
            || !(root ? baseEligible(value) && contains(root,value) && closest(value,"aside") === closest(heading,"aside") : eligible(value))) return null;
        return text(value,max);
      }
      const status = paired(statusNodes[0],"DIV",100,chosenRoot);
      if (!status) return (mark("kivra.fail.status_pair"), invalid);
      const ocr = ocrNodes.length ? paired(ocrNodes[0],"P",160) : null;
      if (ocrNodes.length && (!ocr || !/^\d{2,40}$/u.test(ocr))) return (mark("kivra.fail.ocr_pair"), invalid);
      const fields = new Map([
        ["counterparty",{value:sender}],["amount",{value:summaries[0].amount,currency:"SEK"}],
        ["date",{value:summaries[0].date,kind:"invoice_due_date"}],["status",{value:status}],
      ]);
      if (ocr) fields.set("reference",{value:ocr});
      return {recognized:true,record:makeRecord(fields,"invoices"),scope};
    }
    if (source === "kivra" && !matchedTables.length) {
      const detail = kivraDetail();
      if (detail.recognized) {
        if (!detail.record) return fail("LIST_NOT_RECOGNIZED");
        candidates.push({record:detail.record,view:"invoices",layout:"details",table:detail.scope});
      }
    }
    // One open Kivra invoice may use labelled dt/dd pairs. Multiple amounts,
    // identities or detail lists are rejected rather than choosing the first.
    if (source === "kivra" && !matchedTables.length && !candidates.length) {
      const lists = elements.filter(node => node.tagName === "DL" && visible(node) && !closest(node, EXCLUDED));
      let qualified = 0;
      for (const list of lists.slice(0, 25)) {
        const context = contexts(list);
        if (context.size !== 1 || !context.has("invoices")) continue;
        const fields = new Map();
        let ambiguous = false;
        const terms = descendants(list, "dt").filter(node => closest(node, "dl") === list && visible(node));
        for (const term of terms.slice(0, 30)) {
          const field = descriptor(text(term, 100));
          if (!field) continue;
          if (fields.has(field.field)) { ambiguous = true; break; }
          const siblings = childrenOf(parentOf(term)).filter(node => node.nodeType === 1 && visible(node));
          const index = siblings.indexOf(term), value = siblings[index + 1];
          if (!value || value.tagName !== "DD" || siblings[index + 2]?.tagName === "DD") { ambiguous = true; break; }
          const maximum = field.field === "counterparty" ? 200 : field.field === "status" ? 300 : field.field === "reference" ? 160 : 100;
          fields.set(field.field, { ...field, value: text(value, maximum) });
        }
        if (["counterparty", "amount", "date"].every(field => fields.has(field))) {
          qualified += 1;
          const record = !ambiguous && terms.length <= 30 && makeRecord(fields, "invoices");
          if (record) candidates.push({ record, view: "invoices", layout: "details", table: list });
          else rejected += 1;
        }
      }
      if (qualified > 1 || lists.length > 25) return fail("LIST_NOT_RECOGNIZED");
    }
    // Alternate Kivra details: only explicit adjacent label/value leaves in one
    // invoice scope. Never traverse document previews or read unlabelled text.
    if (source === "kivra" && !matchedTables.length && !candidates.length && rejected === 0) {
      // Cards must expose their own explicitly labelled amount, due date and
      // recipient. Never associate a shared total with any card.
      const cardSelector = 'article,li,[role="listitem"]';
      const paymentOverview = [...headingValues.values()].includes("betalning");
      const groups = new Map();
      for (const node of elements) {
        if (!node.matches("div,span,p,strong,label") || !visible(node) || closest(node, EXCLUDED + ',dl,table,[role="table"],[role="grid"],[role="document"],iframe,object,embed')) continue;
        if (childrenOf(node).some(child => child.nodeType === 1)) continue;
        const field = descriptor(text(node, 100));
        if (!field) continue;
        const card = paymentOverview ? closest(node, cardSelector) : null;
        const scope = card || closest(node, SECTIONS);
        if (!scope || (!card && (contexts(scope).size !== 1 || !contexts(scope).has("invoices")))) continue;
        const siblings = childrenOf(parentOf(node)).filter(child => child.nodeType === 1 && visible(child));
        const next = siblings[siblings.indexOf(node) + 1];
        if (!next || !next.matches("div,span,p,strong") || descendants(next, '[role="document"],iframe,object,embed,table,input,textarea').length) continue;
        if (siblings.length !== 2) continue;
        const value = text(next, field.field === "counterparty" ? 200 : field.field === "reference" ? 160 : 100);
        if (!value || descriptor(value)) continue;
        if (!groups.has(scope)) groups.set(scope, {fields: new Map(), ambiguous: false});
        const group = groups.get(scope);
        if (group.fields.has(field.field)) group.ambiguous = true;
        group.fields.set(field.field, {...field, value});
      }
      const scopes = [...groups.keys()];
      const separateCards = paymentOverview && scopes.every(scope => scope.matches(cardSelector))
        && scopes.every((scope, index) => scopes.every((other, j) => index === j || (!contains(scope, other) && !contains(other, scope))));
      if (groups.size === 1 || separateCards) {
        for (const [scope, group] of groups) {
          const record = !group.ambiguous && makeRecord(group.fields, "invoices");
          if (record && candidates.length < MAX_ROWS) candidates.push({record, view: "invoices", layout: "details", table: scope});
          else if (record) truncated = true;
          else rejected++;
        }
      }
    }
    if (textLimitReached) { counts.scan_limited = true; return fail("LIST_NOT_RECOGNIZED"); }
    if (!candidates.length) {
      if (matchedTables.length === 1 && selectedPaymentTab(matchedTables[0]) && rejected === 0) return fail("NO_OUTGOING_PAYMENTS");
      if (source === "kivra" && [...headingValues.values()].includes("betalning")) return fail("OPEN_KIVRA_INVOICE");
      return fail("LIST_NOT_RECOGNIZED");
    }
    if (rejected) warnings.add("ROWS_REJECTED");
    if (truncated) warnings.add("TRUNCATED");
    const view = candidates[0].view;
    const records = candidates.slice(0, MAX_ROWS).map((item, index) => ({ ...item.record, row_index: index + 1 }));
    return { ok: true, observation: {
      schema_version: "sundby-provider-read-v1", source, parser_version: "provider-dom-probe-v1",
      observed_at: new Date().toISOString(), view_type: view, evidence_scope: source + "_" + view,
      coverage: { state: "partial", rows_observed: records.length, displayed_total: null, pagination_state: "unknown" },
      records, warnings: [...warnings],
      diagnostics: { layout: candidates[0].layout, recognized_rows: records.length, rejected_rows: rejected,
        has_iframes: counts.iframes > 0, truncated },
    } };
  } catch { mark("reader.exception"); return fail("READ_FAILED"); }
})();
