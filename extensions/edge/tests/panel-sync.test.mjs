import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { JSDOM } from 'jsdom';
import { createPanelSyncClient, normalizePanelOrigin, panelPermission, prepareUpload } from '../panel-sync.js';
import { createPopup } from '../popup.js';

// Every identifier and value in this file is independently invented test data.
const ORIGIN = 'https://panel.example.test:8443';
const TOKEN = `hf_sync_${'A'.repeat(43)}`;
const UPLOAD_ID = '11111111-1111-4111-8111-111111111111';
const NEXT_UPLOAD_ID = '22222222-2222-4222-8222-222222222222';
const DRAFT_ID = '33333333-3333-4333-8333-333333333333';
const markup = readFileSync(new URL('../popup.html', import.meta.url), 'utf8');

function observation() {
  return {
    schema_version: 'sundby-seb-read-v1', source: 'seb', parser_version: 'seb-dom-probe-v1',
    observed_at: '2031-03-08T10:30:00.000Z', view_type: 'unclassified',
    coverage: { state: 'partial', rows_observed: 1, displayed_total: null, pagination_state: 'unknown' },
    records: [{ row_index: 1, counterparty: 'Påhittad Leverantör AB', amount_minor: '9223372036854775807',
      currency: null, displayed_date: '2031-03-19', date_kind: 'unknown', status_original: null,
      payment_state: 'unknown', source_record_id: null }],
    warnings: ['PARTIAL_DOM_VIEW'],
    diagnostics: { layout: 'table', recognized_rows: 1, rejected_rows: 0, has_iframes: false, truncated: false },
  };
}

function observationRows(count) {
  const value = observation();
  value.records = Array.from({ length: count }, (_, index) => ({ ...value.records[0], row_index: index + 1,
    counterparty: `Påhittad Leverantör ${index + 1}` }));
  value.coverage.rows_observed = value.diagnostics.recognized_rows = count;
  return value;
}

function upcomingObservation() {
  const value = observation();
  Object.assign(value, { schema_version: 'sundby-seb-read-v3', parser_version: 'seb-dom-probe-v3',
    view_type: 'payments', evidence_scope: 'seb_upcoming_domestic' });
  Object.assign(value.records[0], { date_kind: 'bank_payment_date', payment_state: 'scheduled', reference: null });
  return value;
}

function reply(overrides = {}, options = {}) {
  return new Response(JSON.stringify({ draft_id: DRAFT_ID, status: 'needs_review', replayed: false, ...overrides }),
    { status: 201, headers: { 'Content-Type': 'application/json' }, ...options });
}

function browser({ paired = false, grant = true, saved } = {}) {
  const values = saved ?? (paired ? { panelConnection: { origin: ORIGIN, token: TOKEN } } : {});
  const grants = new Set(paired ? [panelPermission(ORIGIN)] : []);
  const calls = [];
  const api = {
    storage: { local: {
      async setAccessLevel(value) { calls.push(['access', value]); },
      async get(key) { calls.push(['get', key]); return structuredClone(values); },
      async set(value) { calls.push(['set', structuredClone(value)]); Object.assign(values, structuredClone(value)); },
      async remove(key) { calls.push(['remove-storage', key]); delete values[key]; },
    } },
    permissions: {
      async request(value) {
        calls.push(['request', value]);
        if (grant) value.origins.forEach(origin => grants.add(origin));
        return grant;
      },
      async contains(value) { calls.push(['contains', value]); return value.origins.every(origin => grants.has(origin)); },
      async remove(value) { calls.push(['remove-permission', value]); value.origins.forEach(origin => grants.delete(origin)); return true; },
    },
  };
  return { api, values, grants, calls };
}

async function pairedClient(fetchImpl = async () => reply(), options = {}) {
  const mock = browser({ paired: true });
  const client = createPanelSyncClient({ api: mock.api, fetchImpl, ...options });
  assert.equal((await client.ready).connected, true);
  return { client, ...mock };
}

function popup(t, client, capture = async () => ({ ok: true, observation: observation() })) {
  const dom = new JSDOM(markup, { url: 'https://synthetic-popup.invalid/' });
  let nextId = 0;
  const instance = createPopup({ document: dom.window.document, syncClient: client, capture,
    randomUUID: () => [UPLOAD_ID, NEXT_UPLOAD_ID][nextId++] });
  t.after(() => { instance.destroy(); dom.window.close(); });
  return { instance, document: dom.window.document };
}

test('panel address is an explicit HTTPS origin and never a bank endpoint or arbitrary URL', () => {
  assert.equal(normalizePanelOrigin('  https://Panel.Example.Test:8443/  '), ORIGIN);
  assert.equal(normalizePanelOrigin('https://panel.example.test:443'), 'https://panel.example.test');
  assert.equal(normalizePanelOrigin('https://127.0.0.1:8443'), 'https://127.0.0.1:8443');
  assert.equal(panelPermission(ORIGIN), 'https://panel.example.test/*');
  for (const value of [undefined, {}, '', 'http://panel.example.test', '//panel.example.test',
    'https://panel.example.test/panel', 'https://panel.example.test/./', 'https://panel.example.test?',
    'https://panel.example.test/#', 'https://panel.example.test/?token=synthetic',
    'https://user:synthetic@panel.example.test', 'https://@panel.example.test',
    'https://panel.example.test\\other', 'https://panel.\nexample.test', 'https://*.example.test',
    'https://apps.seb.se', 'https://SEB.SE.', 'https://private.nordea.se', 'https://inbox.kivra.com', 'https://accounts.kivra.com', 'https://kivra.se', 'https://bankid.com']) {
    assert.throws(() => normalizePanelOrigin(value), /INVALID_PANEL_ORIGIN/);
  }
});

