import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { JSDOM } from 'jsdom';
import { createPopup, createFailureHistory, formatMinorAmount, summarizeRecords } from '../popup.js';

const markup = readFileSync(new URL('../popup.html', import.meta.url), 'utf8');

function record(overrides = {}) {
  return {
    row_index: 1,
    counterparty: 'Påhittad Leverantör AB',
    amount_minor: '123456',
    currency: 'SEK',
    displayed_date: '2030-12-10',
    date_kind: 'unknown',
    status_original: null,
    payment_state: 'unknown',
    source_record_id: null,
    ...overrides,
  };
}

function observation(records = [record()], overrides = {}) {
  return {
    schema_version: 'sundby-seb-read-v1',
    source: 'seb',
    parser_version: 'seb-dom-probe-v1',
    observed_at: '2030-12-01T12:00:00.000Z',
    view_type: 'unclassified',
    coverage: { state: 'partial', rows_observed: records.length, displayed_total: null, pagination_state: 'unknown' },
    records: records.map((row, index) => ({ ...row, row_index: index + 1 })),
    warnings: ['PARTIAL_COVERAGE'],
    diagnostics: { layout: 'table', recognized_rows: records.length, rejected_rows: 0, has_iframes: false, truncated: false },
    ...overrides,
  };
}

function unreadableList(overrides = {}) {
  return { ok: false, error: 'LIST_NOT_RECOGNIZED', diagnostics: {
    schema_version: 'sundby-dom-counts-v1', tables: 0, rows: 12, cells: 48,
    action_controls: 7, open_shadow_roots: 2, iframes: 1, scan_limited: false, ...overrides,
  } };
}

function setup(t, capture = async () => ({ ok: true, observation: observation() })) {
  const dom = new JSDOM(markup, { url: 'https://synthetic-popup.invalid/' });
  const popup = createPopup({ document: dom.window.document, capture });
  t.after(() => {
    popup.destroy();
    dom.window.close();
  });
  return { dom, document: dom.window.document, popup };
}

test('amount formatting preserves exact hundredths beyond safe integer precision', () => {
  assert.equal(formatMinorAmount('900719925474099301'), '9\u00a0007\u00a0199\u00a0254\u00a0740\u00a0993,01');
  assert.equal(formatMinorAmount('0'), '0,00');
  assert.equal(formatMinorAmount('7'), '0,07');
  assert.equal(formatMinorAmount('-123456'), '−1\u00a0234,56');
  assert.throws(() => formatMinorAmount(123), /INVALID_MINOR_AMOUNT/);
  assert.throws(() => formatMinorAmount('1.23'), /INVALID_MINOR_AMOUNT/);
});

test('summaries keep dates, currencies, and unconfirmed currency groups separate', () => {
  const groups = summarizeRecords([
    record({ amount_minor: '900719925474099301' }),
    record({ amount_minor: '99' }),
    record({ currency: 'EUR', amount_minor: '500' }),
    record({ currency: null, amount_minor: '700' }),
    record({ amount_minor: null }),
    record({ displayed_date: null, amount_minor: '800' }),
    record({ displayed_date: '2030-12-11', amount_minor: '900' }),
  ]);
  assert.deepEqual(groups, [
    { displayed_date: '2030-12-10', currency: 'EUR', amount_minor: '500', record_count: 1 },
    { displayed_date: '2030-12-10', currency: 'SEK', amount_minor: '900719925474099400', record_count: 2 },
    { displayed_date: '2030-12-10', currency: null, amount_minor: '700', record_count: 1 },
    { displayed_date: '2030-12-11', currency: 'SEK', amount_minor: '900', record_count: 1 },
    { displayed_date: null, currency: 'SEK', amount_minor: '800', record_count: 1 },
  ]);
});

