import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { JSDOM } from '../../extensions/edge/node_modules/jsdom/lib/api.js';

const [html, source] = await Promise.all([
  readFile(new URL('../../src/household_finance/static/index.html', import.meta.url), 'utf8'),
  readFile(new URL('../../src/household_finance/static/extension-sync.js', import.meta.url), 'utf8'),
]);
const ORIGIN = 'https://finance.example.invalid';
const BASE = '/api/extension-sync';
const PLAN_A = '10000000-0000-4000-8000-000000000001';
const PLAN_B = '10000000-0000-4000-8000-000000000002';
const DRAFT_A = '20000000-0000-4000-8000-000000000001';
const DRAFT_B = '20000000-0000-4000-8000-000000000002';
const CANDIDATE = 'invented-existing-record';
const TOKEN = `hf_sync_${'a'.repeat(43)}`;
const MARKER = '<img src="https://never.example.invalid/private" onerror="window.injected=true">';
const clone = value => structuredClone(value);
const path = id => `${BASE}/drafts/${id}`;

function draft(id = DRAFT_A, accountId = PLAN_A) {
  const captured = new Date(Date.now() - 1000).toISOString();
  return {
    id, bank: 'seb', account_id: accountId, source_user_alias: accountId === PLAN_A ? 'Invented inbox A' : 'Invented inbox B',
    source_account_alias: null, view_type: 'invoices', captured_at: captured, observed_at: captured,
    received_at: captured, expires_at: new Date(Date.now() + 86400000).toISOString(), status: 'needs_review',
    rows_observed: 2, preview_id: null,
    observation: { records: [
      { row_index: 1, counterparty: MARKER, amount_minor: '123450', currency: null,
        displayed_date: '2030-11-28', date_kind: 'unknown', status_original: 'Signerad (påhittad etikett)',
        payment_state: 'unknown', source_record_id: null },
      { row_index: 2, counterparty: 'Påhittade Provfjärden AB', amount_minor: '1001', currency: 'EUR',
        displayed_date: '2030-11-29', date_kind: 'invoice_due_date', status_original: null,
        payment_state: 'unknown', source_record_id: null },
    ] },
  };
}

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

async function settle() {
  for (let pass = 0; pass < 4; pass += 1) await new Promise(resolve => setImmediate(resolve));
}

