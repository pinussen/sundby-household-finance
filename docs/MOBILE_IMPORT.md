# Mobil avläsning från SEB och Nordea

Paket **0.4.1**, design 0.8. **Bildimport finns i panelen för SEB och Nordea**, med lokal OCR, redigerbar granskning och samma validerade import som JSON-flödet. Rättningen i 0.4.1 lägger till separata förslag för SEB:s tabellrader i faktura- och betalningsvyer. **Användaren har bekräftat skärmbild från SEB:s internetbank i mobilens webbläsare och provat importen.** Den generella etikettolkningen i 0.4.0 delade inte upp tabellen. Ett avgränsat lokalt avläsningsprov av rättningen har delat upp den provade SEB-vyns rader och läst belopp och rådatum. Datumens betydelse, status och namn behöver fortfarande granskas; Nordeas verkliga layout är inte verifierad. Samlad verifieringsstatus finns i [DESIGN.md](DESIGN.md#2-leveranskontrakt-och-projektstatus).

<a id="insamling-verifiera-webbläsarvägen-först"></a>

## Insamling: bekräftad webbläsarväg för SEB

Ett tidigare lokalt prov 2026-11-21 rapporterade att skärmbilder inte gick att ta i mobilbanken, utan att fastställa bank, operativsystem eller appversion. Användaren har därefter bekräftat att en skärmbild går att ta i **SEB:s internetbank via mobilens vanliga webbläsare** och har provat bildimporten. Insamlingshindret är löst för denna SEB-vy. Rapporten gäller inte alla bankappar eller andra vyer och bekräftar inte Nordeas insamlingsväg.

Den tidigare källgenomgången noterade att SEB beskriver sin internetbank som anpassad för mobil, surfplatta och dator, medan Nordea anger webbläsarstöd på iOS och Android. Det belägger webbåtkomst; användarens senare lokala prov är belägget för fungerande skärmbild i den provade SEB-vyn. Historiskt källunderlag, kontrollerat 2026-11-21: [SEB:s beskrivning](https://seb.se/juridik-och-sakerhet/tillganglighet/tillganglighetsredogorelse-for-internetbanken-privat), [Nordeas tekniska förutsättningar](https://www.nordea.se/privat/produkter/mobilbank-internetbank/internetbanken.html).

Bildflödet accepterar PNG/JPEG från mobil eller dator. Nästa lokala steg är att **uppdatera till 0.4.1 och importera den befintliga SEB-bilden igen**. Den bekräftade insamlingen behöver inte göras om. Granska radförslagen, välj datumets betydelse och kontrollera status före sparning. Bankinloggning och verkliga underlag stannar hos användaren.

Faktura-PDF är en möjlig separat källa. Den tidigare källgenomgången noterade sparande som PDF hos SEB och att **Visa faktura** hos Nordea öppnar den bifogade fakturan som PDF. **PDF-import ingår inte i 0.4.1.** En faktura visar inte i sig om bankens uppdrag just nu är osignerat, signerat, misslyckat eller bokfört. Ett framtida PDF-flöde behöver skilja fakturadokument (`issuer_document`) från bankens aktuella statusvy (`bank_ui`); att bara konvertera fakturan till PNG löser inte denna skillnad. Saldo och kommande autogirodragningar behöver också egna observationer. Historiskt källunderlag, kontrollerat 2026-11-21: [SEB e-faktura](https://seb.se/privat/betalningar-konton-och-kort/betala-rakningar/e-faktura), [Nordea e-faktura](https://www.nordea.se/privat/kundservice/fragor-svar-efaktura.html).

## Flöde och avgränsning

I den inloggade panelens bildimport väljer användaren bank, källperson, lokal räkningsplan och typ av vy. En vanlig bildväljare tar emot **en PNG- eller JPEG-bild per jobb**. Servern validerar bildinnehållet, inte bara filändelsen. Gränsen är **8 MiB, 16 miljoner pixlar och 8 192 pixlar på längsta sidan**. Flerbildsfiler avvisas. PDF och HEIC ingår inte.

De fem vyerna är fakturor, betalningar, kommande autogirodragningar, bokförda transaktioner och saldo. För andra vyer än fakturor krävs ett lokalt källkontoalias, så att observationen anger vilket bankkonto den avser. Ett autogiromedgivande är ingen viss dragning och ska inte registreras som en sådan.

Tesseract körs lokalt i installationen. Bilden visas tillsammans med redigerbara förslag. Den generella tolken för märkta detaljfält finns kvar. I 0.4.1 har **SEB + vald vy fakturor eller betalningar** också en avgränsad tabelltolkning: mottagare utan etikett, ISO-datum, svenskt belopp och radknapparna Visa/Ändra/Ta bort ger separata radförslag med den valda posttypen. Kryssruteartefakter tas bort ur mottagarförslaget. Namn kan behöva rättas manuellt; tolken använder inget namnlexikon. Nordea, saldo, autogiro och bokförda transaktioner använder sina tidigare tolkningsregler.

Ett tabellvärde utan känd datumrubrik hålls som **datum med okänd betydelse** i OCR-/granskningsmetadata (`unclassified_date`). Datumhjälpen låter användaren uttryckligen välja vilket av postens befintliga datumfält som ska fyllas. Fram till detta val lämnas de semantiska datumfälten tomma; rådatumet ingår inte i importkontraktet och lagras inte som ett eget datumfält i databasen. Kryssrutor och radknappar bevisar ingen betalningsstatus: tabellförslagens status förblir `unknown` tills användaren har granskat underlaget. Referenser och bank-ID:n gissas inte.

Användaren rättar eller lägger till poster, högst **50 per jobb**, och kontrollerar belopp, valuta, referens, datum och status. Fler identifierade rader ger en varning; gränsen ska inte tolkas som att hela listan har importerats. Osäkra eller ogiltiga rader lämnas för manuell granskning. Även identiska radförslag behålls var för sig och slås inte ihop automatiskt. OCR:s confidence-värden är stöd för granskning, inte bevis för att uppgifterna är rätt. Användaren väljer uttryckligen faktura- och betalningsstatus.

Om Tesseract saknas eller misslyckas fungerar manuell granskning av bilden ändå. Om det svenska språkpaketet saknas visas en varning och tillgängligt engelskt språk kan användas. Installation beskrivs i [körguiden](RUNNING.md#bildimport-i-paket-041). Ingen bild eller OCR-text skickas till en extern tolkningstjänst.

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
| Datum utan känd rubrik | SEB-tabellens `unclassified_date` är endast OCR-/granskningsmetadata. Användaren väljer vilket befintligt datumfält som ska få värdet; ingen datumsemantik antas automatiskt. |
| Status från tabell | Kryssruta, Visa, Ändra eller Ta bort ger ingen status. Förslaget behåller `unknown` tills användaren har granskat bankens verkliga uppgift. |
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

Regressionsproven för SEB-tabellen använder också helt oberoende påhittade texter och värden. De är inte kopior eller maskerade versioner av användarens bild. Ingen verklig bild eller OCR-utskrift hör hemma i repot.

## Minsta lokala prov för båda bankerna

SEB:s provade webbläsarväg behöver inte verifieras på nytt. Nästa lokala funktionsprov är återimport av den befintliga bilden i 0.4.1, med kontroll av radförslag, datumens betydelse, status, namn och valuta. Det avgränsade lokala avläsningsprovet har läst den provade listans synliga rader, belopp och rådatum; det fastställer inte betalningsstatus eller datumsemantik.

De ursprungliga bredare bankproven kvarstår: en befintlig ny e-faktura och ett redan signerat framtida uppdrag i **vardera bankens faktiska vy**. För ännu oprövade vyer behöver insamling och läslighet kontrolleras. Kontrollera också belopp, status, datumens betydelse, källperson och konto samt om stabila ID:n finns. Autogiro kontrolleras separat. Nordeas verkliga layout är fortfarande oprövad. Verkliga underlag och jämförelser stannar lokalt.

Bankstödet är verifierat först när:

- Båda bankernas avgränsade verkliga provvyer ger granskningsbara förslag med rätt fält; osäkra värden och okända statusar kräver kontroll.
- Användarens rättningar bevaras genom validerad preview och atomisk commit i både SQLite och PostgreSQL.
- Exakt återuppladdning, ny bild av samma faktura och överlappande bilder inte ger dubbla kostnader efter bekräftad matchning.
- Gamla bilder, ofullständiga listor och saknade belopp och datum behåller sina begränsningar.
- Privat bildåtkomst, gallring och avsaknad av rådata i loggar har provats med syntetiskt underlag.

Det implementerade kodflödet kan levereras med syntetisk verifiering enligt [designens leveranskontrakt](DESIGN.md#2-leveranskontrakt-och-projektstatus). Det ersätter inte bankproven ovan och innebär inte att utvecklingsmiljön har verifierat visuell mobilrendering. Användarens tidigare godkända VM-prov av **0.3.0** är avslutat; det nya lokala provet gäller tabellrättningen i **0.4.1**.

Desktopavläsning kan senare bli en alternativ transport enligt [importkontraktet](IMPORT_CONTRACT.md#1-beslut-för-nästa-bankimportetapp).
