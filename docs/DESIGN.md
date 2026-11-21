# Sundby – gemensam hushållsekonomi
Designversion 0.1, 2026-11-21. Status: design, inte implementerat.

## Syfte
Gemensam, privat och självhostad hushållspanel för två makar. SEB är primär bank; Nordea kan få separat adapter senare. Båda loggar in med egna identiteter och ser fakturor, status, kommande betalningar, autogiron, konto-saldo och prognos per datum. Banken fortsätter utföra betalningarna och användarna godkänner e-fakturor i banken. Panelen är skrivskyddad mot banken, inte ett betalsystem.

## Funktionella krav
1. Lista inkommande e-fakturor med avsändare, belopp, förfallodatum, källa, eventuell OCR/referens, fakturastatus, betalningsstatus, senast verifierad och om åtgärd krävs.
2. Visa vad som har godkänts/schemalagts i SEB och vad som ännu kräver godkännande. Inga påståenden om status som vi inte faktiskt kan verifiera.
3. Visa kommande autogirodragningar när verkligt belopp och datum är kända. Om uppgifterna saknas: prognos från historik/fakturor, TYDLIGT märkt 'uppskattat'.
4. Visa verifierat kontosaldo och dagligt prognossaldo kommande 30/60/90 dagar, samt lägsta punkt, buffertgräns och föreslaget påfyllnadsbelopp/datum.
5. Konfigurerbara förväntade insättningar: lön, överföringar, andra återkommande händelser. De markeras prognos tills transaktionen har verifierats.
6. Gemensamt webbgränssnitt, mobilanpassat, egen inloggning för båda, filtrering på kräver åtgärd / planerad / autogiro / alla, samt datumfilter.
7. Notiser vid förfallande ej godkänd faktura, prognos under miniminivå, gammal synk och importerfel. Frivillig Home Assistant/Telegram-integration (notiser utan belopp/personuppgifter som standard).
8. Tydligt om data är bankbekräftad, manuellt angiven eller modellskattad; synktid och osäkerhetsmarkering.

## Datakällor
A. SEB:s inloggade webb: eventuell användarinitierad browser extension som samlar synliga fakturarader, bankens kommande betalningar, autogiro och saldo. Detta är en PLAN, inte testad möjlighet. Kontrollera SEB:s villkor och faktiska fält först. Normal BankID-inloggning utförs av användaren, inte programmet. Extension får aldrig samla BankID-uppgifter, cookies, sessionstokens, autentiseringsheaders eller lösenord, och får inte kringgå bankens säkerhet. Ingen headless oövervakad bankinloggning. Minsta möjliga host permissions och explicit exportförhandsgranskning.
B. Manuell import av faktura-PDF/CSV eller formulär när A inte är tillåten/fungerar. Lokala fakturor behandlas som känsliga personuppgifter.
C. För saldo och transaktioner: undersök separat licensierad Open Banking-leverantör. Ingen återanvändning av Zlantars eller annan apps refresh/access tokens. API-access till inkomna obetalda privat-e-fakturor hos SEB/Nordea är INTE verifierad och får inte antas finnas.
D. Autogiro: prioritera bankbekräftade kommande poster; annars från avsändare; annars uppskattning utifrån återkommande mönster. Om varken belopp eller datum går att fastställa, visa okänt och varna för osäker prognos.
E. Bankbetalningar: verifiera vad som visas för den inloggade och gemensamma kontohavaren innan integrationsdesign spikas. En e-faktura och dess schemalagda betalning räknas som EN framtida utbetalning.

## Statusmodell
Faktura: ny, kräver godkännande, hanterad, makulerad, okänd.
Betalning: ej planerad, planerad bankbekräftad, genomförd bankverifierad, avvisad, okänd.
Autogiro: bankbekräftad kommande, uppskattad kommande, utförd, okänd.
Källsäkerhet: bankbekräftad / manuell / prognos. Manuell markering 'betald' är INTE lika med verifierad bankbetalning.
Poster lagrar source_id, source_external_id om möjligt, observed_at, import_batch, confidence, raw_fingerprint, expected_date, actual_date och ändringshistorik. Deduplicera konservativt efter stabilt ID eller avsändare+OCR/referens+belopp+datum och flagga osäkra matchningar. Betalning utanför SEB:s ordinarie e-fakturaflöde kan lämna originalfakturan obearbetad; markera risk för dubbelbetalning.

