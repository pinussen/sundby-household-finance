# Sundby – gemensam hushållsekonomi

Designversion **0.16**, panelpaket **0.10.0**, Edge-tillägg **0.6.0**, 2026-11-23. Användaren har bekräftat läsning av SEB:s kommande uppdrag, omläsning av fakturor utan dubbletter samt ny avläsning efter godkännande av resterande fakturor. Den verkliga SEB-kedjan och den senaste paneluppdateringen fungerar och ska inte provas om som ett nytt krav. **Kivra och Nordea i samma Edge-tillägg** är kodlevererade enligt nedan; de två nya tjänsternas verkliga DOM är ännu inte observerad. Nytt pipelineområde är **faktiska utgifter och kreditkortstransaktioner, i första hand SEB och Amex**. Den första smala kodgrunden finns nu; se [SPENDING_IMPORT.md](SPENDING_IMPORT.md) för avgränsningar.

## 1. Syfte och beslutad inriktning

En privat, självhostad webbpanel där två hushållsmedlemmar med egna inloggningar ser samma ekonomi. Både SEB och Nordea finns som valda bankkällor i den lokala bildimporten. Användaren godkänner betalningar hos banken; panelen samlar överblick, åtgärdsbehov och planering, även innan ett gemensamt bankkonto finns.

Vardagsfrågorna är: Vilka räkningar finns? Vilka väntar på godkännande? Vilka har signerats? Vad väntas dras automatiskt? Hur stora utgifter återstår vid olika datum? När ett saldo finns: hur mycket finns kvar och när behöver kontot fyllas på?

Den gemensamma överblicken är skild från personlig bankbehörighet. En delad panel ger ingen åtkomst till den andres bankinloggning och kan inte fortsätta hämta personliga fakturor om ingen längre har behörig åtkomst till dem. Lösningen ersätter därför inte hushållets separata kontinuitetsplan.

**Fast krav från v0.3:** källkoden ska kunna publiceras senare. Alla verkliga hushålls- och installationsuppgifter hålls utanför Git-checkouten. Från v0.5 väljer installatören privat datalagring: lokal SQLite eller separat PostgreSQL. Endast helt syntetiska exempel får finnas i repot. Se [PRIVACY.md](PRIVACY.md) för dataplacering, kontoidentifiering och saneringsstatus.

## 2. Leveranskontrakt och projektstatus

Design, användargodkänd sanering av historiska författaruppgifter, databasgrund och en sammanhängande körbar testversion är genomförda. Användaren ansvarar för den verkliga körningen. Utvecklingsproven använder endast syntetiska data och isolerade databaser; ingen bank eller befintlig hushållsdatabas kontaktas. Driftunderlag finns i [RUNNING.md](RUNNING.md) och [DEPLOYMENT.md](DEPLOYMENT.md).

### Tillagt i pipelinen: faktiska utgifter och kreditkort

Målet är att kunna följa vad hushållet faktiskt köper, med automatisk transaktionshämtning där en verifierad anslutning finns. Kortköpen hör till utgiftsanalysen; betalningen av kortfakturan hör till räkningskontots kassaflöde. De får inte bli två konsumtionskostnader. Kortkonto och räkningsplan måste därför modelleras separat, även när de finns hos samma bank.

Analysleveransen och den första smala kodgrunden är dokumenterade i [SPENDING_IMPORT.md](SPENDING_IMPORT.md). Panel 0.10.0 har separat finansiellt konto-/transaktionsschema, version-1 idempotent import, grundläggande kategoriregler/manuella kategorier och en fristående Utgifter-flik. Fliken är ännu inte en datadriven rapport; ingen verklig anslutning eller OAuth finns. SEB:s egna API:er omfattar korttransaktioner men kräver produktionsbehörighet. Enable Bankings personliga läge är kandidat för en första anslutning; just kortproduktens täckning återstår att prova. Svensk Amex via Open Banking kan inte utlovas efter den dokumenterade avvecklingen 2025. Filimport och en framtida läsare i befintligt Edge-tillägg är alternativa transportvägar.

Nästa kodsteg ska bevisa kortåtkomst, bygga datadriven rapport och filimport. Schemalagd hämtning följer när samtycke, kontoidentitet och idempotens är verifierade. Implementerade räkningsflöden och väntande lokala Kivra-/Nordea-prov behåller sin tidigare status. Denna kodgrund ändrar inte befintlig fakturaimport eller drift.

### Senaste kodleverans: tre tjänster i samma tillägg, 0.9.0/0.6.0

1. **En installation, sparad koppling per tjänst.** Tillägget känner igen exakt tillåten HTTPS-origin för SEB, Nordea och Kivra och väljer rätt sparad koppling. Befintlig SEB-lagring och nyckel behålls; nya källor breddar inte äldre nycklars rättigheter. Kopplingar i panelen visar tjänst och nyckeln kan hämtas/ersättas som tidigare.
2. **Avgränsade läsare med ärlig status.** Kivra- och Nordea-fakturor läses från tydligt märkta tabeller/fält. Nordea-betalningar kräver uttrycklig radstatus; Kommande uppdrag är inte i sig bevis på godkännande. Kivras Hanterad och Obetald får inte bli bankbevis. Okänd struktur lämnar en begriplig läsdiagnostik, inga uppdiktade värden.
3. **En utgift räknas en gång.** Omläsning är idempotent inom respektive källa. En Kivra-faktura kan länkas till en bankbetalning i samma plan och källperson. Entydiga tillräckligt starka observationer kan matchas; möjliga kopior eller motsägelser ska gå att granska utan att en extra kostnad importeras automatiskt.
4. **Verifierad kod och konkret första prov.** Syntetiska läsar-, transport-, nyckel-, matchnings- och migrationsprov körs med båda databasmotorerna där det är relevant. Versionsmärkt ZIP och generiska uppdateringssteg levereras. Användaren/OpenClaw uppdaterar den riktiga installationen; första faktiska Kivra-/Nordea-läsningen är separat från kodverifieringen.

**Status: kodleveransen är verifierad och klar för lokal uppdatering.** Slutlig samlad serversvit gav **640 passerade tester, inga överhoppade**, med SQLite och verklig isolerad PostgreSQL på **79,23 sekunder**. Tilläggets hela svit gav **173 passerade** på **8,22 sekunder**, panelens DOM-prov **29 passerade** på **2,68 sekunder**. Befintlig Starlette/httpx-varning kvarstår. Ett äldre transportsimuleringstest rättades för att modellera Chromes hämtning av flera lagringsnycklar; produktionskoden behövde inte ändras för det felet.

Den faktiska nya JS-läsaren och serializern passerade HTTP och prognos med Kivra-tabell respektive märkta fakturadetaljer, Nordea-faktura och uttrycklig bankbetalning: **fyra integrationsfall** över de båda motorerna, ingående i serversviten. Omläsningar behöll poster och total. Omvänd importordning, identitetsalias, fel källa, fel person/plan, gamla nycklar/utkast, reversionsskydd och atomisk länkning omfattas av backendproven.

Wheel **0.9.0** byggdes offline och installerades separat. Alla **37 paketfiler** var byteidentiska med källan och installationen. Installerad app levererade alla **fem** HTML-refererade JS-/CSS-resurser och provades med en ny syntetisk SQLite, migration 0006, personlig inloggning, källbundna återhämtade nycklar, avvisad fel källa, Kivra-faktura/Nordea-betalning och omläsning utan dubbelkostnad. Temporära driftdata togs bort. Edge-ZIP innehåller nio runtimefiler.

Oberoende granskning rättade avgränsningen vid flera listor/rubrikgrupper, full betalningsidentitet över bankgränser och likvärdig validering i klient/server. Nyckelbyte för Kivra bevarar även null-kontoalias så att dess matchningsomfattning inte ändras. Privat bekräftad Kivra-identitet överlever nyckelgallring. Ingen riktig VM, bank eller hushållsdatabas användes.

**Nästa lokala steg:** uppdatera panelen till 0.9.0, kör `household-finance db-upgrade` till `0006_provider_sources`, och uppdatera befintligt Edge-tillägg till 0.6.0. Behåll SEB-kopplingen; spara nya källbundna nycklar för Nordea/Kivra. Första nya avläsningsprovet gäller en öppnad Kivra-faktura eller fakturalista, därefter Nordea separat. Syntetiska semantiska layouter bevisar inte tjänsternas aktuella inloggade DOM. Saldo, bokförd historik, PDF/OCR för Kivra, bakgrundsläsning, bankinloggning, betalningsauktorisering och mobila tillägg ingår inte. Ingen verklig data används som fixture.

