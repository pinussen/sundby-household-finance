# Sundby – gemensam hushållsekonomi

Designversion **0.6**, paket **0.2.1**, 2026-11-21. Status: kodleverans med syntetisk import, personlig inloggning, webböversikt och prognos är verifierad för repoöverlämning. Separat demo i målmiljön har rapporterats godkänd; privat HTTPS, klienternas webbprov, återläsning och bankintegration återstår.

## 1. Syfte och beslutad inriktning

En privat, självhostad webbpanel där två hushållsmedlemmar med egna inloggningar ser samma ekonomi. SEB är första datakälla. Nordea är en senare adapter till samma datamodell. Användaren godkänner betalningar hos banken; panelen samlar överblick, åtgärdsbehov och saldoprognos.

Vardagsfrågorna är: Vilka räkningar finns? Vilka väntar på godkännande? Vilka har signerats? Vad väntas dras automatiskt? Hur mycket finns kvar ett visst datum och när behöver kontot fyllas på?

Den gemensamma överblicken är skild från personlig bankbehörighet. En delad panel ger ingen åtkomst till den andres bankinloggning och kan inte fortsätta hämta personliga fakturor om ingen längre har behörig åtkomst till dem. Lösningen ersätter därför inte hushållets separata kontinuitetsplan.

**Fast krav från v0.3:** källkoden ska kunna publiceras senare. Alla verkliga hushålls- och installationsuppgifter hålls utanför Git-checkouten. Från v0.5 väljer installatören privat datalagring: lokal SQLite eller separat PostgreSQL. Endast helt syntetiska exempel får finnas i repot. Se [PRIVACY.md](PRIVACY.md) för dataplacering, kontoidentifiering och saneringsstatus.

## 2. Leveranskontrakt och projektstatus

Design, användargodkänd sanering av historiska författaruppgifter, databasgrund och en sammanhängande körbar testversion är genomförda. Användaren ansvarar för den verkliga körningen. Utvecklingsproven använder endast syntetiska data och isolerade databaser; ingen bank eller befintlig hushållsdatabas kontaktas. Driftunderlag finns i [RUNNING.md](RUNNING.md) och [DEPLOYMENT.md](DEPLOYMENT.md).

| Kriterium för denna analys | Status och belägg |
|---|---|
| Återanvänd v0.1:s mål och gör första versionen avgränsad | Klart: detta dokument och etapperna nedan |
| Skilj verifierade bankfunktioner från antaganden | Klart: [källmatris och observationer](SEB_DISCOVERY.md) |
| Beskriv säker import med fullständighet, tid och dubbletthantering | Klart: [importkontrakt](IMPORT_CONTRACT.md) |
| Specificera status och saldoprognos utan dubbelräkning | Klart: avsnitt 4–6 och [acceptansfall](ACCEPTANCE.md) |
| Ange när nästa praktiska prov kan anses lyckat | Klart: importkontraktets provkriterier; själva provet är inte gjort |

### Avslutad del: databasgrunden i v0.5

Kodsteget omfattar `Account`, `BalanceSnapshot`, transaktioner, gemensamma migrationer och privat konfiguration. Det är klart när:

1. Samma modeller och migrationer kan spara och läsa tillbaka syntetiska uppgifter mot både en verklig SQLite-fil och en isolerad PostgreSQL-testdatabas.
2. Öresbelopp, negativa saldon och tidszonsmedvetna observationstider bevaras; relationskrav och återställning vid transaktionsfel fungerar i båda motorerna.
3. SQLite och anslutningshemligheter hålls utanför kodträdet, även vid prövade symboliska länkar, och offentliga felmeddelanden återger inga anslutningsuppgifter eller testposters innehåll.
4. Felaktig eller otillgänglig vald databas ger ett tydligt fel; appen skapar inte tyst en alternativ databas.

**Status: databasgrunden klar, kriterierna ovan verifierade med syntetiska data.** 62 tester passerade utan överhoppade fall. Testresultat och körinstruktioner hör till [DATABASE.md](DATABASE.md). Inga tester mot en verklig hushållsdatabas ingår. Byte mellan motorerna flyttar inte befintliga data; ett sådant överföringsverktyg ligger utanför detta kodsteg.