## Prognos
Starta vid senaste bankverifierade saldo med tidstämpel. Summera för varje kalenderdag väntade in- och utbetalningar i tre vyer: bekräftade poster, förväntade med uppskattningar och försiktigt scenario. Inkomster räknas inte som säkra förrän verifierade; återkommande kostnader ges sannolika datum/beloppsintervall. Hantera osäkerhet kring helgdag/bankdag uttryckligen. Ingen dubblering av e-faktura + planerad betalning.
Visa dagliga saldo-punkter, lägsta prognossaldo och första dagen saldo understiger konfigurerad säkerhetsbuffert, t.ex. 5 000 SEK. Föreslå 'fyll på minst X kr före Y' baserat på scenario och reserver. Märk prognosen som ungefärlig om kommande autogiro saknas. Ändrade och makulerade planerade betalningar ska uppdatera prognosen efter ny synk; gamla utdrag får inte användas som om de vore aktuella.

## UI
Startsida: fyra nyckeltal: aktuellt verifierat saldo + synktid, lägsta 30-dagarsprognos, nästa riskdatum, antal/belopp fakturor som kräver åtgärd.
Diagram: prognossaldo dag för dag, horisontell buffertlinje, säkra respektive uppskattade händelser. Klick på en dag ger alla händelser den dagen.
Tabell: Avsändare, belopp, förfallodatum, status, bankens betalningsstatus, datakälla, verifieringsdatum; filter kräver åtgärd / schemalagda / autogiron / alla. Valfri visning av säker lokal fakturakopia.
Sektion: synkstatus, otillgängliga fält, bankintegrationens status, öppna varningar och manuella korrigeringar. Alla mockupbelopp måste märkas testdata.
Inga knappar som utger sig för att godkänna bankbetalningar; erbjud bara 'gå till banken' på säkert sätt.

## Tekniskt förslag
Self-hosted LXC på Proxmox i lokala nätet. Python FastAPI backend, SQLite för MVP med schemamigreringar, enkel mobilvänlig frontend. HTTPS, autentisering med två hushållskonton, säker sessionshantering och åtkomst bara LAN/VPN (ingen publik exponering). API: GET /api/overview, /api/invoices, /api/events, /api/forecast?days=30; POST /api/import/preview och /api/import/commit med idempotens och validering. Begränsa CORS, CSRF-skydd där relevant, rate limit och loggredaktion.
Tabeller: Household, User, Account, BalanceSnapshot, Invoice, Payment, DirectDebit, ForecastEvent, ImportBatch, Source, ForecastRule, AuditEvent, Notification.
Separera bekräftade råobservationer från härledda prognoshändelser. Krypterade backuper, versionsstyrda migrationer, minimala behörigheter, inga bankuppgifter i källkod, .env eller fakturafiler i Git. Dokumentera återläsning och offline-läge.

## Leverans i etapper
0. Undersök praktiskt på SEB:s webb vilka uppgifter som visas på e-fakturor, kommande betalningar, autogiron och saldon; dokumentera tillgängligt / oklart / saknas. Kontrollera vad bankens villkor tillåter. Ingen kod som loggar in eller automatiserar banken innan dess.
1. Bygg lokal panel med syntetiska exempeldata + manuell import, komplett status-/prognosmotor; test för dubblering, lågt saldo, inaktuella uppgifter, osäker prognos och ändrade betalningar.
2. Användarinitierad browser extension för SEB om tillåtet och tekniskt möjligt: exporterad data ska förhandsgranskas, godkännas och skickas till intranätet. Inga auth-hemligheter.
3. Valfri laglig Open Banking-läsintegration för saldo/transaktioner genom auktoriserad aggregator, om tillgänglig och ekonomiskt försvarbar.
4. Valfria Nordea-fält/adaptrar och notifieringar.
5. Eventuell bankbetalningsintegration först om full livscykel/status av original-e-faktura stöds; annars håll betalning i banken.

## Risker och öppna frågor
- SEB:s exakta framtida autogirobelopp/datum kan saknas och är inte verifierade.
- Ej verifierat om alla kontohavare ser samma bankbekräftade kommande betalningar.
- Ett webbläsartillägg kan vara otillåtet enligt bankvillkoren eller gå sönder vid ändring av bankens UI.
- Open Banking ger inte verifierad åtkomst till inkomna privat-e-fakturor.
- Efter sjukdom eller dödsfall löser panelen inte bankbehörighet, avtal eller inkomstbortfall; separat buffert/fullmakt/efterlevandeplan behövs.
- Känslig ekonomi måste skyddas; läckage via browser logs, notifieringar och backups måste förebyggas.
- Skrivskyddad MVP, inga automatiska banktransaktioner eller dolda inloggningar.