test('opening the popup never starts a capture or restores prior bank data', async t => {
  let captureCount = 0;
  const { document, popup } = setup(t, async () => {
    captureCount += 1;
    return { ok: true, observation: observation() };
  });
  assert.equal(captureCount, 0);
  assert.equal(document.getElementById('results').hidden, true);
  assert.equal(document.getElementById('clear-button').disabled, true);
  assert.equal(document.querySelector('.probe-label').textContent, 'Panelsynk 0.9.2');
  assert.equal(document.getElementById('failure-diagnostics').hidden, true);
  assert.match(document.querySelector('.privacy-note').textContent, /Överföring sker först när du väljer/);
  assert.match(document.querySelector('.privacy-note').textContent, /försvinner när du stänger/);
  await popup.read();
  assert.equal(captureCount, 1);
  assert.equal(document.getElementById('results').hidden, false);
});

test('v2 shows an explicit bank status and its interpretation without inferring from generic wording', async t => {
  const captured = observation([
    record({ reference: '00001881', status_original: 'Signerad', payment_state: 'scheduled' }),
    record({ reference: null, status_original: 'Bokförd', payment_state: 'booked' }),
    record({ reference: null, status_original: 'Behandlad', payment_state: 'unknown' }),
  ], { schema_version: 'sundby-seb-read-v2', parser_version: 'seb-dom-probe-v2' });
  const { document, popup } = setup(t, async () => ({ ok: true, observation: captured }));
  await popup.read();
  const rows = [...document.getElementById('records-body').querySelectorAll('tr')];
  assert.equal(rows.length, 3);
  assert.equal(rows[0].cells[3].firstChild.textContent, 'Signerad');
  assert.equal(rows[0].cells[3].querySelector('.cell-detail').textContent, 'Signerat / väntar');
  assert.equal(rows[1].cells[3].firstChild.textContent, 'Bokförd');
  assert.equal(rows[1].cells[3].querySelector('.cell-detail').textContent, 'Bokfört');
  assert.equal(rows[2].cells[3].textContent, 'Behandlad');
  assert.equal(rows[2].cells[3].querySelector('.cell-detail'), null);
});

test('upcoming domestic payments show their source and scheduled meaning without a fabricated status cell', async t => {
  const upcoming = observation([record({ reference: null, status_original: null,
    payment_state: 'scheduled', date_kind: 'bank_payment_date' })], {
    schema_version: 'sundby-seb-read-v3', parser_version: 'seb-dom-probe-v3',
    view_type: 'payments', evidence_scope: 'seb_upcoming_domestic',
    warnings: ['PARTIAL_DOM_VIEW', 'INCOMING_OR_ZERO_IGNORED'],
  });
  let calls = 0;
  const { document, popup } = setup(t, async () => ({ ok: true, observation: ++calls === 1 ? upcoming : observation() }));
  await popup.read();
  const context = document.getElementById('read-context');
  assert.equal(context.hidden, false);
  assert.match(context.textContent, /Kommande transaktioner · Inrikes/);
  const row = document.getElementById('records-body').querySelector('tr');
  assert.equal(row.cells[3].firstChild.textContent, 'Inlagd för betalning');
  assert.equal(row.cells[3].querySelector('.cell-detail').textContent, 'Kommande transaktioner');
  assert.doesNotMatch(row.cells[3].textContent, /Bokfört|Genomförd|Okänd/);
  assert.equal(row.cells[1].querySelector('.cell-detail').textContent, 'Betalningsdatum');
  assert.equal(row.cells[2].firstChild.textContent, '1\u00a0234,56');
  assert.match(document.getElementById('coverage-notes').textContent, /Insättningar och nollbelopp ingår inte/);
  assert.match(document.getElementById('send-status').textContent, /gemensam nyckel för fakturor och betalningar/);
  assert.equal(document.getElementById('send-section').hidden, false);
  await popup.read();
  assert.equal(context.hidden, false);
  assert.equal(context.textContent, 'SEB · Fakturor');
  popup.clear();
  assert.equal(context.hidden, true);
});

