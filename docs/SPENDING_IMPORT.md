# Faktiska utgifter och kreditkortstransaktioner

Planeringsunderlag, 2026-11-23. Tillhör design 0.15. **Första kodgrunden implementerad i panel 0.10.0:** separata finansiella konton, provider-neutral version-1-import av bokförda transaktioner, lokala handlarregler/manuell kategorisering samt en fristående utgiftsflik. Ingen verklig bankkoppling, OAuth, utdragsläsare, automatisk hämtning eller renderad transaktionsrapport finns ännu.

## Mål och avgränsning

Visa vad hushållet faktiskt spenderar pengar på, per månad, kategori, mottagare och valt konto. SEB och svensk Amex är de första efterfrågade källorna. När åtkomstvägen tillåter det ska nya transaktioner hämtas automatiskt efter användarens samtycke. Månadsutdrag behövs som möjlig historik- och avstämningskälla; löpande transaktioner ska också kunna komma före nästa utdrag.

Denna analys är klar när åtkomstläget, importmodellen, dubbelräkningsreglerna och nästa avgränsade kodleverans är dokumenterade. Ingen funktion beskrivs som driftsprovad utan ett verkligt lokalt prov.

## Verifierat åtkomstläge

| Väg | Belagt i offentliga förstahandskällor | Kvar att verifiera |
|---|---|---|
| SEB:s kort-API | SEB beskriver konto-, saldo- och transaktionsåtkomst för bland annat SEB Credit och SEB Selected. Direkt produktionsåtkomst kräver PSD2-licens och eIDAS/QWAC. [S1] | En privat app ska använda en lämplig förmedlare; en SEB-utvecklarregistrering ger inte ensam produktionsåtkomst. |
| Enable Banking | Personligt bruk av egna länkade konton är kostnadsfritt inom publicerade villkor. SEB ingår i Sverige-dokumentationen. [S2, S3] | Exakt privat kortprodukt, kortköpens detaljgrad, historiklängd och återkommande hämtning måste provas. Stöd för SEB:s vanliga konton bevisar inte korttäckning. |
| Svensk Amex | Enable Banking anger att konto-/transaktions-API:erna avvecklades den 17 mars 2025 i Sverige och Finland, och att anslutningarna återkallades. [S3] | Ingen fungerande svensk Open Banking-väg är verifierad här. Undersök export eller användarstartad avläsning i befintligt Edge-tillägg. Format och inloggad DOM är inte observerade. |
| Zlantar som jämförelse | Villkoren beskriver hämtning och kategorisering, automatisk uppdatering upp till fyra gånger per dag och nytt samtycke efter högst 180 dagar. [S4] | Det bevisar varken dagens svenska Amex-täckning eller att Ekonomikontroll kan använda Zlantars anslutning. Nuvarande teknikleverantör är inte verifierad. |
| Zlantar som historikkälla | Dokumenterad manuell export innehåller transaktioner i CSV och JSON. [S5] | Exportens aktuella fält och vår adapter måste verifieras. Detta är ingen automatisk serverkoppling. |

**Första integrationskandidat:** Enable Banking, med en begränsad anslutningskontroll före full implementation. Deras personliga villkor gäller konton som tillhör den registrerade användaren. Olika personers separat ägda konton behöver egna behöriga kopplingar; en delad panel ger inte utökad bankbehörighet. En framtida offentlig tjänst kräver separat bedömning och avtal. Publicering av källkod och drift av en tjänst åt andra är skilda beslut. [S2]

## Samma transaktionsgrund för olika transporter

Inför finansiella konton för bankkonto respektive kreditkort, skilda från dagens räkningsplan. En plan kan referera till de konton vars kassaflöde den visar; en utgiftsrapport kan summera uttryckligen valda konton utan att blanda deras saldon. Nuvarande `Account` fungerar som räkningsplan och får inte tyst omtolkas till ett allmänt bankkonto.

