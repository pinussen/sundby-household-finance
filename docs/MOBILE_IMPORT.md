# Mobil avläsning från SEB och Nordea

Paket **0.4.0**, design 0.8. **Bildimport finns i panelen för SEB och Nordea**, med lokal OCR, redigerbar granskning och samma validerade import som JSON-flödet. Tolkningsreglerna läser generella etiketter; de är ännu inte provade mot bankernas verkliga vyer. **Skärmbildsvägen från mobilbanken är blockerad i ett rapporterat lokalt prov.** Samlad verifieringsstatus finns i [DESIGN.md](DESIGN.md#2-leveranskontrakt-och-projektstatus).

## Insamling: verifiera webbläsarvägen först

Vid lokalt prov 2026-11-21 rapporterades att skärmbilder inte går att ta i mobilbanken. Rapporten fastställer inte bank, operativsystem eller appversion. Fyndet gäller den provade miljön och ska inte generaliseras till alla SEB- eller Nordea-appar. Mobilappens skärmbilder ska därför inte längre vara en förutsättning för nästa skarpa prov.

Nästa avgränsade prov är att öppna en befintlig fakturas detaljvy i bankens officiella internetbank via mobilens vanliga webbläsare och kontrollera om en läsbar skärmbild går att ta där. SEB beskriver sin internetbank som anpassad för mobil, surfplatta och dator; Nordea anger stöd för webbläsare på både iOS och Android. Det belägger webbåtkomst, inte fungerande skärmbilder i den aktuella miljön. Vid behov provas internetbanken på dator. Först när en användbar bankvy kan samlas in återupptas avläsningsprovet. [SEB:s beskrivning](https://seb.se/juridik-och-sakerhet/tillganglighet/tillganglighetsredogorelse-for-internetbanken-privat), [Nordeas tekniska förutsättningar](https://www.nordea.se/privat/produkter/mobilbank-internetbank/internetbanken.html), kontrollerade 2026-11-21.

Bildflödet i 0.4.0 accepterar PNG/JPEG oavsett om bilden kommer från mobil eller dator. En vanlig skärmbild av en bankvy i webbläsaren kräver därför ingen ny transportkod; bildens läslighet och tolkning behöver fortfarande verifieras. Bankinloggning och verkliga underlag stannar hos användaren.

Faktura-PDF är en möjlig separat källa: SEB beskriver sparande som PDF, och Nordea beskriver att **Visa faktura** i nätbanken öppnar den bifogade fakturan som PDF. **PDF-import är inte implementerad i 0.4.0.** En faktura visar inte i sig om bankens uppdrag just nu är osignerat, signerat, misslyckat eller bokfört. Ett framtida PDF-flöde behöver skilja fakturadokument (`issuer_document`) från bankens aktuella statusvy (`bank_ui`); att bara konvertera fakturan till PNG löser inte denna skillnad. Saldo och kommande autogirodragningar behöver också egna observationer. [SEB e-faktura](https://seb.se/privat/betalningar-konton-och-kort/betala-rakningar/e-faktura), [Nordea e-faktura](https://www.nordea.se/privat/kundservice/fragor-svar-efaktura.html), kontrollerade 2026-11-21.

## Flöde och avgränsning

I den inloggade panelens bildimport väljer användaren bank, källperson, lokal räkningsplan och typ av vy. En vanlig bildväljare tar emot **en PNG- eller JPEG-bild per jobb**. Servern validerar bildinnehållet, inte bara filändelsen. Gränsen är **8 MiB, 16 miljoner pixlar och 8 192 pixlar på längsta sidan**. Flerbildsfiler avvisas. PDF och HEIC ingår inte.

De fem vyerna är fakturor, betalningar, kommande autogirodragningar, bokförda transaktioner och saldo. För andra vyer än fakturor krävs ett lokalt källkontoalias, så att observationen anger vilket bankkonto den avser. Ett autogiromedgivande är ingen viss dragning och ska inte registreras som en sådan.

Tesseract körs lokalt i installationen. Bilden visas tillsammans med redigerbara förslag. Den första tolken läser generella svenska etiketter och ger ett försiktigt förslag för en detaljvy; den har ingen verifierad automatisk uppdelning av bankernas listor. Användaren rättar eller lägger till poster, högst **50 per jobb**, och kontrollerar belopp, valuta, referens, datum och status. OCR:s confidence-värden är stöd för granskning, inte bevis för att uppgifterna är rätt. Originalstatus bevaras; användaren väljer uttryckligen faktura- och betalningsstatus.

Om Tesseract saknas eller misslyckas fungerar manuell granskning av bilden ändå. Om det svenska språkpaketet saknas visas en varning och tillgängligt engelskt språk kan användas. Installation beskrivs i [körguiden](RUNNING.md#bildimport-i-paket-040). Ingen bild eller OCR-text skickas till en extern tolkningstjänst.

Varje rad kräver ett uttryckligt val: **ny post eller samma som en tidigare importerad post**. Användaren bekräftar också observationstid, kontomappning och att uppgifterna har granskats. Därefter skapas en förhandsgranskning; en separat bekräftelse sparar dess innehåll. Redigering kräver en ny förhandsgranskning. Appen skickar inga betalningar till banken.

## Identitet, datum och täckning

| Fråga | Implementerad regel |
|---|---|
| Bank och transport | `source` är `seb` eller `nordea`; `parser_version` är `image-review-v1`. Transporten blir inte en separat bankidentitet. |
| Personlig fakturainkorg | `source_user_alias` behålls. Befintliga fakturor väljs inom samma bank, plan och källperson. Panelinloggning ger ingen bankbehörighet. |
| Exakt samma bild igen | Originalets SHA-256 och bank, källperson samt lokal plan ger ett deterministiskt `image-v1-...`-batch-ID. Befintligt importkvitto ger återförsök utan en ny kostnad, även om processen avbröts efter commit men före bildgallring. |
| Ny eller beskuren bild av samma post | Användaren väljer uttryckligen en befintlig post. Dess stabila `source_record_id` återanvänds. Ingen automatisk sammanslagning görs på liknande namn, belopp eller referens. |
| Ny lokal post | Servern skapar ett stabilt `local-image-v1:...`-ID. Det är ett lokalt ID, inte bankens faktura-ID. ID och kvitto ligger i den privata databasen; ingen ny databasmigration krävs. |
| Överlapp och liknande betalningar | Samma befintliga post kan inte väljas två gånger i ett jobb. Två skilda betalningsuppdrag behålls som två poster om användaren väljer nya. |
| Koppling | Betalning kan kopplas till en tidigare importerad faktura; andra tillåtna relationer använder tidigare importerad betalning. Mål måste ha rätt typ och samma bank och plan. Nya rader i samma bildjobb kan inte länkas till varandra i denna version. |
| Observationstid | Användaren anger och bekräftar när vyn observerades. Tidpunkten behöver tidszon och får inte ligga efter jobbets uppladdningstid. Filnamn och filtid används inte som bevis. En äldre observation skriver inte över nyare data. |
| Datum och belopp | Förfallodag, bankens betalningsdag och täckningsgräns hålls isär. Okända värden är `null`, inte noll. Referenser behåller inledande nollor. Webben skickar öresbelopp som heltalssträngar för exakt konvertering på servern. |
| Täckning | Varje bildsamling är alltid `partial`, med faktiskt antal granskade poster och varningen `PARTIAL_SCREENSHOT`. En saknad rad bevisar inte betalning. |
| Senaste granskning | Bara jobbets senaste förhandsgranskning kan sparas. Saknas jobbet får endast ett redan sparat kvitto återges; ingen ny import göras. JSON-flödets commit-endpoint kan inte användas för att kringgå bildgranskningen. |

Befintliga kopplingar bevaras när en senare observation utelämnar dem. Äldre uppgifter eller en bild med färre synliga rader får inte radera tidigare kostnader. Se [importkontraktet](IMPORT_CONTRACT.md).

Importmålet kan vara en lokal räkningsplan utan saldo. Källkonton och personliga inkorgar hålls ändå avgränsade. Bildtolkningen konstruerar inget startsaldo för att fylla ett saknat fält.

## Privat lagring och gallring

Bildjobb finns i `image-jobs/` under installationens privata datakatalog, utanför checkouten. Kataloger får rättighet **0700**, filer **0600** och lokalt tilldelade namn. Bilden avkodas och kodas om till PNG utan originalets metadata. Endast inloggad ägare får läsa jobbets bild, OCR-underlag och granskning. Ursprungsfilnamn, bildinnehåll och OCR-text skrivs inte till loggar eller externa tjänster. Ladda endast upp relevanta ekonomivyer, aldrig autentiseringsbilder eller sessionsuppgifter.

Bilden och OCR-arbetsfilerna raderas efter bekräftad import eller avbruten granskning. Övergivna jobb förfaller efter **30 minuter**. Gallring sker vid åtkomst, uppstart och periodiskt var **60:e sekund** medan tjänsten körs. `image-jobs/` **måste undantas från backup**. Detta är ingen garanti om fysisk radering från lagringsmediet. Strukturerade observationer, förhandsgranskningar, kvitton och bekräftade matchningsbeslut ligger kvar i den privata databasen enligt dess lagringsrutiner.

Mobilens original och eventuell synk av bildbiblioteket hanteras separat av användaren; panelen kan inte radera dem. Verkliga eller maskerade bilder och OCR-utskrifter får inte skickas till GitHub, CI eller externa kodassistenter. Se [PRIVACY.md](PRIVACY.md).

## Helt syntetiska exempel

Bildpanelen har två nedladdningsbara exempel: `seb-invoice.png` och `nordea-payment.png`. Båda genereras från projektets enda JSON-demofil. Layouten är helt påhittad och visar inte hur någon verklig bankapp ser ut. Använd en **ny separat lokal plan i en demoinstallation**, så att samma påhittade kostnad inte redan finns där med JSON-demots andra källidentitet. Se [DEMO.md](DEMO.md#bildimport-med-påhittade-exempel) för belopp, datum och förväntat resultat.

## Minsta lokala prov för båda bankerna

De ursprungliga bankproven kvarstår: prova en befintlig ny e-faktura och ett redan signerat framtida uppdrag i **vardera bankens faktiska vy**, via en insamlingsväg som först visats fungera. Den rapporterade mobilblockeringen gör att webbläsarvägen provas före fler importförsök. Kontrollera läslighet, belopp, status, datumens betydelse, källperson och konto samt om stabila ID:n finns. Autogiro kontrolleras separat. Verkliga underlag och jämförelser stannar lokalt.

Bankstödet är verifierat först när:

- Båda bankernas avgränsade verkliga provvyer ger granskningsbara förslag med rätt fält; osäkra värden och okända statusar kräver kontroll.
- Användarens rättningar bevaras genom validerad preview och atomisk commit i både SQLite och PostgreSQL.
- Exakt återuppladdning, ny bild av samma faktura och överlappande bilder inte ger dubbla kostnader efter bekräftad matchning.
- Gamla bilder, ofullständiga listor och saknade belopp och datum behåller sina begränsningar.
- Privat bildåtkomst, gallring och avsaknad av rådata i loggar har provats med syntetiskt underlag.

Det implementerade kodflödet kan levereras med syntetisk verifiering enligt [designens leveranskontrakt](DESIGN.md#2-leveranskontrakt-och-projektstatus). Det ersätter inte bankproven ovan och innebär inte ett genomfört visuellt mobilprov. Användarens tidigare godkända VM-prov av **0.3.0** är avslutat; det nya lokala provet gäller bildfunktionen i **0.4.0**.

Desktopavläsning kan senare bli en alternativ transport enligt [importkontraktet](IMPORT_CONTRACT.md#1-beslut-för-nästa-bankimportetapp).
