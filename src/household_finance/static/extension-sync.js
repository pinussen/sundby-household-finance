"use strict";
(() => {
  const base="/api/extension-sync", uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
  const currencies=[["","Välj valuta"],...["SEK","EUR","USD","GBP","NOK","DKK"].map(value=>[value,value])];
  const invoiceStates=[["unknown","Okänd"],["open","Öppen"],["handled","Hanterad"],["cancelled","Makulerad"]];
  const paymentStates=[["unknown","Okänd"],["not_scheduled","Inte upplagd"],["draft","Utkast / ej signerat"],["scheduled","Inlagd för betalning"],["booked","Bokfört"],["failed","Misslyckat"],["cancelled","Makulerat"]];
  const reviewReasons={
    AMBIGUOUS_MATCH:"Flera tidigare poster kan stämma med den här raden.",
    CHANGED_FIELDS:"Raden liknar en tidigare post men belopp eller datum har ändrats.",
    MISSING_FIELDS:"Raden saknar uppgifter som behövs för automatisk import.",
    CROSS_VIEW_AMBIGUOUS:"En tidigare faktura eller betalning kan avse samma kostnad. Kontrollera kopplingen.",
    UNSUPPORTED_CURRENCY:"Valutan kan inte importeras till den här räkningsplanen. Kontrollera vilken plan raden hör till.",
    AMBIGUOUS_STATUS:"Statusen skiljer sig mellan poster som annars ser likadana ut. Kontrollera vilken post som ska uppdateras.",
    IMPORT_CONFLICT:"Tidigare uppgifter står i konflikt med den här raden. Kontrollera ändringen innan du sparar.",
  };
  let epoch=0, reviewEpoch=0, revision=0, listEpoch=0, account="", draft=null, rows=[], candidates={}, currentPreview=null, busy=false, createdKeyId=null;
  let linkedDraft=null, openingLink=false;
  Object.assign(labels, {
    SYNC_HTTPS_REQUIRED:"Öppna panelen via HTTPS för att koppla tillägget.",
    SYNC_SCHEMA_NOT_READY:"Databasen behöver uppdateras innan tillägget kan kopplas.",
    SYNC_CAPABILITY_LIMIT:"Du har redan fem aktiva kopplingsnycklar. Återkalla en som inte används.",
    SYNC_CAPABILITY_NOT_FOUND:"Kopplingsnyckeln finns inte längre. Hämta listan igen.",
    SYNC_HISTORY_LIMIT:"Gränsen för sparad synkhistorik är nådd. Försök senare.",
    SYNC_DRAFT_NOT_FOUND:"Avläsningen finns inte för den här inloggningen.",
    SYNC_DRAFT_EXPIRED:"Avläsningen har gått ut. Läs listan och skicka den igen från tillägget.",
    SYNC_DRAFT_CLOSED:"Avläsningen är redan sparad eller borttagen. Hämta listan igen.",
    SYNC_PREVIEW_MISMATCH:"Granskningen har ändrats. Gör en ny förhandsgranskning.",
    SYNC_REVIEW_REQUIRED:"Bekräfta att du har kontrollerat avläsningen.",
    SYNC_MATCH_REQUIRED:"Välj ny eller befintlig post för varje rad.",
    SYNC_MATCH_NOT_FOUND:"En vald tidigare post kan inte användas. Hämta avläsningen igen.",
    SYNC_DUPLICATE_MATCH:"Samma tidigare post har valts för flera rader. Kontrollera kopplingarna.",
    SYNC_INVALID_INPUT:"Kontrollera kopplingens uppgifter och försök igen.",
    SYNC_REVIEW_INVALID:"Kontrollera radernas uppgifter och försök igen.",
    PARTIAL_EXTENSION_OBSERVATION:"Avläsningen omfattar bara det utsnitt som tillägget kunde läsa.",
  });
  const el=(tag,text,className)=>{const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(className)node.className=className;return node;};
  const live=token=>token===epoch && Boolean(csrf);
  const path=(id,suffix="")=>`${base}/drafts/${encodeURIComponent(id)}${suffix}`;
  const planName=id=>[...$("account").options].find(option=>option.value===id)?.textContent || "Räkningsplan";
  function say(text,error=false) { $("sync-message").textContent=text;$("sync-message").className=`image-message${error?" error":""}`;$("sync-message").hidden=false; }
  async function guarded(action) { const token=epoch;try {await action(token);}catch(error){if(live(token))say(error.message,true);} }
  function clearKey() { createdKeyId=null;$("sync-key-value").value="";$("sync-panel-address").value="";$("sync-new-key").hidden=true; }
  function invalidate() { revision+=1;currentPreview=null;$("sync-preview").hidden=true;$("sync-preview-summary").textContent="";$("sync-preview-rows").replaceChildren();$("sync-preview-warnings").replaceChildren(); }
  function setBusy(value) { busy=value;$("sync-review-fields").disabled=value;$("sync-commit").disabled=value;$("sync-close-review").disabled=value;for(const button of $("sync-drafts").querySelectorAll("button"))button.disabled=value; }
  function closeReview() {
    reviewEpoch+=1;draft=null;rows=[];candidates={};invalidate();setBusy(false);
    $("sync-review").hidden=true;$("sync-review-form").reset();$("sync-records").replaceChildren();
    $("sync-context").textContent="";$("sync-observed").textContent="";
    $("sync-import-summary").textContent="";$("sync-import-summary").hidden=true;
  }
  function reset(personal=false) {
    epoch+=1;listEpoch+=1;closeReview();clearKey();$("sync-key-fields").disabled=!csrf || !account || location.protocol!=="https:";
    $("sync-capabilities").replaceChildren();$("sync-drafts").replaceChildren();$("sync-message").textContent="";$("sync-message").hidden=true;
    if(personal){$("sync-key-form").reset();$("sync-connection").open=false;$("sync-source-account").required=false;}
  }
  function amountInput(value) { if(value===null || value===undefined)return "";const number=BigInt(value);return `${number/100n},${String(number%100n).padStart(2,"0")}`; }
  function minorAmount(value) {
    const text=value.trim().replace(/[ \u00a0\u202f]/g,"").replace(",",".");if(!text)return null;
    if(!/^\d+(\.\d{1,2})?$/.test(text))throw new Error("Ange ett positivt belopp med högst två decimaler, eller lämna beloppet okänt.");
    const [whole,fraction=""]=text.split("."), amount=BigInt(whole)*100n+BigInt(fraction.padEnd(2,"0"));
    if(amount>2n**63n-1n)throw new Error("Beloppet ligger utanför det tillåtna intervallet.");return String(amount);
  }
  function amountLabel(item) { return item.amount_minor===null || item.amount_minor===undefined?"Okänt belopp":`${amountInput(item.amount_minor)} ${item.currency || "(valuta saknas)"}`; }
  function candidateLabel(item) { return [item.counterparty || "Okänd mottagare",amountLabel(item),item.invoice_due_date || item.bank_payment_date || item.expected_debit_date,item.reference?`Ref ${item.reference}`:""].filter(Boolean).join(" · "); }
  function summaryText(summary) {
    if(!summary)return "";
    return `${summary.new} ${summary.new===1?"ny":"nya"}, ${summary.updated} ${summary.updated===1?"uppdaterad":"uppdaterade"} och ${summary.unchanged} redan ${summary.unchanged===1?"känd post har":"kända poster har"} hanterats automatiskt. ${summary.needs_review} ${summary.needs_review===1?"rad återstår":"rader återstår"} att granska.`;
  }
  function field(row,container,name,title,value,{choices,type="text",max,required=false}={}) {
    const label=el("label",title), input=el(choices?"select":"input");input.dataset.field=name;input.required=required;
    if(choices){for(const [id,text] of choices){const option=el("option",text);option.value=id;input.append(option);}input.value=value??"";}
    else {input.type=type;input.autocomplete="off";if(max)input.maxLength=max;input.value=name==="amount_minor"?amountInput(value):value??"";if(name==="amount_minor"){input.inputMode="decimal";input.maxLength=30;}}
    label.append(input);container.append(label);row.fields[name]=input;return input;
  }
  function fillMatches(row) {
    const selected=row.identity.value, query=row.search.value.trim().toLocaleLowerCase("sv-SE");row.identity.replaceChildren();
    for(const [value,text] of [["","Välj ny eller befintlig post"],["new","Ny post – finns inte redan i planen"]]){const option=el("option",text);option.value=value;row.identity.append(option);}
    for(const item of candidates[row.type] || []){const value=`existing:${item.id}`, label=candidateLabel(item);if(query && value!==selected && !label.toLocaleLowerCase("sv-SE").includes(query))continue;const option=el("option",`Befintlig: ${label}`);option.value=value;row.identity.append(option);}
    row.identity.value=[...row.identity.options].some(option=>option.value===selected)?selected:"";
    showPrevious(row);
  }
  function showPrevious(row) {
    const id=row.identity.value.startsWith("existing:")?row.identity.value.slice(9):null;
    const previous=(candidates[row.type] || []).find(item=>item.id===id);
    row.previous.hidden=!previous;row.previousText.textContent=previous?JSON.stringify(previous,null,2):"";
  }
  function addRecord(observed) {
    const row={id:`dom-row-${observed.row_index}`,type:draft.view_type==="invoices"?"invoice":"payment",fields:{}};
    const box=el("fieldset",undefined,"image-record"), top=el("div",undefined,"record-heading");row.box=box;box.dataset.clientId=row.id;
    box.append(el("legend",`Rad ${observed.row_index} · ${observed.counterparty || "Okänd mottagare"}`));
    const dateMeaning=({invoice_due_date:"förfallodag",bank_payment_date:"bankens betalningsdag",unknown:"okänd datumbetydelse"})[observed.date_kind];
    const original=[amountLabel(observed),observed.displayed_date?`${observed.displayed_date} (${dateMeaning})`:"Okänt datum",observed.status_original?`Status i banken: ${observed.status_original}`:"Ingen uttrycklig status avläst"].join(" · ");
    const remove=el("button","Hoppa över raden","quiet record-remove");remove.type="button";remove.addEventListener("click",()=>{if(busy)return;rows=rows.filter(item=>item!==row);box.remove();invalidate();$("sync-review-confirmed").checked=false;});
    top.append(el("p",original,"small"),remove);box.append(top);
    const reason=draft.review_reasons?.[String(observed.row_index)];
    if(reason)box.append(el("p",reviewReasons[reason] || "Den här raden behöver kontrolleras innan den kan importeras.","small notice"));
    const important=el("div",undefined,"image-field-grid");box.append(important);
    field(row,important,"amount_minor","Belopp",observed.amount_minor);
    field(row,important,"currency","Valuta",observed.currency ?? draft.currency,{choices:currencies,required:true});
    if(!observed.currency && draft.currency)important.append(el("p",`Banklistan saknar valuta. Räkningsplanens valuta ${draft.currency} används.`,"small muted"));
    const identityLabel=el("label","Ny eller tidigare sparad post?"), identity=el("select");identity.dataset.field="identity";identity.required=true;identityLabel.append(identity);box.append(identityLabel);row.identity=identity;
    const searchLabel=el("label","Filtrera tidigare poster"), search=el("input");search.type="search";search.autocomplete="off";search.placeholder="Mottagare eller referens";searchLabel.append(search);row.search=search;box.append(searchLabel);
    const details=el("details"), fields=el("div",undefined,"image-field-grid");details.append(el("summary","Kontrollera datum, status och övriga uppgifter"),fields);box.append(details);
    field(row,fields,"counterparty","Mottagare / avsändare",observed.counterparty,{max:200});
    field(row,fields,"reference","OCR / referens",observed.reference ?? null,{max:160});
    field(row,fields,"invoice_due_date","Förfallodag",observed.date_kind==="invoice_due_date"?observed.displayed_date:null,{type:"date"});
    field(row,fields,"bank_payment_date","Bankens betalningsdag",observed.date_kind==="bank_payment_date"?observed.displayed_date:null,{type:"date"});
    field(row,fields,"expected_debit_date","Väntad dragningsdag",null,{type:"date"});
    if(row.type==="invoice")field(row,fields,"invoice_state","Fakturans status","unknown",{choices:invoiceStates});
    if(row.type==="payment")field(row,fields,"direction","Riktning","out",{choices:[["out","Ut från kontot"],["in","In på kontot"]]});
    field(row,fields,"payment_state","Betalningens status",observed.payment_state || "unknown",{choices:paymentStates});
    field(row,fields,"status_original","Status som står i banken",observed.status_original,{max:300});
    details.append(el("p","Betalningsstatus hämtas från en uttrycklig status i banken. Datum, knappar eller en saknad rad räcker inte. Lämna status okänd när banken inte visar den.","small muted"));
    const previous=el("details"), previousText=el("pre");previous.append(el("summary","Visa tidigare uppgifter"),previousText);previous.hidden=true;row.previous=previous;row.previousText=previousText;box.append(previous);
    if(row.type==="payment") {
      const label=el("label","Betalar en tidigare importerad faktura"), select=el("select"), empty=el("option","Ingen ny koppling");empty.value="";select.append(empty);select.dataset.field="linked_invoice_id";
      for(const item of candidates.invoice || []){const option=el("option",candidateLabel(item));option.value=item.id;select.append(option);}
      label.append(select);details.append(label,el("p","En tom koppling behåller en tidigare sparad fakturakoppling.","small muted"));row.link=select;
    }
    search.addEventListener("input",()=>fillMatches(row));identity.addEventListener("change",()=>showPrevious(row));
    rows.push(row);$("sync-records").append(box);fillMatches(row);
  }
  function renderCapabilities(values) {
    const list=$("sync-capabilities");list.replaceChildren();
    if(!values.length){list.append(el("li","Inga kopplingsnycklar skapade ännu.","small muted"));return;}
    for(const item of values) {
      const li=el("li",undefined,"sync-item"), description=el("div"), active=!item.revoked_at && new Date(item.expires_at)>new Date();
      description.append(el("strong",`${item.source_user_alias} · ${viewNames[item.view_type]}`),el("small",`${planName(item.account_id)}${item.source_account_alias?` · ${item.source_account_alias}`:""} · ${item.revoked_at?"Återkallad":active?`Gäller till ${instant(item.expires_at)}`:"Utgången"}`));li.append(description);
      if(active){const button=el("button","Återkalla","quiet");button.type="button";button.addEventListener("click",()=>void guarded(async token=>{button.disabled=true;try{await api(`${base}/capabilities/${encodeURIComponent(item.id)}`,{method:"DELETE",body:"{}"});if(!live(token))return;if(createdKeyId===item.id)clearKey();say("Nyckeln är återkallad. Redan mottagna avläsningar kan fortfarande granskas.");await reload(token);}finally{if(live(token))button.disabled=false;}}));li.append(button);}list.append(li);
    }
  }
  function renderDrafts(values) {
    const list=$("sync-drafts");list.replaceChildren();
    if(!values.length){list.append(el("p","Inga rader behöver granskas i den här räkningsplanen. Automatiskt importerade poster visas i översikten.","small muted"));return;}
    for(const item of values) {
      const box=el("div",undefined,"sync-item"), description=el("div"), actions=el("div",undefined,"sync-actions");
      const remaining=item.summary?.needs_review ?? item.rows_observed;
      description.append(el("strong",`${viewNames[item.view_type]} · ${item.source_user_alias}`),el("small",`${remaining} ${remaining===1?"rad behöver":"rader behöver"} granskas · avläst ${instant(item.captured_at)} · granska senast ${instant(item.expires_at)}`));
      if(item.summary)description.append(el("small",summaryText(item.summary)));
      const open=el("button","Granska"), discard=el("button","Ta bort återstående rader","quiet");open.type=discard.type="button";open.disabled=discard.disabled=busy;
      open.addEventListener("click",()=>void openDraft(item.id));
      discard.addEventListener("click",()=>void guarded(async token=>{if(busy)return;discard.disabled=true;try{await api(path(item.id),{method:"DELETE",body:"{}"});if(!live(token))return;if(draft?.id===item.id)closeReview();say("De återstående raderna är borttagna från granskningen. Poster som redan importerats finns kvar i räkningsplanen.");await reload(token);}finally{if(live(token))discard.disabled=false;}}));
      actions.append(open,discard);box.append(description,actions);list.append(box);
    }
  }
  async function reload(token=epoch) {
    if(!live(token) || !account)return;const serial=++listEpoch, expectedAccount=account;
    const [keys,queue]=await Promise.all([api(`${base}/capabilities`),api(`${base}/drafts?${new URLSearchParams({account_id:expectedAccount})}`)]);
    if(!live(token) || serial!==listEpoch || expectedAccount!==account)return;
    renderCapabilities(keys.capabilities || []);renderDrafts(queue.drafts || []);
  }
  async function openDraft(id) {
    if(!uuid.test(id) || !csrf || busy)return;closeReview();let token=epoch, request=reviewEpoch;const sessionCsrf=csrf;
    try {
      const result=await api(path(id));if(!live(token) || request!==reviewEpoch)return;const value=result.draft;
      if(value.account_id!==account) {
        if(![...$("account").options].some(option=>option.value===value.account_id))throw new Error("Avläsningens räkningsplan finns inte i panelen.");
        $("account").value=value.account_id;const refreshing=refresh();token=epoch;request=reviewEpoch;
        await refreshing;if(!live(token) || sessionCsrf!==csrf || request!==reviewEpoch || account!==value.account_id)return;
      }
      const wanted=value.view_type==="payments"?["payment","invoice"]:["invoice"];
      const results=await Promise.all(wanted.map(async type=>[type,await api(`${path(id,"/candidates")}?${new URLSearchParams({record_type:type})}`)]));
      if(!live(token) || request!==reviewEpoch || account!==value.account_id)return;
      draft=value;candidates=Object.fromEntries(results.map(([type,data])=>[type,data.records || []]));
      $("sync-context").textContent=`SEB · ${value.source_user_alias} · ${viewNames[value.view_type]} · Plan: ${planName(value.account_id)}${value.source_account_alias?` · Källkonto: ${value.source_account_alias}`:""}`;
      $("sync-observed").textContent=`Avläst ${instant(value.captured_at)}. Granska senast ${instant(value.expires_at)}.`;
      $("sync-import-summary").textContent=summaryText(value.summary);$("sync-import-summary").hidden=!value.summary;
      for(const observed of value.observation.records)addRecord(observed);
      $("sync-review").hidden=false;$("sync-message").hidden=true;$("sync-review").scrollIntoView?.({block:"start"});
    } catch(error) {if(live(token) && request===reviewEpoch)say(error.message,true);}
  }
  function reviewPayload() {
    if(!draft || !rows.length)throw new Error("Behåll minst en rad att granska.");
    if(!$("sync-review-form").reportValidity())return null;
    if(!$("sync-review-confirmed").checked)throw new Error(labels.SYNC_REVIEW_REQUIRED);
    return {observed_at:draft.captured_at,observation_confirmed:true,review_confirmed:true,confirm_account_mapping:true,records:rows.map(row=>{
      if(!row.identity.value)throw new Error(labels.SYNC_MATCH_REQUIRED);const record={record_type:row.type};
      for(const [name,input] of Object.entries(row.fields))record[name]=name==="amount_minor"?minorAmount(input.value):input.value.trim() || null;
      return {client_id:row.id,decision:row.identity.value==="new"?"new":"existing",existing_record_id:row.identity.value==="new"?null:row.identity.value.slice(9),linked_invoice_id:row.link?.value || null,linked_payment_id:null,record};
    })};
  }
  function showPreview(value) {
    currentPreview=value.preview_id;$("sync-preview-summary").textContent=`${value.counts.records} poster: ${value.counts.new} nya, ${value.counts.updated} uppdaterade och ${value.counts.older} äldre observationer.`;
    warningsInto($("sync-preview-warnings"),value.warnings);const body=$("sync-preview-rows");body.replaceChildren();
    for(const item of value.records || []){const tr=el("tr");cell(tr,item.counterparty || "Okänd mottagare");cell(tr,amountLabel(item),"number");cell(tr,({new:"Ny",updated:"Uppdaterad",unchanged:"Oförändrad",older:"Äldre",conflicts:"Konflikt"})[item.import_action] || "Kontrollera");body.append(tr);}
    $("sync-preview").hidden=false;
  }
  function collectLink() {const match=location.hash.match(/^#extension-draft=([0-9a-f-]{36})$/);if(match && uuid.test(match[1])){linkedDraft=match[1];history.replaceState(null,"",`${location.pathname}${location.search}`);}void openLink();}
  async function openLink() {if(!linkedDraft || openingLink || !csrf || !$("account").options.length)return;const id=linkedDraft;linkedDraft=null;openingLink=true;try{await openDraft(id);}finally{openingLink=false;if(linkedDraft)void openLink();}}

  $("sync-view").addEventListener("change",()=>{$("sync-source-account").required=$("sync-view").value==="payments";});
  $("sync-key-form").addEventListener("submit",event=>{
    event.preventDefault();if(!account || !$("sync-key-form").reportValidity())return;
    if(location.protocol!=="https:"){say(labels.SYNC_HTTPS_REQUIRED,true);return;}
    const payload={account_id:account,source:"seb",source_user_alias:$("sync-owner").value.trim(),source_account_alias:$("sync-source-account").value.trim() || null,view_type:$("sync-view").value};
    clearKey();$("sync-key-fields").disabled=true;
    void guarded(async token=>{try{const result=await api(`${base}/capabilities`,{method:"POST",body:JSON.stringify(payload)});if(!live(token) || account!==payload.account_id)return;createdKeyId=result.capability.id;$("sync-key-value").value=result.token;$("sync-panel-address").value=location.origin;$("sync-new-key").hidden=false;say("Kopplingsnyckeln är skapad. Ange adressen och nyckeln i tillägget.");await reload(token);}finally{if(live(token))$("sync-key-fields").disabled=false;}});
  });
  $("sync-copy-key").addEventListener("click",()=>void guarded(async token=>{const value=$("sync-key-value").value;if(!value)return;if(!navigator.clipboard?.writeText){$("sync-key-value").select();say("Nyckeln är markerad. Kopiera den med webbläsarens kopieringskommando.");return;}await navigator.clipboard.writeText(value);if(live(token))say("Nyckeln är kopierad till urklipp.");}));
  $("sync-hide-key").addEventListener("click",clearKey);
  $("sync-reload").addEventListener("click",()=>void guarded(reload));
  $("sync-close-review").addEventListener("click",()=>{if(!busy)closeReview();});
  $("sync-apply-currency").addEventListener("click",()=>{const currency=$("sync-bulk-currency").value;if(!currency || busy)return;let changed=0;for(const row of rows){if(!row.fields.currency.value){row.fields.currency.value=currency;changed+=1;}}if(changed){invalidate();$("sync-review-confirmed").checked=false;say(`Valutan ${currency} är angiven för ${changed} rader. Kontrollera den innan du sparar.`);}});
  for(const name of ["input","change"])$("sync-review-form").addEventListener(name,event=>{invalidate();if(event.target.id!=="sync-review-confirmed")$("sync-review-confirmed").checked=false;});
  $("sync-review-form").addEventListener("submit",event=>{
    event.preventDefault();if(busy)return;void guarded(async token=>{
      const payload=reviewPayload();if(!payload)return;invalidate();const request=reviewEpoch, edit=revision, id=draft.id;setBusy(true);
      try{const result=await api(path(id,"/preview"),{method:"POST",body:JSON.stringify(payload)});if(!live(token) || request!==reviewEpoch || edit!==revision || draft?.id!==id)return;showPreview(result);}finally{if(live(token) && request===reviewEpoch)setBusy(false);}
    });
  });
  $("sync-commit").addEventListener("click",()=>{if(busy || !draft || !currentPreview)return;void guarded(async token=>{
    const id=draft.id, preview=currentPreview, request=reviewEpoch;setBusy(true);
    try {
      const receipt=await api(path(id,"/commit"),{method:"POST",body:JSON.stringify({preview_id:preview})});if(!live(token) || request!==reviewEpoch || draft?.id!==id)return;
      closeReview();const saved=receipt.replayed?"Importen var redan sparad. Inga dubbletter skapades.":"Avläsningen är sparad i räkningsplanen.";say(saved);
      try{await refresh();if(live(token))await reload(token);}catch(error){if(live(token))say(`${saved} Översikten kunde inte uppdateras: ${error.message}`,true);}
    } finally {if(live(token) && request===reviewEpoch)setBusy(false);}
  });});
  document.addEventListener("finance:signed-out",()=>{account="";reset(true);$("sync-key-fields").disabled=true;});
  document.addEventListener("finance:signed-in",event=>{if(!$("sync-owner").value)$("sync-owner").value=event.detail.username;void openLink();});
  document.addEventListener("finance:account",event=>{
    const changed=account!==event.detail.id;account=event.detail.id;if(changed)reset();
    $("sync-key-fields").disabled=!csrf || !account || location.protocol!=="https:";
    if(account && csrf){void guarded(reload);void openLink();}
  });
  window.addEventListener("hashchange",collectLink);
  window.addEventListener("pagehide",()=>{account="";reset(true);});
  if($("username").textContent)$("sync-owner").value=$("username").textContent;
  account=$("account").value;$("sync-key-fields").disabled=!csrf || !account || location.protocol!=="https:";collectLink();if(csrf && account)void guarded(reload);
})();
