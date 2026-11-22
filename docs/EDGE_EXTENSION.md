# Koppla Edge-tillägget till panelen

Tillägg **0.5.0** och panel **0.8.0**, 2026-11-22. Koden finns i [`extensions/edge/`](../extensions/edge/). Flödet är **Läs SEB-listan → Skicka till panelen → se resultatet**. Skärmbilder och OCR behövs inte för den stödda SEB-listan.

Användaren har bekräftat SEB-läsningen, kopplingen till VM:n och fakturaimport i en installation utan demodata. Nytt i denna uppdatering är gemensamma återhämtningsbara nycklar, flikar och tydligare underlagsstatus. Läsaren för **Kommande transaktioner · Inrikes** finns sedan 0.4.0; dess verkliga bankprov är inte återrapporterat. Uppdateringen har inte installerats på den verkliga VM:n genom repoarbetet. [Designen](DESIGN.md#2-leveranskontrakt-och-projektstatus) skiljer kodprov från driftprov.

## Förbered panelen

Driftansvarig uppdaterar panelen till **0.8.0**, kör **`household-finance db-upgrade`** till `0005_managed_sync_keys` och startar om tjänsten med samma privata konfiguration och databas. Befintliga importer, nycklar och matchningar bevaras. Se [körguiden](RUNNING.md#kopplingar-och-flikar-i-080-och-edge-050).

Edge-datorn ska kunna öppna panelens privata HTTPS-adress med ett certifikat som webbläsaren litar på. `https://panel.example.test` är bara en dokumentationsplatshållare. Ange installationens faktiska adress lokalt. Adressen ska vara en origin, eventuellt med port, utan undersökväg, frågeparametrar eller fragment. Privat DNS, VPN, reverse proxy och eventuell nätverksbehörighet i Edge hör till installationen.

## Koppla en gång

**Äldre nycklar fungerar fortsatt inom sin tidigare vy.** För en gemensam nyckel för båda vyerna ersätter du den äldre nyckeln under **Kopplingar**. Det görs en gång; tilläggsuppdateringar kräver sedan inga nya nycklar.

I panelen väljer du räkningsplan och fliken **Kopplingar**. Ge kopplingen ett namn, använd samma lokala källperson som vid tidigare import och ange bankkontots lokala namn för betalningsvyn. Välj gemensam nyckel för fakturor och betalningar. Adressen och nyckeln visas för kopiering. Nya giltiga nycklar kan visas igen efter personlig inloggning; äldre hashnycklar måste ersättas för detta stöd. Listan visar antal aktiva, namn, omfattning, skapandetid, senaste användning och giltighet. Kontonummer behövs inte.

I tilläggets **Koppla panelen** anger du adressen och nyckeln och väljer **Spara koppling**. Godkänn Edges tillåtelse till just panelens webbplats. Att spara kopplingen skickar inga bankrader och provar inte nyckeln mot servern; den kontrolleras när du skickar en avläsning. Adress och nyckel ligger därefter lokalt i den aktuella webbläsarprofilen.

En nyckel gäller i 90 dagar och får lämna in avläsningar som kan importeras automatiskt inom den plan, källperson och de vyer som valdes. Den kan inte läsa paneldata eller betala något i banken. Skapa en ny nyckel för ändrad avgränsning. Tillägget har en aktiv koppling i taget. **Återkalla** i panelen stoppar den gamla nyckeln. **Glöm koppling** i tillägget tar bort den lokala kopplingen och försöker ta bort webbplatsbehörigheten. Om Edge inte tar bort behörigheten visas en varning och den kan tas bort i Edges tilläggsinställningar. Detta ersätter inte serverns återkallelse.

## Använd kopplingen

Logga in i banken som vanligt och öppna den SEB-lista som nyckeln avser. Öppna tillägget och välj **Läs SEB-listan**. Kontrollera raderna och välj **Skicka till panelen**.

Kvittot visar hur många rader som är **nya**, **uppdaterade**, **redan kända** eller **behöver granskas**. När allt är hanterat leder **Öppna panelen** till den vanliga översikten. Det krävs inget ny-/befintligval för varje rad.

Bara tvetydiga rader ligger under **Import → Avläsningar från SEB**. **Granska osäkra rader** öppnar dem efter vanlig personlig inloggning. Rader som redan importerats finns kvar om du tar bort de återstående granskningsraderna. Ett väntande underlag kan granskas i högst sju dagar.

### Så känns poster igen

Matchningen ligger i den privata databasen och skiljer mellan bank, källperson, källkonto, plan och posttyp. Den använder mottagare, exakt belopp, valuta, datum och uttrycklig referens när den finns. Nyckelbyte och ändrad radordning gör inte en redan känd faktura ny. Saknad bankvaluta använder räkningsplanens valuta, för närvarande SEK; en uttrycklig annan valuta skrivs inte om till SEK.

Flera likadana rader i samma lista behålls som flera poster. Ändrat belopp eller närliggande datum kan kräva granskning om raden kan avse en tidigare faktura. En kommande månads faktura ska inte slås ihop med den förra bara för att mottagare och OCR återkommer. OCR är ett matchningsfält, inte en garanterat unik fakturaidentitet; exempelvis beskriver [Unionen att OCR är samma varje månad](https://www.unionen.se/medlemskapet/fragor-och-svar-om-medlemsavgiften).

Utan bank-ID går två olika fakturor med helt identiska synliga fält, som aldrig syns samtidigt, inte säkert att skilja åt. Automatikens gräns framgår i [importkontraktet](IMPORT_CONTRACT.md#6-direktöverföring-från-edge-till-panelen).

Vid nätverksfel kan importen ha lyckats utan att svaret kom tillbaka. Samma öppna popup återanvänder uppladdnings-ID vid manuellt återförsök och får samma resultat. En ny läsning får nytt överförings-ID, men den privata postmatchningen känner ändå igen tidigare importerade rader. Ingen automatisk omsändning sker.

## Installera eller uppdatera tillägget

Lägg de uppackade filerna på datorn där Edge körs. På `edge://extensions` slår du på **Utvecklarläge**, väljer **Läs in okomprimerat / Load unpacked** och pekar ut katalogen med `manifest.json`, enligt [Microsofts anvisning](https://learn.microsoft.com/en-us/microsoft-edge/extensions/getting-started/extension-sideloading). Node och Python behövs inte för tillägget.

Vid uppdatering ersätter du filerna i den befintliga tilläggskatalogen och väljer tilläggets **Uppdatera / Reload** på `edge://extensions`. Versionen ska visa **0.5.0**. Körpaketet innehåller åtta filer: `manifest.json`, `popup.html`, `popup.css`, `popup.js`, `capture.js`, `reader.js`, `panel-sync.js` och `sync-ui.js`.

Uppdatera panelen och databasschemat till **0.8.0** och därefter tillägget till **0.5.0**. Byte av ZIP-filer på Edge-datorn uppdaterar inte panelen i VM:n. Tidigare v1/v2/v3-avläsningar och nycklar stöds fortsatt. Om kopplingen försvinner vid ominstallation hämtar du samma giltiga nyckel igen under Kopplingar; nya nycklar sparas återhämtningsbart på serversidan enligt integritetsguiden.

## Vad läsaren faktiskt vet

Tillåten bankorigin är exakt `https://apps.seb.se`; den kontrolleras före injektion och inne i målsidan. Den tidigare fakturaläsaren får fortfarande bara användas på `/cps/payments/payment-initiation/`, med eller utan avslutande snedstreck. För kommandevyn prövas sidans synliga struktur på samma origin: rubriken **Kommande transaktioner**, en uttryckligen aktiv **Inrikes**-flik och en avgränsad lista med **Datum, Text/mottagare, Belopp, Saldo, Mer**. Ingen ny intern sökväg antas. Andra sidor ger inget läsresultat. URL, fragment och frågeparametrar förs aldrig vidare till observationen.

Läsaren söker i huvudramens vanliga DOM och öppna skugg-DOM-rötter, med tilldelat slot-innehåll i komponentordning. Den känner igen synliga tabell-/ARIA-rader med märkta kolumner eller avgränsade rader med Visa, Ändra och Ta bort. Det är generella strukturregler; användarens bekräftelse gäller den provade SEB-sidan.

| Uppgift | Läsarens regel |
|---|---|
| Belopp | Exakta hundradelar som heltalssträng och `BigInt`; okänt belopp förblir okänt. |
| Datum | Giltigt ISO-datum. Fakturavyn använder känd kolumnrubrik; **Betaldatum** är bankens betalningsdatum utan slutsats om signering. Den specifikt identifierade kommandevyns Datum blir bankens planerade betalningsdatum. Ingen exakt täckningstid eller bokföring härleds. |
| Valuta | Läsaren anger bara uttrycklig SEK, EUR, USD, GBP, NOK eller DKK. Panelen använder planens valuta när bankfältet saknas. |
| Status | Fakturavyn kräver exakt igenkänd etikett i märkt statuskolumn och bevarar originaltexten. V3 använder den fullständigt identifierade kommandevyn som separat underlag för inlagd betalning. Generella rubriker, knappar eller kryssrutor räcker inte. |
| Referens | Synlig OCR-/referens-/fakturanummerkolumn kan läsas som text med bevarade nollor. Ingen detalj öppnas och ingen referens gissas. |
| Identitet | Ingen bankidentitet konstrueras. Radnumret gäller bara denna avläsning. Separata rader med samma värden behålls. |
| Summor | Kontrollsummor per visat datum och valuta. Prognosen beräknas senare av panelen. |
| Täckning | Alltid partiell. Högst 200 rader; gränser, avvisade rader och ignorerade ramar ger varningar. Ingen automatisk paginering eller scrollning. |

Inlästa rader nedanför skärmkanten kan ingå. Dolda element, stängda detaljer, ännu inte inlästa sidor, iframedokument och stängda skugg-DOM-rötter läses inte. Vanliga tabeller och explicita ARIA-roller stöds i kommandevyn, även i öppna komponenter. Helt omärkta div-rader känns inte igen. Okänd struktur ger fel; en identifierad lista utan utbetalningsrader ger ett särskilt besked och skickar ingen import. En saknad rad betyder inte att den är betald.

## Behörigheter och dataplacering

Manifest V3 använder `activeTab`, `scripting` och `storage`. `activeTab` ger tillfällig bankåtkomst efter användarhandling. Manifestet tillåter begäran om valfri HTTPS-värd, men **Spara koppling** begär bara vald panelvärd. Faktiska anrop binds även till vald port och fast uppladdningsendpoint. Ingen permanent bankbehörighet, automatisk innehållsinjektion, bakgrundsprocess, cookiebehörighet eller nätverksavlyssning används.

Läsaren kör i `ISOLATED` och huvudramen. DOM-behörigheten är tekniskt inte en särskild läsbehörighet; skrivskyddet följer av kod och prov. Läsaren klickar inte, ändrar inga formulär, läser inga inloggningsfält och gör inga bankanrop. Öppna komponenter läses via [`Element.shadowRoot`](https://developer.mozilla.org/en-US/docs/Web/API/Element/shadowRoot) och [`HTMLSlotElement.assignedNodes()`](https://developer.mozilla.org/en-US/docs/Web/API/HTMLSlotElement/assignedNodes).

Bankrader ligger i popupens minne före överföring. Ekonomiposter, lokala matchningar och återstående granskningsutkast lagras privat i vald SQLite eller PostgreSQL. Tilläggets beständiga lagring innehåller bara panelens origin och separat nyckel, avgränsat med `TRUSTED_CONTEXTS`. Det är inte kryptering mot datorns användare eller administratörer. Nyckeln ger ingen bankåtkomst. Servern sparar hash och återhämtningsmetadata i databasen samt en separat privat installationshemlighet i `extension-sync.key`; se [datagränsen](PRIVACY.md#tillaggsnycklar-och-utkast-i-050). Rensning av popupens referenser är ingen garanti om fysisk radering ur datorns minne.

Popupen skickar utan cookies eller referrer, vägrar omdirigeringar och har tids-/storleksgränser. Banktext renderas med `textContent`. Rå HTML, banksessioner, bank-URL:er och bankens autentiseringsuppgifter skickas aldrig. Bankrader skrivs inte till logg, fil, urklipp eller beständig tilläggslagring av denna kod. Panelens **Kopiera nyckeln** kopierar bara den visade uppladdningsnyckeln efter användarklick.

Plattformsstödet beskrivs i [Chromiums nätverksdokumentation](https://developer.chrome.com/docs/extensions/develop/concepts/network-requests), [valfria behörigheter](https://developer.chrome.com/docs/extensions/reference/api/permissions) och [lagring](https://developer.chrome.com/docs/extensions/reference/api/storage). Det ersätter inte installationens verkliga HTTPS-/Edge-prov. [Importkontraktet](IMPORT_CONTRACT.md#6-direktöverföring-från-edge-till-panelen) beskriver API och gallring.

## Utvecklingsprov och kvarvarande arbete

Kör `npm ci` och `npm test` i `extensions/edge` med Node 24. `jsdom` är bara testberoende. Panelens formulär-, flik- och underlagsprov körs från reporoten med `node --test tests/browser/*.test.mjs` efter samma beroendeinstallation. Serversviten körs enligt körguiden. Det sammanhängande kontraktsprovet använder verklig JS-läsare och transportkod mot ett syntetiskt HTTP-test, SQLite och isolerad PostgreSQL. Faktiska resultat redovisas i [designen](DESIGN.md).

Vid ett nytt avläsningsfel kan **Teknisk lässtatus** visa sex begränsade strukturantal och en gränsflagga utan banktext eller HTML. Räknarna omfattar huvuddokumentet och öppna komponenter, inte iframedokument. De är strukturantal, inte antal fakturor. Diagnostiken rensas med läsresultatet.

Det nya lokala provet gäller just kommandevyn: en entydig betalning ska kopplas till befintlig faktura och nästa läsning ska inte ge fler utgifter. Avgift/lån utan faktura ska finnas kvar som egna utbetalningar. Fakturaimporten och den fungerande HTTPS-kopplingen behöver inget nytt grundprov.

### Inlagd och betald

SEB:s dokumentation skiljer osignerade uppdrag från signerade kommande betalningar och genomförda kontohändelser. Även en borttagen e-faktura kan ligga bland behandlade. Därför markerar panelen aldrig en försvunnen faktura som betald. [SEB-underlaget](SEB_DISCOVERY.md#betalningsstatus-efter-den-fungerande-fakturaläsningen) anger källor och begränsningar.

Tillägg 0.4.0 har en separat läsare för **Kommande transaktioner · Inrikes**. Kombinationen av identifierad vy och exakt kolumnstruktur ger underlag för **Inlagd för betalning**. Det betyder en kommande kontohändelse, inte att varje rad har signerats manuellt eller redan bokförts. En entydig utbetalning kopplas till fakturan, medan avgifter och lån utan motsvarande faktura ligger kvar som egna utgifter. Ingen faktura skapas från dessa fristående rader. Olika mottagarnamn men samma belopp/datum kräver granskning; namn gissas inte ihop.

Vyn använder den gemensamma nyckeln för fakturor och betalningar, med rätt plan, källperson och lokalt källkontoalias. Äldre Betalningsuppdrag-nycklar fungerar också; en äldre nyckel som bara gäller fakturor avvisas före import. Tillägget behöver bara en aktiv koppling för de två vyerna. En behandlad e-faktura är inte i sig betalningsbevis.

Läsaren tar bara negativa belopp, omvandlar dem till exakt utbetalningsbelopp och märker partiell täckning. Positiva och nollbelopp ignoreras med varning. Kolumnen Saldo och kontoblockets kontonummer/saldorubriker läses inte som ekonomiposter. Flera kvalificerade synliga kontolistor eller ofullständigt strukturindex ger fel. Okänd DOM ger inget lyckat tomt resultat.

Syntetiska tester verifierar kodens regler; användarens skärmbild visar endast allmän struktur. Faktisk avläsning av den nya vyn återstår hos användaren. **Kontots historik har ännu ingen läsare.** Bokförd och matchad betalning krävs fortsatt för status Genomförd; försvunna rader är inget sådant bevis.

Nordea-DOM, särskild autogiro-/saldoläsare och installation på mobil ingår inte i 0.5.0; Nordea finns kvar i panelens bildimport. Bankinloggning, signering och betalning görs fortsatt i banken.
