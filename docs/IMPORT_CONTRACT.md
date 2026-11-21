# Importkontrakt och första tekniska prov

Version 0.8, 2026-11-21, för panelpaket 0.4.1 och Edge-läsprov 0.1.2. **Strukturerad JSON-import och lokal bildimport är implementerade. Användaren har bekräftat SEB-bildavläsningen efter rättningen. Edge-tillägget är ett separat första DOM-läsprov utan panelöverföring.** JSON nedan är syntetisk testdata och visar projektets eget format, inte ett bank-API. Kontraktet är gemensamt för lokal SQLite och separat PostgreSQL. Samlad faktisk provstatus finns i [DESIGN.md](DESIGN.md).

## 1. Beslut för nästa bankimportetapp

**Både SEB och Nordea ingår som valda bankkällor i bildimporten.** Användaren väljer en PNG/JPEG i panelen, lokal Tesseract ger förslag, och användaren granskar och redigerar dem före samma validerade preview och commit som JSON-importen. Den generella etikettläsningen kompletteras av SEB-tabellförslag i 0.4.1, vars avläsning användaren har bekräftat. Betydelsen av datum, status, identiteter, andra vyer och Nordea behöver fortsatt kontrolleras lokalt. Flöde, lokal identitetsmatchning, täckning och gallring beskrivs i [MOBILE_IMPORT.md](MOBILE_IMPORT.md).

Bildsteget har egna autentiserade endpoints; JSON-importens endpoints tar fortsatt strukturerad JSON. Bilder och OCR-text hålls i privat lagring utanför Git, och källperson och källkonto väljs uttryckligen. OCR får inte gissa bort ett okänt belopp, ändra datumets betydelse eller bekräfta en betalning på egen hand. Importerade rader sparas i installationens valda privata databas. Se [PRIVACY.md](PRIVACY.md).

### Bildjobb och granskning

| Operation | Endpoint och innebörd |
|---|---|
| Ladda upp | `POST /api/image-import/jobs`: rå PNG/JPEG som body, vald plan, bank, källperson, källkontoalias och vy som anropsparametrar. Exakt tidigare bild kan ge befintligt kvitto redan före OCR. |
| Läs jobb och bild | `GET /api/image-import/jobs/{id}` respektive `GET /api/image-import/jobs/{id}/image`, endast för jobbets ägare. |
| Välj befintlig post | `GET /api/image-import/jobs/{id}/candidates?record_type=...`, högst 100 kandidater i rätt bank, plan och typ; fakturakandidater avgränsas även till källperson. |
| Granska | `POST /api/image-import/jobs/{id}/preview`, med rättade fält och bekräftelserna nedan. |
| Spara | `POST /api/image-import/jobs/{id}/commit`, med enbart `preview_id` från jobbets senaste granskning. |
| Avbryt | `DELETE /api/image-import/jobs/{id}`, som tar bort jobbets temporära bildfiler. |
| Syntetiska exempel | Inloggat `GET /api/image-import/examples/{name}` för `seb-invoice.png` och `nordea-payment.png`. |

Bildgranskningens JSON har obligatorisk tidszonsmedveten `observed_at` och tre booleska bekräftelser som måste vara `true`: `observation_confirmed`, `review_confirmed`, `confirm_account_mapping`. `records` innehåller 1–50 rader med `client_id`, explicit `decision="new"` eller `"existing"`, valfritt `existing_record_id`, `linked_invoice_id`, `linked_payment_id` samt `record` med endast tillåtna redigerbara fält. Varje `client_id` är unikt i jobbet. Samma befintliga post får inte väljas två gånger.

`record.amount_minor` är en **heltalssträng eller null** i bildgranskningens webbkontrakt och konverteras exakt på servern. Det skiljer sig från den vanliga JSON-importfilens heltal. Flyttal, JSON-tal, booleska värden och tvetydiga beloppssträngar avvisas. Referens är text. Klienten får inte sätta käll-ID, observationstid inne i posten, evidens, härledningsregler eller råa relationer; servern bygger metadata och kontrollerar de uttryckligt valda målposterna. Länkar gäller tidigare importerade poster av rätt typ i samma bank och plan, inte nya rader i samma bildjobb.

