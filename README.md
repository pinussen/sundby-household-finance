# Sundby – gemensam hushållsekonomi

Privat projekt för en gemensam ekonomipanel på hushållets intranät. Panelen visar fakturor som kräver åtgärd, planerade betalningar och kommande autogiron. Utan saldo visar den utgifter per datum och ackumulerat; med saldo visar den också saldoprognos och påfyllningsbehov. Betalningar hanteras i banken.

**Källkodsläge inför publiceringsgranskning 2026-12-12:** panelpaket **0.10.0**, Edge-tillägg **0.9.2**, databasmigrering till **0015_savings_proposals**. Dessa versionsuppgifter beskriver källkoden, inte någon verifierad installation. Repot är fortsatt privat och inte godkänt för offentlig publicering. Se [publiceringsgrindarna](docs/PUBLIC_READINESS.md); äldre acceptansnoteringar är avgränsade historiska prov, inte ett intyg för alla aktuella bankvyer.

- [Kör testversionen](docs/RUNNING.md)
- [Testfil och förväntat resultat](docs/DEMO.md)
- [Design, avgränsning och aktuell projektstatus](docs/DESIGN.md)
- [Importkontrakt och första tekniska prov](docs/IMPORT_CONTRACT.md)
- [Mobil bildimport för SEB och Nordea](docs/MOBILE_IMPORT.md)
- [Ett Edge-tillägg för SEB, Nordea och Kivra](docs/EDGE_EXTENSION.md)
- [Verifierat SEB-underlag och kvarvarande observationer](docs/SEB_DISCOVERY.md)
- [Acceptansfall och verifieringsgränser](docs/ACCEPTANCE.md)
- [Gränsen mellan publik källkod och privata driftdata](docs/PRIVACY.md)
- [Databasval, konfiguration och verifiering](docs/DATABASE.md)
- [Driftmiljö och generiska mallar](docs/DEPLOYMENT.md)

Installatören väljer **SQLite på appens lokala disk eller PostgreSQL på en separat server**. Datamodell och migrationer delas mellan alternativen. Anslutningen anges i privat konfiguration; ingen faktisk serveradress eller hemlighet läggs i repot. Ett byte av anslutningsinställning flyttar inte befintliga data.

Den medföljande [household-demo.json](src/household_finance/demo/household-demo.json) innehåller helt påhittade kontouppgifter, fakturor, betalningar, autogiron och förväntade kontohändelser. Samma fil används av demoimporten och integrationstesterna. Visningsdatumet är **2030-11-21** så att prognosens facit kan upprepas.

Panelen har personlig inloggning. Fil- och bildimport granskas före sparning; tilläggets entydiga avläsningar importeras automatiskt efter att användaren skickat dem. En lokal räkningsplan behöver bara ett alias, så den kan användas innan ett gemensamt bankkonto finns. Utan saldo summeras återstående utgifter per dag och ackumulerat för 30/60/90 dagar; inkomster kvittas inte och säkert bokförda betalningar räknas inte igen. Okända belopp och uppskattningar syns. Ett senare importerat användbart saldo växlar samma plan till saldoprognos. Använd separata planer för olika faktiska konton, även inom samma bank.

