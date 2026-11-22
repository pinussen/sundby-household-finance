# Databasval och lagringsmodell

2026-11-21. Användaren väljer databas vid installation. Samma modeller, transaktionsgräns och migrationskedja används för båda alternativen.

| Val | Lagring | Praktisk innebörd |
|---|---|---|
| SQLite, standard | En fil på appens lokala disk i den privata datakatalogen | Ingen separat databastjänst behövs. Databasfil och eventuella sidofiler hör till installationens privata driftdata. |
| PostgreSQL | En egen databas i en vald PostgreSQL-server, lokalt eller separat | Appen använder en särskild databasroll. Anslutning, behörigheter och databasbackup ordnas i den privata installationen. |

**Ingen automatisk reservdatabas:** om den valda PostgreSQL-servern inte går att nå avbryts operationen med ett neutralt fel. Appen får inte visa en ny tom SQLite-databas som om ekonomin hade försvunnit.

**Att ändra anslutningen flyttar inte tidigare data.** Schema-migrationerna uppgraderar tabellerna i den valda databasen. Ett verktyg för flytt mellan SQLite och PostgreSQL ingår ännu inte; en sådan flytt kräver separat export, import och avstämning innan den gamla kopian tas ur bruk.

## Implementerat nu

- Python 3.12+, SQLAlchemy 2.0, Alembic och valfri PostgreSQL-drivrutin psycopg.
- `Account`: internt ID, privat kontoalias, banketikett och SEK som valuta.
- `BalanceSnapshot`: saldotyp, belopp i heltalsören, konto samt separata observations- och effektiva tidpunkter.
- En gemensam transaktion som antingen sparas helt eller rullas tillbaka. Främmande nycklar aktiveras även i SQLite.
- Explicit schema-uppgradering. Att skapa en anslutning ändrar inte tabellschemat.
- Avvisning av flyttalsbelopp, belopp utanför 64-bitars heltal, tidsstämplar utan tidszon och ogiltiga textlängder. Tidpunkter normaliseras till UTC och läses tillbaka med tidszon; framtida bankdatum behandlas separat.
- Privat konfiguration, kontroll av lokala sökvägar och neutrala fel från CLI/databasskiktets publika operationer.

Från v0.6 bygger panelens import och prognos vidare på denna grund. Aktuell samlad provstatus finns i [DESIGN.md](DESIGN.md), och körning beskrivs i [RUNNING.md](RUNNING.md). `Account` är fortfarande en kontoidentitet, inte en separat användar-/behörighetsmodell. De personliga panelkontona tillhör ett gemensamt hushåll i denna version.

Modellerna finns i `src/household_finance/models.py`, transaktionsgränsen i `database.py` och paketerade schema-migrationer i `alembic/`. Högre applikationslogik ska använda samma modeller och `Database.session()` oavsett motor. SQLite-specifik transaktionsinställning och PostgreSQL-drivrutin hålls i databasskiktet. Nya tabelländringar ska läggas i Alembic-kedjan och verifieras på båda motorerna; SQLite kan behöva Alembics batch-migrationer.

## Lagring av importer i v0.6

Den nya migrationen lägger till `import_revision`, `import_previews`, `import_receipts`, `current_records`, `record_observations` och `collection_observations`. Alla finns i samma valda SQLite- eller PostgreSQL-databas.

- `current_records` innehåller den senaste validerade JSON-representationen av varje saldo, faktura, uppdrag, transaktion, medgivande, dragning, regel eller reservation. Posttyperna är åtskilda och schemat är en tillåtelselista; ett godtyckligt rått bankdokument kan inte sparas som en extra posttyp.
- Observationer, listtäckning och importkvitton bevarar bakgrunden till den aktuella posten. Äldre uppgifter får inte skriva över nyare observationer.
- En granskningspost binder innehåll, hash, konto, importör, giltighetstid och databasrevision. Sparning av importen och ändring av revisionen sker atomiskt.

Grundens separata `BalanceSnapshot`-tabell finns kvar, men JSON-importen använder `current_records` även för saldon. Prognosen läser dessa importerade poster; den slår inte samman de två lagringsvägarna. Detta är ett medvetet avgränsat importlager, inte ett påstående att varje finansiellt fält redan har en egen relationstabell.

Schema-versionen beskriver tabellerna. Importformatets `schema_version` beskriver JSON-kontraktet. Dessa är separata versioner. Se [IMPORT_CONTRACT.md](IMPORT_CONTRACT.md).

## Nyckelhantering i 0.8.0

Migration `0005_managed_sync_keys` lägger till gemensam vyomfattning, namn, senaste användning, återhämtningsnonce/version, ersättningsrelation och beständig kontroll av installationshemligheten. Utkast får en sparad effektiv vy och kontoomfattning så samma gemensamma nyckel kan lämna både fakturor och betalningar. Tidigare nycklar, utkast och privata matchningar bevaras. Migrationen ska köras uttryckligen i båda motorerna.

