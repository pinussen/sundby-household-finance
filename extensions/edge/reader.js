/* Read-only, bounded observer. No real SEB DOM has been used to build this parser. */
(function readSeb(choice) {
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
  let accountStep = null;

  const normalize = (value) => value.replace(/\s+/gu, " ").trim();
  const fail = (error) => error === "LIST_NOT_RECOGNIZED" && structure
    ? { ok: false, error, diagnostics: structure, ...(accountStep ? {account_step:accountStep} : {}) }
    : { ok: false, error };
  const noteLimit = () => {
    truncated = true;
    warnings.add("TRUNCATED");
  };

  try {
    if (window.top !== window) return fail("UNSUPPORTED_FRAME");
    if (window.location.origin !== "https://apps.seb.se") return fail("UNSUPPORTED_PAGE");
    const legacyView = /^\/cps\/payments\/payment-initiation\/?$/u.test(window.location.pathname);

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

    function outermostNodes(nodes) {
      const set = new Set(nodes);
      return nodes.filter(node => {
        for (let parent = parentOf(node); parent; parent = parentOf(parent)) if (set.has(parent)) return false;
        return true;
      });
    }

    function primaryHeadings() {
      return outermostNodes(elements.filter(node => node.matches('h1,[role="heading"][aria-level="1"]')
        && isVisible(node) && !closestInTree(node, 'nav,header,footer,aside,[role="navigation"],[role="banner"],[role="contentinfo"]')));
    }

    const isColumnHeader = node => node.tagName === "TH" || node.getAttribute("role") === "columnheader";

    // A popup choice is bound to the original document and header nodes in order.
    // Re-index on selection so hidden/replaced lists and stale rows cannot be reused.
    function readDomesticList(lists) {
      if (choice) {
        if (lists.length !== choice.headers.length ||
            !lists.every((list, i) => list.header === choice.headers[i].deref()))
          return fail("ACCOUNT_LIST_CHANGED");
        return readUpcomingRows(lists[choice.index], "seb_upcoming_domestic");
      }
      if (lists.length === 1) return readUpcomingRows(lists[0], "seb_upcoming_domestic");
      if (lists.length > MAX_LAYOUTS || lists.some((a, i) =>
          lists.some((b, j) => i !== j && containsInTree(a.layout, b.layout))))
        return fail("MULTIPLE_ACCOUNT_LISTS");
      const token = crypto.randomUUID();
      globalThis.sundbySebPicker = { token, read: readSeb, created: Date.now(),
        headers: lists.map(list => new WeakRef(list.header)) };
      return {ok:false, error:"CHOOSE_ACCOUNT_LIST", account_count:lists.length, picker_token:token};
    }

    function readUpcomingDomestic() {
      // Other bank routes are recognized by explicit page semantics, never by
      // a guessed URL. An incomplete index cannot establish a single account
      // list: the undiscovered part might contain a second account block.
      if (structure.scan_limited || !isComplete(document.documentElement)) return fail("LIST_NOT_RECOGNIZED");
      const outermost = outermostNodes;
      const pageHeadings = primaryHeadings();
      if (pageHeadings.length !== 1) return fail("LIST_NOT_RECOGNIZED");
      const title = pageHeadings[0];
      if (normalize(readField(title, 100)).toLowerCase() !== "kommande transaktioner") return fail("LIST_NOT_RECOGNIZED");
      const selected = outermost(elements.filter(node => node.matches('[role="tab"]') && isVisible(node)
        && node.getAttribute("aria-selected")?.trim().toLowerCase() === "true"
        && closestInTree(node, '[role="tablist"]')));
      const domesticTabs = selected.filter(node => normalize(readField(node, 60, true)).toLowerCase() === "inrikes");
      if (domesticTabs.length !== 1) return fail("LIST_NOT_RECOGNIZED");
      const tab = domesticTabs[0];
      const tablist = closestInTree(tab, '[role="tablist"]');
      if (selected.filter(node => closestInTree(node, '[role="tablist"]') === tablist).length !== 1
        || tree.get(title).order >= tree.get(tablist).order) return fail("LIST_NOT_RECOGNIZED");

      // Prefer an explicitly associated tabpanel. For a plain tab strip, its
      // nearest shared page region with the title must contain the list too.
      // IDs are used only to follow the local ARIA relationship, never returned.
      let region = parentOf(tablist);
      while (region && !containsInTree(region, title)) region = parentOf(region);
      if (!region) return fail("LIST_NOT_RECOGNIZED");
      const controls = tab.getAttribute("aria-controls");
      const tabId = tab.getAttribute("id");
      let panel = null;
      if (controls !== null) {
        if (!controls.trim() || /\s/u.test(controls.trim()) || controls.length > 200) return fail("LIST_NOT_RECOGNIZED");
        const targets = elements.filter(node => node.getAttribute("id") === controls.trim()
          && node.matches('[role="tabpanel"]') && isVisible(node) && containsInTree(region, node));
        if (targets.length !== 1) return fail("LIST_NOT_RECOGNIZED");
        panel = targets[0];
      } else if (tabId) {
        const targets = elements.filter(node => node.matches('[role="tabpanel"]') && isVisible(node)
          && containsInTree(region, node) && (node.getAttribute("aria-labelledby") || "").split(/\s/u).includes(tabId));
        if (targets.length > 1) return fail("LIST_NOT_RECOGNIZED");
        panel = targets[0] || null;
      }
      const scope = panel || region;
      const withinView = node => containsInTree(scope, node) && isVisible(node)
        && tree.get(node).order > tree.get(tablist).order;
      const expectedHeaders = ["datum", "text/mottagare", "belopp", "saldo", "mer"];
      function matchesHeader(cells) {
        if (cells.length !== 5 || hasSpans(cells) || !cells.every(isColumnHeader)) return false;
        return cells.every((cell, index) => normalize(readField(cell, 80, true)).toLowerCase()
          .replace(/\s*\/\s*/gu, "/") === expectedHeaders[index]);
      }
      const lists = [];
      let scanned = 0;
      const layouts = elements.filter(node => node.matches(TABLES) && withinView(node));
      if (layouts.length > MAX_LAYOUTS) { noteLimit(); return fail("LIST_NOT_RECOGNIZED"); }
      for (const layout of layouts) {
        const rows = descendantsMatching(layout, ROWS).filter(row => closestInTree(row, TABLES) === layout && isVisible(row));
        for (const row of rows) {
          if (++scanned > MAX_SCANNED_ROWS) { noteLimit(); return fail("LIST_NOT_RECOGNIZED"); }
          const cells = outermost(cellsForRow(row, layout));
          // Only semantic column headings are inspected here. Balance cells
          // and account-group headings are never sampled while locating lists.
          if (matchesHeader(cells)) lists.push({ header: row, rows, layout,
            kind: layout.tagName === "TABLE" ? "table" : "roles", cells: item => outermost(cellsForRow(item, layout)) });
        }
      }

      // Some components expose columnheader semantics but no table/row role.
      // A bounded sibling layout is safe only when all five header branches
      // are explicitly marked. Completely unmarked divs require a local
      // structure probe: guessing by text would also read balance cells.
      const visibleChildren = node => childrenOf(node).filter(child => child.nodeType === 1 && isVisible(child)
        && !IGNORED_TAGS.has(child.tagName));
      function branches(node) {
        let value = node;
        for (let depth = 0; depth < 8; depth += 1) {
          const children = visibleChildren(value);
          if (children.length !== 1) return children;
          value = children[0];
        }
        return [];
      }
      const groupedHeaders = new Set();
      const looseHeaders = elements.filter(node => isColumnHeader(node) && withinView(node) && !closestInTree(node, TABLES));
      for (const cell of looseHeaders) {
        let row = parentOf(cell);
        for (let depth = 0; row && depth < 8 && row !== scope; depth += 1, row = parentOf(row)) {
          const fields = branches(row);
          if (fields.length !== 5) continue;
          const headerCells = fields.map(field => {
            if (isColumnHeader(field)) return field;
            const headers = outermost(descendantsMatching(field, 'th,[role="columnheader"]').filter(isVisible));
            return headers.length === 1 ? headers[0] : null;
          });
          if (headerCells.some(value => value === null) || !headerCells.includes(cell)) continue;
          const headerKey = headerCells[0];
          if (groupedHeaders.has(headerKey)) break;
          groupedHeaders.add(headerKey);
          if (!matchesHeader(headerCells)) break;
          let headerBranch = row;
          let holder = parentOf(headerBranch);
          for (let nesting = 0; holder && nesting < 8 && holder !== scope; nesting += 1) {
            const siblings = visibleChildren(holder);
            if (siblings.length > 1) break;
            headerBranch = holder;
            holder = parentOf(holder);
          }
          const siblings = holder ? visibleChildren(holder) : [];
          if (siblings[0] !== headerBranch || siblings.length < 2) return fail("LIST_NOT_RECOGNIZED");
          const dataRows = outermost(descendantsMatching(holder, ROWS).filter(item => isVisible(item)
            && !containsInTree(headerBranch, item) && !closestInTree(item, TABLES)));
          const rowCells = item => outermost(descendantsMatching(item, CELLS).filter(field =>
            closestInTree(field, ROWS) === item && !closestInTree(field, TABLES)));
          if (!dataRows.length || dataRows.some(item => rowCells(item).length !== 5)) return fail("LIST_NOT_RECOGNIZED");
          lists.push({ header: headerBranch, rows: dataRows, layout: holder, kind: "roles", cells: rowCells });
          break;
        }
      }
      // Bounded header reads can fail even when the structural index was
      // complete. Such a failure may hide another account list, so do not
      // accept the one header that happened to fit within the read budget.
      if (truncated || warnings.has("FIELD_TOO_LONG")) return fail("LIST_NOT_RECOGNIZED");
      if (!lists.length) return fail("LIST_NOT_RECOGNIZED");
      return readDomesticList(lists);
    }

    function readAccountUpcoming() {
      accountStep = "columns";
      if (structure.scan_limited || !isComplete(document.documentElement)) return fail("LIST_NOT_RECOGNIZED");
      const tables = elements.filter(node => node.matches(TABLES) && isVisible(node));
      if (tables.length > MAX_LAYOUTS) return fail("LIST_NOT_RECOGNIZED");
      const lists = [];
      let scanned = 0;
      for (const table of tables) {
        const rows = descendantsMatching(table, ROWS).filter(row => closestInTree(row, TABLES) === table && isVisible(row));
        if ((scanned += rows.length) > MAX_SCANNED_ROWS) return fail("LIST_NOT_RECOGNIZED");
        const cells = row => outermostNodes(cellsForRow(row, table));
        const header = rows[0];
        if (!header) continue;
        const columns = cells(header);
        if (columns.length < 5 || columns.length > 8 || hasSpans(columns)) continue;
        const accountRoute = /^\/cps\/payments\/accounts\/?$/u.test(window.location.pathname);
        if (!accountRoute && !columns.some(isColumnHeader) && !closestInTree(header, "thead")) continue;
        const names = [];
        const required = ["datum", "kontotext", "insättning", "uttag", "saldo"];
        let matched = 0;
        for (const cell of columns) {
          const label = normalize(readField(cell, 80, true)).toLowerCase();
          if (label && !(matched === required.length && label === "mer")) {
            if (label !== required[matched]) break;
            matched += 1;
          }
          names.push(label);
        }
        if (matched !== required.length || names.length !== columns.length) continue;
        accountStep = "group";
        // Group totals may occupy the withdrawal column. Read only the leading
        // group label; only dated member rows are allowed into the observation.
        const marker = row => {
          const fields = cells(row);
          for (const field of fields.slice(0, names.indexOf("kontotext")+1)) {
            const label = normalize(readField(field, 100, true)).toLowerCase();
            if (label) return label;
          }
          return "";
        };
        const match = rows[1] && /^kommande transaktioner\s*\(\s*(\d{1,3})\s*\)$/u.exec(marker(rows[1]));
        if (!match) continue;
        accountStep = "group_size";
        const count = Number(match[1]);
        const boundary = rows[2+count];
        if (rows.length < 2+count || (boundary && !/^(historik|reserverade belopp\s*\(\s*\d+\s*\))$/u.test(marker(boundary))))
          return fail("LIST_NOT_RECOGNIZED");
        lists.push({layout:table, kind:table.tagName === "TABLE" ? "table" : "roles",
          header, rows:rows.slice(2,2+count), cells, width:columns.length,
          date:names.indexOf("datum"), payee:names.indexOf("kontotext"),
          deposit:names.indexOf("insättning"), amount:names.indexOf("uttag")});
      }
      if (truncated || warnings.has("FIELD_TOO_LONG") || !lists.length) return fail("LIST_NOT_RECOGNIZED");
      if (lists.length !== 1) return fail("MULTIPLE_ACCOUNT_LISTS");
      accountStep = "withdrawals";
      return readUpcomingRows(lists[0], "seb_account_upcoming");
    }

    function readUpcomingRows(list, scope) {
      const records = [];
      let rejectedRows = 0;
      let incomingOrZero = false;
      let dataCount = 0;
      for (const row of list.rows) {
        if (row === list.header || tree.get(row).order <= tree.get(list.header).order) continue;
        if (++dataCount > MAX_SCANNED_ROWS) { noteLimit(); return fail("LIST_NOT_RECOGNIZED"); }
        const cells = list.cells(row);
        if (cells.some(cell => isColumnHeader(cell) && !(list.deposit !== undefined &&
          cell.tagName === "TH" && cell.scope === "row")) || hasSpans(cells)) return fail("LIST_NOT_RECOGNIZED");
        if (cells.length !== (list.width ?? 5)) {
          if (list.deposit !== undefined) return fail("LIST_NOT_RECOGNIZED");
          rejectedRows += 1; continue;
        }
        let accountDate;
        if (list.deposit !== undefined) {
          accountDate = parseDate(readField(cells[list.date], 100));
          if (!accountDate) return fail("LIST_NOT_RECOGNIZED");
          const deposit = normalize(readField(cells[list.deposit], 80));
          if (deposit && !/^[+-]?0+(?:,0{1,2})?$/u.test(deposit)) { incomingOrZero = true; continue; }
        }
        // Saldo, action controls and group totals never supply the payment amount.
        const amountText = normalize(readField(cells[list.amount ?? 2], 100)).replace(/\u2212/gu, "-");
        const signed = amountText.match(/^(?:([A-Z]{3}|kr|€|\$|£)\s*)?([+-]?)(.*)$/u);
        if (!signed || /[+-]/u.test(signed[3])) { rejectedRows += 1; continue; }
        const parsed = parseAmount((signed[1] ? signed[1] + " " : "") + signed[3]);
        if (parsed.amount_minor === null) { rejectedRows += 1; continue; }
        if (signed[2] !== "-" || BigInt(parsed.amount_minor) === 0n) {
          incomingOrZero = true;
          continue;
        }
        const counterparty = readField(cells[list.payee ?? 1], 200);
        const displayedDate = accountDate ?? parseDate(readField(cells[0], 100));
        if (!counterparty || !displayedDate) { rejectedRows += 1; continue; }
        if (records.length >= MAX_ROWS) { noteLimit(); continue; }
        records.push({ row_index: records.length + 1, counterparty,
          amount_minor: parsed.amount_minor, currency: parsed.currency,
          displayed_date: displayedDate, date_kind: "bank_payment_date",
          status_original: null, payment_state: "scheduled", reference: null, source_record_id: null });
      }
      if (!records.length) return fail(!rejectedRows ? "NO_OUTGOING_PAYMENTS" : "LIST_NOT_RECOGNIZED");
      if (incomingOrZero) warnings.add("INCOMING_OR_ZERO_IGNORED");
      if (rejectedRows) warnings.add("ROWS_REJECTED");
      return { ok: true, observation: {
        schema_version: "sundby-seb-read-v3", source: "seb", parser_version: "seb-dom-probe-v3",
        observed_at: new Date().toISOString(), view_type: "payments", evidence_scope: scope,
        coverage: { state: "partial", rows_observed: records.length, displayed_total: null, pagination_state: "unknown" },
        records, warnings: [...warnings], diagnostics: { layout: list.kind, recognized_rows: records.length,
          rejected_rows: rejectedRows, has_iframes: hasIframes, truncated },
      } };
    }

    const upcomingHeading = primaryHeadings().some(node => normalize(readField(node, 100)).toLowerCase() === "kommande transaktioner");
    // SPA navigation can leave the legacy path unchanged. An explicit upcoming
    // title chooses the stricter detector even there, with no invoice fallback
    // if its active tab, account boundary or column evidence is incomplete.
    if (choice && !upcomingHeading) return fail("ACCOUNT_LIST_CHANGED");
    if (upcomingHeading) return readUpcomingDomestic();
    if (!legacyView) return readAccountUpcoming();
    // A SPA can retain the old route. An explicit account ledger must never
    // fall through to the invoice parser, even if its upcoming group is closed.
    if (elements.some(node => node.matches('h1,h2,h3,[role="heading"]') && isVisible(node)
      && normalize(readField(node, 100)).toLowerCase() === "transaktioner")) return readAccountUpcoming();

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