async function harness(t, { loggedIn = true, hash = '', overrides = new Map() } = {}) {
  // Neither jsdom resources nor a real fetch implementation is enabled. The
  // only inputs are independently invented observations and explicit API mocks.
  const dom = new JSDOM(html, { url: `${ORIGIN}/${hash}`, runScripts: 'outside-only' });
  const window = dom.window, document = window.document;
  const errors = [], calls = [], drafts = [draft(), draft(DRAFT_B, PLAN_B)], capabilities = [];
  let previews = 0, refreshes = 0, issued = 0;
  window.addEventListener('error', event => { errors.push(event.error); event.preventDefault(); });
  const $ = id => document.getElementById(id);
  for (const [id, label] of [[PLAN_A, 'Invented plan A'], [PLAN_B, 'Invented plan B']]) {
    const option = document.createElement('option'); option.value = id; option.textContent = label; $('account').append(option);
  }
  $('account').value = PLAN_A;
  $('username').textContent = loggedIn ? 'member-a' : '';
  Object.assign(window, {
    $, csrf: loggedIn ? 'invented-session-csrf' : '', labels: {},
    viewNames: { invoices: 'E-fakturor', payments: 'Betalningsuppdrag' }, instant: value => value,
    cell: (row, text) => { const cell = document.createElement('td'); cell.textContent = text; row.append(cell); },
    warningsInto: (node, warnings) => {
      node.replaceChildren(); for (const text of warnings || []) { const li = document.createElement('li'); li.textContent = text; node.append(li); }
    },
  });
  window.refresh = async () => {
    refreshes += 1;
    document.dispatchEvent(new window.CustomEvent('finance:account', { detail: { id: $('account').value } }));
  };
  window.api = async (url, options = {}) => {
    const call = { url, method: options.method || 'GET', body: options.body ? JSON.parse(options.body) : null };
    calls.push(call);
    const override = overrides.get(`${call.method} ${url}`);
    if (override) return override(call);
    if (url === `${BASE}/capabilities` && call.method === 'GET') return { capabilities: clone(capabilities) };
    if (url === `${BASE}/capabilities` && call.method === 'POST') {
      issued += 1;
      const capability = { id: `30000000-0000-4000-8000-${String(issued).padStart(12, '0')}`,
        ...clone(call.body), created_at: new Date().toISOString(),
        expires_at: new Date(Date.now() + 86400000).toISOString(), revoked_at: null };
      capabilities.push(capability);
      return { capability: clone(capability), token: TOKEN };
    }
    if (url.startsWith(`${BASE}/capabilities/`) && call.method === 'DELETE') {
      capabilities.find(value => url.endsWith(value.id)).revoked_at = new Date().toISOString();
      return { ok: true };
    }
    if (url.startsWith(`${BASE}/drafts?`) && call.method === 'GET') {
      const accountId = new URL(url, ORIGIN).searchParams.get('account_id');
      return { drafts: clone(drafts.filter(value => value.account_id === accountId && value.status === 'needs_review')) };
    }
    const selected = drafts.find(value => url.startsWith(path(value.id)));
    if (selected && url === path(selected.id) && call.method === 'GET') return { draft: clone(selected) };
    if (selected && url.startsWith(path(selected.id) + '/candidates?')) return { records: [{
      id: CANDIDATE, record_type: 'invoice', counterparty: MARKER, amount_minor: '123450', currency: 'SEK',
      invoice_due_date: '2030-11-28', payment_state: 'unknown', source_record_id: 'invented-stable-local-id',
    }] };
    if (selected && url === path(selected.id) + '/preview' && call.method === 'POST') {
      previews += 1;
      return { preview_id: `40000000-0000-4000-8000-${String(previews).padStart(12, '0')}`,
        counts: { records: call.body.records.length, new: 1, updated: 1, older: 0 },
        warnings: ['PARTIAL_EXTENSION_OBSERVATION'],
        records: call.body.records.map(value => ({ ...clone(value.record), import_action: value.decision === 'new' ? 'new' : 'updated' })) };
    }
    if (selected && url === path(selected.id) + '/commit' && call.method === 'POST') {
      selected.status = 'committed'; return { receipt_id: 'invented-receipt', replayed: false };
    }
    if (selected && url === path(selected.id) && call.method === 'DELETE') {
      selected.status = 'discarded'; return { ok: true };
    }
    throw new Error(`Unexpected synthetic API call: ${call.method} ${url}`);
  };
  window.eval(source);
  await settle();
  t.after(() => { window.close(); assert.deepEqual(errors, []); });
  const change = (input, value, name = 'change') => {
    const node = typeof input === 'string' ? $(input) : input;
    if (node.type === 'checkbox') node.checked = Boolean(value); else node.value = value;
    node.dispatchEvent(new window.Event(name, { bubbles: true }));
  };
  const submit = id => $(id).dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }));
  const button = (container, text) => [...$(container).querySelectorAll('button')].find(node => node.textContent === text);
  const rows = () => [...$('sync-records').querySelectorAll('[data-client-id]')];
  const field = (index, name) => rows()[index].querySelector(`[data-field="${name}"]`);
  return { window, document, $, calls, drafts, capabilities, overrides, change, submit, button, rows, field,
    refreshes: () => refreshes,
    async open() { button('sync-drafts', 'Granska').click(); await settle(); },
    async prepare() {
      await this.open(); change('sync-bulk-currency', 'SEK'); $('sync-apply-currency').click();
      for (const row of rows()) change(row.querySelector('[data-field="identity"]'), 'new');
      change('sync-review-confirmed', true);
    },
    async issue() { change('sync-view', 'invoices'); submit('sync-key-form'); await settle(); },
    async changeAccount(id) {
      $('account').value = id;
      document.dispatchEvent(new window.CustomEvent('finance:account', { detail: { id } }));
      await settle();
    },
    signOut() { document.dispatchEvent(new window.Event('finance:signed-out')); window.csrf = ''; },
  };
}

