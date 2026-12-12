# Köra testversionen

Den här guiden avser koden i repot. Servern, nätåtkomsten och den verkliga databasanslutningen installeras av driftansvarig. Använd först en tom testdatabas och den medföljande helt påhittade testfilen.

## 1. Installera paketet

Utgå från en ny klon av nuvarande `main` och Python 3.12 eller senare. Från repo-roten:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade 'pip==26.3.1'
python -m pip install '.[postgres]'
```

Pip-versionen ovan är granskningslägets byggverktygspinning, inte en global installation. Om den ändras ska beroendegranskningen köras om.

`postgres` lägger till PostgreSQL-drivrutinen; samma installation kan fortfarande använda SQLite. Ingen databas eller användare skapas på en extern server av paketinstallationen. Pillow för bildvalidering installeras med appen. Bildimporten och tabellrättningen i 0.4.1 använde befintligt databasschema. **Källstöd i 0.9.0 kräver migration `0006_provider_sources` (inklusive tidigare nyckelmigration)**, även vid uppdatering av en fungerande installation; se avsnittet nedan.

## 2. Välj en separat testdatakatalog

För det första lokala provet:

```sh
export HOUSEHOLD_FINANCE_DATA_DIR="$HOME/.local/share/household-finance-demo"
```

Utelämna både `HOUSEHOLD_FINANCE_DATABASE_URL` och `HOUSEHOLD_FINANCE_DATABASE_URL_FILE` för SQLite. Om något av dem redan är satt i terminalen används den anslutningen; välj därför en separat testmiljö med avsikt. Katalogen skapas privat och ska ligga utanför checkouten. Appen accepterar inte en befintlig datakatalog som är läsbar för andra användare.

## 3. Läs in den medföljande testfilen

```sh
household-finance demo-init
```

Kommandot använder paketets [household-demo.json](../src/household_finance/demo/household-demo.json). Det är en särskild demooperation för en tom appdatabas eller en tidigare initierad motsvarande demo. Den ska inte användas för att blanda testdata med ett riktigt hushåll. Upprepad demoimport ska ge samma resultat utan extra fakturor eller betalningar.

Alla värden är påhittade och testens visningsdatum är **2030-11-21**. Se [demofacit](DEMO.md) för vad du ska se. Importen gör inga bankanrop.

För att börja med **räkningsläget utan saldo**, kör i stället `household-finance demo-init --without-balance` i en ny demodatabas. Kommandot härleder underlaget från samma fil men utelämnar samlingen `balances`; ingen extra testfil behövs. Vanlig `demo-init` kan därefter lägga till saldot till samma demo. Flaggan tar inte bort ett redan importerat saldo: det försöket stoppas med `DEMO_WITHOUT_BALANCE_REQUIRES_NEW_DATABASE`, och provet behöver då en ny demodatabas.

## 4. Skapa personliga panelinloggningar

Följande namn är bara exempel:

```sh
household-finance user-set member-a
household-finance user-set member-b
```

Varje kommando frågar efter ett lösenord med minst 12 tecken i terminalen. Det finns inga förvalda lösenord i repot eller testfilen. Lösenorden lagras som saltade scrypt-hashar i en privat användarfil, som standard `users.json` under datakatalogen. Filen ska inte kopieras till repot. Båda användarna tillhör samma hushåll i denna version och har samma åtkomst till dess valda konto.

## 5. Starta webbpanelen

```sh
household-finance serve --host 127.0.0.1 --port 8000
```

Öppna `http://127.0.0.1:8000/?as_of=2030-11-21` när webbläsaren når den lokala testporten. Logga in med en av de skapade användarna. Vid körning på en annan maskin används den privata åtkomstväg som driftsättningen ordnar; loopback-adressen avser maskinen där tjänsten körs.

Visningsdatumet är viktigt för testfilens fasta datum. Den vanliga översikten använder dagens datum om inget annat valts. Ett gammalt underlag ska då ge varning, inte framstå som nyhämtat.