### Avslutad etapp: kopplingar och överblick i 0.8.0/0.5.0

Användaren har uttryckligen utökat kraven med återanvändbara nycklar, flikar och tydligare underlagsstatus. Det fasta leveransmålet är:

1. **En nyckel för båda läsningarna.** En gemensam koppling gäller samma plan, bank och källperson, med ett lokalt kontoalias för betalningar. V3 väljer betalningar; tidigare v1/v2 väljer fakturor i den gemensamma kopplingen. Äldre vybundna nycklar behåller sitt tidigare beteende. Tidigare matchningar, utkast och ekonomiposter ska fungera efter uppdateringen utan ny import av kopior.
2. **Nycklar går att hitta och hämta igen.** Fliken Kopplingar visar namngivna nycklar, antal aktiva, omfattning, skapandetid, senaste användning och giltighet. Nya nycklar kan visas igen av sin inloggade ägare. En äldre hashnyckel kan ersättas atomiskt med en gemensam återhämtningsbar nyckel; den gamla spärras samtidigt. Nyckelmaterial stannar i privata driftfiler och databasen, utanför Git.
3. **Fyra tydliga flikar.** Översikt visar summering och prognos, Räkningar visar posterna, Import samlar inläsning och kvarvarande granskningar och Kopplingar samlar nyckelhantering. Tangentbordsnavigation, formulär och utkastlänkar ska fungera även när finansresultatet är dolt eller tomt.
4. **Ärliga, begripliga underlagsmeddelanden.** Enbart saknad status ska inte påstå matchkonflikt eller att en faktura är hanterad. Ej inlästa vyer och obekräftad fullständighet visas som information, med grupperade antal. Verkliga konflikter och konstaterad ofullständig läsning ska synas. Belopp, preliminär beräkning och kravet på faktisk betalningsevidens behålls.
5. **En verifierad repoöverlämning.** Gemensam migration, SQLite och isolerad PostgreSQL, återhämtning/behörighetsgränser, dubblettskydd, panelnavigation och tilläggskompatibilitet verifieras med syntetiska data. Paket, ZIP och generisk körguide levereras. Användaren/OpenClaw sköter den verkliga uppdateringen.

**Status: kodleveransen är verifierad och klar för lokal uppdatering.** Hela serversviten gav **565 passerade tester, inga överhoppade**, på **58,34 sekunder**, mot SQLite och verklig isolerad PostgreSQL. Tilläggets hela `npm test` gav **149 passerade** på **7,25 sekunder**; panelens DOM-prov gav **25 passerade** på **1,67 sekunder**. Befintlig Starlette/httpx-varning kvarstår.

Det sammanhängande provet med faktisk JS-läsare/serializer genom HTTP kördes med både separata äldre nycklar och en ersatt gemensam nyckel på båda databasmotorerna (**4 fall**, ingår i serversviten). Ersättning, återhämtning, gamla nyckelns spärr, ny fakturaavläsning och kommande betalningar bevarade poster och totalsumma.

Wheel **0.8.0** byggdes offline och installerades separat. Alla **35 paketfiler** var identiska med källan och installationen. Installerad app levererade alla **fem** HTML-refererade JS-/CSS-resurser och provades med ny syntetisk SQLite, migration 0005, personlig inloggning, återvisad gemensam nyckel, statuslös faktura, kopplad kommande betalning och upprepad avläsning utan dubbelkostnad. Temporära driftdata togs bort. Edge-ZIP innehåller de åtta runtimefilerna. Funktionella DOM-prov är inte ett visuellt Edge-prov.

Oberoende granskning rättade tre konkreta gränser: relationsfel får inte döljas av en förenklad statusetikett, gammal ekonomi får inte visas under nästa inloggning och ett försenat planbyte får inte återställa fel ersättningsformulär. Nya regressioner passerar. Nyckelbehörighet, privat masterfil, gammal matchningsomfattning och bevarade utkast har granskats. Ingen verklig databas eller VM användes i kodarbetet.

**Avslutad efter användarens driftprov:** paneluppdateringen fungerar, kommande uppdrag har lästs och omläsning före/efter godkännande ger inga dubbletter. Äldre nycklar kan ersättas en gång under Kopplingar. Den privata filen `extension-sync.key` ska fortsatt omfattas av backup tillsammans med databasen. Separat export av hemligheter till nedladdningsfil behövs inte. Nordea och Kivra har därefter uttryckligen beställts i den aktuella etappen ovan; historik, saldo, bakgrundskörning och flera bankkonton i samma koppling har inte lagts till.

### Föregående kodleverans: kommande utbetalningar i 0.7.0/0.4.0

Det fasta målet är att användaren kan läsa samma kontos kommande utbetalningar och få entydigt matchade fakturor markerade **Inlagd för betalning**, utan att samma utgift räknas två gånger. Denna etapp omfattar:

1. **En avgränsad läsare.** En manuellt öppnad sida på den redan kända SEB-origin identifieras genom synlig rubrik, uttryckligen aktiv Inrikes-flik och kolumnerna Datum, Text/mottagare, Belopp, Saldo och Mer. Ingen intern sökväg gissas. En enda avgränsad lista får läsas; flera kontolistor eller otillräcklig struktur ger ett tydligt fel. Öppna komponenter och slotar omfattas av samma läsgränser som tidigare.
2. **Rätt kontohändelser och proveniens.** Endast tydligt negativa belopp blir kommande utbetalningar. Positiva och nollbelopp blir inte kostnader. Datum, mottagartext och exakt belopp tas från respektive kolumn; saldofält och kontoblockets nummer/innehavare ingår inte i observationen. Betalningsläget stöds av den identifierade kommandevyn och blir aldrig genomförd betalning.
3. **Automatisk men försiktig matchning.** En entydigt matchad betalning kopplas till befintlig faktura. Avgifter och lån utan fakturakoppling räknas som egna utgifter. Tvetydigheter, inklusive samma belopp/datum med olika mottagarnamn mellan vyerna, kräver granskning. En ny avläsning ger inga nya kopior och en försvunnen rad raderar inget.
4. **Kompatibel och privat överföring.** V3-underlaget kräver nyckel för Betalningsuppdrag och ett lokalt källkontoalias. Fakturanyckel avvisas före import. Tidigare v1/v2-fakturor och nycklar fungerar fortsatt; ingen ny databasmigration behövs efter 0004. Samma beteende verifieras i SQLite och isolerad PostgreSQL. Testdata är helt påhittade.
5. **En levererbar uppdatering.** Versionsmärkt tillägg, paket och körguide levereras i det fortsatt privata repot. Syntetiska DOM-, HTTP- och prognosprov skiljs från det lokala bankprovet. Användaren/OpenClaw sköter installationen och provar just den nya vyn.

**Status: kodleveransen är verifierad och klar för det nya lokala bankprovet.** Serversviten gav **500 passerade tester, inga överhoppade**, mot SQLite och verklig isolerad PostgreSQL på 43,03 sekunder. Efter läsarens sista gränskontroll passerade det sammanhängande JS/HTTP/prognosprovet igen på båda motorerna (**2 fall**, 3,64 sekunder). Hela tilläggets `npm test` gav **148 passerade tester** på 7,54 sekunder; panelens DOM-prov gav **13 passerade tester** på 1,29 sekunder, utan överhoppade fall. Befintlig Starlette/httpx-varning kvarstår.

Oberoende granskning rättade en konkret gräns: överflöde vid läsning av en andra listas rubrik måste stoppa hela kommandeläsningen. Tester med textgetters som kastar verifierar att saldo och kontoöverskrifter inte läses. Tester omfattar även samma SPA-sökväg, dolda flikar, öppna komponenter/slotar, flera kontolistor, ogiltiga minusbelopp och att en historiavy inte ger kommandestatus.

Wheel **0.7.0** byggdes offline, installerades separat och alla **32 paketfiler** jämfördes byte för byte mot källa och installation. Det installerade paketet provades med ny syntetisk SQLite, migration, personlig inloggning, v2-faktura, avvisad felnyckel, v3-betalning, upprepad avläsning och status/prognos utan dubbelkostnad. Temporära driftdata togs bort. Edge-ZIP innehåller enbart åtta runtimefiler.

