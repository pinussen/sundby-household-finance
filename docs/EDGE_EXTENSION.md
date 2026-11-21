# Koppla Edge-tillägget till panelen

Tillägg **0.2.0** och panel **0.5.0**, 2026-11-21. Koden finns i [`extensions/edge/`](../extensions/edge/). Flödet är **Läs SEB-listan → Skicka till panelen → granska och spara**. Skärmbilder och OCR behövs inte för den stödda SEB-listan.

Användaren har redan bekräftat att läsaren 0.1.2 fungerar på den provade SEB-sidan. `reader.js` är oförändrad i 0.2.0; det godkända läsprovet ska inte begäras om igen. Nytt är kopplingen till panelens privata HTTPS-adress, uppladdningsnyckeln och mottagning/granskning. Den verkliga VM:n är inte uppdaterad eller kontaktad av utvecklingsproven. Kodens och bankprovets verifieringsgränser finns i [designen](DESIGN.md#koppling-till-panelen-paket-050-och-tillägg-020).

## Förbered panelen

Driftansvarig uppdaterar panelen till 0.5.0, kör **`household-finance db-upgrade` med installationens befintliga privata konfiguration** och startar om tjänsten. Migration `0003_extension_sync` behövs i både SQLite och PostgreSQL. Se [körguiden](RUNNING.md) för uppdateringen.

Edge-datorn ska kunna öppna panelens privata HTTPS-adress med ett certifikat som webbläsaren litar på. `https://panel.example.test` är bara en dokumentationsplatshållare. Ange installationens faktiska adress lokalt. Adressen ska vara en origin, eventuellt med port, utan undersökväg, frågeparametrar eller fragment. Privat DNS, VPN, reverse proxy och eventuell nätverksbehörighet i Edge hör till installationen.

## Koppla en gång

I panelen väljer du räkningsplan och öppnar **Avläsningar från SEB → Koppla webbläsartillägget**. Ange samma lokala namn för källpersonen som vid tidigare import, välj **E-fakturor** eller **Betalningsuppdrag**, och ange bankkontots lokala namn om vyn visar betalningar. Fakturainkorgen kan sakna källkontoalias. Välj **Skapa kopplingsnyckel**. Panelens adress och nyckeln visas för kopiering; rånyckeln kan inte hämtas igen efteråt.

I tilläggets **Koppla panelen** anger du adressen och nyckeln och väljer **Spara koppling**. Godkänn Edges tillåtelse till just panelens webbplats. Att spara kopplingen skickar inga bankrader och provar inte nyckeln mot servern; den kontrolleras när du skickar en avläsning. Adress och nyckel ligger därefter lokalt i den aktuella webbläsarprofilen.

En nyckel gäller i 90 dagar och får bara lämna in underlag för den plan, källperson och vy som valdes. Skapa en ny nyckel för ändrad avgränsning. Tillägget har en aktiv koppling i taget. **Återkalla** i panelen stoppar den gamla nyckeln. **Glöm koppling** i tillägget tar bort den lokala kopplingen och försöker ta bort webbplatsbehörigheten. Om Edge inte tar bort behörigheten visas en varning och den kan tas bort i Edges tilläggsinställningar. Detta ersätter inte serverns återkallelse.

## Använd kopplingen

Logga in i banken som vanligt och öppna den SEB-lista som nyckeln avser. Öppna tillägget och välj **Läs SEB-listan**. Kontrollera raderna och välj **Skicka till panelen**.

Efter mottagningskvittot kan du öppna panelens granskning via länken i tillägget. Panelens vanliga personliga inloggning gäller. Under **Avläsningar från SEB** finns också **Hämta avläsningar**. Utkastet är synligt för den användare som skapade nyckeln; efter import visas uppgifterna i hushållets vanliga gemensamma plan.

Välj för varje rad om den är ny eller samma post som redan finns. Valuta måste anges när den inte stod i listan; **Fyll i saknad valuta** fyller bara tomma valutafält. Kontrollera datum och status och förhandsgranska innan du sparar. Detta val krävs eftersom läsaren inte har ett bankutfärdat stabilt faktura-ID. Ett nytt läsklick kan skapa ett nytt utkast; tidigare sparade poster måste då väljas uttryckligen för att undvika dubbelregistrering.

Vid nätverksfel kan underlaget ha kommit fram utan att kvittot kom tillbaka. Försök då igen med **samma avläsning i samma öppna popup**; samma uppladdnings-ID återanvänds och ger samma utkast. Ingen automatisk omsändning sker. Ny läsning, Rensa eller stängd popup glömmer den aktuella avläsningen. Ett mottaget utkast ligger kvar i panelen i högst sju dagar och kan tas bort där.

## Installera eller uppdatera tillägget

Lägg de uppackade filerna på datorn där Edge körs. På `edge://extensions` slår du på **Utvecklarläge**, väljer **Läs in okomprimerat / Load unpacked** och pekar ut katalogen med `manifest.json`, enligt [Microsofts anvisning](https://learn.microsoft.com/en-us/microsoft-edge/extensions/getting-started/extension-sideloading). Node och Python behövs inte för tillägget.

Vid uppdatering ersätter du filerna i den befintliga tilläggskatalogen och väljer tilläggets **Uppdatera / Reload** på `edge://extensions`. Versionen ska visa **0.2.0**. Körpaketet innehåller åtta filer: `manifest.json`, `popup.html`, `popup.css`, `popup.js`, `capture.js`, `reader.js`, `panel-sync.js` och `sync-ui.js`.

Till skillnad från 0.1.2 kräver överföringen också panel 0.5.0 och den nya migrationen. Enbart byte av ZIP-filer på Edge-datorn uppdaterar inte panelen i VM:n.

## Vad läsaren faktiskt vet

Tillåten bankvy är exakt HTTPS-värden `apps.seb.se` och sökvägen `/cps/payments/payment-initiation/`, med eller utan avslutande snedstreck. Kontroll sker före injektion och inne i målsidan. URL, fragment och frågeparametrar förs aldrig vidare till observationen.

Läsaren söker i huvudramens vanliga DOM och öppna skugg-DOM-rötter, med tilldelat slot-innehåll i komponentordning. Den känner igen synliga tabell-/ARIA-rader med märkta kolumner eller avgränsade rader med Visa, Ändra och Ta bort. Det är generella strukturregler; användarens bekräftelse gäller den provade SEB-sidan.

| Uppgift | Läsarens regel |
|---|---|
| Belopp | Exakta hundradelar som heltalssträng och `BigInt`; okänt belopp förblir okänt. |
| Datum | Giltigt ISO-datum. Betydelsen sätts bara från känd kolumnrubrik. **Betaldatum** betyder bankens betalningsdatum, utan slutsats om signering eller bokföring. |
| Valuta | Endast uttrycklig SEK, EUR, USD, GBP, NOK eller DKK. Saknad valuta är obekräftad. |
| Status | Uttrycklig statustext kan visas. Normaliserad betalningsstatus är alltid okänd före granskning. Knappar och kryssrutor bevisar ingen status. |
| Identitet | Ingen bankidentitet konstrueras. Radnumret gäller bara denna avläsning. Separata rader med samma värden behålls. |
| Summor | Kontrollsummor per visat datum och valuta. Prognosen beräknas senare av panelen. |
| Täckning | Alltid partiell. Högst 200 rader; gränser, avvisade rader och ignorerade ramar ger varningar. Ingen automatisk paginering eller scrollning. |

Inlästa rader nedanför skärmkanten kan ingå. Dolda element, stängda detaljer, ännu inte inlästa sidor, iframedokument och stängda skugg-DOM-rötter läses inte. Okänd struktur ger fel, aldrig ett lyckat besked om noll räkningar. En saknad rad betyder inte att den är betald.

## Behörigheter och dataplacering

Manifest V3 använder `activeTab`, `scripting` och `storage`. `activeTab` ger tillfällig bankåtkomst efter användarhandling. Manifestet tillåter begäran om valfri HTTPS-värd, men **Spara koppling** begär bara vald panelvärd. Faktiska anrop binds även till vald port och fast uppladdningsendpoint. Ingen permanent bankbehörighet, automatisk innehållsinjektion, bakgrundsprocess, cookiebehörighet eller nätverksavlyssning används.

Läsaren kör i `ISOLATED` och huvudramen. DOM-behörigheten är tekniskt inte en särskild läsbehörighet; skrivskyddet följer av kod och prov. Läsaren klickar inte, ändrar inga formulär, läser inga inloggningsfält och gör inga bankanrop. Öppna komponenter läses via [`Element.shadowRoot`](https://developer.mozilla.org/en-US/docs/Web/API/Element/shadowRoot) och [`HTMLSlotElement.assignedNodes()`](https://developer.mozilla.org/en-US/docs/Web/API/HTMLSlotElement/assignedNodes).

Bankrader ligger i popupens minne före överföring. Serverns utkast lagras privat i vald SQLite eller PostgreSQL. Tilläggets beständiga lagring innehåller bara panelens origin och separat nyckel, avgränsat med `TRUSTED_CONTEXTS`. Det är inte kryptering mot datorns användare eller administratörer. Nyckeln ger ingen bankåtkomst; servern behåller endast dess hash. Rensning av popupens referenser är ingen garanti om fysisk radering ur datorns minne.

Popupen skickar utan cookies eller referrer, vägrar omdirigeringar och har tids-/storleksgränser. Banktext renderas med `textContent`. Rå HTML, banksessioner, bank-URL:er och bankens autentiseringsuppgifter skickas aldrig. Bankrader skrivs inte till logg, fil, urklipp eller beständig tilläggslagring av denna kod. Panelens **Kopiera nyckeln** kopierar bara den visade uppladdningsnyckeln efter användarklick.

Plattformsstödet beskrivs i [Chromiums nätverksdokumentation](https://developer.chrome.com/docs/extensions/develop/concepts/network-requests), [valfria behörigheter](https://developer.chrome.com/docs/extensions/reference/api/permissions) och [lagring](https://developer.chrome.com/docs/extensions/reference/api/storage). Det ersätter inte installationens verkliga HTTPS-/Edge-prov. [Importkontraktet](IMPORT_CONTRACT.md#6-direktöverföring-från-edge-till-panelen) beskriver API och gallring.

## Utvecklingsprov och kvarvarande arbete

Kör `npm ci` och `npm test` i `extensions/edge` med Node 24. `jsdom` är bara testberoende. Panelens formulärprov körs från reporoten med `node --test tests/browser/extension-sync.test.mjs` efter samma beroendeinstallation. Serversviten körs enligt körguiden. Det sammanhängande kontraktsprovet använder verklig JS-läsare och transportkod mot ett syntetiskt HTTP-test, SQLite och isolerad PostgreSQL. Faktiska resultat redovisas i [designen](DESIGN.md).

Vid ett nytt avläsningsfel kan **Teknisk lässtatus** visa sex begränsade strukturantal och en gränsflagga utan banktext eller HTML. Räknarna omfattar huvuddokumentet och öppna komponenter, inte iframedokument. De är strukturantal, inte antal fakturor. Diagnostiken rensas med läsresultatet.

Nästa lokala kontroll gäller den nya transporten: rätt mottagen plan, identiskt återförsök, granskad import och återkallning. Den redan fungerande läsaren behöver inte ett nytt separat godkännande. Nordea-DOM-läsare, autogiro-/saldoläsare och installation på mobil ingår inte i 0.2.0; Nordea finns kvar i panelens bildimport. Bankinloggning, signering och betalning görs fortsatt i banken.