test('only a strict unchanged observation and UUID fit the upload envelope and byte limit', () => {
  const value = observation();
  assert.deepEqual(JSON.parse(prepareUpload(value, UPLOAD_ID)), { upload_id: UPLOAD_ID, observation: value });
  assert.equal(JSON.parse(prepareUpload(value, UPLOAD_ID)).observation.records[0].amount_minor, '9223372036854775807');
  for (const mutate of [v => { v.bank_url = 'https://apps.seb.se/?synthetic-secret'; },
    v => { v.records[0].bank_token = 'synthetic-private'; }, v => { v.coverage.state = 'complete'; },
    v => { v.records[0].payment_state = 'scheduled'; }, v => { v.records = []; }]) {
    const invalid = observation(); mutate(invalid);
    assert.throws(() => prepareUpload(invalid, UPLOAD_ID), /INVALID_UPLOAD/);
  }
  assert.throws(() => prepareUpload(value, 'https://elsewhere.example.test'), /INVALID_UPLOAD/);
  const large = observation();
  large.records = Array.from({ length: 200 }, (_, index) => ({ ...large.records[0], row_index: index + 1,
    counterparty: '界'.repeat(200), status_original: '界'.repeat(300) }));
  large.coverage.rows_observed = large.diagnostics.recognized_rows = 200;
  assert.throws(() => prepareUpload(large, UPLOAD_ID), /UPLOAD_TOO_LARGE/);
});

test('v3 upload keeps only payment provenance and approved positive outflow fields', () => {
  const value = upcomingObservation();
  assert.deepEqual(JSON.parse(prepareUpload(value, UPLOAD_ID)), { upload_id: UPLOAD_ID, observation: value });
  for (const mutate of [v => { v.account_number = 'synthetic-private'; },
    v => { v.records[0].balance_minor = '50000'; }, v => { v.records[0].direction = 'out'; },
    v => { v.records[0].amount_minor = '-15'; }, v => { v.records[0].amount_minor = '0'; }]) {
    const invalid = upcomingObservation(); mutate(invalid);
    assert.throws(() => prepareUpload(invalid, UPLOAD_ID), /INVALID_UPLOAD/);
  }
});

test('connection load restricts storage access before reading and never exposes the saved token', async () => {
  let fetches = 0;
  const { client, calls } = await pairedClient(async () => { ++fetches; return reply(); });
  assert.deepEqual(calls.slice(0, 2), [['access', { accessLevel: 'TRUSTED_CONTEXTS' }], ['get', ['panelConnection', 'panelConnectionNordea', 'panelConnectionKivra']]]);
  assert.deepEqual(client.state(), { source: 'seb', origin: ORIGIN, configured: true, connected: true });
  assert.doesNotMatch(JSON.stringify(await client.ready), new RegExp(TOKEN));
  assert.equal(calls.filter(([name]) => name === 'request').length, 0);
  assert.equal(fetches, 0);
});

test('a restored connection sends invoices and upcoming payments with the same saved key', async () => {
  const mock = browser({ paired: true }), sent = [];
  const fetchImpl = async (url, options) => { sent.push({ url, options }); return reply(); };
  const first = createPanelSyncClient({ api: mock.api, fetchImpl });
  await first.ready;
  const invoice = observation();
  Object.assign(invoice, { schema_version: 'sundby-seb-read-v2', parser_version: 'seb-dom-probe-v2' });
  invoice.records[0].reference = null;
  assert.equal((await first.submit(invoice, UPLOAD_ID)).ok, true);
  // A new popup/client loads the same browser-local configuration; no pairing
  // operation or bank observation is restored from persistent storage.
  const reopened = createPanelSyncClient({ api: mock.api, fetchImpl });
  await reopened.ready;
  assert.equal((await reopened.submit(upcomingObservation(), NEXT_UPLOAD_ID)).ok, true);
  assert.equal(sent.length, 2);
  for (const { url, options } of sent) {
    assert.equal(url, `${ORIGIN}/api/extension-sync/observations`);
    assert.equal(options.headers.Authorization, `Bearer ${TOKEN}`);
    assert.equal(options.credentials, 'omit');
  }
  assert.deepEqual(sent.map(item => JSON.parse(item.options.body).observation.schema_version),
    ['sundby-seb-read-v2', 'sundby-seb-read-v3']);
  assert.deepEqual(mock.values, { panelConnection: { origin: ORIGIN, token: TOKEN } });
  assert.equal(mock.calls.filter(([name]) => name === 'set' || name === 'request').length, 0);
});

