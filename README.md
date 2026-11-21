# Sundby – gemensam hushållsekonomi

Privat projekt för en gemensam ekonomipanel på hushållets intranät. Panelen visar fakturor som kräver åtgärd, planerade betalningar, kommande autogiron, saldo och när kontot behöver fyllas på. Betalningar hanteras i banken.

**Status 2026-11-21: design v0.2. Ingen applikation, bankanslutning eller liveimport är implementerad eller testad.**

- [Design, avgränsning och aktuell projektstatus](docs/DESIGN.md)
- [Importkontrakt och första tekniska prov](docs/IMPORT_CONTRACT.md)
- [Verifierat SEB-underlag och kvarvarande observationer](docs/SEB_DISCOVERY.md)
- [Acceptansfall för kommande implementation](docs/ACCEPTANCE.md)

Nästa praktiska steg är att observera fälten i en befintlig e-faktura och en redan signerad framtida betalning i SEB:s desktopwebb. Inga nya betalningar behöver skapas för provet. Panelen kan därefter utvecklas med syntetiska data och manuell import medan bankadaptern verifieras.

Endast dokumentation och syntetiska exempel hör hemma i repot. Verkliga bankexporter, fakturor, kontouppgifter, sessionsdata och hemligheter lagras separat lokalt.
