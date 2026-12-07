# Slutlig releasekontroll: WorkForge 1.0.0

Datum: 2026-12-07. Kontrollen gjordes av Claude (AI-assistent) i den lokala arbetskopian, på ägarens uppdrag. Det
är ingen oberoende eller professionell revision. Allt nedan har körts eller lästs i dag, om inget annat anges.

## Slutlig bedömning: **READY WITH LIMITATIONS**

WorkForge 1.0.0 fungerar på den här Windows 11-datorn. Den installerade versionen är testad från början till slut.
Den offentliga källkoden och historiken är granskade, och inga hemligheter eller personuppgifter hittades.

"READY" används inte, eftersom fyra dokumenterade begränsningar återstår (se *Kvarvarande arbete*):

1. Programmet är osignerat, enligt ägarens beslut.
2. Det är verifierat på en enda dator.
3. Ingen ny fullständig offline-körning med nätverket frånkopplat har gjorts för 1.0.0.
4. Två kända sårbarheter i beroenden finns kvar, i kod som WorkForge inte använder.

Ingen av dem är en kritisk blockerare för privat användning.

## Projektstatus

| | |
|---|---|
| Färdigställande | Alla 16 sektioner är implementerade. Alla 14 motorer i modulregistret och alla 11 verifieringsmetoder har status `available` (kontrollerat i dag direkt i registret och katalogen). |
| Version | 1.0.0 |
| Kod i paketet | `add153f`. Ett nytt bygge från `main` i dag gav **identiska** SHA-256 för alla 401 program- och skriptfiler, jämfört med paketet i releasezipen. |
| GitHub | https://github.com/aliehsani4545-glitch/WorkForge |
| Repository-status (kontrollerad i dag) | Konto `aliehsani4545-glitch`; synlighet **PUBLIC**; bara grenen `main` finns på GitHub; lokal `main` och `origin/main` är identiska; inga ocommittade ändringar; privat sårbarhetsrapportering **aktiverad** (`enabled: true`), som `SECURITY.md` anger. |

## Säkerhet och integritet

| Kontroll | Typ | Resultat |
|---|---|---|
| Hemligheter i hela den publicerade historiken (`scripts/scan_history.py --refs origin/main`, 1 304 blobbar) | automatisk | **0 HIGH.** 6 REVIEW: de syntetiska testadresserna `a@x.com`, `c@y.org` och `d@z.se`, i ett test och i granskningsdokumentet som citerar dem |
| E-post i commit-metadata | automatisk | Bara GitHub noreply-adressen (240 av 240 fält) |
| Spårade riskfiler | automatisk + manuell | Bara fyra syntetiska exempelfiler i `sample_data/`, genererade av `generate_samples.py`. Inga arbetsböcker med makron, databaser, loggar, nycklar eller `.env`-filer |
| Borttagna filer i historiken | manuell | En enda: en tom `solve.py` |
| Lokala sökvägar och personnamn | automatisk | 0 träffar på användarnamn, privat e-post, arbetsbokens namn eller enhetskod i `origin/main` |
| Verkliga arbetsboken | automatisk | Ligger utanför repot. Regressionen i dag körde på en tillfällig kopia, och originalets SHA-256 var oförändrad före och efter. Evidensfilen innehåller bara antal och hashar |
| npm-beroenden (`npm audit`) | automatisk | **0** sårbarheter |
| Python-beroenden (55 distributioner, OSV-databasen) | automatisk | 2 kända. protobuf 6.31.1 (GHSA-7gcm-g887-7qv7): WorkForge anropar aldrig `json_format`. pyarrow 19.0.1 (GHSA-rgxp-2hwp-jwgg): WorkForge läser aldrig Arrow IPC-filer, bara Parquet. Båda finns kvar med avsikt (motivering i PUBLIC_RELEASE_SECURITY_AUDIT.md §6) |
| Nätverksklienter och telemetri | manuell + grep | Backend har ingen nätverksklient; `socket` används bara för att binda 127.0.0.1. Ingen telemetri, analys, kraschrapportering eller automatisk uppdatering |
| Nätverk under körning | automatisk | Start från skrivbordsgenvägen: 7 TCP-anslutningar, **alla till loopback**, 0 UDP-endpoints. Offline-e2e-testet godkändes |
| Electron | manuell | `contextIsolation`, `sandbox` och ingen `nodeIntegration`. Navigering, nya fönster, webviews och behörigheter nekas, och IPC har en tillåtelselista med avsändarkontroll. Produktions-CSP: `connect-src 'self'` |
| Backendens lokala åtkomst | manuell | Binder bara 127.0.0.1 och kräver en token per start. Förfrågningar med `Origin` avvisas, `Host` kontrolleras och ingen CORS är aktiverad |
| Filimport | manuell + tester | Filer nås bara via en filväljare i huvudprocessen. Makron körs aldrig och DTD:er avvisas. ZIP-filer kontrolleras fil för fil (ingen `..`, inga länkar, storleksgränser) |

