# Generiska driftmallar

Mallarna är avsedda för den som utför driftsättningen. De skapar inte användare, installerar inte paket, ändrar inte brandvägg och öppnar inte någon port i den befintliga miljön.

- [household-finance.service.example](household-finance.service.example) kör paketets webbkommando som en separat tjänsteanvändare, med en worker och en loopback-port. Exempelsökvägarna motsvarar [driftplanen](../docs/DEPLOYMENT.md). Tjänsteanvändaren och den privata konfigurationen ska finnas före start.
- [Caddyfile.example](Caddyfile.example) visar privat HTTPS framför samma loopback-port. Exempelvärdnamnet fungerar inte som installationsadress; byt det i den privata kopian och sätt samma origin i appkonfigurationen. Med `tls internal` behöver klienterna lita på installationens Caddy-CA.

`app.env` kan utgå från [`.env.example`](../.env.example), men verkliga uppgifter hålls utanför Git. Systemd-mallen använder `/var/lib/household-finance` som tillåten skrivplats. Om en annan datakatalog väljs måste tjänstens `StateDirectory`/`ReadWritePaths` och appens inställning stämma överens. Lägg användarfilen i den privata datakatalogen eller en separat privat plats som appen kan läsa.

Förbered schema med migreringsbehörighet före webbtjänstens start. Den vanliga PostgreSQL-rollen behöver åtkomst till appens data men behöver inte vara serveradministratör. Tjänsten skapar inga PostgreSQL-roller eller databaser.

En backup av app-VM:n omfattar inte automatiskt en separat PostgreSQL-server. Dokumentera riktiga backupmål, certifikat, nycklar och provad återläsning i den privata driftmiljön, inte i en anpassad mall i repot.

Mallarnas syntax och avsikt bygger på [systemds körmiljöinställningar](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html), [Caddys reverse proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) och [Caddys TLS-inställningar](https://caddyserver.com/docs/caddyfile/directives/tls). Den verkliga installationens tjänststart, TLS och åtkomst verifieras av driftansvarig.