Servern sätter `source` till vald bank, `parser_version="image-review-v1"`, `evidence_kind="bank_ui"` och `data_classification="private"`. Samlingens täckning är alltid `partial`, med faktiskt radantal och `PARTIAL_SCREENSHOT`. Observationstiden får inte ligga efter jobbets uppladdningstid. Andra vyer än fakturor kräver källkontoalias.

Sparningen binds till bildjobb, ägare och senaste förhandsgranskning. En äldre granskning efter en rättning avvisas. Saknas jobbet tillåts endast återgivning av ett redan sparat bildkvitto för samma granskningsägare; ingen ny commit. Den vanliga JSON-endpointen `/api/import/commit` avvisar bildgranskningar med `IMAGE_PREVIEW_REQUIRES_IMAGE_ROUTE`, så den kan inte kringgå bildjobbets bindning eller avbrytning.

### Alternativ avläsning i desktopwebben

Det första användarstartade [Edge-tillägget 0.1.2](EDGE_EXTENSION.md) läser en bestämd öppen SEB-vy efter vanlig bankinloggning och visar tillåtna fält och kontrollsummor i popupen. Det exporterar inga filer och uppdaterar inte panelen. Det interna läsprovsformatet `sundby-seb-read-v1` är skilt från importformatet nedan, eftersom identitet, kontomappning och flera fälts betydelse ännu inte är verifierade.

