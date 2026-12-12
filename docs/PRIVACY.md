# Publik källkod och privata driftdata

Beslut 2026-11-21. **Repot ska kunna publiceras senare utan att hushållets ekonomi eller installationens hemligheter följer med.** Det förblir privat tills ett separat publiceringsbeslut fattas och historiken har granskats.

Detta dokument anger gränsen för implementation och drift. Databasgrunden har verifierats med syntetiska data. Import, personlig panelinloggning och översikt ingår i den aktuella repoetappen; dess slutliga provstatus finns i [DESIGN.md](DESIGN.md). Installationens backup, TLS och privata åtkomst behöver provas i den riktiga miljön. En förberedd VM innebär inte att de driftkraven redan är uppfyllda.

## 1. Var informationen hör hemma

Följande är generiska sökvägar och dataplaceringar, inte uppgifter om en befintlig server. Installatören väljer lokal SQLite eller separat privat PostgreSQL.

| Innehåll | Föreslagen plats | I Git? |
|---|---|---|
| Kod, schema, migrationer och generell dokumentation | `/opt/household-finance/app/` | Ja |
| Helt påhittade exempel och test-fixtures | Repo, exempelvis `tests/fixtures/synthetic/` | Ja |
| Installationens inställningar och hemligheter | `/etc/household-finance/` | Nej |
| Kontonummer, kontomappning, användare, fakturauppgifter, saldon och transaktioner | SQLite under `/var/lib/household-finance/`, eller vald privat PostgreSQL-databas | Nej |
| Privata importer/exporter och eventuella dokument | Undermappar `imports/`, `exports/`, `attachments/` i datakatalogen | Nej |
| Tillfälliga bankbilder och OCR-arbetsfiler i bildimporten | Separat privat underkatalog för bildjobb, utanför checkout och ordinarie backup | Nej |
| Tilläggets granskningsutkast, nyckelhashar, återhämtningsmetadata, omfattning och återförsökshistorik | Samma valda privata SQLite- eller PostgreSQL-databas | Nej |
| Paneladress och tilläggets råa uppladdningsnyckel | Edge-profilens lokala tilläggslagring, begränsad till betrodda tilläggskontexter | Nej |
| Lokala driftloggar | `/var/log/household-finance/` eller systemjournal med begränsad åtkomst | Nej |
| Krypterade säkerhetskopior | Separat privat backupmål utanför repot; ingen offentlig moln-/CI-artifakt | Nej |

Med SQLite lagras ekonomidata på appens lokala disk. Med separat PostgreSQL lagras databasraderna på den valda databasservern; anslutningshemligheter och lokala importfiler finns fortfarande i appens privata installation utanför kodträdet. Databasadministratörer och administratörer för respektive värdmiljö ingår därmed i installationens förtroendegräns. Repoåtkomst ska inte ge åtkomst till någon av dessa driftmiljöer.

Om en manuell filimport används sparas filen utanför Git-checkouts och molnsynkade mappar. Efter verifierad import till panelens valda databas tas den tillfälliga kopian bort enligt den valda lokala rutinen. Överföringen från Edge 0.3.0 behöver inget exportfilsteg. Radering av en fil beskrivs inte som garanterad fysisk radering av lagringsmediet.

[Bildimporten från SEB och Nordea](MOBILE_IMPORT.md) i paket 0.4.0 tolkar bilder lokalt. Jobben ligger under `image-jobs/` i den privata datakatalogen, med katalogrättighet 0700 och filrättighet 0600. Bilden kodas om till PNG utan ursprunglig metadata och filnamn; endast jobbets inloggade ägare får läsa bild, OCR-underlag och granskning. Innehållet skickas inte till externa OCR-tjänster eller loggar.

Bildjobb och OCR-arbetsfiler raderas vid bekräftad import eller avbruten granskning. Övergivna jobb förfaller efter 30 minuter och gallras vid åtkomst, uppstart och var 60:e sekund medan tjänsten körs. **Katalogen `image-jobs/` måste undantas från backup.** Gallringen är ingen garanti om fysisk radering från lagringsmediet. Strukturerade uppgifter, lokala identiteter, kvitton och förhandsgranskningar i databasen är separata privata data och försvinner inte med bildjobbet.