Det befintliga `booked_transaction`-formatet kan beskriva bokförda kontohändelser, men saknar särskild köp-/utdrags-/kategorisemantik. Kortköp ska därför inte bara stoppas in som nya utbetalningar på räkningskontot. En versionerad utvidgning och gemensamma migrationer behövs innan den nya funktionen tas i bruk. Befintligt importformat och befintliga importer behåller sitt beteende.

Föreslagna begrepp:

| Begrepp | Uppgifter och funktion |
|---|---|
| Finansiellt konto | Privat stabil lokal identitet, ägare, källa, valuta och kontotyp. Mappning mot leverantörens identiteter ligger privat. |
| Kort-/banktransaktion | Källidentitet, konto, exakt belopp och riktning, valuta, köpdatum om känt, bokföringsdatum, mottagare och status. Originalbelopp/-valuta sparas separat när de finns. |
| Typ av händelse | Köp, retur, avgift, ränta, kortfakturabetalning/överföring, kontantuttag eller okänd. Ett uttag är inte automatiskt ett köp. |
| Kortutdrag | Kortkonto, period, utdragsidentitet om tillgänglig, förfallodag, fakturerat belopp samt länkar till transaktioner och befintlig faktura/betalning. |
| Klassificering | Lokal kategori och eventuell normaliserad mottagare, regelursprung och manuell rättning. Källtexten bevaras; omläsning skriver inte över användarens kategori. |
| Observation/synkkörning | Transport, parser, tid, täckt intervall, sidtäckning, resultat och sista lyckade hämtning. Källa och transport hålls åtskilda. |

API, filimport och Edge ska mata samma transaktionsgrund. Välj tillåtna fält innan lagring; hela API-svar, HTML, sessionsadresser och dokumentarkiv är inte standarddata. Historisk CSV/JSON är en praktisk första filväg. PDF-tolkning och kvitton provas som senare separata adaptrar. Korttransaktioner kan ge köpställe och kategori; uppdelning på enskilda varor kräver annat underlag.

## Konsumtion och kassaflöde

Ett helt syntetiskt exempel: två bokförda kortköp på 300 och 200 kronor ger **500 kronor i konsumtion**. När 500 kronor senare betalas från bankkontot till kortkontot minskar bankkontots saldo. Konsumtionen är fortfarande 500 kronor.

- Bokförda köp, avgifter och ränta ingår i utgiftsanalysen. Returer minskar utgiften och får inte visas som lön. En retur kan visas i återbetalningsperioden och länkas till ursprungsköpet utan att tyst skriva om en äldre månadsrapport.
- Kortfakturans betalning reglerar kreditkortsskulden. Den ska inte bli ytterligare konsumtion, men behåller sin effekt i räkningskontots prognos och bokförda kassaflöde.
- Säkert identifierade överföringar mellan egna konton räknas inte som konsumtion. Oklar typ visas som oklassificerad tills den kan avgöras; enbart mottagarnamn är inte tillräckligt bevis.
- Reservationer visas separat som preliminära. En bokförd ersättare får inte bli ett andra köp. Första utgiftsrapporten summerar bara bokförda poster.
- Delbetalning av en kortfaktura ger kvarvarande skuld; den avslutar inte fakturan. Ett utdrag kan innehålla tidigare skuld, avgifter och returer och behöver inte motsvara köp gjorda under samma kalendermånad.
- Utländska köp räknas med det faktiskt bokförda beloppet i kontots valuta. Saknat omräknat belopp förblir okänt; ingen dagskurs hittas på. Olika kontovalutor summeras inte som om de vore SEK.

Rapporten anger vald period och datumbasis: köpdatum där det finns, annars markerat bokföringsdatum. Räkningsprognosen behåller bankens betalningsdatum. En framtida uppskattning av nästa ännu ofakturerade kortbetalning är en separat senare funktion och får inte läggas ovanpå ett redan inläst utdrag.

## Dubbletter, identitet och avstämning

