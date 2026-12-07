"use strict";
(() => {
  const $ = id => document.getElementById(id);
  if (!$("reconcile-preview")) return;
  let generation=0, active=false, report=null, plan=null, busy=false;
  const selected=new Map();
  const statusLabels={matched_payment:"Betalningsförslag",matched_invoice:"Fakturaförslag",
    needs_review:"Behöver granskas",unmatched:"Ingen matchning",already_imported:"Redan avstämd"};
  const evidenceLabels={reference:"Referens, belopp och datum",recipient_date:"Mottagare, belopp och datum",
    recipient_nordea:"Nordea: kontoprefix och känd mottagarvariant, belopp och datum",
    recipient_bankgiro:"Mottagare med bankgirovariant, belopp och datum",
    recipient_truncated:"Avkortad Amex-mottagare, belopp och datum – kontrollera suffix",
    amount_date:"Belopp och datum – kontrollera mottagaren själv",candidate_review:"Manuell kontroll",
    no_safe_candidate:"Ingen säker valmöjlighet",possible_duplicate:"Möjlig dubbelbokning",
    other_bank:"Betalningsuppdraget hör till annan bank",
    review_booked_draft:"Senast avläst som osignerat. Kontrollera den bokförda dragningen och välj kopplingen manuellt.",
    unsigned_order:"Betalningsuppdraget saknar bekräftad betalningsstatus",
    untrusted_order:"Betalningsuppdragets underlag behöver granskas",
    reference_conflict:"Referenserna motsäger varandra",
    different_loan:"Olika lånenummer",
    linked_invoice_missing:"Den länkade fakturan saknas",
    linked_invoice_review:"Den länkade fakturan behöver granskas",
    linked_invoice_conflict:"Den länkade fakturans belopp eller referens avviker",
    invoice_link_review:"Betalningsuppdraget matchar men fakturakopplingen behöver bekräftas",
    multiple_plausible_orders:"Flera betalningsuppdrag kan vara samma dragning",
    booking_date_or_status:"Datum eller betalningsstatus kräver granskning",
    same_payment_draft:"Kontrollera att utkastet och det redan avstämda uppdraget avser samma betalning.",
    existing_booking_order:"Dragningen är redan kopplad till en faktura. Kontrollera om betalningsuppdraget hör till samma dragning.",
    existing_booking_invoice:"Redan avstämd dragning kan kompletteras med faktura",
    booking_in_other_plan:"Den här bankdragningen är redan registrerad i en annan plan",
    existing_booking:"Tidigare bokning",future_booking:"Framtida bokningsdatum",
    multiple_bookings:"Flera banktransaktioner kan gälla samma post",already_settled:"Redan kopplad",uncertain:"Osäker"};
  const sourceNames={seb:"SEB",nordea:"Nordea",kivra:"Kivra"};
  const status=text=>{$("reconcile-status").textContent=text;};
  function el(tag,text,parent) {
    const node=document.createElement(tag);node.textContent=text;
    if(parent)parent.append(node);return node;
  }
  function updateButtons(){
    $("reconcile-preview").disabled=busy || !active || !$("account").value;
    $("reconcile-days").disabled=busy;
    $("reconcile-commit").disabled=busy || !report?.preview_id || !selected.size;
    $("reconcile-commit").textContent="Godkänn valda kopplingar ("+selected.size+")";
    $("reconcile-select-suggested").disabled=busy || !report?.preview_id;
    $("reconcile-clear").disabled=busy || !selected.size;
    for(const node of $("reconcile-rows").querySelectorAll("select"))node.disabled=busy;
  }
  function reset(){
    generation++;report=null;plan=null;selected.clear();busy=false;
    $("reconcile-review").hidden=true;$("reconcile-rows").replaceChildren();
    $("reconcile-summary").textContent="";status("");updateButtons();
  }
  function brief(target){
    const kind=target.record_type==="payment"?"Betalning":"Faktura";
    return kind+" · "+(sourceNames[target.source]||target.source)+" · "+(target.counterparty||"Okänd mottagare")
      +" · "+(target.bank_payment_date||target.invoice_due_date||"Datum okänt");
  }
  function showTarget(parent,target){
    el("div",brief(target),parent);
    el("small",money(target.amount_minor)+(target.reference?" · Referens "+target.reference:" · Ingen referens"),parent);
    if(target.plan_alias)el("small","Importplan: "+target.plan_alias,parent);
    const states={unknown:"Okänd",not_scheduled:"Ej inlagd",draft:"Ej signerad",scheduled:"Inlagd",booked:"Bokförd",failed:"Misslyckad",cancelled:"Makulerad"};
    if(target.payment_state)el("small","Avläst betalningsstatus: "+(states[target.payment_state]||target.payment_state)+(target.status_original?" ("+target.status_original+")":""),parent);
    if(target.blocked_reason)el("small",evidenceLabels[target.blocked_reason]||"Kopplingen är blockerad",parent);
  }
  function render(){
    $("reconcile-rows").replaceChildren();
    if(!report)return;
    const mode=$("reconcile-filter").value;
    for(const row of report.rows){
      if(mode==="action"&&!["matched_invoice","matched_payment","needs_review"].includes(row.status))continue;
      if(mode==="needs_review"&&row.status!=="needs_review")continue;
      const tr=document.createElement("tr"),tx=row.transaction;
      const left=el("td","",tr);
      el("strong",tx.counterparty||"Okänd mottagare",left);
      el("small",tx.booked_date+" · "+money(tx.amount_minor),left);
      el("small",tx.reference?"Referens "+tx.reference:"Ingen säker referens",left);
      const middle=el("td","",tr),badge=el("span",statusLabels[row.status]||"Okänd",middle);
      badge.className="badge "+(row.status.startsWith("matched_")?"done":row.status==="needs_review"?"action":"");
      el("small",evidenceLabels[row.reason]||"Kontrollera uppgifterna",middle);
      if(row.linked?.length){
        const links=el("details","",middle);
        el("summary","Redan kopplad till ("+row.linked.length+")",links);
        for(const target of row.linked)showTarget(links,target);
      }
      const choice=selected.get(row.index);
      const chosen=row.choices.find(x=>x.index===choice);
      const visibleChoice=chosen||(row.choices.length===1?row.choices[0]:null);
      if(visibleChoice){
        for(const target of visibleChoice.matches)showTarget(middle,target);
        el("small",evidenceLabels[visibleChoice.evidence]||"",middle);
      }else if(row.candidates.length){
        const details=el("details","",middle);
        el("summary",row.candidates.length+" närliggande poster",details);
        for(const target of row.candidates)showTarget(details,target);
      }else if(!row.linked?.length)el("small","Inga närliggande poster.",middle);
      if(row.candidates_truncated)el("small","Fler kandidater finns; välj kortare historik eller granska separat.",middle);
      const right=el("td","",tr);
      if(row.choices.length&&report.preview_id){
        const select=el("select","",right);
        select.setAttribute("aria-label","Koppling för "+(tx.counterparty||"transaktion")+" "+tx.booked_date);
        const skip=el("option","Hoppa över",select);skip.value="";
        for(const item of row.choices){
          const label=(item.evidence==="same_payment_draft"?"Samma betalning · ":"")+item.matches.map(brief).join(" + ");
          const opt=el("option",label,select);opt.value=String(item.index);
        }
        select.value=choice===undefined?"":String(choice);
        select.addEventListener("change",()=>{
          if(select.value==="")selected.delete(row.index);else selected.set(row.index,Number(select.value));
          render();
        });
      }else el("small","Ingen koppling väljs.",right);
      $("reconcile-rows").append(tr);
    }
    if(!$("reconcile-rows").children.length){
      const tr=document.createElement("tr");el("td","Inga rader i det här urvalet.",tr).colSpan=3;$("reconcile-rows").append(tr);
    }
    updateButtons();
  }
  async function preview(){
    if(busy||!active||!$("account").value)return;
    reset();plan=$("account").value;
    const epoch=generation;busy=true;updateButtons();status("Hämtar bokförda banktransaktioner…");
    try{
      const data=await api("/api/bank-reconcile/preview",{method:"POST",
        body:JSON.stringify({account_id:plan,days:Number($("reconcile-days").value)})});
      if(!active||epoch!==generation||plan!==$("account").value)return;
      report=data;$("reconcile-review").hidden=false;
      const k=data.counts;
      $("reconcile-summary").textContent=(sourceNames[data.bank]||data.bank)+" · "+data.from+"–"+data.to+
        " · "+(k.matched_payment+k.matched_invoice)+" förslag, "+k.needs_review+" osäkra, "+k.unmatched+
        " utan matchning, "+k.already_imported+" redan avstämda, "+k.ignored_incoming+" inkommande ignorerade.";
      status("Granska uppgifterna och välj vilka kopplingar du godkänner.");render();
    }catch(error){if(active&&epoch===generation)status(error.message||"Avstämningen kunde inte hämtas.");}
    finally{if(epoch===generation){busy=false;updateButtons();}}
  }
  async function commit(){
    if(busy||!report?.preview_id||!selected.size||plan!==$("account").value)return;
    const epoch=generation, account_id=plan, preview_id=report.preview_id;
    const selections=[...selected].map(([row,choice])=>({row,choice}));
    busy=true;updateButtons();status("Sparar godkända kopplingar…");
    try{
      const result=await api("/api/bank-reconcile/commit",{method:"POST",
        body:JSON.stringify({account_id,preview_id,selections})});
      if(!active||epoch!==generation)return;
      reset();
      try{await refresh();}catch{}
      if(active&&$("account").value===account_id)status(result.imported+" kopplingar sparade. Hämta nya matchningar för att fortsätta.");
    }catch(error){if(active&&epoch===generation)status(error.message||"Kopplingarna kunde inte sparas.");}
    finally{if(epoch===generation){busy=false;updateButtons();}}
  }
  document.addEventListener("finance:signed-in",()=>{active=true;updateButtons();});
  document.addEventListener("finance:signed-out",()=>{active=false;reset();});
  document.addEventListener("finance:account",reset);
  $("reconcile-days").addEventListener("change",reset);
  $("reconcile-preview").addEventListener("click",preview);
  $("reconcile-commit").addEventListener("click",commit);
  $("reconcile-filter").addEventListener("change",render);
  $("reconcile-select-suggested").addEventListener("click",()=>{
    if(!report||busy)return;
    for(const row of report.rows)if(row.status.startsWith("matched_")&&row.choices.length===1)
      selected.set(row.index,row.choices[0].index);
    render();
  });
  $("reconcile-clear").addEventListener("click",()=>{selected.clear();render();});
  updateButtons();
})();
