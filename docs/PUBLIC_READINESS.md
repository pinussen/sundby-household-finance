# Granskning inför offentlig publicering

**Status: inte godkänd för publicering.** Detta är en arbetschecklista, inte en
säkerhetscertifiering, licens eller ett beslut att ändra repots synlighet.
Det befintliga repot behålls. Ingen historikomskrivning, driftsättning eller
åtkomst till produktionsdatabasen ingår i denna granskning.

Utgångspunkt 2026-12-12: `origin/main` på `692d3b6`, panel 0.10.0, Edge 0.9.2 och
migration 0015. Förbättringar förbereds på `public-readiness`. Nya commits efter
detta granskningsläge behöver granskas separat. Privat evidens och råa
scannerresultat ska ligga utanför repot; kopiera inte hemligheter, personuppgifter
eller verkliga ekonomiska underlag till denna checklista.

## Grindar före ett separat publiceringsbeslut

- **Historik:** inventera samtliga remote-brancher, taggar, PR-referenser och hela
  nåbara Git-historiken, inklusive borttagna filer, binärer, commitmeddelanden,
  författare och committer. Redovisa lokala/stale refs separat. Historik som inte
  går att nå genom tillgängliga gränssnitt får inte beskrivas som kontrollerad.
- **Metadata:** verifiera både author- och committer-adresser. E-postpolicygrinden
  nedan ersätter inte samtycke till offentliga namn. Ändrad Git-konfiguration
  påverkar bara nya commits. Befintliga avvikelser kvarstår utan ett separat beslut.
- **Data:** skanna historiska blobbar efter hemligheter och person-/ekonomidata.
  Granska träffar manuellt; syntetiska fixtures ger falska positiva, och en tom
  hemlighetsskanning bevisar inte att data är syntetiska. Verkliga maskerande
  exporter, kontosuffix och osaltade hashvärden är inte publika fixtures.
- **GitHub-innehåll:** granska PR-diskussioner/reviews, issues, releaser, CI-loggar
  och artefakter. Redovisa utgångna, raderade eller otillgängliga loggar/artefakter
  som täckningsluckor. Att rensa ett filträd rensar inte dessa andra ytor.
- **Applikationssäkerhet:** personlig autentisering, sessioner, CSRF/origin,
  importgränser, filrättigheter, bankmedgivanden, nycklar, callback-validering och
  skydd mot känslig loggning. Tilläggets avläsningsbehörigheter, destinationskontroll
  och nyckellagring behöver egen granskning. Lokalt AI-stöd är en separat
  förtroendegräns och ska inte utan vidare få lämna privata nätet.
- **Beroenden och licens:** granska upplösta versioner, kända sårbarheter,
  transitive beroenden, paketerade komponenter och licensvillkor. Inget
  open-source-licensval görs åt repoägaren. Offentlig läsrätt är inte i sig en
  licens att återanvända koden. PDF-motorns licensvillkor måste ingå i beslutet.
- **CI:** minsta behörigheter, inga bank-/drifthemligheter, betrodda actions och
  isolerade syntetiska prov. Ett grönt testresultat är inte en integritetsgranskning.
- **Tester:** Python med SQLite och en ny isolerad PostgreSQL-kluster, Edge,
  panelens JavaScript-tester och lokala OCR-prov. Redovisa misslyckanden och
  överhoppade tester explicit. JavaScript-tester utan en riktig webbläsare är inte
  ett end-to-end-prov av bankens produktionsgränssnitt.
- **Slutbeslut:** ägaren godkänner hanteringen av kvarvarande fynd och licens,
  varefter en separat uttrycklig instruktion krävs för eventuell publicering.

## Läsande e-postpolicykontroll

`scripts/check_public_metadata.py` läser råa commitheaders och ändrar inga refs,
filer eller identiteter. Utdata innehåller commit-ID och felkategori, inte namn,
adresser eller commitmeddelanden. Godkända adresser är GitHubs användar-noreply
samt `noreply@github.com` för GitHubs web-flow.

```sh
# Alla lokalt tillgängliga refs; hämta först de remote-refs som ska granskas.
python3 scripts/check_public_metadata.py --all

# Nya commits på en förbättringsgren (tomt urval ger ofullständig kontroll).
python3 scripts/check_public_metadata.py --range origin/main..HEAD
```

Exit 0 = valda commits följer e-postpolicyn, 1 = avvikelser, 2 = kontrollen är
ofullständig. Shallow-/partial-kloner, promisor-konfiguration och tomt urval avvisas.
Objektläsning får inte utlösa en lazy fetch som skriver nya objekt. Den här grinden granskar inte
namn, filinnehåll, hemligheter, PR-data eller driftdata. Den skriver inte om
historiken och lägger inte till `.mailmap` som ett skenbart saneringssteg.

## Säker hantering av fynd

Rapportera en neutral kategori, fil/sökväg, commit-ID, svårighetsgrad och åtgärd.
Återge aldrig själva den känsliga strängen. Om en riktig hemlighet identifieras
behövs separat auktoriserad återkallelse/rotation; att ta bort en fil gör inte en
nyckel säker. Historiksanering, borttagning av GitHub-innehåll eller ändrad
synlighet kräver egna beslut. Bevara revisionsunderlaget privat.

## Rapportens minimiinnehåll

1. Exakta granskade refar/commit-ID:n, antal commits/blobbar och tidpunkt.
2. Verktyg och scannerregler, manuellt granskade delar samt täckningsluckor.
3. Bekräftade fynd skilda från möjliga risker/falska positiva.
4. Testkommandon, upplöst miljö, godkänt/underkänt/överhoppat per svit.
5. Förbättringar, verifiering och vad som uttryckligen inte ändrats.
6. Kvarstående publiceringshinder och beslut som repoägaren måste fatta.
