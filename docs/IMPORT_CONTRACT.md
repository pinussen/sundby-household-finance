# Importkontrakt och första tekniska prov

Version 0.13, 2026-11-22, för panelpaket 0.9.0 och Edge-tillägg 0.6.0. **Fil- och bildimport granskas; tilläggets kompletta entydiga rader importeras automatiskt.** Nytt är källbundna Nordea-/Kivra-kopplingar, ett uttryckligt provider-format och avstämning mellan faktura och bankbetalning. SEB:s v1/v2/v3 är oförändrade. JSON nedan är helt syntetiska exempel på projektets eget format. Kontraktet gäller både SQLite och PostgreSQL. Faktisk provstatus finns i [DESIGN.md](DESIGN.md).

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

[Edge-tillägget 0.5.0](EDGE_EXTENSION.md) läser den redan provade SEB-vyn efter vanlig bankinloggning och visar tillåtna fält och kontrollsummor. **Skicka till panelen** startar automatisk import och igenkänning enligt avsnitt 6. Observationsformaten `sundby-seb-read-v1`/`v2`/`v3` är inte giltiga filer för vanlig JSON-import. Plan och källkontext binds till nyckeln. Lokala matchningar ersätter det tidigare kravet att välja ny eller befintlig post för varje rad.

Edge på datorn är valt som första lokala mål. `activeTab` ger tillfällig åtkomst efter en användarhandling och kombineras med `scripting`. Ett isolerat skript läser huvudramens DOM, inklusive öppna skugg-DOM-rötter och deras tilldelade slot-innehåll. Inbäddade ramars dokument och stängda skugg-DOM-rötter läses inte. Detta stöds av [Chromes dokumentation om activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) och [content scripts](https://developer.chrome.com/docs/extensions/develop/concepts/content-scripts). Användaren har återrapporterat att det avgränsade lokala SEB-läsprovet med 0.1.2 lyckas. Detta avslutar det provet, men fastställer inte fullständig listtäckning, alla fälts betydelse, betalningsstatus eller bankidentitet.

Det finns ingen garanti om enbart läsning i dessa behörigheter: kod med åtkomst till DOM kan även ändra den. Kravet på skrivskydd mot banken måste uppfyllas av granskad kod och prov: inga klick, formulärändringar eller bankanrop.

Tillägget och överföringen följer dessa gränser:

- Kräva användarinitiering och exakt kontroll av observerad bankdomän/vy. Ingen bred `<all_urls>`-behörighet.
- Läsa en bestämd tillåten fältlista från synlig DOM. Ingen hel HTML-export, `MAIN`-world-injektion, nätverksavlyssning, bankcookies, avläsning av bankens lagring/tokens eller sessionsbundna URL:er.
- Visa faktiskt avläst radantal. Bankens totalantal/filter är inte tolkade och täckningen förblir partiell även efter överföring och granskning. Varken nyckelparning eller import bevisar att samtliga räkningar har lästs. Utökad täckning kräver nya lokala belägg för filter, paginering, iframes och eventuella virtualiserade listor.
- Sluta med begripligt fel om kända fält saknas. Ett parserfel får inte bli en giltig tom lista.
- Överföra endast efter användarklick, med förvald lokal plan-/källmappning och separat uppladdningsnyckel. Servern validerar fältlistan igen. Entydiga rader sparas automatiskt inom nyckelns omfattning. Tvetydiga rader kräver fortsatt personlig panelinloggning, granskning och sparning. Verkliga överförda uppgifter är privat ekonomidata.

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
- Saknas stabil identitet använder JSON-importen en identitet inom batchen och markerar kontrollbehov. Bildflödet kräver uttryckligt val av ny eller befintlig post. En ny post får servergenererat `local-image-v1:...`; det påstås inte vara ett bank-ID. Ny bild av befintlig post återanvänder den valda postens stabila käll-ID. Exakt bilddigest tillsammans med bank, källperson och plan ger ett deterministiskt batch-ID och befintligt importkvitto. Bildflödet gör ingen automatisk sammanslagning. Webbläsarflödets separata regler för lokal igenkänning finns i avsnitt 6. Se [bildimportens identitetskrav](MOBILE_IMPORT.md#identitet-datum-och-täckning).
- Koppling betyder inte full reglering: belopp och valuta måste stämmas av. En säker delbetalning lämnar ett restbelopp; annars visas beloppsavvikelse och granskningsbehov.
- Frånvaro, även i en komplett lista, ändrar inte status till betald. En senare explicit bankuppgift kan däremot uppdatera status.
- Äldre exporter får inte skriva över nyare status/saldo. De får sparas som äldre observationer. Tidskonflikter visas för granskning.

## 5. Granskad fil- och bildimport till panelen

Automatisk tilläggsimport använder samma validerade transaktionsgrund men har igenkänningsreglerna i avsnitt 6.

1. **Förhandsgranska:** validera schema, datatyper, valuta, kontomappning och radantal; visa nya/ändrade poster, osäkra kopplingar och ofullständiga vyer. En privat fakturainkorg kopplas inte automatiskt till valt räkningskonto.
2. **Bekräfta lokalt:** bind kvittensen till förhandsgranskad innehållshash, servergenererat gransknings-ID och den databasrevision som granskats. Om en annan import ändrat berörda uppgifter krävs ny granskning.
3. **Spara atomiskt:** observationer, kopplingar och importkvitto sparas tillsammans. Räkna om prognosen från de sparade uppgifterna. Visa antalet importerade poster och kvarvarande begränsningar.

Granskningen lagras privat i databasen och binds till importören. Den gäller i 30 minuter. Bekräftelse tar bara ett gransknings-ID; klienten får inte skicka ett ersättningsinnehåll i detta steg. En atomisk revisionskontroll skyddar mot ändringar sedan granskningen. Äldre observationer behålls i historiken utan att skriva över nya; motstridiga uppgifter vid samma observationstid markeras för granskning.

Webben visar granskningen före knappen för sparning. CLI skriver en privat granskningsfil utanför checkouten och anger dess lokala sökväg. Den filen räknas som privat ekonomidata och behöver lokal rensning när den inte längre behövs. Vanliga JSON-förhandsgranskningar i databasen behöver fortsatt lokal gallringspolicy. Tilläggsutkastens observationer och ersatta/avbrutna/utgångna förhandsgranskningar har egen gallring enligt avsnitt 6. Bildjobbens filer gallras efter commit/avbryt och 30 minuters livslängd enligt [MOBILE_IMPORT.md](MOBILE_IMPORT.md#privat-lagring-och-gallring).

Samma regler ska gälla i SQLite och PostgreSQL. Bekräftelsens revisionskontroll och ändringar måste ingå i samma transaktion; en låsningsmetod som bara fungerar i en motor räcker inte. Import mot en otillgänglig vald databas ska misslyckas tydligt och får inte hamna i en automatiskt skapad reservdatabas.

Första implementationen stoppar filen vid struktur-/schemafel i stället för att tyst importera en del. Korrekt formaterade poster med okänd information får däremot finnas med, med varning. Importerad text renderas som text, aldrig HTML. Förslag på formatfel: `UNSUPPORTED_SCHEMA`, `INVALID_AMOUNT`, `AMBIGUOUS_DATE`, `ACCOUNT_NOT_MAPPED`, `UNKNOWN_STATUS` och `BATCH_CONFLICT`.

## 6. Direktöverföring från Edge till panelen

Automatiken infördes i panel 0.6.0 och tillägg 0.3.0. Panel 0.7.0 och tillägg 0.4.0 lade till v3 för kommandevyn. Panel 0.8.0 ger en gemensam nyckel för båda vyerna. Flödet är **avläsning → användarstartad överföring → automatisk igenkänning/import → granskning endast av tvetydiga rader**. Nyckeln har begränsad skrivrätt för validerade observationer inom sin plan och källomfattning. Den kan inte läsa planer, ekonomiposter, utkast eller kandidater och kan inte granska kvarvarande rader. Ingen bankbetalning eller banksession ingår. Den redan återrapporterat fungerande VM-transporten är ett avslutat prov.

### Parning och behörighet

Panelens inloggade användare skapar en nyckel med `account_id`, `source="seb"|"nordea"|"kivra"`, `source_user_alias`, `source_account_alias`, `view_type="invoices"|"payments"|"both"` samt valfritt `name` (1–80 tecken). Kivra tillåter bara `invoices` och saknar bankkontoalias. Gemensam banknyckel kräver kontoalias för betalningar och har ett separat valfritt `invoice_source_account_alias`, normalt null för fakturainkorgen. Om fakturainkorgen redan har kontoalias måste det matcha betalningsaliaset; olika verkliga konton hör till olika planer. Servern binder identiteten till panelens användare, aldrig till ett användarnamn i uppladdningsbody. Samma lokala alias ska återanvändas. Nya källor kräver egna källbundna nycklar; äldre SEB-nycklar breddas inte.

För `both` används den gamla v1/v2-observationen som fakturaunderlag och v3 som betalningsunderlag. Den effektiva vyn och källkontoaliaset sparas per utkast och används genom import, granskning och matchning. Äldre nycklar fortsätter välja sin ursprungliga vy för v1/v2. Befintliga fingeravtryck återanvänds eftersom matchningens omfattning fortfarande består av plan, bank, källperson, effektivt kontoalias och posttyp, aldrig av nyckel-ID.

Tokenformatet är oförändrat: `hf_sync_` följt av 43 base64url-tecken. Från 0.8.0 härleds nya nycklar med HMAC-SHA-256 från en 256-bitars privat installationshemlighet, nyckelpostens ID och en slumpnonce. Tokenhash och återhämtningsmetadata ligger i vald databas; installationshemligheten finns i `extension-sync.key` under privat datakatalog. Båda krävs för återhämtning efter installationens återläsning. Äldre slumpmässiga hashnycklar fortsätter fungera men kan inte visas igen. Se [integritetsguiden](PRIVACY.md#tillaggsnycklar-och-utkast-i-050).

Nyckeln gäller i 90 dagar. Högst fem aktiva nycklar och 25 behållna nyckelposter tillåts per användare. Listan innehåller även namn, senaste framgångsrika observation/återförsök (`last_used_at`), återhämtningsbarhet och eventuell efterföljare. Återkallning stoppar nya överföringar och återförsök; ägarens redan mottagna utkast går fortfarande att granska.

Tillägget sparar endast panelens HTTPS-origin och nyckeln i `chrome.storage.local`, med `TRUSTED_CONTEXTS`; bankrader ligger endast i popupens minne före överföring. **Spara koppling** begär användarens valfria behörighet till vald HTTPS-värd. Behörighetsmönstret kan täcka fler portar på den värden, men fetch binds till den exakta lokalt valda origin inklusive port. Undersökvägar, inbäddade lösenord, query/fragment och icke-HTTPS-adresser avvisas. **Glöm koppling** tar bort lokala inställningar och försöker ta bort värdbehörigheten. Misslyckad behörighetsrensning ger en varning om att kontrollera tilläggets behörigheter i Edge. Återkallning på servern är en separat knapp i panelen.

Anropet går från popupens egen kontext, aldrig från bankens content script. Detta motsvarar [Chromiums modell för cross-origin-anrop i tillägg](https://developer.chrome.com/docs/extensions/develop/concepts/network-requests), [valfria behörigheter](https://developer.chrome.com/docs/extensions/reference/api/permissions) och [lagringens åtkomstnivå](https://developer.chrome.com/docs/extensions/reference/api/storage). Ingen bankcookie, banksession eller BankID-uppgift följer med. Inget permissivt CORS-stöd införs i panelen.

### HTTP-kontrakt

| Operation | Endpoint och krav |
|---|---|
| Lista/skapa nycklar | `GET/POST /api/extension-sync/capabilities`; personlig panelinloggning, POST kräver HTTPS och vanlig origin/CSRF. Listan saknar råtoken; skapande returnerar `{capability, token}`. |
| Visa nyckel igen | `POST /api/extension-sync/capabilities/{id}/reveal`, body `{}`; ägarens panelinloggning, HTTPS och origin/CSRF. Bara aktiv återhämtningsbar nyckel. Returnerar `{capability, token}`, aldrig masterhemligheten. Svar får inte cachas. |
| Ersätt med gemensam nyckel | `POST /api/extension-sync/capabilities/{id}/replace`, valfritt `name` och `source_account_alias`; ägarens panelinloggning, HTTPS och origin/CSRF. Plan/källperson/fakturainkorgens omfattning ärvs; betalningsalias krävs om det saknades. Befintligt icke-null kontoalias får inte ändras, även när föregångaren är en fakturanyckel. Atomisk spärr av föregångaren och en enda efterföljare; upprepat ersättningsanrop ger `SYNC_CAPABILITY_REPLACED` (409). |
| Återkalla nyckel | `DELETE /api/extension-sync/capabilities/{id}`; ägarens panelinloggning och CSRF. |
| Lämna in avläsning | `POST /api/extension-sync/observations`; HTTPS, exakt en `Authorization: Bearer ...`, ingen Cookie-header, JSON-body med exakt `{upload_id, observation}`. Ingen cookieautentisering; entydiga rader kan importeras automatiskt. |
| Lista/läs utkast | `GET /api/extension-sync/drafts?account_id=...` respektive `GET /api/extension-sync/drafts/{id}`; endast ägarens panelinloggning. Listan innehåller bara väntande, giltiga utkast. |
| Kandidater | `GET /api/extension-sync/drafts/{id}/candidates?record_type=...`; högst 200 tidigare poster i rätt bank, plan och typ, med källpersonavgränsning för fakturor. Används för kvarvarande tvetydiga rader. |
| Granska/spara | `POST /api/extension-sync/drafts/{id}/preview` respektive `/commit`; ägarens panelinloggning och vanlig origin/CSRF. Commit får bara `preview_id`. |
| Ta bort utkast | `DELETE /api/extension-sync/drafts/{id}`; ägarens panelinloggning och CSRF. Observationen rensas. |

Observationen valideras mot `sundby-seb-read-v1`/`seb-dom-probe-v1` eller v2-paret `sundby-seb-read-v2`/`seb-dom-probe-v2`. Båda har `source="seb"`, `view_type="unclassified"`, exakt UTC-tid, 1–200 ordnade rader och partiell täckning. Mottagare, exakt öressträng/null, uttrycklig valuta/null, ISO-datum/null, datumtyp och originalstatustext ingår. `source_record_id` är alltid null. V1 kräver okänd betalningsstatus och saknar referensfält; v2 kräver nullable textfält `reference` och godtar endast betalningsstatus som stämmer med serverns exakta etikettlista. Knappar, rubriker och textfragment normaliseras inte till status.

V3-paret `sundby-seb-read-v3`/`seb-dom-probe-v3` använder i stället exakt `view_type="payments"` och det obligatoriska extra rotfältet `evidence_scope="seb_upcoming_domestic"`. Radfält är samma som v2. Varje v3-rad kräver mottagartext, positiv absolut öressträng, giltigt visat datum, `date_kind="bank_payment_date"`, `payment_state="scheduled"` och `status_original=null`. Referens får vara null eller uttrycklig text; den nya läsaren öppnar inga detaljer och lämnar den null. Inga riktnings-, konto- eller saldofält tillåts i raden. Endast uttryckligt negativa bankbelopp kan bli v3-utbetalningar; inkomster/nollbelopp utelämnas med varning. Den specifikt identifierade vyn ger statusunderlaget, inte en påhittad radetikett. Proveniensen bevaras som fast antagandetext och samlingsbeskrivning, inte som en uppskattningsregel.

V3 kräver en nyckel med `view_type="payments"` eller `"both"` och lokalt källkontoalias. Annan nyckel ger `SYNC_VIEW_MISMATCH` (HTTP 400) före ekonomisk import. V1/v2 får inte innehålla `evidence_scope` och behåller exakt tidigare regler. V3 kan inte hävda bokförd, misslyckad eller annan radstatus. Klient och server validerar samma kontrakt; det är inte kryptografiskt bevis från banken.

Nya provider-formatet är exakt `sundby-provider-read-v1` med parser `provider-dom-probe-v1`. Följande kombinationer är tillåtna:

| Källa | Vy | `evidence_scope` |
|---|---|---|
| `nordea` | `invoices` | `nordea_invoices` |
| `nordea` | `payments` | `nordea_payments` |
| `kivra` | `invoices` | `kivra_invoices` |

Radformen motsvarar SEB v2, men kräver mottagare, positivt exakt öresbelopp, giltigt fullständigt datum med känd betydelse och det nullable referensfältet. Fakturor har alltid `payment_state="unknown"`; originalstatus får bevaras. Nordea-betalningar kräver `bank_payment_date` och en uttrycklig hel statusetikett som matchar betalningsläget. Schemalagd ger scheduled; Kommande/Obetald/Hanterad ger ingen sådan evidens. `details` är en ytterligare layout bara för Kivra-fakturor. Kivras importer använder `issuer_document`, bankernas `bank_ui`. Inga råa dokument eller bankuppdrag konstrueras från fakturaetiketter.

Observationens källa måste vara samma som nyckelns. Fel källa ger `SYNC_SOURCE_MISMATCH` före ekonomiska skrivningar; fel vy ger `SYNC_VIEW_MISMATCH`. Nya explicita vyer väljer effektiv vy även med gemensam nyckel. Kivra-nyckelersättning behåller fakturavy och inget bankkonto, medan banknycklars tidigare ersättningsregler gäller. Alla äldre SEB-format och fingeravtryck behåller sina tidigare regler.

Extra fält, dubbla JSON-nycklar, felaktiga datatyper och påhittade bank-ID:n avvisas. Godkända textfält renderas som text. Hela uppladdningen är högst 256 KiB; framtida observationer utöver fem minuters klockmarginal avvisas. Inga råa siddata eller autentiseringsfält ingår.

För SEB v2/v3 och provider v1 returneras `{draft_id, status, replayed, summary}` där `summary` innehåller heltalsräknarna `new`, `updated`, `unchanged`, `needs_review`. Summan motsvarar inskickat radantal. Endast det äldre SEB v1-formatet får de tre ursprungliga svarsfälten för kompatibilitet. Ny överföring ger HTTP 201 och identiskt återförsök 200. UUID och statusvalidering finns i både klient och server. Endast `needs_review` öppnar granskningsflödet; helt hanterad överföring leder till panelens rot. Samma nyckel/uppladdnings-ID med annat innehåll ger konflikt.

Popupen använder `credentials="omit"`, `redirect="error"`, `referrerPolicy="no-referrer"`, storleksgräns och tidsgräns. Den gör inga automatiska återförsök. Samma öppna popup återanvänder ID vid manuellt återförsök. Ny läsning eller ny popup ger nytt ID, medan postmatchningen i databasen fortfarande känner igen tidigare importerade rader. Länkar byggs lokalt av sparad origin och eventuellt `/#extension-draft={UUID}`; inga nycklar eller servervalda adresser används i länkarna.

### Automatisk igenkänning

Nya automatiska poster använder `parser_version="extension-auto-v1"` och lokala ID:n med prefixet `local-extension-auto-v1:`. Den separata granskningen använder fortsatt `extension-review-v1`. Båda sätter privat klassificering, källans dokument-/bankevidens och partiell täckning.

Matchningar lagras privat med omfattningen plan, källa, källperson, källkonto och posttyp. En ny nyckel för samma omfattning ska återanvända matchningarna. Fingeravtrycket består av normaliserad mottagare, exakt belopp, valuta, visat datum samt referens när den finns. Det är en lokal observationidentitet, inte ett bankutfärdat faktura-ID.

Från 0.9.0 kan Kivra och en bank stämmas av inom samma plan/källperson. En entydig fullständig match kan koppla bankbetalningen till en Kivra-faktura; svaga överlapp eller flera kandidater stoppas för granskning i stället för att skapa en andra automatisk kostnad. En möjlig fakturakopia i två källor kan bekräftas som befintlig faktura utan att ursprung, observationstid eller status hos den tidigare fakturan skrivs över. Privat `observation_source` i matchningsminnet bevarar att en Kivra-identitet uttryckligen har kopplats även efter nyckelgallring. Det ger inte allmän automatisk sammanslagning mellan banker.

Om bankbetalningen importerats först kan en senare Kivra-faktura granskas med `linked_payment_id`. Den befintliga betalningen får en länk tillbaka till fakturan, atomiskt med importen och med granskningshistorik; bankens observationstid/status/evidens ändras inte. Förhandsgranskningen binder betalningens innehåll och databasrevision. En ändring kräver ny granskning. Dessa utökningar gäller tilläggsflödet, inte generell bildimport. Upprepade avläsningar återanvänder bekräftade identiteter. Flera verkliga bankuppdrag som avser samma faktura får inte kollapsa till ett.

- En komplett ny rad utan motsägande kandidat importeras direkt. Saknad valuta använder planens valuta, för närvarande SEK; en uttrycklig annan valuta konverteras inte.
- En exakt känd rad återanvänder befintlig identitet. Ändrad radordning och nytt uppladdnings-ID skapar ingen kopia. Även tidigare manuellt importerade poster kan kännas igen när deras sparade uppgifter räcker.
- Identiska syskonrader hanteras som flera förekomster. Två rader i samma avläsning blir inte en kostnad. Om lika rader har olika status och identiteten inte går att avgöra krävs granskning.
- Ändrat belopp, datum inom sju dagar eller annan möjlig identitetskonflikt går till granskning när samma faktura kan avses. Nästa månads faktura blir inte föregående månads faktura bara för att OCR återanvänds. OCR är inte ensamt ett stabilt faktura-ID; [Unionen beskriver exempelvis samma OCR varje månad](https://www.unionen.se/medlemskapet/fragor-och-svar-om-medlemsavgiften).
- En avläst betalningspost kan länkas till en entydig faktura i rätt omfattning. Likhet mellan enbart mottagare och belopp räcker inte. Samma belopp/valuta/datum men olika mottagarnamn ger granskning i stället för tyst ny dubbelkostnad; inga namn slås ihop med ungefärlig matchning. En fakturaetikett skapar aldrig ett påhittat betalningsuppdrag.
- Äldre observationer får inte ersätta nyare. En okänd status skriver inte över tidigare explicit status. Ekonomiska ändringar samtidigt med okänd ny status kan därför behöva granskas.
- Frånvaro raderar inget och betyder aldrig betald. Utan bank-ID går två helt identiska fakturor som aldrig observeras samtidigt inte säkert att skilja åt; detta är en uttrycklig begränsning.

### Kvarvarande granskning och gallring

Bara tvetydiga rader behålls som granskningsunderlag med ursprungliga radnummer och fasta orsakskoder. Panelen förifyller planens valuta där bankvalutan saknas. Ägaren kan välja ny/befintlig post, rätta uppgifter och gå genom preview/commit. Tillåtna fält, personlig inloggning, CSRF, ägare, senaste preview, livslängd och databasrevision kontrolleras som tidigare. Att kasta återstående utkast tar inte bort poster som redan importerats automatiskt.

Automatisk matchning och import sker under databasens gemensamma lås och i samma transaktion på båda motorerna. Lokal identitet, ekonomipost, koppling, kvitto och matchningsmetadata ska sparas tillsammans. Granskningscommit binder också ägare, preview och revision i samma transaktion. Den vanliga `/api/import/commit` får inte kringgå tilläggsflödets kontroll.

Högst 20 väntande utkast, 1 000 behållna överföringsposter och 30 autentiserade uppladdningsförsök per minut och nyckel tillåts. Felaktigt innehåll med giltig nyckel räknas mot minutgränsen. Kvarvarande underlag kan granskas i sju dagar och rensas vid commit, borttagning eller utgång. Begränsad återförsöksmetadata behålls till nyckelns utgång eller återkallelse plus sju dagar, det som inträffar först. Gallring körs vid start, periodiskt och vid skrivoperationer.

Sparade ekonomiposter och deras lokala matchningar hör till databasens ordinarie privata bevarande och överlever nyckelns utgång. De omfattas inte av utkastens sjudagarsfrist; annars skulle nya avläsningar skapa dubletter igen. Backup innehåller matchningarna och följer installationens separata skydds-/gallringspolicy.

## 7. När de verkliga bankproven är klara

- En befintlig e-faktura och en befintlig signerad framtida betalning i vardera SEB och Nordea kan avläsas var för sig med rätt belopp, datum, konto/källägare och status.
- Originaldata jämförs visuellt med förhandsgranskningen. Parsern skiljer förberett uppdrag från signerat.
- Paginering/otillgängliga delar markeras; okänd status ger kontrollbehov.
- Exportens tillåtna fält granskas, och inga autentiseringsuppgifter eller sessionslänkar finns med.
- Samma export kan importeras två gånger utan dubbla händelser.

Det implementerade syntetiska bildflödet ersätter inte dessa verkliga bankprov. För mobil bildimport gäller även [kraven på ny bild av samma faktura, lokal matchning och gallring](MOBILE_IMPORT.md#minsta-lokala-prov-för-båda-bankerna).

Det här provet kräver inte bankbetalning, publicering av tillägget eller att bankens interna API:er undersöks. Om avläsning enligt relevanta villkor inte fungerar används samma importkontrakt med manuell inmatning.
