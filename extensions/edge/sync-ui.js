import { validateReadResult } from './capture.js';
import { createPanelSyncClient } from './panel-sync.js';

const MESSAGES = Object.freeze({
  INVALID_SOURCE: 'Välj SEB, Nordea eller Kivra.',
  SOURCE_MISMATCH: 'Läsresultatet hör till en annan källa än den valda kopplingen. Läs sidan igen för att välja rätt sparad koppling.',
  SYNC_SOURCE_MISMATCH: 'Panelens nyckel gäller en annan källa. Hämta rätt nyckel under Kopplingar och spara den för den valda källan här.',
  SYNC_UNAVAILABLE: 'Panelsynk kan inte aktiveras i den här webbläsaren. Du kan fortfarande läsa listan lokalt.',
  INVALID_PANEL_ORIGIN: 'Ange panelens HTTPS-adress, utan sökväg, frågetecken eller inloggningsuppgifter. Bankens adress kan inte användas.',
  INVALID_IMPORT_TOKEN: 'Klistra in en importnyckel som skapats i panelen. Den börjar med hf_sync_.',
  INVALID_SAVED_CONNECTION: 'Den sparade kopplingen kunde inte verifieras och har tagits bort. Koppla panelen igen.',
  STORAGE_FAILED: 'Kopplingen kunde inte hanteras säkert i webbläsarens lagring. Öppna tillägget igen och kontrollera kopplingen.',
  PERMISSION_DENIED: 'Tillägget saknar tillåtelse till panelens adress. Spara kopplingen och godkänn behörigheten för panelens webbplats.',
  NOT_CONNECTED: 'Spara panelens adress och importnyckel under Koppla panelen först.',
  INVALID_UPLOAD: 'Läsresultatet kunde inte verifieras för överföring. Läs listan på nytt.',
  UPLOAD_TOO_LARGE: 'Läsresultatet är för stort för överföring. Inga fler rader kan skickas i detta underlag.',
  IMPORT_KEY_REJECTED: 'Panelen godkände inte importnyckeln. Kontrollera giltigheten under Kopplingar i panelen. Där kan du hämta din nyckel igen eller ersätta en utgången nyckel.',
  UPLOAD_CONFLICT: 'Panelen har ett annat underlag med samma överförings-ID. Läs listan på nytt innan du skickar igen.',
  UPLOAD_REJECTED: 'Panelen avvisade läsresultatet. Kontrollera att panelen stöder den här tilläggsversionen.',
  SYNC_VIEW_MISMATCH: 'Den sparade nyckeln gäller bara en bankvy. Ersätt den med en gemensam nyckel för fakturor och betalningar under Kopplingar i panelen. Spara den här och skicka igen.',
  TRY_LATER: 'Panelen tar inte emot fler underlag just nu. Vänta en stund och försök igen med samma läsresultat.',
  NETWORK_FAILED: 'Panelen kunde inte nås säkert. Underlaget kan ha tagits emot utan kvitto. Försök igen med samma läsresultat.',
  UPLOAD_TIMEOUT: 'Panelens kvitto dröjde för länge. Underlaget kan ha tagits emot. Försök igen med samma läsresultat.',
  INVALID_REPLY: 'Panelens kvitto kunde inte verifieras. Underlaget kan ha tagits emot. Försök igen med samma läsresultat.',
  SERVER_FAILED: 'Panelen kunde inte lämna ett giltigt kvitto. Underlaget kan ha tagits emot. Försök igen med samma läsresultat.',
});