Bildoriginal på mobilen och eventuell synk av bildbiblioteket behöver en separat lokal rutin; panelen kan inte radera dem. Verkliga bilder och OCR-texter får inte bli underlag för externa AI-tjänster, repo-fixtures eller felrapporter. De två paketerade PNG-exemplen är helt påhittade och härleds från JSON-demot, inte från en verklig bankbild.

Driftdata ska vara tillgängliga endast för tjänsten och behörig administratör. Grundläget är privata datakataloger med rättighet 0700 och känsliga filer 0600. PostgreSQL får en separat databas och begränsad applikationsroll; appen ska inte använda serverns administratörskonto. Serveranslutningen begränsas till privat nät och verifierad TLS. Verkliga adresser, rollnamn, certifikat och lösenord dokumenteras endast privat.

Krypterad backup ska kunna återläsas utan att nyckeln ligger tillsammans med den i Git. En separat PostgreSQL-server kräver en uttrycklig databasbackup; en säkerhetskopia av app-VM:en omfattar inte automatiskt den servern. Både vald databas och privata lokala filer ska omfattas av en provad återställningsrutin. Se [driftplanen](DEPLOYMENT.md).

<a id="tillaggsnycklar-och-utkast-i-050"></a>

### Tilläggsnycklar och automatiska importer i 0.8.0

Panelen utfärdar en begränsad uppladdningsnyckel med 90 dagars giltighet. En gemensam nyckel omfattar fakturor och betalningar för samma plan, bank och källperson, med separat bevarad kontoomfattning för respektive vy. Äldre vybundna nycklar behåller sin omfattning. Nyckeln ger ingen bankåtkomst, läsrätt i panelen eller rätt att granska kvarvarande tvetydiga rader. Validerade observationer kan importeras automatiskt inom omfattningen.

Från 0.8.0 kan nya nycklar visas igen av sin personligt inloggade ägare via ett uttryckligt HTTPS-anrop med origin-/CSRF-skydd. Token har samma format som tidigare: `hf_sync_` och 43 base64url-tecken. Den härleds med HMAC-SHA-256 från en separat 256-bitars slumpmässig installationshemlighet samt nyckelpostens ID och slumpnonce. Databasen innehåller endast tokenhash, nonce/version, omfattning, namn, tider och återkallelsestatus. Installationshemligheten finns i `extension-sync.key` under den privata datakatalogen, med rättighet `0600`, aldrig i Git eller API-svar. Detta är inte kryptering av hela databasen.

En beständig kontrollpost hindrar att fel eller förlorad installationshemlighet tyst ersätts även om äldre nyckelposter har gallrats. Nyckelvisning verifierar den härledda nyckeln mot sparat hashvärde. Fel ger en neutral kod och inga hemligheter. Återhämtning/utfärdande kan då kräva återställning av den korrekta privata filen. Den valda databasen och denna fil ska ingå i samma återställningsplan. Befintliga token fortsätter att autentiseras med hashvärden utan tillgång till filen.

Äldre hashnycklar kan inte visas i efterhand. En atomisk ersättning skapar en gemensam återhämtningsbar efterföljare och spärrar den gamla; privata matchningar och utkast bevaras. Samma föregångare kan bara få en efterföljare. Hämta listan och efterföljarens nyckel om ett ersättningssvar förloras. Återkallade och utgångna nycklar visas inte som användbara hemligheter.

Edge 0.6.0 sparar endast panelorigin och rå uppladdningsnyckel per tjänst i `chrome.storage.local` med åtkomstnivån `TRUSTED_CONTEXTS`. SEB behåller `panelConnection`; Nordea och Kivra använder separata lagringsposter. Ingen fakturarad lagras där. Den injicerade sidläsaren får inte läsa lagringen. Webbläsarprofilen och dess administratörer eller säkerhetskopior ingår ändå i förtroendegränsen; lagringen ska inte beskrivas som ett krypterat nyckelvalv. Nyckeln hör inte hemma i Git, synkade anteckningar, felrapporter eller chatt. Borttagning av en anslutning i tillägget rensar dess lokala nyckel men ersätter inte återkallning i panelen.

