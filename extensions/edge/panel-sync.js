import { validateReadResult } from './capture.js';

const CONNECTION_KEY = 'panelConnection';
const UPLOAD_PATH = '/api/extension-sync/observations';
const MAX_UPLOAD_BYTES = 256 * 1024;
const MAX_REPLY_BYTES = 4096;
const TOKEN = /^hf_sync_[A-Za-z0-9_-]{43}$/u;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/u;
const DRAFT_STATES = new Set(['needs_review', 'committed', 'discarded', 'expired']);
const BANK_HOSTS = ['seb.se', 'sebgroup.com', 'nordea.se', 'nordea.com', 'nordea.fi', 'nordea.dk', 'nordea.no', 'bankid.com'];

function exactKeys(value, keys) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
}

// Only a user-entered HTTPS origin is accepted. No page data or server reply
// chooses an upload endpoint, path, query string, or review URL.
export function normalizePanelOrigin(value) {
  if (typeof value !== 'string') throw new Error('INVALID_PANEL_ORIGIN');
  const input = value.trim();
  if (input.length > 2048 || input.includes('@') || !/^https:\/\/[^/?#\\\s]+\/?$/u.test(input)
    || /[\u0000-\u0020\u007f]/u.test(input)) throw new Error('INVALID_PANEL_ORIGIN');
  let url;
  try { url = new URL(input); } catch { throw new Error('INVALID_PANEL_ORIGIN'); }
  const host = url.hostname.toLowerCase().replace(/\.$/u, '');
  if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash
    || url.pathname !== '/' || !host || host.includes('*')
    || BANK_HOSTS.some(bank => host === bank || host.endsWith(`.${bank}`))) {
    throw new Error('INVALID_PANEL_ORIGIN');
  }
  return url.origin;
}

// The optional browser permission is host-scoped for Edge compatibility.
// Every actual request is additionally pinned to the exact origin and port.
export function panelPermission(origin) {
  return `https://${new URL(normalizePanelOrigin(origin)).hostname}/*`;
}

function validConnection(value) {
  if (!exactKeys(value, ['origin', 'token']) || typeof value.token !== 'string' || !TOKEN.test(value.token)) return null;
  try {
    const origin = normalizePanelOrigin(value.origin);
    return origin === value.origin ? { origin, token: value.token } : null;
  } catch { return null; }
}

export function prepareUpload(observation, uploadId) {
  if (typeof uploadId !== 'string' || !UUID.test(uploadId)) throw new Error('INVALID_UPLOAD');
  let safe;
  try {
    if (validateReadResult({ ok: true, observation }).ok !== true) throw new Error();
    safe = JSON.parse(JSON.stringify(observation));
    if (validateReadResult({ ok: true, observation: safe }).ok !== true) throw new Error();
  } catch { throw new Error('INVALID_UPLOAD'); }
  const body = JSON.stringify({ upload_id: uploadId, observation: safe });
  if (new TextEncoder().encode(body).byteLength > MAX_UPLOAD_BYTES) throw new Error('UPLOAD_TOO_LARGE');
  return body;
}

async function readBoundedJson(response) {
  const type = response.headers?.get('content-type')?.split(';')[0].trim().toLowerCase();
  if (type !== 'application/json' || !response.body?.getReader) throw new Error('INVALID_REPLY');
  const length = response.headers.get('content-length');
  if (length !== null && (!/^\d+$/u.test(length) || Number(length) > MAX_REPLY_BYTES)) {
    throw new Error('INVALID_REPLY');
  }
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_REPLY_BYTES) throw new Error('INVALID_REPLY');
      chunks.push(value);
    }
  } finally {
    if (size > MAX_REPLY_BYTES) await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
  return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
}

async function readReply(response, expectedRows) {
  const value = await readBoundedJson(response);
  const hasSummary = value !== null && typeof value === 'object' && Object.hasOwn(value, 'summary');
  if (!exactKeys(value, ['draft_id', 'status', 'replayed', ...(hasSummary ? ['summary'] : [])])
    || typeof value.draft_id !== 'string' || !UUID.test(value.draft_id)
    || !DRAFT_STATES.has(value.status) || typeof value.replayed !== 'boolean') {
    throw new Error('INVALID_REPLY');
  }
  if (hasSummary) {
    const keys = ['new', 'updated', 'unchanged', 'needs_review'];
    if (!exactKeys(value.summary, keys)
      || !keys.every(key => Number.isSafeInteger(value.summary[key]) && value.summary[key] >= 0 && value.summary[key] <= 200)
      || keys.reduce((total, key) => total + value.summary[key], 0) !== expectedRows
      || (value.status === 'needs_review' && value.summary.needs_review === 0)
      || (value.status === 'committed' && value.summary.needs_review !== 0)) {
      throw new Error('INVALID_REPLY');
    }
  }
  return value;
}