**Kvar i användarens miljö:** installera uppdateringen och prova just den nya kommandevyn. Vanliga tabeller och explicita ARIA-roller stöds även i öppna komponenter; helt omärkta div-rader ger strukturfel. Bankens faktiska DOM, origin och synliga namnformat är inte verifierade av syntetiska prov. Tidigare fakturaimport/HTTPS-prov är avslutade och begärs inte om.

**Senare etapper från den leveransen:** bokförd historik, saldoläsning, inkomster, flera samtidigt synliga kontolistor och Nordea-DOM. Nyckelhanteringen har därefter tagits in i det uttryckligt beställda 0.8.0-steget ovan.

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

### Avslutad del: panelen i paket 0.3.0

Koden och testunderlagen är klara för överlämning när den syntetiska filen kan förhandsgranskas, importeras och visas i panelen, med samma resultat i SQLite och PostgreSQL. Den befintliga panelens krav behålls:

1. Båda kan logga in separat och se samma valda räkningsplan eller hushållskonto och fakturor. En ny lokal plan kräver bara ett alias.
2. Manuell strukturerad import är förhandsgranskad, spårbar och säker att göra om.
3. Nya fakturor, osignerade uppdrag, signerade betalningar och bokförda uttag visas korrekt.
4. Utan saldo visas dagliga och ackumulerade återstående utgifter för 30/60/90 dagar, med märkta uppskattningar. Med användbart saldo visas saldoprognos samt belopp och tid för påfyllning.
5. Saknade autogirobelopp, gamla saldon och ofullständiga importer syns som brister, inte som nollkostnad eller grönt besked.
6. [Acceptansfallen](ACCEPTANCE.md) passerar, och import/gränssnitt skickar inga betalningar till banken.

Kriterierna omfattar från v0.3 även separationen mellan kod och driftdata: verkliga importer får inte skriva till repot, och loggar/fel får inte återge privat innehåll. Det ska verifieras i implementationen före användning med verkliga data.

**Historisk verifiering av paket 0.3.0: repoetappen klar.** Den samlade körningen `python -m pytest --require-postgres -q --tb=short` gav **225 passerade tester, inga överhoppade fall**, med SQLite och en verklig isolerad PostgreSQL. Testerna omfattar bland annat atomisk import, återförsök utan dubbletter, historisk kontoavgränsning, ofullständigt eller filtrerat underlag, bevarade fakturakopplingar, räkningsläge utan saldo, övergång till saldoprognos, personlig inloggning, CSRF, sessionsavslut och neutral felhantering. Loggproven från 0.2.1 ingår fortsatt. En befintlig beroendevarning om Starlettes HTTP-testklient kvarstår; den gav inget testfel.

Wheel-paketet 0.3.0 installerades separat från källträdet; dess 20 paketfiler stämde med källan. CLI-flödet `demo-init --without-balance` följt av vanlig `demo-init` passerade i en ny temporär databas. Det funktionella DOM/HTTP-provet omfattade inloggning, fakturafilter, 90-dagarskurva, förhandsgranskning, återimport utan dubbletter, säker textrendering av påhittad HTML, ny räkningsplan, 13 450 kr i utgifter utan saldo, senare saldoimport med 5 450 kr i påfyllning och utloggning. Detta utvecklingsprov verifierade körbarheten och webblogiken; användarens efterföljande godkända VM-prov redovisas nedan. [ACCEPTANCE.md](ACCEPTANCE.md) skiljer panelens automatiska fall från observation i en verklig bank.

