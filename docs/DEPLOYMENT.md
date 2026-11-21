# Ekonomikontroll – generisk driftplan

2026-11-21. Generisk driftplan, uppdaterad för VM och valbar databas. Installationens verkliga värdnamn, VM-nummer, adresser, konton och hemligheter dokumenteras privat. Repoetappen förbereder en körbar testpanel och generiska mallar. Den verkliga installationen, nätåtkomsten och databasanslutningen utförs av användaren. Koden har inte driftsatts i den befintliga VM:n av detta arbete.

## En liten VM som grund

Ubuntu Server 24.04 LTS är den valda generiska basen. Följande är en startprofil, inte uppmätta minimikrav eller identifierande uppgifter om en viss installation.

| Parameter | Startprofil |
|---|---|
| Typ | VM med separat operativsystemskärna |
| Operativsystem | Ubuntu Server 24.04 LTS, uppdaterad |
| CPU | 2 vCPU |
| Minne | 4 GiB RAM |
| Disk | 24 GiB |
| Nät | Privat nät; fjärråtkomst väljs som separat åtkomststeg |
| Python | 3.12 |
| Webbtjänst i testversionen | FastAPI/Uvicorn under systemd med separat tjänsteanvändare |
| Databas | Lokal SQLite eller separat privat PostgreSQL |
| HTTPS i driften | Privat adress och reverse proxy, exempelvis Caddy |

En VM passar den planerade tjänsten. Det finns inget krav på Docker, GPU, bankwebbläsare eller en AI-modell i gästen. Bankavläsningen ska ske i användarens egen webbläsare. Värdmiljöns administratörer ingår fortfarande i förtroendegränsen.

## Databasvalet

**SQLite** är det enkla lokala valet: en databasfil under den privata datakatalogen. **PostgreSQL** använder en databas på den server installatören väljer. Datamodell, migrationskedja och applikationslogik ska vara gemensamma. Konfiguration, aktuellt kodstöd och tester beskrivs i [DATABASE.md](DATABASE.md).

Ange lokal datakatalog med `HOUSEHOLD_FINANCE_DATA_DIR`. Utan separat anslutningsinställning används SQLite-filen `finance.sqlite3` där. För PostgreSQL anges `HOUSEHOLD_FINANCE_DATABASE_URL`, eller `HOUSEHOLD_FINANCE_DATABASE_URL_FILE` som pekar på en privat anslutningsfil utanför checkouten. Faktiska anslutningssträngar hör inte hemma i repot.

Appen ska stanna med ett tydligt fel om den valda databasen inte kan användas. Den får inte tyst börja spara i en annan databas. **Att ändra anslutningsinställningen flyttar inte tidigare data.** Verktyg för överföring mellan SQLite och PostgreSQL ingår inte i första kodsteget.

För separat PostgreSQL ska driftsättningen ge appen en egen databas och begränsad applikationsroll. Migrationer körs uttryckligen med rätt behörighet. Databasanslutningen ska gå över privat nät och verifierad TLS; webbläsarna behöver ingen direkt databasåtkomst. Detta är driftsättningskrav, inte en uppgift om att någon server eller brandvägg redan har ändrats. [PostgreSQLs TLS-dokumentation](https://www.postgresql.org/docs/current/ssl-tcp.html).

## Koden och driftdata

| Funktion | Generisk plats |
|---|---|
| Kodcheckout | `/opt/household-finance/app/` |
| Privat konfiguration och anslutningshemligheter | `/etc/household-finance/` |
| Lokal SQLite, importer och dokument | `/var/lib/household-finance/` |
| PostgreSQL-rader, om det alternativet väljs | Privat lagring på vald databasserver |
| Driftloggar | `/var/log/household-finance/` eller lokal journal |

Följ [PRIVACY.md](PRIVACY.md): verkliga data får aldrig hamna i checkouten. Privata filer behöver egna kataloger och rättigheter. En separat databasserver ändrar var databasraderna finns, men inte gränsen mot Git.

## Backup och återläsning

Backup ska omfatta den **valda databasen** och nödvändiga privata lokala filer. Kryptering, åtkomst till återställningsnyckeln och en provad återläsning behövs före verkliga ekonomidata.

- Med SQLite används en konsekvent databasbackup eller kopiering medan tjänsten är stoppad. VM-backupens konsistens och faktiska datatäckning måste verifieras.
- Med separat PostgreSQL väljs en uttrycklig databasbackup på den servern, med återläsning till en isolerad miljö. En backup av app-VM:en omfattar inte automatiskt databasen. PostgreSQL beskriver SQL-dump, filbaserad backup och kontinuerlig arkivering som olika metoder med egna förutsättningar. [PostgreSQLs backupdokumentation](https://www.postgresql.org/docs/current/backup.html).

Verkliga backupmål, nycklar och återställningsinstruktioner för den egna installationen stannar i privat driftdokumentation. Automatiserad backup är ännu inte byggd i appen.

## Närmaste driftsteg

En uppdaterad VM med administrativ åtkomst och separerade kod-/datakataloger räcker för att förbereda installationen. Nästa åtkomststeg är en privat HTTPS-adress som båda panelanvändarna kan nå. Valet av VPN eller annan privat väg görs för den egna installationen; någon särskild befintlig lösning antas inte här.

Panelen har en lokal modell för personliga inloggningar och serverkontrollerade sessioner. Skapa användare med CLI och håll användarfilen privat. Den verkliga installationen ska prova båda inloggningarna och backup/återläsning före verkliga ekonomidata. Inga publika portöppningar behövs för utvecklingen med syntetiska data.

## Repoöverlämning och driftprov

Den nuvarande kodleveransen förbereder följande kedja med helt syntetiska data:

1. Faktura-/betalningsmodell och JSON-import med förhandsgranskning och idempotens enligt [importkontraktet](IMPORT_CONTRACT.md).
2. Korrekt status för åtgärdsbehov, osignerat uppdrag, signerad betalning och bokförd händelse.
3. Saldoprognos och enkel översikt med påfyllnadsvarning och tydlig markering av saknade eller gamla uppgifter.

Kodleveransen verifieras mot [acceptansfall](ACCEPTANCE.md), båda databasvalen och en reproducerbar [testfil med facit](DEMO.md). Resultat anges i [projektstatus](DESIGN.md#2-leveranskontrakt-och-projektstatus). Den kan provas utan bankinloggning.

[Körguiden](RUNNING.md) visar paketinstallation, privat testdatakatalog, demoimport och personliga panelkonton. [Systemd- och Caddy-mallarna](../deploy/README.md) är generiska förslag. Anpassade kopior placeras i den privata installationen; verkliga adresser och hemligheter skrivs inte tillbaka till repot. Testpanelen använder en worker eftersom sessionslagringen ligger i processens minne.

SEB-adaptern är ett separat spår: observera fältnamn och statusar i en befintlig ny e-faktura och en redan signerad betalning. Verkliga observationer stannar privat; endast syntetiska fixtures skrivs till Git. Panelprototypen behöver inte invänta denna observation eller färdig webbåtkomst till servern.

## Git efter metadata-saneringen

Fortsatt utveckling ska utgå från en ny klon av den sanerade historiken. En äldre arbetskopia får inte mergeas eller pushas tillbaka utan kontroll, eftersom den kan återinföra de borttagna författaruppgifterna. Lokalt arbete som behöver sparas flyttas som granskade filändringar, inte som en sammanslagning av den gamla historiken.
