# Ekonomikontroll – till panelen 0.7.3

Samma Edge-tillägg läser SEB, Nordea och Kivra. Öppna sidan efter din vanliga inloggning, välj **Läs den öppna sidan** och därefter **Skicka till panelen**. Raderna visas först lokalt i popupen. Betalningar godkänns hos banken eller Kivra.

## Installera eller uppdatera

Uppdatera panelen till **0.9.0** först och kör `household-finance db-upgrade` till `0006_provider_sources` med installationens befintliga privata konfiguration. Se [körguiden](../../docs/RUNNING.md).

Vid en tilläggsuppdatering: ersätt filerna i den befintliga katalogen och välj **Uppdatera / Reload** på `edge://extensions`. Vid första installationen: slå på **Utvecklarläge**, välj **Läs in okomprimerat / Load unpacked** och välj katalogen som innehåller `manifest.json`. Ingen Node-installation behövs för användning.

## Vyer som läsaren kan känna igen

| Källa | Vy och krav |
|---|---|
| SEB | Befintlig fakturalista samt **Kommande transaktioner · Inrikes**, en avgränsad kontolista. Kommandevyn läser datum, mottagare och negativa utbetalningsbelopp. |
| Nordea | Fakturor och **Kommande uppdrag** i semantiska tabeller eller ARIA-tabeller med uttryckliga kolumnrubriker. Betalningsrader behöver en egen igenkänd status och betalningsdatum. Vyns rubrik ensam bevisar ingen signering. |
| Kivra | Fakturor i en semantisk tabell, eller en öppnad faktura med tydliga etikett/värde-par (`dt`/`dd`). Mottagare, positivt belopp och daterat förfallo-/betalningsfält måste kunna identifieras. |

Tillägget läser endast de exakta webbplatserna `https://apps.seb.se`, `https://netbank.nordea.se` och `https://inbox.kivra.com`. Det går inte in i inloggningsvyer, PDF-filer eller inbäddade ramar. Öppna skugg-DOM-komponenter och slotar ingår. Okänd eller tvetydig struktur ger ett läsfel, utan en gissad import.

**SEB:s fakturor, kommande uppdrag och omläsning utan dubbletter är bekräftade av användaren i riktig körning. Nordea och Kivra behöver sitt första lokala layoutprov.** Syntetiska prover visar läsarreglernas beteende, inte att dessa tjänsters nuvarande DOM följer dem.

## Spara kopplingar för varje källa

Under panelens **Kopplingar** väljer du källa, räkningsplan och person. Använd samma lokala personnamn för den personens olika källor. SEB och Nordea får en gemensam nyckel för fakturor och betalningar samt ett lokalt namn för kontot där betalningar dras. Kivra får en fakturanyckel utan bankkontoalias.

I tilläggets **Koppla panelen** väljer du **Sparad koppling för**, anger panelens HTTPS-adress och den källans importnyckel och väljer **Spara koppling**. Tillåt panelens webbplats i Edge-frågan. Nästa lyckade avläsning väljer själv den källans sparade koppling. Ett manuellt källbyte rensar aktuellt läsresultat.

Adresser och nycklar sparas separat i webbläsarprofilen, med åtkomst endast från tilläggets egna sidor. Den tidigare SEB-kopplingen ligger kvar i sin ursprungliga lagringsplats; uppdateringen kräver ingen ny SEB-nyckel. Nordea- eller Kivra-underlag skickas aldrig med den valda SEB-nyckeln. En felaktigt inklistrad nyckel avvisas också av panelens källkontroll.

Om tillägget ominstalleras kan samma giltiga nyckel hämtas igen under panelens **Kopplingar**. Nycklar gäller i 90 dagar och kan ersättas eller återkallas. Panelens privata `extension-sync.key` hör till installationens backup tillsammans med databasen; den ska inte kopieras till tillägget.

## Status, återläsning och matchning

Nya kompletta rader importeras automatiskt, och tidigare avlästa rader känns igen. Kvittot visar nya, uppdaterade, oförändrade och osäkra rader. Endast osäkra kopplingar behöver granskas i panelen. En faktura som även förekommer i en annan källa kan behöva kopplas till den tidigare fakturan eller bankbetalningen för att kostnaden ska räknas en gång. OCR ensam är inte en unik fakturaidentitet.

Kivras status återges som observerad text. **Hanterad** bekräftar ingen betalning; **Obetald** säger bara att den inte har betalats genom Kivra. Nya fakturaobservationer från Kivra och Nordea har därför okänd betalningsstatus i denna import. En kopplad bankbetalning ger betalningsunderlaget. Nordea-betalningar kräver uttrycklig status i den lästa raden.

Fullständigheten är obekräftad: endast inlästa, synliga rader ingår, högst 200. En försvunnen rad blir aldrig automatiskt betald eller borttagen. Saknad valuta använder planens valuta med markerat antagande. Flera kontolistor eller otydliga fält kräver en mer avgränsad läsning.

**Glöm koppling** tar bort den valda källans sparade adress och nyckel. Panelens webbplatsbehörighet behålls om en annan sparad koppling använder samma värd. Återkalla i panelen för att spärra nyckeln på servern. **Rensa** tömmer popupens läsresultat; redan överförda underlag finns kvar i panelen.

## Datagräns och utveckling

Avlästa rader sparas inte i tilläggets beständiga lagring. Efter användarens Skicka-handling överförs de godkända finansiella fälten, källtyp, avläsningstid och begränsade läsdiagnoser till panelen. Bankkakor, koder, rå HTML, dokument och bank-URL:er varken lagras eller skickas av tillägget. Privat ekonomiinnehåll stannar i installationens privata databas och driftlagring, utanför repot.