test('observations render as text and require explicit identity and missing currency', async t => {
  const h = await harness(t); await h.open();
  assert.equal(h.$('sync-review').hidden, false);
  assert.equal(h.rows().length, 2);
  assert.equal(h.$('sync-records').querySelector('img'), null);
  assert.equal(h.window.injected, undefined);
  assert.ok(h.$('sync-records').textContent.includes(MARKER));
  for (let index = 0; index < 2; index += 1) {
    assert.equal(h.field(index, 'identity').value, '');
    assert.equal(h.field(index, 'payment_state').value, 'unknown');
  }
  assert.equal(h.field(0, 'currency').value, '');
  assert.equal(h.field(1, 'currency').value, 'EUR');
  assert.equal(h.field(0, 'invoice_due_date').value, '');
  assert.equal(h.field(0, 'bank_payment_date').value, '');
  assert.equal(h.field(1, 'invoice_due_date').value, '2030-11-29');
  h.change('sync-review-confirmed', true); h.submit('sync-review-form'); await settle();
  assert.equal(h.calls.some(call => call.url.endsWith('/preview')), false);
  for (const row of h.rows()) h.change(row.querySelector('[data-field="identity"]'), 'new');
  h.change('sync-review-confirmed', true); h.submit('sync-review-form'); await settle();
  assert.equal(h.calls.some(call => call.url.endsWith('/preview')), false);
  h.change('sync-bulk-currency', 'SEK'); h.$('sync-apply-currency').click();
  assert.equal(h.field(0, 'currency').value, 'SEK');
  assert.equal(h.field(1, 'currency').value, 'EUR');
  assert.equal(h.$('sync-review-confirmed').checked, false);
  assert.equal(h.calls.some(call => call.method === 'POST'), false);
});

test('explicit review uses exact decimal strings, then commits only the displayed preview', async t => {
  const h = await harness(t); await h.prepare();
  h.change(h.field(0, 'identity'), `existing:${CANDIDATE}`);
  h.change(h.field(0, 'amount_minor'), '90 071 992 547 409,93', 'input');
  h.change('sync-review-confirmed', true); h.submit('sync-review-form'); await settle();
  const preview = h.calls.find(call => call.url === path(DRAFT_A) + '/preview');
  assert.ok(preview);
  assert.equal(preview.body.records[0].record.amount_minor, '9007199254740993');
  assert.equal(preview.body.records[0].decision, 'existing');
  assert.equal(preview.body.records[0].existing_record_id, CANDIDATE);
  assert.equal(preview.body.records[1].decision, 'new');
  assert.equal(preview.body.records[1].existing_record_id, null);
  assert.equal(preview.body.records[0].record.payment_state, 'unknown');
  assert.equal(preview.body.observed_at, h.drafts[0].captured_at);
  assert.equal(preview.body.confirm_account_mapping, true);
  assert.equal(h.$('sync-preview').hidden, false);
  assert.equal(h.$('sync-preview-rows').querySelector('img'), null);
  assert.equal(h.calls.some(call => call.url.endsWith('/commit')), false);
  h.$('sync-commit').click(); await settle();
  const commit = h.calls.find(call => call.url.endsWith('/commit'));
  assert.equal(commit.url, path(DRAFT_A) + '/commit');
  assert.deepEqual(commit.body, { preview_id: '40000000-0000-4000-8000-000000000001' });
  assert.equal(h.calls.some(call => call.url === '/api/import/commit'), false);
  assert.equal(h.$('sync-review').hidden, true);
  assert.ok(h.refreshes() > 0);
});

test('editing a reviewed amount clears its preview and disables commit of old content', async t => {
  const h = await harness(t); await h.prepare();
  h.submit('sync-review-form'); await settle();
  assert.equal(h.$('sync-preview').hidden, false);
  h.change(h.field(0, 'amount_minor'), '42,01', 'input');
  assert.equal(h.$('sync-preview').hidden, true);
  assert.equal(h.$('sync-review-confirmed').checked, false);
  h.$('sync-commit').click(); await settle();
  assert.equal(h.calls.some(call => call.url.endsWith('/commit')), false);
});