Kivra och Nordea har egna källbundna nycklar; äldre SEB-nycklar får inga utökade rättigheter. Lästa bank- och Kivrauppgifter skickas bara till den privat konfigurerade panelen efter användarens Skicka-handling. Tillägget tillåter inte bankernas, Kivras eller BankID:s domäner som mottagande paneladress. Läsaren öppnar inga fakturalänkar/PDF:er och läser inga sessionslagringar, formulärvärden eller nätverksanrop. Kivra-fakturor har dokumentproveniens, inte konstruerat bankbevis.

Kommandevyn i 0.4.0 identifieras på exakt samma SEB-origin genom rubrik, aktiv Inrikes-flik och avgränsade kolumner. Den skickar datum, mottagartext och absoluta utbetalningsbelopp samt en fast provenienskod. Kolumnen Saldo, kontoöverskrifter och kontoinnehavare skickas inte; kontots verkliga identitet härleds inte ur dessa texter. Ett lokalt källkontoalias i kopplingen anger betalningsvyns mål. Flera synliga kvalificerade kontolistor eller ofullständigt strukturindex stoppas för att undvika kontoblandning. Banktext som ingår i transaktionens mottagarfält är privat ekonomidata och lagras enbart i den valda databasen. Rå HTML, skärmbilder och sessionslänkar hör fortsatt inte hemma i Git eller loggar.

Avlästa bankrader hålls i popupens minne under dess livslängd och överförs först efter ett uttryckligt val. Tillägget lagrar inga bankrader beständigt och skickar varken bankcookies, BankID-data, bank-URL:er eller rå sid-HTML. HTTPS-anropet innehåller endast den tillåtna observationen och panelens separata bearer-nyckel; panelcookies utelämnas. Servern validerar avläsningen, importerar entydiga nya poster, känner igen tidigare poster och sparar endast tvetydiga rader för granskning. En betalningspost är en avläst uppgift i panelen; detta initierar ingen betalning i banken.

Kvarvarande granskningsutkast ligger i den valda privata databasen och är läsbara endast genom ägarens autentiserade granskningsflöde. Högst 20 väntar per användare, varje observation är högst 256 KiB och 200 rader, och innehållet förfaller efter sju dagar. Råobservationen rensas ur utkastet vid sparning, avbrott eller utgång. Ej sparade förhandsgranskningar tas bort vid avbrott och utgång; automatiskt och manuellt importerade ekonomiposter, kvitton och permanenta matchningar har vanlig privat databaslagring. Matchningarna innehåller normaliserade ekonomifält, lokala fingeravtryck, förekomstnummer och postkopplingar. Även fingeravtryck är privat data och får aldrig användas som publika testexempel.

För säkra återförsök behålls en begränsad post med identifierare, innehållshash, tids-/radmetadata och resultatstatus. Historiken gallras när nyckeln varit utgången eller återkallad i sju dagar, det som inträffar först. Kapaciteten är begränsad till fem aktiva nycklar, 25 behållna nyckelposter och 1 000 utkast-/återförsöksposter per användare. Högst 30 autentiserade uppladdningsförsök per minut och nyckel tillåts. Gallring sker vid start, regelbundet medan tjänsten körs och vid relevanta skrivoperationer; den lovar ingen fysisk radering från lagringsmediet.