test('captured values are literal text and original status is never inferred', async t => {
  const unsafeCounterparty = '<img src=x onerror="syntheticTest()">';
  const unsafeStatus = '<button>Godkänn</button>';
  const { document, popup } = setup(t, async () => ({
    ok: true,
    observation: observation([
      record({ counterparty: unsafeCounterparty, status_original: unsafeStatus, date_kind: 'invoice_due_date' }),
      record({ counterparty: null, currency: null, status_original: null }),
      record({ date_kind: 'bank_payment_date' }),
    ]),
  }));
  await popup.read();
  const rows = [...document.querySelectorAll('#records-body tr')];
  assert.equal(rows[0].cells[0].textContent, unsafeCounterparty);
  assert.equal(rows[0].cells[3].textContent, unsafeStatus);
  assert.equal(document.querySelector('#records-body img'), null);
  assert.equal(document.querySelector('#records-body button'), null);
  assert.match(rows[0].cells[1].textContent, /Förfallodatum/);
  assert.match(rows[2].cells[1].textContent, /Betalningsdatum/);
  assert.equal(rows[1].cells[0].textContent, 'Okänd mottagare');
  assert.equal(rows[1].cells[3].textContent, 'Okänd');
  assert.match(rows[1].cells[2].textContent, /Valuta ej bekräftad/);
  assert.doesNotMatch(rows[1].cells[2].textContent, /SEK/);
  assert.equal(document.getElementById('date-explanation').hidden, false);
  assert.equal(document.querySelectorAll('#date-explanation').length, 1);
});

test('preview clearly marks partial coverage, unconfirmed sums, and missing amounts', async t => {
  const { document, popup } = setup(t, async () => ({
    ok: true,
    observation: observation([
      record({ currency: null, amount_minor: '1000' }),
      record({ currency: null, amount_minor: '2000' }),
      record({ currency: 'EUR', amount_minor: '4000' }),
      record({ amount_minor: null }),
    ], {
      diagnostics: { layout: 'table', recognized_rows: 4, rejected_rows: 2, has_iframes: true, truncated: true },
      warnings: ['PARTIAL_COVERAGE', 'AMBIGUOUS_FIELDS'],
    }),
  }));
  await popup.read();
  assert.match(document.querySelector('.coverage').textContent, /kan vara ofullständigt/);
  assert.match(document.querySelector('.coverage').textContent, /2 möjliga rader kunde inte läsas/);
  assert.match(document.querySelector('.coverage').textContent, /radgräns nåddes/);
  assert.match(document.querySelector('.coverage').textContent, /inbäddade ramar/);
  assert.match(document.querySelector('.coverage').textContent, /lämnats okända/);
  const unconfirmed = document.querySelector('.total-card.is-unconfirmed');
  assert.match(unconfirmed.textContent, /Valuta ej bekräftad/);
  assert.match(unconfirmed.textContent, /Obekräftad summa/);
  assert.equal(unconfirmed.querySelector('.total-amount').textContent, '30,00');
  assert.doesNotMatch(unconfirmed.textContent, /SEK|EUR/);
  assert.match(document.getElementById('totals-note').textContent, /1 rad saknar läsbart belopp/);
  assert.match(document.getElementById('totals-note').textContent, /hålls separat/);
});

test('a second read removes the previous capture immediately and cannot run twice', async t => {
  let finishCapture;
  let captureCount = 0;
  const { document, popup } = setup(t, async () => {
    captureCount += 1;
    if (captureCount === 1) return { ok: true, observation: observation() };
    return new Promise(resolve => { finishCapture = resolve; });
  });
  await popup.read();
  const pending = popup.read();
  assert.equal(document.getElementById('results').hidden, true);
  assert.equal(document.getElementById('records-body').textContent, '');
  assert.equal(document.getElementById('read-button').disabled, true);
  assert.equal(document.getElementById('read-button').getAttribute('aria-busy'), 'true');
  assert.equal(document.getElementById('clear-button').disabled, true);
  await popup.read();
  assert.equal(captureCount, 2);
  finishCapture({ ok: false, error: 'LIST_NOT_RECOGNIZED' });
  await pending;
  assert.equal(document.getElementById('read-button').disabled, false);
  assert.equal(document.getElementById('read-button').getAttribute('aria-busy'), 'false');
  assert.equal(document.getElementById('results').hidden, true);
  assert.match(document.getElementById('read-status').textContent, /Ingen betalningslista/);
});