**Rättning i paket 0.2.1, historiskt prov:** det tidigare loggprovet täckte misslyckad skrivning men fångade inte DEBUG-loggning av lyckade SELECT-resultat. Läckan reproducerades med en påhittad markör. Rå engine-/pooldiagnostik filtreras enligt [DATABASE.md](DATABASE.md#databasloggning); samma regression faller på markörläckan mot den gamla koden och passerar efter rättningen. Den samlade körningen gav då **202 godkända tester utan överhoppade fall**, inklusive åtta loggtester för läsning/import, DEBUG/echo, direkta handlers, återskapad pool och poolfel. Det installerade 0.2.1-paketet provades också med migration, demoimport och verklig SELECT under DEBUG. Inga tabeller ändrades.

**Rapporterat prov i målmiljön:** driftansvarig rapporterade först ett lyckat separat demo- och databasprov av 0.2.0 med 194 tester. Användaren har därefter uttryckligen bekräftat att **0.3.0 provkörts i VM:n och ser bra ut**, och senare att **SEB-bilden nu går att läsa efter rättningen**. Dessa avgränsade prov är avslutade och ska inte begäras om igen. Det är återrapporterad driftstatus, inte ett oberoende nät- eller återläsningsprov från utvecklingsmiljön.

Den ursprungliga repoetappen omfattade en syntetisk JSON-fil med fast facit, samma import- och prognoslogik för båda motorerna, en autentiserad enkel webbpanel samt körguide och generiska driftmallar. Webbläsartilläggets nya läsprov har ett eget avgränsat kontrakt nedan. Betalningsinitiering, faktisk VM-installation, verklig TLS-/VPN-åtkomst och verifiering av installationens backup ingår inte i utvecklingsproven. De två senare driftkraven ska vara uppfyllda innan verkliga data används.

Automatiska tester ersätter inte installationens egna driftkontroller. Användarens godkända panelprov, SEB-bildavläsning och Edge-läsprov är genomförda. Även kopplingen till panelen i 0.5.0/0.2.0 har därefter godkänts. Fakturaimporten har också bekräftats i en installation utan demodata. Aktuell etapp gäller nycklar, flikar och underlagsmeddelanden enligt 0.8.0-kontraktet ovan.

### Grundleverans: lokal bildimport i paket 0.4.0

Den ursprungliga kodleveransen är avgränsad till ett fungerande lokalt bildflöde med syntetisk verifiering. Följande leveranskriterier behålls:

1. Inloggad användare kan välja SEB eller Nordea, rätt lokal plan och källperson samt en av fem vyer: faktura, betalning, autogirodragning, bokförd transaktion eller saldo. En PNG/JPEG valideras på servern; högst 8 MiB, 16 miljoner pixlar och 8 192 pixlar på längsta sidan.
2. Lokal Tesseract ger redigerbara förslag med synlig bild. Saknad OCR eller svenska språkdata ger varning och tillåter manuell granskning. Användaren väljer uttryckligen status, observationstid och ny eller befintlig post; högst 50 poster får granskas i ett jobb.
3. Granskningen går genom befintlig validering, preview och atomisk commit på båda databasmotorerna. Exakt bild återger befintligt kvitto; ändrad bild av samma post återanvänder explicit vald identitet. Länkar och äldre observationer följer befintliga regler, och två olika betalningar slås inte ihop automatiskt.
4. Ägare, senaste granskning, databasrevision och origin/CSRF kontrolleras. Ett avbrutet eller gallrat jobb får inte användas för en ny commit, heller inte via JSON-flödets endpoint. Redan sparad bild kan återge kvitto. Bildfiler hålls privata och gallras efter commit/avbryt eller 30 minuter; `image-jobs/` undantas från backup.
5. Två helt påhittade PNG-exempel från samma JSON-fixture följer med paketet och kan hämtas i bildpanelen. Dokumentationen beskriver installation, facit, datagräns och kvarvarande verkliga bankprov. Inga bankdata eller banksessioner används i repoarbetet.

**Historiskt kodprov för 0.4.0:** `python -m pytest --require-postgres -q --tb=short` gav **311 passerade tester, inga överhoppade fall**, på 17,41 sekunder. Det omfattar de tidigare 225 fallen samt 25 bild-/OCR-fall, 51 bildgranskningsfall och 10 bild-HTTP-fall. SQLite och ett nytt isolerat PostgreSQL-kluster användes; inga befintliga databaser berördes. Riktig lokal Tesseract 5.5.0 kördes med engelska språkdata och varning för saknat svenskt språkpaket; Pillow 13.0.0 användes. Testerna skilde generella etikettregler från verkliga banklayouter.

**Historiskt paketprov för 0.4.0:** wheel 0.4.0 byggdes och installerades separat. Alla **25 paketfiler** matchade källträdet byte för byte, både i wheel och installation. Det installerade DOM/HTTP-provet körde appens HTML/JS mot riktig Uvicorn, en ny temporär SQLite-databas och lokal Tesseract. De två syntetiska PNG-exemplen gav 3 000 kr respektive 2 000 kr; efter användargranskade datum och statusar visades totalt **5 000 kr inför 2030-11-24** med visningsdatum 2030-11-21. Provet omfattade rättning efter preview, ny preview och commit, exakt återuppladdning, ändrade bildbytes med explicit befintlig matchning utan dubbelfaktura, bildgallring efter commit/avbryt och rensad bild/OCR-vy vid utloggning. Filvalet anpassades till JSDOM:s FileList-begränsning; övrig formulärvalidering behölls. Detta är ett funktionellt DOM-prov, inte visuell mobilrendering. Testserver och temporär databas avvecklades efter provet.

### Avslutad rättning: SEB-tabellrader i paket 0.4.1

**Lokalt fynd 2026-11-21:** användaren har bekräftat att skärmbild fungerar i SEB:s internetbank i mobilens webbläsare och provat import. Den generella etikettolkningen i 0.4.0 delade inte upp betalningstabellen. Det tidigare hindret i mobilappen är därmed inte blockerande för denna SEB-vy. Bekräftelsen gäller den provade insamlingsvägen; den fastställer varken andra vyers insamling, datumens betydelse eller betalningsstatus. Se [insamling och belägg](MOBILE_IMPORT.md#insamling-verifiera-webbläsarvägen-först).

Rättningen är klar när följande avgränsade kriterier är verifierade:

1. Vald SEB-vy för fakturor eller betalningar ger ett separat granskningsförslag per tolkningsbar tabellrad med mottagare utan etikett, ISO-datum, svenskt belopp och radknapparna Visa/Ändra/Ta bort. Vald posttyp bevaras. Kryssruteartefakter tas bort ur mottagarförslaget; osäkra eller ogiltiga rader kräver manuell granskning. Liknande rader slås inte ihop och gränsen på 50 poster ger varning när fler identifieras.
2. Datum utan fastställd kolumnbetydelse ligger endast i OCR-/granskningsmetadata som `unclassified_date`. Användaren väljer uttryckligen vilket befintligt datumfält som ska fyllas. Rådatumet förs inte tyst över till importkontraktet eller databasen.
3. Status förblir `unknown` oavsett kryssruta eller radknappar. Referenser och bank-ID:n gissas inte. Namn och valuta kräver fortsatt granskning. Generella etiketter och Nordea-flödet behåller sitt tidigare beteende.
4. Regressionsproven använder helt oberoende påhittade texter och exempel. Syntetiska prov täcker flera rader, datum/status, felaktiga rader, radgränsen och bevarat tidigare beteende. Verkliga bilder, OCR-text och observationer hålls i privata runtimeplatser utanför repot.

**Verifiering av 0.4.1:** `python -m pytest --require-postgres -q --tb=short` gav **346 passerade tester, inga överhoppade fall**, på 17,32 sekunder: de tidigare 311 fallen samt 35 helt syntetiska SEB-tabellfall, med SQLite och isolerad PostgreSQL. En befintlig `StarletteDeprecationWarning` kvarstår. Ett funktionellt JSDOM-prov av hela `app.js` och `image-import.js` passerade med två identiska syntetiska fakturarader och två betalningsrader: datumfälten förblev tomma tills användaren valde betydelse; flytt mellan datumfält, skydd för befintliga värden, krav på ny preview och att granskningsmetadata inte följer importinnehållet verifierades. Wheel 0.4.1 byggdes offline och installerades separat; samtliga **25 paketfiler** matchade källan byte för byte i både wheel och installation. Den installerade tolken behöll två identiska syntetiska rader som två förslag med rätt belopp, rådatum, okänd status och utan antagna betalningsdatum. Proven använder inga verkliga bankuppgifter.

**Avgränsat lokalt avläsningsprov:** rättningen har delat upp den provade SEB-listans synliga rader och läst deras belopp och rådatum. Användaren har därefter bekräftat att avläsningen fungerar. Datumets betydelse, betalningsstatus och namn behöver fortsatt granskas vid import. Bekräftelsen verifierar inte andra SEB-vyer eller Nordeas verkliga layout. Ingen faktisk renderad mobilwebbläsare har verifierats i utvecklingsmiljön. PDF-import, skrapning och driftsättning ingick inte i rättningen.

De ursprungliga bankkriterierna ligger kvar: en befintlig ny e-faktura och en redan signerad framtida betalning ska kontrolleras lokalt i **vardera banken**, med belopp, status, datum, identiteter och listtäckning. Ett godkänt syntetiskt kodflöde gör inte de verkliga bankproven genomförda. Se [MOBILE_IMPORT.md](MOBILE_IMPORT.md#minsta-lokala-prov-för-båda-bankerna) och [ACCEPTANCE.md](ACCEPTANCE.md).

### Edge-läsprov i tillägg 0.1.0

Användaren har valt tilläggsspåret eftersom skärmbilder och manuell granskning är för omständliga för vardagsanvändning. Den aktuella leveransen är **det första körbara läsprovet från en öppen SEB-lista**, som underlag för direkt synk. Den ska inte beskrivas som färdig panelsynk.

1. En egen katalog med Manifest V3, popup och läsare kan laddas som ett okomprimerat Edge-tillägg på datorn. Ett användarklick använder endast `activeTab` och `scripting`; exakt tillåten SEB-vy kontrolleras före och under injektion i huvudramens isolerade kontext.
2. Popupen visar avlästa mottagare, belopp, datum, uttrycklig statustext och kontrollsummor per datum/valuta utan OCR. Okända värden och partiell täckning framgår. Identiska rader bevaras; knappar ger ingen betalningsstatus och bank-ID:n gissas inte. Felaktig/okänd struktur får inte bli en lyckad tom lista.
3. Läsaren gör inga bankändringar eller bankanrop och läser inte sessions-/inloggningsdata. Ingen banktext går till logg, filer, urklipp, beständig webbläsarlagring eller server. Rensa/stängning avslutar popupens lokala visning.
4. Oberoende syntetiska DOM- och popup-prov täcker datatolkning, förbjudna ursprung/vyer, begränsad injektion, osäkra värden, dubbletter, säker textrendering och att bankens DOM inte ändras. En kort installations-/provguide finns i [EDGE_EXTENSION.md](EDGE_EXTENSION.md).

**Historiskt kodprov för 0.1.0:** `npm ci --ignore-scripts --offline --no-audit --no-fund` följt av `npm test` i `extensions/edge` gav **54 passerade tester, inga överhoppade fall**, på 1,82 sekunder med Node 24.22.3 och jsdom 31.0.1. Det omfattar 26 läsarfall, 9 fångst-/behörighetsfall och 19 popupfall. Varje lyckad läsarfixture valideras också genom fångstkontraktet. En oberoende sammanhängande JSDOM-körning av verklig läsare, fångstfunktion och popup verifierade även oförändrad bank-DOM, inga cookie-/lagrings-/formulärvärdes-/nätverksanrop, säker textvisning, exakta summor och rensning. Granskningen hittade och verifierade rättningar för överlappande radbehållare samt ogiltigt belopp/datum som annars kunde ogiltigförklara hela avläsningen. Panelens Pythonkod och databas har inte ändrats; de 346 tidigare Pythonfallen är historiskt verifierade och har inte körts om för denna separata tilläggsleverans.

**Lokalt Edge-prov:** användaren har installerat 0.1.0 och visat den öppna popupen på SEB-sidan. Klick på läsknappen gav `LIST_NOT_RECOGNIZED`. Installation och popup ska alltså inte begäras om igen; vid detta 0.1.0-prov var fungerande bankavläsning ännu inte verifierad. Skärmbilden visar rubriken **Betaldatum**, som saknades i den ursprungliga läsaren. Det bevisar ett rubrikfel men inte bankens underliggande DOM-struktur. Det tidigare Chromium-försöket i utvecklingsmiljön stoppades före sidstart av miljöns socketbegränsning och räknas inte som ett genomfört webbläsarprov.

#### Rättning 0.1.1 efter det lokala provet

Den avgränsade rättningen lägger till **Betaldatum** som `bank_payment_date`, läser uttryckliga rubriketiketter även när de ligger i sorteringsknappar och behåller kolumnpositioner när `thead` innehåller vanliga `td`-celler för kryssrutor eller åtgärder. Datafältens knappar och formulärvärden läses fortsatt inte. Ett syntetiskt fall utan igenkännbara radknappar reproducerar att 0.1.0 avvisade tabellen; det går igenom med rättningen. Betalningsstatus är fortfarande okänd och påverkas inte av datumrubriken.

När ingen lista känns igen visas en stängd **Teknisk lässtatus** med enbart räknare för tabeller, rader, celler, kontroller, öppna skuggrötter och iframes i huvuddokumentet samt en flagga för räknegränsen. En separat strukturvandring begränsas till 10 000 element och läser ingen fälttext eller innehåll i skuggrötter/ramar. Endast exakt schema med sex heltal 0–10 000 och en boolesk flagga tillåts genom fångstgränsen. Popupen visar version 0.1.1 och rensar diagnostiken vid ny läsning, lyckat resultat eller Rensa.

**Verifierat kodprov för 0.1.1:** `npm test` gav **71 passerade tester, inga överhoppade fall**, på 1,94 sekunder. De tidigare 54 fallen och 17 nya kontroller täcker rubrikrättningen, blandade huvudceller, sorteringsknappar, strukturgränsen, strikt diagnostik och rensning. Oberoende granskning och ett separat syntetiskt prov verifierade att diagnostik inte läste fälttext, HTML, ramdokument eller skuggrötters innehåll. Ingen bild, bankrad eller privat runtimeuppgift har lagts i repot.

**Återrapporterat 0.1.1-prov:** avläsningen misslyckades fortfarande. Strukturdiagnostiken visade öppna skugg-DOM-rötter och inbäddade ramar, men inga tabeller, rader eller celler i den då genomsökta vanliga DOM-strukturen. Detta belägger en lucka i läsarens sökområde; det fastställer inte var fakturaraderna ligger eller om någon ytterligare begränsning finns.

#### Rättning 0.1.2 för öppna komponenter

Det befintliga läsprovets kontrakt behålls. Rättningen omfattar genomgång av öppna skugg-DOM-rötter i den redan tillåtna huvudramen, tilldelade slotar, gemensam komponentordning och nedärvda synlighetsregler. Samma nod besöks en gång; separata rader med lika värden bevaras. Ingen iframe eller stängd rot öppnas, och ursprungs-, sökvägs- och behörighetsgränserna ändras inte.

Strukturindexet läser ingen fälttext och har gränser för element, noder och djup. Ofullständigt genomgångna delträd får inte bli giltiga avkortade fält. Vid misslyckad läsning visar **Teknisk lässtatus** samma begränsade sex heltalsräknare och gränsflagga, nu för huvuddokumentet inklusive öppna komponenter. Detaljtexten i popupen förklarar den ändrade omfattningen.

**Verifiering av 0.1.2:** `npm test` gav **84 passerade tester, inga överhoppade fall**, på 6,79 sekunder. De 13 nya komponentfallen täcker nästlade öppna rötter, tabell-/rad-/cellägarskap över komponentgränser, slot-ordning, ersatt reservtext, dold komponent-/slot-överordning, identiska separata rader, överlappande radknappar, bevarade ram-/ursprungsgränser, oförändrad DOM och läsgränser utan giltiga avkortade belopp. Ett nästlat radknappsfall visade att den tidigare gränsen på sex föräldraled var för snäv; en fortsatt begränsad gräns på tolv led löser fallet utan att släppa rad- och dubblettkontrollerna. Ett oberoende jämförelseprov gav `LIST_NOT_RECOGNIZED` med 0.1.1 och korrekt rad med 0.1.2 för samma helt påhittade tabell i en öppen rot. Panelens Pythonkod och databas har inte ändrats och deras tidigare tester har inte körts om. Dessa automatiska prov använde ingen verklig bank. Användarens efterföljande lokala prov redovisas separat nedan.

**Återrapporterat lokalt prov 2026-11-21:** användaren meddelar att läsningen nu lyckas med 0.1.2 på den provade SEB-sidan. Det avgränsade läsprovet är därmed avslutat och ska inte begäras om igen utan ett nytt konkret fel. Detta är användarrapporterad funktion, inte en oberoende fält-för-fält-granskning eller bekräftelse av fullständig listtäckning, betalningsstatus, bank-ID:n, andra SEB-vyer eller Nordea. Inga verkliga bankrader, bilder eller sessionsuppgifter har lagts i repot.

Panelöverföring, kontomappning och explicit matchning hör till etappen nedan. Nordea-adapter, automatisk inloggning, banksessioner på servern, automatisk paginering och betalningar ingår inte i den etappen.

### Koppling till panelen: paket 0.5.0 och tillägg 0.2.0

Användaren har begärt koppling från den fungerande läsaren till VM:n. Leveransen är kod, tester, paketerat tillägg och generiskt driftunderlag i repot; användaren sköter den verkliga körningen. Följande avgränsade kriterier gäller:

1. Den redan provade SEB-läsaren behålls. I tillägget sparar användaren en vald HTTPS-origin och en separat uppladdningsnyckel lokalt. Endast den valda HTTPS-värden begärs som valfri värdbehörighet, och faktiska anrop binds även till vald port. Banken lämnar aldrig ut en destinationsadress eller autentiseringsuppgift till detta flöde.
2. Inloggad panelanvändare utfärdar och återkallar en 90-dagars nyckel för vald räkningsplan, SEB, källperson, källkontoalias vid betalningar och uttrycklig vy. Servern behåller bara nyckelhash. Nyckeln får lämna in högst 200 avlästa rader/256 KiB som ett privat granskningsutkast, aldrig läsa paneldata eller spara ekonomiposter.
3. Användaren startar varje överföring. Samma uppladdnings-ID och innehåll ger samma kvitto; ändrat innehåll med samma ID avvisas. Popupen följer inga omdirigeringar, skickar inga cookies och försöker inte automatiskt igen. Bara adress och nyckel får sparas i tilläggets beständiga lokala lagring.
4. Mottagna avläsningar granskas med panelens vanliga inloggning och CSRF-skydd. Varje rad kräver uttryckligt val av ny eller befintlig identitet. Okänd valuta måste väljas, okänd status förblir okänd och täckningen är partiell. Förhandsgranskning och sparning återanvänder befintlig import; ägare, senaste granskning, utgångstid och databasrevision kontrolleras atomiskt i SQLite och PostgreSQL.
5. Oberoende syntetiska prov täcker hela kedjan från verklig läsarkod till uppladdning, granskning och import, båda databasmotorerna, klientens behörighet/återförsök, panelens formulär och rensning vid användar-/planbyte. Versionsmärkt ZIP och körguide innehåller inga verkliga inställningar, bankrader eller nycklar.

Utkast är privata databasrader, med högst 20 väntande per användare och sju dagars granskningsfrist. Observationen rensas efter sparning, borttagning eller utgång; begränsad återförsöksmetadata behålls till nyckelns utgång plus sju dagar. Återkallad nyckel kan inte lämna in mer, men ägarens redan mottagna underlag kan granskas. [Importkontraktet](IMPORT_CONTRACT.md#6-direktöverföring-från-edge-till-panelen) preciserar API, gränser och skillnaden mellan ett återförsök och en ny avläsning.

**Verifierat kodprov för 0.5.0/0.2.0:** hela serversviten gav **420 passerade tester, inga överhoppade fall**, med `python -m pytest --require-postgres -q --tb=short` på 30,22 sekunder. Därefter lades ett separat test för uppgradering från faktisk `0002` till `0003` till: **två passerade fall**, ett per databas, som bevarade plan, importerad ekonomipost, kvitto och revision och därefter kunde ta emot nytt tilläggsutkast. Totalt är 422 serverfall verifierade i dessa två körningar; hela sviten kördes inte om efter testtillägget. En befintlig Starlette-varning om testklientens httpx-övergång kvarstår.

Tilläggets `npm test` gav **108 passerade tester**, och panelens `node --test tests/browser/extension-sync.test.mjs` gav **9 passerade tester**, utan överhoppade fall. Serversviten inkluderar verklig JS-läsare på en oberoende påhittad DOM, verklig klientserialisering/kvittovalidering och granskad HTTP-import mot båda motorerna. Separata fall täcker 200 rader, samtidiga återförsök/sparning/avbrott, tvingad transaktionsrollback, avgränsade nycklar, loggskydd samt sena svar efter utloggning eller planbyte. Läsarfilen är byte-identisk med den godkända 0.1.2-versionen.

Wheel **0.5.0** byggdes offline och installerades i en separat Pythonmiljö. Alla **30 paketfiler** matchade källan byte för byte i både wheel och installation. Ett prov med det installerade paketet verifierade migration i en ny syntetisk SQLite-databas, appstart, leverans av den nya JavaScript-filen, personlig inloggning, nyckelutfärdande och tom granskningskö. Ingen verklig bank, VM, TLS-konfiguration eller befintlig databas ingick. Faktisk Edge-rendering/behörighetsprompt och VM-anslutning är inte verifierade av JSDOM-/HTTP-proven.

Kodetappens leveranskriterier är uppfyllda. Användaren har därefter återrapporterat att överföringen till VM:n fungerar. Det lokala transportprovet i 0.5.0/0.2.0 är därmed avslutat, liksom SEB-läsprovet 0.1.2.

Automatisk matchning har därefter uttryckligen beställts och ingår i etappen nedan. Nordea-DOM-läsare, ytterligare bankvyer, saldo/autogiro i tillägget, nya bank-ID-belägg och bakgrundssynk ingår fortfarande inte.

### Automatisk import: paket 0.6.0 och tillägg 0.3.0

Användaren har provat kopplingen och begärt att nya poster importeras automatiskt och tidigare avlästa poster känns igen. Följande leveranskriterier gäller:

1. **Normalfallet kräver ingen radgranskning.** Efter Skicka till panelen importeras nya kompletta rader, tidigare kända rader känns igen och bara tvetydiga rader blir ett granskningsutkast. Kvittot visar nya, uppdaterade, redan kända och återstående granskningsrader. Befintliga nycklar och SEK-planens valuta återanvänds.
2. **Igenkänningen är lokal och avgränsad.** Bank, källperson, källkonto, plan och posttyp skiljs åt. Referens och en normaliserad kombination av mottagare, belopp, valuta och datum används. Identiska syskonrader behåller sin multiplicitet; radordning och nytt uppladdnings-ID skapar inga extra kopior. Äldre observationer får inte ersätta nyare uppgifter.
3. **Status kräver belägg.** Läsaren kan föra över uttrycklig referens och status från märkta kolumner. Originaletiketten sparas; knappar, passerat datum, behandlad-lista eller försvunnen rad bevisar ingen betalning. En fakturaetikett skapar inget påhittat betalningsuppdrag. Verkligt avlästa uppdrag får länkas till en entydigt matchad faktura.
4. **Samma datagräns och transaktionsskydd gäller.** Matchningar och ekonomiposter hör till vald privat SQLite/PostgreSQL. Överföringen ger begränsad automatisk skrivrätt inom nyckelns plan och omfattning, men ingen läsrätt eller rätt till bankbetalning. Tvetydiga rader granskas med personlig inloggning och CSRF; återförsök, samtidighet och migrering provas med påhittade data.
5. **Leveransen går att uppdatera.** Versionsmärkt ZIP, apppaket, dokumentation och tester publiceras i det fortsatt privata repot med offentlig commitidentitet. Användaren sköter VM-uppdatering och det nya automatiska importprovet.

**Status: repoetappens kriterier uppfyllda.** Den samlade serversviten gav **468 passerade tester, inga överhoppade**, mot SQLite och en verklig isolerad PostgreSQL, med `python -m pytest --require-postgres -q --tb=short` på 40,08 sekunder. Granskningen därefter snävade in ett prognosundantag till en faktiskt okänd fakturastatus: ett äldre länkat uppdrag får inte dölja explicit misslyckad, makulerad eller osignerad status. Efter den sista rättningen passerade **55 berörda prognos-/integrationsfall** på 1,66 sekunder; hela 468-sviten kördes inte om efter den ändringen. En befintlig Starlette/httpx-varning påverkar inte resultaten.

Tilläggets hela `npm test` gav **123 passerade tester** på 8,85 sekunder; panelens `node --test tests/browser/*.test.mjs` gav **13 passerade tester** på 1,82 sekunder, utan överhoppade fall. Proven täcker faktiskt v2-läsar-/transportformat genom HTTP-import på båda databaserna, ny avläsning utan dubbla poster, separata lika fakturor, återkommande OCR, förnyade nycklar, äldre/statuslösa observationer, tvetydiga länkar, avbrutna utkast och textvisning. Migration från verkligt tidigare `0003` med befintlig nyckel till `0004`, parallella nya uppladdnings-ID:n och transaktionsrollback är provade. Oberoende granskning rättade bland annat konkurrerande referenser mot en äldre post utan referens och skillnaden mellan inkommande och utgående betalningar.

Wheel **0.6.0** byggdes offline och installerades separat. Paketets filer jämfördes byte för byte med källträdet och installationen. Installerad app provades med ny syntetisk SQLite, migration, personlig inloggning, nyckel, automatisk import och ny avläsning utan dubblett. Inga verkliga bankdata eller befintliga driftdata användes. Runtime-ZIP för Edge innehåller enbart de åtta tilläggsfilerna.

Den accepterade överföringen behöver inget nytt grundprov. **Återrapporterat 2026-11-22:** användaren har en färsk installation utan demodata och har lyckats importera fakturor. Denna avgränsade användning är godkänd. Ingen VM-ändring utfördes genom repoarbetet. I 0.6.0/0.3.0 ingick ännu ingen läsare för separata kommande-/historikvyer; den nya kommandeläsaren har därför ett eget kontrakt ovan.

Den praktiska gränsen utan bank-ID kvarstår: två olika fakturor med helt identiska synliga fält som aldrig syns samtidigt kan inte säkert skiljas åt. Detta är lokal igenkänning av det avlästa underlaget, inte ett påstående om unik bankidentitet. En ny eller ändrad datum-/beloppskombination som kan avse en befintlig faktura går till granskning. Kommande- och historikvyer måste få egna observerade strukturregler innan automatisk betalningsavstämning kan beskrivas som komplett.

## 3. Första versionens omfattning

- En vald lokal räkningsplan eller ett räkningskonto i SEK, två användare och en gemensam mobilanpassad vy. Planen kräver bara ett alias och kan börja utan saldo. Olika faktiska konton hålls i separata planer, även inom samma bank. Importmålet väljs uttryckligen; fakturor antas inte tillhöra det enbart för att de syns i samma internetbank.
- Fakturor, bankens kommande betalningar, specifika autogirodragningar och manuellt registrerade återkommande kostnader/insättningar.
- Bolåneränta, amortering, stående överföringar och bankavgifter ska kunna representeras som kontohändelser även när de saknar e-faktura. Det är nödvändigt för kontots prognos, inte en ny separat lånemodul.
- Manuell JSON-import och bildimport med lokal OCR och redigerbar granskning är implementerade. Bildflödet har bankval för SEB och Nordea, generella etikettregler, SEB-tabellförslag för fakturor/betalningar och explicit lokal identitetsmatchning enligt [MOBILE_IMPORT.md](MOBILE_IMPORT.md). Det avgränsade SEB-provet ersätter inte kontroll av datum, status eller andra bankvyer. Faktura-PDF kan vara underlag för manuell registrering; generell PDF-tolkning ingår inte i denna leverans.
- Lokala varningar och indikator för senaste observation per källa. Direkt överföring från SEB-läsaren importerar entydiga rader automatiskt och lämnar tvetydiga rader till granskning; bankens konto eller betalningar ändras inte av panelen.

Utanför första versionen: betalningsinitiering, automatisk bankinloggning, serverlagrad banksession, molnbaserad tolkning av bankdata, avancerad budgetanalys, automatisk växling av valuta och sammanslagning av flera kontons saldon. HA/Telegram-notiser, PDF-arkiv och Open Banking-koppling finns kvar som senare möjligheter.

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
| `Account` | Lokal räkningsplan med alias, valuta och hushållstillhörighet; bank/källkonto behöver inte vara konfigurerat från början |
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

## 5. Räkningsläge och saldoprognos

### 5.0 Räkningsläge när saldo saknas

När planen saknar ett användbart saldo visar panelen **återstående utgifter per dag och ackumulerat** för 30/60/90 dagar. Inkomster kvittas inte mot utgiftssumman. Säkert bokförda betalningar och deras matchade fakturor räknas inte igen; ett känt obetalt restbelopp finns kvar. Uppskattningar märks, och okänt belopp eller datum ligger kvar som kontrollbehov. Summan kan därför vara preliminär eller sakna delar.

Saknat saldo blir aldrig noll. Panelen visar då inget beräknat saldo, riskdatum för saldobrist eller påfyllningsbelopp. När ett användbart saldo senare importeras till samma plan växlar översikten till saldoprognosen nedan, utan att fakturor eller kopplingar behöver skapas igen. Demot provar båda lägena med samma syntetiska underlag; se [DEMO.md](DEMO.md).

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

En plan får inte blanda olika faktiska konton inom samma bank. En batch med flera källkonton avvisas. Har samma `source` redan observerats med ett annat angivet `source_account_alias` i planens historik stoppas importen med `SOURCE_ACCOUNT_SCOPE_CONFLICT`, även med bekräftad kontomappning. Bildimporten använder stabila källnamn `seb` och `nordea` oberoende av bild- eller DOM-transport.

Två betalningar som liknar samma faktura måste visas som en konflikt och möjlig dubbelbetalning. De får inte tyst slås samman. Otydliga matchningar gör prognosen preliminär tills användaren har valt korrekt koppling.

Detaljer och exempel finns i [IMPORT_CONTRACT.md](IMPORT_CONTRACT.md).

## 7. Användargränssnitt

Överst väljs räkningsplan eller konto; **Ny räkningsplan** kräver bara ett alias. Utan saldo visas periodens återstående utgifter och en tabell med dagens utgifter, uppskattad del och ackumulerad summa. Med saldo visas exakt saldorubrik/tid, lägsta planeringssaldo och första riskdatum. Fakturor som behöver åtgärd och ofullständigt underlag framgår i båda lägena.

En saldokurva visar buffert och skillnad mellan registrerade, förväntade och försiktiga scenarier. Ett datum visar sina in-/utbetalningar och antaganden. Beloppet som behöver fyllas på länkar till beräkningen.

Fakturatabellen visar avsändare, belopp, förfallodag, förväntad kontodag, faktura-/betalningsstatus, källa och observationstid. Filter: Åtgärd krävs, Planerade, Autogiron, Behöver kontrolleras och Alla. Datumfilter finns. Länk till bankens vanliga startsida får erbjudas; sessionbundna fakturalänkar återanvänds inte.

Inställningar omfattar valt konto, buffert, återkommande poster och högsta accepterad dataålder. Lokala varningar för förfallna fakturor, för lite pengar, importerfel och inaktuella uppgifter ingår. Framtida externa notiser är valfria och innehåller endast neutral information som standard.

## 8. Teknisk grund

- Liten självhostad tjänst i VM, med Ubuntu Server 24.04 LTS som generisk driftprofil. Python 3.12, SQLAlchemy och Alembic används för lagringen. FastAPI/Uvicorn och en enkel frontend används för testpanelen. Se [miljöplanen](DEPLOYMENT.md).
- Installatören väljer lokal SQLite eller separat PostgreSQL genom privat konfiguration. Samma datamodell, migrationskedja och affärslogik ska fungera med båda. Pengar lagras som heltal i ören; tidsstämplar normaliseras till UTC och återges med tidszon. Ingen automatisk reservdatabas skapas vid anslutningsfel. Se [databasbeslutet](DATABASE.md).
- Personliga panelkonton i en privat lokal användarfil med scrypt-hashade lösenord. Servern kontrollerar session och behörighet; importens källalias ger ingen behörighet. Sessionerna ligger i minne och denna version körs med en worker. TLS och privat LAN/VPN-åtkomst ordnas i driften. SSO är en senare möjlighet.
- Läs-API: `/api/accounts` och `/api/overview` med vald plan, visningsdatum och prognoslängd. En lokal plan skapas med alias via autentiserad `POST /api/accounts`. Översikten innehåller fakturor, händelser och antingen `payment_schedule` i `payments_only`-läge eller saldoprognos. Lokal import: `/api/import/preview` och `/api/import/commit` med validering, granskningskvittens och idempotens. Det är skrivning till panelens databas, aldrig till banken. Webbsvar skickar öresfält med namn som slutar på `_minor` som heltalssträngar för att bevara precision i JavaScript; importfilens öresfält är JSON-heltal och okända belopp är `null`.
- Implementerade transporter är en granskad JSON-fil och bildväljare med lokal Tesseract/Pillow och redigerbar granskning före samma validering/preview/commit. Bildjobben ligger privat under datakatalogens `image-jobs/`; beständiga poster och kvitton använder befintligt schema i SQLite eller PostgreSQL. Bankvalen är SEB och Nordea. SEB:s tabellförslag kompletterar de generella etikettreglerna; syntetiska prov och en avgränsad lokal avläsning ersätter inte övriga verkliga bankprov. Edge 0.2.0 använder den redan provade läsaren och kan lämna avläsningar till panel 0.5.0 för explicit granskning. Separata nycklar och utkast lagras med migration 0003; själva importen återanvänder samma transaktioner och prognosunderlag. Se [importarkitekturen](IMPORT_CONTRACT.md) och [bildflödet](MOBILE_IMPORT.md).
- Bankens autentisering stannar i användarens webbläsare. Inga bankcookies, tokens eller BankID-data lagras. Kontomappning och ekonomidata ligger i den valda privata databasen. Konfiguration, importer och loggar placeras i privata absoluta sökvägar utanför kodträdet, enligt [PRIVACY.md](PRIVACY.md). Maskering gör inte verkliga underlag lämpliga för Git.
- Krypterad backup, dokumenterad återläsning och minimala rättigheter före användning med verkliga data. Separat PostgreSQL får egen begränsad applikationsroll och privat anslutning med verifierad TLS; databasens backup omfattas inte automatiskt av app-VM:ens backup. Importhistorik ska kunna återställas. Backup/schemafel ska märkas; en gammal panel får inte låtsas vara uppdaterad.

## 9. Etapper och nästa beslut

| Etapp | Leverans | Faktisk status |
|---|---|---|
| 0: observation | Fältlista, saldotolkning, statusar och listtäckning för SEB och Nordea | Skärmbild från SEB:s internetbank i mobilens webbläsare bekräftad; avgränsat avläsningsprov gjort. Datumsemantik, status, övriga vyer och Nordea återstår |
| 1a: databasgrund | Gemensamma modeller, migrationer och privat konfiguration för SQLite/PostgreSQL | Klar: 62 tester passerade; se [DATABASE.md](DATABASE.md) |
| 1b: panel | Syntetisk fil, granskad import, status, räkningsläge utan saldo, 30/60/90-dagarsprognos och personlig inloggning | Klar: 225 tester och installerat 0.3.0-paket provat. Användaren har bekräftat godkänt VM-prov av 0.3.0 |
| 2: bankimport | SEB och Nordea: bildväljare, lokal OCR och redigerbar granskning före befintlig import | Generiskt flöde verifierat i 0.4.0; SEB-tabellrader och datumhjälp verifierade i 0.4.1. Användaren har bekräftat att SEB-avläsningen nu fungerar |
| 2b: tillägg | Första lokala SEB-läsprov i Edge | Godkänt av användaren med 0.1.2; den vägen har fortsatt bakåtkompatibelt stöd |
| 2c: panelkoppling | Lokal HTTPS-parning, avgränsad nyckel, beständiga utkast och explicit granskad import | Godkänd av användaren i panel 0.5.0/Edge 0.2.0 |
| 2d: automatisk import | Igenkänning, beständiga matchningar och granskning bara av avvikelser | Kodprov i 0.6.0/0.3.0 klara; användaren har bekräftat fakturaimport i färsk installation |
| 2e: kommande utbetalningar | Kommandevy, separat betalningsnyckel, fakturalänk samt fristående avgifter/lån | Kodlevererad; faktisk läsning och omläsning efter godkännanden bekräftad av användaren |
| 2f: kopplingar och överblick | Gemensam återhämtningsbar nyckel, flikar och tydligare underlag | Kodlevererad; paneluppdateringen bekräftad av användaren |
| 2g: flera tjänster | Kivra och Nordea i samma Edge-tillägg, källbundna sparade kopplingar och faktura-/betalningslänkning | Kodverifierad 0.9.0/0.6.0; första faktiska Kivra-/Nordea-läsningen återstår |
| 3a: transaktionsåtkomst | Verifiera privat API-anslutning till rätt SEB-kortprodukt; fastställ alternativ för Amex | Beställt pipelineområde; dokumenterad analys, ingen verklig anslutning skapad |
| 3b: faktiska utgifter | Separata finansiella konton, köp/returer/avgifter, idempotent import och lokala kategoriregler | Planerad enligt [SPENDING_IMPORT.md](SPENDING_IMPORT.md); inte implementerad |
| 3c: automatisk hämtning | Schemalagd läsning, samtyckesförnyelse och tydlig aktualitet för verifierat stödda konton | Planerad efter 3a/3b; Amex fil-/Edge-adapter provas separat |
| 4: utvidgning | HA/Telegram, PDF-arkiv och förfinade prognoser | Senare backlog |

Efter stabilisering av bankintegrationer och transaktionsimport följer fyra planerade faser för analys, besparingar, beredskap och lokal AI. Se [teknisk utvecklingsplan](EKONOMIKONTROLL.md) och [samlat planärende](https://github.com/pinussen/sundby-household-finance/issues/12).

Inkomna privata e-fakturor via publikt API är inte verifierade för SEB/Nordea. Det är en öppen integrationsfråga, inte ett påstående att banker aldrig kan ändra tjänsterna. Panelens importgräns hålls därför oberoende av dagens insamlingsmetod.

Panelen, SEB-bildavläsningen, Edge-läsningen, panelkopplingen, automatisk fakturaimport och kommande uppdrag är återrapporterade som lyckade av användaren enligt avsnitt 2. Dessa godkända prov behöver inte göras om. Nästa lokala prov av den senaste kodleveransen gäller Kivra och Nordea i 0.9.0/0.6.0. Utgiftsimporten ovan är ett separat planerat område och ändrar inte denna verifieringsstatus.

Återstående bankprov gäller nytillkomna vyer och källor: faktisk Kivra-/Nordea-läsning enligt den senaste kodleveransen, och senare korttransaktionsåtkomst enligt utgiftsplanen. Redan bekräftade SEB-prov ska inte göras om. Dokumentera bara fältnamn, allmän struktur och generell provstatus; incheckade exempel ska vara helt oberoende syntetiska. Verkliga observationer, bilder och OCR-text stannar lokalt utanför Git. En ny API-anslutning kräver eget uttryckligt samtycke i den lokala installationen.

## Ändrat i v0.15

- Faktiska utgifter och kreditkortstransaktioner tillagda som beställt pipelineområde, med källbelagd anslutningsanalys i [SPENDING_IMPORT.md](SPENDING_IMPORT.md).
- Separat konsumtionsanalys och kontokassaflöde; kortfakturans betalning ska inte räknas som ett nytt köp.
- Avgränsad ordning: verifierad åtkomst, gemensam transaktionsgrund och därefter schemalagd hämtning. SEB-korttäckning hos vald förmedlare är fortfarande en öppen verifieringspunkt; Amex Open Banking-stöd utlovas inte.
- Etapptabellen rättad så att redan bekräftade SEB-prov inte återkommer som öppna krav. App, tillägg och databas är oförändrade.

## Ändrat i v0.13

- Gemensamma namngivna nycklar, återvisning för ägaren och atomisk ersättning i panel 0.8.0/Edge 0.5.0.
- Migration `0005_managed_sync_keys` bevarar gamla nycklar, matchningar och utkast; privat installationshemlighet ska ingå i backup.
- Fyra flikar med tangentbordsnavigation och automatisk öppning av importgranskning.
- Grupperade svenska meddelanden skiljer saknad status och obekräftad täckning från riktiga konflikter och kända läsbrister.
- Inga nya bankläsare eller ändringar i den verkliga VM:n ingår.

## Ändrat i v0.12

- Kommande inrikes utbetalningar i panel 0.7.0/Edge 0.4.0, med ett strikt v3-underlag och betalningsnyckel.
- Status **Inlagd för betalning**, automatisk fakturalänk och separata avgifts-/låneutgifter utan påhittade fakturor.
- Samma belopp/datum med olika namn ger granskning; saldo och inkomster importeras inte av denna läsare.
- Fakturaimporten är bekräftad. Den nya kommandevyn behöver lokalt bankprov; syntetiska tester och separat paketprov är klara.
- Ingen ny migration, kontoprofilhantering, historik- eller saldoläsare ingår.

## Ändrat i v0.11

- Automatisk import och lokal igenkänning i panel 0.6.0, med granskning endast av avvikelser.
- Nycklar från 0.5.0 och den lokala planens valuta kan återanvändas. Privata matchningar och nya databasfält kräver migration.
- Edge 0.3.0 överför uttryckliga referens- och statusceller i v2-format; v1-observationer accepteras fortfarande.
- Skiljer avläst fakturaetikett från länkat uppdrag och faktisk bokföring. Kommande-/historikvyer räknas inte som implementerade bara för att bankens dokumentation beskriver dem.
- Det återrapporterat fungerande VM-transportprovet 0.5.0/0.2.0 är avslutat.

## Ändrat i v0.10

- Kopplat Edge-tillägget till panelens privata HTTPS-adress med lokal inställning och separat återkallelig uppladdningsnyckel.
- Lagt till beständiga granskningsutkast i både SQLite och PostgreSQL med exakt återförsök, begränsningar och gallring.
- Återanvänt explicit identitetsval, preview och atomisk import; behållit okända uppgifter och partiell täckning.
- Verifierat 420 serverfall plus två uppgraderingsfall, 108 tilläggsfall, nio panelformulärfall och separat installerat paket.
- Levererat migrations-/kopplingsguide; faktisk VM-uppdatering och HTTPS-prov sköts av användaren.

## Ändrat i v0.9

- Dokumenterat användarens återrapporterade lyckade SEB-läsprov med Edge 0.1.2 och avslutat detta avgränsade prov. Direkt panelsynk är nästa utvecklingssteg.
- Byggt första användarstartade SEB-läsprovet som ett separat Edge-tillägg 0.1.0; panelpaketet är fortsatt 0.4.1.
- Lagt till lokala rad-/summavyer, avgränsad DOM-läsning och syntetiska tilläggstester. Direkt panelsynk och Nordea-läsare redovisas som kvarvarande arbete.
- Rättat projektstatus efter användarens bekräftelse att SEB-bildavläsningen fungerar; det provet ska inte begäras om igen.

## Ändrat i v0.8

- Implementerat bildimport med PNG/JPEG, lokal Tesseract och redigerbar granskning för valda källor SEB/Nordea, med fem posttyper och manuell reservväg.
- Krävt uttryckligt ny/befintlig-val, observationstid och bekräftelser; lagt till lokal identitetsmatchning, exakt bildkvitto och skydd för jobbets senaste granskning.
- Begränsat och privatlagrat bildjobb med gallring; bevarat strukturerad historik i befintligt databasschema.
- Lagt till två helt syntetiska PNG-exempel från samma JSON-fixture och dokumenterat kvarvarande verkliga bankprov.
- Historiskt verifierat 311 tester utan överhoppade fall i paket 0.4.0; bekräftat att användarens VM-prov av 0.3.0 redan är avslutat.
- Avgränsat rättningen i paket 0.4.1 till SEB-tabellförslag med okänd datumsemantik/status och oförändrat importkontrakt; skärmbildsvägen är bekräftad för den provade SEB-vyn. Verifierat rättningen med 346 tester, datumhjälpens DOM-prov och separat installerat paket enligt avsnitt 2.

## Ändrat i v0.7

- Implementerat en lokal räkningsplan med enbart alias, dagliga och ackumulerade utgifter utan saldo samt automatisk övergång till saldoprognos vid saldoimport.
- Behållit inkomster separat från utgiftssumman, undvikit dubbelräkning av bokförda betalningar och gjort okända/uppskattade delar synliga.
- Stoppat historiska källkontokonflikter och krävt separata planer för olika faktiska konton inom samma bank.
- Lagt till `demo-init --without-balance` från samma syntetiska fil; paket 0.3.0 har 225 godkända tester.
- Prioriterat mobil bildimport med lokal OCR och granskning för både SEB och Nordea i nästa etapp; i v0.7 var den delen dokumenterad men ännu inte implementerad.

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
