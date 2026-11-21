# Edge-tillägg: första SEB-läsprovet

Tillägg **0.1.2**, 2026-11-21. Koden finns i [`extensions/edge/`](../extensions/edge/). Det här steget läser en redan öppen SEB-lista direkt från webbsidan och visar rader och datumvisa summor i tillägget. Ingen skärmbild eller OCR behövs. **Panelen uppdateras inte av detta första läsprov.** Panelpaketet är fortsatt 0.4.1.

**Lokalt prov:** användaren har återrapporterat att 0.1.2 lyckas läsa den provade SEB-sidan efter stödet för öppna skugg-DOM-komponenter. Det avgränsade läsprovet är avslutat. Bekräftelsen omfattar inte en fullständig granskning av fälttolkning, listtäckning, andra bankvyer eller panelsynk. Testresultat och återrapporterad status finns i [designen](DESIGN.md#rättning-012-för-öppna-komponenter).

## Prova på datorn med Edge

Hämta den aktuella repokopian till **datorn där Edge körs**. På `edge://extensions` slår du på **Utvecklarläge**, väljer **Läs in okomprimerat / Load unpacked** och pekar ut katalogen `extensions/edge` som innehåller `manifest.json`. Inget Node- eller Pythonpaket behöver installeras för att använda tillägget. Detta följer [Microsofts instruktion för lokala tillägg](https://learn.microsoft.com/en-us/microsoft-edge/extensions/getting-started/extension-sideloading).

Öppna sedan betalningslistan i SEB efter vanlig bankinloggning. Öppna **Ekonomikontroll – SEB-läsprov** bland tilläggen och välj **Läs SEB-listan**. Jämför antalet rader, belopp och datum med den öppna listan. Stäng popupen eller välj **Rensa** när provet är klart.

Vid uppdatering: ersätt filerna i den **befintliga tilläggskatalogen**, välj tilläggets **Uppdatera / Reload** på `edge://extensions` och öppna popupen på nytt. Versionsetiketten ska visa **Läsprov 0.1.2**. Någon ny VM-installation behövs inte.

Nordea, andra SEB-vyer och installation på mobil ingår inte i detta första tillägg. Bankvalet Nordea finns kvar i panelens bildimport. Stöd i en webbläsares API är inte ett verifierat installations- eller bankprov på telefonen.

## Vad läsprovet visar

Tillåten vy är exakt HTTPS-värden `apps.seb.se` och sökvägen `/cps/payments/payment-initiation/`, även utan avslutande snedstreck. Den kontrollen görs både före injektion och inne i målsidan. URL, fragment och frågeparametrar förs aldrig vidare till resultatet.

Läsaren söker i huvudramen och dess öppna skugg-DOM-rötter. Den följer tilldelat slot-innehåll i komponenternas ordning och hoppar över ersatt reservinnehåll och ljus-DOM som inte visas av komponenten. Där söker den synliga tabell-/ARIA-rader med märkta kolumner, eller avgränsade rader med knapparna Visa, Ändra och Ta bort. Dessa är generella strukturregler för ett första prov, **inte selektorer som verifierats mot bankens verkliga DOM**. Rader med likadana värden behålls var för sig. Okända eller ogiltiga värden blir okända; oigenkännlig struktur ger ett fel, aldrig ett lyckat besked om noll räkningar.

| Uppgift | Regel i 0.1.2 |
|---|---|
| Mottagare och belopp | Endast text från identifierad rad. Belopp räknas exakt i hundradelar med heltalssträng och `BigInt`, inte flyttal. |
| Datum | Ett giltigt synligt ISO-datum. Betydelsen sätts endast från en igenkänd uttrycklig kolumnrubrik; **Betaldatum** betyder bankens betalningsdatum. Det säger inget om uppdraget är signerat eller bokfört. Annars visas datum med okänd betydelse. |
| Valuta | Endast uttryckligt angiven SEK, EUR, USD, GBP, NOK eller DKK. Saknad valuta är obekräftad och blandas inte med en bekräftad valuta. |
| Status | En uttrycklig statusetikett kan visas som text. Normaliserad betalningsstatus är alltid okänd i läsprovet. Knappar och kryssrutor ger ingen status. |
| Identitet | Inget bank-ID konstrueras från mottagare, belopp eller datum. Radnumret är endast positionen i denna avläsning. |
| Summor | Avlästa belopp grupperas per visat datum och valuta. De är en kontrollsumma för utsnittet, inte panelens betalningsprognos. |
| Täckning | Alltid partiell. Högst 200 rader; gräns, ignorerade iframes och avvisade rader ger varning. Ingen automatisk bläddring, scrollning eller utökning av listan. |

Avläst material kan omfatta inlästa rader nedanför skärmkanten, men inte dolda element, stängda detaljer eller ännu inte inlästa sidor. Dolda komponentvärdar och slotar döljer även sina underliggande fält. Inbäddade ramars dokument och stängda skugg-DOM-rötter läses inte. Att en rad saknas bevisar inte att den är betald. Summeringen behöver jämföras med bankens avgränsning och filter.

## Behörighet och dataplacering

Manifest V3 använder endast `activeTab` och `scripting`. Ingen permanent värdbehörighet, bakgrundsprocess, automatisk innehållsinjektion, cookies-/lagringsbehörighet eller nätverksavlyssning finns. [Chromiums dokumentation](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) beskriver den tillfälliga åtkomsten efter att användaren öppnar tillägget. [Scripting-API:t](https://developer.chrome.com/docs/extensions/reference/api/scripting) används i `ISOLATED` och endast huvudramen.

DOM-behörigheten är tekniskt inte en separat läsbehörighet: skrivskyddet mot banken följer av koden och dess prov. Läsaren klickar inte, ändrar inga formulär, läser inga inloggningsfält och skickar inga bankanrop. Popupens CSP har `connect-src 'none'`. Inga bankrader skrivs till logg, webbläsarlagring, filer, urklipp eller server. Popupen använder `textContent` för banktext och håller resultatet i minnet tills det rensas eller popupen stängs; det är ingen garanti om fysisk radering ur datorns minne.

Öppna komponenter nås genom den vanliga skrivskyddade egenskapen [`Element.shadowRoot`](https://developer.mozilla.org/en-US/docs/Web/API/Element/shadowRoot). [`HTMLSlotElement.assignedNodes()`](https://developer.mozilla.org/en-US/docs/Web/API/HTMLSlotElement/assignedNodes) anger vilket innehåll som hör till en slot. Läsaren öppnar inga stängda rötter och byter inte till sidans `MAIN`-kontext.

Det interna resultatet heter `sundby-seb-read-v1`. Det är ett avgränsat läsprovsformat, **inte en fil för panelens JSON-import**. Resultatet innehåller varken kontomappning eller stabil identitet, och ska därför inte skickas till panelens befintliga commit-endpoint.

## Verifiering och nästa steg

Leveranskontrakt och faktisk provstatus samlas i [DESIGN.md](DESIGN.md#edge-läsprov-i-tillägg-010). Automatiska tester använder enbart oberoende påhittade sidor och värden. De testar tolkning, gränser, behörighetskontroller, säker textrendering och att bankens DOM förblir oförändrad. Användaren har återrapporterat ett lyckat lokalt läsprov med 0.1.2. Detta är separat från de automatiska testerna och verifierar inte generellt bankens alla vyer eller fält.

Utvecklartester körs från `extensions/edge` med Node 24 och `npm ci`, följt av `npm test`. `jsdom` är endast testberoende; tillägget laddar enbart sina egna statiska filer. Kontrollerna för bankinloggning och realdata ska aldrig automatiseras i CI.

Det återrapporterade lyckade 0.1.2-provet ska inte begäras om igen utan ett nytt konkret fel. Vid ett framtida fel där listan inte känns igen kan **Teknisk lässtatus** under felmeddelandet användas. Där visas enbart sex strukturantal och om räknegränsen nåtts. Räknarna gäller den genomgångna strukturen i huvuddokumentet inklusive öppna skugg-DOM-komponenter och tilldelade slotar. De kan även räkna dolda element och allmänna knappar/länkar; de är inte antal identifierade fakturor. Inbäddade ramar räknas men deras dokument läses inte. Högst 10 000 element räknas, med ytterligare gränser för noder och djup. En ofullständigt genomgången rad används inte som om alla dess fält hade lästs. Det hjälper att skilja en rubrikfråga från en annan sidstruktur utan att lämna ut bankens HTML, sessionsadresser eller ekonomiska uppgifter. Diagnostiken ligger endast i popupens minne och rensas med läsresultatet.

Nästa utvecklingssteg efter det avgränsade läsprovet är direkt överföring till panelens granskade import, med stabil identitet eller explicit matchning samt kontomappning. Motsvarande Nordea-läsare återstår också. Synken ska återanvända appens validerade import och separata återkalleliga panelbehörighet enligt [IMPORT_CONTRACT.md](IMPORT_CONTRACT.md#6-direkt-synk-senare). Målet är ett användarstartat synkflöde efter vanlig bankinloggning. Dessa delar är inte utförda av 0.1.2.