export function createSyncUi({ document, client = createPanelSyncClient(), onSourceChange = () => {},
  randomUUID = () => globalThis.crypto.randomUUID() }) {
  const ids = ['connection-details', 'panel-origin', 'import-token', 'save-connection',
    'forget-connection', 'connection-status', 'connection-destination', 'token-hint',
    'send-section', 'send-button', 'send-status', 'review-link', 'connection-source'];
  const ui = Object.fromEntries(ids.map(id => [id, document.getElementById(id)]));
  if (Object.values(ui).some(node => !node)) throw new Error('SYNC_MARKUP_MISSING');
  let current = { source: 'seb', origin: null, configured: false, connected: false };
  let observation = null;
  let uploadId = null;
  let receipt = null;
  let configurationBusy = true;
  let sending = false;
  let destroyed = false;
  let captureGeneration = 0;
  let configurationGeneration = 0;

  function status(id, message, isError = false) {
    ui[id].textContent = message;
    ui[id].classList.toggle('is-error', isError);
  }
  const errorMessage = result => Object.hasOwn(MESSAGES, result?.error)
    ? MESSAGES[result.error] : MESSAGES.SERVER_FAILED;
  const sourceName = value => ({ seb: 'SEB', nordea: 'Nordea', kivra: 'Kivra' })[value] ?? 'Källan';
  const applyState = result => {
    current = { source: result.source ?? 'seb', origin: result.origin, configured: result.configured, connected: result.connected };
    ui['connection-source'].value = current.source;
    ui['panel-origin'].value = current.origin ?? '';
    ui['import-token'].value = '';
  };
  function updateButtons() {
    ui['panel-origin'].disabled = configurationBusy;
    ui['import-token'].disabled = configurationBusy;
    ui['save-connection'].disabled = configurationBusy;
    ui['forget-connection'].disabled = configurationBusy || !current.configured;
    ui['send-button'].disabled = configurationBusy || sending || !observation || observation.source !== current.source || !current.connected || receipt !== null;
    ui['send-button'].classList.toggle('is-loading', sending);
    ui['send-button'].setAttribute('aria-busy', String(sending));
    ui['send-button'].textContent = sending ? 'Skickar till panelen…' : 'Skicka till panelen';
    ui['connection-destination'].textContent = current.origin
      ? `${sourceName(current.source)} → ${current.origin}` : `Ingen koppling för ${sourceName(current.source)} är sparad ännu.`;
    ui['token-hint'].textContent = current.configured
      ? 'En importnyckel finns sparad. Lämna fältet tomt för att behålla den till samma adress.'
      : (current.source === 'kivra' ? 'Hämta en Kivra-nyckel under Kopplingar i panelen. Den gäller fakturor.'
        : `Hämta en ${sourceName(current.source)}-nyckel under Kopplingar i panelen. Samma nyckel gäller fakturor och kommande betalningar.`);
  }
  function resetReceipt() {
    receipt = null;
    ui['review-link'].hidden = true;
    ui['review-link'].removeAttribute('href');
    ui['review-link'].textContent = 'Öppna panelen';
  }
  function clearObservation() {
    captureGeneration += 1;
    client.cancel();
    observation = null;
    uploadId = null;
    sending = false;
    resetReceipt();
    ui['send-section'].hidden = true;
    status('send-status', '');
    updateButtons();
  }
  async function setObservation(value) {
    clearObservation();
    const generation = captureGeneration;
    let captured;
    try {
      if (validateReadResult({ ok: true, observation: value }).ok !== true) throw new Error();
      captured = JSON.parse(JSON.stringify(value));
    } catch {
      observation = null;
      uploadId = null;
      return;
    }
    await ready;
    if (destroyed || generation !== captureGeneration) return;
    if (current.source !== captured.source || configurationBusy) await chooseSource(captured.source, true);
    if (destroyed || generation !== captureGeneration) return;
    observation = captured;
    uploadId = randomUUID();
    ui['send-section'].hidden = false;
    const upcoming = observation.schema_version === 'sundby-seb-read-v3';
    status('send-status', current.connected
      ? (upcoming ? 'Det här är inlagda betalningar. Samma gemensamma kopplingsnyckel används som för fakturorna. Kontrollera att kontot som visas i banken hör till kopplingen.'
        : 'Panelen sparar nya rader och känner igen sådant som redan finns. Bara osäkra matchningar behöver granskas.')
      : (upcoming ? 'Koppla panelen med en gemensam nyckel för fakturor och betalningar för att importera dessa rader.'
        : 'Koppla panelen nedan för att importera dessa rader.'));
    updateButtons();
  }

  const ready = Promise.resolve(client.ready).then(result => {
    if (destroyed) return;
    applyState(result);
    configurationBusy = false;
    if (!result.ok) status('connection-status', errorMessage(result), true);
    else if (current.connected) status('connection-status', 'Kopplingen är sparad i den här webbläsarprofilen.');
    else if (current.configured) status('connection-status', MESSAGES.PERMISSION_DENIED, true);
    else status('connection-status', 'Spara panelens HTTPS-adress och importnyckel. Inga bankuppgifter skickas när kopplingen sparas.');
    updateButtons();
  }).catch(() => {
    if (destroyed) return;
    configurationBusy = false;
    status('connection-status', MESSAGES.STORAGE_FAILED, true);
    updateButtons();
  });

  async function chooseSource(value, keepCapture = false) {
    if (destroyed) return;
    const generation = ++configurationGeneration;
    if (!keepCapture) { clearObservation(); onSourceChange(); }
    configurationBusy = true;
    ui['import-token'].value = '';
    updateButtons();
    let result;
    try { await ready; result = await client.chooseSource(value); }
    catch { result = { ok: false, error: 'STORAGE_FAILED', source: value, origin: null, configured: false, connected: false }; }
    if (destroyed || generation !== configurationGeneration) return;
    applyState(result);
    configurationBusy = false;
    status('connection-status', result.ok
      ? (current.connected ? `Den sparade kopplingen för ${sourceName(current.source)} är vald.` : `Spara en koppling för ${sourceName(current.source)} nedan.`)
      : errorMessage(result), !result.ok);
    updateButtons();
  }
  const sourceChanged = () => void chooseSource(ui['connection-source'].value);

  async function pair() {
    if (configurationBusy || destroyed) return;
    const generation = ++configurationGeneration;
    ++captureGeneration;
    sending = false;
    resetReceipt();
    configurationBusy = true;
    updateButtons();
    status('connection-status', 'Sparar kopplingen…');
    let pending;
    try {
      // Call directly in this click handler; no await before permissions.request.
      pending = client.pair(ui['panel-origin'].value, ui['import-token'].value);
    } catch { pending = Promise.resolve({ ok: false, error: 'STORAGE_FAILED', ...current }); }
    let result;
    try { result = await pending; }
    catch { result = { ok: false, error: 'STORAGE_FAILED', ...current }; }
    if (destroyed || generation !== configurationGeneration) return;
    configurationBusy = false;
    applyState(result);
    if (result.ok) {
      ui['panel-origin'].value = current.origin ?? '';
      ui['import-token'].value = '';
      ui['connection-details'].open = false;
      status('connection-status', result.warning
        ? 'Kopplingen är sparad. En äldre webbplatsbehörighet kunde inte tas bort; kontrollera tilläggets behörigheter i Edge.'
        : 'Kopplingen är sparad. Nyckeln kontrolleras av panelen när du skickar.');
      if (observation) status('send-status', 'Välj Skicka till panelen för att importera raderna. Panelen känner igen sådant som redan finns.');
    } else {
      status('connection-status', errorMessage(result), true);
    }
    updateButtons();
  }

  async function forget() {
    if (configurationBusy || destroyed) return;
    const generation = ++configurationGeneration;
    ++captureGeneration;
    sending = false;
    resetReceipt();
    configurationBusy = true;
    client.cancel();
    updateButtons();
    let result;
    try { result = await client.disconnect(); }
    catch { result = { ok: false, error: 'STORAGE_FAILED', origin: null, configured: false, connected: false }; }
    if (destroyed || generation !== configurationGeneration) return;
    configurationBusy = false;
    applyState(result);
    ui['panel-origin'].value = '';
    ui['import-token'].value = '';
    status('connection-status', result.ok
      ? (result.warning ? 'Kopplingen är glömd. Webbplatsbehörigheten kunde inte tas bort; ta bort den i tilläggets Edge-inställningar.'
        : 'Adressen och importnyckeln är borttagna här. Nyckeln kan även återkallas i panelen.')
      : errorMessage(result), !result.ok);
    if (observation) status('send-status', 'Koppla panelen nedan för att importera dessa rader.');
    updateButtons();
  }

  async function send() {
    if (destroyed || configurationBusy || sending || !observation || observation.source !== current.source || !current.connected || receipt) return;
    const generation = captureGeneration;
    sending = true;
    updateButtons();
    status('send-status', 'Skickar raderna till panelen…');
    let result;
    try { result = await client.submit(observation, uploadId); }
    catch { result = { ok: false, error: 'NETWORK_FAILED' }; }
    if (destroyed || generation !== captureGeneration) return;
    sending = false;
    if (!result.ok) {
      status('send-status', errorMessage(result), true);
      updateButtons();
      return;
    }
    receipt = result;
    const messages = {
      needs_review: 'Mottaget i panelen. Logga in där och granska underlaget innan det förs in i ekonomin.',
      committed: 'Den här överföringen finns redan sparad i panelen.',
      discarded: 'Återstående granskningsrader har tagits bort. Redan importerade poster finns kvar i panelen. Läs listan på nytt om du vill skicka resterande rader igen.',
      expired: 'Granskningen av återstående rader har gått ut. Redan importerade poster finns kvar i panelen. Läs listan på nytt om du vill skicka resterande rader igen.',
    };
    let message = messages[result.status] ?? MESSAGES.INVALID_REPLY;
    if (result.summary && ['needs_review', 'committed'].includes(result.status)) {
      const summary = result.summary;
      if (!summary.new && !summary.updated && !summary.needs_review) {
        message = `${summary.unchanged} ${summary.unchanged === 1 ? 'rad fanns' : 'rader fanns'} redan i panelen. Inga nya poster skapades.`;
      } else {
        const parts = [];
        if (summary.new) parts.push(`${summary.new} ${summary.new === 1 ? 'ny post' : 'nya poster'}`);
        if (summary.updated) parts.push(`${summary.updated} ${summary.updated === 1 ? 'uppdaterad post' : 'uppdaterade poster'}`);
        if (summary.unchanged) parts.push(`${summary.unchanged} redan ${summary.unchanged === 1 ? 'känd' : 'kända'}`);
        message = parts.length ? `Klart: ${parts.join(', ')}.` : '';
        if (summary.needs_review) message += ` ${summary.needs_review} ${summary.needs_review === 1 ? 'osäker rad behöver' : 'osäkra rader behöver'} granskas i panelen.`;
        message = message.trim();
      }
      if (result.replayed) message = result.status === 'committed'
        ? 'Den här överföringen är redan färdigbehandlad i panelen. Inga nya poster skapades av återförsöket.'
        : `Samma överföring har redan tagits emot. ${message}`;
    }
    status('send-status', message);
    ui['review-link'].href = result.reviewUrl;
    ui['review-link'].textContent = result.status === 'needs_review' ? 'Granska osäkra rader' : 'Öppna panelen';
    ui['review-link'].hidden = false;
    updateButtons();
  }

  ui['save-connection'].addEventListener('click', pair);
  ui['connection-source'].addEventListener('change', sourceChanged);
  ui['forget-connection'].addEventListener('click', forget);
  ui['send-button'].addEventListener('click', send);
  updateButtons();
  return {
    ready, pair, forget, send, setObservation, clearObservation, chooseSource,
    destroy() {
      destroyed = true;
      ++configurationGeneration;
      clearObservation();
      ui['import-token'].value = '';
      ui['save-connection'].removeEventListener('click', pair);
      ui['connection-source'].removeEventListener('change', sourceChanged);
      ui['forget-connection'].removeEventListener('click', forget);
      ui['send-button'].removeEventListener('click', send);
    },
  };
}
