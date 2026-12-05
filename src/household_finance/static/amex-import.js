"use strict";
(() => {
  const $ = id=>document.getElementById(id);
  if(!$("amex-file"))return;
  let active=false,epoch=0,busy=false,prepared=null;
  const labels={purchase:"Köp",refund:"Retur",fee:"Avgift",interest:"Ränta",card_payment:"Kortfakturabetalning",unknown:"Okänd – granska"};
  const status=text=>{$("amex-status").textContent=text;};
  function buttons(){
    $("amex-preview").disabled=!active||busy||!$("amex-file").files[0];
    $("amex-commit").disabled=!active||busy||!prepared||!$("amex-confirm").checked;
    for(const id of ["amex-file","amex-date-order","amex-sign","amex-confirm"])$(id).disabled=busy;
  }
  function reset(){
    epoch++;busy=false;prepared=null;$("amex-review").hidden=true;$("amex-rows").replaceChildren();
    $("amex-confirm").checked=false;status("");buttons();
  }
  function cell(row,text){const node=document.createElement("td");node.textContent=text;row.append(node);}
  async function preview(){
    if(!active||busy)return;
    const file=$("amex-file").files[0];if(!file)return;
    reset();const current=epoch;busy=true;buttons();status("Läser CSV…");
    try{
      if(file.size>2*1024*1024)throw Error("Filen är för stor (max 2 MiB).");
      const csv_text=await file.text();
      if(!active||current!==epoch)return;
      const body={csv_text,date_order:$("amex-date-order").value,positive_charges:$("amex-sign").value==="positive"};
      const data=await api("/api/spending/amex/preview",{method:"POST",body:JSON.stringify(body)});
      if(!active||current!==epoch)return;
      prepared={...body,preview_token:data.preview_token};
      for(const row of data.rows){
        const tr=document.createElement("tr");cell(tr,row.date);cell(tr,row.merchant);
        cell(tr,money(row.amount_minor));cell(tr,labels[row.type]||"Okänd");$("amex-rows").append(tr);
      }
      $("amex-review").hidden=false;
      status(data.account+" · "+data.rows.length+" poster, "+data.unknown+" okända, "+data.duplicates_in_file+" dubbletter i filen. Kontrollera datum och belopp.");
    }catch(error){if(active&&current===epoch)status(error.message||"CSV-filen kunde inte läsas.");}
    finally{if(current===epoch){busy=false;buttons();}}
  }
  async function commit(){
    if(!active||busy||!prepared||!$("amex-confirm").checked)return;
    const current=epoch;busy=true;buttons();status("Importerar…");
    try{
      const data=await api("/api/spending/amex/commit",{method:"POST",body:JSON.stringify(prepared)});
      if(!active||current!==epoch)return;
      reset();$("amex-file").value="";buttons();
      status(data.inserted+" nya, "+data.unchanged+" redan importerade.");
      document.dispatchEvent(new Event("finance:spending-updated"));
    }catch(error){if(active&&current===epoch)status(error.message||"Importen misslyckades.");}
    finally{if(current===epoch){busy=false;buttons();}}
  }
  for(const id of ["amex-file","amex-date-order","amex-sign"])$(id).addEventListener("change",reset);
  $("amex-confirm").addEventListener("change",buttons);
  $("amex-preview").addEventListener("click",preview);
  $("amex-commit").addEventListener("click",commit);
  document.addEventListener("finance:signed-in",()=>{active=true;buttons();});
  document.addEventListener("finance:signed-out",()=>{active=false;$("amex-file").value="";reset();});
  buttons();
})();