test('clear removes all captured text and a late response cannot restore it', async t => {
  let finishCapture;
  let captureCount = 0;
  const { document, popup } = setup(t, async () => {
    captureCount += 1;
    if (captureCount === 1) return { ok: true, observation: observation() };
    return new Promise(resolve => { finishCapture = resolve; });
  });
  await popup.read();
  popup.clear();
  assert.equal(document.getElementById('results').hidden, true);
  assert.equal(document.getElementById('records-body').textContent, '');
  assert.equal(document.getElementById('totals-list').textContent, '');
  assert.doesNotMatch(document.body.textContent, /Påhittad Leverantör/);
  assert.equal(document.getElementById('clear-button').disabled, true);
  const pending = popup.read();
  popup.clear();
  finishCapture({ ok: true, observation: observation() });
  await pending;
  assert.equal(document.getElementById('results').hidden, true);
  assert.doesNotMatch(document.body.textContent, /Påhittad Leverantör/);
});

test('fixed errors are helpful and arbitrary error contents never appear', async t => {
  for (const code of ['UNSUPPORTED_PAGE', 'UNSUPPORTED_VIEW', 'UNSUPPORTED_FRAME', 'MULTIPLE_ACCOUNT_LISTS', 'NO_OUTGOING_PAYMENTS',
    'LIST_NOT_RECOGNIZED', 'READ_FAILED', 'PERMISSION_DENIED', 'NO_ACTIVE_TAB', 'INVALID_RESULT']) {
    await t.test(code, async t => {
      const { document, popup } = setup(t, async () => ({ ok: false, error: code }));
      await popup.read();
      assert.equal(document.getElementById('read-status').classList.contains('is-error'), true);
      assert.doesNotMatch(document.getElementById('read-status').textContent, new RegExp(code));
      assert.equal(document.getElementById('results').hidden, true);
    });
  }
  await t.test('unknown error', async t => {
    const { document, popup } = setup(t, async () => ({ ok: false, error: 'SYNTHETIC_PRIVATE_ERROR' }));
    await popup.read();
    assert.doesNotMatch(document.body.textContent, /SYNTHETIC_PRIVATE_ERROR/);
  });
  await t.test('thrown exception', async t => {
    const { document, popup } = setup(t, async () => { throw new Error('SYNTHETIC_PRIVATE_ERROR'); });
    await popup.read();
    assert.doesNotMatch(document.body.textContent, /SYNTHETIC_PRIVATE_ERROR/);
  });
});

test('a malformed result is not displayed or summarized', async t => {
  const { document, popup } = setup(t, async () => ({
    ok: true,
    observation: observation([record({ currency: 'JPY', amount_minor: '100' })]),
  }));
  await popup.read();
  assert.equal(document.getElementById('results').hidden, true);
  assert.equal(document.getElementById('totals-list').textContent, '');
  assert.match(document.getElementById('read-status').textContent, /kunde inte verifieras/);
});