Valfri HTTPS-behörighet begärs endast för den konfigurerade panelvärden. Varje anrop är dessutom låst till exakt sparad origin och `/api/extension-sync/observations`, utan cookies eller omdirigeringar. Ingen bakgrundssynk eller automatisk överföring startas när tillägget öppnas.

Läs [datagräns och verifieringsstatus](../../docs/EDGE_EXTENSION.md). Utvecklartester använder helt uppfunna data: Node 24, `npm ci`, sedan `npm test`. De nio runtimefilerna behöver inga externa JavaScript-bibliotek vid användning.


## 0.7.3 – lokalt omprov
Nordea: numrerade flikar och en enda fullbreddsrubrik för kontot stöds; en andra kontogrupp avvisas. Kivra: enskilda fakturakort måste ha egna märkta belopp, datum och mottagare. Om betalningsöversikten inte har dessa, öppna en enskild faktura i inkorgen. Inga verkliga DOM-prov är verifierade ännu.

0.7.3: Nordea desktop NWCC-komponenter med tvåradig gruppstruktur och separat DIV-värde/SPAΝ-etikett. Mobilvyn och Kivras verkliga detaljstruktur återstår att verifiera.

0.7.3: Kivras enskilda fakturavy kan identifieras via titel, avsändare/mottagningsdatum, beloppsrubrik, uttrycklig förfallodag, status och OCR under Fakturadetaljer. Bankgiro och dokumentförhandsvisning är inte källor för referensen. Verkligt omprov återstår; inkorg och betalningsdialog utan säkra individuella fält stöds inte som fullständig fakturaimport.

0.7.3: den identifierade fakturapanelen i Kivra får ligga i ASIDE. Övriga sidopaneler och dokumentförhandsvisning är fortsatt exkluderade. Verkligt omprov krävs.


## 0.8.0 – lokal feldiagnostik
Vid läsfel sparas en validerad felrapport lokalt i webbläsarprofilen. Öppna Sparad feldiagnostik och välj Kopiera felrapport. Historiken begränsas till 12 fel och sju dagar (gallras vid nästa användning); Radera felhistorik tar bort den direkt. Nordea och Kivra har detaljerade kontrollsteg; SEB behåller sina strukturräknare. Inga fakturavärden, rå HTML, sessionsuppgifter eller URL:er sparas i rapporterna. Ingen ändring av behörigheter, panelprotokoll eller databas krävs. Om popupen stängs innan avläsningen återkommer kan den senaste rapporten saknas. 

0.8.1: observerad Nordea-struktur innehåller extra ARIA-cell; NWCC-TD3-kolumner används i utgående betalningar, både fyra och fem kolumner stöds. Kivra kräver ett unikt belopp och en unik förfallodag i fakturans sammanfattningspanel, oberoende av närmaste wrapper. Nya diagnostikkoder anger antalet kolumner och belopps-/datumkandidater. Kivras inkorg utan fakturadetaljer är ännu inte stödd. Verkligt omprov återstår.

0.8.2: Nordea tolkar även uppdelade datum- och beloppstexter, kända fältetiketter och upprepade likvärdiga värden i mappade NWCC-celler. Motstridiga värden avvisas. Diagnostiken visar bara antal, längder och formflaggor. Verklig textrepresentation ännu inte observerad. Kivras 0.8.1-prov gav ingen identifierad fakturavy; ingen ytterligare Kivra-parserändring i denna version.

0.8.3: Kivra läser unika beloppsrubriker och förfallodagar inom identifierad fakturapanel även när renderad text skiljer sig från nodtext eller sammanfattningens DOM-ordning avviker. En separat ASIDE med komplett sammanfattning kan användas endast när detaljpanelen saknar sammanfattning och en enda sådan panel identifieras. Fler strukturflaggor vid fel; ingen rå text. Verkligt omprov återstår. Betalningslistor utan individuell belopps-/datum-/avsändarinformation importeras inte.

0.8.4: i mappade Nordea NWCC datum-/beloppsceller provas även en fysisk textrepresentation som utesluter klippta skärmläsarbeskrivningar och tillåter visuella aria-hidden värden. Motstridiga fullständiga värden avvisas. Nya felhändelser visar nodstruktur och typflaggor, aldrig värden. Detta är en hypotes baserad på observerade långa celltexter; verkligt omprov krävs. Kivra 0.8.3 enskild faktura har bekräftats av användaren och är oförändrad.

0.9.0: Massinläsning från Kivra läser upp till 40 redan öppnade fakturaflikar i samma fönster efter uttryckligt klick och eventuell exakt Kivra-värdbehörighet. Tillfällig behörighet tas bort efter avläsningen om möjligt; ingen bakgrundsläsning eller navigering. Identiska fakturauppgifter i flera flikar avvisas som osäkra. Överföring kräver fortfarande Skicka till panelen. Direkt navigering från fakturalistan är ännu inte verifierad; feldiagnostik beskriver nu länkstruktur med fasta kodvärden utan URL:er eller dokument-ID:n.

0.9.1: När SEB visar flera konton under Kommande transaktioner → Inrikes, markera text i en betalningsrad i rätt kontos tabell innan du öppnar tillägget. En avläsning gäller ett konto. Kontrollera att panelkopplingen gäller samma konto innan du skickar. Alternativt öppna kontots Transaktioner och expandera Kommande transaktioner. Tillägget läser gruppens daterade uttag och utesluter gruppsumman, reservationer och historik. Kontovyn kräver panelstöd för källan `seb_account_upcoming`.
