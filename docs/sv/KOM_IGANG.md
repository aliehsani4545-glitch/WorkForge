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

## Bra att veta

- Ett formelvärde som saknas i filen visas som **okänt**, aldrig som 0.
- En lösning som stoppades av tidsgränsen kallas aldrig "optimal".
- Gör en säkerhetskopia av viktiga projekt innan du uppgraderar
  (se [DATA_OCH_SAKERHETSKOPIERING.md](DATA_OCH_SAKERHETSKOPIERING.md)).
