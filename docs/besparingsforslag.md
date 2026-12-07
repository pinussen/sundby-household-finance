# Prova besparingsförslag

Grenen innehåller Alembic-migration `0015_savings_proposals`. Använd den vanliga explicita databasuppgraderingen på en separat testdatabas. Besluten tillhör det gemensamma hushållet.

Öppna **Budget → Besparingsförslag**. En påhittad offert sänker ett månadspris från 100 till 60 kr efter två hela månader. Bytet kostar 30 kr när det börjar gälla. Då är besparingen 40 kr per aktiv månad, 480 kr per helt år på det nya priset och 370 kr netto första tolvmånadersperioden. Även negativa utfall visas. Källfältet beskriver prisunderlag och datum. Det är användaren som verifierar offerten.

Avvisa förslaget med en motivering och ladda om. Beslutet ska finnas kvar. Att försöka spara ett äldre beslut från ett andra fönster ska ge en konflikt. Fäll ihop och öppna jämförelsen för att hämta den aktuella versionen. Genomförd är användarens status. Bokförd besparing kräver en separat avstämning.

## Fortsättning i ärende #9

- Koppla förslaget till en verifierad återkomstserie eller ett avtal från fas 1. Versionshantera baslinje och priskälla när alternativen ändras.
- Skapa kandidater från observerade prisökningar. Matcha tidigare avvisade förslag före ny presentation och kräv underlag för varje alternativpris.
- Gruppera konkurrerande åtgärder per avtal och rangordna efter nettoeffekt, insats och tid till effekt. Summera endast förenliga åtgärder.
- Följ upp genom bokförda betalningar efter ikraftträdandet. Prova utebliven täckning, partiell effekt, engångskostnad och ändrad förbrukning innan realiserad besparing visas.
