# Ekonomikontroll – SEB-läsprov 0.1.2

Ladda den här katalogen som ett okomprimerat tillägg i Edge på datorn. På `edge://extensions`: slå på **Utvecklarläge**, välj **Läs in okomprimerat / Load unpacked** och välj katalogen som innehåller `manifest.json`.

Öppna SEB:s betalningslista efter vanlig bankinloggning. Öppna tillägget och välj **Läs SEB-listan**. Rader och datumvisa kontrollsummor visas lokalt i popupen. Inga bilder behöver laddas upp. **Detta första läsprov uppdaterar inte panelen.**

Användaren har återrapporterat att det avgränsade SEB-läsprovet lyckas med 0.1.2. Den versionen söker även inuti öppna skugg-DOM-komponenter och läser deras slot-innehåll. **Teknisk lässtatus** finns kvar för framtida läsfel. Vid framtida uppdatering: byt filerna i befintlig tilläggskatalog och välj **Uppdatera / Reload** på `edge://extensions`.

Läs [provguide, datagräns och verifieringsstatus](../../docs/EDGE_EXTENSION.md). Det lyckade lokala provet ska inte begäras om igen; fullständig fält-/täckningskontroll, panelsynk och Nordea-stöd är separata kvarvarande delar. Ingen Node-installation behövs för användning. Utvecklartester: Node 24, `npm ci`, sedan `npm test`.
