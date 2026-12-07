import { captureActiveTab, captureKivraTabs, validateReadResult } from './capture.js';
import { createSyncUi } from './sync-ui.js';

const MINOR_AMOUNT = /^-?\d+$/;

const ERROR_MESSAGES = Object.freeze({
  UNSUPPORTED_PAGE: 'Öppna SEB:s eller Nordeas internetbank, eller Kivra, i den aktiva fliken.',
  UNSUPPORTED_VIEW: 'Den här vyn stöds inte. Öppna en fakturalista eller kommande betalningar. Hos SEB ska Inrikes vara valt.',
  UNSUPPORTED_FRAME: 'Listan ligger i en inbäddad ram som läsprovet inte kan läsa.',
  KIVRA_DUPLICATE_TABS: 'Flera flikar visar fakturor med identiska uppgifter. Stäng dubblettflikarna eller läs dem separat.',
  KIVRA_NO_DETAIL_TABS: 'Öppna enskilda Kivra-fakturor i flikar i samma fönster först.',
  OPEN_KIVRA_INVOICE: 'Betalningsöversikten saknar säkra fakturadetaljer. Öppna en enskild faktura i Kivras inkorg och läs den i stället.',
  LIST_NOT_RECOGNIZED: 'Ingen betalningslista kunde kännas igen säkert. Kontrollera att listan är öppen och färdigladdad.',
  READ_FAILED: 'Listan kunde inte läsas. Kontrollera att sidan är öppen och försök igen.',
  PERMISSION_DENIED: 'Tillägget fick inte läsa den aktiva fliken. Öppna sidan och försök igen.',
  NO_ACTIVE_TAB: 'Ingen aktiv flik hittades. Öppna sidan och försök igen.',
  INVALID_RESULT: 'Läsresultatet kunde inte verifieras och visas därför inte.',
  MULTIPLE_ACCOUNT_LISTS: 'Kontolistorna kunde inte avgränsas säkert.',
  ACCOUNT_LIST_CHANGED: 'Kontolistan har ändrats. Läs den öppna sidan igen och välj konto.',
  NO_OUTGOING_PAYMENTS: 'Inga läsbara utbetalningar hittades i den öppna kontolistan. Det betyder inte att alla räkningar är betalda.',
});