test('unrecognized-list details begin collapsed and display only fixed labels and counts', async t => {
  const { document, popup } = setup(t, async () => unreadableList());
  await popup.read();
  const details = document.getElementById('failure-diagnostics');
  assert.equal(details.hidden, false);
  assert.equal(details.open, false);
  assert.equal(details.querySelector('summary').textContent, 'Teknisk lässtatus');
  assert.equal(document.getElementById('read-status').nextElementSibling, details);
  assert.deepEqual([...details.querySelectorAll('li')].map(item => item.textContent), [
    'Tabeller: 0', 'Rader: 12', 'Celler: 48', 'Åtgärdskontroller: 7',
    'Öppna skugg-DOM-rötter: 2', 'Inbäddade ramar: 1', 'Räknegräns nådd: Nej',
  ]);
  assert.match(details.textContent, /huvuddokumentet/);
  assert.match(details.textContent, /inklusive öppna skugg-DOM-komponenter/);
  assert.match(details.textContent, /inbäddade ramar och stängda skugg-DOM-rötter ingår inte/);
  assert.equal(document.getElementById('clear-button').disabled, false);
  assert.equal(document.getElementById('results').hidden, true);
});

test('unexpected diagnostic text and URLs cannot enter the popup', async t => {
  const privateText = '<img src="https://example.test/synthetic-private" onerror="synthetic-private()">';
  const inputs = [
    unreadableList({ html: privateText }),
    unreadableList({ url: 'https://example.test/synthetic-private' }),
    unreadableList({ rows: privateText }),
    unreadableList({ scan_limited: privateText }),
    { ...unreadableList(), error: 'READ_FAILED' },
  ];
  for (const input of inputs) {
    await t.test('discarded diagnostic', async t => {
      const { document, popup } = setup(t, async () => input);
      await popup.read();
      assert.equal(document.getElementById('failure-diagnostics').hidden, true);
      assert.equal(document.getElementById('failure-diagnostics-counts').textContent, '');
      assert.doesNotMatch(document.body.innerHTML, /synthetic-private/);
      assert.equal(document.getElementById('failure-diagnostics').querySelector('img'), null);
    });
  }
});

test('failure diagnostics disappear immediately on another read, success, clear, and destroy', async t => {
  let nextResult = unreadableList({ scan_limited: true });
  const { document, popup } = setup(t, async () => nextResult);
  const details = document.getElementById('failure-diagnostics');
  const counts = document.getElementById('failure-diagnostics-counts');
  const assertEmpty = () => {
    assert.equal(details.hidden, true);
    assert.equal(details.open, false);
    assert.equal(counts.textContent, '');
  };
  await popup.read();
  assert.match(counts.textContent, /Räknegräns nådd: Ja/);
  details.open = true;
  let finishCapture;
  nextResult = new Promise(resolve => { finishCapture = resolve; });
  const pending = popup.read();
  assertEmpty();
  finishCapture({ ok: true, observation: observation() });
  await pending;
  assertEmpty();
  assert.equal(document.getElementById('results').hidden, false);

  nextResult = unreadableList();
  await popup.read();
  details.open = true;
  document.getElementById('clear-button').click();
  assertEmpty();
  assert.equal(document.getElementById('clear-button').disabled, true);
  assert.equal(document.getElementById('read-status').classList.contains('is-error'), false);

  await popup.read();
  details.open = true;
  popup.destroy();
  assertEmpty();
  assert.equal(document.getElementById('clear-button').disabled, true);
});

test('clearing or destroying a pending read prevents late failure diagnostics', async t => {
  for (const action of ['clear', 'destroy']) {
    await t.test(action, async t => {
      let finishCapture;
      const { document, popup } = setup(t, () => new Promise(resolve => { finishCapture = resolve; }));
      const pending = popup.read();
      popup[action]();
      finishCapture(unreadableList());
      await pending;
      assert.equal(document.getElementById('failure-diagnostics').hidden, true);
      assert.equal(document.getElementById('failure-diagnostics-counts').textContent, '');
      assert.equal(document.getElementById('clear-button').disabled, true);
    });
  }
});

