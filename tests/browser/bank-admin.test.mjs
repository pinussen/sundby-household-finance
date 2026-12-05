import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { JSDOM } from "../../extensions/edge/node_modules/jsdom/lib/api.js";
const [html,script]=await Promise.all([
 readFile(new URL("../../src/household_finance/static/index.html",import.meta.url),"utf8"),
 readFile(new URL("../../src/household_finance/static/bank-admin.js",import.meta.url),"utf8")
]);
const tick=()=>new Promise(resolve=>setImmediate(resolve));
test("bank admin displays masked accounts and allows explicit pause and manual sync",async t=>{
 const dom=new JSDOM(html,{url:"https://panel.example.invalid/",runScripts:"outside-only"});
 t.after(()=>dom.window.close());
 const {window}=dom,{document}=window;
 const $=id=>document.getElementById(id);
 const calls=[];
 const data={plans:[{id:"plan",alias:"Räkningar"}],banks:{
   seb:{connected:true,valid_until:"2030-01-03T00:00:00Z",auto_sync:true,accounts:[
     {alias:"seb-bank-"+"a".repeat(32),tail:"1234",kind:"bank",active:true,plan_id:"plan"}]},
   nordea:{connected:false,valid_until:null,auto_sync:false,accounts:[]}
 }};
 window.api=async(path,options)=>{
   calls.push({path,options});
   if(path.endsWith("/auto"))data.banks.seb.auto_sync=JSON.parse(options.body).enabled;
   if(path.endsWith("/sync"))return {banks:{seb:{inserted:2}}};
   return data;
 };
 window.refresh=async()=>{};
 window.eval(script);
 document.dispatchEvent(new window.Event("finance:signed-in"));
 document.dispatchEvent(new window.CustomEvent("finance:tab-changed",{detail:{name:"connections"}}));
 await tick();
 assert.match($("bank-admin-banks").textContent,/1234/);
 assert.match($("bank-admin-banks").textContent,/Räkningar/);
 const button=label=>[...$("bank-admin-banks").querySelectorAll("button")].find(b=>b.textContent===label);
 button("Pausa autosynk").click();await tick();
 assert.ok(button("Aktivera autosynk"));
 button("Synka nu").click();await tick();
 assert.match($("bank-admin-status").textContent,/2 nya/);
 assert.ok(calls.some(c=>c.path.endsWith("/seb/sync")));
 document.dispatchEvent(new window.Event("finance:signed-out"));
 assert.equal($("bank-admin-content").hidden,true);
 assert.equal($("bank-admin-banks").children.length,0);
});
