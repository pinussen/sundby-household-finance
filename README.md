# Sundby – gemensam hushållsekonomi

Privat projekt för en gemensam ekonomipanel på hushållets intranät. Panelen visar fakturor som kräver åtgärd, planerade betalningar, kommande autogiron, saldo och när kontot behöver fyllas på. Betalningar hanteras i banken.

**Status 2026-11-21: design v0.5. Kodgrunden för SQLite och PostgreSQL är byggd och verifierad med 62 passerade tester. Aktiv Git-historik har sanerats. Webbpanel, import, prognos, personlig inloggning och bankanslutning är ännu inte implementerade.**

- [Design, avgränsning och aktuell projektstatus](docs/DESIGN.md)
- [Importkontrakt och första tekniska prov](docs/IMPORT_CONTRACT.md)
- [Verifierat SEB-underlag och kvarvarande observationer](docs/SEB_DISCOVERY.md)
- [Acceptansfall för kommande implementation](docs/ACCEPTANCE.md)
- [Gränsen mellan publik källkod och privata driftdata](docs/PRIVACY.md)
- [Databasval, konfiguration och verifiering](docs/DATABASE.md)
- [Driftmiljö och nästa kodleverans](docs/DEPLOYMENT.md)

Installatören väljer **SQLite på appens lokala disk eller PostgreSQL på en separat server**. Datamodell och migrationer delas mellan alternativen. Anslutningen anges i privat konfiguration; ingen faktisk serveradress eller hemlighet läggs i repot. Ett byte av anslutningsinställning flyttar inte befintliga data.

Nästa produktleverans är en fungerande kedja från syntetisk JSON-import med förhandsgranskning till fakturastatus, saldoprognos och enkel översikt. Privat webbåtkomst och personliga inloggningar förbereds parallellt. Bankadaptern kräver separat observation av fälten i en befintlig e-faktura och en redan signerad framtida betalning i SEB:s desktopwebb. Inga nya betalningar behöver skapas för provet.

Repot förbereds för möjlig framtida publicering. Kod och helt syntetiska exempel hör hemma här. Verkliga kontonummer, kontomappning, fakturor och saldon hör hemma i den valda privata databasen; exporter, lokala inställningar, loggar och säkerhetskopior hålls också utanför kodträdet. Med separat PostgreSQL finns databasraderna på den servern och behöver egen backup. Även maskerade verkliga underlag stannar i den privata installationen. Bankens sessionsdata samlas inte in.

Publicering är ett separat beslut. Aktiva commits använder offentlig `noreply`-identitet; kvarvarande gamla GitHub-objekt och äldre kloner måste beaktas före publicering. Se [integritetsgranskningen](docs/PRIVACY.md). Använd en ny klon för fortsatt utveckling efter omskrivningen.
