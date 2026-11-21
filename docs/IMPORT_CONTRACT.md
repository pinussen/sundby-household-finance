# Importkontrakt och första tekniska prov

Version 0.4, 2026-11-21. **Panelens strukturerade JSON-import implementeras i denna repoetapp; bankavläsningen är ännu inte implementerad eller verifierad.** JSON nedan är syntetisk testdata och visar projektets eget format, inte ett SEB-API. Kontraktet är gemensamt för lokal SQLite och separat PostgreSQL. Samlad faktisk provstatus finns i [DESIGN.md](DESIGN.md).

## 1. Beslut för första bankavläsningsprovet

Användaren loggar in som vanligt på sin dator. Ett tillägg läser en bestämd vy efter ett uttryckligt klick och visar resultatet i tilläggets egen förhandsgranskning. Resultatet sparas som JSON och importeras sedan i panelen. Då kan vi kontrollera avläsningen innan nätverkssynk och parning byggs. Verklig export sparas utanför Git och molnsynkade mappar, förs till appens privata importkatalog och rensas från klienten efter verifierad import enligt lokal rutin. Raderna sparas i installationens valda privata databas. Se [PRIVACY.md](PRIVACY.md).

Chrome/Chromium är ett möjligt första testmål; faktisk desktopwebbläsare behöver fastställas. `activeTab` ger tillfällig åtkomst efter en användarhandling och kan kombineras med `scripting`. Ett isolerat content script kan läsa DOM. Detta stöds av [Chromes dokumentation om activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) och [content scripts](https://developer.chrome.com/docs/extensions/develop/concepts/content-scripts).

Det finns ingen garanti om enbart läsning i dessa behörigheter: kod med åtkomst till DOM kan även ändra den. Kravet på skrivskydd mot banken måste uppfyllas av granskad kod och prov: inga klick, formulärändringar eller bankanrop.

Första versionens tillägg ska:

- Kräva användarinitiering och exakt kontroll av observerad bankdomän/vy. Ingen bred `<all_urls>`-behörighet.
- Läsa en bestämd tillåten fältlista från synlig DOM. Ingen hel HTML-export, `MAIN`-world-injektion, nätverksavlyssning, cookies, lagrings-/tokenavläsning eller sessionsbundna URL:er.
- Visa bankens radantal/filter och vilken del som faktiskt kunnat läsas. Paginering, iframes och virtualiserade listor måste observeras före adapterimplementation.
- Sluta med begripligt fel om kända fält saknas. Ett parserfel får inte bli en giltig tom lista.
- Exportera efter förhandsgranskning. Servern validerar samma innehåll igen. Verklig JSON hanteras som privat ekonomidata.

Serverbaserad Playwright används inte för bankinloggning i första versionen. Sparad autentiseringsstatus kan innehålla känsliga cookies och headers, vilket [Playwrights dokumentation](https://playwright.dev/docs/auth) uttryckligen tar upp. Playwright kan senare användas för tester mot helt syntetiska sidor.

## 2. Paketformat

Det körbara schemat är [import_schema.py](../src/household_finance/import_schema.py). Okända fält, dubbla JSON-nycklar och felaktiga datatyper avvisas; bankens autentiseringsfält ingår inte. Gränserna är 2 MiB per paket, högst 64 samlingar och totalt 2 000 poster. `data_classification` är `synthetic` för helt påhittade testdata och `private` för verkligt underlag. Klassificeringen ger inga extra behörigheter.

Den kompletta, körbara [demofilen](../src/household_finance/demo/household-demo.json) innehåller alla huvudtyper utom aktiva reservationer. Exemplet nedan visar en enda fakturasamling.

En batch kan innehålla flera samlingar, men **varje vy har egen observationstid och täckning**. Här visas bara en fakturasamling; paketet säger ingenting om konto, autogiron eller betalningar som inte lästs.

```json
{
  "schema_version": "1",
  "batch_id": "demo-batch-001",
  "source": "seb_web",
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

`match_state="linked"` betyder en uttrycklig koppling som ska granskas i förhandsgranskningen. Importören kontrollerar att målposten finns i samma konto eller batch. En okänd mållänk ger kontrollbehov. Liknande belopp eller namn skapar ingen automatisk koppling. I första gränssnittet rättas en osäker matchning genom ett granskat uppdaterat underlag; automatisk kandidatmatchning och en särskild dialog för manuella sammanslagningar ingår inte.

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

Första importen riktas uttryckligen mot ett befintligt lokalt konto. Saknat källkonto, exempelvis en personlig fakturainkorg, eller ett källalias som skiljer sig från det valda kontots alias kräver en särskild kontobekräftelse. En batch med flera olika angivna källkonton avvisas. Källpersonens alias är fortfarande bara ursprungsinformation, aldrig autentisering.

## 4. Fullständighet, identitet och återförsök

`coverage.state` är `complete`, `partial`, `unknown` eller `failed`. `complete` gäller endast avgränsningen i `scope`; det betyder inte att hushållets samtliga räkningar är kända. Fältet kräver stöd från radantal, filter och observerad sidindelning. Ett antal synliga rader i en virtualiserad lista är inte ett totalantal.

- `(source, batch_id)` och en serverberäknad hash binder återförsök till samma payload. Samma ID/samma innehåll returnerar föregående kvitto. Samma ID/annat innehåll ger konflikt och ändrar inget.
- En upprepad post i en ny batch matchas separat. Ny observation får uppdatera status/uppgifter och behåller föregående observation i historiken; identiteten byts inte bara för att belopp eller status ändrats.
- Stabil fakturaidentitet omfattar rätt bank och personlig inkorg. Stabil betalnings-/transaktionsidentitet omfattar rätt bank och konto. Två personers observation av samma kontotransaktion ska inte skapa två kontoeffekter.
- Om stabil identitet saknas föreslås koppling utifrån mottagare, referens, belopp och datum. Likhet är inte bevis. Användaren kan bekräfta/förkasta förslaget; en tvetydig post får inte tyst slås ihop.
- Koppling betyder inte full reglering: belopp och valuta måste stämmas av. En säker delbetalning lämnar ett restbelopp; annars visas beloppsavvikelse och granskningsbehov.
- Frånvaro, även i en komplett lista, ändrar inte status till betald. En senare explicit bankuppgift kan däremot uppdatera status.
- Äldre exporter får inte skriva över nyare status/saldo. De får sparas som äldre observationer. Tidskonflikter visas för granskning.

## 5. Import till panelen

1. **Förhandsgranska:** validera schema, datatyper, valuta, kontomappning och radantal; visa nya/ändrade poster, osäkra kopplingar och ofullständiga vyer. En privat fakturainkorg kopplas inte automatiskt till valt räkningskonto.
2. **Bekräfta lokalt:** bind kvittensen till förhandsgranskad innehållshash, servergenererat gransknings-ID och den databasrevision som granskats. Om en annan import ändrat berörda uppgifter krävs ny granskning.
3. **Spara atomiskt:** observationer, kopplingar och importkvitto sparas tillsammans. Räkna om prognosen från de sparade uppgifterna. Visa antalet importerade poster och kvarvarande begränsningar.

Granskningen lagras privat i databasen och binds till importören. Den gäller i 30 minuter. Bekräftelse tar bara ett gransknings-ID; klienten får inte skicka ett ersättningsinnehåll i detta steg. En atomisk revisionskontroll skyddar mot ändringar sedan granskningen. Äldre observationer behålls i historiken utan att skriva över nya; motstridiga uppgifter vid samma observationstid markeras för granskning.

Webben visar granskningen före knappen för sparning. CLI skriver en privat granskningsfil utanför checkouten och anger dess lokala sökväg. Den filen räknas som privat ekonomidata och behöver lokal rensning när den inte längre behövs. Samma krav gäller lagrade förhandsgranskningar i databasen; automatisk gallring är ännu inte implementerad.

Samma regler ska gälla i SQLite och PostgreSQL. Bekräftelsens revisionskontroll och ändringar måste ingå i samma transaktion; en låsningsmetod som bara fungerar i en motor räcker inte. Import mot en otillgänglig vald databas ska misslyckas tydligt och får inte hamna i en automatiskt skapad reservdatabas.

Första implementationen stoppar filen vid struktur-/schemafel i stället för att tyst importera en del. Korrekt formaterade poster med okänd information får däremot finnas med, med varning. Importerad text renderas som text, aldrig HTML. Förslag på formatfel: `UNSUPPORTED_SCHEMA`, `INVALID_AMOUNT`, `AMBIGUOUS_DATE`, `ACCOUNT_NOT_MAPPED`, `UNKNOWN_STATUS` och `BATCH_CONFLICT`.

## 6. Direkt synk senare

När avläsning och filimport fungerar kan tillägget paras mot en fast HTTPS-adress i hemnätet. Använd en separat återkallelig importbehörighet med minsta rättighet. Den är en panelbehörighet, aldrig en banktoken. Serveradress sätts i tilläggets inställningar och får inte styras av bankens sidinnehåll.

Anrop från tilläggets egen kontext med specifika host permissions är skilt från content-script-anrop; se [Chromes nätverksdokumentation](https://developer.chrome.com/docs/extensions/develop/concepts/network-requests). Lokal TLS, faktisk webbläsare, VPN och eventuella nätverksrestriktioner måste provas. Serverkvitto och samma batch-ID krävs för säkra återförsök. Detta är ännu inte implementerat eller utlovat för någon viss mobilwebbläsare.

## 7. När första teknikprovet är klart

- En befintlig e-faktura och en befintlig signerad framtida betalning kan avläsas var för sig med rätt belopp, datum, konto/källägare och status.
- Originaldata jämförs visuellt med förhandsgranskningen. Parsern skiljer förberett uppdrag från signerat.
- Paginering/otillgängliga delar markeras; okänd status ger kontrollbehov.
- Exportens tillåtna fält granskas, och inga autentiseringsuppgifter eller sessionslänkar finns med.
- Samma export kan importeras två gånger utan dubbla händelser.

Det här provet kräver inte bankbetalning, publicering av tillägget eller att bankens interna API:er undersöks. Om avläsning enligt relevanta villkor inte fungerar används samma importkontrakt med manuell inmatning.