**Kvarvarande risker:**

- programmet är osignerat;
- data lagras okrypterat;
- två beroendesårbarheter i oanvänd kod;
- `defusedxml` används inte (expat begränsar entitetsexpansion);
- lokala grenar utom `main` innehåller fortfarande den gamla e-postadressen och får aldrig pushas.

## Funktionalitet

Alla 16 moduler verifierades i dag genom e2e-sviten mot den **installerade** versionen, utan mockar:

| Modul | e2e-test som körde | Vad som verifierades |
|---|---|---|
| Dashboard, Settings | `settings-dashboard` | Backend-hälsa; en inställning sparas över omladdning och omstart |
| Projects | `projects` | Riskregister med täckning; ett analysfall fäst i två versioner |
| File Explorer | `file-explorer` | Bifoga och inspektera en arbetsbok; källfilens hash oförändrad |
| Data Studio | `data-studio` | Kvalitetsrapport: saknade värden och dubblettrader |
| Workbook X-Ray | `workbook-xray` | Avvikande formel hittad; källfilen orörd |
| Rule Builder | `rule-builder` | Unik nyckel-regel med listade överträdelser |
| Statistics Lab | `statistics-lab` | Beskrivande statistik och gruppjämförelse |
| Simulation Lab | `simulation-lab` | Monte Carlo med fast startvärde |
| Optimization Lab | `optimization-lab` (2) | Bevisat optimal lösning; trade-off-kurva med verifierade punkter |
| Graph Studio | `graph-studio` (2) | Kantlista med cykler; processgraf från en händelselogg |
| Scheduling Lab | `scheduling-lab` | Lös, validera och mät rättvisa |
| Comparison Studio | `comparison-studio` (2) | Jämförelse av datamängder; ändrad begränsning mellan två modeller |
| Report Studio | `report-studio` | Rapport från ett statistikresultat, förhandsgranskad och sparad som HTML |
| Model Studio | `model-studio` | Arbetsflöde: datakvalitet följt av statistik |
| Review Center | `review-center` (2) | Export och import av granskningspaket (Claude-paketet), verifierade påståenden; ett förslag sparas bara som en ny modell |
| Livscykel och offline | `lifecycle` (2), `offline` | Ren avstängning; renderaren saknar Node-åtkomst; hela flödet utan nätverk |

**Övrigt som kontrollerades i dag:**

- **Projektexport och import (säkerhetskopia och återställning):** `verify-installed.mjs` på en kopia av dina
  riktiga data. Kopian skapas och återställs som en märkt kopia, och projektet finns kvar efter omstart och efter
  ett tvångsavslut med godkänd integritetskontroll.
- **Felhantering:** en trasig `.xlsx` gav felet "Not a readable Excel workbook", och appen fortsatte fungera.
- **Stora arbetsböcker och formler:** den verkliga arbetsboken analyserades på en kopia (3,6 MB, 24 blad,
  136 957 formler, 225 regioner, 63 beroendekanter, 9 risker och ett schemaförslag med 22 personer och 250
  dagar). Alla steg gick igenom.