export function createPanelSyncClient({ api = globalThis.chrome, fetchImpl = globalThis.fetch,
  timeoutMs = 15000 } = {}) {
  let connection = null;
  let granted = false;
  let initialized = false;
  let connectionGeneration = 0;
  let uploadGeneration = 0;
  let activeUpload = null;
  let storageQueue = Promise.resolve();
  const available = Boolean(api?.storage?.local?.setAccessLevel && api.storage.local.get
    && api.storage.local.set && api.storage.local.remove && api?.permissions?.request
    && api.permissions.contains && api.permissions.remove && typeof fetchImpl === 'function');

  const state = () => ({ origin: connection?.origin ?? null, configured: connection !== null,
    connected: connection !== null && granted });
  const enqueueStorage = action => {
    const operation = storageQueue.then(action);
    storageQueue = operation.catch(() => {});
    return operation;
  };
  async function removePermission(pattern) {
    try {
      await api.permissions.remove({ origins: [pattern] });
      return !(await api.permissions.contains({ origins: [pattern] }));
    } catch { return false; }
  }
  function cancel() {
    uploadGeneration += 1;
    activeUpload?.controller.abort();
    activeUpload = null;
  }
  const ready = (async () => {
    if (!available) return { ok: false, error: 'SYNC_UNAVAILABLE', ...state() };
    const generation = connectionGeneration;
    try {
      // Do this before reading or writing any credential. No unsafe fallback.
      await api.storage.local.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' });
      const saved = (await api.storage.local.get(CONNECTION_KEY))[CONNECTION_KEY];
      const candidate = saved === undefined ? null : validConnection(saved);
      if (saved !== undefined && !candidate) {
        await api.storage.local.remove(CONNECTION_KEY);
        initialized = true;
        return { ok: false, error: 'INVALID_SAVED_CONNECTION', ...state() };
      }
      const permission = candidate
        ? await api.permissions.contains({ origins: [panelPermission(candidate.origin)] }) : false;
      if (generation !== connectionGeneration) return { ok: false, error: 'CANCELLED', ...state() };
      connection = candidate;
      granted = permission;
      initialized = true;
      return { ok: true, ...state() };
    } catch { return { ok: false, error: 'STORAGE_FAILED', ...state() }; }
  })();

  async function pair(originInput, tokenInput) {
    if (!available || !initialized) return { ok: false, error: 'SYNC_UNAVAILABLE', ...state() };
    let origin;
    try { origin = normalizePanelOrigin(originInput); }
    catch { return { ok: false, error: 'INVALID_PANEL_ORIGIN', ...state() }; }
    const token = typeof tokenInput === 'string' ? tokenInput.trim() : '';
    const selectedToken = token || (connection?.origin === origin ? connection.token : '');
    if (!TOKEN.test(selectedToken)) return { ok: false, error: 'INVALID_IMPORT_TOKEN', ...state() };
    const previous = connection;
    const pattern = panelPermission(origin);
    const previousPattern = previous ? panelPermission(previous.origin) : null;
    const generation = ++connectionGeneration;
    cancel();
    let permission;
    try {
      // Intentionally the first asynchronous API call: keep the button gesture.
      permission = await api.permissions.request({ origins: [pattern] });
    } catch { return { ok: false, error: 'PERMISSION_DENIED', ...state() }; }
    if (generation !== connectionGeneration) {
      if (!connection || panelPermission(connection.origin) !== pattern) await removePermission(pattern);
      return { ok: false, error: 'CANCELLED', ...state() };
    }
    if (!permission) return { ok: false, error: 'PERMISSION_DENIED', ...state() };
    try {
      return await enqueueStorage(async () => {
        if (generation !== connectionGeneration) {
          if (!connection || panelPermission(connection.origin) !== pattern) await removePermission(pattern);
          return { ok: false, error: 'CANCELLED', ...state() };
        }
        await api.storage.local.set({ [CONNECTION_KEY]: { origin, token: selectedToken } });
        if (generation !== connectionGeneration) {
          if (!connection || panelPermission(connection.origin) !== pattern) await removePermission(pattern);
          return { ok: false, error: 'CANCELLED', ...state() };
        }
        connection = { origin, token: selectedToken };
        granted = true;
        const cleaned = !previousPattern || previousPattern === pattern || await removePermission(previousPattern);
        return { ok: true, ...state(), ...(cleaned ? {} : { warning: 'OLD_PERMISSION_REMAINS' }) };
      });
    } catch {
      if (pattern !== previousPattern) await removePermission(pattern);
      // The write result is uncertain. Prevent uploads until settings reload.
      connection = null;
      granted = false;
      return { ok: false, error: 'STORAGE_FAILED', ...state() };
    }
  }

  async function disconnect() {
    const previous = connection;
    ++connectionGeneration;
    cancel();
    connection = null;
    granted = false;
    if (!available) return { ok: false, error: 'SYNC_UNAVAILABLE', ...state() };
    let removed = false;
    try { await enqueueStorage(() => api.storage.local.remove(CONNECTION_KEY)); removed = true; }
    catch { /* Still remove host access when local credential removal fails. */ }
    const cleaned = !previous || await removePermission(panelPermission(previous.origin));
    if (!removed) return { ok: false, error: 'STORAGE_FAILED', ...state() };
    return { ok: true, ...state(), ...(cleaned ? {} : { warning: 'OLD_PERMISSION_REMAINS' }) };
  }

  async function submit(observation, uploadId) {
    if (!initialized || !connection) return { ok: false, error: 'NOT_CONNECTED' };
    if (activeUpload) return { ok: false, error: 'UPLOAD_BUSY' };
    let body;
    try { body = prepareUpload(observation, uploadId); }
    catch (error) { return { ok: false, error: error.message === 'UPLOAD_TOO_LARGE' ? 'UPLOAD_TOO_LARGE' : 'INVALID_UPLOAD' }; }
    const selected = { ...connection };
    const connectionVersion = connectionGeneration;
    const version = ++uploadGeneration;
    const controller = new AbortController();
    const upload = { controller, version };
    activeUpload = upload;
    let timer;
    let timedOut = false;
    try {
      const permission = await api.permissions.contains({ origins: [panelPermission(selected.origin)] });
      if (version !== uploadGeneration || connectionVersion !== connectionGeneration) return { ok: false, error: 'CANCELLED' };
      if (!permission) { granted = false; return { ok: false, error: 'PERMISSION_DENIED' }; }
      const endpoint = `${normalizePanelOrigin(selected.origin)}${UPLOAD_PATH}`;
      timer = setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs);
      const response = await fetchImpl(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${selected.token}` },
        body,
        credentials: 'omit',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
        cache: 'no-store',
        signal: controller.signal,
      });
      if (version !== uploadGeneration || connectionVersion !== connectionGeneration) return { ok: false, error: 'CANCELLED' };
      if (response.redirected || (response.url && response.url !== endpoint)) return { ok: false, error: 'INVALID_REPLY' };
      if (![200, 201].includes(response.status)) {
        if (response.status === 400) {
          let mismatch = false;
          try {
            const value = await readBoundedJson(response);
            mismatch = exactKeys(value, ['error']) && value.error === 'SYNC_VIEW_MISMATCH';
          } catch { /* Arbitrary errors and bodies never become UI text. */ }
          if (version !== uploadGeneration || connectionVersion !== connectionGeneration) return { ok: false, error: 'CANCELLED' };
          if (timedOut) return { ok: false, error: 'UPLOAD_TIMEOUT' };
          if (mismatch) return { ok: false, error: 'SYNC_VIEW_MISMATCH' };
        }
        const error = ({ 401: 'IMPORT_KEY_REJECTED', 403: 'IMPORT_KEY_REJECTED', 409: 'UPLOAD_CONFLICT',
          413: 'UPLOAD_TOO_LARGE', 400: 'UPLOAD_REJECTED', 422: 'UPLOAD_REJECTED', 429: 'TRY_LATER' })[response.status];
        return { ok: false, error: error ?? 'SERVER_FAILED' };
      }
      let reply;
      try { reply = await readReply(response, observation.records.length); }
      catch { return { ok: false, error: timedOut ? 'UPLOAD_TIMEOUT' : 'INVALID_REPLY' }; }
      if (version !== uploadGeneration || connectionVersion !== connectionGeneration) return { ok: false, error: 'CANCELLED' };
      return { ok: true, draftId: reply.draft_id, status: reply.status, replayed: reply.replayed,
        ...(reply.summary ? { summary: reply.summary } : {}),
        reviewUrl: reply.status === 'needs_review'
          ? `${selected.origin}/#extension-draft=${reply.draft_id}` : `${selected.origin}/` };
    } catch {
      if (version !== uploadGeneration || connectionVersion !== connectionGeneration) return { ok: false, error: 'CANCELLED' };
      return { ok: false, error: timedOut ? 'UPLOAD_TIMEOUT' : 'NETWORK_FAILED' };
    } finally {
      clearTimeout(timer);
      controller.abort();
      if (activeUpload === upload) activeUpload = null;
    }
  }

  return { ready, state, pair, disconnect, submit, cancel };
}
