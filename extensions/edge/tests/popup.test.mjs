import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { JSDOM } from 'jsdom';
import { createPopup, formatMinorAmount, summarizeRecords } from '../popup.js';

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
  assert.match(document.querySelector('.privacy-note').textContent, /Panelen uppdateras inte/);
  assert.match(document.querySelector('.privacy-note').textContent, /försvinner när du stänger/);
  await popup.read();
  assert.equal(captureCount, 1);
  assert.equal(document.getElementById('results').hidden, false);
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
  for (const code of ['UNSUPPORTED_PAGE', 'UNSUPPORTED_VIEW', 'UNSUPPORTED_FRAME',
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