test('a delayed preview cannot replace changes made while the request was pending', async t => {
  const waiting = deferred();
  const h = await harness(t, { overrides: new Map([[`POST ${path(DRAFT_A)}/preview`, () => waiting.promise]]) });
  await h.prepare(); h.submit('sync-review-form'); await settle();
  h.change(h.field(0, 'amount_minor'), '42,02', 'input');
  waiting.resolve({ preview_id: '40000000-0000-4000-8000-000000000009',
    counts: { records: 2, new: 2, updated: 0, older: 0 }, warnings: [], records: [] });
  await settle();
  assert.equal(h.$('sync-preview').hidden, true);
  assert.equal(h.field(0, 'amount_minor').value, '42,02');
  assert.equal(h.$('sync-review-fields').disabled, false);
  h.$('sync-commit').click(); await settle();
  assert.equal(h.calls.some(call => call.url.endsWith('/commit')), false);
});

test('the one-time key is erased on hide, revocation, account change and logout', async t => {
  const h = await harness(t); await h.issue();
  assert.equal(h.$('sync-key-value').value, TOKEN);
  assert.equal(h.$('sync-panel-address').value, ORIGIN);
  h.$('sync-hide-key').click();
  assert.equal(h.$('sync-key-value').value, '');
  assert.equal(h.$('sync-new-key').hidden, true);
  await h.issue();
  const newest = h.capabilities.at(-1).id;
  const revokeButtons = [...h.$('sync-capabilities').querySelectorAll('button')];
  revokeButtons.at(-1).click(); await settle();
  assert.ok(h.calls.some(call => call.method === 'DELETE' && call.url.endsWith(newest)));
  assert.equal(h.$('sync-key-value').value, '');
  await h.issue(); await h.changeAccount(PLAN_B);
  assert.equal(h.$('sync-key-value').value, '');
  assert.equal(h.$('sync-panel-address').value, '');
  await h.issue(); h.signOut(); await settle();
  assert.equal(h.$('sync-key-value').value, '');
  assert.equal(h.$('sync-owner').value, '');
  assert.equal(h.$('sync-key-fields').disabled, true);
  assert.equal(h.$('sync-capabilities').children.length, 0);
});

test('a key creation response arriving after logout cannot expose its secret', async t => {
  const waiting = deferred();
  const h = await harness(t, { overrides: new Map([[`POST ${BASE}/capabilities`, () => waiting.promise]]) });
  await h.issue(); h.signOut();
  waiting.resolve({ capability: { id: '30000000-0000-4000-8000-000000000009' }, token: TOKEN });
  await settle();
  assert.equal(h.$('sync-key-value').value, '');
  assert.equal(h.$('sync-new-key').hidden, true);
  assert.equal(h.$('sync-message').textContent.includes(TOKEN), false);
  assert.equal(h.$('sync-key-fields').disabled, true);
});

test('late queue and draft responses cannot repopulate a different selected account', async t => {
  const h = await harness(t), queue = deferred(), detail = deferred();
  h.overrides.set(`GET ${BASE}/drafts?account_id=${PLAN_A}`, () => queue.promise);
  h.overrides.set(`GET ${path(DRAFT_A)}`, () => detail.promise);
  h.$('sync-reload').click(); h.button('sync-drafts', 'Granska').click(); await settle();
  await h.changeAccount(PLAN_B);
  queue.resolve({ drafts: [clone(h.drafts[0])] }); detail.resolve({ draft: clone(h.drafts[0]) });
  await settle();
  assert.equal(h.$('sync-review').hidden, true);
  assert.equal(h.$('sync-records').children.length, 0);
  assert.equal(h.$('sync-drafts').textContent.includes('Invented inbox A'), false);
  assert.equal(h.$('sync-drafts').textContent.includes('Invented inbox B'), true);
});

test('a late candidate response after logout never enables an unreviewed import', async t => {
  const waiting = deferred();
  const h = await harness(t, { overrides: new Map([[`GET ${path(DRAFT_A)}/candidates?record_type=invoice`, () => waiting.promise]]) });
  h.button('sync-drafts', 'Granska').click(); await settle();
  assert.equal(h.$('sync-review').hidden, true);
  h.signOut(); waiting.resolve({ records: [{ id: CANDIDATE, counterparty: MARKER }] });
  await settle();
  assert.equal(h.$('sync-review').hidden, true);
  assert.equal(h.$('sync-records').children.length, 0);
  assert.equal(h.calls.some(call => call.url.endsWith('/preview') || call.url.endsWith('/commit')), false);
});

