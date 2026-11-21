# Ekonomikontroll – SEB till panelen 0.2.0

Ladda den här katalogen som ett okomprimerat tillägg i Edge på datorn. På `edge://extensions`: slå på **Utvecklarläge**, välj **Läs in okomprimerat / Load unpacked** och välj katalogen som innehåller `manifest.json`.

Öppna SEB:s betalningslista efter vanlig bankinloggning. Öppna tillägget och välj **Läs SEB-listan**. Rader och datumvisa kontrollsummor visas lokalt i popupen. Den accepterade läsaren från 0.1.2 är oförändrad.

**Koppla panelen:** skapa en separat importnyckel i den inloggade panelen. Ange panelens HTTPS-adress och nyckeln under **Koppla panelen** och välj **Spara koppling**. Tillåt enbart den valda panelens webbplats i Edge-frågan. Adressen och den begränsade importnyckeln sparas i tilläggets lokala webbläsarprofil med åtkomst endast från tilläggets egna sidor. De synkas inte till andra webbläsare. Bankens inloggning och koder ska aldrig anges här.

Efter avläsningen visar tillägget mottagaradressen. Välj **Skicka till panelen** för att överföra de visade raderna och sedan **Öppna granskningen**. Logga in i panelen och granska identitet, datum, valuta och status innan underlaget importeras. Läsresultatet är partiellt och innebär ingen bekräftelse på att en betalning är utförd. Ett osäkert kvitto kan prövas igen med samma läsresultat utan att ett nytt överförings-ID skapas. En ny avläsning får ett nytt ID.

**Glöm koppling** tar bort den lokalt sparade adressen och nyckeln samt försöker ta bort webbplatsbehörigheten. Återkalla nyckeln i panelen för att spärra den på servern. **Rensa** tar bort popupens läsresultat; redan överförda underlag hanteras i panelen. Inga avlästa rader sparas i tilläggets beständiga lagring.

Tillägget begär valfri HTTPS-behörighet enbart för den konfigurerade värden. Den behörigheten kan omfatta värdens andra portar, men transporten låser varje anrop till exakt sparad HTTPS-origin och `/api/extension-sync/observations`. Omdirigeringar avvisas, cookies utelämnas och bankens sid-URL skickas aldrig. Tillägget har ingen bakgrundssynk och startar ingen överföring när det öppnas eller läser en lista.

Vid uppdatering: byt filerna i befintlig tilläggskatalog och välj **Uppdatera / Reload** på `edge://extensions`. Läs [provguide, datagräns och verifieringsstatus](../../docs/EDGE_EXTENSION.md). Det tidigare lyckade lokala läsprovet behöver inte göras om. VM-installation och faktisk överföring verifieras separat lokalt. Ingen Node-installation behövs för användning. Utvecklartester: Node 24, `npm ci`, sedan `npm test`.
