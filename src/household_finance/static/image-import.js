"use strict";

// A screenshot stays in this user's short-lived review. Only the separately
// confirmed, structured preview is allowed to write financial observations.
(() => {
  const types = {invoices:"invoice", payments:"payment", direct_debits:"direct_debit", booked_transactions:"booked_transaction", balances:"balance"};
  const paymentStates = [["unknown","Okänd"],["not_scheduled","Inte upplagd"],["draft","Förberedd, inte signerad"],["scheduled","Inlagd för betalning"],["booked","Bokförd"],["failed","Misslyckad"],["cancelled","Makulerad"]];
  const invoiceStates = [["unknown","Okänd"],["open","Ny / öppen"],["handled","Hanterad, inte betalningsbevis"],["cancelled","Makulerad"]];
  let epoch = 0, revision = 0, job = null, imagePreviewId = null, nextRow = 0;
  let rows = [], candidatesByType = {}, matchesReady = false, expiryTimer = null, pendingAccount = null;

  Object.assign(labels, {
    IMAGE_TOO_LARGE:"Bilden är för stor. Välj en PNG- eller JPEG-bild på högst 8 MiB.",
    IMAGE_INVALID:"Bilden kunde inte läsas. Välj en giltig PNG- eller JPEG-bild.",
    IMAGE_FORMAT_UNSUPPORTED:"Välj en PNG- eller JPEG-bild.",
    IMAGE_CONTENT_TYPE_REQUIRED:"Välj en PNG- eller JPEG-bild för bilduppladdningen.",
    IMAGE_ANIMATION_NOT_ALLOWED:"Välj en stillbild. Bilder med flera bildrutor stöds inte.",
    IMAGE_DIMENSIONS_EXCEEDED:"Bilden har för många pixlar. Välj en mindre bild.",
    IMAGE_STORAGE_UNAVAILABLE:"Bildens privata granskningsyta kunde inte användas. Försök igen när lagringen fungerar.",
    IMAGE_JOB_EXPIRED:"Bildgranskningen har gått ut. Välj bilden igen.",
    IMAGE_JOB_NOT_FOUND:"Bildgranskningen finns inte längre. Välj bilden igen.",
    IMAGE_JOB_FORBIDDEN:"Bildgranskningen hör till en annan inloggning.",
    IMAGE_BANK_UNSUPPORTED:"Välj SEB eller Nordea för bildimporten.",
    IMAGE_CONTEXT_INVALID:"Kontrollera vald plan, bank och källperson.",
    IMAGE_VIEW_UNSUPPORTED:"Välj vilken sorts bankuppgifter bilden visar.",
    IMAGE_LIMIT_REACHED:"För många bilder väntar på granskning. Avbryt en tidigare granskning eller försök senare.",
    IMAGE_JOB_LIMIT:"För många bilder väntar på granskning. Avbryt en tidigare granskning eller försök senare.",
    IMAGE_REVIEW_REQUIRED:"Granska posterna och bekräfta uppgifterna före import.",
    IMAGE_OBSERVATION_REQUIRED:"Ange och bekräfta när uppgifterna observerades i banken.",
    IMAGE_OBSERVATION_AFTER_CAPTURE:"Tidpunkten för bankuppgifterna får inte ligga efter bilduppladdningen.",
    IMAGE_SOURCE_ACCOUNT_REQUIRED:"Ange ett lokalt namn för bankkontot som bilden visar.",
    IMAGE_MATCH_REQUIRED:"Välj för varje post om den är ny eller redan finns.",
    IMAGE_MATCH_INVALID:"Den valda tidigare posten passar inte den här bankvyn.",
    IMAGE_DUPLICATE_MATCH:"Flera rader pekar på samma tidigare post. Ta bort den upprepade raden eller rätta kopplingen.",
    IMAGE_DUPLICATE_RECORD:"Samma post förekommer flera gånger. Ta bort den upprepade raden eller rätta kopplingen.",
    IMAGE_RECORD_TYPE_MISMATCH:"Posternas typ behöver stämma med den valda bankvyn.",
    IMAGE_REVIEW_FIELD_FORBIDDEN:"Granskningen innehåller ett fält som inte kan ändras här. Välj bilden igen.",
    IMAGE_LINK_INVALID:"Kontrollera kopplingen till tidigare faktura eller betalningsuppdrag.",
    IMAGE_PREVIEW_MISMATCH:"Bildgranskningen har ändrats. Förhandsgranska igen.",
    IMAGE_REVIEW_INVALID:"Kontrollera bildens uppgifter och val av tidigare poster.",
    OCR_UNAVAILABLE:"Automatisk textläsning saknas i installationen. Du kan fylla i uppgifterna från bilden själv.",
    OCR_SWEDISH_UNAVAILABLE:"Svenskt språkstöd för textläsning saknas. Kontrollera extra noga eller fyll i fälten själv.",
    OCR_LANGUAGES_UNAVAILABLE:"Språkstödet för textläsning saknas. Du kan fylla i uppgifterna från bilden själv.",
    OCR_FAILED:"Texten kunde inte läsas automatiskt. Fyll i uppgifterna från bilden själv.",
    OCR_TIMEOUT:"Textläsningen tog för lång tid. Du kan fylla i uppgifterna från bilden själv.",
    OCR_BUSY:"Textläsningen är upptagen. Du kan fylla i uppgifterna från bilden själv.",
    OCR_AMBIGUOUS_AMOUNT:"Flera belopp kan avses. Ange beloppet för varje post från bilden.",
    OCR_AMBIGUOUS_DATE:"Datumet är oklart. Ange rätt datum från bilden eller lämna det okänt.",
    OCR_AMBIGUOUS_FIELDS:"Några uppgifter är tvetydiga. Kontrollera varje fält och fyll i det du kan läsa från bilden.",
    OCR_REVIEW_REQUIRED:"Textläsningen ger förslag. Kontrollera belopp, datum, referenser och status mot bilden.",
    OCR_DATE_MEANING_UNCONFIRMED:"Listans datum saknar en säker betydelse. Kontrollera rubriken i banken och välj rätt datumfält för varje rad, eller lämna betydelsen okänd.",
    OCR_TABLE_REVIEW_REQUIRED:"Kontrollera antalet rader, mottagarnamn, belopp och status mot bilden. Avklippta eller olästa rader kan behöva läggas till manuellt. Radens knappar bekräftar ingen betalningsstatus.",
    OCR_TABLE_LIMIT:"Högst 50 rader föreslås från en bild. Kontrollera vilka rader som kom med och använd en separat bild för återstående rader.",
    OCR_CURRENCY_UNCONFIRMED:"Valutan kunde inte fastställas säkert. Kontrollera valutafältet.",
    OCR_LOW_CONFIDENCE:"Delar av texten var svåra att läsa. Kontrollera tecken och siffror extra noga.",
    OCR_NO_TEXT:"Ingen text kunde läsas automatiskt. Du kan fylla i uppgifterna från bilden själv.",
    OCR_OUTPUT_LIMIT:"Texten blev för omfattande för automatisk läsning. Du kan fylla i uppgifterna från bilden själv.",
    PARTIAL_SCREENSHOT:"Skärmbilden visar ett utsnitt. Andra poster kan saknas.",
  });

  function say(text, error=false) {
    $("image-message").textContent=text;
    $("image-message").className=`image-message${error?" error":""}`;
    $("image-message").hidden=false;
  }
  function path(id, suffix="") { return `/api/image-import/jobs/${encodeURIComponent(id)}${suffix}`; }
  function invalidate() {
    revision+=1; imagePreviewId=null;
    $("image-preview").hidden=true;
    $("image-preview-rows").replaceChildren();
    $("image-preview-json").textContent="";
    $("image-preview-warnings").replaceChildren();
    $("image-preview-summary").textContent="";
  }
  function purge(id) { if(id && csrf) void api(path(id),{method:"DELETE",body:"{}"}).catch(()=>{}); }
  function reset({remove=false, personal=false}={}) {
    const previous=job;
    epoch+=1; invalidate(); clearTimeout(expiryTimer); expiryTimer=null;
    job=null; pendingAccount=null; rows=[]; candidatesByType={}; matchesReady=false; nextRow=0;
    $("image-review").hidden=true; $("image-upload-form").hidden=false;
    $("image-upload-fields").disabled=false; $("image-review-fields").disabled=false;
    $("image-upload").textContent="Läs bilden"; $("image-commit").disabled=false;
    $("image-cancel").disabled=false; $("image-review-form").reset();
    $("image-records").replaceChildren(); $("image-ocr-text").textContent="";
    $("image-ocr-warnings").replaceChildren(); $("image-original").removeAttribute("src");
    $("image-open-original").removeAttribute("href"); $("image-context").textContent="";
    $("image-expires").textContent=""; $("image-file").value="";
    $("image-message").hidden=true; $("image-message").textContent="";
    if(personal) { $("image-upload-form").reset(); $("image-owner").value=""; updateScopeHint(); }
    if(remove && previous) purge(previous.id);
  }
  async function guarded(action) {
    const token=epoch;
    try { await action(token); }
    catch(error) { if(token===epoch && csrf) say(error.message,true); }
  }
  function updateScopeHint() {
    const needed=$("image-view").value!=="invoices";
    $("image-source-account").required=needed;
    $("image-source-hint").textContent=needed?"Använd samma egna namn för samma bankkonto vid varje import.":"Kan lämnas tomt för en personlig fakturainkorg.";
  }
  function localTimestamp(value) {
    const date=new Date(value);
    if(Number.isNaN(date.valueOf()))return "";
    const pad=n=>String(n).padStart(2,"0");
    return `${date.getFullYear()}-${pad(date.getMonth()+1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  }
  function isoTimestamp(value) {
    if(!value)return null;
    const date=new Date(value);
    if(Number.isNaN(date.valueOf()))throw new Error("Kontrollera datum och klockslag.");
    return date.toISOString();
  }
  function decimalAmount(value) {
    if(value===null || value===undefined)return "";
    const number=BigInt(String(value)), absolute=number<0n?-number:number;
    return `${number<0n?"-":""}${absolute/100n},${String(absolute%100n).padStart(2,"0")}`;
  }
  function minorAmount(value, signed) {
    const text=value.trim().replace(/[ \u00a0\u202f]/g,"").replace(",",".");
    if(!text)return null;
    if(!/^-?\d+(\.\d{1,2})?$/.test(text))throw new Error("Ange beloppet med högst två decimaler, eller lämna fältet tomt om beloppet är okänt.");
    const negative=text.startsWith("-"), [whole,fraction=""]=(negative?text.slice(1):text).split(".");
    const amount=(BigInt(whole)*100n+BigInt(fraction.padEnd(2,"0")))*(negative?-1n:1n);
    if((!signed && amount<0n) || amount<-(2n**63n) || amount>2n**63n-1n)throw new Error("Beloppet ligger utanför det tillåtna intervallet.");
    return String(amount);
  }
  function element(tag, text, className) {
    const node=document.createElement(tag);
    if(text!==undefined)node.textContent=text;
    if(className)node.className=className;
    return node;
  }
  function addField(row, container, name, title, value, options={}) {
    const label=element("label",title,options.wide?"image-wide":undefined);
    const input=document.createElement(options.choices?"select":"input");
    input.dataset.field=name;
    if(options.choices) {
      for(const [id,text] of options.choices){const option=element("option",text);option.value=id;input.append(option);}
      input.value=options.choices.some(([id])=>id===String(value??""))?String(value??""):options.choices[0][0];
    } else {
      input.type=options.type || "text";
      if(options.type==="datetime-local")input.step="1";
      if(name==="amount_minor"){input.inputMode="decimal";input.maxLength=30;input.value=decimalAmount(value);}
      else input.value=options.type==="datetime-local"?(value?localTimestamp(value):""):String(value??"");
      if(options.max)input.maxLength=options.max;
      if(options.pattern)input.pattern=options.pattern;
      input.autocomplete="off";
    }
    if(options.required)input.required=true;
    label.append(input); container.append(label);
    row.fields[name]={input,kind:options.kind || "text"};
    return input;
  }
  function candidateLabel(item) {
    const date=item.invoice_due_date || item.bank_payment_date || item.expected_debit_date || item.booked_date || (item.effective_at?String(item.effective_at).slice(0,10):"");
    const title=item.counterparty || (item.balance_type?({booked:"Bokfört saldo",available:"Disponibelt saldo",unknown:"Okänd saldotyp"})[item.balance_type]:typeNames[item.record_type]) || "Post";
    return [title,item.reference?`Ref ${item.reference}`:"",recordMoney(item),date].filter(Boolean).join(" · ");
  }
  function fillMatches(row) {
    const selected=row.identity.value, query=row.search.value.trim().toLocaleLowerCase("sv-SE");
    row.identity.replaceChildren();
    for(const [value,text] of [["","Välj ny eller befintlig post"],["new","Ny post – finns inte redan i planen"]]) {
      const option=element("option",text); option.value=value; row.identity.append(option);
    }
    for(const item of candidatesByType[row.type] || []) {
      const value=`existing:${item.id}`, text=candidateLabel(item);
      if(query && value!==selected && !text.toLocaleLowerCase("sv-SE").includes(query))continue;
      const option=element("option",`Befintlig: ${text}`); option.value=value; row.identity.append(option);
    }
    row.identity.value=[...row.identity.options].some(option=>option.value===selected)?selected:"";
    showPrevious(row);
    for(const [name, select] of Object.entries(row.links)) {
      const old=select.value, recordType=name==="linked_invoice_id"?"invoice":"payment";
      select.replaceChildren();const empty=element("option","Ingen ny koppling");empty.value="";select.append(empty);
      for(const item of candidatesByType[recordType] || []) {const option=element("option",candidateLabel(item));option.value=item.id;select.append(option);}
      select.value=[...select.options].some(option=>option.value===old)?old:"";
    }
  }
  function showPrevious(row) {
    const id=row.identity.value.startsWith("existing:")?row.identity.value.slice(9):null;
    const previous=(candidatesByType[row.type] || []).find(item=>item.id===id);
    row.previous.hidden=!previous;
    row.previousText.textContent=previous?JSON.stringify(previous,null,2):"";
  }
  function addDateHelper(row, container, value) {
    if(typeof value!=="string" || !/^\d{4}-\d{2}-\d{2}$/.test(value))return;
    const choices=[["invoice_due_date","Förfallodag"],["bank_payment_date","Bankens betalningsdag"],["expected_debit_date","Väntad dragningsdag"]].filter(([name])=>row.fields[name]);
    if(!choices.length)return;
    // OCR metadata stays outside row.fields and never enters the review payload.
    const help=element("div",undefined,"image-match"), controls=element("div",undefined,"inline-form");
    help.append(element("p",`Läst listdatum: ${value}. Kontrollera vad datumet betyder i banken.`,"small"));
    const label=element("label","Använd datumet som"), select=element("select"), apply=element("button","Lämna datumet okänt","quiet");
    for(const [name,title] of [["","Lämna betydelsen okänd"],...choices]){const option=element("option",title);option.value=name;select.append(option);}
    label.append(select);apply.type="button";controls.append(label,apply);help.append(controls);
    const feedback=element("p","","small muted");feedback.setAttribute("role","status");feedback.setAttribute("aria-live","polite");help.append(feedback);container.append(help);
    let placement=null;
    for(const [name] of choices) {
      const edited=()=>{if(placement?.name===name)placement.edited=true;};
      row.fields[name].input.addEventListener("input",edited);
      row.fields[name].input.addEventListener("change",edited);
    }
    select.addEventListener("change",()=>{apply.textContent=select.value?"Använd datumet":"Lämna datumet okänt";});
    apply.addEventListener("click",()=>{
      const name=select.value, previous=placement?row.fields[placement.name].input:null, target=name?row.fields[name].input:null;
      if(previous?.value && (placement.edited || previous.value!==value)) {
        feedback.textContent="Du har ändrat det tidigare datumfältet. Rätta datumets placering direkt i fälten, eller töm det fältet innan du använder hjälpen igen.";
        return;
      }
      if(target?.value && target!==previous) {
        feedback.textContent="Det valda datumfältet innehåller redan ett datum. Kontrollera eller töm det fältet innan du använder hjälpen.";
        return;
      }
      if(previous)previous.value="";
      placement=null;
      if(target) {
        target.value=value;placement={name,edited:false};
        const details=target.closest("details");if(details)details.open=true;
        feedback.textContent=`Datumet är placerat som ${choices.find(([field])=>field===name)[1].toLocaleLowerCase("sv-SE")}. Du kan rätta det i datumfältet.`;
        target.focus();
      } else feedback.textContent="Listdatumets betydelse lämnas okänd.";
      invalidate();$("image-review-confirmed").checked=false;
    });
  }
  function addRecord(suggestion={}) {
    if(!job)return;
    if(rows.length>=50)throw new Error("Högst 50 poster kan granskas från en bild.");
    invalidate(); $("image-review-confirmed").checked=false;
    const type=types[job.view_type], row={id:`image-row-${++nextRow}`,type,fields:{},links:{}};
    const box=element("fieldset",undefined,"image-record");row.box=box;
    box.dataset.clientId=row.id;
    box.append(element("legend",`Post ${nextRow} · ${typeNames[type]}`));
    const heading=element("div",undefined,"record-heading"), remove=element("button","Ta bort posten","quiet record-remove");remove.type="button";
    remove.addEventListener("click",()=>{rows=rows.filter(item=>item!==row);box.remove();invalidate();$("image-review-confirmed").checked=false;});
    heading.append(element("p","Lämna det du inte kan läsa okänt.","small muted"),remove);box.append(heading);
    const fields=element("div",undefined,"image-field-grid");box.append(fields);
    if(type!=="balance")addField(row,fields,"counterparty","Mottagare / avsändare",suggestion.counterparty,{max:200,wide:true});
    addField(row,fields,"amount_minor","Belopp, kr",suggestion.amount_minor,{kind:"minor"});
    addField(row,fields,"currency","Valuta",suggestion.currency || "SEK",{max:3,pattern:"[A-Z]{3}",required:true});
    if(type!=="balance")addField(row,fields,"reference","OCR / referens",suggestion.reference,{max:160,wide:true});
    if(type==="invoice") {
      addField(row,fields,"invoice_due_date","Förfallodag",suggestion.invoice_due_date,{type:"date"});
      addField(row,fields,"invoice_state","Fakturans status",suggestion.invoice_state || "unknown",{choices:invoiceStates});
    }
    if(["payment","direct_debit","booked_transaction"].includes(type))addField(row,fields,"direction","Riktning",suggestion.direction || "out",{choices:[["out","Ut från kontot"],["in","In på kontot"]]});
    if(type==="payment")addField(row,fields,"bank_payment_date","Bankens betalningsdag",suggestion.bank_payment_date,{type:"date"});
    if(type==="direct_debit")addField(row,fields,"expected_debit_date","Väntad dragningsdag",suggestion.expected_debit_date,{type:"date"});
    if(type==="booked_transaction")addField(row,fields,"booked_date","Bokföringsdag",suggestion.booked_date,{type:"date"});
    if(type==="balance") {
      addField(row,fields,"balance_type","Typ av saldo",suggestion.balance_type || "unknown",{choices:[["unknown","Okänd"],["booked","Bokfört saldo"],["available","Disponibelt saldo"]]});
      addField(row,fields,"reservations_included","Är reservationer redan avdragna?",suggestion.reservations_included===true?"true":suggestion.reservations_included===false?"false":"",{kind:"boolean",choices:[["","Okänt"],["true","Ja"],["false","Nej"]]});
    } else if(type!=="booked_transaction") {
      addField(row,fields,"payment_state","Betalningens status",suggestion.payment_state || "unknown",{choices:paymentStates});
    }
    addField(row,fields,"status_original","Status som står i bilden",suggestion.status_original,{max:300,wide:true});
    if(type!=="balance")box.append(element("p","Inlagd för betalning betyder att ett kommande uppdrag finns. En hanterad faktura är inte i sig bevis på genomförd betalning.","small muted"));
    const extra=element("details"), extraFields=element("div",undefined,"image-field-grid");extra.append(element("summary","Fler datum och uppgifter"),extraFields);box.append(extra);
    if(type!=="balance" && type!=="booked_transaction") {
      const deadlineType=String(suggestion.funds_required_by || "").includes("T")?"datetime-local":"date";
      addField(row,extraFields,"funds_required_by","Senast pengar på kontot, om känt",suggestion.funds_required_by,{type:deadlineType,kind:deadlineType==="datetime-local"?"instant":"text"});
      if(type!=="payment")addField(row,extraFields,"bank_payment_date","Bankens betalningsdag",suggestion.bank_payment_date,{type:"date"});
      if(type!=="direct_debit")addField(row,extraFields,"expected_debit_date","Väntad dragningsdag",suggestion.expected_debit_date,{type:"date"});
    }
    if(type==="balance" || type==="booked_transaction")addField(row,extraFields,"effective_at","Gäller från exakt tid, om känd",suggestion.effective_at,{type:"datetime-local",kind:"instant"});
    if(type==="direct_debit")addField(row,extraFields,"period","Avser månad, om känd",suggestion.period,{type:"month"});
    addDateHelper(row,box,suggestion.unclassified_date);
    const match=element("div",undefined,"image-match");
    const searchLabel=element("label","Filtrera tidigare poster"), search=element("input");search.type="search";search.autocomplete="off";search.placeholder="Mottagare eller referens";searchLabel.append(search);row.search=search;
    const identityLabel=element("label","Är detta en ny eller en tidigare sparad post?"), identity=element("select");identity.required=true;identity.dataset.field="identity";identityLabel.append(identity);row.identity=identity;
    match.append(searchLabel,identityLabel);box.append(match);
    const previous=element("details"), previousText=element("pre");previous.hidden=true;previous.append(element("summary","Visa tidigare uppgifter"),previousText);box.append(previous);row.previous=previous;row.previousText=previousText;
    if(["payment","booked_transaction"].includes(type))addLink(row,match,"linked_invoice_id","Betalar en tidigare importerad faktura");
    if(["direct_debit","booked_transaction"].includes(type))addLink(row,match,"linked_payment_id","Hör till ett tidigare betalningsuppdrag");
    if(Object.keys(row.links).length)box.append(element("p","En tom koppling ändrar inte tidigare sparade kopplingar. Granska alla kopplingar i förhandsgranskningen.","small muted"));
    search.addEventListener("input",()=>fillMatches(row));identity.addEventListener("change",()=>showPrevious(row));
    rows.push(row);$("image-records").append(box);fillMatches(row);
  }
  function addLink(row, container, name, title) {
    const label=element("label",title), select=element("select");select.dataset.field=name;label.append(select);container.append(label);row.links[name]=select;
  }
  async function loadCandidates(token) {
    if(!job)return;
    const id=job.id, type=types[job.view_type], wanted=new Set([type]);
    if(["payment","booked_transaction"].includes(type))wanted.add("invoice");
    if(["direct_debit","booked_transaction"].includes(type))wanted.add("payment");
    matchesReady=false;$("image-preview-button").disabled=true;
    const values=await Promise.all([...wanted].map(async recordType=>[recordType,await api(`${path(id,"/candidates")}?${new URLSearchParams({record_type:recordType})}`)]));
    if(token!==epoch || job?.id!==id)return;
    candidatesByType=Object.fromEntries(values.map(([key,result])=>[key,result.records || []]));
    matchesReady=true;$("image-preview-button").disabled=false;
    for(const row of rows)fillMatches(row);
  }
  async function showJob(value, accountName, token) {
    if(token!==epoch)return;
    job=value;pendingAccount=null;$("image-upload-form").hidden=true;$("image-review").hidden=false;
    $("image-context").textContent=`${bankName(job.bank)} · ${job.source_user_alias} · ${viewNames[job.view_type]} · Plan: ${accountName}${job.source_account_alias?` · Källkonto: ${job.source_account_alias}`:""}`;
    $("image-original").src=path(job.id,"/image");$("image-open-original").href=path(job.id,"/image");
    $("image-ocr-text").textContent=job.ocr?.text || "Ingen text kunde läsas automatiskt.";
    const warnings=[...(job.ocr?.warnings || [])];
    if(job.ocr?.status==="unavailable" && !warnings.includes("OCR_UNAVAILABLE"))warnings.push("OCR_UNAVAILABLE");
    else if(job.ocr?.status==="failed" && !warnings.includes("OCR_FAILED"))warnings.push("OCR_FAILED");
    warningsInto($("image-ocr-warnings"),warnings);
    $("image-observed-at").value="";$("image-observed-at").max=localTimestamp(job.captured_at);
    const zone=Intl.DateTimeFormat().resolvedOptions().timeZone;
    $("image-timezone").textContent=`Datum och klockslag anges i din enhets tidszon (${zone}). Lämna exakta banktider tomma om de är okända.`;
    $("image-expires").textContent=`Granskningen går ut ${instant(job.expires_at)}. Bilden tas bort efter sparning, avbrott eller utgång.`;
    const suggestions=job.ocr?.suggestions?.length?job.ocr.suggestions:[{}];
    for(const item of suggestions.slice(0,50))addRecord(item);
    expiryTimer=setTimeout(()=>{if(token===epoch){reset({remove:true});say(labels.IMAGE_JOB_EXPIRED,true);}},Math.max(0,new Date(job.expires_at).valueOf()-Date.now()));
    await loadCandidates(token);
  }
  function reviewPayload() {
    if(!job || !matchesReady)throw new Error("Tidigare poster behöver hämtas innan du kan granska importen. Försök med Uppdatera tidigare poster.");
    if(!rows.length)throw new Error("Lägg till minst en post från bilden.");
    if(!$("image-review-form").reportValidity())return null;
    if(!$("image-observation-confirmed").checked || !$("image-review-confirmed").checked)throw new Error(labels.IMAGE_REVIEW_REQUIRED);
    const observed=isoTimestamp($("image-observed-at").value);
    if(!observed || new Date(observed)>new Date(job.captured_at))throw new Error("Tidpunkten för bankuppgifterna får inte ligga efter bilduppladdningen.");
    return {
      observed_at:observed,observation_confirmed:true,review_confirmed:true,confirm_account_mapping:true,
      records:rows.map(row=>{
        if(!row.identity.value)throw new Error(labels.IMAGE_MATCH_REQUIRED);
        const record={record_type:row.type};
        for(const [name,field] of Object.entries(row.fields)) {
          const value=field.input.value.trim();
          record[name]=field.kind==="minor"?minorAmount(value,row.type==="balance"):field.kind==="instant"?isoTimestamp(value):field.kind==="boolean"?(value===""?null:value==="true"):value || null;
        }
        if(row.type==="booked_transaction")record.payment_state="booked";
        return {client_id:row.id,decision:row.identity.value==="new"?"new":"existing",existing_record_id:row.identity.value==="new"?null:row.identity.value.slice(9),linked_invoice_id:row.links.linked_invoice_id?.value || null,linked_payment_id:row.links.linked_payment_id?.value || null,record};
      }),
    };
  }
  function displayPreview(preview) {
    imagePreviewId=preview.preview_id;
    $("image-preview-summary").textContent=`${preview.counts.records} poster: ${preview.counts.new} nya, ${preview.counts.updated} uppdaterade och ${preview.counts.older} äldre observationer. Granska särskilt status och kopplingar.`;
    warningsInto($("image-preview-warnings"),preview.warnings);
    const body=$("image-preview-rows");body.replaceChildren();
    for(const item of preview.records || []) {
      const tr=element("tr"), name=cell(tr,`${typeNames[item.record_type] || item.record_type} · ${item.counterparty || ""}`);
      if(item.reference)name.append(element("small",`Referens ${item.reference}`));
      cell(tr,recordMoney(item),"number");cell(tr,item.status_original || item.payment_state || item.invoice_state || item.balance_type || "Okänd");
      cell(tr,({new:"Ny",updated:"Uppdaterad",unchanged:"Oförändrad",older:"Äldre",conflicts:"Konflikt"})[item.import_action] || item.import_action || "—");body.append(tr);
    }
    $("image-preview-json").textContent=JSON.stringify(preview,null,2);$("image-preview").hidden=false;
  }

  $("image-view").addEventListener("change",updateScopeHint);
  $("image-upload-form").addEventListener("submit",event=>{
    event.preventDefault();
    if(!$("image-upload-form").reportValidity())return;
    const file=$("image-file").files[0], accountId=$("account").value, accountName=$("account").selectedOptions[0]?.textContent;
    if(!file || !accountId){say("Välj en räkningsplan och en skärmbild först.",true);return;}
    if(file.size>8*1024*1024){say(labels.IMAGE_TOO_LARGE,true);return;}
    const contentType=file.type==="image/jpg"?"image/jpeg":file.type || (/\.png$/i.test(file.name)?"image/png":/\.jpe?g$/i.test(file.name)?"image/jpeg":"");
    if(!["image/png","image/jpeg"].includes(contentType)){say(labels.IMAGE_FORMAT_UNSUPPORTED,true);return;}
    const query=new URLSearchParams({bank:$("image-bank").value,account_id:accountId,source_user_alias:$("image-owner").value.trim(),view_type:$("image-view").value});
    if($("image-source-account").value.trim())query.set("source_account_alias",$("image-source-account").value.trim());
    reset({remove:true});pendingAccount=accountId;$("image-upload-fields").disabled=true;$("image-upload").textContent="Läser bilden lokalt…";
    const requestCsrf=csrf;
    void guarded(async token=>{
      try {
        const result=await api(`/api/image-import/jobs?${query}`,{method:"POST",headers:{"Content-Type":contentType},body:file});
        if(token!==epoch){if(result.job?.id && requestCsrf===csrf)purge(result.job.id);return;}
        if(result.already_imported){pendingAccount=null;say("Den här bilden har redan importerats. Inga nya poster skapades.");return;}
        await showJob(result.job,accountName,token);
      } finally {
        if(token===epoch){pendingAccount=null;$("image-upload-fields").disabled=false;$("image-upload").textContent="Läs bilden";}
      }
    });
  });
  $("image-observed-now").addEventListener("click",()=>{if(job){$("image-observed-at").value=localTimestamp(job.captured_at);$("image-observation-confirmed").checked=false;invalidate();}});
  $("image-add-record").addEventListener("click",()=>void guarded(async()=>addRecord()));
  $("image-review-form").addEventListener("input",event=>{
    invalidate();
    if(event.target.id==="image-observed-at")$("image-observation-confirmed").checked=false;
    if(!["image-review-confirmed","image-observation-confirmed"].includes(event.target.id))$("image-review-confirmed").checked=false;
  });
  $("image-review-form").addEventListener("change",invalidate);
  $("image-review-form").addEventListener("submit",event=>{
    event.preventDefault();
    void guarded(async token=>{
      const payload=reviewPayload();if(!payload)return;
      invalidate();const currentRevision=revision, id=job.id;$("image-preview-button").disabled=true;$("image-message").hidden=true;
      try {
        const result=await api(path(id,"/preview"),{method:"POST",body:JSON.stringify(payload)});
        if(token!==epoch || currentRevision!==revision || job?.id!==id)return;
        displayPreview(result);
      } finally {if(token===epoch)$("image-preview-button").disabled=!matchesReady;}
    });
  });
  $("image-commit").addEventListener("click",()=>void guarded(async token=>{
    if(!imagePreviewId || !job)return;
    const id=job.id, preview=imagePreviewId;
    $("image-review-fields").disabled=true;$("image-commit").disabled=true;$("image-cancel").disabled=true;
    try {
      const receipt=await api(path(id,"/commit"),{method:"POST",body:JSON.stringify({preview_id:preview})});
      if(token!==epoch || job?.id!==id)return;
      reset();const freshToken=epoch;
      const saved=receipt.replayed?"Bildens import var redan sparad. Inga dubbletter skapades.":"Bildimporten är sparad. Bilden har tagits bort från granskningsytan.";
      say(saved);
      try { await refresh(); }
      catch(error) { if(freshToken===epoch && csrf)say(`${saved} Översikten kunde inte uppdateras: ${error.message}`,true); }
    } finally {
      if(token===epoch){$("image-review-fields").disabled=false;$("image-commit").disabled=false;$("image-cancel").disabled=false;}
    }
  }));
  $("image-cancel").addEventListener("click",()=>{
    const id=job?.id;reset();
    if(!id)return;
    void guarded(async token=>{await api(path(id),{method:"DELETE",body:"{}"});if(token===epoch)say("Bildimporten är avbruten och granskningsbilden borttagen.");});
  });
  const reload=element("button","Uppdatera tidigare poster","quiet");reload.id="image-reload-candidates";reload.type="button";
  reload.addEventListener("click",()=>{invalidate();void guarded(loadCandidates);});
  $("image-add-record").after(reload);
  document.addEventListener("finance:signed-out",()=>reset({personal:true}));
  document.addEventListener("finance:signed-in",event=>{if(!$("image-owner").value)$("image-owner").value=event.detail.username;});
  document.addEventListener("finance:account",event=>{
    if((job && job.account_id!==event.detail.id) || (pendingAccount && pendingAccount!==event.detail.id)){reset({remove:true});say("Bildgranskningen avbröts när du bytte räkningsplan. Välj bilden igen för den nya planen.");}
  });
  if($("username").textContent)$("image-owner").value=$("username").textContent;
  updateScopeHint();
})();
