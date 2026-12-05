# Generiska driftmallar

Mallarna är avsedda för den som utför driftsättningen. De skapar inte användare, installerar inte paket, ändrar inte brandvägg och öppnar inte någon port i den befintliga miljön.

- [household-finance.service.example](household-finance.service.example) kör paketets webbkommando som en separat tjänsteanvändare, med en worker och en loopback-port. Exempelsökvägarna motsvarar [driftplanen](../docs/DEPLOYMENT.md). Tjänsteanvändaren och den privata konfigurationen ska finnas före start.
- [Caddyfile.example](Caddyfile.example) visar privat HTTPS framför samma loopback-port. Exempelvärdnamnet fungerar inte som installationsadress; byt det i den privata kopian och sätt samma origin i appkonfigurationen. Med `tls internal` behöver klienterna lita på installationens Caddy-CA.

`app.env` kan utgå från [`.env.example`](../.env.example), men verkliga uppgifter hålls utanför Git. Systemd-mallen använder `/var/lib/household-finance` som tillåten skrivplats. Om en annan datakatalog väljs måste tjänstens `StateDirectory`/`ReadWritePaths` och appens inställning stämma överens. Lägg användarfilen i den privata datakatalogen eller en separat privat plats som appen kan läsa.

Förbered schema med migreringsbehörighet före webbtjänstens start. Den vanliga PostgreSQL-rollen behöver åtkomst till appens data men behöver inte vara serveradministratör. Tjänsten skapar inga PostgreSQL-roller eller databaser.

En backup av app-VM:n omfattar inte automatiskt en separat PostgreSQL-server. Dokumentera riktiga backupmål, certifikat, nycklar och provad återläsning i den privata driftmiljön, inte i en anpassad mall i repot.

