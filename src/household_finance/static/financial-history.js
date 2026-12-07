"use strict";
(()=>{
  const $=id=>document.getElementById(id);
  if(!$("history-days"))return;
  let active=false,epoch=0,data=null;
  const NS="http://www.w3.org/2000/svg";
  function node(tag,attrs={},text){
    const n=document.createElementNS(NS,tag);
    for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));
    if(text!==undefined)n.textContent=text;
    return n;
  }
  function html(tag,text,parent){
    const n=document.createElement(tag);n.textContent=text;if(parent)parent.append(n);return n;
  }
  function chart(points,host=$("history-chart"),description="Historik och preliminär saldoprognos",showToday=true){
    host.replaceChildren();
    const known=points.filter(p=>p.amount_minor!==null&&p.amount_minor!==undefined);
    if(!known.length){html("p","Saldo saknas för den valda visningen. Synka bankkontona för att börja samla historik.",host);return;}
    const vals=known.map(p=>BigInt(p.amount_minor));
    const lo=vals.reduce((a,b)=>a<b?a:b),hi=vals.reduce((a,b)=>a>b?a:b),span=hi-lo||1n;
    const x=i=>i*1000/Math.max(1,points.length-1);
    const y=v=>hi===lo?115:205-Number((BigInt(v)-lo)*180n/span);
    const svg=node("svg",{viewBox:"0 0 1000 230",role:"img","aria-label":description});
    for(const line of [25,115,205])svg.append(node("line",{x1:0,x2:1000,y1:line,y2:line,class:"gridline"}));
    for(let i=0;i<points.length;i++){
      const p=points[i];if(p.amount_minor===null)continue;
      if(i&&points[i-1].amount_minor!==null){
        const prev=points[i-1];
        svg.append(node("line",{x1:x(i-1),x2:x(i),y1:y(prev.amount_minor),y2:y(p.amount_minor),
          class:p.kind==="forecast"?"line forecast-line":"line",...(p.kind==="forecast"?{"stroke-dasharray":"8 5"}:p.kind==="reconstructed"||prev.kind==="reconstructed"?{"stroke-dasharray":"3 5"}:{})}));
      }
      if(p.kind==="observed"){
        const dot=node("circle",{cx:x(i),cy:y(p.amount_minor),r:3,class:"observed-point"});
        dot.append(node("title",{},p.date+" · "+money(p.amount_minor)));svg.append(dot);
      }
    }
    const todayIndex=points.findIndex(p=>p.date===data.to);
    if(showToday&&todayIndex>=0){
      svg.append(node("line",{x1:x(todayIndex),x2:x(todayIndex),y1:10,y2:210,class:"today-line"}));
      svg.append(node("text",{x:x(todayIndex)-5,y:12,"text-anchor":"end",class:"timeline-label"},"Idag"));
    }
    host.append(svg);
    const labels=html("div","",host);labels.className="chart-labels";
    html("span",points[0].date+" · lägst "+money(lo),labels);
    html("span",points.at(-1).date+" · högst "+money(hi),labels);
  }
  let auditGeneration=0, offset=0;
  function resetAudit(){
    auditGeneration++;
    offset=0;
    $("flow-details-rows").replaceChildren();
    $("flow-page-status").textContent="";
    $("flow-prev").disabled=$("flow-next").disabled=true;
  }
  async function loadAudit(){
    const generation=++auditGeneration;
    if(!active||!data||!$("flow-transactions").open)return;
    const account=$("history-account").value;
    const adjusted=account==="all"&&$("history-flow-mode").value==="adjusted";
    const params=new URLSearchParams({days:$("history-days").value,month:$("flow-month").value,match_filter:$("flow-filter").value,offset});
    if(account!=="all")params.set("account_id",account);
    const body=$("flow-details-rows");
    body.replaceChildren();
    $("flow-page-status").textContent="Hämtar transaktioner…";
    $("flow-prev").disabled=$("flow-next").disabled=true;
    try{
      const result=await api("/api/financial-history/transactions?"+params);
      if(generation!==auditGeneration)return;
      for(const row of result.rows){
        const tr=html("tr","",body);
        for(const text of [row.date,row.account,row.merchant,money(row.amount_minor)])html("td",text,tr);
        const notes=[];
        if(row.peer)notes.push("Par med "+row.peer.account+" · "+row.peer.date+" · "+row.peer.merchant+" · "+money(row.peer.amount_minor));
        else if(row.event_type==="transfer")notes.push("Överföring utan entydigt par");
        if(row.settlement){
          const m=row.settlement;
          notes.push([m.invoice&&"Faktura",m.payment&&"Betalningsuppdrag",m.counterparty,m.plan,m.due_date&&"Förfaller "+m.due_date,m.reference&&"Ref "+m.reference].filter(Boolean).join(" · "));
        }
        if(row.shared_reference)notes.push("Samma bankreferens, datum och belopp på flera konton");
        html("td",notes.join(" / ")||"Ingen koppling",tr);
        html("td",adjusted&&row.peer?"Nej · intern överföring":"Ja",tr);
      }
      $("flow-page-status").textContent=result.total?(offset+1)+"–"+(offset+result.rows.length)+" av "+result.total+" transaktioner":"Inga transaktioner i urvalet.";
      $("flow-prev").disabled=offset===0;
      $("flow-next").disabled=offset+result.rows.length>=result.total;
    }catch(error){
      if(generation===auditGeneration)$("flow-page-status").textContent=error.message||"Transaktionerna kunde inte hämtas.";
    }
  }
  $("flow-transactions").addEventListener("toggle",loadAudit);
  $("flow-month").addEventListener("change",()=>{offset=0;loadAudit();});
  $("flow-filter").addEventListener("change",()=>{offset=0;loadAudit();});
  $("flow-prev").addEventListener("click",()=>{offset=Math.max(0,offset-50);loadAudit();});
  $("flow-next").addEventListener("click",()=>{offset+=50;loadAudit();});
  function flows(){
    const host=$("history-flows"),body=$("history-flow-rows");
    host.replaceChildren();body.replaceChildren();
    const account=data.accounts.find(a=>a.id===$("history-account").value);
    const adjusted=!account&&$("history-flow-mode").value==="adjusted";
    $("history-flow-mode").disabled=Boolean(account);
    const months=(account?account.months:data.months)||[];
    const month=$("flow-month"), previouslySelected=month.value;
    month.replaceChildren(new Option("Hela perioden",""));
    for(const m of months)month.append(new Option(m.month,m.month));
    if(months.some(m=>m.month===previouslySelected))month.value=previouslySelected;
    resetAudit();loadAudit();
    const valuesFor=m=>[BigInt(m.incoming_minor)-(adjusted?BigInt(m.paired_in_minor||0):0n),
                       BigInt(m.outgoing_minor)-(adjusted?BigInt(m.paired_out_minor||0):0n)];
    $("history-flow-note").textContent=account?"Visar det valda kontots faktiska flöden inklusive överföringar.":
      (data.paired_transfer_count||0)+" entydiga par av klassificerade överföringar. "+(adjusted?"De parade beloppen har räknats bort.":"Alla belopp visas brutto.")+
      (data.shared_reference_groups?" "+data.shared_reference_groups+" grupper med samma källreferens, belopp och datum på olika konton – möjliga dubbletter, inte borttagna.":"");
    if(!months.length){html("p","Inga importerade banktransaktioner under perioden.",host);return;}
    const values=months.flatMap(valuesFor);
    const max=values.reduce((a,b)=>a>b?a:b,1n),n=months.length;
    const width=Math.max(500,n*80),svg=node("svg",{viewBox:"0 0 "+width+" 210",role:"img","aria-label":"Inbetalningar och utbetalningar per månad"});
    svg.append(node("line",{x1:0,x2:width,y1:100,y2:100,class:"gridline"}));
    for(const [i,m] of months.entries()){
      const [incoming,outgoing]=valuesFor(m);
      const x=(i+.5)*width/n,inc=Number(incoming*85n/max),out=Number(outgoing*85n/max);
      const a=node("rect",{x:x-14,y:100-inc,width:28,height:inc,class:"flow-in"});
      const b=node("rect",{x:x-14,y:100,width:28,height:out,class:"flow-out"});
      a.append(node("title",{},m.month+" in "+money(incoming)));
      b.append(node("title",{},m.month+" ut "+money(outgoing)));
      svg.append(a,b,node("text",{x,y:202,"text-anchor":"middle",class:"flow-label"},m.month));
      const tr=html("tr","",body);
      for(const value of [m.month,money(incoming),money(outgoing),
        money(incoming-outgoing),
        money(m.paired_in_minor||0)+" / "+money(m.paired_out_minor||0),
        money(m.unknown_in_minor)+" / "+money(m.unknown_out_minor)])html("td",value,tr);
    }
    host.append(svg);
    html("p","Inbetalningar ovanför linjen · Utbetalningar nedanför",host).className="small muted";
  }
  function render(){
    if(!data)return;
    const account=data.accounts.find(a=>a.id===$("history-account").value);
    $("history-balance-title").textContent=account?"Bokfört saldo · "+account.label:"Samlade bokförda saldon";
    const history=account?account.points:data.total;
    const future=account?account.forecast:data.forecast;
    chart([...history,...(future||[])]);
    const subset=data.forecast_subset;
    const showSubset=!account&&subset?.account_ids?.length>0&&subset.account_ids.length<data.accounts.length;
    $("history-subset-panel").hidden=!showSubset;
    $("history-subset-chart").replaceChildren();
    if(showSubset){
      $("history-subset-note").textContent="Endast "+subset.labels.join(", ")+" ("+subset.account_ids.length+" av "+data.accounts.length+" bankkonton). Detta är inte hushållets hela saldo.";
      chart([...subset.points,...subset.forecast],$("history-subset-chart"),"Historik och prognos för namngivna konton");
    }
    const net=(account?account.net_points:data.net_points)||[];
    chart(net,$("history-net-chart"),"Ackumulerad nettoförändring från importerade transaktioner",false);
    chart((data.needs||[]).map(p=>({date:p.date,amount_minor:p.cumulative_outgoing_minor,kind:"forecast"})),
      $("history-needs-chart"),"Ackumulerat känt betalningsbehov för alla planer",false);
    const usable=(future||[]).some(p=>p.amount_minor!==null);
    $("history-forecast-note").textContent=(usable?"Prognos 30 dagar framåt utifrån kända betalningar.":"Prognos saknas: ett aktuellt bokfört saldo och en verifierad räkningsplan behövs för varje konto i urvalet.")+
      (data.unassigned_count?" "+data.unassigned_count+" fakturor saknar betalningskonto och ingår inte i kontoprognosen.":"");
    const body=$("history-balances");body.replaceChildren();
    for(const a of data.accounts){
      const last=[...a.points].reverse().find(p=>p.kind==="observed");
      const tr=html("tr","",body);html("td",a.label,tr);html("td",last?.date||"Okänt",tr);
      html("td",last?money(last.amount_minor):"Okänt",tr).className="number";
    }
    const last=data.total.at(-1),known=last?.covered_accounts||0;
    $("history-status").textContent=data.accounts.length+" bankkonton · "+known+" med känt saldo på sista dagen. "+data.from+"–"+data.to+".";
    flows();
  }
  function clear(){
    epoch++;data=null;resetAudit();$("flow-month").replaceChildren();$("flow-transactions").open=false;
    $("history-subset-panel").hidden=true;
    for(const id of ["history-chart","history-balances","history-flows","history-flow-rows","history-net-chart","history-needs-chart","history-subset-chart","history-subset-note","history-flow-note"])$(id).replaceChildren();
    $("history-account").replaceChildren(new Option("Alla bankkonton","all"));
    $("history-status").textContent="";
    $("history-forecast-note").textContent="";
  }
  async function load(){
    if(!active||$("tab-history").hidden)return;
    resetAudit();
    const n=++epoch;
    $("history-status").textContent="Hämtar historik från lokala bankenunderlag…";
    try{
      const result=await api("/api/financial-history?days="+$("history-days").value);
      if(!active||n!==epoch)return;
      data=result;const sel=$("history-account"),previous=sel.value;
      sel.replaceChildren(new Option("Alla bankkonton","all"));
      for(const a of data.accounts)sel.append(new Option(a.label,a.id));
      if([...sel.options].some(o=>o.value===previous))sel.value=previous;
      render();
    }catch(error){if(active&&n===epoch){clear();$("history-status").textContent=error.message||"Historiken kunde inte hämtas.";}}
  }
  $("history-days").addEventListener("change",load);
  $("history-account").addEventListener("change",render);
  $("history-flow-mode").addEventListener("change",flows);
  document.addEventListener("finance:signed-in",()=>{active=true;load();});
  document.addEventListener("finance:signed-out",()=>{active=false;clear();});
  document.addEventListener("finance:tab-changed",e=>{if(e.detail?.name==="history")load();});
  document.addEventListener("finance:spending-updated",load);
})();
