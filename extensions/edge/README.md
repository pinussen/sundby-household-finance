# Ekonomikontroll – SEB-läsprov 0.1.0

Ladda den här katalogen som ett okomprimerat tillägg i Edge på datorn. På `edge://extensions`: slå på **Utvecklarläge**, välj **Läs in okomprimerat / Load unpacked** och välj katalogen som innehåller `manifest.json`.

Öppna SEB:s betalningslista efter vanlig bankinloggning. Öppna tillägget och välj **Läs SEB-listan**. Rader och datumvisa kontrollsummor visas lokalt i popupen. Inga bilder behöver laddas upp. **Detta första läsprov uppdaterar inte panelen.**

Läs [provguide, datagräns och verifieringsstatus](../../docs/EDGE_EXTENSION.md). Verklig banklayout och användarens Edge-installation behöver provas lokalt. Ingen Node-installation behövs för användning. Utvecklartester: Node 24, `npm ci`, sedan `npm test`.