Tokenhash autentiserar uppladdningar. Återhämtning av nya token använder även `extension-sync.key` i den privata datakatalogen; den filen lagras inte i PostgreSQL eller Git. Backup av en separat databas måste därför kombineras med rätt privata lokala fil. Läs [datagräns och återhämtning](PRIVACY.md#tillaggsnycklar-och-utkast-i-050).

## Flera tjänster i 0.9.0

Migration `0006_provider_sources` tillåter källbundna nycklar för SEB, Nordea och Kivra. Kivra begränsas även i databasen till fakturavy. SQLite-uppgraderingen bevarar utkast med deras nyckel- och kvittorelationer medan föräldratabellens kontrollvillkor ändras; främmande nycklar stängs inte av. PostgreSQL använder samma migrationskedja. Nycklarnas återhämtningsfil och befintliga fingeravtryck ändras inte.

Det privata matchningsminnet får också valfri `observation_source`, så att en uttryckligen bekräftad Kivra-kopia av en bankfaktura kan kännas igen vid senare bankavstämning även efter nyckelgallring. En granskad koppling till en redan importerad betalning sparas atomiskt med fakturans import och behåller bankens tidigare observationstid och evidens. Verkliga uppgifter lagras i samma valda databas, inte i nya filer i repot.

## Privat konfiguration

Paketet läser processens miljövariabler. Det laddar inte automatiskt en `.env`-fil från checkouten. [`.env.example`](../.env.example) innehåller bara en mall; verkliga värden placeras utanför repot, exempelvis i en privat tjänstekonfiguration.

| Variabel | Användning |
|---|---|
| `HOUSEHOLD_FINANCE_DATA_DIR` | Absolut privat katalog. Standard `/var/lib/household-finance`. |
| `HOUSEHOLD_FINANCE_DATABASE_URL` | Valfri anslutningssträng. Utelämnad ger SQLite i `finance.sqlite3` under datakatalogen. |
| `HOUSEHOLD_FINANCE_DATABASE_URL_FILE` | Alternativ till URL-variabeln: absolut sökväg till en privat fil som innehåller URL:en. Båda alternativen samtidigt avvisas. |
| `HOUSEHOLD_FINANCE_CODE_DIR` | Extra kodcheckout att skydda, särskilt om paketet installeras som wheel på annan plats. Själva paketets kodplacering skyddas också. |

`postgresql://` normaliseras till `postgresql+psycopg://`. En uttrycklig databas och användare krävs. Databasvalet är inte ett redigerbart fält i webbvyn och en importfil får inte ändra anslutningen.

Lokala datakataloger ska ägas av tjänsteanvändaren och vara privata, normalt `0700`. URL-fil och SQLite-fil ska ägas av samma användare, sakna grupp-/övrig åtkomst och inte vara hårdlänkade; normalt `0600`. Befintliga för breda rättigheter ändras inte tyst. Absoluta, upplösta sökvägar används: data inne i kodträdet, även via symbolisk länk, avvisas. SQLite-filen måste ligga under vald datakatalog. Koden använder ingen minnesdatabas för drift.

Kontrollerna gäller de vägar som den nuvarande koden använder, inklusive CLI-importens privata granskningsfil och användarfilen. Webbimporten tar emot det validerade innehållet utan att skapa en råfil i checkouten. Backupfunktioner ska få motsvarande kontroll när de implementeras. De ersätter inte filsystembehörigheter eller skydd mot serveradministratörer. Se [PRIVACY.md](PRIVACY.md).

## Databasadministration

Använd ett virtuellt Python-miljöpaket med Python 3.12 eller senare. Från checkouten installeras lokal variant med `python -m pip install .`, eller båda drivrutinerna med `python -m pip install '.[postgres]'`. Privata inställningar förs in i processmiljön av installationen; lägg inte verkliga anslutningssträngar i kommandoradsargument eller Git.

De två administrativa kommandona är:

```sh
household-finance db-upgrade
household-finance db-check
```

`db-upgrade` skapar/uppgraderar schemat i den valda databasen och är säkert att köra igen. `db-check` provar enbart anslutningen; det är inget besked att app, import eller datainnehåll är färdigt. Kommandona skriver en neutral resultatkod och exitstatus, aldrig saldo, URL eller SQL-fel med radinnehåll. Databasschemat ska inte uppgraderas samtidigt av flera processer.

I PostgreSQL ska databas och behörigheter skapas av databasadministratören i förväg. Schema-uppgraderingen behöver rätt att skapa/ändra tabeller; appens vanliga roll ska bara få de läs-/skrivrättigheter som den behöver. Appen skapar inga serverroller. Extern server nås över privat nät med verifierad TLS enligt installationens certifikat. Server, port, roller, lösenord och certifikatuppgifter dokumenteras lokalt.

PostgreSQL:s databasfiler och databasbackup finns där PostgreSQL körs; backup av enbart app-VM:n räcker inte. Lokala importer, eventuell framtida dokumentlagring och anslutningshemligheter behöver också en återställningsplan. Backup och återläsning i den verkliga miljön återstår att verifiera före verkliga ekonomidata.

## Databasloggning

Från paket **0.2.1** blockerar appen råa SQLAlchemy-poster från sin egen engine och anslutningspool på alla loggnivåer. Filtren sitter på de konkreta loggerobjekten före första anslutningen, med ett fast generiskt namn som återanvänds vid ny pool eller ändrad echo-inställning. Övrig apploggning och andra SQLAlchemy-engines påverkas inte. Fel via appens databasgräns fortsätter att ge neutrala koder som `DATABASE_OPERATION_FAILED`.

Detta behövs även med `echo=False` och `hide_parameters=True`: extern DEBUG-konfiguration kan annars aktivera loggning av hämtade rader. `hide_parameters` döljer bind-parametrar men omfattar inte resultat-rader; se [SQLAlchemys loggningsdokumentation](https://docs.sqlalchemy.org/en/20/core/engines.html#configuring-logging). Parametermaskeringen behålls som ytterligare skydd.

Installationens loggningskonfiguration ska bevara appens filter. PostgreSQL-serverns egen loggning är separat från Python-appens loggar och hanteras i databasdriften. Rättningen ändrar inga tabeller och kräver ingen ny schema-migration.

## Verifiering

En gemensam testsvit körs mot en riktig SQLite-fil och en tillfällig PostgreSQL-server med en separat roll utan superuser-, create-role- eller create-database-rättigheter. Testharnessen tar inte emot en extern databas-URL. Den startar endast ett tillfälligt kluster på loopback, skapar syntetiska testdatabaser och stänger/raderar testklustret efteråt.

Installera testberoenden med `python -m pip install '.[postgres,test]'` och tillhandahåll PostgreSQL:s `initdb` och `pg_ctl` på `PATH` eller i `HOUSEHOLD_FINANCE_TEST_PG_BIN`. Kör som en vanlig användare:

```sh
python -m pytest --require-postgres -q
```

Flaggan gör saknad PostgreSQL till ett misslyckat testkrav. Utan flaggan kan PostgreSQL-fallen markeras som överhoppade; en sådan körning bevisar bara de faktiskt körda fallen. Testharnessen kan också använda binärer från ett separat installerat `pgserver`-paket; det är ett valfritt lokalt testhjälpmedel och inget driftberoende.

**Databasgrund v0.5, verifierad 2026-11-21:** 62 tester passerade utan överhoppade fall: 23 gemensamma databasfall per motor samt 16 konfigurations-/CLI-fall. Testmiljön använde Python 3.12.14, SQLite 3.53.1, PostgreSQL 16.2, SQLAlchemy 2.0.58, Alembic 1.20.1 och psycopg 3.3.9. PostgreSQL-binärerna kom från ett tillfälligt testverktyg; detta är en redovisning av testversionen, inte en rekommenderad serverpatchnivå. Installationens befintliga PostgreSQL har inte kontaktats eller verifierats.

Paketet byggdes också som wheel och installerades i en separat Pythonmiljö utanför checkouten. Den installationen kunde migrera en tom SQLite-databas, upprepa uppgraderingen, kontrollera anslutningen och spara/läsa tillbaka ett syntetiskt konto. De nödvändiga migrationsfilerna följer alltså med det installerbara paketet.

Fallen täcker migration från tom databas och återkörning, sparning och återläsning efter ny anslutning, stora/negativa heltalsbelopp, UTC, främmande nycklar, unika alias, validering, rollback, dolda feluppgifter samt konfigurationens datagräns. Detta historiska resultat gäller databasskiktet. Den utökade import-, prognos-, auth- och demoverifieringen hör till aktuell [projektstatus](DESIGN.md#2-leveranskontrakt-och-projektstatus).

## Tekniska källor

- [SQLAlchemy: SQLite-transaktioner och främmande nycklar](https://docs.sqlalchemy.org/en/20/dialects/sqlite.html).
- [SQLAlchemy: portabla datatyper och UTC-hantering](https://docs.sqlalchemy.org/en/20/core/custom_types.html).
- [Alembic: batch-migrationer för SQLite och andra databaser](https://alembic.sqlalchemy.org/en/latest/batch.html).
- [PostgreSQL: verifierad TLS](https://www.postgresql.org/docs/current/libpq-ssl.html).
- [PostgreSQL: backup och återställning](https://www.postgresql.org/docs/current/backup.html).
