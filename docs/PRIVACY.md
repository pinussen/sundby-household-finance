# Publik källkod och privata driftdata

Beslut 2026-11-21. **Repot ska kunna publiceras senare utan att hushållets ekonomi eller installationens hemligheter följer med.** Det förblir privat tills ett separat publiceringsbeslut fattas och historiken har granskats.

Detta dokument anger gränsen för kommande implementation. VM:en och appen är ännu inte skapade; kataloger, behörighetskontroller och loggredaktion nedan är krav, inte redan fungerande skydd.

## 1. Var informationen hör hemma

Följande är generiska föreslagna VM-sökvägar, inte uppgifter om en befintlig server.

| Innehåll | Föreslagen plats | I Git? |
|---|---|---|
| Kod, schema, migrationer och generell dokumentation | `/opt/household-finance/app/` | Ja |
| Helt påhittade exempel och test-fixtures | Repo, exempelvis `tests/fixtures/synthetic/` | Ja |
| Installationens inställningar och hemligheter | `/etc/household-finance/` | Nej |
| Kontonummer, kontomappning, användare, fakturauppgifter, saldon och transaktioner | Databas under `/var/lib/household-finance/` | Nej |
| Privata importer/exporter och eventuella dokument | Undermappar `imports/`, `exports/`, `attachments/` i datakatalogen | Nej |
| Lokala driftloggar | `/var/log/household-finance/` eller systemjournal med begränsad åtkomst | Nej |
| Krypterade säkerhetskopior | Separat privat backupmål utanför repot; ingen offentlig moln-/CI-artifakt | Nej |

Varaktig hushållsdata hanteras i VM:en. När första filbaserade browserprovet tillfälligt skapar en export på användarens dator sparas den utanför Git-checkouts och molnsynkade mappar. Efter verifierad import till VM:en tas den tillfälliga kopian bort enligt den valda lokala rutinen. Senare direkt synk kan undvika detta filsteg. Radering av en fil beskrivs inte som garanterad fysisk radering av lagringsmediet.

Driftdata ska vara tillgängliga endast för tjänsten och behörig administratör. Ett möjligt grundläge är privata datakataloger med rättighet 0700 och känsliga filer 0600; faktisk ägare/grupp anpassas till tjänstedriften. Krypterad backup ska kunna återläsas utan att nyckeln ligger tillsammans med den i Git. Ett privat backupmål utanför VM:en kan senare väljas för återställning vid VM-fel.

## 2. Kontoidentifiering och konfiguration

- Appen tilldelar ett internt konto-ID. Mappningen till faktiskt bankkonto lagras bara i VM:ens databas eller privata konfiguration.
- Fixtures använder oberoende påhittade ID:n som `account-demo-1`. Verkliga sista kontosiffror, personliga kontonamn eller en osaltad kontonummerhash får inte användas för att skapa publika exempel.
- `.env.example` och konfigurationsexempel får enbart innehålla generiska sökvägar och tomma/uppenbart påhittade värden. Inga riktiga värdar, IP-adresser, e-postadresser, bankkonton eller användar-ID:n från installationen kopieras in.
- Alla runtimevägar ska vara konfigurerbara och som standard ligga utanför kodträdet. Appen ska vid drift med verkliga data stoppa start/import om databas, importer, dokument, loggar eller backupmål hamnar inne i checkouten. Kontrollen ska använda upplösta sökvägar så att symboliska länkar inte kringgår avgränsningen.
- Arbetskopian för kod kan vara skrivskyddad för apptjänsten. Uppdatering av kod ska aldrig innebära kopiering av driftdata in i repot.

## 3. Vad som aldrig blir exempeldata

En maskerad bankbild eller export kan fortfarande avslöja verkliga belopp, datum, mottagare och referenser. Sådant underlag stannar lokalt även när kontonumret har dolts. Tekniska fältnamn och en allmän beskrivning av sidans struktur kan dokumenteras; alla exempelvärden och bilder i repot skapas helt syntetiskt.

