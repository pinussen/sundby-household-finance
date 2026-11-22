# SEB: verifierat underlag och kvarvarande observationer

Källmatris kontrollerad **2026-11-21**; SEB:s guide om kommande transaktioner kontrollerades även **2026-11-22**. Endast officiella källor används för bankpåståenden. Ingen inloggad banksession har använts av utvecklingsmiljön. Användarens bild av den nya kommandevyn visar allmänna rubriker/kolumner, men verifierar inte dess DOM. En beskriven bankfunktion är inte bevis att vi kan extrahera den automatiskt.

**Aktuell implementation:** bildimport finns för SEB och Nordea enligt [MOBILE_IMPORT.md](MOBILE_IMPORT.md). Användaren har godkänt SEB-bildläsningen, SEB-listans Edge-läsning och kopplingen till panelen i 0.5.0/0.2.0. Fakturaimporten i en färsk installation utan demodata är därefter bekräftad. Panel 0.7.0 och Edge 0.4.0 lägger till ett avgränsat v3-underlag för kommande inrikes utbetalningar. Bekräftelserna gäller fakturalistan; faktisk avläsning av den nya vyn och Nordea behöver egna prov.

## Vad som är belagt

| Område | Källbelägg | Konsekvens för panelen |
|---|---|---|
| Ny e-faktura | SEB beskriver förifyllda uppgifter, avisering och PDF-sparande [S1] | Individuell PDF är en reservkälla; bulkexport är inte verifierad |
| Signering | E-fakturor läggs i uppdragslistan och signeras därefter [S2] | Förberedd/osignerad och signerad måste vara skilda tillstånd |
| Kommande transaktioner | SEB:s internetbanksguide skiljer sparade osignerade uppdrag från signerade betalningar i kommande transaktioner [S9, s. 8 och 22–23] | Koppla faktiskt avläst uppdrag till fakturan innan den räknas som säkert inlagd |
| Bokförda händelser | Kontots transaktionshistorik visar händelser som har ägt rum [S9, s. 7 och 9] | En motsvarande genomförd betalning måste identifieras; framtida datum är inget betalningsbevis |
| Behandlad faktura | Även en borttagen faktura hamnar bland behandlade [S2] | Arkivering/listplacering får inte räcka som betalningsbevis |
| Kontoöverblick | Appen beskriver tillgängligt belopp, transaktioner och kommande händelser [S3] | Exakt saldotyp och synliga fält i vald mobil-/webbvy måste observeras |
| Autogiro | Gemensamt disponibelt konto stöds; medgivanden och täckningskrav beskrivs [S4, S5] | Medgivande och viss dragning får egna posttyper |
| Internetfullmakt | E-fakturor och mottagarregister ingår uttryckligen inte [S6] | Anta inte att en person kan synka den andres fakturor via fullmakten |
| Girobetalning | SEB beskriver dragning före mottagardagen samt undantag för samma dag/helg [S7] | Skilj förfallo-, mottagar-, debiterings- och täckningstid |
| Bolån | Nästa förfallodag kan läsas under Lån/Mina lån [S8] | Bolånet kan behöva en annan källa än fakturalistan |

### Tidregler som påverkar prognosen

- För förbokade bank-/plusgirobetalningar anger SEB normalt dragning **23.45 dagen före mottagardagen**. Samma sida beskriver särskilda helgfall och betalningar registrerade samma dag. Det här är en generell regel, inte ett observerat datum för användarens betalning. [S7]
- För autogiro anger SEB att täckning ska finnas senast **24.00 vardagen före dragningen**. När belopp varierar aviserar betalningsmottagaren enligt sidan med faktura senast åtta dagar före förfallodagen; det bevisar inte att aviseringen finns i bankens webbvy. [S4]
- Bolån dras normalt den 28:e om inget annat valts; banken anger täckningskontroll kvällen före förfallodagen och dragning vardagen före vid helg. Använd det faktiska lånets nästa datum när det finns. [S8]

**Designslutsats:** en varning först på fakturans förfallodag kan komma för sent. Beloppet behöver vara framme före rätt täckningstid. Datumregler måste ha källa och kunna ändras; bankens observerade datum ska inte ersättas av en gissning.

