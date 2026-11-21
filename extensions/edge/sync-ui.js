import { validateReadResult } from './capture.js';
import { createPanelSyncClient } from './panel-sync.js';

const MESSAGES = Object.freeze({
  SYNC_UNAVAILABLE: 'Panelsynk kan inte aktiveras i den här webbläsaren. Du kan fortfarande läsa listan lokalt.',
  INVALID_PANEL_ORIGIN: 'Ange panelens HTTPS-adress, utan sökväg, frågetecken eller inloggningsuppgifter. Bankens adress kan inte användas.',
  INVALID_IMPORT_TOKEN: 'Klistra in en importnyckel som skapats i panelen. Den börjar med hf_sync_.',
  INVALID_SAVED_CONNECTION: 'Den sparade kopplingen kunde inte verifieras och har tagits bort. Koppla panelen igen.',
  STORAGE_FAILED: 'Kopplingen kunde inte hanteras säkert i webbläsarens lagring. Öppna tillägget igen och kontrollera kopplingen.',
  PERMISSION_DENIED: 'Tillägget saknar tillåtelse till panelens adress. Spara kopplingen och godkänn behörigheten för panelens webbplats.',
  NOT_CONNECTED: 'Spara panelens adress och importnyckel under Koppla panelen först.',
  INVALID_UPLOAD: 'Läsresultatet kunde inte verifieras för överföring. Läs listan på nytt.',
  UPLOAD_TOO_LARGE: 'Läsresultatet är för stort för överföring. Inga fler rader kan skickas i detta underlag.',
  IMPORT_KEY_REJECTED: 'Panelen godkände inte importnyckeln. Skapa en ny nyckel i panelen och spara kopplingen igen.',
  UPLOAD_CONFLICT: 'Panelen har ett annat underlag med samma överförings-ID. Läs listan på nytt innan du skickar igen.',
  UPLOAD_REJECTED: 'Panelen avvisade läsresultatet. Kontrollera att panelen stöder den här tilläggsversionen.',
  TRY_LATER: 'Panelen tar inte emot fler underlag just nu. Vänta en stund och försök igen med samma läsresultat.',
  NETWORK_FAILED: 'Panelen kunde inte nås säkert. Underlaget kan ha tagits emot utan kvitto. Försök igen med samma läsresultat.',
  UPLOAD_TIMEOUT: 'Panelens kvitto dröjde för länge. Underlaget kan ha tagits emot. Försök igen med samma läsresultat.',
  INVALID_REPLY: 'Panelens kvitto kunde inte verifieras. Underlaget kan ha tagits emot. Försök igen med samma läsresultat.',
  SERVER_FAILED: 'Panelen kunde inte lämna ett giltigt kvitto. Underlaget kan ha tagits emot. Försök igen med samma läsresultat.',
});

