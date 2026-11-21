# Testfil och facit

Den gemensamma testfilen är [household-demo.json](../src/household_finance/demo/household-demo.json). Den följer panelens eget JSON-format och följer också med det installerbara Pythonpaketet. `demo-init` och integrationstestet läser samma fil; det finns ingen separat kopia som kan komma ur synk.

Från paket 0.3.0 kan samma underlag också provas utan saldo med `demo-init --without-balance`. Kommandot utelämnar `balances` och använder ett separat batch-ID; det skapar ingen ny råfil. Börja med en ny demodatabas om saldot redan importerats. Vanlig `demo-init` kan senare lägga till saldot i samma demo utan extra fakturor eller betalningar.

**Alla namn, alias, ID:n, referenser, datum och belopp är helt påhittade.** Underlaget är inte en maskerad bankexport. `data_classification` är `synthetic` och `source` är `synthetic_demo`. Inga lösenord, kontonummer, bankcookies eller sessionsuppgifter finns i filen.

## Inställningar för provet

| Parameter | Testvärde |
|---|---|
| Visningsdatum | **2030-11-21** |
| Kontoalias | `demo-account` |
| Bokfört saldo | 10 000 kr |
| Disponibelt saldo | 10 000 kr |
| Buffert | 2 000 kr |
| Valuta | SEK |
| Filens storlek | 8 samlingar och 15 poster |

Datum är avsiktligt fasta. Att öppna filen långt senare med dagens datum ska ge gamla/övergångna uppgifter; ändra panelens visningsdatum till testdatumet när du vill jämföra mot facit. Det är inte nödvändigt att redigera testfilen.

## Vad filen visar

| Påhittad post | Belopp | Förväntad innebörd |
|---|---:|---|
| Exempel Vatten | 3 000 kr | Ny faktura, åtgärd krävs. Den räknas som planerad kostnad även utan signerad betalning. |
| Exempel Bredband | 500 kr | Faktura med kopplat osignerat utkast. Visas som förberedd och kräver fortfarande åtgärd. |
| Exempel Försäkring | 2 000 kr | Faktura med kopplat signerat uppdrag. Räknas som en kostnad, inte två. |
| Exempel Tidning | 500 kr | Matchad bokförd transaktion före saldoobservationen. Fakturan visas som genomförd och dras inte en gång till från startsaldot. |
| Exempel El | 950 kr | Exakt novemberavisering, kopplad till medgivande och en månadsregel om 800 kr. Novemberkostnaden blir 950 kr. |
| Exempel Stor Kostnad | 7 000 kr | Manuell kostnad med endast en förekomst i november. |
| Exempel Insättning | 5 000 kr | Förväntad insättning den 25 november, efter riskdagen. Den är en uppskattning. |
| Exempel Okänt Belopp | Okänt | Kontrollärende, inte en nollkostnad. |

De fem kända framtida utgifterna behöver täckning den **24 november**. Filen anger ett datum, inte ett påhittat bankklockslag. Autogiromedgivandenas samling är avsiktligt ofullständig. Därför ska översikten visa brister och kalla prognosen preliminär även när de kända beloppen går att summera.

## Förväntat räkningsläge utan saldo

Med visningsdatum **2030-11-21** visar räkningsläget **13 450 kr inför 24 november**. Därefter tillkommer elregelns uppskattade 800 kr den 24 december och 24 januari. Den förväntade insättningen på 5 000 kr minskar inte utgiftssumman. Den redan bokförda tidningsbetalningen räknas inte igen.

| Period | Ackumulerade återstående utgifter | Varav uppskattat |
|---|---:|---:|
| 30 dagar | 13 450 kr | 7 000 kr |
| 60 dagar | 14 250 kr | 7 800 kr |
| 90 dagar | 15 050 kr | 8 600 kr |

Panelen visar både dagens och den ackumulerade utgiften. Summan är preliminär: ett fakturabelopp och delar av autogirounderlaget är okända, och återkommande regler är uppskattningar. Saldo, riskdatum för saldobrist och påfyllningsbelopp är okända; frånvaron av saldo får inte bli ett påhittat startsaldo på noll. När vanlig `demo-init` lägger till saldot växlar panelen till saldoprognosen nedan.

## Förväntad planerad saldoprognos

Den 24 november är de kända utgifterna 3 000 + 500 + 2 000 + 950 + 7 000 = **13 450 kr**. Startsaldo 10 000 kr ger då **−3 450 kr**. Insättningen om 5 000 kr kommer dagen efter och kan inte undanröja den tidigare bristen.

| Prognoslängd | Lägsta kända saldo | Beräknat slutsaldo utan ny påfyllning | Påfyllning för 2 000 kr buffert |
|---|---:|---:|---:|
| 30 dagar | −3 450 kr | 1 550 kr | 5 450 kr före riskdagen 24 november |
| 60 dagar | −3 450 kr | 750 kr | 5 450 kr före riskdagen 24 november |
| 90 dagar | −3 450 kr | −50 kr | 5 450 kr före riskdagen 24 november |

Skillnaden mellan prognoslängderna är månadsregeln för el: 800 kr den 24 december respektive 24 januari. Den exakta novemberaviseringen ersätter bara novemberuppskattningen. Reglerna för den stora kostnaden och insättningen slutar i november.

Beloppen ovan gäller vyn **planerad** och förutsätter att den förväntade insättningen kommer. Det försiktiga scenariot kan utesluta osäker inkomst och använda elregelns övre uppskattning, 1 000 kr. Påfyllningsbeloppet är inte en garanti att pengarna räcker: ett fakturabelopp och delar av autogirounderlaget är fortfarande okända.

## Vad som verifieras automatiskt

`tests/test_demo.py` kör filen genom samma validering, förhandsgranskning, sparning och prognosfunktion som appen, mot både SQLite och en isolerad PostgreSQL. Testet kontrollerar att förhandsgranskning inte sparar ekonomiposter, att upprepad import återger samma kvitto och databasrevision samt att belopp och status stämmer med facit ovan. Det provar också demot utan saldo, återimport, 30/60/90-dagarssummorna och övergången till saldoprognos. Referenser med inledande nollor ska bevaras.

Körinstruktioner finns i [RUNNING.md](RUNNING.md) och den samlade provstatusen i [DESIGN.md](DESIGN.md#2-leveranskontrakt-och-projektstatus). Ett lyckat syntetiskt prov bevisar varken SEB-/Nordea-avläsning eller att den verkliga installationens nät, TLS och backup fungerar.