Primär matchning ska använda stabil lokal kontoidentitet och en dokumenterat stabil källreferens. Byte av API-samtycke eller transport får inte skapa ett nytt finansiellt konto. Enable Banking skiljer mellan `entry_reference`, avsedd för matchning, och `transaction_id`, som kan ändras och används för detaljhämtning. Inte alla banker levererar stabila referenser. [S6]

Identiska köp på samma datum kan vara två verkliga köp. Saknad stabil identitet kräver försiktig matchning som bevarar antal förekomster och lämnar tvetydigheter till granskning. Återanvänd inte fakturornas enklare matchningsregler utan separata transaktionsprov. Samma händelse via API och fil får en gemensam identitet först när kopplingen är säker.

Hämta överlappande tidsintervall för att fånga sena bokföringar och ändringar. Lagra varje körnings täckning och flytta inte markören för en fullständig hämtning när en sida saknas eller en import misslyckats. Delvis lästa observationer kan sparas idempotent med delvis status. Frånvaro raderar aldrig en transaktion eller bevisar en retur. API-källans identitetskonflikter ska synas.

## Automatisk hämtning och privat drift

Det avsedda flödet är att användaren kopplar sitt konto genom leverantörens samtycke och bankens autentisering. Därefter hämtar VM:n kontotransaktioner med en begränsad läsbehörighet utan att en bankflik behöver stå öppen. Samtyckets faktiska giltighet och bankens begränsningar styr schemat; 180 dagar är inget fast löfte. Utgå från en daglig hämtning där den tillåts, med begränsade återförsök och bakgrundsfrekvens enligt leverantören. Utgången eller återkallad behörighet kräver nytt aktivt godkännande. [S6, S7]

Den framtida anslutningen behöver en verifierad returadress och personlig panelbehörighet. Återkomst från auktorisering binds till användare och ett engångsvärde för den startade kopplingen. Publik inkommande VM-åtkomst antas inte behövas eller öppnas av kodarbetet; den valda leverantörens returflöde provas i installationens faktiska åtkomstmodell.

Leverantörens appnyckel och samtyckes-/sessionsuppgifter lagras i privata driftfiler eller skyddad konfiguration. De är skilda från Edge-tilläggets uppladdningsnycklar och från bankens webbläsarcookies. Ingen bankinloggning eller BankID-hemlighet ska sparas. Valda finansiella fält och privata kontomappningar ligger i SQLite eller PostgreSQL med samma affärslogik. API-data passerar den valda förmedlaren; denna väg är alltså inte enbart lokal behandling.

Visa senaste lyckade hämtning, täckt period och om anslutningen kräver åtgärd. Ett fel lämnar tidigare uppgifter kvar med korrekt ålder. Inga transaktionsrader, tokens, personuppgifter eller anslutningsparametrar får hamna i loggar, Git, testdata eller felmeddelanden. Syntetiska fristående fixtures används för utveckling; lokala formatprov stannar utanför repot.

## Första kodleverans: status och fasta kriterier

Den smala första vertikala skivan lägger till Alembic-migration `0007_spending_foundation`, SQLAlchemy-modeller och `household_finance.spending` med versionerad import (version 1). Stabilt käll-ID per separat finansiellt konto ger idempotens över transporter; två olika stabila ID:n bevarar identiska tvillingköp. Belopp konverteras via Decimal till heltalsören. Bokförda köp/avgifter/ränta kräver negativt belopp, returer positivt; överföring och kortbetalning sparas men utesluts från utgiftssummering. Ogiltiga batchar valideras före transaktion och rullas tillbaka. Merchant-regler och manuell kategori lagras separat; omläsning lämnar manuella rättningar intakta. Verifiering blockerad av miljön: pytest kan starta men SQLAlchemy/Alembic saknas; PostgreSQL serverbinärer saknas. Syntaxkompilering och git diff-kontroll passerar.