- **Mockdata och tomma vyer:** sökningen efter platshållare, mockar och "not implemented" i appkoden gav inga
  träffar. Undantaget är en defensiv gren för metoder med status "planned", och katalogen har inga sådana metoder.

**Begränsningar:**

- formler räknas aldrig om (ett formelvärde som saknas i filen visas som "okänt");
- INDIRECT och OFFSET med beräknade argument löses inte. Den verkliga arbetsbokens graf är därför markerad som
  ofullständig;
- kompatibiliteten är visad för en verklig arbetsbok och syntetiska data, inte för arbetsböcker i allmänhet;
- tillgänglighet och tester med andra användare är inte gjorda.

## Testresultat (körda i dag, på den slutliga koden)

| Svit | Godkända | Misslyckade | Överhoppade | Anmärkning |
|---|---:|---:|---:|---|
| Backend (pytest) | **1263** | 0 | 1 | Överhoppat: `test_grants_settings_api.py:94`, symboliska länkar tillåts inte på datorn (435 s) |
| Frontend (vitest) | **246** | 0 | 0 | 34 filer |
| Desktop (vitest) | **54** | 0 | 0 | |
| Typkontroll, API-kontrakt | OK | | | De genererade typerna är aktuella |
| Native imports | 19/19 | | | |
| E2E, **installerad** WorkForge.exe | **22** | 0 | 0 | 5,3 min |
| E2E, utvecklingsbygget | **22** | 0 | 0 | 4,5 min |
| `verify-installed.mjs` | 7/7 | 0 | | |
| Regression med verklig arbetsbok (kopia) | 5/5 steg | 0 | | Originalet oförändrat |

**Jämfört med tidigare:** samma antal som förra körningen (1263/1, 246, 54, 22/22).

**Offline:**

- Offline-e2e-testet körs med nätverket blockerat för renderaren. Det godkändes både på den installerade versionen
  och på utvecklingsbygget.
- En **fullständig körning med nätverket frånkopplat gjordes inte i dag.** Den senaste gjordes 2026-12-04, på
  `bae5632` (tidigare `0dd44a8`). Den gav 0 anslutningar utanför datorn.

Inga fel hittades i dag, så inga kodändringar behövdes.

En sak att känna till om testet: en ominstallation verkade misslyckas. Orsaken var mitt eget testkommando
(`Select-Object -First 1` avbröt installationsprocessen). En korrekt körning installerade rent: 401 av 401 filer
stämde mot `SHA256SUMS.txt`, och röktesterna gick igenom.

## Installation

**Installationsfilen** är `release\WorkForge-Private-Windows\WorkForge-1.0.0-private-win-x64.zip` i projektmappen
(mappen `Workforge` på ditt skrivbord).

- SHA-256: `2356697fb111564ef9f9f260d8cca088ec584bb5d61b17ac8b25abec1f66ccd4`. Kontrollerad i dag med
  `sha256sum -c`.
- Releasemappen innehåller också `SHA256SUMS-release.txt`, `VERSION.txt`, `INSTALLATIONSGUIDE.md`, `KOM_IGANG.md`,
  `DATA_OCH_SAKERHETSKOPIERING.md`, `TESTRAPPORT.md` och en kopia av den här rapporten.
- Zip-filen innehåller inga arbetsböcker, databaser, loggar, nycklar eller användardata.
- Mappen är exkluderad från git och har inte publicerats.

**Installera:**

1. Packa upp zip-filen.
2. Dubbelklicka på `Install WorkForge.cmd`.
3. Installationen sker per användare, utan administratörsrättigheter, till `%LOCALAPPDATA%\Programs\WorkForge`.
   Genvägar skapas på skrivbordet och i Start-menyn, och WorkForge läggs till under Inställningar > Appar.