Webbpanelen visar vald räkningsplan eller konto, fakturastatus, kommande händelser och kända brister i underlaget. Utan saldo visas återstående utgifter per dag och ackumulerat för 30/60/90 dagar. Inkomster kvittas inte, säkert bokförda betalningar räknas inte igen och okända belopp eller uppskattningar framgår. Saldo och påfyllningsbelopp lämnas okända tills ett användbart saldo importeras; då visas saldoprognosen. Filimporten sker i två steg: välj plan och granska resultatet, bekräfta sedan samma granskning. En ändrad databasrevision kan kräva en ny granskning.

## Privat serverdrift

[DEPLOYMENT.md](DEPLOYMENT.md) beskriver dataplacering och återställning. Färdiga generiska mallar finns i [deploy/](../deploy/). Anpassade kopior av mallarna med verkliga värdnamn, adresser eller anslutningsuppgifter hör hemma i installationens privata konfiguration.

| Inställning | Användning |
|---|---|
| `HOUSEHOLD_FINANCE_DATA_DIR` | Privat lokal datakatalog, även när PostgreSQL används. |
| `HOUSEHOLD_FINANCE_DATABASE_URL_FILE` | Privat fil med PostgreSQL-URL, alternativ till URL i miljövariabel. |
| `HOUSEHOLD_FINANCE_AUTH_FILE` | Valfri separat privat användarfil i stället för standardfilen i datakatalogen. |
| `HOUSEHOLD_FINANCE_PUBLIC_ORIGIN` | Exakt adress som webbläsarna ska använda, exempelvis en privat HTTPS-adress. |
| `HOUSEHOLD_FINANCE_CODE_DIR` | Kodcheckoutens absoluta plats när paketet installeras separat. |

Använd verifierad HTTPS för åtkomst över nätet och låt en lokal reverse proxy nå appens loopback-port. Appens konfigurerade origin ska motsvara adressen i webbläsaren. Ändringsanrop skyddas av origin- och CSRF-kontroll. Detta ersätter inte brandvägg, privat åtkomst eller klienternas tillit till rätt certifikat.

Sessioner lagras i tjänstens minne. Kör **en worker** i denna version; användarna loggar in igen efter omstart. Utloggning avslutar den aktuella sessionen. Användarfil, databas och nödvändiga privata konfigurationsfiler ingår i återställningsplanen; minnessessioner behöver inte säkerhetskopieras.

Kör lokala administrationskommandon som den användare som äger installationens privata filer; i en systemtjänstinstallation är det normalt tjänsteanvändaren. Användarfilens och SQLite-filens ägare kontrolleras.

Databasschemat uppgraderas uttryckligen med `household-finance db-upgrade`, med rätt migreringsbehörighet. Start av webbtjänsten ska inte ersätta det steget. Kör inte flera migreringsprocesser samtidigt. `household-finance db-check` kontrollerar anslutningen.

<a id="panelöverföring-i-050-och-edge-020"></a>

## Tre tjänster i 0.9.0 och Edge 0.6.0

Driftansvarig uppdaterar panelpaketet till **0.9.0** i tjänstens befintliga Pythonmiljö efter konsekvent privat backup och stoppad tjänst. Behåll samma privata konfiguration, databas och `extension-sync.key`. Kör **`household-finance db-upgrade`** till **`0006_provider_sources`**, och starta sedan tjänsten. Befintliga SEB-nycklar, ekonomiposter, väntande utkast och matchningsminne bevaras. Kör inte demo-init i den riktiga installationen.

Edge uppdateras till **0.6.0** genom att byta filerna i den befintliga tilläggskatalogen och välja Reload/Uppdatera. Den befintliga SEB-kopplingen behålls. Under panelens Kopplingar kan nu Nordea respektive Kivra väljas. Spara respektive nyckel för motsvarande tjänst i samma tillägg; kopplingarna finns sedan kvar sida vid sida. Nordea/SEB använder båda vyerna, Kivra bara fakturor och inget bankkontoalias. Använd samma plan och stabila källpersonalias där observationerna ska stämmas av mot varandra.

