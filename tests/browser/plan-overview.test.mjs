import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { JSDOM } from "../../extensions/edge/node_modules/jsdom/lib/api.js";
const [html,script]=await Promise.all([
 readFile(new URL("../../src/household_finance/static/index.html",import.meta.url),"utf8"),
 readFile(new URL("../../src/household_finance/static/app.js",import.meta.url),"utf8")
]);
const tick=async()=>{for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));};
const base={warnings:[],events:[],unknown_items:[],last_observations:[],invoices:[],payment_history:[],
  provisional:false,record_counts:{}};
const points=[{date:"2030-11-25",balance_minor:"500000",minimum_minor:"500000"},{date:"2030-12-25",balance_minor:"500000",minimum_minor:"500000"}];
const known={...base,view_mode:"balance",balance:{amount_minor:"500000",balance_type:"booked"},lowest_balance_minor:"500000",
  top_up:{amount_minor:"0"},scenarios:{planned:{daily_forecast:points,lowest_balance_minor:"500000",top_up:{amount_minor:"0"}}},
  record_counts:{invoice:1,booked_transaction:1},
  invoices:[{counterparty:"Invented bill",amount_minor:"10000",currency:"SEK",status:"booked",label:"Genomförd",action_required:false}],
  payment_history:[{counterparty:"Invented bill",amount_minor:"10000",currency:"SEK",date:"2030-11-22",linked_invoice:true}]};
const unknown={...base,view_mode:"payments_only",balance:{amount_minor:null,balance_type:null},lowest_balance_minor:null,
  top_up:{amount_minor:null},payment_schedule:{total_outgoing_minor:"0",estimated_total_minor:"0",daily:[
    {date:"2030-11-25",cumulative_outgoing_minor:"0",event_ids:[]},{date:"2030-12-25",cumulative_outgoing_minor:"0",event_ids:[]}]}};
const plans=[{id:"one",alias:"Räkningar",overview:known},{id:"two",alias:"Mat",overview:known},{id:"three",alias:"Reserv",overview:unknown}];
function setup(t,stored,planList=plans){
 const dom=new JSDOM(html,{url:"https://finance.example.invalid/",runScripts:"outside-only"});
 const {window}=dom,{document}=window;
 const errors=[],calls=[];
 window.addEventListener("error",event=>{errors.push(event.error);event.preventDefault();});
 t.after(()=>{window.close();assert.deepEqual(errors,[]);});
 if(stored)window.localStorage.setItem("household-finance-plan:member-a",JSON.stringify(stored));
 window.fetch=async(path)=>{
   calls.push(path);
   let data;
   if(path==="/api/session")data={username:"member-a",csrf:"invented",today:"2030-11-25"};
   else if(path==="/api/accounts")data={accounts:planList.map(({id,alias})=>({id,alias})),archived_accounts:[{id:"archive",alias:"Old plan"}]};
   else if(path.startsWith("/api/overview?")){
     const id=new URL(path,"https://finance.example.invalid").searchParams.get("account_id");
     data=id==="all"?{view_mode:"all_plans",plans:planList}:id==="archive"?known:planList.find(p=>p.id===id).overview;
   }else throw new Error("Unexpected route "+path);
   return {ok:true,json:async()=>structuredClone(data)};
 };
 window.eval(script);
 return {window,document,$:id=>document.getElementById(id),calls};
}
test("three plans default to separate charts and preserve booked history",async t=>{
 const {window,$,calls}=setup(t);await tick();
 assert.equal($("overview-scope").value,"all");
 assert.equal($("account").value,"one"); // all is never an import destination
 assert.equal($("all-plan-overview").querySelectorAll(".all-plan-card").length,3);
 assert.equal($("all-plan-overview").querySelectorAll("svg").length,3);
 assert.match($("all-plan-overview").textContent,/Saldo saknas/);
 assert.match($("all-plan-overview").textContent,/0 att hantera/);
 assert.match($("payment-history-rows").textContent,/Avstämd · Faktura/);
 assert.match($("invoice-rows").textContent,/Genomförd/);
 $("account").value="three";$("account").dispatchEvent(new window.Event("change"));await tick();
 assert.equal($("overview-scope").value,"selected");
 assert.equal($("all-plan-overview").hidden,true);
 assert.equal($("payment-chart").querySelectorAll("svg").length,1);
 assert.equal($("payment-total-value").textContent,"0,00 kr");
 assert.equal(JSON.parse(window.localStorage.getItem("household-finance-plan:member-a")).account,"three");
 assert.ok(calls.at(-1).includes("account_id=three"));
});
test("stored plan selection is restored rather than first alphabetical plan",async t=>{
 const {$,calls}=setup(t,{account:"two",scope:"selected"});await tick();
 assert.equal($("account").value,"two");
 assert.ok(calls.at(-1).includes("account_id=two"));
 assert.equal($("chart").querySelectorAll("svg").length,1);
});

test("bills group by status across plans and put paid rows last, including in the action filter",async t=>{
 const row=(status,date,name,action_required=false)=>({status,label:status,counterparty:name,action_required,
   invoice_due_date:date,currency:"SEK",amount_minor:"10000"});
 const first=[row("booked","2030-11-18","Paid",true),row("draft","2030-11-27","Later",true)];
 const second=[row("scheduled","2030-11-18","Scheduled"),row("draft","2030-11-15","Earlier",true)];
 const data=[first,second].map((status_rows,i)=>({...plans[i],overview:{...known,status_rows}}));
 const {window,$}=setup(t,null,data);await tick();
 const names=()=>Array.from($("invoice-rows").rows,r=>r.cells[0].firstChild.textContent);
 assert.deepEqual(names(),["Earlier","Later","Scheduled","Paid"]);
 $("invoice-filter").value="action";
 $("invoice-filter").dispatchEvent(new window.Event("change"));
 assert.deepEqual(names(),["Earlier","Later","Paid"]);
});