test('unsupported or unsafe credential storage fails closed without reading it', async () => {
  const mock = browser({ paired: true });
  delete mock.api.storage.local.setAccessLevel;
  const client = createPanelSyncClient({ api: mock.api, fetchImpl: async () => { throw new Error('must not fetch'); } });
  assert.equal((await client.ready).error, 'SYNC_UNAVAILABLE');
  assert.deepEqual(mock.calls, []);
  const invalid = browser({ saved: { panelConnection: { origin: ORIGIN, token: TOKEN, observation: observation() } } });
  const discarded = createPanelSyncClient({ api: invalid.api });
  assert.equal((await discarded.ready).error, 'INVALID_SAVED_CONNECTION');
  assert.deepEqual(invalid.values, {});
});

test('pairing requests only the entered host immediately from the gesture, then saves only origin and import token', async () => {
  const mock = browser();
  let fetches = 0;
  const client = createPanelSyncClient({ api: mock.api, fetchImpl: async () => { ++fetches; return reply(); } });
  await client.ready;
  const start = mock.calls.length;
  const pending = client.pair(ORIGIN, TOKEN);
  assert.deepEqual(mock.calls[start], ['request', { origins: ['https://panel.example.test/*'] }]);
  assert.equal((await pending).connected, true);
  assert.deepEqual(mock.values, { panelConnection: { origin: ORIGIN, token: TOKEN } });
  assert.equal(fetches, 0);
  assert.equal((await client.pair(ORIGIN, '')).ok, true, 'blank token may retain the same-origin credential');
  const requests = mock.calls.filter(([name]) => name === 'request').length;
  assert.equal((await client.pair('https://different.example.test', '')).error, 'INVALID_IMPORT_TOKEN');
  assert.equal((await client.pair(ORIGIN, 'synthetic-bank-session')).error, 'INVALID_IMPORT_TOKEN');
  assert.equal((await client.pair('http://panel.example.test', TOKEN)).error, 'INVALID_PANEL_ORIGIN');
  assert.equal(mock.calls.filter(([name]) => name === 'request').length, requests);
});

test('denied permission stores nothing; successful host replacement removes the previous host access', async () => {
  const denied = browser({ grant: false });
  const client = createPanelSyncClient({ api: denied.api });
  await client.ready;
  assert.equal((await client.pair(ORIGIN, TOKEN)).error, 'PERMISSION_DENIED');
  assert.deepEqual(denied.values, {});
  const { client: connected, grants, values } = await pairedClient();
  assert.equal((await connected.pair('https://new-panel.example.test', TOKEN)).ok, true);
  assert.deepEqual([...grants], ['https://new-panel.example.test/*']);
  assert.equal(values.panelConnection.origin, 'https://new-panel.example.test');
  assert.equal((await connected.pair('https://new-panel.example.test:9443', TOKEN)).ok, true);
  assert.deepEqual([...grants], ['https://new-panel.example.test/*'], 'changing only the port must not revoke the new host grant');
});

test('forgetting removes local credential and permission with no network or false server-revocation claim', async () => {
  let fetches = 0;
  const { client, values, grants } = await pairedClient(async () => { ++fetches; return reply(); });
  assert.equal((await client.disconnect()).ok, true);
  assert.deepEqual(values, {});
  assert.deepEqual([...grants], []);
  assert.equal((await client.submit(observation(), UPLOAD_ID)).error, 'NOT_CONNECTED');
  assert.equal(fetches, 0);
});

test('cleanup errors are surfaced and host access is removed even if credential deletion fails', async () => {
  const { client, api, grants } = await pairedClient();
  api.storage.local.remove = async () => { throw new Error('synthetic-private'); };
  const result = await client.disconnect();
  assert.equal(result.error, 'STORAGE_FAILED');
  assert.deepEqual([...grants], []);
  assert.equal(client.state().connected, false);
  const other = await pairedClient();
  other.api.permissions.remove = async () => { throw new Error('synthetic-private'); };
  const warning = await other.client.disconnect();
  assert.equal(warning.ok, true);
  assert.equal(warning.warning, 'OLD_PERMISSION_REMAINS');
  assert.deepEqual(other.values, {});
});

test('send pins origin, port and path, omits browser credentials, rejects redirects, and carries only approved data', async () => {
  const requests = [];
  const { client, values } = await pairedClient(async (url, options) => { requests.push({ url, options }); return reply(); });
  const result = await client.submit(observation(), UPLOAD_ID);
  assert.deepEqual(result, { ok: true, draftId: DRAFT_ID, status: 'needs_review', replayed: false,
    reviewUrl: `${ORIGIN}/#extension-draft=${DRAFT_ID}` });
  assert.equal(requests.length, 1);
  const { url, options } = requests[0];
  assert.equal(url, `${ORIGIN}/api/extension-sync/observations`);
  assert.equal(options.method, 'POST');
  assert.deepEqual(options.headers, { 'Content-Type': 'application/json', Authorization: `Bearer ${TOKEN}` });
  assert.equal(options.credentials, 'omit');
  assert.equal(options.redirect, 'error');
  assert.equal(options.referrerPolicy, 'no-referrer');
  assert.equal(options.cache, 'no-store');
  assert.deepEqual(JSON.parse(options.body), { upload_id: UPLOAD_ID, observation: observation() });
  assert.doesNotMatch(options.body + result.reviewUrl, /hf_sync_|apps\.seb\.se|Cookie|Authorization/);
  assert.deepEqual(values, { panelConnection: { origin: ORIGIN, token: TOKEN } });
});

