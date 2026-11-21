# Edge-tillägg: första SEB-läsprovet

Tillägg **0.1.0**, 2026-11-21. Koden finns i [`extensions/edge/`](../extensions/edge/). Det här steget läser en redan öppen SEB-lista direkt från webbsidan och visar rader och datumvisa summor i tillägget. Ingen skärmbild eller OCR behövs. **Panelen uppdateras inte av detta första läsprov.** Panelpaketet är fortsatt 0.4.1.

## Prova på datorn med Edge

Hämta den aktuella repokopian till **datorn där Edge körs**. På `edge://extensions` slår du på **Utvecklarläge**, väljer **Läs in okomprimerat / Load unpacked** och pekar ut katalogen `extensions/edge` som innehåller `manifest.json`. Inget Node- eller Pythonpaket behöver installeras för att använda tillägget. Detta följer [Microsofts instruktion för lokala tillägg](https://learn.microsoft.com/en-us/microsoft-edge/extensions/getting-started/extension-sideloading).

Öppna sedan betalningslistan i SEB efter vanlig bankinloggning. Öppna **Ekonomikontroll – SEB-läsprov** bland tilläggen och välj **Läs SEB-listan**. Jämför antalet rader, belopp och datum med den öppna listan. Stäng popupen eller välj **Rensa** när provet är klart.

Om du installerar ny kod i samma katalog, välj tilläggets **Uppdatera / Reload** på `edge://extensions` och öppna popupen på nytt.

Nordea, andra SEB-vyer och installation på mobil ingår inte i detta första tillägg. Bankvalet Nordea finns kvar i panelens bildimport. Stöd i en webbläsares API är inte ett verifierat installations- eller bankprov på telefonen.

## Vad läsprovet visar

Tillåten vy är exakt HTTPS-värden `apps.seb.se` och sökvägen `/cps/payments/payment-initiation/`, även utan avslutande snedstreck. Den kontrollen görs både före injektion och inne i målsidan. URL, fragment och frågeparametrar förs aldrig vidare till resultatet.

Läsaren söker synliga tabell-/ARIA-rader med märkta kolumner, eller avgränsade rader med knapparna Visa, Ändra och Ta bort. Dessa är generella strukturregler för ett första prov, **inte selektorer som verifierats mot bankens verkliga DOM**. Rader med likadana värden behålls var för sig. Okända eller ogiltiga värden blir okända; oigenkännlig struktur ger ett fel, aldrig ett lyckat besked om noll räkningar.

| Uppgift | Regel i 0.1.0 |
|---|---|
| Mottagare och belopp | Endast text från identifierad rad. Belopp räknas exakt i hundradelar med heltalssträng och `BigInt`, inte flyttal. |
| Datum | Ett giltigt synligt ISO-datum. Betydelsen sätts endast från en igenkänd uttrycklig kolumnrubrik; annars visas det som datum med okänd betydelse. |
| Valuta | Endast uttryckligt angiven SEK, EUR, USD, GBP, NOK eller DKK. Saknad valuta är obekräftad och blandas inte med en bekräftad valuta. |
| Status | En uttrycklig statusetikett kan visas som text. Normaliserad betalningsstatus är alltid okänd i läsprovet. Knappar och kryssrutor ger ingen status. |
| Identitet | Inget bank-ID konstrueras från mottagare, belopp eller datum. Radnumret är endast positionen i denna avläsning. |
| Summor | Avlästa belopp grupperas per visat datum och valuta. De är en kontrollsumma för utsnittet, inte panelens betalningsprognos. |
| Täckning | Alltid partiell. Högst 200 rader; gräns, ignorerade iframes och avvisade rader ger varning. Ingen automatisk bläddring, scrollning eller utökning av listan. |

Avläst material kan omfatta inlästa rader nedanför skärmkanten, men inte dolda element, stängda detaljer eller ännu inte inlästa sidor. Att en rad saknas bevisar inte att den är betald. Summeringen behöver jämföras med bankens avgränsning och filter.

## Behörighet och dataplacering

Manifest V3 använder endast `activeTab` och `scripting`. Ingen permanent värdbehörighet, bakgrundsprocess, automatisk innehållsinjektion, cookies-/lagringsbehörighet eller nätverksavlyssning finns. [Chromiums dokumentation](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) beskriver den tillfälliga åtkomsten efter att användaren öppnar tillägget. [Scripting-API:t](https://developer.chrome.com/docs/extensions/reference/api/scripting) används i `ISOLATED` och endast huvudramen.

DOM-behörigheten är tekniskt inte en separat läsbehörighet: skrivskyddet mot banken följer av koden och dess prov. Läsaren klickar inte, ändrar inga formulär, läser inga inloggningsfält och skickar inga bankanrop. Popupens CSP har `connect-src 'none'`. Inga bankrader skrivs till logg, webbläsarlagring, filer, urklipp eller server. Popupen använder `textContent` för banktext och håller resultatet i minnet tills det rensas eller popupen stängs; det är ingen garanti om fysisk radering ur datorns minne.

Det interna resultatet heter `sundby-seb-read-v1`. Det är ett avgränsat läsprovsformat, **inte en fil för panelens JSON-import**. Resultatet innehåller varken kontomappning eller stabil identitet, och ska därför inte skickas till panelens befintliga commit-endpoint.

## Verifiering och nästa steg

Leveranskontrakt och faktisk provstatus samlas i [DESIGN.md](DESIGN.md#edge-läsprov-i-tillägg-010). Automatiska tester använder enbart oberoende påhittade sidor och värden. De testar tolkning, gränser, behörighetskontroller, säker textrendering och att bankens DOM förblir oförändrad. De bevisar inte den verkliga SEB-layouten eller installation i användarens Edge.

Utvecklartester körs från `extensions/edge` med Node 24 och `npm ci`, följt av `npm test`. `jsdom` är endast testberoende; tillägget laddar enbart sina egna statiska filer. Kontrollerna för bankinloggning och realdata ska aldrig automatiseras i CI.

Nästa lokala kontroll är att läsa den redan öppna SEB-listan med tillägget och jämföra raderna. Återrapportera om listan hittas och om antal/belopp stämmer; dela inte bankens HTML, sessionsadresser eller andra privata uppgifter i repot. Om strukturen inte känns igen behöver just den layouten beskrivas lokalt innan läsaren kan justeras.

Efter verifierad avläsning återstår direkt överföring till panelen, stabil identitet/matchning, kontomappning och motsvarande Nordea-läsare. Synken ska återanvända appens validerade import och separata återkalleliga panelbehörighet enligt [IMPORT_CONTRACT.md](IMPORT_CONTRACT.md#6-direkt-synk-senare). Målet är ett användarstartat synkflöde efter vanlig bankinloggning. Dessa delar är inte utförda av 0.1.0.