test('a draft link waits for login and selects its own plan before showing review', async t => {
  const h = await harness(t, { loggedIn: false, hash: `#extension-draft=${DRAFT_B}` });
  assert.equal(h.window.location.hash, '');
  assert.equal(h.calls.length, 0);
  h.window.csrf = 'invented-new-session';
  h.document.dispatchEvent(new h.window.CustomEvent('finance:signed-in', { detail: { username: 'member-a' } }));
  await settle();
  assert.equal(h.$('account').value, PLAN_B);
  assert.equal(h.$('sync-review').hidden, false);
  assert.ok(h.$('sync-context').textContent.includes('Invented plan B'));
  assert.equal(h.field(0, 'identity').value, '');
  assert.equal(h.calls.some(call => call.method !== 'GET'), false);
});

test('partial auto-import reviews only unresolved rows with their original index and plan currency', async t => {
  const h = await harness(t);
  const selected = h.drafts[0];
  selected.summary = { new: 3, updated: 1, unchanged: 2, needs_review: 1 };
  selected.rows_observed = 7;
  selected.currency = 'SEK';
  selected.review_reasons = { '7': 'CHANGED_FIELDS' };
  selected.observation.records = [{ ...selected.observation.records[0], row_index: 7,
    reference: '00003107', payment_state: 'scheduled', status_original: 'Signerad' }];
  h.$('sync-reload').click(); await settle(); await h.open();
  assert.match(h.$('sync-drafts').textContent, /1 rad behöver granskas/);
  assert.match(h.$('sync-import-summary').textContent, /3 nya, 1 uppdaterad och 2 redan kända/);
  assert.equal(h.rows().length, 1);
  assert.equal(h.rows()[0].dataset.clientId, 'dom-row-7');
  assert.equal(h.field(0, 'currency').value, 'SEK');
  assert.equal(h.field(0, 'payment_state').value, 'scheduled');
  assert.equal(h.field(0, 'reference').value, '00003107');
  assert.equal(h.field(0, 'identity').value, '');
  assert.match(h.$('sync-records').textContent, /belopp eller datum har ändrats/);
  assert.match(h.$('sync-records').textContent, /Räkningsplanens valuta SEK används/);
  h.change(h.field(0, 'identity'), `existing:${CANDIDATE}`);
  h.change('sync-review-confirmed', true); h.submit('sync-review-form'); await settle();
  const preview = h.calls.find(call => call.url.endsWith('/preview'));
  assert.equal(preview.body.records.length, 1);
  assert.equal(preview.body.records[0].client_id, 'dom-row-7');
  assert.equal(preview.body.records[0].record.currency, 'SEK');
  assert.equal(preview.body.records[0].record.payment_state, 'scheduled');
  assert.equal(preview.body.records[0].record.reference, '00003107');
});

test('discarding unresolved rows never says already imported records were removed', async t => {
  const h = await harness(t);
  h.drafts[0].summary = { new: 1, updated: 0, unchanged: 0, needs_review: 1 };
  h.$('sync-reload').click(); await settle();
  h.button('sync-drafts', 'Ta bort återstående rader').click(); await settle();
  assert.ok(h.calls.some(call => call.method === 'DELETE' && call.url === path(DRAFT_A)));
  assert.match(h.$('sync-message').textContent, /Poster som redan importerats finns kvar/);
  assert.doesNotMatch(h.$('sync-message').textContent, /Inga rader importerades/);
});

test('empty review queue reports that automatic imports are already in the overview', async t => {
  const h = await harness(t);
  h.drafts[0].status = 'committed';
  h.$('sync-reload').click(); await settle();
  assert.match(h.$('sync-drafts').textContent, /Inga rader behöver granskas/);
  assert.match(h.$('sync-drafts').textContent, /Automatiskt importerade poster visas i översikten/);
  assert.equal(h.$('sync-drafts').querySelectorAll('button').length, 0);
});