### Aktuell leverans: körbar testversion i repot

Koden och testunderlagen är klara för överlämning när den syntetiska filen kan förhandsgranskas, importeras och visas i panelen, med samma resultat i SQLite och PostgreSQL. Den befintliga panelens krav behålls:

1. Båda kan logga in separat och se samma valda hushållskonto och fakturor.
2. Manuell strukturerad import är förhandsgranskad, spårbar och säker att göra om.
3. Nya fakturor, osignerade uppdrag, signerade betalningar och bokförda uttag visas korrekt.
4. Daglig prognos för 30/60/90 dagar inkluderar både kända kostnader och tydligt märkta uppskattningar; varningen anger belopp och tid för påfyllning.
5. Saknade autogirobelopp, gamla saldon och ofullständiga importer syns som brister, inte som nollkostnad eller grönt besked.
6. [Acceptansfallen](ACCEPTANCE.md) passerar, och import/gränssnitt skickar inga betalningar till banken.

Kriterierna omfattar från v0.3 även separationen mellan kod och driftdata: verkliga importer får inte skriva till repot, och loggar/fel får inte återge privat innehåll. Det ska verifieras i implementationen före användning med verkliga data.

**Aktuell verifieringsstatus: repoetappen klar.** Den samlade körningen `python -m pytest --require-postgres -q --tb=short` gav **202 passerade tester, inga överhoppade fall**. Databas- och importfallen kördes på både SQLite och en verklig isolerad PostgreSQL 16.2, med Python 3.12.14. Testerna omfattar bland annat atomisk import, återförsök utan dubbletter, kontoavgränsning, ofullständigt eller filtrerat underlag, bevarade fakturakopplingar vid ny observation, prognos, personlig inloggning, CSRF, sessionsavslut och neutral felhantering. Åtta nya loggtester omfattar lyckade läsningar/importer, DEBUG/echo, direkta handlers, återskapad pool och poolfel. En beroendevarning om Starlettes HTTP-testklient kvarstår; den gav inget testfel.

Wheel-paketet 0.2.0 installerades separat från källträdet. Dess medföljande migrationer, demofil och webbfiler användes för ett funktionellt DOM/HTTP-prov: inloggning, fakturafilter, 90-dagarskurva, förhandsgranskning, återimport utan dubbletter, säker textrendering av påhittad HTML och utloggning passerade. Provet verifierar körbarheten och webblogiken; visuell kontroll i en renderande webbläsare och prov på de verkliga klienterna återstår i driftmiljön. [ACCEPTANCE.md](ACCEPTANCE.md) skiljer panelens automatiska fall från observation i en verklig bank.

