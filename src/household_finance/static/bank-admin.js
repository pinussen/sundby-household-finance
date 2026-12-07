"use strict";
(()=>{
  const $=id=>document.getElementById(id);
  if(!$("bank-admin-panel"))return;
  const names={seb:"SEB",nordea:"Nordea"};
  let active=false,epoch=0,busy=false,data=null,authorization=null,moveDraft=null;
  const say=text=>{$("bank-admin-status").textContent=text;};
  function el(tag,text,parent){
    const node=document.createElement(tag);node.textContent=text;
    if(parent)parent.append(node);return node;
  }
  function button(parent,text,action,quiet=false){
    const b=el("button",text,parent);b.type="button";
    if(quiet)b.className="quiet";
    b.addEventListener("click",action);return b;
  }
  function option(select,value,text){const o=el("option",text,select);o.value=value;}
  function closeAuth(){
    authorization=null;$("bank-admin-auth").hidden=true;
    $("bank-admin-auth-link").removeAttribute("href");$("bank-admin-callback").value="";
  }
  function controls(){
    for(const node of $("bank-admin-panel").querySelectorAll("button,select,input"))node.disabled=busy||node.dataset.blocked==="true";
    $("plan-move-preview").disabled=busy||!$("plan-move-from").value||!$("plan-move-source").value||!$("plan-move-to").value||$("plan-move-from").value===$("plan-move-to").value;
    $("plan-move-commit").disabled=busy||!moveDraft||!$("plan-move-confirm").checked;
  }
  function clearMove(){
    moveDraft=null;$("plan-move-review").hidden=true;
    $("plan-move-summary").textContent="";$("plan-move-blockers").replaceChildren();$("plan-move-rows").replaceChildren();
    $("plan-move-confirm").checked=false;
  }
  function moveSelectors(){
    clearMove();
    for(const id of ["plan-move-from","plan-move-to"]){
      const select=$(id),prior=select.value;
      select.replaceChildren();option(select,"","Välj plan");
      for(const p of data.plans||[])option(select,p.id,p.alias);
      if([...select.options].some(o=>o.value===prior))select.value=prior;
    }
    const source=$("plan-move-source"),prior=source.value;
    source.replaceChildren();option(source,"","Välj källa");
    for(const [key,name] of Object.entries({...names,kivra:"Kivra"}))option(source,key,name);
    if([...source.options].some(o=>o.value===prior))source.value=prior;
  }
  const moveErrors={
    PLAN_MOVE_TARGET_HAS_SOURCE:"Målplanen har redan uppgifter från samma källa. Avstäm befintliga poster innan flytt.",
    PLAN_MOVE_WRONG_BANK:"Målplanen är kopplad till en annan bank.",
    PLAN_MOVE_BOOKED_OTHER_ACCOUNT:"En bokförd betalning hör inte till målplanens verifierade bankkonto.",
    PLAN_MOVE_EXTERNAL_LINK:"En länkad post blir kvar i en annan plan eller källa. Flytten skulle bryta en koppling.",
    PLAN_MOVE_RECORD_REVIEW:"En post saknar säker identitet eller har motstridiga observationer.",
    PLAN_MOVE_ID_CONFLICT:"En post kolliderar med en befintlig identitet.",
    PLAN_MOVE_POSSIBLE_DUPLICATE:"Möjlig fakturadubblett finns i målplanen.",
    PLAN_MOVE_TARGET_HAS_KEYS:"Målplanen har redan en aktiv webbläsarkoppling för källan.",
    PLAN_MOVE_PENDING_DRAFTS:"Hantera väntande webbläsarimporter för källan först.",
    PLAN_MOVE_MIXED_BOOKINGS:"En tidigare bokföringsimport innehåller både poster som ska flyttas och poster som ska vara kvar.",
    PLAN_MOVE_MULTIPLE_SOURCE_ACCOUNTS:"Källan innehåller flera olika kontoomfattningar. Flytten behöver delas upp.",
    PLAN_MOVE_EXTERNAL_MATCH_MEMORY:"En post har en källöverskridande eller okänd matchningshistorik.",
    PLAN_MOVE_MATCH_CONFLICT:"Matchningshistoriken kolliderar med målplanen.",
    PLAN_MOVE_NOTHING:"Det finns inga uppgifter eller aktiva kopplingar att flytta."
  };
  function previewMove(){
    clearMove();
    const body={source_plan_id:$("plan-move-from").value,target_plan_id:$("plan-move-to").value,source:$("plan-move-source").value};
    if(!body.source_plan_id||!body.target_plan_id||!body.source||body.source_plan_id===body.target_plan_id)return;
    action("plan-move/preview",body,result=>{
      $("plan-move-review").hidden=false;
      $("plan-move-summary").textContent=result.source_plan+" → "+result.target_plan+": "+result.records.length+" poster, "+result.edge_connections+" aktiva webbläsarkopplingar. "+
        (result.balance_bound?"Målplanen har en bankkoppling för källan.":"Ingen verifierad saldokoppling för källan i målplanen.")+" "+
        (result.connection_names.length?"Kopplingar: "+result.connection_names.join(", ")+".":"");
      for(const code of result.blockers)el("li",moveErrors[code]||"Flytten kräver ytterligare granskning ("+code+").",$("plan-move-blockers"));
      for(const item of result.records){
        const tr=el("tr","",$("plan-move-rows"));
        el("td",(item.record_type==="invoice"?"Faktura":item.record_type==="payment"?"Betalning":item.record_type==="booked_transaction"?"Bokförd betalning":item.record_type)+" · "+(item.counterparty||"Okänd mottagare"),tr);
        el("td",item.date||"Okänt",tr);
        el("td",money(item.amount_minor),tr).className="number";
        el("td",(item.linked?"Länkad · ":"")+({scheduled:"Inlagd",booked:"Bokförd",unknown:"Okänd status",not_scheduled:"Ej inlagd"}[item.payment_state]||item.payment_state||"—"),tr);
      }
      if(result.preview_token)moveDraft={...body,fingerprint:result.fingerprint,preview_token:result.preview_token};
      $("plan-move-confirm").closest("label").hidden=!moveDraft;
      $("plan-move-commit").hidden=!moveDraft;
      say(moveDraft?"Granska flytten innan du godkänner.":"Flytten är blockerad. Inga uppgifter har ändrats.");
    });
  }
  function clear(){
    epoch++;busy=false;data=null;closeAuth();$("bank-admin-banks").replaceChildren();$("plan-admin-list").replaceChildren();$("new-alias").value="";clearMove();
    $("bank-admin-content").hidden=true;say("");controls();
  }
  const time=value=>value?new Date(value).toLocaleString("sv-SE",{timeZone:"Europe/Stockholm"}):"—";
  function reportText(bank,result){
    if(result.retry_not_before&&(result.result==="BANKING_SYNC_DEFERRED"||result.error==="ENABLE_BANKING_HTTP_429"))
      return names[bank]+": Anropsgräns nådd. Tidigast nytt försök "+time(result.retry_not_before)+".";
    if(result.result==="BANKING_SYNC_SKIPPED")return names[bank]+": Autosynk pausad.";
    if(result.error)return names[bank]+": "+(result.error==="BANKING_SESSION_EXPIRED"?"Medgivandet har gått ut.":result.error==="ENABLE_BANKING_HTTP_429"?"Anropsgräns nådd.":result.error);
    return names[bank]+": "+(result.inserted||0)+" nya, "+(result.updated||0)+" uppdaterade, "+
      (result.unchanged||0)+" oförändrade; "+(result.balance_accounts||0)+" saldokonton.";
  }
  async function load(keepMessage=false){
    if(!active)return;
    const generation=++epoch;
    busy=true;controls();
    if(!keepMessage)say("Hämtar bankstatus…");
    try{
      const result=await api("/api/bank-admin");
      if(!active||generation!==epoch)return;
      data=result;render();if(!keepMessage)say("");
    }catch(error){
      if(active&&generation===epoch){
        data=null;$("bank-admin-content").hidden=true;$("bank-admin-banks").replaceChildren();$("plan-admin-list").replaceChildren();closeAuth();
        say(error.message||"Bankstatus kunde inte hämtas.");
      }
    }finally{if(generation===epoch){busy=false;controls();}}
  }
  async function action(path,body,done){
    if(busy||!active)return;
    const generation=epoch;busy=true;controls();say("Utför åtgärd…");
    try{
      const result=await api("/api/bank-admin/"+path,{method:"POST",body:JSON.stringify(body||{})});
      if(!active||generation!==epoch)return;
      if(done)await done(result);
      else{say("Sparat.");await load(true);}
    }catch(error){if(active&&generation===epoch)say(error.message||"Åtgärden misslyckades.");}
    finally{if(generation===epoch){busy=false;controls();}}
  }
  function sync(bank){
    return action(bank+"/sync",{},async result=>{
      say(Object.entries(result.banks).map(([name,value])=>reportText(name,value)).join(" · "));
      await load(true);
      try{await refresh();}catch{}
      document.dispatchEvent(new Event("finance:spending-updated"));
    });
  }
  function authorize(bank){
    closeAuth();
    return action(bank+"/authorize",{},result=>{
      authorization=bank;
      const link=$("bank-admin-auth-link");
      const url=new URL(result.url);
      if(url.protocol!=="https:"||!["auth.enablebanking.com","tilisy.enablebanking.com"].includes(url.host)||url.username||url.password)
        throw Error("Bankens länk kunde inte verifieras.");
      link.href=url.href;
      $("bank-admin-auth-title").textContent="Anslut eller förnya "+names[bank];
      $("bank-admin-auth").hidden=false;say("Medgivandet måste godkännas av dig i banken.");
    });
  }
  async function plansChanged(){
    say("Räkningsplanen uppdaterad.");
    await load(true);
    if(active){await loadAccounts();await refresh();}
  }
  function renderPlans(){
    const host=$("plan-admin-list");host.replaceChildren();
    for(const plan of data.all_plans||data.plans||[]){
      const row=el("section","",host);row.className="plan-admin-row";
      const head=el("div","",row),title=el("strong",plan.alias,head);
      if(plan.archived)el("small","Arkiverad – endast läsning",head);
      const counts=plan.record_counts||{};
      el("small",(counts.invoice||0)+" fakturaunderlag · "+(counts.payment||0)+" betalningsuppdrag · "+(counts.booked_transaction||0)+" bokförda händelser",head);
      const sources=(plan.sources||[]).map(s=>names[s]||s);
      el("small","Källor: "+(sources.join(", ")||"Inget importerat underlag"),head);
      const linked=(plan.bank_links||[]).map(l=>(names[l.bank]||l.bank)+" "+(l.tail?"•••• "+l.tail:"Lokalt ID "+l.local_id)+(l.active?"":" (saknas i medgivandet)"));
      el("small","Bank: "+(linked.join(", ")||"Ingen saldokoppling"),head);
      el("small","Webbläsare: "+((plan.edge_sources||[]).map(s=>names[s]||s).join(", ")||"Ingen aktiv koppling")+
        (plan.pending_drafts?" · "+plan.pending_drafts+" väntande importer":""),head);
      const controls=el("div","",row);controls.className="sync-actions";
      button(controls,"Byt namn",()=>{
        controls.replaceChildren();const input=el("input","",controls);input.value=plan.alias;input.maxLength=100;
        input.setAttribute("aria-label","Nytt namn för "+plan.alias);
        button(controls,"Spara",()=>{const alias=input.value.trim();if(alias&&alias!==plan.alias)action("plans/"+plan.id+"/rename",{alias},plansChanged);else renderPlans();});
        button(controls,"Avbryt",renderPlans,true);input.focus();
      },true);
      if(plan.archived){
        button(controls,"Visa historik",()=>{if(typeof viewArchivedPlan==="function")viewArchivedPlan(plan.id);},true);
        button(controls,"Återställ",()=>action("plans/"+plan.id+"/archive",{archived:false},plansChanged));
      }else{
        const archive=button(controls,"Arkivera",()=>{
          if(window.confirm("Arkivera "+plan.alias+"? Planen döljs från den aktiva översikten. Alla importerade poster sparas, men eventuell kvarvarande betalningsskyldighet visas inte förrän planen återställs."))
            action("plans/"+plan.id+"/archive",{archived:true},plansChanged);
        },true);
        if(plan.can_archive===false){archive.dataset.blocked="true";archive.disabled=true;el("small",plan.cross_plan_links?"Planen har avstämningar mot en annan plan och kan inte arkiveras ännu.":"Ta först bort kopplingar och hantera väntande importer.",controls);}
      }
    }
  }
  function render(){
    $("bank-admin-content").hidden=false;renderPlans();moveSelectors();
    const container=$("bank-admin-banks");container.replaceChildren();
    for(const bank of ["seb","nordea"]){
      const value=data.banks[bank];
      const section=el("section","",container);section.className="bank-admin-bank";
      const head=el("div","",section);head.className="section-heading";
      el("h3",names[bank],head);
      const badge=el("span",value.connected?"Ansluten":value.valid_until?"Medgivandet har gått ut":"Inte ansluten",head);
      badge.className="badge "+(value.connected?"done":"action");
      el("p","Giltig till: "+time(value.valid_until)+" · Senast lyckad synk: "+(value.last_sync_on||"—"),section).className="small";
      if(value.last_sync_result)el("p",time(value.last_sync_result.at)+" · "+reportText(bank,value.last_sync_result),section).className="small";
      const actions=el("div","",section);actions.className="sync-actions";
      button(actions,value.valid_until?"Förnya medgivande":"Anslut bank",()=>authorize(bank));
      if(value.valid_until){
        const manual=button(actions,"Synka nu",()=>sync(bank),true);
        if(value.retry_not_before){
          manual.dataset.blocked="true";manual.disabled=true;
          el("p","Anropsgräns nådd. Tidigast nästa försök "+time(value.retry_not_before)+". Uppdatera listan efter spärrtiden.",section).className="small";
        }
        button(actions,value.auto_sync?"Pausa autosynk":"Aktivera autosynk",()=>action(bank+"/auto",{enabled:!value.auto_sync}),true);
        el("p","Autosynk: "+(value.auto_sync?"Aktiv":"Pausad"),section).className="small";
      }
      if(!value.accounts.length)continue;
      const scroll=el("div","",section);scroll.className="table-scroll";
      const table=el("table","",scroll),thead=el("thead","",table),header=el("tr","",thead);
      for(const name of ["Konto","Räkningsplan / saldokoppling","Åtgärd"])el("th",name,header);
      const tbody=el("tbody","",table);
      for(const account of value.accounts){
        const tr=el("tr","",tbody);
        const label=(account.kind==="card"?"Kort":"Bankkonto")+" · "+(account.tail?"•••• "+account.tail:"Lokalt ID "+account.alias.slice(-6));
        el("td",label+(account.active?"":" (saknas i medgivandet)"),tr);
        const target=el("td","",tr),buttons=el("td","",tr);
        if(account.kind==="card"){
          target.textContent="Korttransaktioner – ingen saldokoppling";
          continue;
        }
        if(account.plan_id){
          target.textContent=data.plans.find(p=>p.id===account.plan_id)?.alias||"Okänd räkningsplan";
          button(buttons,"Ta bort koppling",()=>{
            if(window.confirm("Ta bort saldokopplingen? Äldre saldo och fakturaunderlag bevaras, men inga nya saldon hämtas till planen."))
              action(bank+"/unlink",{account_alias:account.alias,plan_id:account.plan_id});
          },true);
          continue;
        }
        const select=el("select","",target);
        select.setAttribute("aria-label","Räkningsplan för "+label);
        option(select,"","Välj räkningsplan");
        for(const p of data.plans)option(select,p.id,p.alias);
        button(buttons,"Koppla",()=>{
          if(!select.value){say("Välj en räkningsplan först.");return;}
          if(window.confirm("Koppla "+label+" till "+select.selectedOptions[0].textContent+"?"))
            action(bank+"/bind",{account_alias:account.alias,plan_id:select.value});
        },true);
      }
    }
    controls();
  }
  for(const id of ["plan-move-from","plan-move-to","plan-move-source"]){
    $(id).addEventListener("change",()=>{clearMove();controls();});
  }
  $("plan-move-confirm").addEventListener("change",controls);
  $("plan-move-preview").addEventListener("click",previewMove);
  $("plan-move-commit").addEventListener("click",()=>{
    if(!moveDraft||!$("plan-move-confirm").checked)return;
    const draft=moveDraft;
    action("plan-move/commit",draft,async result=>{
      clearMove();say("Flyttad: "+Object.values(result.counts).reduce((a,b)=>a+b,0)+" poster och "+result.edge_connections+" webbläsarkopplingar.");
      await load(true);
      if(active){await loadAccounts();await refresh();}
      document.dispatchEvent(new Event("finance:spending-updated"));
    });
  });
  $("account-form").addEventListener("submit",event=>{
    event.preventDefault();const alias=$("new-alias").value.trim();
    if(alias)action("plans",{alias},async()=>{$("new-alias").value="";await plansChanged();});
  });
  $("bank-admin-reload").addEventListener("click",()=>load());
  $("bank-admin-sync-all").addEventListener("click",()=>sync("all"));
  $("bank-admin-cancel").addEventListener("click",closeAuth);
  $("bank-admin-finish").addEventListener("click",()=>{
    if(!authorization||!$("bank-admin-callback").value)return;
    const bank=authorization,callback_url=$("bank-admin-callback").value.trim();
    $("bank-admin-callback").value="";
    action(bank+"/callback",{callback_url},async()=>{closeAuth();say("Medgivandet sparat.");await load(true);});
  });
  document.addEventListener("finance:signed-in",()=>{active=true;if(!$("tab-connections").hidden)load();});
  document.addEventListener("finance:signed-out",()=>{active=false;clear();});
  document.addEventListener("finance:tab-changed",e=>{if(e.detail?.name==="connections"&&!busy)load();});
})();