Återkallning stoppar nya uppladdningar och automatiska importer men raderar inte redan sparade ekonomiposter, matchningar eller mottagna utkast. Panelutloggning, lösenordsbyte och omstart återkallar inte den separata nyckeln. Databasbackup innehåller också matchningar, utkast, nyckelhashar, återhämtningsmetadata och återförsökshistorik; rensning i den aktiva databasen raderar inte äldre backups eller snapshots. Bestäm deras lagringstid och gallring separat. Efter återläsning behöver tidigare återkallelser kontrolleras innan överföringen öppnas igen. Se [driftplanens backupavsnitt](DEPLOYMENT.md#backup-och-återläsning).

## 2. Kontoidentifiering och konfiguration

- Appen tilldelar ett internt konto-ID. Mappningen till faktiskt bankkonto lagras bara i den valda privata databasen eller installationens privata konfiguration.
- Fixtures använder oberoende påhittade ID:n som `account-demo-1`. Verkliga sista kontosiffror, personliga kontonamn eller en osaltad kontonummerhash får inte användas för att skapa publika exempel.
- `.env.example` och konfigurationsexempel får enbart innehålla generiska sökvägar och tomma/uppenbart påhittade värden. Inga riktiga värdar, IP-adresser, e-postadresser, bankkonton eller användar-ID:n från installationen kopieras in.
- Alla runtimevägar ska vara konfigurerbara och som standard ligga utanför kodträdet. Appen ska vid drift med verkliga data stoppa start/import om SQLite-fil, anslutningsfil, importer, dokument, loggar eller backupmål hamnar inne i checkouten. Kontrollen ska använda upplösta sökvägar så att symboliska länkar inte kringgår avgränsningen. En separat PostgreSQL-databas ska också vara privat driftlagring; dess dumpfiler får aldrig bli repo- eller CI-artifakter.
- Databasval och anslutning konfigureras med `HOUSEHOLD_FINANCE_DATA_DIR` och vid behov `HOUSEHOLD_FINANCE_DATABASE_URL` eller `HOUSEHOLD_FINANCE_DATABASE_URL_FILE`. Den senare läser anslutningen från en privat fil utanför checkouten. Verkliga värden hör inte hemma i exempel, kommandoutskrifter eller loggar. Se [DATABASE.md](DATABASE.md).
- Arbetskopian för kod kan vara skrivskyddad för apptjänsten. Uppdatering av kod ska aldrig innebära kopiering av driftdata in i repot.

## 3. Vad som aldrig blir exempeldata

En maskerad bankbild eller export kan fortfarande avslöja verkliga belopp, datum, mottagare och referenser. Sådant underlag stannar lokalt även när kontonumret har dolts. Tekniska fältnamn och en allmän beskrivning av sidans struktur kan dokumenteras; alla exempelvärden och bilder i repot skapas helt syntetiskt.

Samma gräns gäller kodassistenter, felrapporter, PR-kommentarer, issues, CI-loggar, skärmbilder, releases och test-artifakter. CI får bara syntetiska fixtures och behöver ingen bank- eller driftåtkomst. Ett privat repo är inte ett godkänt förvar för verklig hushållsdata.

Bankcookies, BankID-data och webbläsarens autentiseringsheaders/sessionsdata ska inte samlas in. Enable Banking-integrationen är ett separat, uttryckligen auktoriserat API-flöde: dess sessionsidentifierare, medgivandets giltighet och kontokopplingar sparas i privat runtime, aldrig i Git eller publika loggar. Se [ENABLE_BANKING.md](ENABLE_BANKING.md). Panelens egna lösenordshashar, sessionsuppgifter och uppladdningsnycklar är separata från bankens autentisering. Lösenordshasharna ligger i en privat användarfil; inloggade sessioner finns i tjänstens minne och avslutas vid omstart. Uppladdningsnycklar hanteras enligt avsnittet ovan. Inga förvalda lösenord, nycklar eller användarfiler läggs i Git.

## 4. Loggar och fel

Normala loggar får innehålla operation, resultat, antal poster, tidsåtgång och ett internt import-ID. De ska inte innehålla rå payload, kontonummer, OCR, fakturainnehåll, verkliga belopp, autentiseringsuppgifter eller sessionslänkar. Felmeddelanden får inte råka återge hela felande posten.

Samma regel gäller reverse proxy, nätverksdiagnostik och webbläsarens felrapporter för synken. Logga inte `Authorization`, råa uppladdningsrader eller svar från utfärdande, nyckelvisning eller ersättning som innehåller en uppladdningsnyckel. Appens loggskydd ersätter inte installationens loggkonfiguration.

Paket 0.2.1 blockerar appens råa SQLAlchemy engine-/pooldiagnostik även när loggnivån sätts till DEBUG. Skyddet omfattar både resultat-rader och poolens undantagstexter; enbart dolda SQL-parametrar räcker inte. Neutrala felkoder och annan apploggning finns kvar. Se [databasloggning](DATABASE.md#databasloggning) för gränsen mot installationens och databasserverns loggkonfiguration.

Privata revisionsuppgifter som behövs för hushållets granskning sparas i den valda privata databasen med samma åtkomstskydd som övriga ekonomidata. De skickas inte till GitHub eller en extern loggtjänst.

## 5. Skydd i repot och inför publicering

`.gitignore` utesluter kända typer av driftdata, databassidofiler, lokala konfigurationer, exporter, loggar, säkerhetskopior och browserdiagnostik. Det minskar misstag men granskar inte innehåll och påverkar inte redan spårade filer eller äldre commits. Se [Gits dokumentation](https://git-scm.com/docs/gitignore).

Före varje commit granskas exakt diff och filnamn. Endast avsedda filer läggs till. Automatiserad hemlighetsskanning är ett komplement; den kan inte bevisa att en bankexport eller ett verkligt fakturabelopp är ofarligt.

Använd publiceringslämplig Git-identitet och `noreply` för nya commits. En ändrad inställning ändrar inte äldre commitmetadata; se [GitHubs dokumentation om commitadress](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address).

### Faktisk kontroll 2026-11-21

De två befintliga committernas filträd granskades: endast dokumentation och `.gitignore` fanns. Ingen verklig bankexport, kontonummerfil, faktura eller autentiseringshemlighet identifierades i de granskade texterna. Exempelbeloppen är syntetiska. Detta är en avgränsad innehållsgranskning, inte en garanti för alla framtida ändringar.

### Auktoriserad metadata-sanering 2026-11-21

Efter användarens uttryckliga godkännande skrevs den dåvarande linjära kedjan om. De tre historiska versionerna behåller respektive filträd, commitmeddelande och datum. Author och committer använder nu offentlig repoidentitet med GitHub `noreply`; föräldralänkarna pekar på de omskrivna versionerna. Ett efterföljande dokumentationscommit uppdaterar denna status och miljöplanen.

Inga gamla e-postadresser eller länkar till gamla commitobjekt återges i dokumentationen. Endast `main` fanns som gren och inga taggar eller pull requests hade identifierats före omskrivningen. Referensen uppdaterades med kontroll av förväntat gammalt SHA. Repot förblir privat och inga globala Git-/kontoinställningar ändras.

**Saneringens gräns:** detta sanerar den aktiva historiken. GitHub beskriver att äldre objekt kan finnas kvar via ursprungliga SHA, cache, forks, pull requests och kloner efter en omskrivning. Ingen garanti om radering ur GitHubs lagring ges. Sådana rester måste hanteras separat före publicering, exempelvis genom verifierad rensning eller en separat granskad publiceringsrepository. [GitHubs dokumentation om borttagning ur historik](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).

Fortsatt utveckling ska använda en ny klon. Äldre kloner ska inte mergeas/pushas tillbaka; behåll eventuella oincheckade ändringar privat och flytta bara granskade filändringar till den nya klonen.

När publicering blir aktuell omfattar granskningen alla dåvarande grenar/taggar och nåbar historik, borttagna filer, commitmeddelanden, metadata samt eventuella issues, releases och CI-artifakter. Ett rent aktuellt filträd räcker inte ensamt.


### Ny publiceringsgranskning 2026-12-12

2026-11-21 års kontroll och metadata-sanering ovan är historiskt avgränsade. De
intygar inte innehållet eller identiteterna i senare commits. Aktuell process och
minimikrav finns i [PUBLIC_READINESS.md](PUBLIC_READINESS.md). Metadatafel i
befintliga commits kan identifieras utan att privata adresser återges, men
åtgärdas inte av en ändrad standardidentitet eller av `.mailmap`. Ingen ny
historikomskrivning eller ändrad synlighet ingår i granskningsuppdraget.
# Privacy and data placement

Treat the checkout, Git history, CI logs and artifacts as potentially public. Only source, generic schemas/documentation and wholly invented demo/test data belong here.

Actual account numbers and aliases, household identities, invoices, OCR references, balances, transactions, imports, database files, secrets, logs and backups belong only in the installation's private runtime locations or its separately hosted private PostgreSQL instance. Masked or redacted real exports and screenshots remain private; do not commit them or upload them to issues, CI, reviews or external AI tools. See `.gitignore` for defense-in-depth only: it cannot sanitize already tracked content.

Never include bank cookies, tokens, BankID material, raw bank-page HTML, HAR captures or session URLs in output or artifacts. Use independently invented demo identifiers; a real account suffix or unsalted account-number hash is not a synthetic identifier. Do not mix the bundled demo with an actual household installation.

For source-history review and the staged remediation procedure, see [HISTORY_REMEDIATION_PLAN.md](HISTORY_REMEDIATION_PLAN.md). No public-release or history-rewrite authorization is implied by this document.
