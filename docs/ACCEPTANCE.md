# Acceptansfall för första panelen

2026-11-22. **Acceptansspecifikation för design v0.14, panel 0.9.0 och Edge 0.6.0.** Alla belopp och identiteter nedan är syntetiska. Användaren har nu även bekräftat SEB:s kommande uppdrag, omläsning utan dubbletter och ny avläsning efter ytterligare godkännanden. Den SEB-kedjan och paneluppdateringen är avslutade prov. Nästa lokala prov gäller Kivra och Nordea; faktisk kodprovstatus redovisas i [DESIGN.md](DESIGN.md#2-leveranskontrakt-och-projektstatus). Inga verkliga ekonomidata används i utvecklingsproven.

## 1. En känd faktura som inte godkänts

Startsaldo 10 000 kr. En ny faktura på 3 000 kr har känt framtida täckningsdatum och saknar signerad betalning. Inga andra händelser.

Förväntat: **Åtgärd krävs**, planeringssaldo 7 000 kr efter kostnaden. Vyn över endast registrerade bankuppdrag kan visa 10 000 kr men får inte vara standardprognosen eller påstå att kostnaden saknas.

## 2. En faktura genom hela betalningsflödet

Samma faktura läggs i uppdragslistan utan signering: status **Förberedd – ej signerad** och fortfarande åtgärd. Senare importeras en säker match till signerat uppdrag på 3 000 kr: status **Signerad – väntar**.

Förväntat: planeringssaldo fortfarande 7 000 kr, aldrig 4 000 kr. När ett nytt bokfört saldo 7 000 kr och en säkert matchad bokförd transaktion importeras är framtida kvarvarande utbetalning 0 kr. Ny prognos börjar på 7 000 kr, inte 4 000 kr. Om utförandet är nyare än saldoobservationen ska behov av avstämning visas.

Variant med delbetalning: ett säkert kopplat uppdrag på 2 500 kr mot fakturan på 3 000 kr lämnar 500 kr i kvarvarande behov. Totalt kassabehov är fortfarande 3 000 kr. Efter bokförd delbetalning och nytt saldo 7 500 kr är prognosen efter restbetalningen 7 000 kr. Är kopplingen osäker visas granskningsbehov, aldrig att hela fakturan är betald.

## 3. Behandlad, försvunnen eller misslyckad post

En faktura flyttas till behandlade eller saknas i nästa lista. Ingen matchad bokförd transaktion finns. Alternativt uppges dess planerade betalning ha avvisats.

Förväntat: aldrig automatiskt **Genomförd**. Kostnaden kvarstår som behov/kontrollärende. En partiell eller misslyckad import raderar inga poster. Passerad förfallodag gör kostnaden akut, inte osynlig.

## 4. Autogiromedgivande och exakt avisering

Ett medgivande för Exempel El finns men inga dragningar. En manuell månadsregel uppskattar november till 800 kr. Senare kommer en exakt novemberavisering på 950 kr som säkert kopplas till samma kostnad.

Förväntat: medgivandet skapar ingen egen kontoeffekt. När aviseringen kommit ersätts 800 av 950 kr för november; summan blir 950, inte 1 750. Andra månaders uppskattningar påverkas inte. Utan uppskattning eller avisering visas okänt belopp, inte 0 kr.

## 5. Reservationer och saldotyp

Bokfört saldo 10 000 kr, disponibelt saldo 9 000 kr, en identifierad reservation på 1 000 kr och ytterligare framtida räkning 2 000 kr. Fixture fastslår att ingen kredit eller annan skillnad finns och att reservationen avser en annan kostnad.

Förväntat: framtida saldo efter reservationens genomförande och räkningen är 7 000 kr. Reservationen dras en gång. Om definitionen av saldona saknas går uppgiften till avstämning; appen får inte anta samma matematik från ett godtyckligt fält märkt saldo.

## 6. Påfyllning före uttag, inte bara före dagens slut

Startsaldo 8 000 kr. Buffert 2 000 kr. Utbetalning 7 000 kr behöver täckning den 24 november på kvällen. Förväntad insättning 5 000 kr kommer den 25 november.

Förväntat: lägsta saldo är 1 000 kr. Föreslagen påfyllning är minst 1 000 kr framme före täckningsgränsen den 24:e. Insättningen nästa dag får inte släcka den varningen. Om in- och utbetalning i stället har samma datum men okänd ordning ska det försiktiga scenariot fortfarande kunna visa lägsta nivå 1 000 kr före insättningen.

## 7. Upprepade, äldre och parallella importer

Importera samma fil två gånger. Importera därefter samma batch-ID med ändrat innehåll. Importera sedan en äldre fakturastatus efter en nyare observation. Låt två användare granska olika importer mot samma databasrevision.

Förväntat: samma fil ger samma kvitto utan extra poster. Ändrat innehåll med återanvänt ID avvisas. Äldre status ersätter inte nyare. Den andra parallella importen kräver ny granskning om första importen påverkat underlaget. En ny batch som ändrar en säkert identifierad faktura från 3 000 till 3 200 kr ska däremot uppdatera samma faktura med historik: från startsaldo 10 000 blir prognosen 6 800 kr, inte 3 800 kr.

## 8. Tvetydig matchning och möjlig dubbelbetalning

Två olika fakturor har samma mottagare, belopp och datum men saknar tillräckliga ID:n. Separat finns två olika bankuppdrag som kan avse samma faktura.

Förväntat: inga automatiska sammanslagningar på enbart belopp/mottagare. Visa granskning och preliminär prognos. När två verkliga uppdrag kan dra pengar varnas för möjlig dubbelbetalning; ett av dem får inte försvinna ur underlaget bara för att fakturan är densamma. Med startsaldo 10 000 kr och två separata aktiva uppdrag om 3 000 kr ska risken för saldo 4 000 kr framgå.

## 9. Ofullständigt underlag och gammal synk

Saldo uppdateras idag; fakturor senast för tre dagar sedan; autogirosidan visar bara medgivanden. Inställningen för fakturaålder är 48 timmar. En stor bolånedebitering saknas tills den läggs in manuellt.

Förväntat: separata observationstider, varning om gamla fakturor och saknade autogirobelopp. Ingen generell märkning att allt är uppdaterat. Bolånet kan läggas in som en märkt manuell kostnad; efter säker match till senare bankpost räknas det en gång. Saknade kostnader ger aldrig ett ovillkorligt besked att pengarna räcker.

## 10. Format, integritet och delning

Referens `00012345`, belopp `3 000,50` från syntetisk svensk vy, okänt datum och en avsändartext som innehåller HTML-liknande tecken importeras. Båda panelanvändarna öppnar samma hushåll; en oinloggad klient försöker läsa eller importera.

Förväntat: referensen behåller nollor, giltigt belopp normaliseras till 300050 öre utan flyttalsfel, okänt datum markeras, text körs aldrig som HTML. Båda behöriga ser samma sparade data. Obehörig åtkomst nekas. Exporten innehåller inga bankcookies, tokens, BankID-uppgifter eller sessionslänkar; inga verkliga fakturor/testexporter ligger i Git.

## 11. Räkningsplan utan saldo

Skapa en lokal plan med bara ett alias och importera den syntetiska demofilen utan `balances`. Välj visningsdatum 2030-11-21.

Förväntat: dagens utgifter och ackumulerade utgifter visas, med **13 450 kr inför 24 november** och totalsummorna **13 450 / 14 250 / 15 050 kr** för 30/60/90 dagar. Inkomsten på 5 000 kr kvittas inte, och den säkert bokförda tidningsbetalningen på 500 kr räknas inte igen. Okända belopp, ofullständigt underlag och uppskattningar förblir synliga. Saknat saldo blir aldrig noll, påhittat negativt saldo eller ett exakt påfyllningsbehov.

Importera därefter demots saldo till samma plan. Översikten ska automatiskt visa saldoprognosen och påfyllningen på 5 450 kr enligt [demofacit](DEMO.md), utan dubbla poster. CLI-varianten `demo-init --without-balance` ska kunna upprepas, men neka försök att ta bort ett redan importerat saldo med `DEMO_WITHOUT_BALANCE_REQUIRES_NEW_DATABASE`.

## 12. Olika källkonton hålls i separata planer

Importera en batch för ett påhittat `source_account_alias`, och försök därefter importera ett annat källkonto med samma `source` till samma lokala plan. Bekräfta även kontomappningen.

Förväntat: den historiska kontoavgränsningen ger `SOURCE_ACCOUNT_SCOPE_CONFLICT`, utan att något sparas. Bekräftad mappning får inte kringgå kontrollen. En batch som redan innehåller flera källkonton ger `MULTIPLE_ACCOUNT_SCOPES`. Det andra faktiska kontot kan importeras till en separat lokal plan. Personliga inkorgar behåller sina egna identiteter.

## 13. Bildgranskning, rättningar och samma post igen

Ladda upp en helt syntetisk PNG/JPEG, välj rätt bank, källperson, plan och vy. Rätta ett förslag, välj uttryckligen ny post och bekräfta observation och granskning. Förhandsgranska, rätta igen och skapa en ny granskning före sparning. Prova sedan exakt samma bild och en ändrad bild av samma post.

Förväntat: bara den senast granskade versionen kan sparas; redigerade belopp och referensnollor bevaras. Exakt återuppladdning ger samma kvitto utan nya poster. Ny eller beskuren bild kräver uttryckligt val av samma befintliga post. Två olika nya betalningar med liknande fält förblir två. En äldre observation skriver inte över nyare. Alla bildsamlingar är partiella, och okända värden förblir okända.

En betalning kan kopplas till en tidigare importerad faktura och en bokföring till rätt betalning, så att samma behov inte räknas två gånger. Kopplingar kan inte gå till annan bank, plan eller fel typ. Befintliga länkar bevaras när nästa bild utelämnar dem. Öresbelopp skickas som heltalssträngar och negativa saldon bevaras utan flyttalsförlust.

## 14. Ägare, senaste granskning och gallring

Låt en annan inloggad användare försöka läsa eller spara ett bildjobb. Försök spara en äldre granskning efter en rättning, en förhandsgranskning efter avbryt och en bildgranskning via den vanliga JSON-endpointen. Prova ett förfallet jobb samt återförsök efter en lyckad commit där bilden har gallrats.

Förväntat: ägarskap, origin/CSRF och jobbets senaste granskning kontrolleras. JSON-commit får inte kringgå bildgranskningen. Saknat jobb tillåter endast kvittoreplay för redan sparad bild, aldrig en ny import. Bildfiler raderas efter commit/avbryt; övergivna jobb förfaller efter 30 minuter och gallras vid åtkomst, uppstart och periodiskt. Filrättigheter är privata och backup ska undanta `image-jobs/`. Ingen fysisk raderingsgaranti utlovas.

## 15. Bildformat, begränsningar och lokal OCR

Prova påhittat bildinnehåll med fel filtyp, flerbildsformat, för stor fil, för många pixlar eller för lång sida. Prova lokal Tesseract, saknat svenskt språkpaket och otillgänglig OCR. Använd en syntetisk markör för att kontrollera diagnostik.

Förväntat: endast faktisk PNG/JPEG inom 8 MiB, 16 miljoner pixlar och 8 192 pixlar accepteras. OCR har begränsad tid och utdata; osäker tolkning kräver manuell kontroll och manualflödet fungerar utan OCR. Bilden kodas om utan metadata. Rådata, referenser, OCR-text och ursprungsfilnamn hamnar inte i loggar. Separata bankval och syntetiska exempel bevisar inte att verkliga banklayouter fungerar.

## 16. Automatisk överföring och igenkänning

Skapa en nyckel för en helt syntetisk plan och källperson. Kör verklig JS-läsare på en uppdiktad sida, bygg uppladdningen med tilläggets transportkod och skicka till panelens HTTP-endpoint. Upprepa samma anrop, ändra innehållet med samma ID och läs därefter samma lista igen med ny tid och nytt ID.

Förväntat: första överföringen sparar kompletta entydiga poster utan radvis granskning. Exakt återförsök ger samma kvitto; ändrat innehåll med samma ID avvisas. Ny avläsning känner igen tidigare poster och skapar inga extra kostnader. Kvittot visar rätt antal nya, uppdaterade, redan kända och kvar till granskning. Saknad valuta använder planens SEK och markeras som antagande; uttrycklig EUR förvandlas inte till SEK. V1-klient får kompatibelt tre-fältskvitto, v2 får summering. Nycklar från föregående version fungerar efter migration.

Bara nyckeln kan inte läsa planer eller ekonomiposter, lista/läsa utkast, se kandidater eller manuellt granska rader. Automatisk import är begränsad till nyckelns omfattning. Cookie-baserad uppladdning, dubbla autentiseringsheaders, HTTP, främmande fält, dubbla JSON-nycklar, påhittade bank-ID:n och status utan motsvarande tillåten etikett avvisas. Återkallad nyckel stoppar fler importer.

## 17. Dubbletter, återkommande referenser och tvetydigheter

Läs samma lista i annan ordning. Behåll två identiska rader, läs därefter bara en och sedan båda. Prova två olika explicita referenser med samma övriga fält, nästa månads faktura med samma OCR och en ändrad summa eller ett närliggande datum. Prova tidigare manuellt sparade poster och en ny kopplingsnyckel för samma respektive annan källperson.

Förväntat: rätt avgränsning och verklig multiplicitet bevaras. Radordning eller nyckelbyte skapar ingen dubblett; olika källpersoner blandas inte ihop. Nästa månads faktura blir ny även när OCR återanvänds. Osäker ändring får bara den berörda raden att hamna i granskning. En sådan bekräftad match ska kunna återanvändas senare. Likadana rader med olika status tilldelas inte gamla identiteter på måfå. De kända begränsningarna utan bank-ID dokumenteras, inte döljas av ett påstående om unik identitet.

## 18. Status, ålder och kopplad betalning

Läs en uttrycklig statuskolumn med osignerad, signerad och bokförd status. Läs även okänd text, rubriken Behandlad, ett passerat datum och samma lista utan en tidigare rad. Prova äldre avläsning efter nyare och en okänd status efter en explicit status. Läs en faktisk betalningsrad som har en entydig matchande faktura, samt flera tvetydiga kandidater.

Förväntat: bara exakt känd statuscell normaliseras; originalet bevaras. Frånvaro, rubrik och datum bevisar ingen betalning. Fakturaetiketten visas separat från härledd status och skapar inget fiktivt uppdrag. Ett korrekt länkat avläst betalningsuppdrag kan påverka fakturans status/prognos; tvetydig länk granskas. Ingen äldre eller okänd status får skriva över nyare explicit underlag eller framstå som ett nytt betalningsbevis. Två verkliga betalningsuppdrag får inte försvinna genom dubblettmatchning.

## 19. Delvis import, granskning och sena svar

Skicka en blandad avläsning med automatiska och tvetydiga rader. Granska bara återstående rader med ursprungliga index, ändra efter preview, spara, kasta eller låt underlaget gå ut. Prova en annan användare och den vanliga JSON-commit-endpointen. Byt plan/logga ut medan svar väntar. Upprepa överföringen efter avslutad granskning.

Förväntat: automatiskt importerade poster finns kvar när resten kastas eller går ut. Senaste preview, ägare, livslängd och revision kontrolleras atomiskt. Gamla previews och andra användare kan inte spara. Kvittoräknare är förenliga med radantalet även efter manuell hantering. Sena svar återställer inte glömd nyckel, gamla bankrader eller gammal granskning. Popupen länkar till vanliga panelen när allt är hanterat och till granskningen bara när något återstår. Ursprunglig statustext renderas säkert som text.

## 20. Migration, samtidighet och databasfel

Uppgradera en syntetisk databas med faktiska tidigare tabeller, användbara nycklar och sparade ekonomiposter. Kör samtidig avläsning med nya ID:n och tvinga ett fel under sparning.

Förväntat: migration `0004_automatic_sync` bevarar befintliga uppgifter och nycklar. Samtidig igenkänning skapar inga extra poster. Vid fel rullas ekonomiposter, matchningsminne och kvitto tillbaka tillsammans. Inga verkliga anslutningar används. Fallen ska köras mot SQLite och isolerad PostgreSQL; ingen reservdatabas får skapas.

Dessa syntetiska prov verifierar kod och kontrakt. Fakturaimporten och läs-/HTTPS-provet är bekräftade av användaren. Även kommande utbetalningar och omläsning utan dubbletter är nu bekräftade. Följande fall dokumenterar den avslutade SEB-etappen; nästa lokala prov gäller Kivra och Nordea i 0.9.0/0.6.0.

## 21. Kommande inrikes utbetalningar och befintliga fakturor

Läs en helt påhittad sida med primärrubriken Kommande transaktioner, uttryckligen aktiv Inrikes-flik och exakt kolumnerna Datum, Text/mottagare, Belopp, Saldo, Mer. Lägg en negativ betalning som motsvarar en tidigare faktura, en fristående kontoavgift, en lånedebitering och en positiv insättning i samma avgränsade lista. Kör faktisk JS-läsare/validator/serializer genom HTTP-import med en betalningsnyckel och visa prognosen.

Förväntat: v3-underlaget innehåller bara absoluta utbetalningsbelopp, datum, mottagartext och fast vyproveniens. Konto-/saldo-/innehavarmarkörer ska inte finnas i resultatet. Den kopplade fakturan visas som Inlagd för betalning och räknas en gång; avgiften och lånet räknas som egna utgifter. Ingen inkomst blir en utgift och inga rader blir bokförda. Ny avläsning och exakt återförsök ger inga kopior. Samma belopp/datum men ett annat namn mellan vyerna kräver granskning; en uttryckligen granskad koppling känns igen nästa gång.

Fel fakturanyckel ger HTTP 400 SYNC_VIEW_MISMATCH utan ekonomisk import. V3 med falskt status-/saldo-/kontofält, nollbelopp, saknat datum eller fel proveniens avvisas. V1/v2 följer sina tidigare kontrakt. Flera synliga kvalificerade kontolistor, upprepade listheaders och ofullständigt strukturindex måste ge fel. En historiavy, Utrikes-flik eller fristående text med ordet Kommande får inte räcka som underlag. Öppna skuggrötter, slotordning och dold DOM har samma gränser som tidigare.

Faktiskt bankprov: användaren provar just den nya vyn. Ett syntetiskt DOM-test eller en skärmbild är inte bevis att bankens aktuella roller, struktur eller origin stämmer med läsaren.

## 22. Återanvändbar gemensam nyckel

Skapa en namngiven gemensam nyckel i en syntetisk installation. Läs fakturor (v1/v2) och kommande betalningar (v3) med samma token, återöppna tillägget och visa samma token igen efter ny personlig panelinloggning. Kontrollera att listan saknar råtoken och att annan panelanvändare, bearer-only-anrop, fel origin/CSRF, HTTP och otillåtna fält inte kan hämta nyckeln.

Uppgradera en syntetisk 0004-databas med äldre aktiva nycklar, matchningar och granskningsutkast till `0005_managed_sync_keys`. Ersätt äldre faktura-/betalningsnycklar. Förväntat: gammal token spärras atomiskt, exakt en efterföljare skapas, effektiv vy/kontoalias och tidigare matchningar bevaras, väntande utkast kan fortfarande granskas. Upprepad ersättning får ingen ytterligare efterföljare. Upprepad avläsning skapar inga nya ekonomiska kopior och korsar inte en annan kontoomfattning.

Prova saknad/felaktig masterfil och osäkra filrättigheter. Ingen fil får skrivas över tyst och inga hemligheter får finnas i fel, listor eller loggar. Redan giltiga uppladdningstoken ska fortsätta kontrolleras med sin hash. Nycklar som har gått ut eller återkallats visas inte som användbara hemligheter. Kör mot SQLite och isolerad PostgreSQL.

## 23. Flikar och begripliga underlagsmeddelanden

Öppna Översikt, Räkningar, Import och Kopplingar med mus och tangentbord. En utkastlänk ska öppna Import. Växling behåller osparade formulärfält, men döljer/rensar visad hemlig nyckel när Kopplingar lämnas. Utloggning rensar ekonomi och nyckeltext; fördröjda svar efter konto-/sessionsbyte får inte återställa gammalt innehåll.

Läs flera helt syntetiska fakturor utan bankstatus. Förväntat: en samlad svensk upplysning med antal och fakturarader märkta Betalningsstatus saknas, utan påhittad matchkonflikt eller hanterad-status. Verkligt hanterade fakturor, trasiga länkar och motstridig betalningsevidens ska fortsatt vara kontrollfall. Samma feltyp för flera poster grupperas med korrekt antal.

Ej inläst vy visas som Inte inläst ännu. En normal partiell DOM-avläsning utan bevis om saknade rader visas som obekräftad täckning. Trunkering, avvisade rader, väntande importgranskning och känd ofullständig paginering ska inte döljas som normal avläsning. Prognosbelopp, preliminär status och kravet på faktisk betalningsevidens är oförändrade.

## Automatiserad verifiering i repot

| Område | Testunderlag |
|---|---|
| Status, kvarvarande betalningsbehov, räkningsläge utan saldo, reservationer, uppskattningar och prognos | `tests/test_forecast.py` |
| Förhandsgranskning, kvitto, konflikt, ålder, identitet, historisk kontoavgränsning och atomisk sparning | `tests/test_import.py` mot båda motorerna |
| Bundlad fil, räkningsläge, övergång till saldo och 30/60/90-dagarsfacit | `tests/test_demo.py` mot båda motorerna, [DEMO.md](DEMO.md) |
| Bildvalidering, lokal OCR, privata jobb och gallring | `tests/test_image_ingest.py` |
| Explicit bildgranskning, identitet, kopplingar och commit | `tests/test_image_review.py` mot båda motorerna |
| Autentiserade bild-endpoints och skydd mot kringgående av granskningen | `tests/test_image_web.py` |
| Databasens transaktioner, typer och privata konfiguration | `tests/test_database.py` och `tests/test_config.py` |
| Nycklar, gränser, återförsök, granskning, ägare, gallring och transaktionsrollback | `tests/test_sync_service.py` mot båda motorerna |
| Gemensam återhämtningsbar nyckel, ersättning, masterfil, scopes och migration 0005 | `tests/test_sync_managed_keys.py` mot båda motorerna |
| Verklig JS-läsare/serializer, separata eller gemensam nyckel, HTTP, status och prognos | `tests/test_sync_upcoming_integration.py` mot båda motorerna |
| Automatisk import, avgränsning, multiplicitet, återkommande OCR och status | `tests/test_sync_matching_edges.py` och `tests/test_sync_automatic.py` mot båda motorerna |
| HTTP-behörighet, 200-radersgräns och verklig JS-läsare/klient genom automatisk import | `tests/test_sync_web.py` mot båda motorerna; Node/jsdom krävs för JS-kedjan |
| Tilläggets läsning, nätgräns, lokal konfiguration och återförsök | `extensions/edge/tests/`, körs med `npm test` |
| Panelens explicita granskningsval, nyckelrensning och sena svar | `tests/browser/*.test.mjs`, körs med Node efter tilläggets testberoenden installerats |

Webb-/autentiseringstesterna verifierar också att oinloggad åtkomst nekas, användarna ser samma konto, en lokal räkningsplan kan skapas med alias, granskningen hör till rätt användare och ändringsanrop behöver rätt sessions-/CSRF-skydd. Paket 0.3.0 hade 225 godkända tester utan överhoppade fall och dess VM-prov är uttryckligen godkänt av användaren. Aktuell samlad provstatus för 0.8.0/0.5.0 finns i [DESIGN.md](DESIGN.md#2-leveranskontrakt-och-projektstatus). Syntetiska utvecklingsprov ersätter inte verifiering av installationens återläsning eller verkliga bankvyer.

## Verifieringsordning under implementation

### Databasval från v0.5

Databasgrunden ska provas mot en verklig SQLite-fil och en isolerad PostgreSQL-testdatabas med samma syntetiska fall: migrationer från tom databas och upprepad uppgradering, persistens efter ny anslutning, exakta öresbelopp och negativa saldon, tidsstämplar, relationskrav samt återställning vid transaktionsfel. Ogiltig konfiguration och anslutningsfel ska ge neutrala fel utan innehåll eller hemligheter. Ingen reservdatabas får skapas när vald databas är otillgänglig. Aktuell status och testkommandon anges i [DATABASE.md](DATABASE.md).

### Tillagt i v0.3: gränsen mot Git

Använd helt syntetiska uppgifter för att prova en installation med privat datakatalog utanför checkouten. Gör import, felaktig import och backup. Förväntat: rader sparas i vald privat databas, och SQLite-fil, temporära filer, loggar och backup skrivs bara till valda privata platser utanför checkouten. Kodcheckoutens innehåll ändras inte. Loggar och felmeddelanden återger inte testpostens kontonummer, referens eller payload. Försök därefter ange data-/logg-/backupkatalog eller anslutningsfil inne i checkouten, även via symbolisk länk: start/import ska nekas med ett neutralt fel. Importens privata dataplacering och neutrala felhantering ingår i de automatiska proven. Installationens verkliga backup och återläsning är ett separat driftprov.

Den nuvarande ignorefilen ska dessutom avvisa syntetiska filnamn för miljöfiler, databas och sidofiler, verkliga exportkataloger, loggar och browserdiagnostik, samtidigt som dokumentation, `.env.example`, schemas och helt syntetiska JSON-fixtures kan versionshanteras. Ignorekontrollen bevisar inte att godtyckliga filer eller Git-historik är fria från privat innehåll.

Bildimporten för SEB och Nordea är implementerad enligt [MOBILE_IMPORT.md](MOBILE_IMPORT.md). De ursprungliga bankkriterierna kvarstår: korrekt belopp, datum, identitet, status och listtäckning jämförs lokalt med originalet i vardera banken. Inga verkliga bilder hör hemma i repot. Ett syntetiskt test räknas inte som verifierat bankstöd eller visuellt mobilprov. Användarens godkända panelprov, SEB-bildavläsning och Edge-läsprov återöppnas inte. Även panelkopplingen och efterföljande fakturaimport är bekräftade. Kommande inrikes utbetalningar och omläsning utan dubbletter enligt fall 21 är därefter också bekräftade. Nästa lokala prov gäller Kivra och Nordea i 0.9.0/0.6.0. Acceptansstatus hålls i [designens projektstatus](DESIGN.md#2-leveranskontrakt-och-projektstatus).

## Flera tjänster i samma tillägg, 0.9.0/0.6.0

- **Tjänst och nyckel:** bevara befintlig SEB-lagring, spara Nordea/Kivra parallellt och välj rätt koppling efter läsning. Källa och nyckel måste matcha före överföring/import. Byt tjänst under ett väntande svar; gammalt resultat/nyckel får inte återställas. En annan källas sparade panelbehörighet får inte rensas.
- **Läsbevis:** syntetiska tabeller och explicita Kivra-beskrivningsfält ger endast godkända fält. Öppna rötter/slotar fungerar; dolda fält, konto/saldo, dokumenttext, formulär och ramar läses inte. Flera kontolistor, upprepade rubriker och grupperande betalningsrader får inte bli en kontoavläsning. Även efter radgränsen ska en andra lista upptäckas.
- **Status:** Hanterad/Obetald/Betald i nya fakturavyn bevaras som originaltext utan bankbetalning. Nordea Kommande uppdrag ensam räcker inte; uttrycklig radstatus och betalningsdatum krävs. Legacy-SEB behåller sin bekräftade tolkning.
- **Ingen dubbelkostnad:** Kivra-faktura följd av entydig SEB-/Nordea-betalning ger en kostnad. Möjliga kopior går till granskning. Bankbetalning först och Kivra-faktura senare kan kopplas i granskningen med oförändrad banktid/status/evidens. Två fakturakällor kan bekräftas som samma identitet. Omläsning och nyckelbyte bevarar dessa beslut. Flera faktiska betalningar med samma råa bank-ID från olika banker får inte kringgå dubbelbetalningskontrollen.
- **Databas och aktualitet:** migration0006 bevarar gamla SEB-nycklar, väntande utkast, kvittorelationer och matchningar. Båda databasmotorerna ska klara samma fall. Revisionskonflikt eller fel mitt i omvänd länkning rullar tillbaka hela ändringen. Den verkliga JS-läsaren/serializern ska passera HTTP och prognos med syntetisk Kivra-faktura och Nordea-betalning.

Första riktiga Kivra-/Nordea-läsningen återstår hos användaren. Dessa DOM-former är uttryckliga adapterkontrakt, inte hämtade bankfixturer och inte bevis för tjänsternas aktuella interna HTML.