Vyn är för närvarande en oberoende flik med förklarande text, inte en färdig rapport/filimportvy. Importfunktionen är ett internt provider-neutralt API, inte anslutning till Enable Banking. Transaktionskälla, kontoalias och exempel är syntetiska i testen. Befintliga räkningsläsare/prognos ändras inte.

1. **Verifierad källa.** Visa separat om rätt SEB-kortkonto, dess bokförda köp och historik går att nå. Sandbox eller vanlig bankkontotäckning räcker inte som bevis. Om åtkomsten saknas dokumenteras begränsningen och en verifierad filväg väljs; svensk Amex-API-åtkomst utlovas inte.
2. **Gemensam transaktionsmodell.** En versionerad import för bokförda köp, returer, avgifter och betalningstyper fungerar med både SQLite och PostgreSQL. Valuta, datum och ursprung bevaras. Kortkonton förändrar inte befintliga räkningsplaner.
3. **Ingen dubbelräkning.** Syntetiska prov omfattar omläsning, två likadana köp, ändrad session, API plus fil, retur, reservation som bokförs, kortfaktura och betalning samt delbetalning. Användarens kategorirättning bevaras.
4. **En användbar utgiftsvy.** En egen flik visar månad, mottagare, kategori och valda konton. Lokala regler ger återanvändbar kategorisering och oklassificerade poster går att rätta. Ingen extern AI-tjänst behövs för grundfunktionen.
5. **Kontrollerad driftöverlämning.** Behörighet, privat datalagring, aktualitet och felhantering verifieras med syntetiska data. Verklig anslutning och körning görs lokalt av installatören. Automatisk hämtning aktiveras först efter verifierad åtkomst och idempotens; den är ett efterföljande kodsteg.

Nästa konkreta undersökning gäller alltså **kortproduktens täckning hos vald förmedlare**. Därefter byggs transaktionsgrunden. Amex-export/Edge-läsare, PDF, avancerad budget, varurader och prognos för ännu ofakturerade köp är separata följdsteg. Inga tidigare godkända SEB-räkningsprov öppnas på nytt av denna plan.

## Källor

Kontrollerade 2026-11-23. Tillgänglighet och villkor behöver kontrolleras igen vid verklig anslutning. Ingen källa visar ett driftsprov av denna installation.

- **S1:** [SEB: PSD2 branded cards](https://developer.sebgroup.com/products/psd2-branded-card-accounts) och [Branded Card Accounts](https://developer.sebgroup.com/products/psd2-branded-card-accounts/branded-card-accounts). Officiell indexerad dokumentation; produktvyn gav inget läsbart innehåll vid direktöppning.
- **S2:** [Enable Banking: Terms of Service](https://enablebanking.com/terms/), daterade 2026-01-09. Officiell indexerad villkorstext; direktvyn kräver JavaScript. [Changelog, oktober 2026](https://enablebanking.com/blog/2026/16/11/changelog-october-2026-675wa) bekräftar fortsatt läge för egna konton och beskriver dess support.
- **S3:** [Enable Banking: Sverige, inklusive Amex-avvecklingen](https://enablebanking.com/docs/markets/se/).
- **S4:** [Zlantar: användarvillkor](https://zlantar.se/anvandarvillkor), gällande från 2026-08-03, avsnitt 2.
- **S5:** [Zlantar: export av ekonomisk data](https://kundservice.zlantar.se/hc/sv/articles/21425061875346-Exportera-din-ekonomisk-data-fr%C3%A5n-Zlantar), daterad 2024-09-17. Dokumenterat exportformat; ingen aktuell privat export har granskats.
- **S6:** [Enable Banking: FAQ](https://enablebanking.com/docs/faq/), avsnitt om transaktionsidentiteter, sidvisning, begränsningar och samtyckets giltighet.
- **S7:** [Enable Banking: API reference](https://enablebanking.com/docs/api/reference/), kontoåtkomst, sessionsflöde och applikationsautentisering.