test('manual retry reuses the exact upload body and no automatic retry occurs', async () => {
  const requests = [];
  const { client } = await pairedClient(async (_url, options) => {
    requests.push(options.body);
    if (requests.length === 1) throw new Error('synthetic-private-network-error');
    return reply({ replayed: true }, { status: 200, headers: { 'Content-Type': 'application/json' } });
  });
  assert.deepEqual(await client.submit(observation(), UPLOAD_ID), { ok: false, error: 'NETWORK_FAILED' });
  assert.equal(requests.length, 1);
  assert.equal((await client.submit(observation(), UPLOAD_ID)).replayed, true);
  assert.equal(requests.length, 2);
  assert.equal(requests[0], requests[1]);
});

test('automatic import receipts retain bounded counts and complete transfers open the panel', async () => {
  const summary = { new: 1, updated: 1, unchanged: 1, needs_review: 0 };
  const { client } = await pairedClient(async () => reply({ status: 'committed', summary }));
  const result = await client.submit(observationRows(3), UPLOAD_ID);
  assert.equal(result.ok, true);
  assert.deepEqual(result.summary, summary);
  assert.equal(result.reviewUrl, `${ORIGIN}/`);
  assert.equal(result.status, 'committed');
  assert.doesNotMatch(JSON.stringify(result), new RegExp(TOKEN));
});

test('partial import receipts retain a locally constructed link to unresolved rows', async () => {
  const summary = { new: 1, updated: 0, unchanged: 1, needs_review: 1 };
  const { client } = await pairedClient(async () => reply({ summary }));
  const result = await client.submit(observationRows(3), UPLOAD_ID);
  assert.equal(result.ok, true);
  assert.deepEqual(result.summary, summary);
  assert.equal(result.reviewUrl, `${ORIGIN}/#extension-draft=${DRAFT_ID}`);
});

test('automatic summaries cannot misstate the submitted row count, status or receipt structure', async () => {
  const good = { new: 1, updated: 0, unchanged: 0, needs_review: 0 };
  for (const summary of [null, [], {}, { ...good, new: -1 }, { ...good, new: 1.5 },
    { ...good, new: '1' }, { ...good, new: 2 }, { ...good, new: 201 },
    { ...good, url: 'https://other.example.test' }, { ...good, needs_review: true }]) {
    const { client } = await pairedClient(async () => reply({ status: 'committed', summary }));
    assert.deepEqual(await client.submit(observation(), UPLOAD_ID), { ok: false, error: 'INVALID_REPLY' });
  }
  for (const [status, summary] of [['needs_review', good],
    ['committed', { new: 0, updated: 0, unchanged: 0, needs_review: 1 }]]) {
    const { client } = await pairedClient(async () => reply({ status, summary }));
    assert.deepEqual(await client.submit(observation(), UPLOAD_ID), { ok: false, error: 'INVALID_REPLY' });
  }
});

test('popup shows automatic saves and repeats without asking to review every row', async t => {
  const summaries = [
    { new: 1, updated: 0, unchanged: 0, needs_review: 0 },
    { new: 0, updated: 0, unchanged: 1, needs_review: 0 },
  ];
  let received = 0;
  const { client } = await pairedClient(async () => reply({ status: 'committed', summary: summaries[received++] }));
  const { instance, document } = popup(t, client);
  await instance.sync.ready; await instance.read(); await instance.sync.send();
  assert.match(document.getElementById('send-status').textContent, /1 ny post/);
  assert.doesNotMatch(document.getElementById('send-status').textContent, /granska/i);
  assert.equal(document.getElementById('review-link').textContent, 'Öppna panelen');
  assert.equal(document.getElementById('review-link').href, `${ORIGIN}/`);
  await instance.read(); await instance.sync.send();
  assert.match(document.getElementById('send-status').textContent, /1 rad fanns redan/);
  assert.match(document.getElementById('send-status').textContent, /Inga nya poster skapades/);
});

test('popup separates automatically handled rows from remaining review and reuses transfer receipt', async t => {
  const summary = { new: 1, updated: 1, unchanged: 1, needs_review: 1 };
  const { client } = await pairedClient(async () => reply({ summary, replayed: true }));
  const { instance, document } = popup(t, client, async () => ({ ok: true, observation: observationRows(4) }));
  await instance.sync.ready; await instance.read(); await instance.sync.send();
  const text = document.getElementById('send-status').textContent;
  assert.match(text, /Samma överföring har redan tagits emot/);
  assert.match(text, /1 ny post, 1 uppdaterad post, 1 redan känd/);
  assert.match(text, /1 osäker rad behöver granskas/);
  assert.equal(document.getElementById('review-link').textContent, 'Granska osäkra rader');
  assert.equal(document.getElementById('review-link').href, `${ORIGIN}/#extension-draft=${DRAFT_ID}`);
});

test('completed replay does not label manually skipped rows as known matches', async t => {
  const { client } = await pairedClient(async () => reply({ status: 'committed', replayed: true,
    summary: { new: 0, updated: 0, unchanged: 1, needs_review: 0 } }));
  const { instance, document } = popup(t, client);
  await instance.sync.ready; await instance.read(); await instance.sync.send();
  assert.match(document.getElementById('send-status').textContent, /redan färdigbehandlad/);
  assert.match(document.getElementById('send-status').textContent, /Inga nya poster skapades av återförsöket/);
  assert.doesNotMatch(document.getElementById('send-status').textContent, /fanns redan|redan känd/);
  assert.equal(document.getElementById('review-link').textContent, 'Öppna panelen');
});