## Detta vet vi ännu inte

| Fråga | Varför det behövs | Minsta möjliga verifiering |
|---|---|---|
| Skärmbild i Nordea och nya SEB-vyer | Avgör underlag utanför godkänd SEB-lista | Observera den nya vyn lokalt; be inte om nytt grundprov för den godkända SEB-vägen |
| Nordeas desktopvy och nya SEB-vyer | Avgör ytterligare DOM-adaptrar | Observera bara nya vyers struktur; Edge-läsningen av SEB-listan är redan godkänd |
| Saldorubriker och reservationer | Förhindrar dubbelräkning | Läs kontoöversikt/detalj med fältnamn; skriv inte ut kontonummer |
| Faktura-ID, referens och status | Möjliggör säker matchning | En befintlig ny faktura och dess detaljvy |
| Signerad framtida betalning | Skiljer planerat från förberett | En redan signerad post; läs etikett och datum utan ändring |
| Autogiro med faktiskt framtida belopp | Avgör automatisk prognos eller manuell reserv | Se om sidan innehåller en specifik dragning eller bara medgivanden |
| Bolånets kommande summa och kontodag | Större hushållskostnad får inte saknas | Läs nästa avisering/lånepost; upptäck om samma uttag redan finns i kommande händelser |
| Gemensam synlighet | Avgör vem som kan samla vilken källa | Jämför samma befintliga post från varsin behörig inloggning när relevant |
| Listans täckning | Förhindrar att dolda rader tappas | Observera filter, totalantal, sidindelning och laddningsstatus |
| Tillåtna exportmetoder | Avgör om tillägget ska användas | Läs aktuella tillämpliga villkor; PDF-stöd bevisar inte automatiskt tillstånd för alla exportmetoder |

Varken privatkunders strukturerade fakturaexport, fullständig lista över framtida autogiron eller tillgängligt e-faktura-API är verifierade här. Tidigare diskussioners API-påståenden används därför inte som implementationens kontrakt.

## Betalningsstatus efter den fungerande fakturaläsningen

Den redan provade listan behöver inte ett nytt grundprov. För automatisk avstämning är nästa separata underlag **Kommande transaktioner** och därefter kontots historik. SEB:s guide visar att osignerade uppdrag ligger på sidan för ny betalning, medan signerade finns bland kommande transaktioner. [S9] Dokumentationen säger vad vyn betyder; den fastställer inte dess aktuella DOM, interna sökväg eller vilka identifierare läsaren kan hämta.

Fakturaläsaren behåller den redan provade `payment-initiation`-sidan. Exakta etiketter i en märkt statuskolumn kan normaliseras och originaltexten visas i panelen. **Behandlad**, **Kommande**, knappar och listans frånvaro normaliseras inte till betald. Särskilt är behandlade e-fakturor otillräckligt underlag: även borttagna fakturor hamnar där. [S2]

En faktiskt avläst betalningspost kan länkas till en entydigt matchad faktura med rätt referens eller full fältkombination. Fakturaetikett och bokförd kontohändelse förblir separata observationer. Appen skapar inte ett fiktivt uppdrag från texten på en faktura.

## Närmaste praktiska observation för nya vyer

Användaren har visat rubriken **Kommande transaktioner**, flikarna **Inrikes/Utrikes** och kolumnerna **Datum, Text/mottagare, Belopp, Saldo, Mer**. Vyn innehåller tydligt negativa utflöden och kan även innehålla avgifter/lån. Dessa fältnamn och den allmänna strukturen används som underlag; inga verkliga radvärden, bilder eller kontouppgifter har förts in i repo/tester.

Läsaren i 0.4.0 söker denna specifika vy på den sedan tidigare kända origin `https://apps.seb.se`. En exakt ny intern sökväg är inte observerad och gissas inte. Vyn måste ha en synlig primärrubrik, en uttryckligen aktiv Inrikes-flik och en avgränsad femkolumnerslista. Den läser negativa belopp som kommande utbetalningar, aldrig saldo eller kontoblockets identiteter. Flera kvalificerade listor ger fel. För att slippa falsk signeringsinformation används etiketten **Inlagd för betalning**, även för automatiska kontoavgifter.