test('Kivra displays source status without presenting it as a confirmed bank payment', async t => {
  const value = observation(['Hanterad', 'Betald', 'Obetald'].map(status => record({
    reference: null, status_original: status, payment_state: 'unknown', date_kind: 'invoice_due_date',
  })), { schema_version: 'sundby-provider-read-v1', parser_version: 'provider-dom-probe-v1',
    source: 'kivra', view_type: 'invoices', evidence_scope: 'kivra_invoices' });
  const { popup, document } = setup(t, async () => ({ ok: true, observation: value }));
  await popup.read();
  const rows = [...document.getElementById('records-body').querySelectorAll('tr')];
  assert.deepEqual(rows.map(row => row.cells[3].textContent), ['Hanterad', 'Betald', 'Obetald']);
  assert.equal(rows.some(row => row.cells[3].querySelector('.cell-detail')), false);
  assert.match(document.getElementById('read-context').textContent, /Kivra · Fakturor.*kopplad bankbetalning/);
  assert.equal(document.getElementById('connection-source').value, 'kivra');
});

test('failure history persists safe reports, prunes old reports and clears independently', async () => {
  const data={};
  let restricted=false;
  const api={storage:{local:{
    setAccessLevel:async ({accessLevel})=>{restricted=accessLevel==='TRUSTED_CONTEXTS';},
    get:async key=>{assert.equal(restricted,true);return {[key]:data[key]};},
    set:async values=>{assert.equal(restricted,true);Object.assign(data,structuredClone(values));},
    remove:async key=>{delete data[key];}
  }}};
  let now=1700000000000;
  const history=createFailureHistory(api,()=>now);
  const report={...unreadableList(),raw_html:'SYNTHETIC_SECRET',trace:{schema_version:'sundby-reader-trace-v1',source:'kivra',limited:false,events:[['kivra.fail.sender_received']]}};
  await history.save(report);
  assert.equal((await createFailureHistory(api,()=>now).list()).length,1);
  assert.doesNotMatch(JSON.stringify(data),/SYNTHETIC_SECRET/);
  for(let i=0;i<14;i++){now++;await history.save(report);}
  assert.equal((await history.list()).length,12);
  now+=8*24*60*60*1000;
  assert.equal((await history.list()).length,0);
  await history.save(report);
  await history.clear();
  assert.equal((await history.list()).length,0);
});
test('popup exposes saved report separately from transient read state', async t=>{
  const dom=new JSDOM(markup,{url:'https://synthetic-popup.invalid/'});
  const entries=[];
  const history={list:async()=>entries.slice(),save:async failure=>{entries.push({at:1700000000000,version:'0.8.0',failure});return entries.slice();},clear:async()=>{entries.length=0;return [];}};
  const popup=createPopup({document:dom.window.document,capture:async()=>unreadableList(),history});
  t.after(()=>{popup.destroy();dom.window.close();});
  const $=id=>dom.window.document.getElementById(id);
  await popup.read();
  assert.equal($('failure-history').open,true);
  assert.match($('failure-history-json').value,/LIST_NOT_RECOGNIZED/);
  assert.equal($('copy-failure-history').disabled,false);
  popup.clear();
  assert.match($('failure-history-json').value,/LIST_NOT_RECOGNIZED/);
  $('clear-failure-history').click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal($('failure-history-json').value,'');
});

test('account buttons request just the chosen list and disappear after selection', async t => {
  const requested = [];
  const {document, popup} = setup(t, async index => {
    requested.push(index);
    return index === null ? {ok:false, error:'CHOOSE_ACCOUNT_LIST', account_count:2} :
      {ok:true, observation:observation()};
  });
  await popup.read();
  const choices = document.getElementById('account-choices');
  assert.deepEqual([...choices.children].map(button => button.textContent), ['Konto 1 (överst)', 'Konto 2']);
  assert.equal(document.getElementById('results').hidden, true);
  choices.children[1].click();
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.deepEqual(requested, [null,1]);
  assert.equal(choices.childElementCount, 0);
  assert.equal(document.getElementById('results').hidden, false);
});
