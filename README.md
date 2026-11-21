# Sundby – gemensam hushållsekonomi

Privat projekt för en gemensam ekonomipanel på hushållets intranät. Panelen visar fakturor som kräver åtgärd, planerade betalningar, kommande autogiron, saldo och när kontot behöver fyllas på. Betalningar hanteras i banken.

**Status 2026-11-21: design v0.6, paket v0.2.1. Körbar testversion med syntetisk import, personlig inloggning, webböversikt och saldoprognos är klar i repot. 202 automatiska tester passerar utan överhoppade fall, med SQLite och isolerad PostgreSQL. Separat demokörning i målmiljön har rapporterats godkänd; privat HTTPS, klienternas webbprov och bankavläsning återstår. Repot är fortsatt privat.**

- [Kör testversionen](docs/RUNNING.md)
- [Testfil och förväntat resultat](docs/DEMO.md)
- [Design, avgränsning och aktuell projektstatus](docs/DESIGN.md)
- [Importkontrakt och första tekniska prov](docs/IMPORT_CONTRACT.md)
- [Verifierat SEB-underlag och kvarvarande observationer](docs/SEB_DISCOVERY.md)
- [Acceptansfall och verifieringsgränser](docs/ACCEPTANCE.md)
- [Gränsen mellan publik källkod och privata driftdata](docs/PRIVACY.md)
- [Databasval, konfiguration och verifiering](docs/DATABASE.md)
- [Driftmiljö och generiska mallar](docs/DEPLOYMENT.md)

Installatören väljer **SQLite på appens lokala disk eller PostgreSQL på en separat server**. Datamodell och migrationer delas mellan alternativen. Anslutningen anges i privat konfiguration; ingen faktisk serveradress eller hemlighet läggs i repot. Ett byte av anslutningsinställning flyttar inte befintliga data.

Den medföljande [household-demo.json](src/household_finance/demo/household-demo.json) innehåller helt påhittade kontouppgifter, fakturor, betalningar, autogiron och förväntade kontohändelser. Samma fil används av demoimporten och integrationstesterna. Visningsdatumet är **2030-11-21** så att prognosens facit kan upprepas.

Panelen har personlig inloggning och tvåstegsimport: granska först, spara sedan. Status och prognos använder samma importerade data. Det byggda paketets migrationer, demofil, webbfiler och fungerande importflöde har provats från en separat installation; se [verifieringsstatus](docs/DESIGN.md#2-leveranskontrakt-och-projektstatus). Installationens privata HTTPS-adress, databasanslutning och provade backup ordnas av driftansvarig enligt [körguiden](docs/RUNNING.md).

Paket **0.2.1** rättar en loggläcka: SQLAlchemy kunde skriva hämtade databasrader vid DEBUG trots dolda bind-parametrar. Appens råa engine-/poolloggar blockeras nu, medan neutrala felkoder och annan apploggning finns kvar. Uppdateringen kräver ingen ny schema-migration. Se [databasloggning](docs/DATABASE.md#databasloggning).

Bankadaptern är ett separat senare steg och kräver observation av en befintlig e-faktura och en redan signerad framtida betalning i SEB:s desktopwebb. Testversionen gör inga bankanrop eller betalningar.

Repot förbereds för möjlig framtida publicering. Kod och helt syntetiska exempel hör hemma här. Verkliga kontonummer, kontomappning, fakturor och saldon hör hemma i den valda privata databasen; exporter, lokala inställningar, loggar och säkerhetskopior hålls också utanför kodträdet. Med separat PostgreSQL finns databasraderna på den servern och behöver egen backup. Även maskerade verkliga underlag stannar i den privata installationen. Bankens sessionsdata samlas inte in.

Publicering är ett separat beslut. Aktiva commits använder offentlig `noreply`-identitet; kvarvarande gamla GitHub-objekt och äldre kloner måste beaktas före publicering. Se [integritetsgranskningen](docs/PRIVACY.md). Använd en ny klon för fortsatt utveckling efter omskrivningen.
