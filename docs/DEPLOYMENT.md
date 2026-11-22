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

Från 0.8.0 ska även den privata filen `extension-sync.key` under datakatalogen säkerhetskopieras och återläsas tillsammans med rätt databas. Fel eller saknad fil stoppar nyckelvisning/nyutfärdande utan tyst ersättning; återställ rätt fil från backup. Detta gäller även med separat PostgreSQL.

Från panel 0.5.0 innehåller databasen även privata granskningsutkast, uppladdningsnycklarnas hashvärden och återförsökshistorik. Från 0.6.0 tillkommer permanenta lokala matchningar mellan avläsningar och ekonomiposter; dessa måste följa med databasbackupen för att igenkänningen ska bevaras. De följer med en databasbackup. Gallring i den aktiva databasen raderar inte tidigare säkerhetskopior eller VM-snapshots; deras lagringstid, åtkomst och gallring ska ingå i den privata backuprutinen. En återläsning kan återställa gamla utkast och nycklars tidigare återkallelsestatus. Kontrollera och återkalla berörda uppladdningsnycklar innan den återlästa tjänsten tar emot nya överföringar. Bildkatalogen `image-jobs/` undantas fortsatt från backup enligt [PRIVACY.md](PRIVACY.md).

<a id="paneloverforing-i-050"></a>

<a id="paneloverforing-i-050"></a>

## Automatisk import i 0.6.0

**Aktuell uppdatering:** panel 0.8.0 och Edge 0.5.0 ger gemensamma återhämtningsbara nycklar, fyra flikar och sakliga underlagsmeddelanden. Kör `household-finance db-upgrade` till `0005_managed_sync_keys` med samma databas och privata konfiguration före tjänsteomstart. Den nya privata filen `extension-sync.key` under datakatalogen ska ingå i krypterad backup tillsammans med databasen. Se [aktuella uppdateringssteg](RUNNING.md#kopplingar-och-flikar-i-080-och-edge-050). Faktisk uppdatering utförs av driftansvarig/användaren.

Panel 0.6.0 och Edge 0.3.0 automatiserar import efter användarens överföring. Driftansvarig uppdaterar paketet i tjänstens befintliga Pythonmiljö, kör **`household-finance db-upgrade`** med samma privata konfiguration och vald databas och startar om tjänsten. Migration `0004_automatic_sync` behövs i båda databasmotorerna. Befintlig kopplingsnyckel och HTTPS-adress behålls. Uppdatera även tilläggets filer och välj Reload. [Körguiden](RUNNING.md#automatisk-import-i-060-och-edge-030) beskriver uppdateringen; repoarbetet har inte ändrat den verkliga VM:n.

Edge-datorn behöver kunna slå upp och nå den privata HTTPS-adressen och lita på dess certifikatkedja. Tilläggets adress, panelens adress och `HOUSEHOLD_FINANCE_PUBLIC_ORIGIN` ska använda samma origin, exempelvis `https://finance.example.invalid`. Adressen avser domänens rot; installation under en undersökväg stöds inte. Exempeladressen är en platshållare för privat konfiguration.

Reverse proxyn ska föra vidare `Authorization` till uppladdningsrouten och korrekt HTTPS-protokoll till appen. Tillit till proxyheaders ska vara begränsad till den lokala betrodda proxyn. Undvik omdirigering av uppladdningsadressen: tillägget avvisar omdirigeringar och skickar inga panelcookies. Logga varken autentiseringsheaders, uppladdningsinnehåll eller svar från nyckelutfärdande, nyckelvisning eller ersättning. Appens loopback-port förblir intern.

Nyckeln skapas i den autentiserade panelen och binds till ägare, plan, bank, källperson och valda vyer. Nya gemensamma nycklar fungerar för fakturor och kommande betalningar och kan visas igen av ägaren. Servern sparar hash och härledningsmetadata i databasen samt en separat privat installationshemlighet i `extension-sync.key` (0600). Nycklar gäller i 90 dagar och kan återkallas eller ersättas separat. Panelutloggning, lösenordsbyte och tjänsteomstart återkallar inte nyckeln. Den ger begränsad rätt att lämna in observationer, ingen läsrätt eller manuell granskningsrätt. Origin/CSRF och personlig inloggning krävs för hantering och granskning. Se [integritetsguiden](PRIVACY.md#tillaggsnycklar-och-utkast-i-050).

Kopplingen i 0.5.0/0.2.0 och efterföljande fakturaimport i en färsk installation är bekräftade. I 0.6.0/0.3.0 var det nya kodsteget automatisk import och igenkänning. Nu gäller det avgränsade lokala provet **Kommande transaktioner · Inrikes i 0.7.0/0.4.0**: korrekt fakturalänk utan dubbelkostnad samt fristående avgifter/lån. Verkliga uppgifter stannar i installationen. Bokförd historik, Nordea-DOM och bakgrundssynk ingår inte.

## För en ny installation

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
