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


test("correct automatic rows need no save; explicit editing and remembering is opt-in",async t=>{
  const dom=new JSDOM(html,{url:"https://panel.example.invalid/",runScripts:"outside-only"});
  t.after(()=>dom.window.close());
  const {window}=dom,{document}=window;
  const $=id=>document.getElementById(id);
  const calls=[];
  window.api=async(path,options)=>{
    calls.push({path,options});
    return {accounts:[{id:"bank",alias:"Invented bank"}],categories:["Sophämtning","Övrigt"],
      rows:[{id:"row-1",account_id:"bank",account:"Invented bank",merchant:"Invented service",
        date:"2030-01-01",amount_minor:"-1000",currency:"SEK",event_type:"purchase",
        provider_event_type:"unknown",automatic_event_type:"purchase",automatic_category:"Sophämtning",
        category:"Sophämtning",manual_event_type:null,manual_category:null,can_learn:true}]};
  };
  window.eval(tabs);window.eval(spending);
  document.dispatchEvent(new window.Event("finance:signed-in"));
  window.financeTabs.show("spending");
  await new Promise(resolve=>setImmediate(resolve));
  const buttons=()=>[...$("spending-rows").querySelectorAll("button")];
  assert.deepEqual(buttons().map(b=>b.textContent),["Ändra"]);
  buttons()[0].click();
  assert.equal(buttons().find(b=>b.textContent==="Spara").disabled,true);
  assert.match($("spending-rows").querySelector("select").textContent,/Automatisk \(Utgift\)/);
  assert.equal($("spending-categories").options.length,2);
  const remember=$("spending-rows").querySelector('input[type="checkbox"]');
  assert.equal(remember.checked,false);
  remember.checked=true;remember.dispatchEvent(new window.Event("change"));
  const save=buttons().find(b=>b.textContent==="Spara");
  assert.equal(save.disabled,false);save.click();
  await new Promise(resolve=>setImmediate(resolve));
  const post=calls.find(c=>c.options?.method==="POST");
  assert.deepEqual(JSON.parse(post.options.body),{event_type:null,category:null,remember_merchant:true,forget_merchant:false});
  assert.deepEqual(buttons().map(b=>b.textContent),["Ändra"]);
});