Samma gräns gäller kodassistenter, felrapporter, PR-kommentarer, issues, CI-loggar, skärmbilder, releases och test-artifakter. CI får bara syntetiska fixtures och behöver ingen bank- eller driftåtkomst. Ett privat repo är inte ett godkänt förvar för verklig hushållsdata.

Bankcookies, BankID-data, autentiseringsheaders och banksessioner ska inte samlas in alls. En eventuell framtida lokal importnyckel är en separat panelhemlighet och stannar i den privata installationen.

## 4. Loggar och fel

Normala loggar får innehålla operation, resultat, antal poster, tidsåtgång och ett internt import-ID. De ska inte innehålla rå payload, kontonummer, OCR, fakturainnehåll, verkliga belopp, autentiseringsuppgifter eller sessionslänkar. Felmeddelanden får inte råka återge hela felande posten.

Privata revisionsuppgifter som behövs för hushållets granskning sparas i den lokala databasen med samma åtkomstskydd som övriga ekonomidata. De skickas inte till GitHub eller en extern loggtjänst.

## 5. Skydd i repot och inför publicering

`.gitignore` utesluter kända typer av driftdata, databassidofiler, lokala konfigurationer, exporter, loggar, säkerhetskopior och browserdiagnostik. Det minskar misstag men granskar inte innehåll och påverkar inte redan spårade filer eller äldre commits. Se [Gits dokumentation](https://git-scm.com/docs/gitignore).

Före varje commit granskas exakt diff och filnamn. Endast avsedda filer läggs till. Framtida automatiserad hemlighetsskanning är ett komplement; den kan inte bevisa att en bankexport eller ett verkligt fakturabelopp är ofarligt.

Använd publiceringslämplig Git-identitet och `noreply` för nya commits. En ändrad inställning ändrar inte äldre commitmetadata; se [GitHubs dokumentation om commitadress](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address).

### Faktisk kontroll 2026-11-21

De två befintliga committernas filträd granskades: endast dokumentation och `.gitignore` fanns. Ingen verklig bankexport, kontonummerfil, faktura eller autentiseringshemlighet identifierades i de granskade texterna. Exempelbeloppen är syntetiska. Detta är en avgränsad innehållsgranskning, inte en garanti för alla framtida ändringar.

### Auktoriserad metadata-sanering 2026-11-21

Efter användarens uttryckliga godkännande skrevs den dåvarande linjära kedjan om. De tre historiska versionerna behåller respektive filträd, commitmeddelande och datum. Author och committer använder nu offentlig repoidentitet med GitHub `noreply`; föräldralänkarna pekar på de omskrivna versionerna. Ett efterföljande dokumentationscommit uppdaterar denna status och miljöplanen.

Inga gamla e-postadresser eller länkar till gamla commitobjekt återges i dokumentationen. Endast `main` fanns som gren och inga taggar eller pull requests hade identifierats före omskrivningen. Referensen uppdaterades med kontroll av förväntat gammalt SHA. Repot förblir privat och inga globala Git-/kontoinställningar ändras.

**Saneringens gräns:** detta sanerar den aktiva historiken. GitHub beskriver att äldre objekt kan finnas kvar via ursprungliga SHA, cache, forks, pull requests och kloner efter en omskrivning. Ingen garanti om radering ur GitHubs lagring ges. Sådana rester måste hanteras separat före publicering, exempelvis genom verifierad rensning eller en separat granskad publiceringsrepository. [GitHubs dokumentation om borttagning ur historik](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).

Fortsatt utveckling ska använda en ny klon. Äldre kloner ska inte mergeas/pushas tillbaka; behåll eventuella oincheckade ändringar privat och flytta bara granskade filändringar till den nya klonen.

När publicering blir aktuell omfattar granskningen alla dåvarande grenar/taggar och nåbar historik, borttagna filer, commitmeddelanden, metadata samt eventuella issues, releases och CI-artifakter. Ett rent aktuellt filträd räcker inte ensamt.