test('closed partial transfers keep imported records and only end the remaining review', async t => {
  for (const status of ['discarded', 'expired']) {
    const { client } = await pairedClient(async () => reply({ status, replayed: true,
      summary: { new: 1, updated: 0, unchanged: 0, needs_review: 1 } }));
    const { instance, document } = popup(t, client, async () => ({ ok: true, observation: observationRows(2) }));
    await instance.sync.ready; await instance.read(); await instance.sync.send();
    const text = document.getElementById('send-status').textContent;
    assert.match(text, /återstående|Återstående/);
    assert.match(text, /Redan importerade poster finns kvar i panelen/);
    assert.equal(document.getElementById('review-link').textContent, 'Öppna panelen');
    assert.equal(document.getElementById('review-link').href, `${ORIGIN}/`);
  }
});

test('revoked host permission and malformed observations cause no fetch', async () => {
  let fetches = 0;
  const { client, grants } = await pairedClient(async () => { ++fetches; return reply(); });
  const invalid = observation(); invalid.raw_html = 'synthetic-private';
  assert.equal((await client.submit(invalid, UPLOAD_ID)).error, 'INVALID_UPLOAD');
  grants.clear();
  assert.equal((await client.submit(observation(), UPLOAD_ID)).error, 'PERMISSION_DENIED');
  assert.equal(fetches, 0);
});

test('authentication and server errors return fixed codes without consuming arbitrary response text', async () => {
  for (const [status, error] of [[401, 'IMPORT_KEY_REJECTED'], [403, 'IMPORT_KEY_REJECTED'],
    [409, 'UPLOAD_CONFLICT'], [413, 'UPLOAD_TOO_LARGE'], [400, 'UPLOAD_REJECTED'],
    [422, 'UPLOAD_REJECTED'], [429, 'TRY_LATER'], [500, 'SERVER_FAILED'], [302, 'SERVER_FAILED']]) {
    const { client } = await pairedClient(async () => ({ status, url: '', redirected: false,
      get body() { throw new Error('must not read private error body'); } }));
    assert.deepEqual(await client.submit(observation(), UPLOAD_ID), { ok: false, error });
  }
});

test('only an exact bounded view-mismatch error receives the specific local explanation', async () => {
  const { client } = await pairedClient(async () => new Response(JSON.stringify({ error: 'SYNC_VIEW_MISMATCH' }),
    { status: 400, headers: { 'content-type': 'application/json' } }));
  assert.deepEqual(await client.submit(upcomingObservation(), UPLOAD_ID), { ok: false, error: 'SYNC_VIEW_MISMATCH' });
  for (const body of [{ error: 'SYNTHETIC_PRIVATE_ERROR' }, { error: 'SYNC_VIEW_MISMATCH', detail: 'synthetic-private' },
    { error: 'SYNC_VIEW_MISMATCH', url: 'https://elsewhere.example.test' }, 'synthetic-private']) {
    const { client } = await pairedClient(async () => new Response(JSON.stringify(body),
      { status: 400, headers: { 'content-type': 'application/json' } }));
    assert.deepEqual(await client.submit(upcomingObservation(), UPLOAD_ID), { ok: false, error: 'UPLOAD_REJECTED' });
  }
  const oversized = await pairedClient(async () => new Response(JSON.stringify({ error: 'SYNC_VIEW_MISMATCH' }),
    { status: 400, headers: { 'content-type': 'application/json', 'content-length': '4097' } }));
  assert.deepEqual(await oversized.client.submit(upcomingObservation(), UPLOAD_ID), { ok: false, error: 'UPLOAD_REJECTED' });
});

test('a payment-key mismatch leaves the readable rows and single saved connection intact', async t => {
  let sends = 0;
  const { client, values } = await pairedClient(async () => {
    sends += 1;
    return new Response(JSON.stringify({ error: 'SYNC_VIEW_MISMATCH' }),
      { status: 400, headers: { 'content-type': 'application/json' } });
  });
  const { instance, document } = popup(t, client, async () => ({ ok: true, observation: upcomingObservation() }));
  await instance.sync.ready; await instance.read(); await instance.sync.send();
  const text = document.getElementById('send-status').textContent;
  assert.match(text, /gemensam nyckel för fakturor och betalningar/);
  assert.match(text, /Ersätt den.*under Kopplingar i panelen/);
  assert.equal(document.getElementById('records-body').querySelectorAll('tr').length, 1);
  assert.match(document.getElementById('records-body').textContent, /Inlagd för betalning/);
  assert.equal(document.getElementById('results').hidden, false);
  assert.equal(document.getElementById('review-link').hidden, true);
  assert.equal(document.getElementById('send-button').disabled, false);
  assert.deepEqual(values, { panelConnection: { origin: ORIGIN, token: TOKEN } });
  assert.equal(sends, 1);
});

