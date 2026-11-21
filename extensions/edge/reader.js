/* Read-only, bounded observer. No real SEB DOM has been used to build this parser. */
(() => {
  "use strict";

  const MAX_ROWS = 200;
  const MAX_LAYOUTS = 25;
  const MAX_SCANNED_ROWS = 1000;
  const MAX_ACTIONS = 1200;
  const MAX_ACTION_ANCESTORS = 12;
  const MAX_ROW_NODES = 250;
  const MAX_TEXT_NODES = 40000;
  const MAX_ROW_TEXT = 1200;
  const MAX_TREE_ELEMENTS = 10000;
  const MAX_TREE_NODES = 40000;
  const MAX_TREE_DEPTH = 256;
  const MAX_MINOR = 9223372036854775807n;
  const TABLES = 'table,[role="table"],[role="grid"],[role="treegrid"]';
  const ROWS = 'tr,[role="row"]';
  const CELLS = 'th,td,[role="columnheader"],[role="rowheader"],[role="cell"],[role="gridcell"]';
  const ACTIONS = 'button,[role="button"],a';
  const SUPPORTED_CURRENCIES = new Set(["SEK", "EUR", "USD", "GBP", "NOK", "DKK"]);
  // A status is evidence only when a semantic Status column labels that row.
  // Keep this exact allowlist aligned with capture.js and sync_schema.py.
  // Neither a date, an action button, nor a disappeared/handled invoice proves payment.
  const PAYMENT_STATUSES = new Map([
    ["ej inlagd för betalning", "not_scheduled"],
    ...["ej signerad", "osignerad", "väntar på signering", "att signera"].map(label => [label, "draft"]),
    ...["signerad", "signerad – väntar", "signerad - väntar", "godkänd för betalning"].map(label => [label, "scheduled"]),
    ...["bokförd", "betald", "genomförd", "utförd"].map(label => [label, "booked"]),
    ...["misslyckad", "avvisad", "kunde inte genomföras"].map(label => [label, "failed"]),
    ...["avbruten", "makulerad", "annullerad"].map(label => [label, "cancelled"]),
  ]);
  const IGNORED_TAGS = new Set([
    "SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "INPUT", "TEXTAREA", "SELECT", "OPTION",
    "IFRAME", "OBJECT", "EMBED", "SVG", "CANVAS", "AUDIO", "VIDEO",
  ]);
  const FORBIDDEN_ANCESTORS = new Set([
    "HTML", "BODY", "MAIN", "NAV", "HEADER", "FOOTER", "ASIDE", "FORM", "TABLE", "TBODY", "THEAD",
  ]);
  const warnings = new Set(["PARTIAL_COVERAGE"]);
  const visibility = new WeakMap();
  const actionLabels = new Map();
  const semanticRows = new Set();
  const candidates = [];
  const candidateNodes = new Set();
  const rejected = new Set();
  let textNodesRead = 0;
  let truncated = false;
  let hasIframes = false;
  let structure = null;

  const normalize = (value) => value.replace(/\s+/gu, " ").trim();
  const fail = (error) => error === "LIST_NOT_RECOGNIZED" && structure
    ? { ok: false, error, diagnostics: structure }
    : { ok: false, error };
  const noteLimit = () => {
    truncated = true;
    warnings.add("TRUNCATED");
  };

  try {
    if (window.top !== window) return fail("UNSUPPORTED_FRAME");
    if (window.location.origin !== "https://apps.seb.se") return fail("UNSUPPORTED_PAGE");
    if (!/^\/cps\/payments\/payment-initiation\/?$/u.test(window.location.pathname)) {
      return fail("UNSUPPORTED_VIEW");
    }

    // Build one bounded composed-tree index, without reading field text, URLs,
    // frame documents or closed roots. Every later lookup uses the same tree.
    // A host with an open root exposes that root's children, not its unused
    // light children. Keep slots in the tree so their visibility still applies.
    structure = {
      schema_version: "sundby-dom-counts-v1", tables: 0, rows: 0, cells: 0,
      action_controls: 0, open_shadow_roots: 0, iframes: 0, scan_limited: false,
    };
    const tree = new WeakMap();
    const elements = [];
    let visitedNodes = 0;
    let discoverySteps = 0;
    const noteTreeLimit = () => {
      structure.scan_limited = true;
      noteLimit();
    };

    function indexNode(node, parent, depth) {
      const entry = {
        parent, children: [], order: visitedNodes, end: 0,
        elementIndex: elements.length, elementEnd: 0, complete: true,
      };
      visitedNodes += 1;
      tree.set(node, entry);
      if (parent) tree.get(parent).children.push(node);
      let children = [];
      if (node.nodeType === 1) {
        elements.push(node);
        if (node.matches(TABLES)) structure.tables += 1;
        if (node.matches(ROWS)) structure.rows += 1;
        if (node.matches(CELLS)) structure.cells += 1;
        if (node.matches(ACTIONS)) structure.action_controls += 1;
        if (node.tagName === "IFRAME") structure.iframes += 1;
        const shadow = node.shadowRoot;
        if (shadow) structure.open_shadow_roots += 1;
        if (!IGNORED_TAGS.has(node.tagName)) {
          if (shadow) children = shadow.childNodes;
          else if (node.tagName === "SLOT") {
            // Do not flatten nested slots: doing so would lose their hidden,
            // inert and aria-hidden ancestry. An assigned empty text node
            // also suppresses fallback content, just as it does in the page.
            const assigned = node.assignedNodes();
            children = assigned.length ? assigned : node.childNodes;
          } else children = node.childNodes;
        }
      }
      if (depth >= MAX_TREE_DEPTH && children.length) {
        entry.complete = false;
        children = [];
        noteTreeLimit();
      }
      return { node, entry, children, next: 0, depth };
    }

    const stack = [];
    if (document.documentElement) {
      discoverySteps += 1;
      stack.push(indexNode(document.documentElement, null, 0));
    }
    while (stack.length) {
      const frame = stack[stack.length - 1];
      if (frame.next < frame.children.length) {
        const child = frame.children[frame.next];
        if (discoverySteps >= MAX_TREE_NODES ||
            (child.nodeType === 1 && !tree.has(child) && elements.length >= MAX_TREE_ELEMENTS)) {
          noteTreeLimit();
          // A partially indexed amount/date/payee must never become a valid
          // prefix. Finished sibling rows remain usable; open subtrees do not.
          for (const unfinished of stack) {
            unfinished.entry.complete = false;
            unfinished.next = unfinished.children.length;
          }
          continue;
        }
        frame.next += 1;
        discoverySteps += 1;
        // A node assigned through a slot is indexed once by identity; equal
        // financial values in distinct sibling rows remain distinct records.
        if (!tree.has(child)) stack.push(indexNode(child, frame.node, frame.depth + 1));
      } else {
        frame.entry.end = visitedNodes;
        frame.entry.elementEnd = elements.length;
        stack.pop();
        if (!frame.entry.complete && stack.length) stack[stack.length - 1].entry.complete = false;
      }
    }

    const parentOf = (node) => tree.get(node)?.parent || null;
    const childrenOf = (node) => tree.get(node)?.children || [];
    const isComplete = (node) => tree.get(node)?.complete === true;
    function closestInTree(node, selector) {
      for (let current = node; current; current = parentOf(current)) {
        if (current.nodeType === 1 && current.matches(selector)) return current;
      }
      return null;
    }
    function containsInTree(parent, child) {
      const outer = tree.get(parent);
      const inner = tree.get(child);
      return Boolean(outer && inner && inner.order >= outer.order && inner.order < outer.end);
    }
    function descendantsMatching(node, selector) {
      const entry = tree.get(node);
      const found = [];
      if (!entry) return found;
      for (let index = entry.elementIndex + 1; index < entry.elementEnd; index += 1) {
        if (elements[index].matches(selector)) found.push(elements[index]);
      }
      return found;
    }

    hasIframes = structure.iframes > 0;
    if (hasIframes) warnings.add("IFRAMES_IGNORED");

    // Visibility is structural/style based, so loaded rows outside the viewport still count.
    function isVisible(element) {
      if (!element || element.nodeType !== 1) return true;
      if (visibility.has(element)) return visibility.get(element);
      const parent = parentOf(element);
      let visible = !element.hidden &&
        element.getAttribute("aria-hidden")?.trim().toLowerCase() !== "true" &&
        !element.hasAttribute("inert") && (!parent || isVisible(parent));
      if (visible && parent?.tagName === "DETAILS" && !parent.open && element.tagName !== "SUMMARY") {
        visible = false;
      }
      if (visible) {
        const style = window.getComputedStyle(element);
        visible = style.display !== "none" && style.visibility !== "hidden" &&
          style.visibility !== "collapse" && style.contentVisibility !== "hidden" &&
          style.opacity !== "0";
      }
      visibility.set(element, visible);
      return visible;
    }

    function isControl(element) {
      return element.tagName === "BUTTON" || element.getAttribute("role") === "button" ||
        actionLabels.has(element);
    }

    // Deliberately never uses innerText, textContent, HTML serialization or form values.
    // Only descendants of a bounded candidate/field are visited, never the document body.
    function readText(root, limit = MAX_ROW_TEXT, includeControls = false) {
      const pieces = [];
      let length = 0;
      let count = 0;
      let overflow = false;
      function visit(node) {
        if (overflow) return;
        if (!isComplete(node)) {
          overflow = true;
          noteLimit();
          return;
        }
        count += 1;
        textNodesRead += 1;
        if (count > MAX_ROW_NODES || textNodesRead > MAX_TEXT_NODES) {
          overflow = true;
          noteLimit();
          return;
        }
        if (node.nodeType === 3) {
          const part = normalize(node.nodeValue || "");
          if (part) {
            length += part.length + 1;
            if (length > limit + 1) overflow = true;
            else pieces.push(part);
          }
          return;
        }
        if (node.nodeType !== 1 || IGNORED_TAGS.has(node.tagName) || !isVisible(node)) return;
        if (!includeControls && isControl(node)) return;
        if (node !== root && (node.matches(TABLES) || node.matches(ROWS))) return;
        for (const child of childrenOf(node)) visit(child);
      }
      visit(root);
      return { text: overflow ? "" : pieces.join(" "), overflow };
    }

    function readField(cell, limit, includeControls = false) {
      if (!cell || !isVisible(cell)) return "";
      const result = readText(cell, limit, includeControls);
      if (result.overflow) warnings.add("FIELD_TOO_LONG");
      return result.text;
    }

    function currencyInfo(value) {
      const text = normalize(value || "").toUpperCase();
      if (!text || text === "KR" || text === "$" || text === "£") {
        return { code: null, unsupported: false };
      }
      if (text === "€") return { code: "EUR", unsupported: false };
      if (SUPPORTED_CURRENCIES.has(text)) return { code: text, unsupported: false };
      // An explicit unsupported currency must not be encoded as hundredths.
      return { code: null, unsupported: true };
    }

    function resolveCurrency(values) {
      const infos = values.filter(Boolean).map(currencyInfo);
      if (infos.some((item) => item.unsupported)) {
        warnings.add("UNSUPPORTED_CURRENCY");
        return { currency: null, blocked: true };
      }
      const codes = new Set(infos.map((item) => item.code).filter(Boolean));
      if (codes.size > 1) {
        warnings.add("AMBIGUOUS_FIELDS");
        return { currency: null, blocked: true };
      }
      const currency = codes.size ? [...codes][0] : null;
      if (!currency) warnings.add("CURRENCY_UNKNOWN");
      return { currency, blocked: false };
    }

    function parseAmount(value, contextCurrencies = []) {
      let number = normalize(value || "").replace(/\u2212/gu, "-");
      const currencies = [...contextCurrencies];
      const prefix = number.match(/^([A-Za-z]{3}|kr|€|\$|£)\s*/u);
      if (prefix) {
        currencies.push(prefix[1]);
        number = number.slice(prefix[0].length);
      }
      const suffix = number.match(/\s*([A-Za-z]{3}|kr|€|\$|£)$/u);
      if (suffix) {
        currencies.push(suffix[1]);
        number = number.slice(0, -suffix[0].length);
      }
      const resolved = resolveCurrency(currencies);
      const match = number.match(/^([+-]?)(\d{1,3}(?: \d{3})+|\d+),(\d{2})$/u);
      if (!match) {
        warnings.add("MISSING_OR_INVALID_FIELDS");
        return { amount_minor: null, currency: resolved.currency };
      }
      const digits = match[2].replace(/ /gu, "") + match[3];
      // Bound before BigInt, even though source strings are already bounded.
      if (digits.replace(/^0+/u, "").length > 19) {
        warnings.add("MISSING_OR_INVALID_FIELDS");
        return { amount_minor: null, currency: resolved.currency };
      }
      const magnitude = BigInt(digits);
      if (magnitude > MAX_MINOR || resolved.blocked || match[1] === "-") {
        if (magnitude > MAX_MINOR || match[1] === "-") warnings.add("MISSING_OR_INVALID_FIELDS");
        return { amount_minor: null, currency: resolved.currency };
      }
      return {
        amount_minor: magnitude.toString(),
        currency: resolved.currency,
      };
    }

    function parseDate(value) {
      const match = (value || "").match(/^(\d{4})-(\d{2})-(\d{2})$/u);
      if (match) {
        const year = Number(match[1]);
        const month = Number(match[2]);
        const day = Number(match[3]);
        const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
        const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
        if (year > 0 && month >= 1 && month <= 12 && day >= 1 && day <= days[month - 1]) return value;
      }
      warnings.add("MISSING_OR_INVALID_FIELDS");
      return null;
    }

    function headerDescriptor(text) {
      const label = normalize(text).replace(/:$/u, "").toLowerCase();
      if (["mottagare", "betalningsmottagare", "leverantör", "namn", "payee", "recipient", "counterparty"].includes(label)) {
        return { field: "counterparty" };
      }
      const amount = label.match(/^(?:belopp|summa|amount|att betala)(?:\s*(?:\(([^)]+)\)|(?:i\s+)?([a-z]{3}|kr|€|\$|£)))?$/u);
      if (amount) return { field: "amount", currency: amount[1] || amount[2] || null };
      if (["förfallodatum", "förfallodag", "sista betalningsdag", "due date"].includes(label)) {
        return { field: "date", kind: "invoice_due_date" };
      }
      if (["betaldatum", "betalningsdatum", "betalningsdag", "payment date"].includes(label)) {
        return { field: "date", kind: "bank_payment_date" };
      }
      if (["datum", "date"].includes(label)) return { field: "date", kind: "unknown" };
      if (["status", "betalstatus", "betalningsstatus", "payment status"].includes(label)) return { field: "status" };
      if (["ocr", "ocr-nummer", "ocr nummer", "referens", "referensnummer", "fakturanummer",
        "faktura nr", "faktura-nr", "invoice number", "reference"].includes(label)) return { field: "reference" };
      if (["valuta", "currency"].includes(label)) return { field: "currency" };
      return null;
    }

    function cellsForRow(row, layout) {
      return descendantsMatching(row, CELLS).filter((cell) =>
        closestInTree(cell, ROWS) === row && closestInTree(cell, TABLES) === layout);
    }

    function hasSpans(cells) {
      return cells.some((cell) =>
        ![null, "1"].includes(cell.getAttribute("colspan")) ||
        ![null, "1"].includes(cell.getAttribute("rowspan")) ||
        ![null, "1"].includes(cell.getAttribute("aria-colspan")) ||
        ![null, "1"].includes(cell.getAttribute("aria-rowspan")));
    }

    function actionsIn(element) {
      const found = [];
      for (const [action, label] of actionLabels) {
        if (containsInTree(element, action)) found.push({ action, label });
      }
      return found;
    }

    function record(fields) {
      if (!fields.counterparty || fields.amount_minor === null || !fields.displayed_date) {
        warnings.add("MISSING_OR_INVALID_FIELDS");
      }
      if (!fields.currency) warnings.add("CURRENCY_UNKNOWN");
      const dateKind = fields.displayed_date ? fields.date_kind : "unknown";
      if (dateKind === "unknown") warnings.add("UNKNOWN_DATE_KIND");
      return {
        row_index: 0,
        counterparty: fields.counterparty || null,
        amount_minor: fields.amount_minor,
        currency: fields.currency,
        displayed_date: fields.displayed_date,
        date_kind: dateKind,
        status_original: fields.status_original || null,
        payment_state: PAYMENT_STATUSES.get(normalize(fields.status_original || "").toLowerCase()) || "unknown",
        reference: fields.reference || null,
        source_record_id: null,
      };
    }

    function addCandidate(node, value, layout) {
      if ([...candidateNodes].some((existing) => containsInTree(existing, node) || containsInTree(node, existing))) return;
      candidateNodes.add(node);
      candidates.push({ node, value, layout });
      if (candidates.length > MAX_ROWS) noteLimit();
    }

    // Read visible action labels only. Link destinations and accessibility labels are never read.
    let actionCount = 0;
    for (const element of elements.filter((node) => node.matches(ACTIONS))) {
      actionCount += 1;
      if (actionCount > MAX_ACTIONS) { noteLimit(); break; }
      if (!isVisible(element)) continue;
      // A role=button host and its internal button represent one overlapping
      // control. Distinct sibling controls still count separately below.
      if ([...actionLabels.keys()].some((action) => containsInTree(action, element))) continue;
      const label = readText(element, 24, true);
      if (label.overflow) continue;
      const normalized = label.text.toLowerCase();
      if (["visa", "ändra", "ta bort"].includes(normalized)) actionLabels.set(element, normalized);
    }

    let layoutCount = 0;
    let scannedRows = 0;
    for (const layout of elements.filter((node) => node.matches(TABLES))) {
      layoutCount += 1;
      if (layoutCount > MAX_LAYOUTS || candidates.length > MAX_ROWS) { noteLimit(); break; }
      if (!isVisible(layout)) continue;
      const rows = descendantsMatching(layout, ROWS).filter((row) => closestInTree(row, TABLES) === layout);
      let mapping = null;
      for (const row of rows) {
        scannedRows += 1;
        if (scannedRows > MAX_SCANNED_ROWS || candidates.length > MAX_ROWS) { noteLimit(); break; }
        if (!isVisible(row)) continue;
        if (!isComplete(row)) { mapping = null; rejected.add(row); continue; }
        const cells = cellsForRow(row, layout);
        if (!cells.length || cells.length > 16) continue;
        // THEAD may include ordinary TD cells for selection/action columns.
        // Those empty columns must keep their positions in the field mapping.
        const headerGroup = closestInTree(parentOf(row), "thead");
        const isHeader = (headerGroup !== null && containsInTree(layout, headerGroup)) ||
          cells.every((cell) => cell.tagName === "TH" || cell.getAttribute("role") === "columnheader");
        if (isHeader) {
          if (hasSpans(cells)) { mapping = null; warnings.add("AMBIGUOUS_FIELDS"); continue; }
          // Sortable heading labels are often inside buttons. Only headings
          // include control text; record fields still exclude every control.
          const proposed = cells.map((cell) => headerDescriptor(readField(cell, 100, true)));
          const names = proposed.filter(Boolean).map((descriptor) => descriptor.field);
          mapping = names.includes("amount") && (names.includes("date") || names.includes("counterparty")) ? proposed : null;
          continue;
        }
        if (!mapping) continue;
        semanticRows.add(row);
        if (cells.length !== mapping.length || hasSpans(cells)) {
          rejected.add(row);
          warnings.add("AMBIGUOUS_FIELDS");
          continue;
        }
        const fields = new Map();
        mapping.forEach((descriptor, index) => {
          if (!descriptor) return;
          const limit = descriptor.field === "counterparty" ? 200 : descriptor.field === "status" ? 300
            : descriptor.field === "reference" ? 160 : 100;
          const item = { ...descriptor, text: readField(cells[index], limit) };
          fields.set(descriptor.field, [...(fields.get(descriptor.field) || []), item]);
        });
        const get = (name) => {
          const entries = fields.get(name) || [];
          if (entries.length > 1) warnings.add("AMBIGUOUS_FIELDS");
          return entries.length === 1 ? entries[0] : null;
        };
        const payee = get("counterparty");
        const amount = get("amount");
        const date = get("date");
        const status = get("status");
        const reference = get("reference");
        const currency = get("currency");
        // Do not turn a footer/summary with only a name and total into a payment.
        const hasDateEvidence = (fields.get("date") || []).some((item) => item.text);
        if ((!hasDateEvidence && !actionsIn(row).length) || (!payee?.text && !(fields.get("amount") || []).some((item) => item.text))) {
          rejected.add(row);
          continue;
        }
        const money = amount ? parseAmount(amount.text, [amount.currency, currency?.text]) : { amount_minor: null, currency: null };
        addCandidate(row, record({
          counterparty: payee?.text || null,
          ...money,
          displayed_date: date ? parseDate(date.text) : null,
          date_kind: date?.kind || "unknown",
          status_original: status?.text || null,
          reference: reference?.text || null,
        }), layout.tagName === "TABLE" ? "table" : "roles");
      }
      if (scannedRows > MAX_SCANNED_ROWS) break;
    }

    const dateShape = /^\d{4}-\d{2}-\d{2}$/u;
    const amountShape = /^(?:(?:[A-Za-z]{3}|kr|€|\$|£)\s*)?[+\-−]?\d[\d .,]*[,.]\d+(?:\s*(?:[A-Za-z]{3}|kr|€|\$|£))?$/u;
    const hasDataShape = (text) => /\d{4}-\d{2}-\d{2}|\d[,.]\d/u.test(text);

    function splitFlatText(text) {
      // A plain text field may contain all three values. Require exactly one of each token.
      const dates = [...text.matchAll(/(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)/gu)];
      const withoutDates = text.replace(/(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)/gu, (date) => " ".repeat(date.length));
      const monies = [...withoutDates.matchAll(/(?<![\d.,])(?:(?:[A-Z]{3}|kr|€|\$|£)\s+)?[+\-−]?\d[\d ]*,\d+(?:\s+(?:SEK|EUR|USD|GBP|NOK|DKK|JPY|KWD|BHD|CHF|kr|€|\$|£))?(?![\d.,])/gu)];
      if (dates.length !== 1 || monies.length !== 1) return [text];
      const spans = [dates[0], monies[0]].sort((a, b) => a.index - b.index);
      if (spans[0].index + spans[0][0].length > spans[1].index) return [text];
      const remainder = normalize(
        text.slice(0, spans[0].index) + " " +
        text.slice(spans[0].index + spans[0][0].length, spans[1].index) + " " +
        text.slice(spans[1].index + spans[1][0].length),
      );
      return [remainder, dates[0][0], monies[0][0]].filter(Boolean);
    }

    function fallbackParts(root) {
      const parts = [];
      let tooLong = false;
      function visit(node, depth) {
        if (tooLong) return;
        if (node.nodeType === 3) {
          const text = normalize(node.nodeValue || "");
          if (text) parts.push(...splitFlatText(text));
          return;
        }
        if (node.nodeType !== 1 || IGNORED_TAGS.has(node.tagName) || !isVisible(node) || isControl(node)) return;
        if (node !== root && (node.matches(TABLES) || node.matches(ROWS))) return;
        const value = readText(node);
        if (value.overflow) { tooLong = true; return; }
        if (!value.text) return;
        if (dateShape.test(value.text) || amountShape.test(value.text) || !hasDataShape(value.text)) {
          parts.push(value.text);
          return;
        }
        if (depth >= 5 || !childrenOf(node).some((child) => child.nodeType === 1)) parts.push(...splitFlatText(value.text));
        else for (const child of childrenOf(node)) visit(child, depth + 1);
      }
      for (const child of childrenOf(root)) visit(child, 0);
      return tooLong ? null : parts;
    }

    function parseFallback(node) {
      const full = readText(node);
      if (full.overflow) return { reject: true };
      const parts = fallbackParts(node);
      if (!parts) return { reject: true };
      const dates = parts.filter((part) => dateShape.test(part));
      const amounts = parts.filter((part) => amountShape.test(part));
      const currencies = parts.filter((part) => /^[A-Z]{3}$/u.test(part));
      const other = parts.filter((part) => !dateShape.test(part) && !amountShape.test(part) && !currencies.includes(part));
      // Multiple dates or amounts might be separate rows. Never collapse such a wrapper.
      if (dates.length > 1 || amounts.length > 1) return { reject: true };
      if (dates.length !== 1 || amounts.length !== 1 || !other.length) return { reject: false };
      let counterparty = other.length === 1 ? other[0] : null;
      if (other.length > 1) warnings.add("AMBIGUOUS_FIELDS");
      if (counterparty?.length > 200) { counterparty = null; warnings.add("FIELD_TOO_LONG"); }
      warnings.add("UNLABELED_ACTION_ROWS");
      return { value: record({
        counterparty,
        ...parseAmount(amounts[0], currencies),
        displayed_date: parseDate(dates[0]),
        date_kind: "unknown",
        status_original: null,
      }) };
    }

    for (const [action] of actionLabels) {
      if (candidates.length > MAX_ROWS) { noteLimit(); break; }
      if ([...candidateNodes].some((node) => containsInTree(node, action))) continue;
      const semanticRow = closestInTree(action, ROWS);
      if (semanticRow && semanticRows.has(semanticRow)) continue;
      let ancestor = parentOf(action);
      let rejectionNode = ancestor || action;
      // Components and slots add real composed ancestors between an action
      // and its row. Keep this search finite while allowing those wrappers.
      for (let depth = 0; ancestor && depth < MAX_ACTION_ANCESTORS; depth += 1, ancestor = parentOf(ancestor)) {
        if (FORBIDDEN_ANCESTORS.has(ancestor.tagName) || ancestor.matches(TABLES)) break;
        if ([...candidateNodes].some((node) => containsInTree(ancestor, node) || containsInTree(node, ancestor))) break;
        const group = actionsIn(ancestor);
        const labels = group.map((item) => item.label);
        if (labels.length > 3 || new Set(labels).size !== labels.length) break;
        const nestedRows = descendantsMatching(ancestor, ROWS).filter(isVisible);
        if (nestedRows.length) break;
        const attempt = parseFallback(ancestor);
        rejectionNode = ancestor;
        if (attempt.value) {
          addCandidate(ancestor, attempt.value, "action_rows");
          break;
        }
        if (attempt.reject || ancestor.matches(ROWS)) break;
      }
      if (![...candidateNodes].some((node) => containsInTree(node, action))) rejected.add(rejectionNode);
    }

    if (rejected.size) warnings.add("ROWS_REJECTED");
    if (!candidates.length) return fail("LIST_NOT_RECOGNIZED");
    candidates.sort((a, b) => tree.get(a.node).order - tree.get(b.node).order);
    const selected = candidates.slice(0, MAX_ROWS);
    const records = selected.map((item, index) => ({ ...item.value, row_index: index + 1 }));
    const layouts = new Set(selected.map((item) => item.layout));
    return {
      ok: true,
      observation: {
        schema_version: "sundby-seb-read-v2",
        source: "seb",
        parser_version: "seb-dom-probe-v2",
        observed_at: new Date().toISOString(),
        view_type: "unclassified",
        coverage: {
          state: "partial",
          rows_observed: records.length,
          displayed_total: null,
          pagination_state: "unknown",
        },
        records,
        warnings: [...warnings],
        diagnostics: {
          layout: layouts.size === 1 ? [...layouts][0] : "mixed",
          recognized_rows: records.length,
          rejected_rows: rejected.size,
          has_iframes: hasIframes,
          truncated,
        },
      },
    };
  } catch {
    return fail("READ_FAILED");
  }
})();
