import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { JSDOM } from '../../extensions/edge/node_modules/jsdom/lib/api.js';

const [html, source] = await Promise.all([
  readFile(new URL('../../src/household_finance/static/index.html', import.meta.url), 'utf8'),
  readFile(new URL('../../src/household_finance/static/panel-tabs.js', import.meta.url), 'utf8'),
]);

function panel(t) {
  const dom = new JSDOM(html, { url: 'https://panel.example.invalid/', runScripts: 'outside-only' });
  const { window } = dom, { document } = window;
  const $ = id => document.getElementById(id);
  $('dashboard').hidden = false;
  $('login-panel').hidden = true;
  window.eval(source);
  t.after(() => window.close());
  const selected = () => document.querySelector('#panel-tabs [aria-selected="true"]').dataset.tab;
  return { window, document, $, selected };
}

test('tabs separate the working areas while preserving forms and independent import access', t => {
  const { $, document, selected } = panel(t);
  const ids = [...document.querySelectorAll('[id]')].map(node => node.id);
  assert.equal(new Set(ids).size, ids.length, 'form and result IDs must stay unique');
  assert.equal(selected(), 'overview');
  assert.equal($('tab-overview').contains($('payment-rows')), true);
  assert.equal($('tab-bills').contains($('invoice-filter')), true);
  assert.equal($('tab-bills').contains($('event-rows')), true);
  assert.equal($('tab-import').contains($('sync-review-form')), true);
  assert.equal($('tab-import').contains($('image-upload-form')), true);
  assert.equal($('tab-import').contains($('import-form')), true);
  assert.equal($('tab-connections').contains($('sync-key-form')), true);
  assert.equal($('tab-connections').contains($('sync-capabilities')), true);
  assert.equal($('tab-spending').contains($('spending-rows')), true);
  assert.equal($('results').contains($('tab-import')), false);
  assert.equal($('results').contains($('tab-connections')), false);
  assert.equal($('results').contains($('tab-spending')), false, 'spending does not depend on a loaded plan');
  assert.match($('tab-connections-button').textContent,/Inställningar/);
  assert.equal($('tab-connections').contains($('account-form')),true);

  $('sync-owner').value = 'Invented local person';
  $('tab-connections-button').click();
  assert.equal($('tab-connections').hidden, false);
  assert.equal($('results').hidden, true, 'opening keys must not reveal stale financial results');
  $('tab-import-button').click();
  assert.equal($('tab-import').hidden, false, 'import works while financial results are loading');
  assert.equal($('tab-connections').hidden, true);
  assert.equal($('sync-owner').value, 'Invented local person', 'switching tabs must not clear user input');
});

test('keyboard navigation selects and focuses one labelled tab with wraparound', t => {
  const { $, document, window, selected } = panel(t);
  const press = key => document.activeElement.dispatchEvent(new window.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
  $('tab-overview-button').focus();
  press('ArrowLeft');
  assert.equal(selected(), 'connections');
  assert.equal(document.activeElement, $('tab-connections-button'));
  press('ArrowRight');
  assert.equal(selected(), 'overview');
  press('End');
  assert.equal(selected(), 'connections');
  assert.equal(document.activeElement, $('tab-connections-button'));
  press('Home');
  assert.equal(selected(), 'overview');
  press('ArrowRight');
  assert.equal(selected(), 'bills');
  assert.equal($('tab-bills').hidden, false);
  assert.equal($('tab-overview').hidden, true);
  const tabs = [...document.querySelectorAll('#panel-tabs [role="tab"]')];
  assert.equal(tabs.filter(tab => tab.tabIndex === 0).length, 1);
  for (const tab of tabs) {
    const target = $(tab.getAttribute('aria-controls'));
    assert.equal(target.getAttribute('role'), 'tabpanel');
    assert.equal(target.getAttribute('aria-labelledby'), tab.id);
    assert.equal(tab.type, 'button');
  }
});

test('review and app events can activate a tab without exposing data after sign-out', t => {
  const { $, window, document, selected } = panel(t);
  $('tab-overview-button').focus();
  document.dispatchEvent(new window.CustomEvent('finance:show-tab', { detail: { name: 'import' } }));
  assert.equal(selected(), 'import');
  assert.equal(document.activeElement, $('tab-overview-button'), 'background activation does not steal focus');
  assert.equal(window.financeTabs.show('connections', { focus: true }), true);
  assert.equal(document.activeElement, $('tab-connections-button'));
  assert.equal(window.financeTabs.show('invented-unknown-tab'), false);
  assert.equal(selected(), 'connections');
  document.dispatchEvent(new window.Event('finance:signed-out'));
  assert.equal(selected(), 'overview');
  assert.equal($('tab-connections').hidden, true);
  assert.equal($('results').hidden, true);
  assert.equal(window.location.hash, '', 'tab state never rewrites draft links or exposes state in URLs');
});


test('only plan-related tabs show the applicable plan and forecast controls',t=>{
  const {$}=panel(t);
  assert.equal($('controls').hidden,false);
  assert.equal($('as-of-control').hidden,false);
  assert.equal($('buffer-control').hidden,false);
  $('tab-bills-button').click();
  assert.equal($('controls').hidden,false);
  assert.equal($('as-of-control').hidden,false);
  assert.equal($('buffer-control').hidden,true);
  for(const name of ['reconcile','import']){
    $('tab-'+name+'-button').click();
    assert.equal($('controls').hidden,false);
    assert.equal($('as-of-control').hidden,true);
    assert.equal($('days-control').hidden,true);
    assert.equal($('overview-scope-control').hidden,true);
  }
  for(const name of ['history','spending','connections']){
    $('tab-'+name+'-button').click();
    assert.equal($('controls').hidden,true);
    assert.equal($('plan-scope-note').hidden,true);
  }
  assert.equal($('sync-key-form').contains($('sync-plan-select')),true);
  assert.equal($('amex-pdf-options').contains($('amex-plan-select')),true);
});
