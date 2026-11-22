import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { JSDOM } from '../../extensions/edge/node_modules/jsdom/lib/api.js';

const [html, source] = await Promise.all([
  readFile(new URL('../../src/household_finance/static/index.html', import.meta.url), 'utf8'),
  readFile(new URL('../../src/household_finance/static/app.js', import.meta.url), 'utf8'),
]);

async function show(t, warnings, extra = {}) {
  const dom = new JSDOM(html, { url: 'https://finance.example.invalid/', runScripts: 'outside-only' });
  const { window } = dom, errors = [];
  window.addEventListener('error', event => { errors.push(event.error); event.preventDefault(); });
  t.after(() => { window.close(); assert.deepEqual(errors, []); });
  const overview = {
    view_mode: 'payments_only', synthetic_only: true, provisional: true,
    balance: { balance_type: null, amount_minor: null, observed_at: null },
    lowest_balance_minor: null, top_up: { amount_minor: null },
    payment_schedule: { daily: [], total_outgoing_minor: '34567', estimated_total_minor: '0', provisional: true },
    warnings, events: [], unknown_items: [], last_observations: [], invoices: [], ...extra,
  };
  window.fetch = async path => {
    let data;
    if (path === '/api/session') data = { csrf: 'invented-csrf', today: '2032-02-08', username: 'member-a' };
    else if (path === '/api/accounts') data = { accounts: [{ id: 'invented-plan', alias: 'Påhittad plan' }] };
    else if (path.startsWith('/api/overview?')) data = overview;
    else throw new Error('Unexpected API route in synthetic warning test');
    return { ok: true, json: async () => structuredClone(data) };
  };
  window.eval(source);
  for (let i = 0; i < 4; i += 1) await new Promise(resolve => setImmediate(resolve));
  return window.document;
}

test('ordinary missing status and not-yet-read views are concise information, not repeated conflicts', async t => {
  const statuses = Array.from({ length: 7 }, (_, index) => ({
    code: 'PAYMENT_STATUS_UNCONFIRMED', record_id: `invented-invoice-${index}`,
  }));
  const document = await show(t, [
    { code: 'BOOKED_BALANCE_MISSING' }, { code: 'MISSING_COLLECTION', view_type: 'balances' },
    { code: 'COLLECTION_COVERAGE_UNVERIFIED', view_type: 'invoices' },
    ...['payments', 'direct_debits', 'booked_transactions'].map(view_type => ({ code: 'MISSING_COLLECTION', view_type })),
    ...statuses, statuses[0],
  ], { last_observations: [{ view_type: 'invoices', source: 'seb', source_user_alias: 'Invented inbox',
    observed_at: '2032-02-08T08:00:00Z', coverage: 'partial', coverage_detail: 'unverified', rows_observed: 7 }] });
  const info = document.getElementById('coverage-warnings');
  assert.equal(info.children.length, 5);
  assert.match(info.textContent, /7 fakturor saknar betalningsstatus/);
  assert.match(info.textContent, /Betalningar: Inte inläst ännu/);
  assert.doesNotMatch(info.textContent, /unknown status|motstridig|hanterad|8 fakturor/);
  assert.equal(document.getElementById('attention-warning-group').hidden, true);
  assert.equal(document.getElementById('coverage-warning-group').hidden, false);
  assert.equal(document.getElementById('warnings-panel').classList.contains('has-attention'), false);
  assert.match(document.getElementById('observations').textContent, /7 rader avlästa/);
  assert.match(document.getElementById('observations').textContent, /Hela listans täckning är inte bekräftad/);
  assert.equal(document.getElementById('payment-total-value').textContent, '345,67 kr');
});

test('genuine conflicts and failed coverage stay visible and count distinct affected records', async t => {
  const document = await show(t, [
    { code: 'MATCH_REVIEW_REQUIRED', record_id: 'invented-a' },
    { code: 'MATCH_REVIEW_REQUIRED', record_id: 'invented-b' },
    { code: 'MATCH_REVIEW_REQUIRED', record_id: 'invented-a' },
    { code: 'INCOMPLETE_COLLECTION', view_type: 'invoices' },
    { code: 'INVOICE_NOT_PROVEN_PAID', record_id: 'invented-handled-a' },
    { code: 'INVOICE_NOT_PROVEN_PAID', record_id: 'invented-handled-b' },
  ]);
  assert.equal(document.getElementById('attention-warning-group').hidden, false);
  assert.equal(document.getElementById('coverage-warning-group').hidden, true);
  assert.equal(document.getElementById('warnings-panel').classList.contains('has-attention'), true);
  const list = document.getElementById('warnings');
  assert.equal(list.children.length, 3);
  assert.match(list.textContent, /Gäller 2 poster/);
  assert.match(list.textContent, /2 hanterade fakturor saknar bekräftad betalning/);
  assert.match(list.textContent, /Avläsningen omfattar bara en del av vyn/);
});

test('legacy unknown-status codes and unexpected codes never leak raw technical messages into the panel', async t => {
  const document = await show(t, [
    { code: 'UNKNOWN_STATUS', record_id: 'invented-a' },
    { code: 'UNRECOGNISED_<img src=x onerror=alert(1)>', record_id: 'invented-b' },
  ]);
  assert.match(document.getElementById('coverage-warnings').textContent, /Betalningsstatus saknas/);
  assert.equal(document.getElementById('warnings').textContent, 'En uppgift i underlaget behöver kontrolleras.');
  assert.equal(document.getElementById('warnings-panel').querySelector('img'), null);
});

test('signing out clears totals and warnings and a new login never flashes the previous overview', async t => {
  const document = await show(t, [{ code: 'UNKNOWN_STATUS', record_id: 'invented-a' }]);
  const window = document.defaultView;
  assert.equal(document.getElementById('results').hidden, false);
  let release;
  const accounts = new Promise(resolve => { release = resolve; });
  window.fetch = async path => {
    if (path === '/api/logout') return { ok: true, json: async () => ({ ok: true }) };
    if (path === '/api/login') return { ok: true, json: async () => ({ csrf: 'invented-second-csrf' }) };
    if (path === '/api/session') return { ok: true, json: async () => ({
      csrf: 'invented-second-csrf', username: 'member-b', today: '2032-02-08',
    }) };
    assert.equal(path, '/api/accounts');
    return accounts;
  };
  document.getElementById('logout').click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(document.getElementById('results').hidden, true);
  assert.equal(document.getElementById('payment-total-value').textContent, '—');
  assert.equal(document.getElementById('coverage-warnings').textContent, '');
  assert.equal(document.getElementById('account').options.length, 0);
  document.getElementById('login-user').value = 'member-b';
  document.getElementById('login-password').value = 'independently-invented-password';
  document.getElementById('login-form').dispatchEvent(new window.Event('submit', { cancelable: true, bubbles: true }));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(document.getElementById('dashboard').hidden, false);
  assert.equal(document.getElementById('results').hidden, true);
  document.getElementById('logout').click();
  await new Promise(resolve => setImmediate(resolve));
  release({ ok: true, json: async () => ({ accounts: [{ id: 'old-request', alias: 'Old request must not reappear' }] }) });
  for (let i = 0; i < 4; i += 1) await new Promise(resolve => setImmediate(resolve));
  assert.equal(document.getElementById('dashboard').hidden, true);
  assert.equal(document.getElementById('results').hidden, true);
  assert.equal(document.getElementById('account').options.length, 0);
});