SEB:s fakturor, kommande uppdrag och omläsning utan dubbletter är bekräftade av användaren. **Det första nya lokala provet är en öppnad Kivra-faktura eller fakturalista.** Nordea provas därefter separat. De nya läsarna kräver uttryckligt märkta fält; vid okänd layout visar tillägget neutral teknisk lässtatus. Skicka inte bank-HTML, HAR eller sessionsuppgifter. Se [läsregler och avgränsningar](EDGE_EXTENSION.md#nordea-och-kivra-i-060).

## Kopplingar och flikar i 0.8.0 och Edge 0.5.0

Driftansvarig uppdaterar panelpaketet till **0.8.0** i tjänstens befintliga Pythonmiljö efter konsekvent privat backup och stoppad tjänst. Använd samma privata konfiguration och valda databas. Kör **`household-finance db-upgrade`** till `0005_managed_sync_keys`, och starta sedan tjänsten. Migrationen bevarar befintliga nycklar, importer och matchningar i både SQLite och PostgreSQL. Kör inte demo-init i en riktig installation. Användarna loggar in igen efter omstart.

Den nya panelen har **Översikt, Räkningar, Import och Kopplingar**. Under Kopplingar visas nycklarnas namn, omfattning, giltighet, skapandetid och senaste användning. En ny gemensam nyckel fungerar för fakturor och kommande betalningar. Ersätt helst den befintliga fakturanyckeln där: plan, källperson och fakturainkorgens tidigare omfattning följer med, medan kontots lokala namn anges för betalningsvyn om det tidigare saknades. Ett befintligt icke-null kontoalias behålls; olika verkliga konton ska ligga i olika planer. Ersättningen spärrar den gamla nyckeln atomiskt. Riktigt kontonummer behövs inte i nyckelformuläret.

Nya nycklar kan hämtas igen av sin inloggade ägare. Äldre nycklar som enbart har hashvärde behöver ersättas en gång för detta stöd. Ett återförsök av samma ersättning skapar inte flera efterföljare; hämta listan och visa efterföljarens nyckel om svaret försvann. En ny nyckel behövs inte vid varje tilläggsuppdatering. Nycklar gäller fortsatt i 90 dagar; en utgången eller återkallad nyckel kan ersättas så länge dess metadata finns kvar.

Återhämtningen använder den privata filen **`extension-sync.key`** i `HOUSEHOLD_FINANCE_DATA_DIR`, skapad med rättighet `0600` när första återhämtningsbara nyckeln utfärdas. Den filen ska ingå i krypterad backup tillsammans med den valda databasen, även när PostgreSQL kör separat. En saknad, felaktig eller osäker fil ersätts inte tyst. Återställ den korrekta filen från privat backup; annars går det inte att visa eller utfärda återhämtningsbara nycklar. Befintliga giltiga uppladdningsnycklar kontrolleras fortsatt med sina hashvärden. Se [integritetsguiden](PRIVACY.md#tillaggsnycklar-och-utkast-i-050).

Byt filerna i samma tilläggskatalog till **Edge 0.5.0** och välj Reload/Uppdatera. Spara den gemensamma nyckeln i tillägget en gång. Den används sedan för båda vyerna. Om kopplingen försvinner vid en ominstallation kan samma giltiga nyckel hämtas igen under Kopplingar. Paneladressen ändras inte.

Saknad betalningsstatus visas samlat och på svenska. Tillägget kan inte bevisa att banken har laddat hela listan; det innebär inte i sig att en viss faktura saknas. En avvisad eller trunkerad läsning och riktiga konflikter visas fortsatt som något att kontrollera. Beräkningen förblir preliminär när underlag saknas.

<a id="kommande-utbetalningar-i-070-och-edge-040"></a>

### Läs kommande utbetalningar

Öppna **Kommande transaktioner · Inrikes** med en enda synlig kontolista och välj Skicka till panelen. Entydigt matchade fakturor ska visa **Inlagd för betalning** utan extra kostnad. Avgifter och lånedebiteringar utan matchande faktura räknas som egna kommande utgifter. En ny avläsning ska känna igen samma poster. Om namn/datum eller identitet inte stämmer entydigt finns bara dessa rader kvar att granska. Inkomster, saldo och bokförd historik ingår inte i läsningen.

Kodproven använder påhittade DOM-strukturer och isolerade databaser. Användaren har därefter bekräftat den verkliga SEB-kommandevyn och omläsning utan dubbletter. **Ingen VM-ändring eller bankåtkomst har utförts genom repoarbetet.** Den redan godkända fakturaimporten och HTTPS-kopplingen behöver inget nytt grundprov.

## Automatisk import i 0.6.0 och Edge 0.3.0

Detta avsnitt beskriver en tidigare uppdatering. För aktuell version används 0.9.0-stegen ovan.

Driftansvarig utför uppdateringen i den egna miljön. Efter konsekvent privat backup och stoppad tjänst installeras panelpaket 0.6.0 i tjänstens befintliga Pythonmiljö. Kör sedan följande med installationens befintliga privata konfiguration, vald databas och rätt tjänste-/migreringsbehörighet:

```sh
household-finance db-upgrade
```

Starta därefter om webbtjänsten. Migration `0004_automatic_sync` lägger till privata matchningar och importsummeringar i både SQLite och PostgreSQL; det flyttar inga data mellan motorerna. Webbtjänsten migrerar inte automatiskt. De befintliga panelanvändarna loggar in igen efter omstart. Denna guide innebär inte att uppdateringen har körts i någon verklig VM.

Tillägget behöver panelens **exakta HTTPS-origin**, till exempel `https://finance.example.invalid`, utan undersökväg. Ersätt exempeladressen i privat konfiguration. Datorn med Edge ska nå den privata adressen och lita på certifikatet; `HOUSEHOLD_FINANCE_PUBLIC_ORIGIN` ska ange samma origin. Reverse proxyn behöver vidarebefordra `Authorization` och låta appen känna igen ursprunglig HTTPS via en betrodd proxy. Den lokala HTTP-demoadressen fungerar för panelprovet men inte för tilläggets uppladdning. Se [driftplanen](DEPLOYMENT.md#automatisk-import-i-060).

**Behåll den fungerande paneladressen och kopplingsnyckeln.** Uppdatera tilläggets befintliga filer till Edge 0.3.0 och välj Uppdatera/Reload i Edge. Nycklar från 0.5.0 fungerar också efter migrationen; matchningen är inte knuten till nyckelns livslängd. [Kopplingsguiden](EDGE_EXTENSION.md) beskriver första parkopplingen när den behövs.

Efter **Skicka till panelen** importeras entydiga nya rader direkt och kända rader känns igen. Kvittot visar nya, uppdaterade, redan kända och kvar att granska. Saknad bankvaluta använder räkningsplanens valuta, för närvarande SEK. Bara tvetydiga rader kräver personlig panelinloggning, preview och sparning. En överföringsnyckel har därmed begränsad skrivrätt inom sin plan/källomfattning; den ger fortfarande ingen läsrätt eller bankbetalningsrätt. Återkallning stoppar framtida uppladdningar och automatisk import.

För 0.6.0/0.3.0 var provet automatisk import och igenkänning: samma lista igen ska visa redan kända poster och en ny faktura ska läggas till. Fakturaimporten och HTTPS-kopplingen är därefter bekräftade av användaren. I 0.7.0/0.4.0 gäller det nya lokala provet den separata kommandevyn enligt avsnittet ovan; historikläsning återstår. [Integritetsguiden](PRIVACY.md#tillaggsnycklar-och-utkast-i-050) beskriver privat lagring och gallring.

<a id="bildimport-i-paket-040"></a>

## Bildimport i paket 0.4.1

Bildpanelen har en bildväljare för **SEB och Nordea**, med fakturor, betalningar, autogirodragningar, bokförda transaktioner och saldo. Välj lokal plan, bank, källperson och vy. För andra vyer än fakturor behövs också ett lokalt källkontoalias. En PNG/JPEG per jobb, högst 8 MiB, 16 miljoner pixlar och 8 192 pixlar på längsta sidan, valideras på servern.

För lokal OCR på Ubuntu installeras Tesseract och svenska språkdata i VM:n:

```sh
sudo apt install tesseract-ocr tesseract-ocr-swe
```

Kontrollera tillgängliga språk med `tesseract --list-langs`. Tjänsteanvändaren behöver kunna köra Tesseract. Om OCR eller svenska språkdata saknas visas en varning; bilden kan fortfarande granskas manuellt och alla fält kan fyllas i. Tolkningen sker lokalt. Generella etiketter läses som tidigare; 0.4.1 lägger till separata SEB-tabellförslag i valda faktura- och betalningsvyer. Nordeas verkliga layout är inte verifierad.

Granska bilden och rätta uppgifterna. För SEB-tabeller ligger datum utan fastställd betydelse separat tills du väljer rätt befintligt datumfält med datumhjälpen. Kontrollera namn, belopp och valuta. Status är okänd tills du granskat bankuppgiften; kryssrutor och Visa/Ändra/Ta bort bevisar ingen status. Referenser och bank-ID:n gissas inte.

Välj uttryckligen ny eller befintlig post, kontrollera observationstid och kontomappning, skapa förhandsgranskning och bekräfta sedan sparningen. Högst 50 poster ryms i ett jobb; fler identifierade rader ger en varning och osäkra rader behöver manuell granskning. Liknande radförslag slås inte ihop. Bildsamlingen är alltid partiell; en bild får inte användas som bevis för att andra kostnader saknas. Se [bildimportens kontrakt](MOBILE_IMPORT.md).

Panelen erbjuder två påhittade PNG-exempel. Prova dem i **en ny separat lokal plan i demoinstallationen**, inte ovanpå JSON-demots redan importerade kostnader. [DEMO.md](DEMO.md#bildimport-med-påhittade-exempel) beskriver facit och skillnaden mellan observationstid och betalningsdatum.

Bildjobb sparas under `image-jobs/` i den privata datakatalogen, även med separat PostgreSQL. **Undanta katalogen från backup.** Kataloger är 0700, filer 0600; jobb gallras efter commit/avbryt, förfaller efter 30 minuter och rensas vid åtkomst, uppstart och var 60:e sekund medan tjänsten körs. Det finns ingen garanti om fysisk radering. Strukturerade poster och kvitton ligger kvar i den valda privata databasen.

## Egen strukturerad import

Skapa en lokal räkningsplan med **Ny räkningsplan** i panelen eller `household-finance account-add --alias Räkningar`. Bara ett alias behövs; ett gemensamt bankkonto eller saldo behöver inte finnas. Lagra faktiska importfiler utanför checkouten och följ det validerade [importkontraktet](IMPORT_CONTRACT.md). En verklig fil ska märkas `private`; ett ändrat klassificeringsfält gör inte ett verkligt underlag lämpligt för Git.

Olika faktiska konton ska ha separata lokala planer, även i samma bank. En batch med flera källkonton avvisas. Har samma `source` redan observerats med ett annat `source_account_alias` i planen stoppas importen med `SOURCE_ACCOUNT_SCOPE_CONFLICT`, även om kontomappningen bekräftats. En bekräftelse ersätter inte kontoavgränsningen.

Det går också att granska och bekräfta via CLI:

```sh
household-finance import-preview /var/lib/household-finance/imports/batch.json --account ACCOUNT_ID --confirm-account-mapping
```

Kommandot anger `review_file`, en privat JSON-fil under datakatalogens `previews/`. Läs den lokalt och granska konto, poster, kopplingar, ändringar och varningar. Filen innehåller ekonomidata och ska inte läggas i Git eller en felrapport. Först efter granskningen:

```sh
household-finance import-commit PREVIEW_ID
```

Ersätt `ACCOUNT_ID` och `PREVIEW_ID` med de lokala identifierare som skapats. En granskning gäller i 30 minuter och får bara bekräftas av samma importör. En webbgranskning bekräftas i webbpanelen; CLI använder sin separata lokala administratörsidentitet. Bekräftelsen gäller den granskade filens hash och databasrevision. Inga bankbetalningar utförs. Knyt bara en privat fakturainkorg till ett konto när du har granskat att det är rätt konto; importfilens källalias är inte en inloggning eller behörighet.

## Repetera utvecklingstesterna

Installera `.[postgres,test]` i en separat utvecklingsmiljö. PostgreSQL-testerna startar ett tillfälligt lokalt kluster och tar inte emot en anslutning till en befintlig hushållsdatabas. Tillhandahåll `initdb`, `pg_ctl` och `postgres` i `HOUSEHOLD_FINANCE_TEST_PG_BIN` eller på `PATH`.

```sh
python -m pytest --require-postgres -q
```

Utan `--require-postgres` kan saknade PostgreSQL-binärer ge överhoppade tester. En sådan körning räcker inte för att verifiera båda motorerna. Se [aktuell verifieringsstatus](DESIGN.md#2-leveranskontrakt-och-projektstatus).

## Vad som återstår i den egna miljön

Användaren har godkänt panelprovet, SEB-bildläsningen, Edge-läsningen, VM-kopplingen, fakturaimport, kommande uppdrag och omläsning utan dubbletter även efter ytterligare godkännanden. Dessa prov är avslutade. Aktuell kodleverans är 0.9.0/0.6.0 med migration `0006_provider_sources`; det nya lokala provet gäller Kivra och Nordea. Utvecklingsproven har inte uppdaterat den verkliga VM:n och verifierar inte installationens backup/återläsning.

Både SEB och Nordea finns som bankkällor. Ett avgränsat lokalt avläsningsprov av rättningen har delat upp den provade SEB-listans synliga rader och läst belopp och rådatum. Datumens betydelse, status och namn behöver fortfarande jämföras med originalet; övriga bankvyer och Nordeas verkliga layout återstår enligt [MOBILE_IMPORT.md](MOBILE_IMPORT.md#minsta-lokala-prov-för-båda-bankerna). Det är inte en generell bankacceptans. Håll testdata och riktig hushållsdata i separata installationer/databaser.
# Current installation and run guide

This guide covers a fresh, synthetic-data local install. It is not a migration or deployment procedure for an existing household installation.

## Requirements

- Python 3.12 or newer.
- SQLite locally, or a separately hosted PostgreSQL database when explicitly configured.
- A private runtime directory outside the Git checkout for configuration, database, imports, logs and backups.

## Fresh local demo

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
household-finance demo-init --without-balance
household-finance serve
```

Use the application's account setup process to create personal logins. The bundled demo contains only invented data; do not combine it with an actual household installation. Review CLI help (`household-finance --help`) for supported setup commands.

## Private configuration and storage

Keep `.env`, secrets, SQLite files, PostgreSQL connection strings, uploads and backups outside the checkout and restrict access to the operating-system account that runs the app. Follow [PRIVACY.md](PRIVACY.md) for path requirements and database selection. PostgreSQL errors do not silently select SQLite, and selecting a different database does not migrate existing data.

Before using any existing household data, separately back up the installation and rehearse the supported database upgrade in a disposable synthetic environment. Do not run this guide's demo or tests against an existing household database.

## Tests and updates

```sh
python -m pip install -e '.[test]'
python -m pytest -q
```

Use the documented deployment guide for TLS, reverse proxy and service hardening. Do not expose the development server directly to the Internet. Bank reads are observational; payment approval stays with the bank.
