"use strict";
(()=>{
 const $=id=>document.getElementById(id);
 if(!$("household-status"))return;
 let active=false,epoch=0;
 const ns="http://www.w3.org/2000/svg";
 function svg(tag,attrs){const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));return n;}
 function element(tag,text,parent){const n=document.createElement(tag);n.textContent=text;if(parent)parent.append(n);return n;}
 function clear(){
   epoch++;
   for(const id of ["status-observed","status-scheduled","status-paid"])$(id).textContent="—";
   for(const id of ["status-sparkline","status-banks","status-bill-note","status-chart-note","status-bank-note"])$(id).replaceChildren();
   $("status-sparkline").removeAttribute("title");
   $("status-strip-message").hidden=true;$("status-strip-message").textContent="";
 }
 function renderChart(history,today){
   const host=$("status-sparkline");host.replaceChildren();
   const points=history.points||[],valid=points.filter(p=>p.amount_minor!=null);
   if(!valid.length){element("small","Saldo saknas",host);
     $("status-chart-note").textContent="Inget känt saldo för hela urvalet. Se Ekonomi för individuella konton.";
     host.title=$("status-chart-note").textContent;return;}
   const amounts=valid.map(p=>BigInt(p.amount_minor)),min=amounts.reduce((a,b)=>a<b?a:b),max=amounts.reduce((a,b)=>a>b?a:b);
   const x=i=>8+i*304/Math.max(1,points.length-1),y=v=>max===min?40:70-Number((BigInt(v)-min)*60n/(max-min));
   const chart=svg("svg",{viewBox:"0 0 320 80",role:"img","aria-label":"Saldohistorik och prognos"});
   const pivot=points.findIndex(p=>p.date===today);
   if(pivot>=0)chart.append(svg("line",{x1:x(pivot),x2:x(pivot),y1:4,y2:76,class:"status-today"}));
   for(const [i,p] of points.entries()){
     if(p.amount_minor==null)continue;
     const prior=points[i-1];
     if(prior?.amount_minor!=null)chart.append(svg("line",{x1:x(i-1),x2:x(i),y1:y(prior.amount_minor),y2:y(p.amount_minor),
       class:p.kind==="forecast"?"line status-forecast":"line",...(p.kind==="forecast"||p.kind==="reconstructed"||prior.kind==="reconstructed"?{"stroke-dasharray":"4 3"}:{})}));
     if(p.kind==="observed"){const dot=svg("circle",{cx:x(i),cy:y(p.amount_minor),r:2.5,class:"status-dot"});
       const title=svg("title",{});title.textContent=p.date+" · "+money(p.amount_minor);dot.append(title);chart.append(dot);}
   }
   host.append(chart);
   $("status-chart-note").textContent=(history.accounts<history.total_accounts?history.accounts+" av "+history.total_accounts+" konton · ":"")+history.scope+
      (points.some(p=>p.kind==="forecast")?" · 30 dagar framåt":" · Prognosunderlag saknas");
   host.title=$("status-chart-note").textContent;
 }
 function render(data){
   const c=data.counts;
   for(const key of ["observed","scheduled","paid"])$("status-"+key).textContent=String(c[key]);
   $("status-bill-note").textContent=c.action+" att kontrollera · "+c.unassigned+" utan känt betalningskonto";
   renderChart(data.history,data.today);
   const host=$("status-banks");host.replaceChildren();
   $("status-bank-note").textContent="";
   if(data.banks===null){element("p","Bankstatus tillfälligt otillgänglig.",host);return;}
   if(!data.banks.length){element("small","Inga sparade bankmedgivanden.",host);return;}
   for(const bank of data.banks){
     const row=element("div","",host);row.className="status-bank";
     const expires=Date.parse(bank.valid_until),now=Date.now(),days=Math.ceil((expires-now)/86400000);
     element("strong",bank.bank==="seb"?"SEB":"Nordea",row);
     const badge=element("span",!Number.isFinite(expires)?"Okänt":expires<=now?"Förnya nu":days+" d kvar",row);
     badge.className="badge "+(!Number.isFinite(expires)||days<=2?"action":days<=4?"waiting":"done");
     element("small","Synk: "+(bank.last_sync_on||"saknas")+(bank.last_sync_error?" · senaste försök misslyckades":"")+
       (!bank.auto_sync?" · pausad":""),row);
   }
 }
 async function load(){
   if(!active)return;
   const n=++epoch;
   try{const data=await api("/api/status-summary");if(active&&n===epoch){render(data);$("status-strip-message").hidden=true;}}
   catch{if(active&&n===epoch){clear();$("status-strip-message").textContent="Sammanfattningen kunde inte hämtas."; $("status-strip-message").hidden=false;}}
 }
 document.addEventListener("finance:signed-in",()=>{active=true;$("banner-status").hidden=false;});
 document.addEventListener("finance:signed-out",()=>{active=false;$("banner-status").hidden=true;clear();});
 document.addEventListener("finance:overview-updated",load);
 document.addEventListener("finance:spending-updated",load);
})();