Rapporterat driftprov 2026-11-22: användaren har nu läst kommande uppdrag, läst om fakturor utan dubbletter och läst kommandevyn igen efter fler godkännanden, med fungerande resultat. Detta avgränsade SEB-prov är avslutat. Skärmbilden kan inte fastställa DOM-roller, komponentstruktur, origin eller namnlikhet mellan vyerna. Historikläsning för genomförda betalningar är en senare etapp. Nordea behöver egna observationer av både faktura- och betalningsvyer. Godkänd SEB-fakturaläsning ska inte återöppnas.

Dokumentera fältnamn och allmän struktur med helt syntetiska exempelvärden. Verkliga skärmbilder och exporter stannar lokalt även när de maskeras; de får inte användas som fixtures eller skickas till GitHub/externa kodassistenter. Kontonummer, personnummer, verklig OCR och sessionslänkar ska inte delas eller läggas i repot. Full sid-HTML, HAR-filer och nätverksloggar behövs inte för denna observation. Syntetiska HTML-/JSON-fixtures kan senare konstrueras från den allmänna strukturen enligt [PRIVACY.md](PRIVACY.md).

Det nya läsprovet följer [Edge-guiden](EDGE_EXTENSION.md#inlagd-och-betald). Saldo, autogiro och bolånefält kontrolleras därefter som separata källor med egen aktualitet. Det är ingen förutsättning att alla fakturor ska öppnas eller betalas under provet.

## Nordea i bildimporten

Nordeas officiella kontoutdragssida anger export av kontoutdrag som PDF eller CSV. [N1] Det är användbart för transaktionsimport men bevisar inte åtkomst till inkomna e-fakturor, framtida uppdrag eller användbara skärmbilder i appen.

Nordea ingår tillsammans med SEB i den implementerade bildimporten. Nordeas faktura-/betalningsstatusar, datum, synliga referenser/ID:n och listtäckning måste fortfarande observeras separat innan tolkningen av verkliga bankvyer kan beskrivas som verifierad. SEB:s etiketter eller tidsregler får inte återanvändas som om de gällde Nordea. Båda bankkällorna lämnar samma validerade importformat med separata bankidentiteter. De syntetiska bilderna bevisar importflödet, inte bankernas faktiska layout.

## Källor

Källmatrisen hämtades 2026-11-21; S9 öppnades även 2026-11-22. Inga lanseringsdatum härleds från sökmotorns indexdatum.

- **S1:** [SEB – E-faktura](https://seb.se/privat/betalningar-konton-och-kort/betala-rakningar/e-faktura)
- **S2:** [SEB – Hur betalar eller ändrar jag mina e-fakturor?](https://seb.se/var-kundservice/60970-hur-betalar-eller-aendrar-jag-mina-e-fakturor)
- **S3:** [SEB – Appen för din privatekonomi](https://seb.se/privat/digitala-tjanster-och-sakerhet/vara-appar/appen-for-privatpersoner)
- **S4:** [SEB – Autogiro](https://seb.se/privat/betalningar-konton-och-kort/betala-rakningar/autogiro)
- **S5:** [SEB – Autogiromedgivanden](https://seb.se/var-kundservice/11153-hur-goer-jag-som-privatkund-foer-att-betala-via-autogiro)
- **S6:** [SEB – Internetfullmakt](https://seb.se/var-kundservice/49254-hur-ger-jag-fullmakt-foer-internetbanken)
- **S7:** [SEB – Banköverföringar och bryttider](https://seb.se/privat/betalningar-konton-och-kort/betala-rakningar/overforingar-och-bryttider)
- **S8:** [SEB – När drar ni månadsbeloppet för mitt bolån?](https://seb.se/var-kundservice/996-naer-drar-ni-manadsbeloppet-foer-mitt-bolan)
- **S9:** [SEB – Using the Internet banking for individuals](https://seb.se/pow/content/pdf/guide_internetbanken_privat_eng.pdf), s. 7–9 och 22–23; hämtad 2026-11-21. Guidens bilder och ordval är stöd för flödets betydelse, inte ett verifierat DOM-kontrakt.
- **N1:** [Nordea – Kontoutdrag](https://www.nordea.se/privat/produkter/konton-betalningar/kontoutdrag.html)
