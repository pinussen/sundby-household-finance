"use strict";
const $ = id => document.getElementById(id);
let csrf = "", overview = null, previewId = null, today = "";
let overviewEpoch = 0, previewEpoch = 0, sessionEpoch = 0;
let activePlans=[], archivedPlans=[];
const money = value => {
  if (value === null || value === undefined) return "Okänt";
  const n = BigInt(String(value)), a = n < 0n ? -n : n;
  return `${n < 0n ? "−" : ""}${(a / 100n).toLocaleString("sv-SE")},${String(a % 100n).padStart(2, "0")} kr`;
};
const recordMoney = item => (!item.currency || item.currency === "SEK") ? money(item.amount_minor) : `Ej omräknat (${item.currency})`;
const day = value => value ? String(value).slice(0, 10) : "Okänt datum";
const instant = value => value ? new Date(value).toLocaleString("sv-SE", {timeZone: "Europe/Stockholm"}) : "Okänd tid";
const bankName = value => ({seb:"SEB", nordea:"Nordea"})[value] || value || "Okänd källa";
const labels = {
  AUTH_INVALID_CREDENTIALS: "Fel användarnamn eller lösenord.", AUTH_REQUIRED: "Logga in för att fortsätta.",
  AUTH_TRY_LATER: "För många inloggningsförsök. Vänta en minut.", PREVIEW_STALE: "Underlaget har ändrats. Gör en ny förhandsgranskning.",
  PREVIEW_EXPIRED: "Förhandsgranskningen har gått ut. Granska filen igen.", BATCH_CONFLICT: "Importens ID har redan använts för ett annat innehåll.",
  ACCOUNT_NOT_MAPPED: "Kontokopplingen behöver bekräftas.", DATABASE_OPERATION_FAILED: "Databasen kunde inte användas. Försök igen när anslutningen fungerar.",
  SOURCE_ACCOUNT_SCOPE_CONFLICT: "Den här planen innehåller redan ett annat konto från samma källa. Använd en separat räkningsplan för det andra kontot.",
  MULTIPLE_ACCOUNT_SCOPES: "Filen innehåller flera källkonton. Läs in dem separat i var sin räkningsplan.",
  INVALID_REQUEST: "Kontrollera uppgifterna och försök igen.", INVALID_SCHEMA: "Filen följer inte importformatet.", IMPORT_TOO_LARGE: "Filen är för stor. Högst 2 MiB tillåts.",
  PARTIAL_COLLECTION: "En vy är bara delvis inläst.", UNKNOWN_AMOUNT: "En kostnad saknar känt belopp.", UNKNOWN_DATE: "En kostnad saknar känt datum.",
  STALE_BALANCE: "Saldot är gammalt och behöver uppdateras.", STALE_COLLECTION: "En del av underlaget är gammalt.",
  UNKNOWN_BALANCE: "Bokfört startsaldo saknas eller är oklart.", POSSIBLE_DOUBLE_PAYMENT: "Flera uppdrag kan betala samma faktura.",
  RECONCILIATION_REQUIRED: "En bokförd händelse behöver stämmas av mot saldot.", INCOMPLETE_COVERAGE: "Underlaget täcker inte hela den valda vyn.",
  UNKNOWN_DIRECT_DEBIT_AMOUNT: "Autogirobelopp saknas.", UNRESOLVED_LINK: "En koppling mellan poster behöver kontrolleras.",
  SYNTHETIC_EXAMPLE: "Helt påhittade testuppgifter.", ACCOUNT_MAPPING_CONFIRMED: "Uppgifterna har kopplats till valt konto.",
  INCOMPLETE_COLLECTION: "Avläsningen omfattar bara en del av vyn.", AMOUNT_UNKNOWN: "Beloppet är okänt.", DATE_UNKNOWN: "Datumet är okänt.",
  COLLECTION_COVERAGE_UNVERIFIED: "De avlästa raderna är sparade, men tillägget kan inte bekräfta att hela banklistan var inläst.",
  COLLECTION_READ_FAILED: "Senaste avläsningen misslyckades. Läs vyn igen.",
  OVERDUE_EVENT: "En tidigare förfallen kostnad behöver hanteras nu.", FUNDING_DEADLINE_UNKNOWN: "Exakt täckningsdatum saknas; förfallodagen används som uppskattning.",
  UNCERTAIN_INCOME: "En väntad insättning är osäker och tas inte med i det försiktiga scenariot.", FUTURE_OBSERVATION: "En observation ligger efter valt visningsdatum.",
  COVERAGE_ENDS_BEFORE_HORIZON: "Underlaget täcker inte hela prognosperioden.", MISSING_COLLECTION: "Inte inläst ännu.",
  COVERAGE_STARTS_AFTER_PLAN: "Underlaget börjar efter prognosens startdatum.", FILTERED_COLLECTION: "Vyn är filtrerad och visar bara vissa statusar.",
  MATCH_REVIEW_REQUIRED: "En koppling eller motstridig observation behöver granskas.", LINK_TARGET_MISSING: "Den länkade posten saknas i underlaget.",
  LINK_CURRENCY_OR_DIRECTION_MISMATCH: "Länkade poster har olika valuta eller betalningsriktning.", CONFLICTING_LINKS: "Postens kopplingar är motstridiga.",
  BOOKED_BALANCE_MISSING: "Bokfört saldo saknas.", AVAILABLE_BALANCE_ONLY: "Endast disponibelt saldo finns; startpunkten är preliminär.",
  BALANCE_RECONCILIATION_REQUIRED: "En bokföring behöver stämmas av mot saldots tidpunkt.", RESERVATIONS_UNRECONCILED: "Reservationernas påverkan på saldot är oklar.",
  BALANCE_DIFFERENCE_UNRECONCILED: "Skillnaden mellan bokfört och disponibelt saldo är inte förklarad.", RESERVATION_AMOUNT_MISMATCH: "Reservationen och den länkade betalningen har olika belopp.",
  UNCONFIRMED_PAYMENT: "Betalningen saknar säkert utförandeunderlag.", PAYMENT_FOR_CANCELLED_INVOICE: "Ett uppdrag är kopplat till en makulerad faktura.",
  INVOICE_STILL_OPEN: "Fakturan ligger fortfarande öppen trots bokförd betalning.", INVOICE_NOT_PROVEN_PAID: "Fakturan är hanterad men betalningen är inte bekräftad.",
  PAYMENT_STATUS_UNCONFIRMED: "En faktura saknar betalningsstatus. Läs Kommande transaktioner för att kontrollera om den är inlagd för betalning.",
  PLAN_SOURCE_MOVED: "Källan har flyttats till en annan räkningsplan. Använd dess nya plan.",
  PLAN_MOVE_STALE: "Underlaget ändrades efter granskningen. Förhandsgranska igen.",
  PLAN_MOVE_BLOCKED: "Flytten är inte längre säker. Förhandsgranska igen.",
  PLAN_MOVE_PREVIEW_INVALID: "Flyttens förhandsgranskning är ogiltig. Förhandsgranska igen.",
  PLAN_MOVE_PREVIEW_EXPIRED: "Flyttens förhandsgranskning har gått ut.",
  PLAN_ARCHIVED: "Räkningsplanen är arkiverad. Återställ den innan import.",
  BANKING_PLAN_ARCHIVED: "Räkningsplanen är arkiverad. Återställ den först.",
  PLAN_HAS_ACTIVE_CONNECTIONS: "Ta först bort aktiva kopplingar och hantera väntande importer.",
  PLAN_NAME_EXISTS: "En räkningsplan med det namnet finns redan.",
  PLAN_NAME_INVALID: "Ange ett giltigt namn.",
  PLAN_NOT_FOUND: "Räkningsplanen finns inte.",
  BANKING_ADMIN_REQUIRED: "Bankadministration kräver ett särskilt administratörskonto.",
  BANKING_BALANCE_HISTORY_CONFLICT: "Räkningsplanen har tidigare saldon från ett annat bankkonto. Skapa en ny plan.",
  BANKING_BALANCE_BINDING_CONFLICT: "Kontot eller räkningsplanen är redan kopplat.",
  BANKING_BALANCE_CONSENT_REQUIRED: "Medgivandet saknar rätt att läsa saldon. Förnya medgivandet.",
  BANKING_BINDING_CHANGED: "Kopplingen har ändrats. Uppdatera listan.",
  BANKING_CALLBACK_INVALID: "Callback-adressen är felaktig. Starta en ny auktorisering.",
  BANKING_CALLBACK_EXPIRED_OR_USED: "Auktoriseringen har gått ut eller redan använts. Starta en ny.",
  ENABLE_BANKING_HTTP_429: "Bankens anropsgräns är nådd. Se spärrtiden under Inställningar.",
  BANKING_RATE_LIMIT_PAUSED: "Bankhämtning pausad efter anropsgräns. Se Inställningar för tidigaste nästa försök.",
  BANKING_BUSY: "Banksynken pågår. Försök igen när den är klar.",
  BANKING_RECONCILE_BINDING_REQUIRED: "Den valda räkningsplanen behöver en uttrycklig bankkontokoppling.",
  BANKING_SESSION_EXPIRED: "Bankmedgivandet har löpt ut och behöver förnyas.",
  BANKING_RECONCILE_TOO_MANY: "För många transaktioner. Välj en kortare period.",
  BANKING_RECONCILE_SELECTION_CONFLICT: "Valen krockar. Samma betalning eller faktura kan inte kopplas två gånger.",
  BANKING_RECONCILE_STALE: "Underlaget har ändrats. Hämta nya matchningar.",
  BANKING_RECONCILE_PREVIEW_INVALID: "Granskningsunderlaget är inte tillgängligt. Hämta nya matchningar.",
  BANKING_CONFIGURATION_INVALID: "Bankanslutningens konfiguration saknas.",
  AMEX_OVERLAP_REVIEW_REQUIRED: "Möjliga dubbletter behöver granskas. Inget har importerats.",
  AMEX_PREVIEW_STALE: "Underlaget har ändrats. Gör en ny förhandsgranskning.",
  AMEX_PDF_TOTAL_MISMATCH: "PDF:ens transaktioner stämmer inte med fakturans totalsummor. Inget importeras.",
  AMEX_PDF_LAYOUT_UNSUPPORTED: "Fakturans layout stöds inte ännu.",
  AMEX_CARD_AMBIGUOUS: "Kortets maskerade nummer kan inte kopplas entydigt.",
  AMEX_REFERENCE_CONFLICT: "Samma referens har olika transaktionsuppgifter. Importen stoppades.",
  INVOICE_IDENTITY_AMBIGUOUS: "Flera fakturaobservationer kan avse samma faktura. Kontrollera dem.",
  UNKNOWN_STATUS: "Betalningsstatus saknas i underlaget.",
  MISSING_STABLE_ID: "Posten saknar en säker identitet och behöver kopplas till rätt tidigare post.",
  OBSERVATION_CONFLICT: "Motstridiga uppgifter om samma post behöver kontrolleras.",
  FUTURE_BOOKING: "En bokförd händelse har ett framtida datum och behöver kontrolleras.",
  DIRECT_DEBIT_AMOUNT_UNKNOWN: "En autogirodragning saknar känt belopp.",
  RESERVATION_AMOUNT_UNKNOWN: "En reservation saknar känt belopp.",
  RULE_DATE_UNKNOWN: "En återkommande kostnad saknar känt datum.",
  IMPORT_REVIEW_PENDING: "Några avlästa rader återstår att granska under Import.",
  ROWS_REJECTED: "Några rader kunde inte läsas och ingår inte i avläsningen.",
  TRUNCATED: "Avläsningen nådde sin gräns och kan ha utelämnat rader.",
  INVALID_FORECAST_OPTIONS: "Kontrollera datum, period och buffert för beräkningen.",
  PAYMENT_EVIDENCE_MISSING: "Betalningsunderlag saknas.", UNCONFIRMED_DIRECT_DEBIT: "Autogirodragningen behöver bekräftas.",
  UNSUPPORTED_CURRENCY: "Valutan räknas inte in i SEK-prognosen.", COLLECTION_OBSERVATION_CONFLICT: "Motstridiga observationer av samma vy behöver granskas.",
  LINK_CLEARED: "Importen tar uttryckligen bort en tidigare koppling mellan poster.",
  LINK_CHANGED: "Importen ändrar en tidigare koppling mellan poster.", LINK_REQUIRES_REVIEW: "En tidigare eller angiven koppling behöver granskas.",
  PARTIAL_EXTENSION_OBSERVATION: "Avläsningen omfattar de rader som gick att läsa i den öppna listan.",
  LOCAL_FINGERPRINT_IDENTITY: "Poster känns igen med synliga uppgifter. Banken har inte lämnat ett unikt post-ID.",
  PLAN_CURRENCY_ASSUMED: "Banklistan saknade valuta för vissa rader. Räkningsplanens valuta används.",
};
const viewNames = {balances:"Saldo",invoices:"Fakturor",payments:"Betalningar",booked_transactions:"Bokförda händelser",direct_debit_mandates:"Autogiromedgivanden",direct_debits:"Autogirodragningar",recurring_rules:"Återkommande poster",reservations:"Reservationer"};
labels.ESTIMATED_PAYMENT_ACCOUNT="Betalningskonto uppskattat från tidigare avstämningar.";
const typeNames = {balance:"Saldo",invoice:"Faktura",payment:"Betalning",booked_transaction:"Bokförd händelse",direct_debit:"Autogiro",direct_debit_mandate:"Medgivande",recurring_rule:"Återkommande post",reservation:"Reservation"};
function message(text, error=false) { $("message").textContent=text; $("message").className=error?"error":""; $("message").hidden=false; }
function clearPreview() { previewEpoch+=1; previewId=null; $("preview").hidden=true; $("preview-json").textContent=""; $("preview-rows").replaceChildren(); }
function signedOut() {
  sessionEpoch+=1;overviewEpoch+=1;csrf="";overview=null;activePlans=[];archivedPlans=[];
  $("overview-scope").replaceChildren(new Option("Vald räkningsplan","selected"),new Option("Alla aktiva planer","all"));
  $("plan-scope-note").hidden=true;$("plan-scope-note").textContent="";
  for(const id of ["all-plan-overview","unassigned-overview","plan-record-summary","payment-chart","payment-history-rows"])$(id).replaceChildren();
  document.dispatchEvent(new Event("finance:signed-out"));
  clearPreview();$("dashboard").hidden=true;$("results").hidden=true;$("identity").hidden=true;$("login-panel").hidden=false;
  for(const id of ["invoice-rows","event-rows","daily-rows","payment-rows","unknown-rows","observations","chart","warnings","coverage-warnings","account"])$(id).replaceChildren();
  for(const id of ["balance-value","minimum-value","topup-value","action-value","payment-total-value","payment-next-value","payment-estimate-value"])$(id).textContent="—";
  for(const id of ["balance-info","topup-info","payment-next-info","payment-summary","scenario-summary","warnings-summary","username"])$(id).textContent="";
  $("warnings-panel").hidden=true;$("message").hidden=true;$("message").textContent="";
  $("import-form").reset();$("account-form").reset();updatePlanMirrors();
}
async function api(path, options={}) {
  const method=options.method || "GET";
  const headers={...(options.headers || {})};
  if(method!=="GET") { headers["X-Household-Request"]="1"; headers["X-CSRF-Token"]=csrf; headers["Content-Type"]=headers["Content-Type"] || "application/json"; }
  const response=await fetch(path,{...options,headers,credentials:"same-origin",cache:"no-store"});
  const data=await response.json();
  if(!response.ok) { if(response.status===401 && path!=="/api/login") signedOut(); throw new Error(labels[data.error] || `Åtgärden kunde inte slutföras (${data.error || response.status}).`); }
  return data;
}
function cell(row,text,className="") { const td=document.createElement("td"); td.textContent=text; td.className=className; row.append(td); return td; }
function noRows(tbody,columns,label) { if(!tbody.children.length) { const tr=document.createElement("tr");const td=cell(tr,label);td.colSpan=columns;tbody.append(tr); } }
function warningText(warning) {
  const value=typeof warning==="string"?{code:warning}:warning || {};
  const count=value.count || 1;
  let label=labels[value.code] || "En uppgift i underlaget behöver kontrolleras.";
  if(value.code==="PAYMENT_STATUS_UNCONFIRMED" && count>1)label=`${count} fakturor saknar betalningsstatus. Läs Kommande transaktioner för att kontrollera vilka som är inlagda för betalning.`;
  else if(value.code==="INVOICE_NOT_PROVEN_PAID" && count>1)label=`${count} hanterade fakturor saknar bekräftad betalning.`;
  else if(count>1)label+=` Gäller ${count} poster.`;
  return value.view_type?`${viewNames[value.view_type] || "Underlag"}: ${label}`:label;
}
function groupWarnings(values) {
  const groups=new Map();
  for(const warning of values || []) {
    const value=typeof warning==="string"?{code:warning}:warning;
    if(!value || typeof value.code!=="string")continue;
    const key=JSON.stringify([value.code,value.view_type || null]);
    if(!groups.has(key))groups.set(key,{code:value.code,view_type:value.view_type,records:new Set()});
    if(value.record_id)groups.get(key).records.add(value.record_id);
  }
  return [...groups.values()].map(({records,...value})=>({...value,count:Math.max(1,records.size)}));
}
function warningsInto(target,values) { target.replaceChildren();for(const warning of groupWarnings(values)) { const li=document.createElement("li");li.textContent=warningText(warning);target.append(li); } }
const informationWarnings=new Set([
  "MISSING_COLLECTION","COLLECTION_COVERAGE_UNVERIFIED","PAYMENT_STATUS_UNCONFIRMED","UNKNOWN_STATUS",
  "FUNDING_DEADLINE_UNKNOWN","PARTIAL_EXTENSION_OBSERVATION","LOCAL_FINGERPRINT_IDENTITY",
  "PLAN_CURRENCY_ASSUMED","ACCOUNT_MAPPING_CONFIRMED","SYNTHETIC_EXAMPLE",
]);
function renderOverviewWarnings(values,provisional) {
  const warnings=values || [], attention=[], information=[];
  for(const warning of warnings)(informationWarnings.has(typeof warning==="string"?warning:warning.code)?information:attention).push(warning);
  warningsInto($("warnings"),attention);warningsInto($("coverage-warnings"),information);
  $("attention-warning-group").hidden=!attention.length;
  $("coverage-warning-group").hidden=!information.length;
  $("warnings-panel").hidden=!provisional && !warnings.length;
  $("warnings-panel").classList.toggle("has-attention",Boolean(attention.length));
  $("warnings-summary").textContent=provisional
    ? "Beräkningen utgår från det som har lästs in. Kostnader som saknas i underlaget kan tillkomma."
    : "Beräkningen utgår från det importerade underlaget.";
}
function minorInput() { const value=$("buffer").value.trim().replace(",",".");if(!/^\d+(\.\d{1,2})?$/.test(value)) throw new Error("Ange bufferten i kronor, med högst två decimaler.");const [whole,fraction=""]=value.split(".");return String(BigInt(whole)*100n+BigInt(fraction.padEnd(2,"0"))); }
function preferenceKey(){return "household-finance-plan:"+$("username").textContent;}
function readPreference(){try{return JSON.parse(localStorage.getItem(preferenceKey())||"null")||{};}catch{return {};}}
function storePreference(){
  if(!csrf)return;
  try{localStorage.setItem(preferenceKey(),JSON.stringify({account:$("account").value,scope:$("overview-scope").value}));}catch{}
}
function scopeTarget(){
  const scope=$("overview-scope").value;
  return scope==="all"?"all":scope.startsWith("archive:")?scope.slice(8):$("account").value||"all";
}
function currentTab(){return document.querySelector('#panel-tabs [aria-selected="true"]')?.dataset.tab||"overview";}
function updatePlanMirrors(){
  const main=$("account");
  for(const id of ["sync-plan-select","amex-plan-select"]){
    const select=$(id);
    const previous=select.value;
    select.replaceChildren();
    if(id==="amex-plan-select")select.append(new Option("Välj importplan",""));
    for(const option of main.options)select.append(new Option(option.textContent,option.value));
    if(id==="sync-plan-select")select.value=main.value;
    else if([...select.options].some(o=>o.value===previous))select.value=previous;
  }
}
function applyPanelScope(){
  const tab=currentTab(),forecast=["overview","bills"].includes(tab),planAction=["import","reconcile"].includes(tab);
  $("controls").hidden=!(forecast||planAction);
  $("plan-control").hidden=forecast&&$("overview-scope").value!=="selected";
  $("overview-scope-control").hidden=!forecast;
  $("as-of-control").hidden=!forecast;
  $("days-control").hidden=!forecast;
  $("overview-refresh").hidden=!forecast;
  $("buffer-control").hidden=tab!=="overview"||$("buffer").disabled;
  $("empty-account").hidden=!(forecast||planAction)||activePlans.length>0;
  $("plan-scope-note").hidden=!(forecast||planAction);
}
function scopeNote(){
  const scope=$("overview-scope").value;
  const name=$("account").selectedOptions[0]?.textContent||"Ingen aktiv plan";
  $("plan-control-label").textContent=currentTab()==="import"?"Importplan":currentTab()==="reconcile"?"Plan för avstämning":scope==="selected"?"Räkningsplan":"Vald plan (vid enskild visning)";
  const archive=archivedPlans.find(p=>"archive:"+p.id===scope);
  $("plan-scope-note").textContent=scope==="all"?
    "Prognos och räkningar: alla aktiva planer.":
    archive?"Visar arkiverad plan: "+archive.alias+". Endast läsning; import använder vald aktiv plan.":
    "Prognos och räkningar för "+name+".";
  if(currentTab()==="import")$("plan-scope-note").textContent="Importdestination: "+name+".";
  if(currentTab()==="reconcile")$("plan-scope-note").textContent="Avstämning av bankkontot kopplat till "+name+".";
  applyPanelScope();
}
async function loadAccounts(){
  const generation=sessionEpoch,data=await api("/api/accounts");
  if(generation!==sessionEpoch||!csrf)return 0;
  const first=!activePlans.length&&!archivedPlans.length&&!$("account").value;
  const saved=first?readPreference():{account:$("account").value,scope:$("overview-scope").value};
  activePlans=data.accounts||[];archivedPlans=data.archived_accounts||[];
  $("account").replaceChildren();
  for(const p of activePlans)$("account").append(new Option(p.alias,p.id));
  if(activePlans.some(p=>p.id===saved.account))$("account").value=saved.account;
  $("overview-scope").replaceChildren(new Option("Vald räkningsplan","selected"),new Option("Alla aktiva planer","all"));
  for(const p of archivedPlans)$("overview-scope").append(new Option("Arkiverad: "+p.alias,"archive:"+p.id));
  const options=[...$("overview-scope").options];
  $("overview-scope").value=options.some(o=>o.value===saved.scope)&&!(saved.scope==="selected"&&!activePlans.length)?
    saved.scope:(activePlans.length===1?"selected":"all");
  $("overview-scope").options[0].disabled=!activePlans.length;
  updatePlanMirrors();scopeNote();
  return activePlans.length;
}
async function refresh(){
  const requestEpoch=++overviewEpoch;
  updatePlanMirrors();
  document.dispatchEvent(new CustomEvent("finance:account",{detail:{id:$("account").value}}));
  clearPreview();$("results").hidden=true;
  scopeNote();storePreference();
  const q=new URLSearchParams({account_id:scopeTarget(),as_of:$("as-of").value,days:$("days").value,buffer_minor:minorInput()});
  const result=await api("/api/overview?"+q);
  if(requestEpoch!==overviewEpoch)return;
  overview=result;renderOverview();applyPanelScope();
  document.dispatchEvent(new Event("finance:overview-updated"));
}
function viewArchivedPlan(id){
  const value="archive:"+id;
  if(![...$("overview-scope").options].some(o=>o.value===value))return;
  $("overview-scope").value=value;
  window.financeTabs?.show("overview");
  void safely(refresh);
}
const billPriority = {failed:0, needs_review:1, action_required:2, draft:3, status_unknown:4,
  scheduled:5, cancelled:6, booked:7, paid:7, completed:7};
