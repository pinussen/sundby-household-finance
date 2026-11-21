# Ekonomikontroll – SEB till panelen 0.3.0

Ladda den här katalogen som ett okomprimerat tillägg i Edge på datorn. På `edge://extensions`: slå på **Utvecklarläge**, välj **Läs in okomprimerat / Load unpacked** och välj katalogen som innehåller `manifest.json`.

Öppna SEB:s betalningslista efter vanlig bankinloggning. Öppna tillägget och välj **Läs SEB-listan**. Rader och datumvisa kontrollsummor visas lokalt i popupen. De tidigare strukturreglerna för öppna komponenter finns kvar. Version 0.3.0 läser också uttryckliga referens- och statusceller.

**Befintlig koppling:** behåll adress och nyckel. Uppdatera först panelen till 0.6.0 och kör dess databasuppgradering enligt körguiden.

**Koppla panelen första gången:** skapa en separat importnyckel i den inloggade panelen. Ange panelens HTTPS-adress och nyckeln under **Koppla panelen** och välj **Spara koppling**. Tillåt enbart den valda panelens webbplats i Edge-frågan. Adressen och den begränsade importnyckeln sparas i tilläggets lokala webbläsarprofil med åtkomst endast från tilläggets egna sidor. De synkas inte till andra webbläsare. Bankens inloggning och koder ska aldrig anges här.

Efter avläsningen visar tillägget mottagaradressen. Välj **Skicka till panelen**. Panelen importerar nya kompletta poster och känner igen tidigare avlästa rader. Kvittot visar antal nya, uppdaterade, redan kända och kvar att granska. **Öppna panelen** går till översikten; **Granska osäkra rader** visas bara när något återstår. Saknad bankvaluta använder den lokala planens valuta, för närvarande SEK.

Läsresultatet är partiellt. En försvunnen eller behandlad faktura blir aldrig automatiskt betald. Referens, belopp, datum och mottagare bidrar till igenkänning; OCR ensam är inte en garanterat unik fakturaidentitet. Samma avläsning kan skickas igen, även efter ett nytt läsklick, utan att kända poster läggs till igen. Ändrade eller tvetydiga rader kan kräva granskning.

**Glöm koppling** tar bort den lokalt sparade adressen och nyckeln samt försöker ta bort webbplatsbehörigheten. Återkalla nyckeln i panelen för att spärra den på servern. **Rensa** tar bort popupens läsresultat; redan överförda underlag hanteras i panelen. Inga avlästa rader sparas i tilläggets beständiga lagring.

Tillägget begär valfri HTTPS-behörighet enbart för den konfigurerade värden. Den behörigheten kan omfatta värdens andra portar, men transporten låser varje anrop till exakt sparad HTTPS-origin och `/api/extension-sync/observations`. Omdirigeringar avvisas, cookies utelämnas och bankens sid-URL skickas aldrig. Tillägget har ingen bakgrundssynk och startar ingen överföring när det öppnas eller läser en lista.

Vid uppdatering: byt filerna i befintlig tilläggskatalog och välj **Uppdatera / Reload** på `edge://extensions`. Läs [provguide, datagräns och verifieringsstatus](../../docs/EDGE_EXTENSION.md). Det tidigare lyckade lokala läsprovet behöver inte göras om. Även kopplingen i 0.5.0/0.2.0 har godkänts. Det nya lokala provet gäller automatiska importen. Ingen Node-installation behövs för användning. Utvecklartester: Node 24, `npm ci`, sedan `npm test`.