test('receipts must be bounded exact JSON with UUID and fixed state; external URLs are never trusted', async () => {
  const responses = [
    () => reply({ review_url: 'https://elsewhere.example.test' }),
    () => reply({ draft_id: '../synthetic-private' }),
    () => reply({ status: 'paid' }),
    () => reply({ replayed: 'true' }),
    () => new Response('<p>synthetic-private</p>', { status: 201, headers: { 'Content-Type': 'text/html' } }),
    () => new Response('x'.repeat(4097), { status: 201, headers: { 'Content-Type': 'application/json' } }),
    () => reply({}, { status: 201, headers: { 'Content-Type': 'application/json', 'Content-Length': '4097' } }),
    () => { const response = reply(); Object.defineProperty(response, 'redirected', { value: true }); return response; },
    () => { const response = reply(); Object.defineProperty(response, 'url', { value: 'https://elsewhere.example.test/' }); return response; },
    () => { const response = reply(); Object.defineProperty(response, 'url', { value: 'https://panel.example.test:9443/api/extension-sync/observations' }); return response; },
  ];
  for (const makeResponse of responses) {
    const { client } = await pairedClient(async () => makeResponse());
    assert.deepEqual(await client.submit(observation(), UPLOAD_ID), { ok: false, error: 'INVALID_REPLY' });
  }
  for (const status of ['needs_review', 'committed', 'discarded', 'expired']) {
    const { client } = await pairedClient(async () => reply({ status }));
    assert.equal((await client.submit(observation(), UPLOAD_ID)).status, status);
  }
});

test('timeout and cancellation abort transfer, suppress late replies, and prevent concurrent sends', async () => {
  const timeout = await pairedClient(async (_url, { signal }) => new Promise((_resolve, reject) => {
    signal.addEventListener('abort', () => reject(new Error('synthetic-private')), { once: true });
  }), { timeoutMs: 5 });
  assert.deepEqual(await timeout.client.submit(observation(), UPLOAD_ID), { ok: false, error: 'UPLOAD_TIMEOUT' });
  let resolveFetch;
  let capturedSignal;
  const pending = await pairedClient(async (_url, { signal }) => {
    capturedSignal = signal;
    return new Promise(resolve => { resolveFetch = resolve; });
  });
  const result = pending.client.submit(observation(), UPLOAD_ID);
  await Promise.resolve();
  assert.equal((await pending.client.submit(observation(), UPLOAD_ID)).error, 'UPLOAD_BUSY');
  pending.client.cancel();
  assert.equal(capturedSignal.aborted, true);
  resolveFetch(reply());
  assert.deepEqual(await result, { ok: false, error: 'CANCELLED' });
});

test('a late permission approval after disconnect cannot restore connection or leave its new grant', async () => {
  const mock = browser();
  const client = createPanelSyncClient({ api: mock.api });
  await client.ready;
  let allow;
  mock.api.permissions.request = async ({ origins }) => {
    await new Promise(resolve => { allow = resolve; });
    origins.forEach(origin => mock.grants.add(origin));
    return true;
  };
  const pairing = client.pair(ORIGIN, TOKEN);
  await client.disconnect();
  allow();
  assert.equal((await pairing).error, 'CANCELLED');
  assert.deepEqual(mock.values, {});
  assert.deepEqual([...mock.grants], []);
});

test('disconnect queues deletion after an already pending storage write and cleans both grants', async () => {
  const { client, api, grants, values } = await pairedClient();
  let releaseWrite;
  const originalSet = api.storage.local.set;
  let firstWrite = true;
  api.storage.local.set = async value => {
    if (firstWrite) { firstWrite = false; await new Promise(resolve => { releaseWrite = resolve; }); }
    await originalSet(value);
  };
  const pairing = client.pair('https://new-panel.example.test', TOKEN);
  await Promise.resolve(); await Promise.resolve();
  const disconnecting = client.disconnect();
  releaseWrite();
  assert.equal((await pairing).error, 'CANCELLED');
  assert.equal((await disconnecting).ok, true);
  assert.deepEqual(values, {});
  assert.deepEqual([...grants], []);
});

test('popup opens and reads locally; only the explicit send transmits and receipt link contains no credential', async t => {
  const requests = [];
  const { client, values } = await pairedClient(async (_url, options) => { requests.push(options.body); return reply(); });
  const { instance, document } = popup(t, client);
  await instance.sync.ready;
  assert.equal(document.getElementById('import-token').value, '');
  assert.equal(requests.length, 0);
  await instance.read();
  assert.equal(requests.length, 0);
  assert.equal(document.getElementById('send-button').disabled, false);
  assert.equal(document.getElementById('connection-destination').textContent, `SEB → ${ORIGIN}`);
  await instance.sync.send();
  assert.equal(requests.length, 1);
  assert.equal(JSON.parse(requests[0]).upload_id, UPLOAD_ID);
  assert.equal(document.getElementById('send-button').disabled, true);
  assert.match(document.getElementById('send-status').textContent, /Mottaget i panelen/);
  assert.match(document.getElementById('send-status').textContent, /granska/);
  const link = document.getElementById('review-link');
  assert.equal(link.href, `${ORIGIN}/#extension-draft=${DRAFT_ID}`);
  assert.equal(link.getAttribute('rel'), 'noopener noreferrer');
  assert.equal(link.hidden, false);
  assert.doesNotMatch(document.body.innerHTML, new RegExp(TOKEN));
  assert.deepEqual(values, { panelConnection: { origin: ORIGIN, token: TOKEN } });
});

