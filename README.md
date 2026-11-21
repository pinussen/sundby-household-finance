# Sundby – gemensam hushållsekonomi

Privat projekt för en gemensam ekonomipanel på hushållets intranät. Panelen visar fakturor som kräver åtgärd, planerade betalningar, kommande autogiron, saldo och när kontot behöver fyllas på. Betalningar hanteras i banken.

**Status 2026-11-21: design v0.4. Aktiv Git-historik har sanerats. Ingen applikation, bankanslutning eller liveimport är implementerad eller testad.**

- [Design, avgränsning och aktuell projektstatus](docs/DESIGN.md)
- [Importkontrakt och första tekniska prov](docs/IMPORT_CONTRACT.md)
- [Verifierat SEB-underlag och kvarvarande observationer](docs/SEB_DISCOVERY.md)
- [Acceptansfall för kommande implementation](docs/ACCEPTANCE.md)
- [Gränsen mellan publik källkod och privata driftdata](docs/PRIVACY.md)
- [Första VM/container och nästa kodleverans](docs/DEPLOYMENT.md)

Nästa kodsteg är en fungerande kedja från syntetisk JSON-import till fakturaöversikt och saldoprognos. En liten Debian 13-gäst kan förberedas parallellt. Bankadaptern kräver separat observation av fälten i en befintlig e-faktura och en redan signerad framtida betalning i SEB:s desktopwebb. Inga nya betalningar behöver skapas för provet.

Repot förbereds för möjlig framtida publicering. Kod och helt syntetiska exempel hör hemma här; kontonummer, kontomappning, riktiga fakturor, saldon, exporter, lokala inställningar, loggar och säkerhetskopior hör hemma utanför kodträdet i VM:ens privata installation. Även maskerade verkliga underlag stannar lokalt. Bankens sessionsdata samlas inte in.

Publicering är ett separat beslut. Aktiva commits använder offentlig `noreply`-identitet; kvarvarande gamla GitHub-objekt och äldre kloner måste beaktas före publicering. Se [integritetsgranskningen](docs/PRIVACY.md). Använd en ny klon för fortsatt utveckling efter omskrivningen.