function compareBills(a,b){
  const priority = row => billPriority[row.status] ?? (row.action_required ? 2 : 5);
  const rank = priority(a);
  if(rank!==priority(b))return rank-priority(b);
  const date = row => (rank===7 ? row.booked_dates?.slice().sort().at(-1) : null)
    || row.invoice_due_date || row.bank_payment_dates?.slice().sort()[0];
  const left=date(a), right=date(b);
  if(left && right && left!==right)return rank===7 ? right.localeCompare(left) : left.localeCompare(right);
  if(Boolean(left)!==Boolean(right))return left ? -1 : 1;
  return (a.counterparty||"").localeCompare(b.counterparty||"","sv");
}
function renderInvoices() {
  const body=$("invoice-rows");body.replaceChildren();const filter=$("invoice-filter").value;
  for(const item of [...(overview.status_rows||overview.invoices||[]),...(overview.unassigned?.status_rows||overview.unassigned?.invoices||[])].sort(compareBills)) {
    if(filter==="action"&&!item.action_required)continue;
    if(filter==="unassigned"&&item.allocation?.kind!=="unassigned")continue;
    if(filter==="learned"&&item.allocation?.kind!=="learned")continue;
    if(filter==="waiting"&&!/scheduled|waiting|scheduled_waiting/.test(item.status))continue;
    if(filter==="booked"&&!/booked|paid|completed/.test(item.status))continue;
    const tr=document.createElement("tr"),name=cell(tr,item.counterparty || "Okänd mottagare");const ref=document.createElement("small");ref.textContent=`${[...new Set((item.sources || [{source:item.source}]).map(s=>s.source==="amex-pdf"?"Amex PDF":bankName(s.source)))].join(" + ")} · ${item.reference?`Referens ${item.reference}`:"Ingen referens"}`;name.append(ref);
    if(item.plan_alias||item.allocation){const plan=document.createElement("small");
      plan.textContent=item.allocation?.kind==="unassigned"?"Betalningskonto okänt":item.plan_alias?"Plan: "+item.plan_alias:"Betalningskonto knutet till vald plan";
      if(item.allocation?.kind==="reference_match")plan.textContent+=" · Entydig OCR-match (beräknad)";
      if(item.allocation?.kind==="review")plan.textContent+=" · Kontokoppling behöver granskas";
      if(item.allocation?.kind==="learned")plan.textContent+=" · Uppskattat konto ("+item.allocation.evidence_count+" tidigare avstämningar)";
      name.append(plan);}
    const amountCell=cell(tr,recordMoney(item),"number");
    if(item.direction==="in"){amountCell.prepend(document.createTextNode("+"));}
    if(item.remaining_minor!=null&&item.amount_minor!=null&&BigInt(item.remaining_minor)>0n&&BigInt(item.remaining_minor)<BigInt(item.amount_minor)){
      const remaining=document.createElement("small");remaining.textContent="Kvar: "+money(item.remaining_minor);amountCell.append(remaining);
    }
    const dates=cell(tr,item.invoice_due_date?day(item.invoice_due_date):"");
    const paymentDates=Array.isArray(item.bank_payment_dates)?item.bank_payment_dates.filter(Boolean):[];
    if(item.invoice_due_date){
      const label=document.createElement("small");label.textContent="Förfallodag";dates.append(label);
    }
    for(const date of paymentDates){
      const payment=document.createElement(item.invoice_due_date?"small":"div");
      payment.textContent=`Betalningsdag: ${day(date)}`;dates.append(payment);
    }
    for(const date of item.booked_dates||[]){const booked=document.createElement("small");booked.textContent="Bokförd: "+day(date);dates.append(booked);}
    if(!item.invoice_due_date&&item.kind!=="payment"&&item.kind!=="booked_transaction"){
      const missing=document.createElement(paymentDates.length?"small":"span");
      missing.textContent="Förfallodag okänd";dates.append(missing);
    }
    const status=cell(tr,"");const badge=document.createElement("span");badge.className=`badge ${item.action_required?"action":/booked|paid|completed/.test(item.status)?"done":"waiting"}`;badge.textContent=item.label || item.status;status.append(badge);
    if(item.status_original){const evidence=document.createElement("small");evidence.textContent=`${item.evidence_kind==="bank_ui"?"Avläst status":"Status i underlaget"}: ${item.status_original}`;status.append(evidence);}
    if(item.evidence?.length||item.warnings?.length){
      const details=document.createElement("details"),summary=document.createElement("summary");
      summary.textContent="Underlag ("+(item.evidence?.length||0)+")";details.append(summary);
      for(const row of item.evidence||[]){
        const line=document.createElement("small");
        line.textContent=(typeNames[row.record_type]||row.record_type)+" · "+bankName(row.source)+
          (row.record_type==="payment"&&row.payment_state==="draft"?" · "+(row.status_original||"Ej signerad"):"")+
          (row.date?" · "+day(row.date):"")+(row.amount_minor!=null?" · "+recordMoney(row):"");
        details.append(line);
      }
      for(const code of item.warnings||[]){const line=document.createElement("small");line.textContent=labels[code]||code;details.append(line);}
      status.append(details);
    }
    body.append(tr);
  } noRows(body,4,"Inga fakturor i det här urvalet.");
}
function renderScenario() {
  if(!overview || overview.view_mode!=="balance")return;
  const selected=$("scenario").value, scenario=overview.scenarios[selected];
  const body=$("daily-rows");body.replaceChildren();
  for(const item of scenario.daily_forecast || []) {const tr=document.createElement("tr");cell(tr,day(item.date));cell(tr,money(item.minimum_minor),"number");cell(tr,money(item.balance_minor),"number");body.append(tr);}
  $("scenario-summary").textContent=`Lägsta saldo: ${money(scenario.lowest_balance_minor)}. Beräknad påfyllning: ${money(scenario.top_up?.amount_minor)}${overview.provisional?" — ett minimum utifrån det kända underlaget.":"."}`;
  drawForecastChart($("chart"),scenario.daily_forecast||[],"balance_minor","Saldo");
}
function drawForecastChart(chart,raw,key,description){
  chart.replaceChildren();chart.classList.add("forecast-chart");
  const points=raw.filter(p=>p[key]!==null&&p[key]!==undefined);
  if(!points.length){chart.textContent="Inget känt underlag för grafen.";return;}
  const values=points.map(p=>BigInt(String(p[key]))),lo=values.reduce((a,b)=>a<b?a:b),hi=values.reduce((a,b)=>a>b?a:b),span=hi-lo||1n;
  const ns="http://www.w3.org/2000/svg",svg=document.createElementNS(ns,"svg");
  svg.setAttribute("viewBox","0 0 1000 230");svg.setAttribute("role","img");
  svg.setAttribute("aria-label",description+" från "+day(points[0].date)+" till "+day(points.at(-1).date));
  for(const y of [20,110,200]){const line=document.createElementNS(ns,"line");for(const [k,v]of Object.entries({x1:0,x2:1000,y1:y,y2:y,class:"gridline"}))line.setAttribute(k,v);svg.append(line);}
  const yOf=v=>hi===lo?110:200-Number((v-lo)*180n/span);
  if(lo<0n&&hi>0n){const line=document.createElementNS(ns,"line");for(const [k,v]of Object.entries({x1:0,x2:1000,y1:yOf(0n),y2:yOf(0n),class:"zero"}))line.setAttribute(k,v);svg.append(line);}
  const path=document.createElementNS(ns,"path");path.setAttribute("class","line");
  path.setAttribute("d",values.map((v,i)=>(i?"L":"M")+i*1000/Math.max(1,values.length-1)+","+yOf(v)).join(" ")+(values.length===1?" L1000,"+yOf(values[0]):""));svg.append(path);chart.append(svg);
  const ends=document.createElement("div");ends.className="chart-labels";
  for(const point of [points[0],points.at(-1)]){const label=document.createElement("span");label.textContent=day(point.date)+" · "+money(point[key]);ends.append(label);}chart.append(ends);
}
function planCounts(plan){
  const counts=plan.record_counts||{};
  return (counts.invoice??plan.invoices?.length??0)+" fakturaunderlag · "+(counts.payment??0)+" betalningsuppdrag · "+(counts.booked_transaction??0)+" bokförda händelser";
}
function renderAllOverview(){
  $("single-plan-overview").hidden=true;$("all-plan-overview").hidden=false;
  $("buffer-control").hidden=false;$("buffer").disabled=false;
  const host=$("all-plan-overview");host.replaceChildren();
  const heading=document.createElement("h2");heading.textContent="Alla aktiva räkningsplaner";host.append(heading);
  const info=document.createElement("p");info.className="small muted";info.textContent="Varje plan har eget saldo och betalningsbehov. Överskott på ett konto räknas inte av mot underskott på ett annat.";host.append(info);
  if(!overview.plans.length){const p=document.createElement("p");p.textContent="Inga aktiva planer. Skapa eller återställ en under Inställningar.";host.append(p);}
  for(const entry of overview.plans){
    const value=entry.overview,box=document.createElement("section");box.className="panel all-plan-card";
    const top=document.createElement("div");top.className="section-heading";
    const title=document.createElement("h3");title.textContent=entry.alias;top.append(title);
    const open=document.createElement("button");open.type="button";open.className="quiet";open.textContent="Visa plan";
    open.addEventListener("click",()=>{$("account").value=entry.id;$("overview-scope").value="selected";void safely(refresh);});top.append(open);box.append(top);
    const detail=document.createElement("p");detail.className="small muted";detail.textContent=planCounts(value)+" · "+(value.invoices||[]).filter(i=>i.action_required).length+" att hantera";box.append(detail);
    const metrics=document.createElement("div");metrics.className="plan-metrics";
    const noBalance=value.view_mode==="payments_only";
    const fields=noBalance?[["Saldo","Okänt"],["Känt betalningsbehov",money(value.payment_schedule?.total_outgoing_minor)]]:
      [["Bokfört / känt saldo",money(value.balance?.amount_minor)],["Lägsta saldo",money(value.lowest_balance_minor)],["Behöver fyllas på",money(value.top_up?.amount_minor)]];
    for(const [label,amount] of fields){const metric=document.createElement("div"),name=document.createElement("small"),number=document.createElement("strong");name.textContent=label;number.textContent=amount;metric.append(name,number);metrics.append(metric);}box.append(metrics);
    const chart=document.createElement("div");box.append(chart);
    drawForecastChart(chart,noBalance?value.payment_schedule?.daily||[]:value.scenarios?.planned?.daily_forecast||[],
      noBalance?"cumulative_outgoing_minor":"balance_minor",noBalance?"Känt ackumulerat betalningsbehov":"Saldoprognos");
    if(noBalance||value.provisional){const p=document.createElement("p");p.className="small muted";p.textContent=noBalance?"Saldo saknas. Grafen visar bara kända framtida utbetalningar, inte ett nollsaldo.":"Prognosen är preliminär. Öppna planen för att se varningar och källtäckning.";box.append(p);}
    host.append(box);
  }
  for(const key of ["invoices","events","unknown_items","payment_history","status_rows"]){
    overview[key]=overview.plans.flatMap(p=>(p.overview[key]||(key==="status_rows"?p.overview.invoices:[])||[]).map(row=>({...row,plan_alias:p.alias})));
  }
  renderBills();
}
function renderUnassigned(){
  const host=$("unassigned-overview"),value=overview.unassigned;
  host.replaceChildren();host.hidden=!value;
  if(!value)return;
  host.className="panel";
  const heading=document.createElement("h3");heading.textContent="Räkningar utan känt betalningskonto";host.append(heading);
  const text=document.createElement("p");text.textContent=(value.invoices||[]).length+" fakturor · Känt betalningsbehov: "+money(value.payment_schedule?.total_outgoing_minor)+". Ingår inte i enskilda kontons saldoprognos.";host.append(text);
  const button=document.createElement("button");button.type="button";button.className="quiet";button.textContent="Visa räkningar utan konto";
  button.addEventListener("click",()=>{$("invoice-filter").value="unassigned";window.financeTabs?.show("bills");renderInvoices();});host.append(button);
}
function paymentWarnings() {
  return (overview.warnings || []).filter(w => w.code!=="BOOKED_BALANCE_MISSING" && !(w.code==="MISSING_COLLECTION" && w.view_type==="balances"));
}
function renderPaymentSchedule() {
  const schedule=overview.payment_schedule;
  const days=(schedule?.daily || []).filter(item=>(item.event_ids || []).length);
  $("payment-total-value").textContent=money(schedule?.total_outgoing_minor);
  $("payment-estimate-value").textContent=money(schedule?.estimated_total_minor);
  $("payment-next-value").textContent=days.length?day(days[0].date):"Inget känt datum";
  $("payment-next-info").textContent=days.length?`${money(days[0].outgoing_minor)}${days[0].overdue_count?" · inkluderar tidigare förfallet":""}`:"Kontrollera eventuella okända poster nedan";
  const body=$("payment-rows");body.replaceChildren();
  for(const item of days){
    const tr=document.createElement("tr"),dateCell=cell(tr,day(item.date));
    if(item.overdue_count){const overdue=document.createElement("small");overdue.textContent=`${item.overdue_count} tidigare förfallna händelser`;dateCell.append(overdue);}
    cell(tr,money(item.outgoing_minor),"number");cell(tr,money(item.estimated_minor),"number");cell(tr,money(item.cumulative_outgoing_minor),"number");body.append(tr);
  }
  noRows(body,4,"Inga kända daterade betalningar i perioden.");
  drawForecastChart($("payment-chart"),schedule?.daily||[],"cumulative_outgoing_minor","Känt ackumulerat betalningsbehov");
  $("payment-summary").textContent=schedule?.provisional?"Summan gäller kända utbetalningar i det inlästa underlaget. Ytterligare kostnader kan tillkomma.":"Summan omfattar de planerade utbetalningarna i det importerade underlaget. Insättningar är inte avdragna.";
}
function renderOverview() {
  $("results").hidden=false;
  renderUnassigned();
  if(overview.view_mode==="all_plans"){renderAllOverview();return;}
  $("all-plan-overview").hidden=true;$("all-plan-overview").replaceChildren();$("single-plan-overview").hidden=false;
  $("plan-record-summary").textContent=planCounts(overview)+(overview.account_alias?" · "+overview.account_alias:"");
  const paymentsOnly=overview.view_mode==="payments_only";
  for(const id of ["balance-card","minimum-card","topup-card","balance-panel","buffer-control"]) $(id).hidden=paymentsOnly;
  for(const id of ["payment-total-card","payment-next-card","payment-estimate-card","payments-panel","payments-notice"]) $(id).hidden=!paymentsOnly;
  $("buffer").disabled=paymentsOnly;
  $("results").hidden=false;$("balance-title").textContent=overview.balance.balance_type==="booked"?"BOKFÖRT SALDO":"SALDO · PRELIMINÄRT";
  $("balance-value").textContent=money(overview.balance.amount_minor);$("balance-info").textContent=`Observerat ${instant(overview.balance.observed_at)}`;
  $("minimum-value").textContent=money(overview.lowest_balance_minor);$("minimum-value").className=overview.lowest_balance_minor!==null&&BigInt(overview.lowest_balance_minor)<0n?"negative":"";
  $("topup-value").textContent=money(overview.top_up?.amount_minor);$("topup-info").textContent=overview.top_up?.required_by?`Behövs före ${String(overview.top_up.required_by).replace("T"," ")}${overview.provisional?" · minst enligt känt underlag":""}`:overview.provisional?"Underlaget är ofullständigt":"Inget känt underskott mot bufferten";
  $("action-value").textContent=String((overview.invoices || []).filter(i=>i.action_required).length);
  const shownWarnings=paymentsOnly?paymentWarnings():overview.warnings;
  const provisional=paymentsOnly?overview.payment_schedule?.provisional:overview.provisional;
  renderOverviewWarnings(shownWarnings,provisional);
  $("scenario-notice").hidden=$("as-of").value===today&&!overview.synthetic_only;$("scenario-notice").textContent=`${overview.synthetic_only?"Påhittad testekonomi. ":""}Beräkningen utgår från visningsdatum ${$("as-of").value}.`;
  if(paymentsOnly)renderPaymentSchedule();else renderScenario();
  renderBills();
  const observations=$("observations");observations.replaceChildren();const entries=Array.isArray(overview.last_observations)?overview.last_observations:Object.entries(overview.last_observations || {}).map(([view_type,value])=>typeof value==="object"?{view_type,...value}:{view_type,observed_at:value});
  for(const observation of entries){const item=document.createElement("div");item.className="observation";item.textContent=viewNames[observation.view_type] || observation.view_type || "Underlag";const time=document.createElement("small");time.textContent=instant(observation.observed_at);item.append(time);const coverage=document.createElement("small");coverage.textContent=({complete:"Fullständigt inom urvalet",unverified:"Hela listans täckning är inte bekräftad",incomplete:"Delvis inläst",partial:"Delvis inläst",failed:"Inläsning misslyckades",unknown:"Okänd täckning"})[observation.coverage_detail || observation.coverage] || "Okänd täckning";item.append(coverage);if(Number.isInteger(observation.rows_observed)){const rows=document.createElement("small");rows.textContent=`${observation.rows_observed} ${observation.rows_observed===1?"rad":"rader"} avlästa`;item.append(rows);}const owner=document.createElement("small");owner.textContent=`${bankName(observation.source)}${observation.source_user_alias?` · ${observation.source_user_alias}`:""}`;item.append(owner);observations.append(item);}
}
function renderBills(){
  $("legacy-bill-details").hidden=Boolean(overview.status_rows);
  const paymentsOnly=overview.view_mode==="payments_only";
  renderInvoices();const events=$("event-rows");events.replaceChildren();
  const paymentIds=new Set((overview.payment_schedule?.daily || []).flatMap(item=>item.event_ids || []));
  $("events-title").textContent=paymentsOnly?"Planerade betalningar":"Kommande kontohändelser";
  for(const event of overview.events || []){if(paymentsOnly&&!paymentIds.has(event.event_id))continue;const tr=document.createElement("tr");const labelCell=cell(tr,event.label || typeNames[event.kind] || event.kind);if(event.plan_alias){const small=document.createElement("small");small.textContent="Plan: "+event.plan_alias;labelCell.append(small);}cell(tr,event.at?instant(event.at):day(event.date));cell(tr,`${paymentsOnly?"":event.direction==="in"?"+":"−"}${money(event.amount_minor)}`,"number");cell(tr,event.estimated?"Uppskattning":"Observerad uppgift");events.append(tr);}noRows(events,4,"Inga kända kommande betalningar eller kontohändelser i perioden.");
  const unknown=$("unknown-rows");unknown.replaceChildren();$("unknown-panel").hidden=!(overview.unknown_items || []).length;for(const item of overview.unknown_items || []){const tr=document.createElement("tr");const labelCell=cell(tr,item.counterparty || typeNames[item.record_type] || "Okänd post");if(item.plan_alias){const small=document.createElement("small");small.textContent="Plan: "+item.plan_alias;labelCell.append(small);}cell(tr,recordMoney(item),"number");cell(tr,warningText(item));unknown.append(tr);}
  const history=$("payment-history-rows");history.replaceChildren();
  for(const item of [...(overview.payment_history||[])].sort((a,b)=>(b.date||"").localeCompare(a.date||""))){
    const tr=document.createElement("tr"),name=cell(tr,item.counterparty||"Okänd mottagare");
    if(item.plan_alias){const label=document.createElement("small");label.textContent="Plan: "+item.plan_alias;name.append(label);}
    cell(tr,day(item.date));cell(tr,(item.direction==="in"?"+":"−")+recordMoney(item),"number");
    const text=cell(tr,item.needs_review?"Bokföring behöver granskas":item.linked_invoice?"Avstämd · Faktura":item.linked_payment?"Avstämd · Betalningsuppdrag":"Observerad bokföring");
    const source=document.createElement("small");source.textContent=bankName(item.source);text.append(source);history.append(tr);
  }
  noRows(history,4,"Ingen bokförd betalningshistorik inläst för visningen.");
}
async function signedIn() { const generation=++sessionEpoch;$("results").hidden=true;const session=await api("/api/session");if(generation!==sessionEpoch)return;csrf=session.csrf;today=session.today;$("username").textContent=session.username;$("identity").hidden=false;$("login-panel").hidden=true;$("dashboard").hidden=false;document.dispatchEvent(new CustomEvent("finance:signed-in",{detail:{username:session.username}}));if(!$("as-of").value)$("as-of").value=new URLSearchParams(location.search).get("as_of") || today;await loadAccounts();if(generation===sessionEpoch)await refresh(); }
async function safely(action) { try {$("message").hidden=true;await action();}catch(error){message(error.message,true);} }
$("login-form").addEventListener("submit",event=>{event.preventDefault();safely(async()=>{const data=await api("/api/login",{method:"POST",body:JSON.stringify({username:$("login-user").value,password:$("login-password").value})});$("login-password").value="";csrf=data.csrf;await signedIn();});});
$("logout").addEventListener("click",()=>safely(async()=>{await api("/api/logout",{method:"POST",body:"{}"});signedOut();}));
$("controls").addEventListener("submit",event=>{event.preventDefault();safely(refresh);});$("account").addEventListener("change",()=>{if(["overview","bills"].includes(currentTab()))$("overview-scope").value="selected";void safely(refresh);});
$("overview-scope").addEventListener("change",()=>safely(refresh));
$("scenario").addEventListener("change",renderScenario);$("invoice-filter").addEventListener("change",()=>overview&&renderInvoices());
$("import-file").addEventListener("change",clearPreview);$("confirm-mapping").addEventListener("change",clearPreview);
$("cancel-import").addEventListener("click",clearPreview);
$("import-form").addEventListener("submit",event=>{event.preventDefault();safely(async()=>{clearPreview();const requestEpoch=previewEpoch;const selectedAccount=$("account").value;const selectedName=$("account").selectedOptions[0]?.textContent;const file=$("import-file").files[0];if(!file||!$("account").value)throw new Error("Välj räkningsplan och en fil först.");if(file.size>2*1024*1024)throw new Error(labels.IMPORT_TOO_LARGE);const q=new URLSearchParams({account_id:selectedAccount,confirm_account_mapping:String($("confirm-mapping").checked)});const result=await api(`/api/import/preview?${q}`,{method:"POST",body:await file.text()});if(requestEpoch!==previewEpoch)return;previewId=result.preview_id;$("preview").hidden=false;$("preview-summary").textContent=`${result.counts.records} poster i ${result.counts.collections} vyer. ${result.counts.new} nya, ${result.counts.updated} uppdaterade, ${result.counts.older} äldre observationer. Vald räkningsplan / konto: ${selectedName}.`;warningsInto($("preview-warnings"),result.warnings);const rows=$("preview-rows");rows.replaceChildren();for(const item of result.records){const tr=document.createElement("tr");cell(tr,`${typeNames[item.record_type] || item.record_type} · ${item.counterparty || ""}`);cell(tr,recordMoney(item),"number");cell(tr,item.status_original || item.payment_state || item.invoice_state || "—");cell(tr,({new:"Ny",updated:"Uppdaterad",unchanged:"Oförändrad",older:"Äldre",conflict:"Konflikt"})[item.import_action] || item.import_action || "—");rows.append(tr);}$("preview-json").textContent=JSON.stringify(result,null,2);});});
$("commit-import").addEventListener("click",()=>safely(async()=>{if(!previewId)return;$("commit-import").disabled=true;try{const receipt=await api("/api/import/commit",{method:"POST",body:JSON.stringify({preview_id:previewId})});clearPreview();await refresh();message(receipt.replayed?"Filen hade redan importerats. Inga dubbletter skapades.":"Importen är sparad och översikten uppdaterad.");}finally{$("commit-import").disabled=false;}}));
safely(async()=>{try{await signedIn();}catch(error){signedOut();if(!error.message.includes("Logga in"))throw error;}});

$("add-plan").addEventListener("click",()=>window.financeTabs?.show("connections",{focus:true}));
document.addEventListener("finance:tab-changed",()=>{scopeNote();});
$("sync-plan-select").addEventListener("change",()=>{
  $("account").value=$("sync-plan-select").value;
  void safely(refresh);
});
