# Ekonomikontroll – plan för analys, besparingar och beredskap

**Status den 7 december 2026:** Fyra planerade faser. Slutför och stabilisera bankintegrationer, transaktionsimport och befintlig funktionalitet före implementation. Omfattning och detaljerade funktionskrav finns i respektive fasärende. Underlaget är granskat mot `main` vid `7abf151`.

## Utgångsläge

| Område | Finns i projektet | Utbyggnad |
|---|---|---|
| Utgifter och inkomster | `spending.py` lagrar bokade händelser och klassificerar med regler och manuella rättningar. `financial_history.py` räknar flöden och parar interna överföringar. | Leverantörsgrupper, återkomst, avtalsvillkor och inkomstkällor. Behåll länken till ursprungshändelsen. |
| Budget och likviditet | `budget.py` jämför klassificerade utfall med kategorimål per giltighetsmånad. `forecast.build_overview` arbetar med daterade händelser. | Normaliserad månadskostnad, separata scenarioantaganden och tidsförskjutna åtgärdseffekter. |
| Avstämning och kvalitet | `bank_reconcile.py` matchar bokningar. Spending och historiken håller reda på konto, saldo och täckning. | Redovisa täckning per konto och period samt tvetydiga matchningar i varje analys. |
| Behörighet | Enligt `docs/budget-and-account-privacy.md` har personliga inloggningar i dag hushållsgemensam läsning. | Serverbaserad avgränsning av både detaljer och aggregat före privata rapporter eller AI-läsning av privata konton. |

## Arbetsordning och acceptans

### Fas 1 – Inkomst- och utgiftsanalys

Återanvänd `spending.py` (SpendingTransaction, klassificering, lokala regler), `financial_history.py` (täckning och parade överföringar), `bank_reconcile.py` (bokningsmatchning) och `budget.py` (utfall). Föreslagen utbyggnad är leverantörsalias, återkomstserie med länkar till källposter samt tidsatta och manuellt ändringsbara avtalsvillkor.

- [ ] Verifiera först ett syntetiskt kortköp med retur, kortfaktura och intern överföring. Konsumtionen ska räknas en gång och återimport ge samma utfall.
- [ ] Lägg till inkomstslag och flera inkomstkällor, återkomst med varierande text, belopp och datum samt lokal rättning som består vid omläsning.
- [ ] Visa täckning, trend och kostnadsegenskaper. En årsavgift ska fördelas över tolv månader i analysen och belasta prognosen på betalningsdagen.

[Fullständigt kravunderlag och status för fas 1](https://github.com/pinussen/sundby-household-finance/issues/8)

### Fas 2 – Besparingsanalys

Bygg på klassificering, avtalsvillkor och datatäckning från fas 1. Föreslagna objekt är förslag, källreferenser, statusövergångar och uppföljningsutfall. Versionera baslinje, antaganden och överlappande åtgärder.

- [ ] Skapa ett förslag från en verifierbar prisökning, med spårbara belopp, osäkerhet och tid till nettobesparing efter engångskostnad.
- [ ] Prova alla statusövergångar och att ett avvisat oförändrat förslag förblir avvisat vid nästa analys.
- [ ] Följ upp mot nya bokningar. Två alternativa åtgärder för samma avtal ska inte summeras som två realiserade besparingar.

[Fullständigt kravunderlag och status för fas 2](https://github.com/pinussen/sundby-household-finance/issues/9)

### Fas 3 – Risk och beredskap

Återanvänd `forecast.py` för daterade händelser, `financial_history.py` för saldo/täckning och `budget.py` för mål/utfall. Skapa separata versionshanterade scenarioantaganden, budgetnivåer och simuleringsresultat. Grundsimulering kan byggas efter fas 1 parallellt med fas 2. Import av sparåtgärder kräver fas 2.

- [ ] Testa inkomstbortfall kombinerat med ränta, bindningstid och en årsfaktura. Verifiera första kritiska datumet, maximal horisont och att originalsaldo, betalplan och månadsbudget är oförändrade.
- [ ] Låt användaren jämföra fyra budgetnivåer och simuleringar över 3, 6, 12, 24 och 36 månader. Kreditutrymme ingår aldrig i likvid buffert.
- [ ] Verifiera filter och totalsummor på serversidan före användning av privata konton. Visa osäker ersättning som antagande och saknade saldon som okända.

[Fullständigt kravunderlag och status för fas 3](https://github.com/pinussen/sundby-household-finance/issues/10)

### Fas 4 – Lokal AI och ekonomisk assistent

Bygg på behörighetsfiltrerade läsmodeller från fas 1, förslagens livscykel från fas 2 och scenarier från fas 3. Föreslagna objekt är analysuppdrag, underlagsversion, försök och schemavaliderat resultat med källreferenser. Prototypa endpointadapter mot syntetiska data parallellt när läskontraktet är stabilt.

- [ ] Verifiera timeout, återförsök, avbrott och att två jobb för samma underlag inte duplicerar förslag. Ekonomifunktionerna ska fungera när endpointen ligger nere.
- [ ] Avvisa felaktiga belopp, påhittade källreferenser och instruktioner i importerad text. Kontrollera isolering mellan användare, loggminimering och radering.
- [ ] Prova en fråga om inkomstbortfall. Underlag och belopp ska gå att återskapa och ett föreslaget scenario ska kräva godkännande före lagring.

[Fullständigt kravunderlag och status för fas 4](https://github.com/pinussen/sundby-household-finance/issues/11)

## Beslut och första arbetsuppgift

- Inför fas 1 behöver hushållet välja hur personanknutna inkomster får visas och vem som får rätta gemensamma leverantörsregler. Tveksamma klassificeringar ska kunna lämnas öppna.
- Inför fas 2 och 3 behöver användaren välja vilka kostnader som är nödvändiga, vad som får ingå i varje budgetnivå och vilka lägsta saldon som ska utlösa en varning.
- Inför fas 4 väljs lokal endpoint, resurser, körschema och lagringstid. Applikationen räknar fram beloppen. Assistenten får föreslå åtgärder och saknar mandat att genomföra bank- eller avtalsändringar.
- Första uppgiften efter stabiliseringen är att skapa ett syntetiskt referensfall för köp, retur, intern överföring och kortfaktura och stämma av det mot Spending, budget och historik. Det är kontrollen som senare analyser ska bygga på.

## Gemensam verifiering

Testa migrationer och beräkningar på isolerad SQLite och PostgreSQL med syntetiska data. Versionera antaganden och analysunderlag. Verifiera partiell historik, omimport, behörighet och uteblivna externa svar. För varje leverans dokumenteras ett manuellt panelprov, faktiskt testutfall och nästa avgränsade uppgift i fasärendet. Följ befintligt designsystem och dark mode. Utveckla på separata grenar med granskade pull requests.