**Rättning i paket 0.2.1:** det tidigare loggprovet täckte misslyckad skrivning men fångade inte DEBUG-loggning av lyckade SELECT-resultat. Läckan reproducerades med en påhittad markör. Rå engine-/pooldiagnostik filtreras nu enligt [DATABASE.md](DATABASE.md#databasloggning); samma regression faller på markörläckan mot den gamla koden och passerar efter rättningen. Det installerade 0.2.1-paketet har också provats med migration, demoimport och verklig SELECT under DEBUG. Inga tabeller ändras.

**Rapporterat prov i målmiljön:** driftansvarig har meddelat att commit `11eed54` installerats i en separat Pythonmiljö, att samtliga dåvarande 194 tester passerat inklusive isolerad PostgreSQL och att demots inloggning och påfyllning på 5 450 kr stämt. Rapporten avser 0.2.0; loggrättningen behöver hämtas separat. Ingen verklig hushållsdatabas ingick i provet. Testtjänsten var stoppad och privat webbåtkomst ännu inte öppnad. Detta är återrapporterad driftstatus, inte ett oberoende nät-/webbläsarprov från utvecklingsmiljön.

Denna repoetapp omfattar en syntetisk JSON-fil med fast facit, samma import- och prognoslogik för båda motorerna, en autentiserad enkel webbpanel samt körguide och generiska driftmallar. Webbläsartillägg, bankhämtning, betalningsinitiering, faktisk VM-installation, verklig TLS-/VPN-åtkomst och verifiering av installationens backup ingår inte i kodleveransens utförda prov. De två senare driftkraven ska vara uppfyllda innan verkliga data används.

Automatiska tester ersätter inte ett driftprov med båda användarna. Det är användarens återstående körning; utvecklingen och repoöverlämningen kan bli klar före det provet.

## 3. Första versionens omfattning

- Ett valt räkningskonto i SEK, två användare och en gemensam mobilanpassad vy. Kontot väljs uttryckligen vid import; fakturor antas inte tillhöra räkningskontot enbart för att de syns i samma internetbank.
- Fakturor, bankens kommande betalningar, specifika autogirodragningar och manuellt registrerade återkommande kostnader/insättningar.
- Bolåneränta, amortering, stående överföringar och bankavgifter ska kunna representeras som kontohändelser även när de saknar e-faktura. Det är nödvändigt för kontots prognos, inte en ny separat lånemodul.
- Manuell JSON-import/formulär först. Faktura-PDF kan vara underlag för manuell registrering; generell PDF-tolkning/OCR krävs inte för första provet.
- Lokala varningar och indikator för senaste observation per källa. Eventuell direkt synk via tillägg följer först efter verifierad avläsning.

Utanför första versionen: betalningsinitiering, automatisk bankinloggning, serverlagrad banksession, molnbaserad tolkning av bankdata, avancerad budgetanalys, automatisk växling av valuta och sammanslagning av flera kontons saldon. HA/Telegram-notiser, Nordea-adapter, PDF-arkiv och Open Banking-koppling finns kvar som senare möjligheter.

## 4. Data och status

### 4.1 Håll fyra saker åtskilda

| Begrepp | Innebörd | Vad det inte bevisar |
|---|---|---|
| Faktura | Ett betalningskrav med avsändare, belopp och förfallodag | Att ett betalningsuppdrag har signerats |
| Betalningsuppdrag | Bankens registrerade uppdrag och dess status | Att pengar redan har dragits |
| Bokförd transaktion | Ett faktiskt bokfört kontouttag/en insättning | Att fakturan har avförts ur e-fakturainkorgen |
| Autogiromedgivande | Tillstånd till återkommande dragningar | Nästa belopp eller nästa dragning |

SEB beskriver att en e-faktura läggs i uppdragslistan och därefter signeras. Banken anger också att borttagna fakturor hamnar bland behandlade. Därför får varken listplacering eller ett osignerat uppdrag tolkas som genomförd betalning. Se [källa S2](SEB_DISCOVERY.md).

### 4.2 Statusfält

- `invoice_state`: `open`, `handled`, `cancelled`, `unknown`. `handled` betyder endast observerad hantering/arkivering. `cancelled` kräver uttryckligt stöd eller en märkt manuell uppgift.
- `payment_state`: `not_scheduled`, `draft`, `scheduled`, `booked`, `failed`, `cancelled`, `unknown`. `scheduled` kräver en uttrycklig bankuppgift att uppdraget är signerat/auktoriserat för utförande; enbart registrering som utkast räcker inte. `booked` kräver ett utförandebelägg.
- `evidence_kind`: `bank_ui`, `statement_import`, `issuer_document`, `manual`, `estimate`. Detta beskriver uppgiftens ursprung, inte en garanti att den fortfarande är aktuell.
- `match_state`: `linked`, `unmatched`, `needs_review`. Koppling mellan faktura, uppdrag och transaktion är ett separat beslut.
- Originalets statusetikett och observationsdatum sparas. Manuella anteckningar skriver inte över bankobservationen.

Vyn härleder statusen **Åtgärd krävs**, **Förberedd – ej signerad**, **Signerad – väntar**, **Genomförd**, **Misslyckad** eller **Behöver kontrolleras** ur dessa fält. En faktura som behöver godkännas är fortfarande en känd kostnad i planeringsprognosen.

Om en bokförd betalning har matchats men fakturan fortfarande ligger aktiv, visas ett kontrollärende om originalfakturan. Utbetalningen räknas inte igen. En borttagen betalningsplan befriar inte automatiskt hushållet från fakturakostnaden.

Ett betalningsbelopp måste även täcka rätt fakturabelopp i rätt valuta innan hela fakturan visas som reglerad. Delbetalning eller ändrat uppdragsbelopp ger ett restbelopp när kopplingen är säker, annars **Behöver kontrolleras**. En matchad betalning på 2 500 kr får inte avsluta ett krav på 3 000 kr.

### 4.3 Minsta datamodell

| Objekt | Centrala uppgifter |
|---|---|
| `Account` | Lokalt alias, bank, valuta, hushållstillhörighet |
| `BalanceSnapshot` | Saldotyp, belopp, eventuell tillgänglig summa/reservation, observationstid och effektiv tid om känd |
| `Invoice` | Källidentitet, avsändare, belopp, referens, förfallodag, fakturastatus |
| `Payment` / `BookedTransaction` | Konto, belopp, referens, betalningsstatus, relevanta datum, kopplingar |
| `DirectDebitMandate` | Avtal/mottagare/konto/status; ingen automatisk framtida summa |
| `DirectDebitOccurrence` | En viss dragning eller uppskattning med belopp/datum och källa |
| `RecurringRule` | Förväntad kostnad/insättning, intervall, beloppsintervall och antaganden |
| `ForecastEvent` | Härledd kontoeffekt som länkar till ett verkligt betalningsbehov; kan räknas om |
| `ImportBatch` / `Observation` | Källa, person-/kontoavgränsning, tid, fullständighet och parserversion |
| `Household` / `User` / `AuditEvent` | Behörighet, importör, ändrings- och granskningshistorik |

Pengar lagras som heltal i ören; saldon får vara negativa. Kontohändelser har icke-negativ beloppsstorlek och separat riktning in/ut. Referenser lagras som strängar så att inledande nollor bevaras. Okänt belopp är `null`, aldrig 0. Tidsstämplar normaliseras till UTC, bevarar den observerade tidpunkten och återges med tidszon; bankdatum tolkas i `Europe/Stockholm`.

## 5. Saldoprognosen

### 5.1 Utgångspunkt och avstämning

Huvudprognosen utgår från ett **bokfört saldo med känd observationstid** och kontoeffekter som inte redan ingår där. Disponibelt belopp visas separat. Har källan bara disponibelt saldo eller en ospecificerad saldorubrik visas en preliminär beräkning med tydlig begränsning; den får inte presenteras som fullständigt avstämd.

En ny saldoobservation ersätter startpunkten. Bokförda poster som redan ingår i den startpunkten räknas inte en gång till. Om en betalning uppges vara genomförd men saldot är äldre och tidsordningen inte kan avgöras, krävs ny saldoobservation eller markerad manuell avstämning. Importtid är inte samma sak som transaktionstid.

Reservationer kan redan påverka disponibelt saldo. Första versionen gör ingen automatisk gissning om att skillnaden mellan två saldon är exakt summan av reservationer; kredit och andra avvikelser måste också kunna finnas. Identifierade reservationer länkas till samma ekonomiska händelse och hanteras en gång. Saknas underlag visas osäkerheten och ett försiktigt alternativ, inte ett säkert påfyllnadsbelopp.

### 5.2 Tre tydligt namngivna vyer

1. **Bankens registrerade uppdrag:** endast observerade framtida uppdrag som återstår efter startpunkten. Detta är en jämförelsevy och kan sakna fakturor som ännu inte godkänts.
2. **Planerade hushållsutgifter:** registrerade uppdrag plus kända obetalda fakturor, bolån, kommande aviserade autogiron, återkommande uppskattningar och förväntade insättningar. Detta är standardvyn.
3. **Försiktigt scenario:** uppskattade utgifter räknas med vald högre nivå/tidigare tid, medan osäkra insättningar utesluts eller senareläggs. Antagandena visas.

En uppskattad månadsdragning ersätts av den exakta aviseringen för samma period när en säker koppling finns. En planerad betalning ersätter den del av fakturans prognoshändelse som den faktiskt täcker. En bokförd transaktion avslutar motsvarande framtida händelse när saldoavstämningen medger det. Fakturan och det uppdrag som fullgör den ger en gemensam kontoeffekt i varje scenario; ett säkert kvarvarande restbelopp räknas separat. Två olika aktiva bankuppdrag kan däremot båda dra pengar och ska behandlas som två möjliga uttag med dubbelbetalningsvarning tills saken är utredd.

Förfallna, ej avstämda kostnader får inte falla ur prognosen bara för att datumet passerat. De visas som omedelbart behov/kontrollärende. Kostnader med okänt belopp eller okänt datum visas i en separat lista; eventuella manuella reserver är uttryckliga antaganden, inte tyst nollvärde.

### 5.3 Datum och varningstid

Spara separat: `invoice_due_date`, `bank_payment_date`, `expected_debit_date`, `bank_debit_at` när den exakta tidpunkten faktiskt är känd samt `funds_required_by`. Behåll alltid källans ursprungliga datum och ange vilken regel som ligger bakom en härledning.

SEB:s publicerade regler visar att täckning kan behövas före mottagardagen, och att autogiro och bolån har egna regler. Reglerna dokumenteras i [SEB-underlaget](SEB_DISCOVERY.md); bankens observerade datum väger tyngre än en uppskattning. En enskild webbsida räcker inte för att anta alla helgdagsfall eller exakt genomförandetid.

Daglig slutsumma är inte tillräcklig när en utbetalning och en insättning hamnar samma dag. Vid okänd ordningsföljd räknar det försiktiga scenariot utbetalningen först. Både lägsta uppskattade nivå under dagen och saldo vid dagens slut kan då visas. En överföring från annan bank räknas som tillgänglig först vid förväntad ankomst, inte vid avsändning.

Beräkning per scenario och kontotidpunkt:

`saldo(t) = startsaldo + ännu ej inkluderade inbetalningar till t − ännu ej inkluderade utbetalningar till t`

`påfyllnad = max(0, vald buffert − lägsta saldo under vald horisont)`

Förslaget betyder: detta belopp behöver vara framme **före den första relevanta täckningsgränsen**, för att bibehålla bufferten givet scenariot. Det är inte ett automatiskt överföringsuppdrag. Saknas tillräckliga data ska beräkningen markeras som ett minimum/estimat eller lämnas utan exakt beloppslöfte.

## 6. Import, aktualitet och dubbletter

Fullständighet bedöms per konto, person, vy, filter och datumintervall. En lyckad saldoimport betyder inte att fakturorna också är uppdaterade. Visa observationstid för varje del och varna vid konfigurerad ålder; ett föreslaget startvärde är 48 timmar, inte ett banklöfte om aktualitet.

En tom lista, missad sida, timeout eller bortfallen post bevisar aldrig betalning eller makulering. En partiell import får lägga till observationer men inte radera tidigare kostnader. Även en komplett listas frånvaro ger endast status att posten inte återfanns, tills annan evidens finns.

Samma importfil får inte skapa en andra kostnad. Olika importer matchas med stabila käll-ID:n när de finns. Matchning på mottagare, referens, belopp och datum är annars ett förslag; tvetydighet går till granskning. Personliga fakturainkorgar hålls separata som källa, medan samma kontotransaktion från två personers observationer ska kunna matchas.

Två betalningar som liknar samma faktura måste visas som en konflikt och möjlig dubbelbetalning. De får inte tyst slås samman. Otydliga matchningar gör prognosen preliminär tills användaren har valt korrekt koppling.

Detaljer och exempel finns i [IMPORT_CONTRACT.md](IMPORT_CONTRACT.md).

## 7. Användargränssnitt

Överst: observerat saldo med exakt saldorubrik/tid, lägsta planeringssaldo för vald period, första riskdatum och antal/belopp fakturor som behöver åtgärd. Sidan visar alltid om underlaget är ofullständigt.

En saldokurva visar buffert och skillnad mellan registrerade, förväntade och försiktiga scenarier. Ett datum visar sina in-/utbetalningar och antaganden. Beloppet som behöver fyllas på länkar till beräkningen.

Fakturatabellen visar avsändare, belopp, förfallodag, förväntad kontodag, faktura-/betalningsstatus, källa och observationstid. Filter: Åtgärd krävs, Planerade, Autogiron, Behöver kontrolleras och Alla. Datumfilter finns. Länk till bankens vanliga startsida får erbjudas; sessionbundna fakturalänkar återanvänds inte.

Inställningar omfattar valt konto, buffert, återkommande poster och högsta accepterad dataålder. Lokala varningar för förfallna fakturor, för lite pengar, importerfel och inaktuella uppgifter ingår. Framtida externa notiser är valfria och innehåller endast neutral information som standard.

## 8. Teknisk grund

- Liten självhostad tjänst i VM, med Ubuntu Server 24.04 LTS som generisk driftprofil. Python 3.12, SQLAlchemy och Alembic används för lagringen. FastAPI/Uvicorn och en enkel frontend används för testpanelen. Se [miljöplanen](DEPLOYMENT.md).
- Installatören väljer lokal SQLite eller separat PostgreSQL genom privat konfiguration. Samma datamodell, migrationskedja och affärslogik ska fungera med båda. Pengar lagras som heltal i ören; tidsstämplar normaliseras till UTC och återges med tidszon. Ingen automatisk reservdatabas skapas vid anslutningsfel. Se [databasbeslutet](DATABASE.md).
- Personliga panelkonton i en privat lokal användarfil med scrypt-hashade lösenord. Servern kontrollerar session och behörighet; importens källalias ger ingen behörighet. Sessionerna ligger i minne och denna version körs med en worker. TLS och privat LAN/VPN-åtkomst ordnas i driften. SSO är en senare möjlighet.
- Läs-API: `/api/accounts` och `/api/overview` med valt konto, visningsdatum och prognoslängd. Översikten innehåller fakturor, händelser och prognos. Lokal import: `/api/import/preview` och `/api/import/commit` med validering, granskningskvittens och idempotens. Det är skrivning till panelens databas, aldrig till banken. Webbsvar skickar öresfält med namn som slutar på `_minor` som heltalssträngar för att bevara precision i JavaScript; importfilens öresfält är JSON-heltal och okända belopp är `null`.
- Browserdelen läser bara tillåtna synliga fält efter användarens egen inloggning. Första transporten är en granskad JSON-fil; direkt lokal synk följer efter ett lyckat prov. Se [importarkitekturen](IMPORT_CONTRACT.md).
- Bankens autentisering stannar i användarens webbläsare. Inga bankcookies, tokens eller BankID-data lagras. Kontomappning och ekonomidata ligger i den valda privata databasen. Konfiguration, importer och loggar placeras i privata absoluta sökvägar utanför kodträdet, enligt [PRIVACY.md](PRIVACY.md). Maskering gör inte verkliga underlag lämpliga för Git.
- Krypterad backup, dokumenterad återläsning och minimala rättigheter före användning med verkliga data. Separat PostgreSQL får egen begränsad applikationsroll och privat anslutning med verifierad TLS; databasens backup omfattas inte automatiskt av app-VM:ens backup. Importhistorik ska kunna återställas. Backup/schemafel ska märkas; en gammal panel får inte låtsas vara uppdaterad.

## 9. Etapper och nästa beslut

| Etapp | Leverans | Faktisk status |
|---|---|---|
| 0: observation | Fältlista från SEB, saldotolkning, statusar och listtäckning; relevanta villkor kontrollerade | Officiella källor granskade; användarens vy och villkor för tillägg ej verifierade |
| 1a: databasgrund | Gemensamma modeller, migrationer och privat konfiguration för SQLite/PostgreSQL | Klar: 62 tester passerade; se [DATABASE.md](DATABASE.md) |
| 1b: panel | Syntetisk fil, granskad import, status, 30/60/90-dagarsprognos och personlig inloggning | Klar i repot: 202 tester; separat demo i målmiljön rapporterad godkänd för 0.2.0. Privat HTTPS och klientprov återstår |
| 2: SEB-avläsning | Användarinitierad export av verifierade vyer, följt av valfri direkt synk | Ej provad |
| 3: kompletteringar | Möjlig auktoriserad Open Banking-läsning för saldo/transaktioner | Ej valt, beställt eller integrerat |
| 4: utvidgning | Nordea-adapter, HA/Telegram, PDF-arkiv och förfinade prognoser | Senare backlog |

Inkomna privata e-fakturor via publikt API är inte verifierade för SEB/Nordea. Det är en öppen integrationsfråga, inte ett påstående att banker aldrig kan ändra tjänsterna. Panelens importgräns hålls därför oberoende av dagens insamlingsmetod.

Den avslutade repoetappen levererar syntetisk import, status, prognos och personlig panelinloggning enligt kontraktet ovan. Efter den rapporterade demokörningen är nästa driftsteg att installera loggrättningen och ordna privat HTTPS och personliga inloggningar inför klientprovet. [Demo och facit](DEMO.md) används fortsatt utan verklig bankexport.

För bankadaptern är närmaste praktiska steg att observera **en befintlig ny e-faktura och en redan signerad framtida betalning** i SEB:s desktopwebb. Dokumentera fältnamn och allmän struktur; exempel som checkas in ska vara helt syntetiska. Verkliga observationer, även maskerade, stannar lokalt. Välj därefter exakt parser och kontoavgränsning. Inga nya betalningar, avtal eller behörigheter behöver skapas för observationen.

## Ändrat i v0.6

- Implementerat och verifierat en sammanhängande körbar repoetapp med syntetisk import, personlig panelinloggning, status och prognos.
- Lagt den helt påhittade demofilen i paketet med fasta datum och ett reproducerbart facit.
- Kompletterat med körguide och generiska tjänste-/proxy-mallar; verklig installation görs av användaren.
- Behållit bankobservation och faktiska driftkontroller som separata, ännu ej verifierade moment.

## Ändrat i v0.5

- Gjort databasplacering till installatörens val: lokal SQLite eller separat privat PostgreSQL.
- Byggt en gemensam kodgrund med modeller för konto/saldo, migrationer och transaktionshantering; 62 tester passerade mot SQLite, isolerad PostgreSQL och privat konfiguration.
- Anpassat miljöplanen till VM och dokumenterat separat databasbackup och anslutningskonfiguration utanför Git.
- Bevarat nästa produktleverans: syntetisk import, status och saldoprognos. Automatisk överföring mellan databasmotorer ingår inte.

## Ändrat i v0.4

- Sanerat författar-/committermetadata i aktiv historik efter uttryckligt godkännande; historiska filträd bevarade.
- Dokumenterat gränsen mot äldre GitHub-objekt och kloner före framtida publicering.
- Specificerat en liten driftprofil och nästa kodleverans som kan utvecklas parallellt med miljön.

## Ändrat i v0.3

- Låst fysisk separation mellan kodcheckout och installationens privata data/konfiguration/loggar/backup.
- Förbjudit verkliga underlag i Git även när de är maskerade; exempel och fixtures ska vara helt syntetiska.
- Lagt till repoanvisningar, utökad ignorefil och acceptansfall för datagränsen.
- Dokumenterat personliga e-postmetadata i tidigare commits som ett öppet hinder inför framtida publicering. Repot är fortsatt privat.

## 10. Ändrat sedan v0.1

- Skiljer osignerad uppdragslista, signerad betalning, arkiverad faktura och bokfört uttag.
- Tar med kända ej godkända fakturor och övriga hushållsdebiteringar i standardprognosen.
- Specificerar saldotyp, avstämning, separata datum och täckningsgräns.
- Skiljer autogiromedgivande från en viss dragning.
- Lägger till fullständighet per vy, konservativ matchning och verifierbara acceptansfall.
- Gör första avläsningsprovet till förhandsgranskad filexport. Direkt synk finns kvar efter att datakällan har verifierats.
