import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { JSDOM } from '../../extensions/edge/node_modules/jsdom/lib/api.js';

const [html, source] = await Promise.all([
  readFile(new URL('../../src/household_finance/static/index.html', import.meta.url), 'utf8'),
  readFile(new URL('../../src/household_finance/static/app.js', import.meta.url), 'utf8'),
]);

test('bank status is literal evidence while the derived invoice remains a review item', async t => {
  // Wholly invented API data; jsdom never loads resources and fetch stays mocked.
  const dom = new JSDOM(html, { url: 'https://finance.example.invalid/', runScripts: 'outside-only' });
  const { window } = dom, { document } = window, errors = [], calls = [];
  window.addEventListener('error', event => { errors.push(event.error); event.preventDefault(); });
  t.after(() => { window.close(); assert.deepEqual(errors, []); });
  const status = 'Bokförd <img src="https://never.example.invalid/" onerror="window.injected=true">';
  const overview = {
    view_mode: 'payments_only', synthetic_only: true, provisional: true,
    balance: { balance_type: null, amount_minor: null, observed_at: null },
    lowest_balance_minor: null, top_up: { amount_minor: null },
    payment_schedule: { daily: [], total_outgoing_minor: '12345', estimated_total_minor: '0', provisional: true },
    warnings: [{ code: 'PAYMENT_EVIDENCE_MISSING' }], events: [], unknown_items: [], last_observations: [],
    invoices: [{ counterparty: 'Påhittad Skogsljus AB', amount_minor: '12345', currency: 'SEK',
      source: 'seb', reference: '00007821', invoice_due_date: '2031-04-17',
      status: 'needs_review', label: 'Behöver kontrolleras', action_required: true,
      payment_state_observed: 'booked', status_original: status, evidence_kind: 'bank_ui',
      bank_payment_dates: ['2031-04-16'] },
      { counterparty: 'Påhittad Nordea', amount_minor: '10000', currency:'SEK', source:'nordea',
        invoice_due_date:null, bank_payment_dates:['2031-04-18'], status:'scheduled', action_required:false }],
  };
  window.fetch = async path => {
    calls.push(path);
    let value;
    if (path === '/api/session') value = { csrf: 'invented-csrf', today: '2031-04-10', username: 'member-a' };
    else if (path === '/api/accounts') value = { accounts: [{ id: 'invented-plan', alias: 'Påhittad plan' }] };
    else if (path.startsWith('/api/overview?')) value = overview;
    else throw new Error('Unexpected API path in synthetic overview test');
    return { ok: true, json: async () => structuredClone(value) };
  };
  window.eval(source);
  for (let step = 0; step < 4; step += 1) await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls.length, 3);
  const body = document.getElementById('invoice-rows'), row = body.querySelector('tr');
  assert.equal(row.cells[3].querySelector('.badge').textContent, 'Behöver kontrolleras');
  assert.equal(row.cells[3].querySelector('.badge').classList.contains('action'), true);
  assert.equal(row.cells[3].querySelector('.badge').classList.contains('done'), false);
  assert.equal(row.cells[3].querySelector('small').textContent, `Avläst status: ${status}`);
  assert.equal(body.querySelector('img'), null);
  assert.equal(window.injected, undefined);
  assert.equal(row.cells[1].textContent, '123,45 kr');
  assert.match(row.cells[2].textContent, /2031-04-17Förfallodag/);
  assert.match(row.cells[2].textContent, /Betalningsdag: 2031-04-16/);
  const second=body.querySelectorAll('tr')[1];
  assert.match(second.cells[2].textContent,/Betalningsdag: 2031-04-18/);
  assert.match(second.cells[2].textContent,/Förfallodag okänd/);
  assert.equal(document.getElementById('action-value').textContent, '1');
  const filter = document.getElementById('invoice-filter');
  filter.value = 'booked'; filter.dispatchEvent(new window.Event('change'));
  assert.equal(body.textContent, 'Inga fakturor i det här urvalet.');
});
