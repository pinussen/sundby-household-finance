# Testfil och facit

Den gemensamma testfilen är [household-demo.json](../src/household_finance/demo/household-demo.json). Den följer panelens eget JSON-format och följer också med det installerbara Pythonpaketet. `demo-init` och integrationstestet läser samma fil; det finns ingen separat kopia som kan komma ur synk.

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

## Förväntad planerad prognos

Den 24 november är de kända utgifterna 3 000 + 500 + 2 000 + 950 + 7 000 = **13 450 kr**. Startsaldo 10 000 kr ger då **−3 450 kr**. Insättningen om 5 000 kr kommer dagen efter och kan inte undanröja den tidigare bristen.

| Prognoslängd | Lägsta kända saldo | Beräknat slutsaldo utan ny påfyllning | Påfyllning för 2 000 kr buffert |
|---|---:|---:|---:|
| 30 dagar | −3 450 kr | 1 550 kr | 5 450 kr före riskdagen 24 november |
| 60 dagar | −3 450 kr | 750 kr | 5 450 kr före riskdagen 24 november |
| 90 dagar | −3 450 kr | −50 kr | 5 450 kr före riskdagen 24 november |

Skillnaden mellan prognoslängderna är månadsregeln för el: 800 kr den 24 december respektive 24 januari. Den exakta novemberaviseringen ersätter bara novemberuppskattningen. Reglerna för den stora kostnaden och insättningen slutar i november.

Beloppen ovan gäller vyn **planerad** och förutsätter att den förväntade insättningen kommer. Det försiktiga scenariot kan utesluta osäker inkomst och använda elregelns övre uppskattning, 1 000 kr. Påfyllningsbeloppet är inte en garanti att pengarna räcker: ett fakturabelopp och delar av autogirounderlaget är fortfarande okända.

## Vad som verifieras automatiskt

`tests/test_demo.py` kör filen genom samma validering, förhandsgranskning, sparning och prognosfunktion som appen, mot både SQLite och en isolerad PostgreSQL. Testet kontrollerar att förhandsgranskning inte sparar ekonomiposter, att upprepad import återger samma kvitto och databasrevision samt att belopp och status stämmer med facit ovan. Referenser med inledande nollor ska bevaras.

Körinstruktioner finns i [RUNNING.md](RUNNING.md) och den samlade provstatusen i [DESIGN.md](DESIGN.md#2-leveranskontrakt-och-projektstatus). Ett lyckat syntetiskt prov bevisar varken SEB-avläsning eller att den verkliga installationens nät, TLS och backup fungerar.
