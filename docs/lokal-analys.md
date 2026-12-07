# Prova lokal analys

Välj **Utgifter → Lokal ekonomisk analys**, välj månad och tryck **Analysera månad**. Vyn analyserar hushållets importerade SEK-poster på alla konton. Den fungerar med modellstödet avstängt. En tom månad ska visa saknat underlag. Med två månader med bokningar kan rapporten visa skillnaden i observerade nettoutgifter. Täckningen behöver granskas för båda perioderna.

Modellstödet väljs i serverns privata konfiguration. Första inkopplingen stöder ett OpenAI-kompatibelt chat completions-API på en numerisk loopback-adress på samma värd. Exempel:

```ini
HOUSEHOLD_FINANCE_AI_URL=http://127.0.0.1:8080/v1/chat/completions
HOUSEHOLD_FINANCE_AI_MODEL=local-model
HOUSEHOLD_FINANCE_AI_TIMEOUT=15
```

Ange namnet som den lokala inferenstjänsten tillhandahåller. Utelämna URL för att stänga av anrop. Ett jobb i taget per appinstans, total tidsgräns 1–60 sekunder, begränsad svarsstorlek, inga omdirigeringar och ingen miljöproxy. Endpointen får endast fasta observations-ID:n, antal och uträknade belopp. Modellen väljer observations-ID:n i prioritetsordning. Applikationen kontrollerar svaret och skriver ut de räknade beloppen själv. Resultat visas på begäran utan lagring. En otillgänglig tjänst eller ogiltigt svar lämnar de deterministiska observationerna tillgängliga.

## Fortsättning i ärende #11

- Prova ett riktigt lokalt modellval på syntetiskt underlag. Mät svarstid, korrekta referenser och kontextgräns. Besluta om åtkomstskydd innan separat inferensvärd stöds.
- Lägg till behörighetsfiltrerade läsoperationer innan privata konton öppnas för analys. Testa två användare med åtskilda konton och aggregat.
- Koppla validerade observationer till förslagen i fas 2 och scenarierna i fas 3. Alla belopp ska kunna räknas om och användaren ska godkänna sparande av ett scenario.
- Lägg till jobbhistorik, underlagsversion, återförsök, avbrott, gallring och ställbart schema. Testa deduplicering mellan jobb och bevara panelens tillgänglighet vid modellfel.
