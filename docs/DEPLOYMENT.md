# Ekonomikontroll – första driftmiljön och nästa kodleverans

2026-11-21. Planeringsunderlag; ingen VM/container eller applikation har skapats i detta steg. Alla namn och sökvägar nedan är generiska. Installationens verkliga adresser och uppgifter dokumenteras lokalt, inte i repot.

## Rekommenderad startprofil

En **oprivilegierad LXC med Debian 13** är förstahandsförslaget för den lilla FastAPI-/SQLite-tjänsten. Debian 13 är aktuell stable enligt [Debians versionsöversikt](https://www.debian.org/releases/), kontrollerad 2026-11-21.

| Parameter | Startförslag |
|---|---|
| Typ | Oprivilegierad LXC i Proxmox |
| Operativsystem | Debian 13, uppdaterad |
| CPU | 2 vCPU |
| Minne | 2 GiB RAM |
| Disk | 16 GiB på Proxmox-hanterad lagring |
| Nät | Privat LAN; fjärråtkomst via befintlig VPN |
| Tjänst | FastAPI/Uvicorn under systemd och separat tjänsteanvändare |
| Databas | SQLite på gästens lokala disk |
| HTTPS | Lokal reverse proxy, exempelvis Caddy |

Resurserna är våra startvärden, inte uppmätta minimikrav. En liten VM med samma CPU/minne och exempelvis 20 GiB disk är ett alternativ om separat kärna prioriteras. Proxmox dokumenterar att LXC delar värdens kärna och att oprivilegierade containrar använder UID-mappning; en full VM ger starkare isolering. [Proxmox officiella containerdokumentation](https://github.com/proxmox/pve-docs/blob/master/pct.adoc).

Appen körs direkt som tjänst i första förslaget. Det finns inget krav på Docker, GPU, bankwebbläsare eller en AI-modell i gästen. Bankavläsningen sker i användarens egen webbläsare. Containerfunktioner som nesting eller extra värdmonteringar aktiveras bara om ett konkret behov senare visas.

## Koden och driftdata

| Funktion | Generisk sökväg |
|---|---|
| Kodcheckout | `/opt/household-finance/app/` |
| Privat konfiguration | `/etc/household-finance/` |
| Databas, importer och dokument | `/var/lib/household-finance/` |
| Driftloggar | `/var/log/household-finance/` eller lokal journal |

Följ [PRIVACY.md](PRIVACY.md): verkliga data får aldrig hamna i checkouten, oavsett om gästen är VM eller LXC. Det kräver separata kataloger, inte nödvändigtvis en separat fysisk disk.

Lägg första datakatalogen på gästens hanterade disk. Proxmox anger att vanliga bind mounts inte säkerhetskopieras av `vzdump`. En separat hanterad mount måste omfattas av backupinställningen; ett bind mount behöver annan uttrycklig backup. [Proxmox dokumentation](https://github.com/proxmox/pve-docs/blob/master/pct.adoc).

Backup av appens databas ska vara konsekvent: använd databasens backupmetod eller stoppa tjänsten under kopieringen. Återläsning ska provas före verkliga ekonomidata. Samma krav gäller om hela gästen säkerhetskopieras.

## Vad som kan förberedas nu

En uppdaterad gäst med privat nätanslutning, administrativ åtkomst och diskplats räcker som grund. Konto, IP-adress, värdnamn, nycklar och faktisk backupdestination hålls i den lokala installationsdokumentationen. Inga publika portöppningar behövs för det planerade intranätet.

Före första installation behöver vi verifiera åtkomsten och välja lokal HTTPS-adress. Paketinstallation, tjänstekonfiguration och datakataloger görs när gästen är tillgänglig. Det finns ännu inget installationsskript att köra.

## Nästa avgränsade kodleverans

Miljön kan förberedas parallellt med en första fungerande kedja byggd på helt syntetiska data:

1. Datamodell, migrationer och lokal konfiguration med datakatalog utanför kodträdet.
2. JSON-import med förhandsgranskning och idempotens enligt [importkontraktet](IMPORT_CONTRACT.md).
3. Saldoprognos och en enkel översikt med fakturastatus, åtgärdsbehov och påfyllnadsvarning.

Den leveransen är klar när syntetiska fakturor och betalningar kan importeras, samma import kan köras om utan dubbletter och prognosen klarar relevanta [acceptansfall](ACCEPTANCE.md). Den ska kunna köras lokalt utan bankinloggning. Personlig panelinloggning och driftgränsen ska vara verifierade innan verkliga data används.

SEB-adaptern är ett separat spår: observera fältnamn och statusar i en befintlig ny e-faktura och en redan signerad betalning. Verkliga observationer stannar lokalt; endast syntetiska fixtures skrivs till Git. Panelprototypen behöver inte invänta denna observation eller färdig server.

## Git efter metadata-saneringen

Fortsatt utveckling ska utgå från en ny klon av den sanerade historiken. En äldre arbetskopia får inte mergeas eller pushas tillbaka utan kontroll, eftersom den kan återinföra de borttagna författaruppgifterna. Lokalt arbete som behöver sparas flyttas som granskade filändringar, inte som en sammanslagning av den gamla historiken.
