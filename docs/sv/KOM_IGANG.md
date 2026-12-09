# Kom igång med WorkForge

WorkForge arbetar helt lokalt. Ingen AI-tjänst, inga API-nycklar och inget konto behövs, och inget skickas från
datorn. Programmets menyer är på engelska.

## Första stegen

1. **Starta** WorkForge från skrivbordet. På Dashboard ser du att backend är igång och vilka lösare som finns
   (OR-Tools, HiGHS).
2. **Skapa ett projekt**: gå till *Projects* och klicka på *New project*. Allt du gör sparas i projektet.
3. **Lägg till filer**: gå till *File Explorer* och klicka på *Add files*.
   - Du kan lägga till Excel (`.xlsx`, `.xlsm`), CSV/TSV, Parquet, JSON och dokument (TXT, MD, XML, DOCX, PDF).
   - WorkForge läser filen där den ligger och **skriver aldrig till den**.
   - Makron körs aldrig.
4. **Analysera en arbetsbok**: välj *Workbook X-Ray*. Du ser blad, formler, beroenden, namngivna områden och
   risker, till exempel avvikande formler, hårdkodade värden och dolda blad.

## Vad de olika delarna gör

| Del | Används till |
|---|---|
| Data Studio | Datakvalitet: saknade värden, dubbletter, typer |
| Rule Builder | Regler som kontrolleras mot data, med alla överträdelser listade |
| Statistics Lab | Beskrivande statistik och gruppjämförelser |
| Graph Studio | Beroende- och processgrafer, påverkan och cykler |
| Scheduling Lab | Importera ett Excel-schema, lös det med rättviseregler, validera, analysera konsekvenser och exportera till en **ny** arbetsbok |
| Simulation Lab | Monte Carlo-simulering med fast startvärde, så att resultaten går att upprepa |
| Optimization Lab | LP/MIP/CP-modeller. Resultatet anger tydligt om lösningen är bevisat optimal, tidsbegränsad eller heuristisk |
| Comparison Studio | Jämför datamängder, arbetsböcker, scheman, resultat, modeller och granskningar |
| Report Studio | Rapporter i PDF, DOCX, XLSX, HTML, Markdown, JSON och CSV |
| Review Center | Exportera ett granskningspaket (kan anonymiseras) till Claude eller en kollega, och importera svaret. Påståendena i svaret kontrolleras av WorkForge och tillämpas aldrig automatiskt |
| Model Studio | Arbetsflöden som kör flera analyser efter varandra |

## Workbook X-Ray: avvikelser, beroenden och arkitektur

- Fliken **Anomalies** visar varje formel som avviker från sina grannar, och konstanter eller tomma celler mitt i en
  formelrad. Varje fynd har en klass:
  - Critical, High, Medium och Low
  - Informational
  - Likely intentional
  
  Under *Why* står varför fyndet flaggades och varför det fick sin klass. Ett fynd är ett möjligt problem, inte ett
  bevis på fel.
- Du kan markera fynd och **godkänna dem som avsiktliga** med en anteckning. De visas fortfarande, men märkta. Om
  formeln ändras blir godkännandet *stale*.
- I **Dependency explorer** söker du på en cell, ett område eller ett blad. Där ser du vad cellen läser (upstream)
  och vad som läser den (downstream), till det djup du väljer. Hela grafen ritas aldrig upp.
- I **Focused analysis** väljer du blad eller områden (till exempel `Kalkyl!A1:H500`). Du får varje formel uppåt
  och nedåt i kedjan, vilka celler som beror på ett okänt värde, och vilka konstanta och tomma celler som läses.
  - Analysen svarar ur beroendeindexet som sparades med X-Ray-analysen. Arbetsboken analyseras inte om, men
    filens SHA-256 kontrolleras först. En ändrad fil vägras.
  - Körningen har förlopp och kan avbrytas. Färdiga delar sparas, så du kan fortsätta (*Resume*) där den stannade.
  - Täckningen visar analyserade, ungefärliga (beror på en dynamisk referens som INDIRECT) och icke analyserade
    celler var för sig.
  - Ett resultat från en äldre X-Ray-analys märks *older X-Ray* och kan läsas men inte fortsättas.
- **Coverage and values** visar hur fullständig analysen är och vilka formler som saknar sparat värde. Ett saknat
  värde räknas som okänt, aldrig som 0. *Saknat* betyder att filen inte har något sparat resultat. En formel vars
  sparade resultat är tom text har ett känt värde och räknas för sig. File Explorer, X-Ray och Structure räknar
  likadant.
- **Architecture** visar bladens roller och flaskhalsar. Varje roll har en säkerhet (hög, medel eller låg),
  alternativ och den evidens den bygger på. Rollerna är strukturella gissningar, inte affärsbetydelse.
- Under *Analysis options* väljer du läge:
  - **Deep** är grundligare men kan ändå bli ofullständigt i mycket stora arbetsböcker, när
    expansionsbudgeten tar slut. Resultatet säger då att analysen är ofullständig.
  - **Fast** begränsar expansionen och märks som ofullständigt. Det är inte nödvändigtvis mycket snabbare, eftersom
    det mesta av tiden går åt till att läsa filen.

  Du kan också ange prioriterade områden som ska expanderas först.

## Exportera analyser

1. Klicka på **Export** i valfri modul.
2. Välj *Full report* (allt) eller *Current view* (tabellen precis som den är filtrerad, sorterad och markerad på
   skärmen). *Current view* finns där skärmen har filter: Workbook X-Ray (fliken Anomalies) och Review Center
   (fliken Findings).
3. Välj format: PDF, Excel, CSV (i en ZIP), JSON, HTML, eller diagram som PNG/SVG.
4. Exporten körs i bakgrunden, och du kan avbryta den. Sedan väljer du var filen ska sparas.

Bra att veta om exporten:
- En ofullständig analys märks tydligt i filen.
- En export av aktuell vy talar om vilka filter som gällde.
- I CSV-filer får text som börjar med `=`, `+`, `-` eller `@` en apostrof först, så att Excel inte kör den som en
  formel. JSON- och Excel-exporten behåller texten exakt.
- Varje export sparas i projektets lokala exporthistorik. Inget skickas någonstans.

## Bra att veta

- Ett formelvärde som saknas i filen visas som **okänt**, aldrig som 0.
- En lösning som stoppades av tidsgränsen kallas aldrig "optimal".
- Gör en säkerhetskopia av viktiga projekt innan du uppgraderar
  (se [DATA_OCH_SAKERHETSKOPIERING.md](DATA_OCH_SAKERHETSKOPIERING.md)).
