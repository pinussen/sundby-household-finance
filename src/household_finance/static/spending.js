"use strict";
(() => {
  const $ = id => document.getElementById(id);
  if (!$("spending-month")) return;
  const types = {purchase:"Köp",refund:"Retur",fee:"Avgift",interest:"Ränta",transfer:"Överföring",card_payment:"Kortfakturabetalning",unknown:"Okänd"};
  const expenses = new Set(["purchase","refund","fee","interest"]);
  let generation = 0, active = false, data = null;
  const status = text => {$("spending-status").textContent = text;};
  function money(value) {
    const n = BigInt(value), a = n < 0n ? -n : n;
    return (n < 0n ? "−" : "") + (a / 100n).toLocaleString("sv-SE") + "," + String(a % 100n).padStart(2,"0");
  }
  function cell(row,text) {
    const td = document.createElement("td");
    td.textContent = text;
    row.append(td);
    return td;
  }
  function option(select,value,label) {
    const node = document.createElement("option");
    node.value=value; node.textContent=label; select.append(node);
  }
  function clear() {
    generation++;
    data = null;
    $("spending-summary").replaceChildren();
    $("spending-rows").replaceChildren();
    $("spending-account").replaceChildren();
    option($("spending-account"),"","Alla konton");
    status("");
  }
  function render() {
    if (!data) return;
    const filter = $("spending-account").value;
    const rows = data.rows.filter(row => !filter || row.account_id === filter);
    const sum = new Map();
    let unknown=0;
    for(const row of rows) {
      if(row.event_type==="unknown") unknown++;
      if(!expenses.has(row.event_type)) continue;
      const key=JSON.stringify([row.currency,row.category || "Oklassificerat"]);
      sum.set(key,(sum.get(key)||0n)-BigInt(row.amount_minor));
    }
    $("spending-summary").replaceChildren();
    for(const [key,total] of [...sum].sort(([a],[b])=>a.localeCompare(b))) {
      const [currency,category]=JSON.parse(key), tr=document.createElement("tr");
      cell(tr,category);cell(tr,currency);cell(tr,money(total)).className="number";
      $("spending-summary").append(tr);
    }
    $("spending-rows").replaceChildren();
    const mode=$("spending-filter").value;
    for(const row of rows) {
      if(mode==="unknown"&&row.event_type!=="unknown")continue;
      if(mode==="reconciled"&&!row.reconciliation)continue;
      const tr=document.createElement("tr");
      cell(tr,row.date).className="spending-date";cell(tr,row.account);
      const merchantCell=cell(tr,row.merchant);
      if(row.reconciliation){
        const note=document.createElement("small");
        note.textContent="Avstämd · "+(row.reconciliation.invoice?"Faktura":"Betalningsuppdrag")+
          (row.reconciliation.plan?" · "+row.reconciliation.plan:"");
        merchantCell.append(note);
      }
      cell(tr,money(row.amount_minor)+" "+row.currency).className="number";
      const typeCell=cell(tr,types[row.event_type] || "Okänd");
      if(row.reconciliation&&row.event_type==="purchase"&&!row.manual_event_type)typeCell.textContent="Fakturautgift";
      if(row.reconciliation&&row.event_type==="unknown"){
        const note=document.createElement("small");note.textContent="Avstämd, utgiftstyp ej fastställd";typeCell.append(note);
      }
      cell(tr,row.category || "—");
      const controls=cell(tr,""), select=document.createElement("select"), category=document.createElement("input"), save=document.createElement("button");
      select.setAttribute("aria-label","Manuell transaktionstyp");
      option(select,"","Automatisk ("+(types[row.automatic_event_type||row.provider_event_type]||"Okänd")+")");
      for(const [value,label] of Object.entries(types)) {
        if((["purchase","fee","interest"].includes(value) && BigInt(row.amount_minor)>=0n) ||
           (value==="refund" && BigInt(row.amount_minor)<=0n)) continue;
        option(select,value,label);
      }
      select.value=row.manual_event_type || "";
      category.type="text";category.maxLength=100;category.value=row.manual_category || "";
      category.placeholder="Manuell kategori"; category.setAttribute("aria-label","Manuell kategori");
      save.type="button";save.textContent="Spara";
      save.addEventListener("click",async()=>{
        const requestGeneration=generation;
        save.disabled=true;
        try {
          await api("/api/spending/"+encodeURIComponent(row.id)+"/classification", {
            method:"POST", body:JSON.stringify({event_type:select.value || null,category:category.value.trim() || null})
          });
          if(active && generation===requestGeneration) await load();
        } catch {
          if(active && generation===requestGeneration) status("Klassificeringen kunde inte sparas.");
        } finally {save.disabled=false;}
      });
      controls.append(select,category,save);
      $("spending-rows").append(tr);
    }
    status(rows.length+" bokförda poster. "+rows.filter(r=>r.reconciliation).length+" avstämda, "+unknown+" med okänd typ (ingår inte i nettoutgiften). Täckningen kan vara ofullständig.");
  }
  async function load() {
    if(!active) return;
    const requestGeneration=++generation;
    const selected=$("spending-account").value;
    data=null;$("spending-summary").replaceChildren();$("spending-rows").replaceChildren();
    if(!$("spending-month").value) return;
    status("Hämtar transaktioner…");
    try {
      const result=await api("/api/spending?month="+encodeURIComponent($("spending-month").value));
      if(!active || generation!==requestGeneration) return;
      data=result;
      $("spending-account").replaceChildren();option($("spending-account"),"","Alla konton");
      for(const account of data.accounts) option($("spending-account"),account.id,account.alias);
      if(data.accounts.some(a=>a.id===selected)) $("spending-account").value=selected;
      render();
    } catch {
      if(active && generation===requestGeneration) status("Utgifterna kunde inte hämtas.");
    }
  }
  document.addEventListener("finance:signed-in",()=>{
    active=true;
    if(!$("spending-month").value) {
      const now=new Date();
      $("spending-month").value=now.getFullYear()+"-"+String(now.getMonth()+1).padStart(2,"0");
    }
    if(!$("tab-spending").hidden) load();
  });
  document.addEventListener("finance:signed-out",()=>{active=false;clear();});
  document.addEventListener("finance:tab-changed",e=>{if(e.detail?.name==="spending") load();});
  $("spending-month").addEventListener("change",load);
  $("spending-account").addEventListener("change",render);
  $("spending-filter").addEventListener("change",render);
  $("spending-reload").addEventListener("click",load);
  document.addEventListener("finance:spending-updated",load);
})();