test('popup retry keeps one ID and a new read gets a fresh ID', async t => {
  const requests = [];
  const { client } = await pairedClient(async (_url, options) => {
    requests.push(JSON.parse(options.body));
    if (requests.length < 2) throw new Error('synthetic-private');
    return reply({ replayed: requests.length === 2 });
  });
  const { instance, document } = popup(t, client);
  await instance.sync.ready;
  await instance.read();
  await instance.sync.send();
  assert.match(document.getElementById('send-status').textContent, /samma läsresultat/);
  assert.doesNotMatch(document.body.textContent, /synthetic-private/);
  await instance.sync.send();
  assert.equal(requests[0].upload_id, requests[1].upload_id);
  await instance.read();
  assert.equal(document.getElementById('review-link').hidden, true);
  await instance.sync.send();
  assert.equal(requests[2].upload_id, NEXT_UPLOAD_ID);
});

test('clear, new read, disconnect and destroy suppress a late upload receipt and abort the request', async t => {
  for (const action of ['clear', 'read', 'forget', 'destroy']) {
    await t.test(action, async t => {
      let resolveFetch;
      let signal;
      const { client } = await pairedClient(async (_url, options) => {
        signal = options.signal;
        return new Promise(resolve => { resolveFetch = resolve; });
      });
      const { instance, document } = popup(t, client);
      await instance.sync.ready;
      await instance.read();
      const pending = instance.sync.send();
      await Promise.resolve();
      if (action === 'forget') await instance.sync.forget();
      else await instance[action]();
      assert.equal(signal.aborted, true);
      resolveFetch(reply());
      await pending;
      assert.equal(document.getElementById('review-link').hidden, true);
      assert.equal(document.getElementById('review-link').hasAttribute('href'), false);
      assert.doesNotMatch(document.getElementById('send-status').textContent, /Mottaget/);
      if (action !== 'read') assert.equal(document.getElementById('send-button').disabled, true);
    });
  }
});

test('a new popup restores only the connection and never restores bank rows or starts network', async t => {
  let fetches = 0;
  const mock = browser({ paired: true });
  const client = createPanelSyncClient({ api: mock.api, fetchImpl: async () => { ++fetches; return reply(); } });
  const first = popup(t, client);
  await first.instance.sync.ready;
  await first.instance.read();
  first.instance.destroy();
  const restored = createPanelSyncClient({ api: mock.api, fetchImpl: async () => { ++fetches; return reply(); } });
  const second = popup(t, restored);
  await second.instance.sync.ready;
  assert.equal(second.document.getElementById('send-section').hidden, true);
  assert.equal(second.document.getElementById('records-body').textContent, '');
  assert.equal(second.document.getElementById('panel-origin').value, ORIGIN);
  assert.equal(second.document.getElementById('import-token').value, '');
  assert.equal(fetches, 0);
  assert.deepEqual(mock.values, { panelConnection: { origin: ORIGIN, token: TOKEN } });
});

function providerObservation(source, view = 'invoices') {
  const value = observation();
  Object.assign(value, { schema_version: 'sundby-provider-read-v1', parser_version: 'provider-dom-probe-v1',
    source, view_type: view, evidence_scope: `${source}_${view}` });
  Object.assign(value.records[0], { amount_minor: '24789', reference: null,
    date_kind: view === 'payments' ? 'bank_payment_date' : 'invoice_due_date',
    status_original: view === 'payments' ? 'Signerad' : null,
    payment_state: view === 'payments' ? 'scheduled' : 'unknown' });
  return value;
}

test('source slots preserve the original SEB key and independently restore each provider', async () => {
  const mock = browser({ paired: true }), requests = [];
  const other = `hf_sync_${'B'.repeat(43)}`, third = `hf_sync_${'C'.repeat(43)}`;
  const fetchImpl = async (_url, options) => { requests.push(options); return reply(); };
  const client = createPanelSyncClient({ api: mock.api, fetchImpl }); await client.ready;
  assert.equal((await client.chooseSource('nordea')).configured, false);
  assert.equal((await client.pair(ORIGIN, '')).error, 'INVALID_IMPORT_TOKEN', 'SEB token cannot fill an empty Nordea key');
  assert.equal((await client.pair(ORIGIN, other)).ok, true);
  assert.equal((await client.submit(providerObservation('nordea'), UPLOAD_ID)).ok, true);
  await client.chooseSource('kivra'); await client.pair(ORIGIN, third);
  assert.equal((await client.submit(providerObservation('kivra'), NEXT_UPLOAD_ID)).ok, true);
  assert.deepEqual(mock.values, { panelConnection: { origin: ORIGIN, token: TOKEN },
    panelConnectionNordea: { origin: ORIGIN, token: other }, panelConnectionKivra: { origin: ORIGIN, token: third } });
  const reopened = createPanelSyncClient({ api: mock.api, fetchImpl }); await reopened.ready;
  assert.equal(reopened.state().source, 'seb');
  assert.equal((await reopened.submit(observation(), UPLOAD_ID)).ok, true);
  await reopened.chooseSource('nordea');
  assert.equal((await reopened.submit(providerObservation('nordea', 'payments'), NEXT_UPLOAD_ID)).ok, true);
  assert.deepEqual(requests.map(value => value.headers.Authorization), [other, third, TOKEN, other].map(token => `Bearer ${token}`));
  assert.doesNotMatch(JSON.stringify(reopened.state()), /hf_sync_/);
});

