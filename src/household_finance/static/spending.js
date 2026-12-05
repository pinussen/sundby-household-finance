"use strict";
(() => {
  const $ = id => document.getElementById(id);
  if (!$("spending-month")) return;
  const types = {purchase:"Utgift",refund:"Retur",fee:"Avgift",interest:"Ränta",transfer:"Överföring",card_payment:"Kortfakturabetalning",unknown:"Okänd"};
  const expenses = new Set(["purchase","refund","fee","interest"]);
  let generation = 0, active = false, data = null, editing = null;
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
    data = null; editing = null;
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
      const controls=cell(tr,"");
      const edit=document.createElement("button");
      edit.type="button";edit.className="quiet";edit.textContent="Ändra";
      edit.setAttribute("aria-label","Ändra "+row.merchant+" "+row.date);
      if(editing!==row.id){
        edit.addEventListener("click",()=>{editing=row.id;render();});
        controls.append(edit);
        if(row.learned_rule){
          const note=document.createElement("small");note.textContent="Sparad regel";controls.append(note);
        }
      }else{
        const select=document.createElement("select"),category=document.createElement("input"),
          remember=document.createElement("input"),forget=document.createElement("input"),
          save=document.createElement("button"),cancel=document.createElement("button");
        const auto=row.automatic_event_type||row.provider_event_type;
        select.setAttribute("aria-label","Manuell transaktionstyp");
        option(select,"","Automatisk ("+(types[auto]||"Okänd")+")");
        for(const [value,label] of Object.entries(types)){
          if((["purchase","fee","interest"].includes(value)&&BigInt(row.amount_minor)>=0n)||
             (value==="refund"&&BigInt(row.amount_minor)<=0n))continue;
          option(select,value,label);
        }
        select.value=row.manual_event_type||"";
        category.type="text";category.maxLength=100;category.value=row.manual_category||"";
        category.placeholder=row.automatic_category?"Automatisk: "+row.automatic_category:"Välj eller skriv kategori";
        category.setAttribute("aria-label","Manuell kategori");
        category.setAttribute("list","spending-categories");
        const list=$("spending-categories");list.replaceChildren();
        for(const value of data.categories||[])option(list,value,value);
        const rememberLabel=document.createElement("label");
        rememberLabel.className="checkbox";remember.type="checkbox";
        remember.disabled=row.can_learn===false;
        rememberLabel.append(remember,document.createTextNode(row.learned_rule?"Uppdatera sparad regel":"Kom ihåg för denna mottagare"));
        const scope=document.createElement("small");
        scope.textContent="Samma mottagare, konto och betalningsriktning. Gäller även äldre poster.";
        const forgetLabel=document.createElement("label");
        forgetLabel.className="checkbox";forget.type="checkbox";
        forgetLabel.append(forget,document.createTextNode("Ta bort sparad regel"));
        forgetLabel.hidden=!row.learned_rule;
        save.type="button";save.textContent="Spara";save.disabled=true;
        cancel.type="button";cancel.className="quiet";cancel.textContent="Avbryt";
        const changed=()=>{save.disabled=!(select.value!==(row.manual_event_type||"")||
          category.value.trim()!==(row.manual_category||"")||remember.checked||forget.checked);};
        select.addEventListener("change",changed);category.addEventListener("input",changed);
        remember.addEventListener("change",()=>{if(remember.checked)forget.checked=false;changed();});
        forget.addEventListener("change",()=>{if(forget.checked)remember.checked=false;changed();});
        cancel.addEventListener("click",()=>{editing=null;render();});
        save.addEventListener("click",async()=>{
          const requestGeneration=generation;
          save.disabled=true;
          for(const node of [select,category,remember,forget,cancel])node.disabled=true;
          try{
            await api("/api/spending/"+encodeURIComponent(row.id)+"/classification",{
              method:"POST",body:JSON.stringify({event_type:select.value||null,category:category.value.trim()||null,
                remember_merchant:remember.checked,forget_merchant:forget.checked})
            });
            if(active&&generation===requestGeneration){editing=null;await load();}
          }catch{
            if(active&&generation===requestGeneration){
              status("Klassificeringen kunde inte sparas.");
              for(const node of [select,category,forget,cancel])node.disabled=false;
              remember.disabled=row.can_learn===false;
              changed();
            }
          }
        });
        controls.append(select,category,rememberLabel,scope,forgetLabel,save,cancel);
      }
      $("spending-rows").append(tr);
    }
    status(rows.length+" bokförda poster. "+rows.filter(r=>r.reconciliation).length+" avstämda, "+unknown+" med okänd typ (ingår inte i nettoutgiften). Täckningen kan vara ofullständig.");
  }
  async function load() {
    if(!active) return;
    const requestGeneration=++generation;
    const selected=$("spending-account").value;
    data=null;editing=null;$("spending-summary").replaceChildren();$("spending-rows").replaceChildren();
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
  $("spending-account").addEventListener("change",()=>{editing=null;render();});
  $("spending-filter").addEventListener("change",()=>{editing=null;render();});
  $("spending-reload").addEventListener("click",load);
  document.addEventListener("finance:spending-updated",load);
})();