4. Starta från skrivbordsgenvägen. Ingen terminal, Python eller Node behövs.

**Verifierat i dag på den installerade versionen:**

- installation (som uppgradering) direkt från releasezipen;
- genvägarna pekar på `WorkForge.exe`;
- start från genvägen utan terminalfönster;
- backend 1.0.0 startar automatiskt från den inbyggda Python-miljön;
- OR-Tools och HiGHS är tillgängliga;
- normal stängning lämnar 0 processer;
- data är bytevis oförändrade efter uppgradering och efter avinstallation via kommandot i Inställningar > Appar;
- ominstallationen är kontrollerad, och WorkForge 1.0.0 är installerat nu.

**Windows-varningar:** filerna saknar Mark of the Web (de byggdes lokalt), så SmartScreen visade ingen varning.
Smart App Control är **på** och blockerade ingenting: Code Integrity-loggen visar 0 händelser av typ 3033, 3034,
3076 eller 3077 det senaste dygnet. På en annan dator, eller om zip-filen laddas ner, kan SmartScreen visa "okänd
utgivare", och Smart App Control kan blockera. Inga säkerhetsinställningar har ändrats.

**Användardata** sparas i `%APPDATA%\ultimate-workforge\data`:

- `catalog.sqlite`;
- `projects\prj_*\project.sqlite`;
- `backups\`;
- `logs\`.

Data lagras okrypterat.

**Säkerhetskopiering och återställning:**

- **Säkerhetskopiera:** öppna projektet, välj fliken *Backups* och klicka på **Create backup**. En ZIP-fil sparas i
  `data\backups\`.
- **Återställa:** gå till *Projects*, panelen *Restore from a backup*, och klicka på **Restore**. Återställningen
  skriver aldrig över något.
- **Kopia av allt:** stäng WorkForge och kopiera `%APPDATA%\ultimate-workforge`.
- **Uppgradering:** innan databasformatet ändras sparar WorkForge en kopia, `*.pre-migration-v<N>.bak`.
- Steg för steg på svenska: [sv/DATA_OCH_SAKERHETSKOPIERING.md](sv/DATA_OCH_SAKERHETSKOPIERING.md).

## Kvarvarande arbete

**Kritiska blockerare:** inga.

**Mindre begränsningar (dokumenterade):**

- Osignerat program: 335 av 387 PE-filer saknar signatur. Smart App Control kan börja blockera filer om Microsoft
  omvärderar deras rykte.
- Endast verifierat på den här datorn.
- Ingen fullständig offline-körning med nätverket frånkopplat för 1.0.0. Den kan köras med
  `scripts/offline/run-offline-check.ps1` när du kopplar från nätverket.
- protobuf och pyarrow har kvar kända sårbarheter i oanvänd kod.
- Data lagras okrypterat.
- Installationsprogrammet är ett PowerShell-skript som startas från en `.cmd`-fil, inte en `setup.exe`. Ett
  konsolfönster syns under installationen.
- Lokala grenar utom `main` innehåller den gamla e-postadressen. Pusha bara `main`, aldrig med `--all` eller
  `--mirror`.

**Frivilliga framtida förbättringar:**

- test på en andra Windows 11-dator;
- uppgradera protobuf och pyarrow, och kontrollera då att de laddas under Smart App Control;
- ta ställning till en öppen källkodslicens (i dag "All rights reserved");
- tester av tillgänglighet;
- stöd för INDIRECT och OFFSET med beräknade argument.

## Relaterade dokument

- [PRIVATE_RELEASE_HANDOFF.md](PRIVATE_RELEASE_HANDOFF.md)
- [PUBLIC_RELEASE_SECURITY_AUDIT.md](PUBLIC_RELEASE_SECURITY_AUDIT.md)
- [HISTORY_REWRITE.md](HISTORY_REWRITE.md)
- [INSTALL_AND_UPGRADE.md](INSTALL_AND_UPGRADE.md)
- [sv/](sv/)
- [../TESTING.md](../TESTING.md)
