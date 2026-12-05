import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { JSDOM } from "../../extensions/edge/node_modules/jsdom/lib/api.js";

const [html, tabs, spending] = await Promise.all([
  readFile(new URL("../../src/household_finance/static/index.html", import.meta.url), "utf8"),
  readFile(new URL("../../src/household_finance/static/panel-tabs.js", import.meta.url), "utf8"),
  readFile(new URL("../../src/household_finance/static/spending.js", import.meta.url), "utf8"),
]);

test("spending excludes invoice settlements, supports account filter and clears on logout", async t => {
  const dom = new JSDOM(html, {url:"https://panel.example.invalid/",runScripts:"outside-only"});
  t.after(() => dom.window.close());
  const {window} = dom, {document} = window;
  const $ = id => document.getElementById(id);
  const row = (id,account,event,amount) => ({id,account_id:account,account,merchant:"Invented Shop",date:"2030-01-01",
    amount_minor:amount,currency:"SEK",event_type:event,provider_event_type:event,category:null,manual_event_type:null,manual_category:null});
  const response={accounts:[{id:"card",alias:"Invented card"},{id:"bank",alias:"Invented bank"}],
    rows:[row("purchase","card","purchase","-1234"),row("refund","card","refund","200"),
          row("settlement","bank","card_payment","-1034"),row("unknown","bank","unknown","-1234")]};
  response.rows[3].reconciliation={invoice:true,payment:true,plan:"Invented bills"};
  const calls=[];
  window.api=async (path,options)=>{calls.push({path,options});return response;};
  window.eval(tabs);window.eval(spending);
  document.dispatchEvent(new window.Event("finance:signed-in"));
  window.financeTabs.show("spending");
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal($("spending-rows").children.length,4);
  assert.match($("spending-summary").textContent,/10,34/);
  assert.match($("spending-status").textContent,/1 med okänd typ/);
  assert.match($("spending-rows").textContent,/Avstämd · Faktura/);
  $("spending-filter").value="unknown";
  $("spending-filter").dispatchEvent(new window.Event("change"));
  assert.equal($("spending-rows").children.length,1);
  assert.match($("spending-rows").textContent,/utgiftstyp ej fastställd/);
  assert.match($("spending-summary").textContent,/10,34/);
  $("spending-filter").value="all";
  $("spending-filter").dispatchEvent(new window.Event("change"));
  $("spending-account").value="bank";
  $("spending-account").dispatchEvent(new window.Event("change"));
  assert.equal($("spending-rows").children.length,2);
  assert.equal($("spending-summary").children.length,0);
  document.dispatchEvent(new window.Event("finance:signed-out"));
  assert.equal($("spending-rows").children.length,0);
  assert.equal($("spending-summary").children.length,0);
  assert.equal($("spending-account").children.length,1);
  assert.ok(calls[0].path.startsWith("/api/spending?month="));
});
