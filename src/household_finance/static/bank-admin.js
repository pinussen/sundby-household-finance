"use strict";
(()=>{
  const $=id=>document.getElementById(id);
  if(!$("bank-admin-panel"))return;
  const names={seb:"SEB",nordea:"Nordea"};
  let active=false,epoch=0,busy=false,data=null,authorization=null;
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
    for(const node of $("bank-admin-panel").querySelectorAll("button,select,input"))node.disabled=busy;
  }
  function clear(){
    epoch++;busy=false;data=null;closeAuth();$("bank-admin-banks").replaceChildren();
    $("bank-admin-content").hidden=true;say("");controls();
  }
  const time=value=>value?new Date(value).toLocaleString("sv-SE",{timeZone:"Europe/Stockholm"}):"—";
  function reportText(bank,result){
    if(result.error)return names[bank]+": "+(result.error==="BANKING_SESSION_EXPIRED"?"Medgivandet har gått ut.":result.error);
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
        data=null;$("bank-admin-content").hidden=true;$("bank-admin-banks").replaceChildren();closeAuth();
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
  function render(){
    $("bank-admin-content").hidden=false;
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
        button(actions,"Synka nu",()=>sync(bank),true);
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
