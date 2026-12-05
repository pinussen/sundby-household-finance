import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { JSDOM } from "../../extensions/edge/node_modules/jsdom/lib/api.js";
const [html,script]=await Promise.all([
 readFile(new URL("../../src/household_finance/static/index.html",import.meta.url),"utf8"),
 readFile(new URL("../../src/household_finance/static/bank-admin.js",import.meta.url),"utf8")]);
const tick=async()=>{for(let i=0;i<4;i++)await new Promise(r=>setImmediate(r));};
test("move needs preview and explicit approval; blocked bank sync is disabled",async t=>{
 const dom=new JSDOM(html,{url:"https://panel.example.invalid/",runScripts:"outside-only"});
 t.after(()=>dom.window.close());
 const {window}=dom,{document}=window;
 const $=id=>document.getElementById(id);
 const calls=[];
 const data={plans:[{id:"old",alias:"Old plan"},{id:"new",alias:"Nordea plan"}],banks:{
   seb:{connected:true,valid_until:"2030-01-03T00:00:00Z",retry_not_before:"2030-01-02T00:00:00Z",auto_sync:true,accounts:[]},
   nordea:{connected:true,valid_until:"2030-01-03T00:00:00Z",auto_sync:true,accounts:[]}}};
 window.money=v=>String(v)+" minor";
 window.refresh=async()=>{};window.loadAccounts=async()=>{};
 window.api=async(path,options)=>{
   calls.push({path,options});
   if(path.endsWith("/plan-move/preview"))return {source_plan:"Old plan",target_plan:"Nordea plan",source:"nordea",
     records:[{record_type:"invoice",counterparty:"Invented bill",amount_minor:"10000",payment_state:"scheduled"}],
     edge_connections:1,balance_bound:true,connection_names:["Invented key"],blockers:[],fingerprint:"fingerprint",preview_token:"token"};
   if(path.endsWith("/plan-move/commit"))return {counts:{invoice:1},edge_connections:1};
   return data;
 };
 window.eval(script);
 document.dispatchEvent(new window.Event("finance:signed-in"));
 document.dispatchEvent(new window.CustomEvent("finance:tab-changed",{detail:{name:"connections"}}));await tick();
 const syncButtons=[...$("bank-admin-banks").querySelectorAll("button")].filter(b=>b.textContent==="Synka nu");
 assert.equal(syncButtons[0].disabled,true);assert.equal(syncButtons[1].disabled,false);
 assert.equal($("plan-move-preview").disabled,true);
 for(const [id,value] of [["plan-move-from","old"],["plan-move-source","nordea"],["plan-move-to","new"]]){
   $(id).value=value;$(id).dispatchEvent(new window.Event("change"));
 }
 $("plan-move-preview").click();await tick();
 assert.match($("plan-move-rows").textContent,/Invented bill/);
 assert.equal($("plan-move-commit").disabled,true);
 $("plan-move-confirm").checked=true;$("plan-move-confirm").dispatchEvent(new window.Event("change"));
 assert.equal($("plan-move-commit").disabled,false);
 $("plan-move-commit").click();await tick();
 const request=calls.find(c=>c.path.endsWith("/plan-move/commit"));
 assert.deepEqual(JSON.parse(request.options.body),{source_plan_id:"old",target_plan_id:"new",source:"nordea",fingerprint:"fingerprint",preview_token:"token"});
 assert.equal($("plan-move-review").hidden,true);
});
