# Sundby – gemensam hushållsekonomi

Privat projekt för en gemensam ekonomipanel på hushållets intranät. Panelen visar fakturor som kräver åtgärd, planerade betalningar och kommande autogiron. Utan saldo visar den utgifter per datum och ackumulerat; med saldo visar den också saldoprognos och påfyllningsbehov. Betalningar hanteras i banken.

**Status 2026-11-21: design v0.9, panelpaket v0.4.1 och Edge-läsprov v0.1.2. Användaren har nu återrapporterat att läsprovet i Edge lyckas på den provade SEB-sidan efter rättningen för öppna skugg-DOM-komponenter. Detta avgränsade prov, SEB-bildavläsningen och det tidigare VM-provet av panelen är avslutade. Direkt panelsynk och en Nordea-läsare återstår. Bekräftelsen är ingen fullständig kontroll av alla fält, statusar eller listtäckning; verifieringsgränser och testresultat finns i designen. Repot är fortsatt privat.**

- [Kör testversionen](docs/RUNNING.md)
- [Testfil och förväntat resultat](docs/DEMO.md)
- [Design, avgränsning och aktuell projektstatus](docs/DESIGN.md)
- [Importkontrakt och första tekniska prov](docs/IMPORT_CONTRACT.md)
- [Mobil bildimport för SEB och Nordea](docs/MOBILE_IMPORT.md)
- [Prova SEB-läsaren i Edge](docs/EDGE_EXTENSION.md)
- [Verifierat SEB-underlag och kvarvarande observationer](docs/SEB_DISCOVERY.md)
- [Acceptansfall och verifieringsgränser](docs/ACCEPTANCE.md)
- [Gränsen mellan publik källkod och privata driftdata](docs/PRIVACY.md)
- [Databasval, konfiguration och verifiering](docs/DATABASE.md)
- [Driftmiljö och generiska mallar](docs/DEPLOYMENT.md)

Installatören väljer **SQLite på appens lokala disk eller PostgreSQL på en separat server**. Datamodell och migrationer delas mellan alternativen. Anslutningen anges i privat konfiguration; ingen faktisk serveradress eller hemlighet läggs i repot. Ett byte av anslutningsinställning flyttar inte befintliga data.

Den medföljande [household-demo.json](src/household_finance/demo/household-demo.json) innehåller helt påhittade kontouppgifter, fakturor, betalningar, autogiron och förväntade kontohändelser. Samma fil används av demoimporten och integrationstesterna. Visningsdatumet är **2030-11-21** så att prognosens facit kan upprepas.

Panelen har personlig inloggning och tvåstegsimport: granska först, spara sedan. En lokal räkningsplan behöver bara ett alias, så den kan användas innan ett gemensamt bankkonto finns. Utan saldo summeras återstående utgifter per dag och ackumulerat för 30/60/90 dagar; inkomster kvittas inte och säkert bokförda betalningar räknas inte igen. Okända belopp och uppskattningar syns. Ett senare importerat användbart saldo växlar samma plan till saldoprognos. Använd separata planer för olika faktiska konton, även inom samma bank.

Prova räkningsläget med `household-finance demo-init --without-balance` i en ny demodatabas. Vanlig `demo-init` kan därefter lägga till demo-saldot. Status och prognos använder samma importerade data; se [verifieringsstatus](docs/DESIGN.md#2-leveranskontrakt-och-projektstatus). Installationens privata HTTPS-adress, databasanslutning och provade backup ordnas av driftansvarig enligt [körguiden](docs/RUNNING.md).

Loggrättningen från paket **0.2.1** ingår: SQLAlchemy kunde skriva hämtade databasrader vid DEBUG trots dolda bind-parametrar. Appens råa engine-/poolloggar blockeras, medan neutrala felkoder och annan apploggning finns kvar. Rättningen verifierades då med 202 tester och kräver ingen ny schema-migration. Se [databasloggning](docs/DATABASE.md#databasloggning).

Bildimporten tar **en PNG/JPEG i taget** och visar bilden bredvid redigerbara fält. Användaren bekräftar observationstid, väljer ny eller befintlig post och granskar före sparning. Tesseract körs lokalt; manuell bildgranskning fungerar även utan OCR. SEB:s tabellförslag håller ett datum utan känd kolumnbetydelse separat tills användaren väljer rätt datumfält. Kryssrutor och knapparna Visa/Ändra/Ta bort ger ingen betalningsstatus, och liknande rader slås inte ihop. Den generella etikettolkningen och Nordea-flödet finns kvar. Två helt syntetiska exempel kan hämtas i bildpanelen; se [bildflödet](docs/MOBILE_IMPORT.md) och [demofacit](docs/DEMO.md#bildimport-med-påhittade-exempel). Testversionen gör inga bankanrop eller betalningar.

Det avgränsade [Edge-läsprovet](docs/EDGE_EXTENSION.md) är återrapporterat som lyckat. Nästa utvecklingssteg är kopplingen från tillägget till panelens granskade import, med uttryckligt vald plan och bevarad kontroll av identitet och återimport. Tillägget visar än så länge bara avläsningen lokalt. Okänd datumsemantik, status, identitet och listtäckning ska fortsatt vara tydliga.

Repot förbereds för möjlig framtida publicering. Kod och helt syntetiska exempel hör hemma här. Verkliga kontonummer, kontomappning, fakturor och saldon hör hemma i den valda privata databasen; exporter, lokala inställningar, loggar och säkerhetskopior hålls också utanför kodträdet. Med separat PostgreSQL finns databasraderna på den servern och behöver egen backup. Även maskerade verkliga underlag stannar i den privata installationen. Bankens sessionsdata samlas inte in.

Publicering är ett separat beslut. Aktiva commits använder offentlig `noreply`-identitet; kvarvarande gamla GitHub-objekt och äldre kloner måste beaktas före publicering. Se [integritetsgranskningen](docs/PRIVACY.md). Använd en ny klon för fortsatt utveckling efter omskrivningen.
