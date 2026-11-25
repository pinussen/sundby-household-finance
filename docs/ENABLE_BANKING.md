# Enable Banking – manuell testleverans

Utvecklingsgren, ej driftsatt. API-kontrakt: [Enable Banking API](https://enablebanking.com/docs/api/reference/) och [FAQ](https://enablebanking.com/docs/faq/).

Installera paketet inklusive ordinarie produktionsberoenden (httpx ingår nu). OpenSSL krävs. Använd en isolerad testdatabas och privat datakatalog för kodprov; kör befintlig db-upgrade efter säkerhetskopia innan verklig import. Inga betalningar skapas eller signeras av applikationen.

Lokalt, i tjänstekontots miljö med samma Settings som panelen:

    export ENABLE_BANKING_KEY_FILE=/absolute/private/application.pem
    household-finance-banking connect
    household-finance-banking status
    household-finance-banking fetch
    household-finance-banking fetch --commit
    household-finance-banking fetch --commit
    household-finance-banking report YYYY-MM

Application ID kan sättas i privat miljövariabel ENABLE_BANKING_APPLICATION_ID eller anges i terminalen. Registrera https://localhost:8765/callback hos leverantören. Öppna länken lokalt, godkänn med BankID och klistra hela callbackadressen i den interaktiva terminalen; dela aldrig länkarna i chatt eller logg. State kontrolleras, koden används en gång i processen, timeout 15 minuter. Connect begär tio dagars giltighet som standard; faktisk giltighet beror på bank/samtycke. Ny connect förnyar lokala mappningar baserat på leverantörens identification_hash(es). CACC och CARD i SEK stöds; andra konton ignoreras. Bindningar ligger under privat data_dir/enable-banking. Radera inte denna katalog vid ominstallation, eftersom den innehåller kontomappningarna. För närvarande en SEB-anslutning per installation, inte flera hushållsmedlemmars separata anslutningar.

Fetch utan --commit visar endast antal, datumintervall och klassificeringsantal; inga transaktionsrader. Fetch med --commit importerar per konto (inte en enda transaktion över alla konton). Om ett senare konto misslyckas kan tidigare konton redan vara importerade; upprepad körning använder stabila referenser. --from/--to kan anges i ISO-datum. Saknad entry_reference, ogiltig riktning/datum/belopp eller valuta hoppas över och syns i antal. Identiska referenser med olika mappade data i samma hämtning avbryter. Samtycke sparas och hämtning kan upprepas utan BankID tills samtycket upphör. Ingen bakgrundssynk eller webbcallback är aktiverad.

Klassificering är avsiktligt konservativ. API:s verkliga bank_transaction_code och merchant_category_code från SEB behöver lokal observation innan generella debiteringar eller krediter klassas som köp/returer. Okända poster sparas men räknas inte som konsumtion; rapporten kan därför vara ofullständig. CLI-rapporten visar klassificerade nettoutgifter. Panelens Utgifter-flik visar även okända transaktioner, med val av månad och konto och manuell typ/kategori som bevaras vid återimport. Migration 0008_manual_spending_type krävs. Inga verkliga transaktionsdata används i kodtest.

Testa Edge: Nordea tre valda betalningsflikar, tom avvisad lista, verklig Kivra-faktura inklusive OCR och PDF-avgränsning, oförändrad SEB-läsning. Syntetiska DOM-fixtures bevisar inte verkliga sidlayouter. Kvarvarande okända DOM-strukturer kräver lokalt prov. Testa därefter bankflödet enligt kommandona ovan och jämför antal och historik. Ingen release eller produktionstest har godkänts genom denna kodändring.

Tester: kör npm ci && npm test i extensions/edge och pytest i isolerad miljö. Koden är inte testgodkänd förrän faktisk körning rapporterats.
