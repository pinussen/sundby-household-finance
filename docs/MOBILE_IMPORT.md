# Mobil avläsning från SEB och Nordea

Beslut 2026-11-21. **Både SEB och Nordea ingår i nästa bankimportetapp. Mobil bildimport är det prioriterade spåret.** Detta är en design; bilduppladdning, OCR och bankadaptrar är ännu inte implementerade eller verifierade. Att respektive bankapp tillåter användbara skärmbilder måste provas på den faktiska mobilen.

## Flöde och avgränsning

Användaren öppnar sin bank och tar skärmbilder av relevanta ekonomivyer. I den inloggade panelen väljer användaren bank, källperson och lokal översikt, samt laddar upp bilderna med en vanlig bildväljare. En särskild mobilapp eller ett webbläsartillägg behövs inte för detta planerade flöde.

VM:n tolkar bilderna lokalt. Tesseract är ett möjligt OCR-verktyg; dess dokumenterade TSV-format innehåller text, positioner och confidence-värden. De värdena kan styra markering av osäkra fält, men bevisar inte att ett belopp eller datum är korrekt. SEB och Nordea får separata tolkningsregler för sina observerade vyer. [Tesseract-dokumentation](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html).

Användaren får bilden bredvid redigerbara förslag och granskar belopp, valuta, datum, referens, originalstatus och kopplingar. Därefter skapas ett validerat paket enligt [IMPORT_CONTRACT.md](IMPORT_CONTRACT.md), med befintlig förhandsgranskning och separat bekräftelse. Ändringar efter granskning kräver en ny preview. Inget OCR-resultat importeras automatiskt, och inga betalningar skickas till banken.

Den befintliga JSON-endpointen tar inte emot bilder. Bildsteget behöver egen autentiserad uppladdning och privat granskningsyta, med begränsningar för antal bilder, filstorlek, pixlar och bearbetningstid. PNG/JPEG är lämpliga första testformat. Webbläsarens filtypsval är endast en ledtråd; servern måste validera det faktiska innehållet. [HTML-standarden om filinmatning](https://html.spec.whatwg.org/multipage/input.html#file-upload-state-(type=file)).

## Identitet, datum och täckning

| Fråga | Regel för bildimporten |
|---|---|
| Bank och transport | Nya bankadaptrar använder `source="seb"` eller `source="nordea"`. Transport/tolkningsversion anges exempelvis i `parser_version`; byte mellan bild och DOM ska inte skapa en ny bankidentitet. |
| Personlig fakturainkorg | `source_user_alias` behålls som källperson. Gemensam panelinloggning innebär inte gemensam bankbehörighet. |
| Samma bild igen | Ett privat innehållshashvärde kan känna igen exakt samma bild och återanvända dess importunderlag. |
| Ny bild av samma faktura | Saknas stabilt bank-ID krävs uttrycklig lokal matchning mot en befintlig post. Liknande mottagare, referens, belopp och datum är förslag som användaren bekräftar eller förkastar. Ett lokalt adapter-ID måste anges som lokalt, inte utges för bankens ID. |
| Överlappande bilder | Samma rad kan finnas på flera bilder. Överlapp och möjliga dubbletter granskas innan paketet skapas; två liknande verkliga betalningsuppdrag får inte slås ihop tyst. |
| Observationstid | Användaren bekräftar när bankvyn observerades. Filnamn, filtid och uppladdningstid räcker inte som bevis. En gammal skärmbild får inte bli en ny bankobservation. |
| Datum och belopp | Okända eller tvetydiga värden förblir okända. Förfallodag, bankens betalningsdag och täckningsgräns hålls isär; ledande nollor i referenser bevaras. |
| Täckning | Bildimport börjar som `partial`. Fullständighet kräver granskat stöd för just vyns filter, datumintervall och sid-/radantal. En saknad rad bevisar inte betalning. |

**Lokal identitetsmatchning är en del av bildimportetappen.** Dagens JSON-import ger poster utan stabilt käll-ID en identitet inom batchen. Att bara lägga OCR framför den skulle därför kunna skapa en ny kostnad vid nästa skärmbild. Den privata matchningsfunktionen och dess granskning måste finnas innan upprepade bildimporter används med verkliga data.

Importmålet är en lokal översikt. Källkonton och personliga inkorgar ska fortfarande vara tydligt avgränsade när ett gemensamt bankkonto ännu saknas. Bildtolkningen ska kunna lämna fakturor och betalningsdatum utan saldo; ett startsaldo får inte konstrueras för att fylla ett saknat fält.

## Privat lagring och gallring

Råbilder, OCR-text, ordpositioner och matchningsunderlag behandlas enbart i den privata installationen. Temporära filer ligger i en separat katalog under den privata datakatalogen, utanför checkouten, med katalogrättighet 0700 och filrättighet 0600. Filnamn tilldelas lokalt; bildinnehåll, ursprungliga filnamn och OCR-text skrivs inte till loggar eller externa tjänster. Endast relevanta ekonomivyer tas emot, aldrig BankID-koder, autentiseringsbilder eller sessionsuppgifter.

Krav för kommande implementation: råbilder och OCR-arbetsfiler rensas efter bekräftad import eller avbruten granskning. Övergivna bildjobb förfaller efter 30 minuter och gallras även vid nästa uppstart. Den temporära bildkatalogen undantas från ordinarie backup. Strukturerade observationer, kvitton och bekräftade matchningsbeslut följer databasens privata revisionshistorik. Detta är ingen garanti om fysisk radering från lagringsmediet.

Mobilens originalkopior och eventuell synk av bildbiblioteket hanteras separat av användaren; panelen kan inte radera dem. Verkliga eller maskerade bilder/OCR-utskrifter skickas aldrig till GitHub, CI eller externa kodassistenter. Repoexempel byggs helt syntetiskt från generella fältnamn och layoutobservationer. Se [PRIVACY.md](PRIVACY.md).

## Minsta lokala prov för båda bankerna

Prova en befintlig ny e-faktura och ett redan signerat framtida uppdrag i **vardera bankens faktiska mobilvy**. Kontrollera skärmbildsmöjlighet, läslighet, belopp, status, datumens betydelse, källperson/konto och om stabila ID:n finns. Autogiro kontrolleras separat: ett medgivande är inte en viss framtida dragning. Verkliga underlag och jämförelser stannar lokalt.

Bildimportetappen är klar när:

- Båda bankernas avgränsade provvyer ger granskningsbara förslag med rätt fält; osäkra värden och okända statusar kräver kontroll.
- Användarens rättningar bevaras genom validerad preview och atomisk commit i både SQLite och PostgreSQL.
- Exakt återuppladdning, ny bild av samma faktura och överlappande bilder inte ger dubbla kostnader efter bekräftad matchning.
- Gamla bilder, ofullständiga listor och saknade belopp/datum behåller sina begränsningar.
- Privat bildåtkomst, gallring och avsaknad av rådata i loggar har provats med syntetiskt underlag.

Desktopavläsning kan vara en alternativ transport enligt [importkontraktet](IMPORT_CONTRACT.md#1-beslut-för-nästa-bankimportetapp). Aktuell övergripande projektstatus finns i [DESIGN.md](DESIGN.md).
