"use strict";
(() => {
  const byId=id=>document.getElementById(id);
  const month=byId("budget-month"), form=byId("budget-form"), status=byId("budget-status");
  if(!form)return;
  let active=false, generation=0;
  function clearRows(){
    byId("budget-rows").replaceChildren();
    byId("budget-categories").replaceChildren();
    status.textContent="";
  }
  async function load(){
    const request=++generation;
    clearRows();
    if(!active||byId("tab-budget").hidden||!month.value)return;
    try{
      const data=await api("/api/budget?month="+encodeURIComponent(month.value));
      if(request!==generation)return;
      for(const name of data.categories)byId("budget-categories").append(new Option(name,name));
      for(const row of data.rows){
        const tr=document.createElement("tr");
        for(const value of [row.category,row.target_minor===null?"—":money(row.target_minor),money(row.actual_minor),
                            row.remaining_minor===null?"—":money(row.remaining_minor)]){
          const td=document.createElement("td");td.textContent=value;tr.append(td);
        }
        byId("budget-rows").append(tr);
      }
      const notes=[];
      if(!data.rows.length)notes.push("Inga budgetbelopp eller bokförda utgifter för månaden.");
      if(data.unknown_count)notes.push(data.unknown_count+" oklassificerade transaktioner ingår inte i utfallet.");
      if(month.value===today.slice(0,7))notes.push("Pågående månad.");
      status.textContent=notes.join(" ");
    }catch(error){if(request===generation)status.textContent=error.message;}
  }
  form.addEventListener("submit",async event=>{
    event.preventDefault();
    const category=byId("budget-category").value.trim();
    const raw=byId("budget-amount").value.trim().replace(",",".");
    if(!category||!month.value||!/^\d+(\.\d{1,2})?$/.test(raw)){
      status.textContent="Välj månad och kategori och ange beloppet i kronor med högst två decimaler.";return;
    }
    const [whole,fraction=""]=raw.split(".");
    const amount=BigInt(whole)*100n+BigInt(fraction.padEnd(2,"0"));
    if(amount>9000000000000000n){status.textContent="Beloppet är för stort.";return;}
    if(!window.confirm("Spara "+money(amount)+" per månad för "+category+" från "+month.value+"?"))return;
    const request=generation, button=form.querySelector("button");
    button.disabled=true;
    try{
      await api("/api/budget/targets",{method:"POST",body:JSON.stringify({month:month.value,category,amount_minor:Number(amount)})});
      if(active&&request===generation){form.reset();await load();}
    }catch(error){if(request===generation)status.textContent=error.message;}
    finally{button.disabled=false;}
  });
  month.addEventListener("change",load);
  document.addEventListener("finance:signed-in",()=>{active=true;month.value=today.slice(0,7);load();});
  document.addEventListener("finance:signed-out",()=>{active=false;generation++;month.value="";form.reset();clearRows();});
  document.addEventListener("finance:tab-changed",e=>{if(e.detail?.name==="budget")load();});
  document.addEventListener("finance:spending-updated",load);
})();
