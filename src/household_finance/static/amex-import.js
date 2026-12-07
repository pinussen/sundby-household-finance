"use strict";
(() => {
  const $ = id=>document.getElementById(id);
  if(!$("amex-file"))return;
  let active=false,epoch=0,busy=false,prepared=null;
  const labels={purchase:"Köp",refund:"Retur",fee:"Avgift",interest:"Ränta",card_payment:"Kortfakturabetalning",unknown:"Okänd – granska"};
  const actions={new:"Ny",linked:"Kompletterar befintlig",unchanged:"Redan importerad",conflict:"Möjlig dubblett – kontroll krävs"};
  const status=text=>{$("amex-status").textContent=text;};
  const isPdf=()=>/\.pdf$/i.test($("amex-file").files[0]?.name||"");
  function buttons(){
    $("amex-pdf-options").hidden=!isPdf();
    $("amex-csv-options").hidden=isPdf();
    const account=$("amex-plan-select");
    $("amex-plan-field").hidden=!isPdf()||!$("amex-include-invoice").checked;
    $("amex-plan-label").textContent="En importplan är inte en bekräftelse på betalningskonto.";
    $("amex-preview").disabled=!active||busy||!$("amex-file").files[0]||
      (isPdf()&&$("amex-include-invoice").checked&&!account.value);
    $("amex-commit").disabled=!active||busy||!prepared||!$("amex-confirm").checked;
    for(const id of ["amex-file","amex-date-order","amex-sign","amex-confirm","amex-include-invoice","amex-plan-select"])$(id).disabled=busy;
  }
  function reset(){
    epoch++;busy=false;prepared=null;$("amex-review").hidden=true;$("amex-rows").replaceChildren();
    $("amex-statement").textContent="";$("amex-confirm").checked=false;status("");buttons();
  }
  function cell(row,text){const node=document.createElement("td");node.textContent=text;row.append(node);return node;}
  function pdfHeaders(plan,extra={}){
    return {"Content-Type":"application/pdf","X-Amex-Plan":plan||"",...extra};
  }
  async function preview(){
    if(!active||busy)return;
    const file=$("amex-file").files[0];if(!file)return;
    const pdf=isPdf(),plan=pdf&&$("amex-include-invoice").checked?$("amex-plan-select").value:null;
    reset();const current=epoch;busy=true;buttons();status(pdf?"Läser PDF och kontrollerar totalsummor…":"Läser CSV…");
    try{
      if(file.size>(pdf?5:2)*1024*1024)throw Error("Filen är för stor.");
      let body,data;
      if(pdf){
        data=await api("/api/spending/amex/pdf/preview",{method:"POST",headers:pdfHeaders(plan),body:file});
      }else{
        const csv_text=await file.text();
        if(!active||current!==epoch)return;
        body={csv_text,date_order:$("amex-date-order").value,positive_charges:$("amex-sign").value==="positive"};
        data=await api("/api/spending/amex/preview",{method:"POST",body:JSON.stringify(body)});
      }
      if(!active||current!==epoch)return;
      if(data.preview_token)prepared={pdf,plan,file,body,preview_token:data.preview_token,fingerprint:data.fingerprint};
      for(const row of data.rows){
        const tr=document.createElement("tr");cell(tr,row.date+" · "+row.account);cell(tr,row.merchant);
        cell(tr,money(row.amount_minor));cell(tr,labels[row.type]||"Okänd");
        const decision=cell(tr,actions[row.action]||row.action);
        for(const candidate of row.candidates||[]){
          const detail=document.createElement("small");
          detail.textContent=candidate.date+" · "+candidate.merchant+" · "+money(candidate.amount_minor);
          decision.append(detail);
        }
        $("amex-rows").append(tr);
      }
      if(data.statement){
        const statement=data.statement,invoice=data.invoice;
        const invoiceLabel={not_selected:"Ingen faktura läggs till",linked:"Kompletterar samma faktura i räkningsplanen",
          new:"Ny faktura i vald räkningsplan",unchanged:"Fakturan är redan importerad",
          no_amount_due:"Inget positivt fakturabelopp",conflict:"Möjlig fakturadubblett – importen stoppas"};
        $("amex-statement").textContent="Fakturaperiod "+statement.start+" – "+statement.end+
          ". Saldo "+money(statement.balance_minor)+", förfallodag "+statement.due+
          ". Nya köp "+money(statement.purchases_minor)+". "+(invoiceLabel[invoice.action]||invoice.action)+".";
      }
      $("amex-review").hidden=false;
      const n=data.counts;
      status(n.new+" nya, "+n.linked+" kompletterar befintliga, "+n.unchanged+" redan importerade, "+
        n.conflict+" osäkra."+(prepared?" Kontrollera och godkänn.":" Importen stoppad; inga poster ändras."));
    }catch(error){if(active&&current===epoch)status(error.message||"Filen kunde inte läsas.");}
    finally{if(current===epoch){busy=false;buttons();}}
  }
  async function commit(){
    if(!active||busy||!prepared||!$("amex-confirm").checked)return;
    const current=epoch,p=prepared;busy=true;buttons();status("Importerar…");
    try{
      const data=p.pdf?await api("/api/spending/amex/pdf/commit",{method:"POST",body:p.file,
        headers:pdfHeaders(p.plan,{"X-Amex-Preview":p.preview_token,"X-Amex-Fingerprint":p.fingerprint})})
        :await api("/api/spending/amex/commit",{method:"POST",body:JSON.stringify({...p.body,
          preview_token:p.preview_token,fingerprint:p.fingerprint})});
      if(!active||current!==epoch)return;
      reset();$("amex-file").value="";buttons();
      status(data.inserted+" nya, "+data.linked+" kompletterade, "+data.unchanged+" redan importerade.");
      document.dispatchEvent(new Event("finance:spending-updated"));
      if(p.pdf&&p.plan){try{await refresh();}catch{}}
    }catch(error){if(active&&current===epoch)status(error.message||"Importen misslyckades.");}
    finally{if(current===epoch){busy=false;buttons();}}
  }
  for(const id of ["amex-file","amex-date-order","amex-sign","amex-include-invoice"])$(id).addEventListener("change",reset);
  $("amex-plan-select").addEventListener("change",reset);
  $("amex-confirm").addEventListener("change",buttons);
  $("amex-preview").addEventListener("click",preview);
  $("amex-commit").addEventListener("click",commit);
  document.addEventListener("finance:signed-in",()=>{active=true;buttons();});
  document.addEventListener("finance:signed-out",()=>{active=false;$("amex-file").value="";reset();});
  buttons();
})();