Edge på datorn är valt som första lokala mål. `activeTab` ger tillfällig åtkomst efter en användarhandling och kombineras med `scripting`. Ett isolerat skript läser huvudramens DOM, inklusive öppna skugg-DOM-rötter och deras tilldelade slot-innehåll. Inbäddade ramars dokument och stängda skugg-DOM-rötter läses inte. Detta stöds av [Chromes dokumentation om activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) och [content scripts](https://developer.chrome.com/docs/extensions/develop/concepts/content-scripts). Användaren har återrapporterat att det avgränsade lokala SEB-läsprovet med 0.1.2 lyckas. Detta avslutar det provet, men fastställer inte fullständig listtäckning, alla fälts betydelse, betalningsstatus eller bankidentitet.

Det finns ingen garanti om enbart läsning i dessa behörigheter: kod med åtkomst till DOM kan även ändra den. Kravet på skrivskydd mot banken måste uppfyllas av granskad kod och prov: inga klick, formulärändringar eller bankanrop.

Tillägget och en senare synk ska följa dessa gränser:

- Kräva användarinitiering och exakt kontroll av observerad bankdomän/vy. Ingen bred `<all_urls>`-behörighet.
- Läsa en bestämd tillåten fältlista från synlig DOM. Ingen hel HTML-export, `MAIN`-world-injektion, nätverksavlyssning, cookies, lagrings-/tokenavläsning eller sessionsbundna URL:er.
- Visa faktiskt avläst radantal. I läsprov 0.1.2 är bankens totalantal/filter inte tolkade och täckningen alltid partiell. Inför direkt synk ska bankens radantal, filter, paginering, iframes och eventuella virtualiserade listor fastställas lokalt och redovisas i importens täckning.
- Sluta med begripligt fel om kända fält saknas. Ett parserfel får inte bli en giltig tom lista.
- I första läsprovet bara visa resultatet lokalt. En senare överföring kräver fastställd identitet/kontomappning och granskning; servern validerar samma innehåll igen. Verkliga överförda uppgifter är privat ekonomidata.

Serverbaserad Playwright används inte för bankinloggning i första versionen. Sparad autentiseringsstatus kan innehålla känsliga cookies och headers, vilket [Playwrights dokumentation](https://playwright.dev/docs/auth) uttryckligen tar upp. Playwright kan senare användas för tester mot helt syntetiska sidor.

## 2. Paketformat

Det körbara schemat är [import_schema.py](../src/household_finance/import_schema.py). Okända fält, dubbla JSON-nycklar och felaktiga datatyper avvisas; bankens autentiseringsfält ingår inte. Gränserna är 2 MiB per paket, högst 64 samlingar och totalt 2 000 poster. `data_classification` är `synthetic` för helt påhittade testdata och `private` för verkligt underlag. Klassificeringen ger inga extra behörigheter.

Nya bankadaptrar använder de stabila banknamnen `source="seb"` respektive `source="nordea"`, oberoende av bild-, DOM- eller annan transport. `parser_version` anger vilken tolkare/version som användes. Källnamnet ingår i postidentiteten; en övergång från äldre transportbaserade källnamn måste därför ha en granskad lokal mappning. En bildhash eller OCR-text får inte ensam bli bankens faktura-ID.

Den kompletta, körbara [demofilen](../src/household_finance/demo/household-demo.json) innehåller alla huvudtyper utom aktiva reservationer. Exemplet nedan visar en enda fakturasamling.

En batch kan innehålla flera samlingar, men **varje vy har egen observationstid och täckning**. Här visas bara en fakturasamling; paketet säger ingenting om konto, autogiron eller betalningar som inte lästs.

```json
{
  "schema_version": "1",
  "batch_id": "demo-batch-001",
  "source": "seb",
  "source_user_alias": "member-a",
  "captured_at": "2026-11-21T16:10:00+01:00",
  "parser_version": "design-example",
  "data_classification": "synthetic",
  "collections": [
    {
      "view_type": "invoices",
      "observed_at": "2026-11-21T16:09:50+01:00",
      "scope": {
        "source_account_alias": null,
        "status_filter": "open",
        "date_from": null,
        "date_to": null
      },
      "coverage": {
        "state": "partial",
        "rows_observed": 1,
        "displayed_total": null,
        "pagination_state": "unknown",
        "reason": "Only one row observed in this synthetic example"
      },
      "records": [
        {
          "record_type": "invoice",
          "source_record_id": "demo-invoice-001",
          "counterparty": "Exempelbolaget",
          "amount_minor": 300000,
          "currency": "SEK",
          "reference": "00012345",
          "invoice_due_date": "2026-11-30",
          "bank_payment_date": null,
          "expected_debit_date": null,
          "bank_debit_at": null,
          "funds_required_by": null,
          "status_original": "Ej godkänd (testetikett)",
          "invoice_state": "open",
          "payment_state": "not_scheduled",
          "evidence_kind": "manual",
          "observed_at": "2026-11-21T16:09:50+01:00"
        }
      ],
      "warnings": ["SYNTHETIC_EXAMPLE", "PARTIAL_COLLECTION"]
    }
  ]
}
```

Avsändare, alias, etiketter, ID och siffror är uppdiktade. Detaljer om riktiga bank-ID:n fastställs vid observation, inte från exemplet. Importör och hushåll hämtas från panelens autentisering; `source_user_alias` är källinformation och ger inga behörigheter. Verkliga alias och kopplingen till kontonummer lagras enbart i installationens privata databas eller konfiguration. Publika demo-ID:n får inte härledas från verkliga kontonummer, deras sista siffror eller osaltade hashvärden.

## 3. Regler per posttyp

| Typ | Obligatorisk information för avstämning | Hantering om något saknas |
|---|---|---|
| Saldo | Konto, valuta, `balance_type`, `amount_minor`, `observed_at`; `effective_at` om känt | Okänd saldotyp får visas som observerad men inte bli säker bokförd startpunkt |
| Faktura | Källsammanhang, avsändare, belopp/valuta när känt, ursprunglig förfallodag när känd, originalstatus | Visa kostnad/kontrollbehov; använd inte påhittat belopp eller datum |
| Betalningsuppdrag | Konto, belopp/valuta, mottagare, explicit status, bankens visade datum och referens/ID när tillgängligt | Osäker status blir `unknown`, inte `scheduled` |
| Bokförd transaktion | Konto, belopp, riktning, bokföringsdatum, status och stabil identitet när tillgänglig | Matchningsförslag kan granskas; tveksam relation till saldo ger avstämningsvarning |
| Autogiromedgivande | Konto, mottagare, medgivandestatus | Skapar ingen kostnad med belopp 0 |
| Autogirodragning | Mottagare/konto, period, belopp/datum när känt, källa och koppling till medgivande när möjlig | Saknat belopp/datum visas som okänt; manuell prognos hålls separat |
| Återkommande regel | Konto, riktning, intervall/period, belopp eller intervall och antaganden | En konkret observation ersätter endast samma periods uppskattning efter matchning |

Gemensamma krav: käll-ID om tillgängligt, observationstid, spårbar batch och bevarad originalstatus. `amount_minor` är heltal. För kontohändelser är beloppet en icke-negativ storlek och `direction` är `in` eller `out`; saldon får däremot vara negativa. OCR/referens är text. Endast SEK stöds i första versionen; andra valutor lämnas synliga som ej beräknade med tydlig varning.

`captured_at` är insamlingstid. `observed_at` gäller den enskilda vyn/posten. `effective_at` är den tid bankuppgiften avser när den finns. Dessa får inte bytas ut mot importtid. En tidsstämpel utan tidszon kan inte användas för säker ordningsföljd. Ett bankdatum utan tid förblir datum; exakt klockslag får inte hittas på.

`bank_debit_at` fylls bara när en faktisk bankuppgift ger tidpunkten. Härledda datum/tider får ett separat `derived_rule`, `derived_from` och antagandemarkering. `funds_required_by` kan vara härlett, men ska då presenteras som härlett.

### Implementerade posttyper och relationer

| `view_type` | `record_type` | Typens extra fält utöver gemensamma referenser/tider |
|---|---|---|
| `balances` | `balance` | `balance_type`, nullable signed `amount_minor`, `effective_at`, `reservations_included` |
| `invoices` | `invoice` | nullable `amount_minor`, `invoice_state`, `payment_state` |
| `payments` | `payment` | nullable `amount_minor`, `direction`, `payment_state`, `linked_invoice` |
| `booked_transactions` | `booked_transaction` | nullable `amount_minor`, `direction`, `payment_state="booked"`, `booked_date`, `effective_at`, `linked_invoice`, `linked_payment` |
| `direct_debit_mandates` | `direct_debit_mandate` | `mandate_state` |
| `direct_debits` | `direct_debit` | nullable `amount_minor`, `direction`, `payment_state`, `period`, `recurring_rule`, `linked_mandate`, `linked_payment` |
| `recurring_rules` | `recurring_rule` | nullable `amount_minor`, valfri `amount_upper_minor`, `direction`, `frequency="monthly"`, `day_of_month`, `start_date`, `end_date`, `linked_mandate` |
| `reservations` | `reservation` | nullable `amount_minor`, `direction`, `reservation_state`, `linked_payment`, `linked_invoice` |

En relation är ett objekt med `source_record_id`, valfri `source` och för personliga fakturainkorgar `source_user_alias`. Exempel från helt syntetisk data:

```json
{
  "linked_invoice": {
    "source_record_id": "demo-invoice-3",
    "source_user_alias": "member-a"
  },
  "match_state": "linked"
}
```

`match_state="linked"` betyder en uttrycklig koppling som ska granskas i förhandsgranskningen. Importören kontrollerar att målposten finns i samma konto eller batch. En okänd mållänk ger kontrollbehov. Liknande belopp eller namn skapar ingen automatisk koppling. JSON-flödet rättar en osäker matchning genom ett granskat uppdaterat underlag. Bildflödet har uttryckligt val av befintliga poster och tillåtna länkar, men gör ingen automatisk sammanslagning av liknande rader.

Kopplingsbeslut bevaras när samma post observeras igen. En utelämnad relation eller `null` raderar inte en tidigare koppling; både förhandsgranskningen och det sparade resultatet innehåller den bevarade relationen. Tidigare osäkerhet kring en bevarad relation försvinner inte heller genom att fältet utelämnas. En uttryckligen angiven ny relation ersätter den tidigare efter granskning och visas med `LINK_CHANGED`; okänt mål eller annan matchningsstatus än `linked` ger fortsatt kontrollbehov.

Avsiktlig rensning anges separat, exempelvis:

```json
{
  "linked_invoice": null,
  "match_state": "unmatched",
  "clear_links": ["linked_invoice"]
}
```

`clear_links` är normalt en tom lista. Den får bara nämna relationer som finns på posttypen, utan dubbletter, och kräver uttryckligt `match_state="unmatched"` samt utelämnad eller `null` relation för varje namngivet fält. Rensningen visas med `LINK_CLEARED` före sparning. Samma tidsregler gäller även kopplingsbeslut: äldre observationer rensar eller ersätter inte aktuella kopplingar; motstridiga uppgifter vid samma observationstid kräver granskning.

Importens mål väljs uttryckligen och har ett lokalt ID (`Account` i datamodellen). En lokal räkningsplan skapas med bara ett alias; ett gemensamt bankkonto och saldo behöver inte vara konfigurerade. En batch utan `balances` kan importeras normalt. Utan användbart saldo visar panelen dagliga och ackumulerade återstående utgifter, utan att kvitta inkomster eller räkna säkert bokförda betalningar igen. Okända och uppskattade delar framgår. Ett senare användbart saldo växlar planen till saldoprognos.

Faktiska källkonton och personliga inkorgar behåller sina avgränsningar. Saknat källkonto eller ett källalias som skiljer sig från det valda målets alias kräver en särskild bekräftelse av kopplingen. En batch med flera olika angivna källkonton avvisas med `MULTIPLE_ACCOUNT_SCOPES`. **Olika faktiska konton ska ha separata lokala planer, även inom samma bank.** Har samma `source` redan observerats med ett annat icke-tomt `source_account_alias` i planen avvisas den nya avgränsningen med `SOURCE_ACCOUNT_SCOPE_CONFLICT`, även vid bekräftad mappning. Kontrollen använder observationshistoriken och kringgås inte av att ett äldre alias saknas i den senaste vyn. Källpersonens alias är fortfarande bara ursprungsinformation, aldrig autentisering.

## 4. Fullständighet, identitet och återförsök

`coverage.state` är `complete`, `partial`, `unknown` eller `failed`. `complete` gäller endast avgränsningen i `scope`; det betyder inte att hushållets samtliga räkningar är kända. Fältet kräver stöd från radantal, filter och observerad sidindelning. Ett antal synliga rader i en virtualiserad lista är inte ett totalantal.

- `(source, batch_id)` och en serverberäknad hash binder återförsök till samma payload. Samma ID/samma innehåll returnerar föregående kvitto. Samma ID/annat innehåll ger konflikt och ändrar inget.
- En upprepad post i en ny batch matchas separat. Ny observation får uppdatera status/uppgifter och behåller föregående observation i historiken; identiteten byts inte bara för att belopp eller status ändrats.
- Stabil fakturaidentitet omfattar rätt bank och personlig inkorg. Stabil betalnings-/transaktionsidentitet omfattar rätt bank och konto. Två personers observation av samma kontotransaktion ska inte skapa två kontoeffekter.
- Saknas stabil identitet använder JSON-importen en identitet inom batchen och markerar kontrollbehov. Bildflödet kräver uttryckligt val av ny eller befintlig post. En ny post får servergenererat `local-image-v1:...`; det påstås inte vara ett bank-ID. Ny bild av befintlig post återanvänder den valda postens stabila käll-ID. Exakt bilddigest tillsammans med bank, källperson och plan ger ett deterministiskt batch-ID och befintligt importkvitto. Likhet mellan belopp eller referenser orsakar aldrig automatisk sammanslagning. Se [bildimportens identitetskrav](MOBILE_IMPORT.md#identitet-datum-och-täckning).
- Koppling betyder inte full reglering: belopp och valuta måste stämmas av. En säker delbetalning lämnar ett restbelopp; annars visas beloppsavvikelse och granskningsbehov.
- Frånvaro, även i en komplett lista, ändrar inte status till betald. En senare explicit bankuppgift kan däremot uppdatera status.
- Äldre exporter får inte skriva över nyare status/saldo. De får sparas som äldre observationer. Tidskonflikter visas för granskning.

## 5. Import till panelen

1. **Förhandsgranska:** validera schema, datatyper, valuta, kontomappning och radantal; visa nya/ändrade poster, osäkra kopplingar och ofullständiga vyer. En privat fakturainkorg kopplas inte automatiskt till valt räkningskonto.
2. **Bekräfta lokalt:** bind kvittensen till förhandsgranskad innehållshash, servergenererat gransknings-ID och den databasrevision som granskats. Om en annan import ändrat berörda uppgifter krävs ny granskning.
3. **Spara atomiskt:** observationer, kopplingar och importkvitto sparas tillsammans. Räkna om prognosen från de sparade uppgifterna. Visa antalet importerade poster och kvarvarande begränsningar.

Granskningen lagras privat i databasen och binds till importören. Den gäller i 30 minuter. Bekräftelse tar bara ett gransknings-ID; klienten får inte skicka ett ersättningsinnehåll i detta steg. En atomisk revisionskontroll skyddar mot ändringar sedan granskningen. Äldre observationer behålls i historiken utan att skriva över nya; motstridiga uppgifter vid samma observationstid markeras för granskning.

Webben visar granskningen före knappen för sparning. CLI skriver en privat granskningsfil utanför checkouten och anger dess lokala sökväg. Den filen räknas som privat ekonomidata och behöver lokal rensning när den inte längre behövs. Samma krav gäller lagrade förhandsgranskningar i databasen; automatisk gallring av dessa databasrader är ännu inte implementerad. Det är skilt från bildjobbens filer, som redan gallras efter commit/avbryt och 30 minuters livslängd enligt [MOBILE_IMPORT.md](MOBILE_IMPORT.md#privat-lagring-och-gallring).

Samma regler ska gälla i SQLite och PostgreSQL. Bekräftelsens revisionskontroll och ändringar måste ingå i samma transaktion; en låsningsmetod som bara fungerar i en motor räcker inte. Import mot en otillgänglig vald databas ska misslyckas tydligt och får inte hamna i en automatiskt skapad reservdatabas.

Första implementationen stoppar filen vid struktur-/schemafel i stället för att tyst importera en del. Korrekt formaterade poster med okänd information får däremot finnas med, med varning. Importerad text renderas som text, aldrig HTML. Förslag på formatfel: `UNSUPPORTED_SCHEMA`, `INVALID_AMOUNT`, `AMBIGUOUS_DATE`, `ACCOUNT_NOT_MAPPED`, `UNKNOWN_STATUS` och `BATCH_CONFLICT`.

## 6. Direkt synk senare

Det avgränsade SEB-läsprovet med Edge 0.1.2 har återrapporterats som lyckat. Nästa synkdel ska paras mot en fast HTTPS-adress i hemnätet. Använd en separat återkallelig importbehörighet med minsta rättighet. Den är en panelbehörighet, aldrig en banktoken. Serveradress sätts i tilläggets inställningar och får inte styras av bankens sidinnehåll. Mobil bildimport sker i panelens egen inloggade vy och behöver inte denna tilläggsparning. Varken parning, importbehörighet eller överföring ingår i läsprov 0.1.2.

Anrop från tilläggets egen kontext med specifika host permissions är skilt från content-script-anrop; se [Chromes nätverksdokumentation](https://developer.chrome.com/docs/extensions/develop/concepts/network-requests). Lokal TLS, faktisk webbläsare, VPN och eventuella nätverksrestriktioner måste provas. Serverkvitto och samma batch-ID krävs för säkra återförsök. Detta är ännu inte implementerat eller utlovat för någon viss mobilwebbläsare.

## 7. När de verkliga bankproven är klara

- En befintlig e-faktura och en befintlig signerad framtida betalning i vardera SEB och Nordea kan avläsas var för sig med rätt belopp, datum, konto/källägare och status.
- Originaldata jämförs visuellt med förhandsgranskningen. Parsern skiljer förberett uppdrag från signerat.
- Paginering/otillgängliga delar markeras; okänd status ger kontrollbehov.
- Exportens tillåtna fält granskas, och inga autentiseringsuppgifter eller sessionslänkar finns med.
- Samma export kan importeras två gånger utan dubbla händelser.

Det implementerade syntetiska bildflödet ersätter inte dessa verkliga bankprov. För mobil bildimport gäller även [kraven på ny bild av samma faktura, lokal matchning och gallring](MOBILE_IMPORT.md#minsta-lokala-prov-för-båda-bankerna).

Det här provet kräver inte bankbetalning, publicering av tillägget eller att bankens interna API:er undersöks. Om avläsning enligt relevanta villkor inte fungerar används samma importkontrakt med manuell inmatning.