Prova räkningsläget med `household-finance demo-init --without-balance` i en ny demodatabas. Vanlig `demo-init` kan därefter lägga till demo-saldot. Status och prognos använder samma importerade data; se [verifieringsstatus](docs/DESIGN.md#2-leveranskontrakt-och-projektstatus). Installationens privata HTTPS-adress, databasanslutning och provade backup ordnas av driftansvarig enligt [körguiden](docs/RUNNING.md).

Loggrättningen från paket **0.2.1** ingår: SQLAlchemy kunde skriva hämtade databasrader vid DEBUG trots dolda bind-parametrar. Appens råa engine-/poolloggar blockeras, medan neutrala felkoder och annan apploggning finns kvar. Rättningen verifierades då med 202 tester och kräver ingen ny schema-migration. Se [databasloggning](docs/DATABASE.md#databasloggning).

Bildimporten tar **en PNG/JPEG i taget** och visar bilden bredvid redigerbara fält. Användaren bekräftar observationstid, väljer ny eller befintlig post och granskar före sparning. Tesseract körs lokalt; manuell bildgranskning fungerar även utan OCR. SEB:s tabellförslag håller ett datum utan känd kolumnbetydelse separat tills användaren väljer rätt datumfält. Kryssrutor och knapparna Visa/Ändra/Ta bort ger ingen betalningsstatus, och liknande rader slås inte ihop. Den generella etikettolkningen och Nordea-flödet finns kvar. Två helt syntetiska exempel kan hämtas i bildpanelen; se [bildflödet](docs/MOBILE_IMPORT.md) och [demofacit](docs/DEMO.md#bildimport-med-påhittade-exempel). Demot använder syntetiska data. Den separata, uttryckligen konfigurerade Enable Banking-integrationen kan läsa bankdata; appen initierar eller auktoriserar inga bankbetalningar.

Flödet i [Edge-tillägget](docs/EDGE_EXTENSION.md) är **Läs den öppna sidan → Skicka till panelen → se resultatet**. Adress och nyckel ställs in en gång och befintliga kopplingar kan återanvändas. Mottagare, belopp, datum, valuta och eventuell uttrycklig referens används för lokal igenkänning inom rätt källomfattning. Saknad bankvaluta använder planens valuta, för närvarande SEK. Nya kompletta poster sparas, redan kända poster dubbleras inte och bara tvetydiga rader ligger kvar för granskning i högst sju dagar. Separata likadana rader behålls. En faktura som försvinner från listan räknas aldrig som betald.

Tillägget känner dessutom igen en avgränsad **Kommande transaktioner · Inrikes**-lista på den stödda SEB-origin. Tydligt negativa rader läses som utbetalningar. En entydigt kopplad faktura visas som **Inlagd för betalning**; avgifter och lån utan faktura räknas som egna utgifter. Samma gemensamma nyckel som för fakturorna kan användas; äldre nycklar av typen **Betalningsuppdrag** fungerar också. Flera synliga kontolistor, okänd struktur och tvetydiga matchningar stoppas eller granskas. Saldo, inkomster och bokförd historik läses inte. SEB-kedjan är bekräftad i användarens miljö. Kivra och Nordea har nya semantiska läsare i samma tillägg; deras första verkliga avläsning återstår. Se [statusunderlaget](docs/SEB_DISCOVERY.md) och [uppdateringen](docs/RUNNING.md#tre-tjänster-i-090-och-edge-060). Panel 0.9.0 kräver migration `0006_provider_sources`.

Repot förbereds för möjlig framtida publicering. Kod och helt syntetiska exempel hör hemma här. Verkliga kontonummer, kontomappning, fakturor och saldon hör hemma i den valda privata databasen; exporter, lokala inställningar, loggar och säkerhetskopior hålls också utanför kodträdet. Med separat PostgreSQL finns databasraderna på den servern och behöver egen backup. Även maskerade verkliga underlag stannar i den privata installationen. Bankcookies och BankID-data samlas inte in. Enable Banking-integrationen sparar däremot sitt eget medgivande, API-sessionsuppgifter och kontokopplingar privat; se [bankintegrationen](docs/ENABLE_BANKING.md).

Publicering är ett separat beslut. Nya commits ska använda granskad offentlig identitet och GitHub `noreply` för både författare och committer. Det är en policy, inte ett påstående att hela historiken redan uppfyller den; även kvarvarande gamla GitHub-objekt och äldre kloner måste beaktas före publicering. Se [integritetsgranskningen](docs/PRIVACY.md). Använd en ny klon för fortsatt utveckling efter omskrivningen.