test('wrong-source upload never transmits even with a saved connection', async () => {
  let calls = 0;
  const { client } = await pairedClient(async () => { calls += 1; return reply(); });
  assert.deepEqual(await client.submit(providerObservation('kivra'), UPLOAD_ID), { ok: false, error: 'SOURCE_MISMATCH' });
  await client.chooseSource('nordea');
  assert.deepEqual(await client.submit(observation(), UPLOAD_ID), { ok: false, error: 'SOURCE_MISMATCH' });
  assert.equal((await client.chooseSource('unlisted')).error, 'INVALID_SOURCE');
  assert.equal(client.state().source, 'nordea');
  assert.equal(calls, 0);
});

test('forgetting one source retains a panel permission still used by another source', async () => {
  const { client, values, grants } = await pairedClient();
  await client.chooseSource('nordea'); await client.pair(ORIGIN, `hf_sync_${'B'.repeat(43)}`);
  assert.equal((await client.disconnect()).ok, true);
  assert.deepEqual(values, { panelConnection: { origin: ORIGIN, token: TOKEN } });
  assert.deepEqual([...grants], [panelPermission(ORIGIN)]);
  assert.equal((await client.chooseSource('seb')).connected, true);
  assert.equal((await client.disconnect()).ok, true);
  assert.deepEqual([...grants], []);
});

test('changing one source host does not revoke a permission another source needs', async () => {
  const { client, grants } = await pairedClient();
  await client.chooseSource('nordea'); await client.pair(ORIGIN, `hf_sync_${'B'.repeat(43)}`);
  await client.pair('https://nordea-panel.example.test', `hf_sync_${'C'.repeat(43)}`);
  assert.deepEqual([...grants].sort(), [panelPermission(ORIGIN), 'https://nordea-panel.example.test/*'].sort());
  assert.equal((await client.chooseSource('seb')).connected, true);
});

test('a source switch cancels a pending send and suppresses its late receipt', async () => {
  let resolveFetch, signal;
  const { client } = await pairedClient(async (_url, options) => {
    signal = options.signal;
    return new Promise(resolve => { resolveFetch = resolve; });
  });
  const sending = client.submit(observation(), UPLOAD_ID); await Promise.resolve();
  await client.chooseSource('kivra');
  assert.equal(signal.aborted, true);
  resolveFetch(reply());
  assert.deepEqual(await sending, { ok: false, error: 'CANCELLED' });
  assert.equal(client.state().source, 'kivra');
});

test('a source switch during a save restores the original slot without altering other credentials', async () => {
  const { client, api, values, grants } = await pairedClient();
  let release;
  let writes = 0;
  const originalSet = api.storage.local.set;
  api.storage.local.set = async value => {
    if (++writes === 1) await new Promise(resolve => { release = resolve; });
    await originalSet(value);
  };
  const saving = client.pair('https://replacement.example.test', `hf_sync_${'B'.repeat(43)}`);
  await Promise.resolve(); await Promise.resolve();
  await client.chooseSource('kivra');
  release();
  assert.equal((await saving).error, 'CANCELLED');
  assert.deepEqual(values, { panelConnection: { origin: ORIGIN, token: TOKEN } });
  assert.equal(client.state().source, 'kivra');
  assert.equal(client.state().configured, false);
  assert.deepEqual([...grants], [panelPermission(ORIGIN)]);
  assert.equal((await client.chooseSource('seb')).connected, true);
});

test('a malformed provider slot is removed without discarding the valid legacy SEB connection', async () => {
  const mock = browser({ paired: true });
  mock.values.panelConnectionKivra = { origin: ORIGIN, token: TOKEN, observation: { private: true } };
  const client = createPanelSyncClient({ api: mock.api });
  const result = await client.ready;
  assert.equal(result.error, 'INVALID_SAVED_CONNECTION');
  assert.equal(result.connected, true);
  assert.deepEqual(mock.values, { panelConnection: { origin: ORIGIN, token: TOKEN } });
});

test('capturing a provider automatically selects its saved key; a manual source change clears the reading', async t => {
  const mock = browser({ paired: true }), sent = [];
  const other = `hf_sync_${'B'.repeat(43)}`;
  mock.values.panelConnectionNordea = { origin: ORIGIN, token: other };
  const client = createPanelSyncClient({ api: mock.api, fetchImpl: async (_url, options) => { sent.push(options); return reply(); } });
  const { instance, document } = popup(t, client, async () => ({ ok: true, observation: providerObservation('nordea') }));
  await instance.sync.ready; await instance.read();
  assert.equal(document.getElementById('connection-source').value, 'nordea');
  assert.equal(document.getElementById('send-button').disabled, false);
  assert.match(document.getElementById('read-context').textContent, /^Nordea/);
  await instance.sync.send();
  assert.equal(sent[0].headers.Authorization, `Bearer ${other}`);
  await instance.sync.chooseSource('seb');
  assert.equal(document.getElementById('records-body').textContent, '');
  assert.equal(document.getElementById('results').hidden, true);
  assert.equal(document.getElementById('review-link').hidden, true);
  assert.equal(document.getElementById('send-button').disabled, true);
  assert.equal(client.state().source, 'seb');
});