// The probe schema represents displayed decimal amounts in hundredths.
// The shared validator accepts six two-decimal currencies or an unconfirmed one.
export function formatMinorAmount(amountMinor) {
  if (typeof amountMinor !== 'string' || !MINOR_AMOUNT.test(amountMinor)) {
    throw new TypeError('INVALID_MINOR_AMOUNT');
  }
  const amount = BigInt(amountMinor);
  const absolute = amount < 0n ? -amount : amount;
  const units = (absolute / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0');
  const decimals = (absolute % 100n).toString().padStart(2, '0');
  return `${amount < 0n ? '−' : ''}${units},${decimals}`;
}

export function summarizeRecords(records) {
  const groups = new Map();
  for (const record of records) {
    if (record.amount_minor === null) continue;
    const key = `${record.displayed_date ?? ''}|${record.currency ?? ''}`;
    if (!groups.has(key)) {
      groups.set(key, {
        displayed_date: record.displayed_date,
        currency: record.currency,
        amount_minor: 0n,
        record_count: 0,
      });
    }
    const group = groups.get(key);
    group.amount_minor += BigInt(record.amount_minor);
    group.record_count += 1;
  }
  return [...groups.values()]
    .sort((a, b) => {
      const aKey = `${a.displayed_date ?? '9999-99-99'}|${a.currency ?? 'ZZZ'}`;
      const bKey = `${b.displayed_date ?? '9999-99-99'}|${b.currency ?? 'ZZZ'}`;
      return aKey < bKey ? -1 : aKey > bKey ? 1 : 0;
    })
    .map(group => ({ ...group, amount_minor: group.amount_minor.toString() }));
}

function element(document, tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function renderRecord(document, record, upcoming = false) {
  const row = element(document, 'tr');
  const counterparty = record.counterparty?.trim() || null;
  row.append(element(document, 'td', counterparty ? '' : 'unknown', counterparty ?? 'Okänd mottagare'));

  const dateCell = element(document, 'td');
  dateCell.append(element(document, 'span', record.displayed_date ? 'date-value' : 'unknown', record.displayed_date ?? 'Okänt datum'));
  const dateLabel = {
    invoice_due_date: 'Förfallodatum',
    bank_payment_date: 'Betalningsdatum',
  }[record.date_kind];
  if (dateLabel && record.displayed_date) dateCell.append(element(document, 'span', 'cell-detail', dateLabel));
  row.append(dateCell);

  const amountCell = element(document, 'td', 'amount-cell');
  amountCell.append(element(document, 'span', record.amount_minor === null ? 'unknown' : '',
    record.amount_minor === null ? 'Okänt belopp' : formatMinorAmount(record.amount_minor)));
  amountCell.append(element(document, 'span', record.currency ? 'cell-detail' : 'cell-detail unconfirmed',
    record.currency ?? 'Valuta ej bekräftad'));
  row.append(amountCell);

  const status = record.status_original?.trim() || null;
  const statusCell = element(document, 'td', status || upcoming ? '' : 'unknown',
    upcoming ? 'Inlagd för betalning' : status ?? 'Okänd');
  const state = {
    not_scheduled: 'Inte upplagd för betalning',
    draft: 'Utkast / ej signerat',
    scheduled: 'Signerat / väntar',
    booked: 'Bokfört',
    failed: 'Misslyckat',
    cancelled: 'Makulerat',
  }[record.payment_state];
  if (upcoming) statusCell.append(element(document, 'span', 'cell-detail', 'Kommande transaktioner'));
  else if (state) statusCell.append(element(document, 'span', 'cell-detail', state));
  row.append(statusCell);
  return row;
}

function renderTotal(document, group) {
  const item = element(document, 'li', group.currency ? 'total-card' : 'total-card is-unconfirmed');
  const label = `${group.displayed_date ?? 'Datum saknas'} · ${group.currency ?? 'Valuta ej bekräftad'}`;
  item.append(element(document, 'p', 'total-label', label));
  item.append(element(document, 'strong', 'total-amount', formatMinorAmount(group.amount_minor)));
  const count = `${group.record_count} ${group.record_count === 1 ? 'rad' : 'rader'}`;
  item.append(element(document, 'p', group.currency ? 'total-detail' : 'total-detail unconfirmed',
    group.currency ? count : `Obekräftad summa · ${count}`));
  return item;
}

function coverageNotes(observation) {
  const notes = [];
  const diagnostics = observation.diagnostics ?? {};
  const warnings = new Set(Array.isArray(observation.warnings) ? observation.warnings : []);
  if (Number.isSafeInteger(diagnostics.rejected_rows) && diagnostics.rejected_rows > 0) {
    notes.push(`${diagnostics.rejected_rows} möjliga ${diagnostics.rejected_rows === 1 ? 'rad kunde' : 'rader kunde'} inte läsas säkert.`);
  }
  if (diagnostics.truncated === true || warnings.has('TRUNCATED')) {
    notes.push('Läsprovets radgräns nåddes. Ytterligare rader kan finnas på sidan.');
  }
  if (warnings.has('KIVRA_OPEN_TABS')) notes.push('Endast öppnade fakturaflikar i detta fönster lästes. Listan i Kivra är inte kontrollerad.');
  if (diagnostics.has_iframes === true || warnings.has('IFRAMES_IGNORED')) {
    notes.push('Innehåll i inbäddade ramar har inte lästs.');
  }
  if (['MISSING_OR_INVALID_FIELDS', 'AMBIGUOUS_FIELDS', 'FIELD_TOO_LONG', 'UNLABELED_ACTION_ROWS']
    .some(code => warnings.has(code))) {
    notes.push('Fält som inte kunde tolkas säkert har lämnats okända.');
  }
  if (warnings.has('UNSUPPORTED_CURRENCY')) {
    notes.push('En valuta stöds inte av läsprovet. Sådana belopp är inte bekräftade.');
  }
  if (warnings.has('INCOMING_OR_ZERO_IGNORED')) {
    notes.push('Insättningar och nollbelopp ingår inte. Endast utbetalningar från den öppna kontolistan läses.');
  }
  return notes;
}

const HISTORY_KEY = 'reader-failure-history-v1';
const HISTORY_LIMIT = 12;
const HISTORY_AGE = 7 * 24 * 60 * 60 * 1000;

// Independent of the panel connection and its credentials. Persist only
// the revalidated failure envelope, never successful financial records.
export function createFailureHistory(api = globalThis.chrome, now = () => Date.now()) {
  const storage = api?.storage?.local;
  let queue = Promise.resolve();
  const serial = operation => {
    const next = queue.then(operation);
    queue = next.catch(() => {});
    return next;
  };
  async function secure() {
    if (!storage?.setAccessLevel || !storage.get || !storage.set || !storage.remove) throw Error('HISTORY_UNAVAILABLE');
    await storage.setAccessLevel({accessLevel:'TRUSTED_CONTEXTS'});
  }
  function prune(value) {
    const cutoff = now() - HISTORY_AGE;
    if (!Array.isArray(value)) return [];
    return value.slice(0,HISTORY_LIMIT).flatMap(entry => {
      if (!entry || !Number.isSafeInteger(entry.at) || entry.at < cutoff || entry.at > now()) return [];
      const failure = validateReadResult(entry.failure);
      if (failure.ok) return [];
      return [{at:entry.at, version:['0.8.0','0.8.1','0.8.2','0.8.3','0.8.4','0.9.0','0.9.1','0.9.2'].includes(entry.version) ? entry.version : 'unknown', failure}];
    });
  }
  async function load() {
    await secure();
    const data = await storage.get(HISTORY_KEY);
    const entries = prune(data[HISTORY_KEY]);
    // Write only when the stored representation is stale or malformed.
    if (JSON.stringify(data[HISTORY_KEY]) !== JSON.stringify(entries))
      await storage.set({[HISTORY_KEY]:entries});
    return entries;
  }
  return {
    list: () => serial(load),
    save: result => serial(async () => {
      const failure = validateReadResult(result);
      if (failure.ok) return load();
      const entries = [{at:now(),version:'0.9.2',failure}, ...await load()].slice(0,HISTORY_LIMIT);
      await storage.set({[HISTORY_KEY]:entries});
      return entries;
    }),
    clear: () => serial(async () => { await secure(); await storage.remove(HISTORY_KEY); return []; }),
  };
}

export function createPopup({ document, capture = (index) => captureActiveTab(globalThis.chrome, index), bulkCapture = captureKivraTabs, syncClient, randomUUID, history = createFailureHistory() }) {
  const ids = ['account-choices', 'read-button', 'bulk-read-button', 'clear-button', 'read-status', 'results', 'record-count', 'read-context',
    'coverage-notes', 'date-explanation', 'records-table-container', 'records-body',
    'empty-result', 'totals-section', 'totals-list', 'totals-note',
    'failure-diagnostics', 'failure-diagnostics-counts', 'failure-history', 'failure-history-status',
    'failure-history-json', 'copy-failure-history', 'clear-failure-history'];
  const ui = Object.fromEntries(ids.map(id => [id, document.getElementById(id)]));
  if (Object.values(ui).some(node => !node)) throw new Error('POPUP_MARKUP_MISSING');
  const sync = createSyncUi({ document, onSourceChange: () => clear(), ...(syncClient ? { client: syncClient } : {}),
    ...(randomUUID ? { randomUUID } : {}) });

  let reading = false;
  let generation = 0;
  let hasFailure = false;
  let historyAlive = true;
  let historyEpoch = 0;
  function showHistory(entries) {
    if (!historyAlive) return;
    ui['failure-history-json'].value = entries.length ? JSON.stringify({schema_version:'sundby-failure-history-v1',entries},null,2) : '';
    ui['copy-failure-history'].disabled = !entries.length;
    ui['clear-failure-history'].disabled = !entries.length;
    ui['failure-history-status'].textContent = entries.length ? entries.length + ' sparade läsfel.' : 'Inga sparade läsfel.';
  }
  function historyUnavailable() {
    if (historyAlive) ui['failure-history-status'].textContent = 'Lokal fellagring är inte tillgänglig.';
  }
  async function refreshHistory() {
    const epoch = ++historyEpoch;
    try { const entries = await history.list(); if (epoch === historyEpoch) showHistory(entries); }
    catch { if (epoch === historyEpoch) historyUnavailable(); }
  }
  async function rememberFailure(result) {
    const epoch = ++historyEpoch;
    try { const entries = await history.save(result); if (epoch === historyEpoch) showHistory(entries); }
    catch { if (epoch === historyEpoch) historyUnavailable(); }
  }
  async function copyHistory() {
    const value = ui['failure-history-json'].value;
    if (!value) return;
    try {
      await document.defaultView.navigator.clipboard.writeText(value);
      if (historyAlive) ui['failure-history-status'].textContent = 'Felrapport kopierad.';
    } catch {
      ui['failure-history-json'].focus();
      ui['failure-history-json'].select();
      ui['failure-history-status'].textContent = 'Tryck Ctrl+C för att kopiera den markerade rapporten.';
    }
  }
  async function clearHistory() {
    const epoch = ++historyEpoch;
    try { const entries = await history.clear(); if (epoch === historyEpoch) showHistory(entries); }
    catch { if (epoch === historyEpoch) historyUnavailable(); }
  }
  refreshHistory();

  function setBusy(busy) {
    reading = busy;
    ui['read-button'].disabled = busy;
    ui['bulk-read-button'].disabled = busy;
    ui['read-button'].classList.toggle('is-loading', busy);
    ui['read-button'].setAttribute('aria-busy', String(busy));
    ui['read-button'].textContent = busy ? 'Läser listan…' : 'Läs den öppna sidan';
    ui['clear-button'].disabled = busy || (ui.results.hidden && !hasFailure);
  }

  function setStatus(message, isError = false) {
    hasFailure = isError;
    ui['read-status'].textContent = message;
    ui['read-status'].classList.toggle('is-error', isError);
    ui['clear-button'].disabled = reading || (ui.results.hidden && !hasFailure);
  }

  function emptyResults() {
    ui['account-choices'].replaceChildren();
    sync.clearObservation();
    hasFailure = false;
    ui['failure-diagnostics'].hidden = true;
    ui['failure-diagnostics'].open = false;
    ui['failure-diagnostics-counts'].replaceChildren();
    ui.results.hidden = true;
    ui['record-count'].textContent = '';
    ui['read-context'].textContent = '';
    ui['read-context'].hidden = true;
    ui['records-body'].replaceChildren();
    ui['totals-list'].replaceChildren();
    ui['coverage-notes'].replaceChildren();
    ui['coverage-notes'].hidden = true;
    ui['date-explanation'].hidden = true;
    ui['totals-section'].hidden = true;
    ui['totals-note'].textContent = '';
    ui['totals-note'].hidden = true;
    ui['empty-result'].hidden = true;
  }

  function showFailureDiagnostics(diagnostics, accountStep) {
    const accountChecks = {
      columns: 'Tabellens kolumnrubriker', group: 'Rubriken för kommande transaktioner',
      group_size: 'Antalet rader i den öppna gruppen', withdrawals: 'De daterade uttagsraderna',
    };
    const counts = [
      ['Tabeller', diagnostics.tables],
      ['Rader', diagnostics.rows],
      ['Celler', diagnostics.cells],
      ['Åtgärdskontroller', diagnostics.action_controls],
      ['Öppna skugg-DOM-rötter', diagnostics.open_shadow_roots],
      ['Inbäddade ramar', diagnostics.iframes],
    ];
    ui['failure-diagnostics-counts'].replaceChildren(
      ...counts.map(([label, count]) => element(document, 'li', '', `${label}: ${count}`)),
      element(document, 'li', '', `Räknegräns nådd: ${diagnostics.scan_limited ? 'Ja' : 'Nej'}`),
    );
    if (accountStep) ui['failure-diagnostics-counts'].append(
      element(document, 'li', '', 'Kontroll som stannade: ' + accountChecks[accountStep]));
    ui['failure-diagnostics'].hidden = false;
  }

  function clear() {
    generation += 1;
    emptyResults();
    setBusy(false);
    setStatus('Läsresultatet är rensat.');
  }

  async function showObservation(observation, expectedGeneration) {
    const records = observation.records;
    const upcoming = observation.schema_version === 'sundby-seb-read-v3';
    const source = ({ seb: 'SEB', nordea: 'Nordea', kivra: 'Kivra' })[observation.source];
    ui['read-context'].textContent = upcoming ? (observation.evidence_scope === 'seb_account_upcoming'
      ? 'SEB · Kontots kommande transaktioner · Utbetalningar' : 'SEB · Kommande transaktioner · Inrikes · Utbetalningar från ett konto')
      : `${source} · ${observation.view_type === 'payments' ? 'Kommande betalningar · endast uttrycklig radstatus' : 'Fakturor'}`;
    if (observation.source === 'kivra') ui['read-context'].textContent += '. Kivras status visas som underlag; betalningen bekräftas genom en kopplad bankbetalning.';
    ui['read-context'].hidden = false;
    const rows = document.createDocumentFragment();
    for (const record of records) rows.append(renderRecord(document, record, upcoming));
    ui['records-body'].replaceChildren(rows);

    const totals = document.createDocumentFragment();
    const groups = summarizeRecords(records);
    for (const group of groups) totals.append(renderTotal(document, group));
    ui['totals-list'].replaceChildren(totals);
    ui['totals-section'].hidden = groups.length === 0;

    const notes = coverageNotes(observation);
    ui['coverage-notes'].replaceChildren(...notes.map(note => element(document, 'li', '', note)));
    ui['coverage-notes'].hidden = notes.length === 0;
    ui['date-explanation'].hidden = !records.some(record => record.date_kind === 'unknown');
    ui['records-table-container'].hidden = records.length === 0;
    ui['empty-result'].hidden = records.length !== 0;
    ui['record-count'].textContent = `${records.length} ${records.length === 1 ? 'rad' : 'rader'}`;

    const missingAmounts = records.filter(record => record.amount_minor === null).length;
    const unconfirmedCurrency = records.some(record => record.amount_minor !== null && record.currency === null);
    const totalNotes = [];
    if (missingAmounts) {
      totalNotes.push(`${missingAmounts} ${missingAmounts === 1 ? 'rad saknar' : 'rader saknar'} läsbart belopp och ingår inte i summorna.`);
    }
    if (unconfirmedCurrency) {
      totalNotes.push('Belopp utan bekräftad valuta hålls separat; deras summa är obekräftad.');
    }
    ui['totals-note'].textContent = totalNotes.join(' ');
    ui['totals-note'].hidden = totalNotes.length === 0;
    ui.results.hidden = false;
    ui['clear-button'].disabled = false;
    await sync.setObservation(observation);
    if (expectedGeneration !== generation) return;
    setStatus(`${records.length} ${records.length === 1 ? 'rad lästes' : 'rader lästes'} från den inlästa delen av listan.`);
  }

  async function read(bulk = false, accountIndex = null) {
    if (reading) return;
    const currentGeneration = ++generation;
    emptyResults();
    setBusy(true);
    setStatus(bulk === true ? 'Läser öppna Kivra-fakturor…' : 'Läser den aktiva fliken…');
    let result;
    try {
      result = validateReadResult(await (bulk === true ? bulkCapture() : capture(accountIndex)));
    } catch {
      // Bank-page data or runtime error details must never enter logs or the UI.
      result = { ok: false, error: 'READ_FAILED' };
    }
    if (currentGeneration !== generation) return;
    setBusy(false);
    if (!result || result.ok !== true) {
      if (result?.error === 'CHOOSE_ACCOUNT_LIST') {
        setStatus('Välj kontot som panelkopplingen gäller. Kontona visas i samma ordning som på SEB-sidan.');
        ui['clear-button'].disabled = false;
        for (let i = 0; i < result.account_count; i++) {
          const button = element(document, 'button', 'button button-secondary', i === 0 ? 'Konto 1 (överst)' : 'Konto ' + (i + 1));
          button.type = 'button';
          button.addEventListener('click', () => read(false, i));
          ui['account-choices'].append(button);
        }
        return;
      }
      const message = Object.hasOwn(ERROR_MESSAGES, result?.error)
        ? ERROR_MESSAGES[result.error] : ERROR_MESSAGES.READ_FAILED;
      setStatus(message, true);
      if (result?.error === 'LIST_NOT_RECOGNIZED' && result.diagnostics) {
        showFailureDiagnostics(result.diagnostics, result.account_step);
      }
      ui['failure-history'].open = true;
      await rememberFailure(result);
      return;
    }
    try {
      await showObservation(result.observation, currentGeneration);
    } catch {
      emptyResults();
      ui['clear-button'].disabled = true;
      setStatus(ERROR_MESSAGES.INVALID_RESULT, true);
      await rememberFailure({ok:false,error:'INVALID_RESULT'});
    }
  }

  const readBulk = () => read(true);
  ui['read-button'].addEventListener('click', read);
  ui['bulk-read-button'].addEventListener('click', readBulk);
  ui['clear-button'].addEventListener('click', clear);
  ui['copy-failure-history'].addEventListener('click', copyHistory);
  ui['clear-failure-history'].addEventListener('click', clearHistory);

  return {
    read,
    clear,
    sync,
    destroy() {
      historyAlive = false;
      generation += 1;
      emptyResults();
      setBusy(false);
      sync.destroy();
      ui['read-button'].removeEventListener('click', read);
      ui['bulk-read-button'].removeEventListener('click', readBulk);
      ui['clear-button'].removeEventListener('click', clear);
      ui['copy-failure-history'].removeEventListener('click', copyHistory);
      ui['clear-failure-history'].removeEventListener('click', clearHistory);
    },
  };
}

if (typeof document !== 'undefined') createPopup({ document });