Mallarnas syntax och avsikt bygger på [systemds körmiljöinställningar](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html), [Caddys reverse proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) och [Caddys TLS-inställningar](https://caddyserver.com/docs/caddyfile/directives/tls). Den verkliga installationens tjänststart, TLS och åtkomst verifieras av driftansvarig.


## Automatisk SEB-synk via Enable Banking

De nya mallarna är **inte aktiverade automatiskt**. De använder samma privata
datakatalog, DB-konfiguration och tjänsteanvändare som panelen. Anpassa
EnvironmentFile och sökvägar efter installationen. Lägg
ENABLE_BANKING_APPLICATION_ID och ENABLE_BANKING_KEY_FILE i den privata
tjänstekonfigurationen. Nyckeln behöver läsrättighet för tjänsteanvändaren,
inte skrivrättighet.

Kör connect lokalt som tjänsteanvändaren med samma miljö som webbappen;
den begär nu både saldo- och transaktionsåtkomst (alternativt
connect --transactions-only). BankID/medgivande kräver användaren.
accounts listar privata pseudonyma kontoalias och eventuell maskerad
fyrasiffrig ändelse, enbart i en interaktiv terminal. Bind endast ett
verifierat bankkonto till rätt lokal räkningsplan med
bind-balance --account ALIAS --plan PLANALIAS --confirm. Kortkonton får inte
vara prognosens startsaldo. Utan uttrycklig bindning importeras enbart
Spending-transaktioner; inga saldon placeras på en plan.

Prova sync manuellt med tjänstens miljö innan timern aktiveras.
Den första körningen hämtar 90 dagars bokförda transaktioner; senare
körningar fortsätter från föregående lyckade datum minus sju dagar.
Anpassa vid behov --initial-days och --overlap-days. Stabil transaktions-ID
gör överlappningen idempotent. Saldo hämtas endast för bundna konton och
typerna CLBD/ITBD respektive CLAV/ITAV hålls åtskilda. Äldre odaterade
saldon och motstridiga värden används inte. Saldo importeras via den vanliga
kontrollerade importmodellen; transaktioner går till Spending (inte
automatiskt matchning mot betalda fakturor).

När manuell synk fungerar, installera service- och timermallarna under
/etc/systemd/system utan .example och aktivera timern. Standard två
körningar per dygn, lokal systemtid. Status visar medgivandets slutdatum
och senaste helt lyckade synk; fel stoppar körningen med neutral felkod
och checkpoint flyttas inte. Förnyelse av medgivande är manuell.
Kontrollera leverantörens tillåtna intervall för bakgrundsåtkomst innan
ändring av schemat. Inga kontonummer, saldo, transaktionsuppgifter eller
API-nycklar skrivs ut av den schemalagda synken.


### Förhandsgranska avstämning av fakturor

Med redan anslutet och uttryckligen bundet bankkonto:
household-finance-banking reconcile --plan PLANALIAS
läser de senaste 90 dagarnas bokförda transaktioner på just det kontot.
Kommandot visar antal matchade betalningar/fakturor, redan importerade,
osäkra, ej matchade och inkommande. Ingen ändring av ekonomidata eller
checkpoint. Referenser används endast om remitteringsfältet innehåller en
entydig komplett sifferreferens, inte ett godtyckligt textfragment.

När förhandsgranskningen har verifierats lokalt kan --prepare spara en
privat, revisionsbunden importförhandsgranskning. Granska den lokalt före
reconcile-commit PREVIEW_ID. Den förfaller efter 30 minuter; ändrad
importrevision gör den inaktuell. Bara unika fullständiga matchningar
importeras. Osäkra matchningar ändrar aldrig fakturastatus. Samma bokförda
transaktion har stabil identitet och kan inte importeras på nytt.
Inget nytt schema, ingen aktivering i den schemalagda synken och ännu
ingen särskild GUI-vy för osäkra träffar.


### Flera banker

SEB behåller befintlig session, kontoalias, bindningar och checkpoint i
ursprunglig privat fil. Nordea har en separat privat sessionskatalog.
Anslut en bank i taget i interaktiv terminal:
    household-finance-banking --bank nordea connect
    household-finance-banking --bank nordea status
    household-finance-banking --bank nordea accounts
Ange --bank före underkommandot även för bind-balance, fetch och reconcile.
Utan --bank används SEB för dessa kommandon. sync utan --bank kör alla
sparade bankanslutningar, med separat resultat/checkpoint per bank.
En utgången session hindrar inte den andra bankens synk. Ett fel
ger fortfarande exitkod 1 så systemd kan signalera det.
En lokal räkningsplan kan inte vara saldobunden till två olika bankkonton.
Nya konton återstartar bankens 90-dagars initiala historikimport; stabila
identiteter gör tidigare poster idempotenta. Ingen databasändring behövs.
Detta steg hanterar en personlig session per bank; flera kontoinnehavare
på samma bank och administration i GUI kräver ytterligare utveckling.
Nordea behöver verkligt BankID- och importprov innan funktionen anses verifierad.

### Avstämning i panelen
Fliken Avstämning använder den valda räkningsplanens explicita kontokoppling och hämtar bokförda transaktioner på begäran. Granskaren väljer enskilda förslag eller manuella kandidater; ingenting är förvalt. Omarkerade rader hoppas över endast för aktuell granskning. Förhandsgranskning och godkännande använder samma banklås som CLI-synken och en användarbunden, revisionskontrollerad importförhandsgranskning. Ingen extern betalning initieras. Begränsat till 500 lästa transaktioner och 25 kandidater per rad; välj kortare period vid behov. Automatisk avstämning och bestående avvisningsregler återstår.

### American Express CSV
Under Utgifter väljer du en svensk aktivitets-CSV, bekräftar datumordning och tecken samt granskar bokförda poster innan import. Äldre perioder och överlappande CSV-filer stöds när format, kortidentitet och referenser är desamma. Identiska referenser per kort är idempotenta; ändrade uppgifter för samma referens avvisar hela importen. En fil per kort, max 1000 rader / 2 MiB. Råfil, kortmedlemmens namn, råa referenser och adressfält lagras inte. Okända krediter kräver manuell klassificering; importerade Amex-poster går till Utgifter, inte fakturaavstämning. Fakturans PDF eller andra CSV-format stöds inte ännu. Datumfältet är exportens datum, inte ett oberoende verifierat bokföringsdatum. Ingen databasmigrering.

### Amex PDF och CSV – gemensamma källor
Panelens Utgifter → Importera American Express stöder svensk tvåkolumns-PDF och aktivitets-CSV. PDF granskar fakturans aritmetik och summan av samtliga köprader/inbetalningar innan import; huvud- och extrakort skiljs genom maskerat kortnummer. PDF-transaktioner kan matchas mot CSV med samma belopp, mottagare och transaktions- eller processdatum, oavsett ordning. Källa/referens och observerade fält sparas separat från en gemensam utgift. Osäkra överlapp (exempelvis olika mottagarnamn och samma belopp inom en vecka) stoppar hela filen; manuell länkning av sådana konflikter återstår. Användaren kan välja att även lägga fakturan i den valda räkningsplanen. Källobservationer sammanförs i prognosen när OCR/avsändare och belopp stämmer eller en entydig Amex-faktura från bank och PDF har samma belopp och förfallodatum. Bankens status bevaras; olika belopp/datum/referenser hanteras inte som automatiska dubbletter. Importen skickar inga bankbetalningar. Kräver migration 0009_amex_observations och installation av PyMuPDF via ordinarie releaseinstallation. Säkerhetskopiera före migration. Råfiler lagras inte. PDF-stödet avser den testade textbaserade tvåkolumnslayouten; andra layouter avvisas.

### Bankadministration i panelen
Ange `HOUSEHOLD_FINANCE_BANK_ADMINS` i webbtjänstens privata miljöfil som en kommaseparerad lista med befintliga lokala användarnamn (tom/utelämnad betyder ingen bankadministratör). Starta om webbtjänsten efter ändringen. Fliken Kopplingar innehåller bankstatus, manuell synk per bank eller alla, paus/aktivering av autosynk, saldokoppling och BankID-förnyelse. Allt använder befintligt privat banklås och läsrättigheter; inga root-kommandon. Behåll befintlig systemd-timer och kontrollera att dess ExecStart använder **samma nya release** och kommandot `household-finance-banking sync` utan bankval. Då respekterar den autosynkregeln per bank. `sync --manual` utan bankval, eller `--bank seb sync`, kör manuellt oavsett paus. Timerns exakta tider styrs fortsatt av systemd; GUI:t visar normalt 06/18, inte en avläst timerstatus. Bortkoppling av saldo lämnar historik och tidigare saldon kvar; en plan med saldohistorik får inte kopplas till ett annat verkligt konto via adminpanelen. Förnyelse använder den redan registrerade localhost-callbacken. Kopiera callback-adressen endast till panelens lösenordsfält. Max ett medgivande per bank tills flerpersonsmodell införs.

### Flytta en källa till en annan räkningsplan
Inställningar → Räkningsplaner → Flytta underlag och webbläsarkopplingar mellan planer. Välj frånplan, källa (SEB, Nordea eller Kivra) och målplan. Förhandsgranska och godkänn. Hela källans underlag utom saldo flyttas, aktiva webbläsarnycklar behåller sina token men får målplanen, matchningsminnet följer med och ursprungliga importkvitton/observationspayloads bevaras. En auditpost sparas. Flytten stoppas om exempelvis målplanen redan innehåller samma källa, flera kontoomfattningar finns, väntande granskningar finns eller avstämningar/källidentiteter inte kan hållas samman säkert. Ingen bankbetalning eller API-hämtning sker. Gamla plankopplingar för källan blockeras för nya importer tills källan eventuellt flyttas tillbaka. Kräver migration 0012 och verifierad backup före installation.

### Anropsgräns för banksynk
HTTP 429 sparas per bank med tidigaste nästa försök, minst sex timmar eller längre enligt Retry-After. Automatiska och manuella synkar och bankavstämning respekterar spärren; andra banker kan fortsätta. Tidigare sparad 429-status hanteras även efter uppgradering. Nästa försök sker via ordinarie timer eller uttrycklig manuell synk efter spärrtiden, inte en extra loop.