export function createSyncUi({ document, client = createPanelSyncClient(),
  randomUUID = () => globalThis.crypto.randomUUID() }) {
  const ids = ['connection-details', 'panel-origin', 'import-token', 'save-connection',
    'forget-connection', 'connection-status', 'connection-destination', 'token-hint',
    'send-section', 'send-button', 'send-status', 'review-link'];
  const ui = Object.fromEntries(ids.map(id => [id, document.getElementById(id)]));
  if (Object.values(ui).some(node => !node)) throw new Error('SYNC_MARKUP_MISSING');
  let current = { origin: null, configured: false, connected: false };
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
  function updateButtons() {
    ui['panel-origin'].disabled = configurationBusy;
    ui['import-token'].disabled = configurationBusy;
    ui['save-connection'].disabled = configurationBusy;
    ui['forget-connection'].disabled = configurationBusy || !current.configured;
    ui['send-button'].disabled = configurationBusy || sending || !observation || !current.connected || receipt !== null;
    ui['send-button'].classList.toggle('is-loading', sending);
    ui['send-button'].setAttribute('aria-busy', String(sending));
    ui['send-button'].textContent = sending ? 'Skickar till panelen…' : 'Skicka till panelen';
    ui['connection-destination'].textContent = current.origin
      ? `Mottagare: ${current.origin}` : 'Ingen panel är kopplad ännu.';
    ui['token-hint'].textContent = current.configured
      ? 'En importnyckel finns sparad. Lämna fältet tomt för att behålla den till samma adress.'
      : 'Skapa en separat importnyckel i panelen. Klistra aldrig in en banknyckel eller bankkod här.';
  }
  function resetReceipt() {
    receipt = null;
    ui['review-link'].hidden = true;
    ui['review-link'].removeAttribute('href');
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
  function setObservation(value) {
    clearObservation();
    try {
      if (validateReadResult({ ok: true, observation: value }).ok !== true) throw new Error();
      observation = JSON.parse(JSON.stringify(value));
      uploadId = randomUUID();
    } catch {
      observation = null;
      uploadId = null;
      return;
    }
    ui['send-section'].hidden = false;
    status('send-status', current.connected
      ? 'Skicka dessa rader till panelen för granskning. Fakturor och betalningar ändras först efter granskning där.'
      : 'Koppla panelen nedan för att skicka dessa rader till granskning.');
    updateButtons();
  }

  const ready = Promise.resolve(client.ready).then(result => {
    if (destroyed) return;
    current = { origin: result.origin, configured: result.configured, connected: result.connected };
    ui['panel-origin'].value = current.origin ?? '';
    ui['import-token'].value = '';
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
    current = { origin: result.origin, configured: result.configured, connected: result.connected };
    if (result.ok) {
      ui['panel-origin'].value = current.origin ?? '';
      ui['import-token'].value = '';
      ui['connection-details'].open = false;
      status('connection-status', result.warning
        ? 'Kopplingen är sparad. En äldre webbplatsbehörighet kunde inte tas bort; kontrollera tilläggets behörigheter i Edge.'
        : 'Kopplingen är sparad. Nyckeln kontrolleras av panelen när du skickar.');
      if (observation) status('send-status', 'Granska raderna ovan och välj Skicka till panelen.');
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
    current = { origin: result.origin, configured: result.configured, connected: result.connected };
    ui['panel-origin'].value = '';
    ui['import-token'].value = '';
    status('connection-status', result.ok
      ? (result.warning ? 'Kopplingen är glömd. Webbplatsbehörigheten kunde inte tas bort; ta bort den i tilläggets Edge-inställningar.'
        : 'Adressen och importnyckeln är borttagna här. Nyckeln kan även återkallas i panelen.')
      : errorMessage(result), !result.ok);
    if (observation) status('send-status', 'Koppla panelen nedan för att skicka dessa rader till granskning.');
    updateButtons();
  }

  async function send() {
    if (destroyed || configurationBusy || sending || !observation || !current.connected || receipt) return;
    const generation = captureGeneration;
    sending = true;
    updateButtons();
    status('send-status', 'Skickar de granskade raderna till panelen…');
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
      discarded: 'Den här överföringen har tagits bort i panelen. Gör en ny avläsning om du vill skicka ett nytt underlag.',
      expired: 'Den här överföringen har gått ut i panelen. Gör en ny avläsning om du vill skicka ett nytt underlag.',
    };
    status('send-status', messages[result.status] ?? MESSAGES.INVALID_REPLY);
    ui['review-link'].href = result.reviewUrl;
    ui['review-link'].hidden = false;
    updateButtons();
  }

  ui['save-connection'].addEventListener('click', pair);
  ui['forget-connection'].addEventListener('click', forget);
  ui['send-button'].addEventListener('click', send);
  updateButtons();
  return {
    ready, pair, forget, send, setObservation, clearObservation,
    destroy() {
      destroyed = true;
      ++configurationGeneration;
      clearObservation();
      ui['import-token'].value = '';
      ui['save-connection'].removeEventListener('click', pair);
      ui['forget-connection'].removeEventListener('click', forget);
      ui['send-button'].removeEventListener('click', send);
    },
  };
}
