# Var dina data finns, säkerhetskopiering och återställning

## Var data sparas

| Vad | Plats |
|---|---|
| Projekt, resultat, inställningar | `%APPDATA%\ultimate-workforge\data` (oftast `C:\Users\<du>\AppData\Roaming\ultimate-workforge\data`) |
| En databas per projekt | `...\data\projects\prj_...\project.sqlite` |
| Projektkatalog | `...\data\catalog.sqlite` |
| Säkerhetskopior som görs i WorkForge | `...\data\backups\` (ZIP plus en beskrivningsfil per kopia) |
| Loggar | `...\data\logs\` |
| Programmet | `%LOCALAPPDATA%\Programs\WorkForge` (innehåller inga användardata) |
| Dina källfiler (Excel med mera) | Där du själv har dem. WorkForge sparar bara sökväg och kontrollsumma |

Datamappen ligger **utanför** programmappen. Därför påverkas den inte av uppgradering eller avinstallation.

- Uppgifterna är **inte krypterade**. Skydda dem som dina andra dokument, till exempel med ditt Windows-konto
  och BitLocker.
- Databaserna körs i SQLite:s WAL-läge, och ändringar skrivs i transaktioner. Ett strömavbrott eller en tvingad
  avstängning förstör inte redan sparade data. Det testades genom att hela WorkForge stängdes ner med tvång.

## Säkerhetskopiera ett projekt (rekommenderas)

1. Öppna projektet under *Projects*, välj fliken **Backups** och klicka på **Create backup**.
2. En ZIP-fil sparas i `...\data\backups\`. Databasen kopieras konsekvent, även medan programmet är igång.
3. Kopiera ZIP-filen och dess `.json`-fil med samma namn till en extern disk eller molnmapp om du vill ha en kopia
   utanför datorn.

**Kopia av allt:** stäng WorkForge och kopiera hela mappen `%APPDATA%\ultimate-workforge` till en säker plats.

## Återställa

- **Inifrån WorkForge:** gå till *Projects*, panelen **Restore from a backup**, och klicka på **Restore** vid
  rätt kopia.
  - Återställningen skriver aldrig över något.
  - Finns projektet kvar skapas en kopia, märkt "(restored ...)".
  - Har projektet tagits bort återställs det med sitt ursprungliga id.
  - Kopian kontrolleras innan den återställs (kontrollsumma, säker uppackning och databasens integritet).
- **En hel mappkopia:** stäng WorkForge. Lägg undan den nuvarande mappen `%APPDATA%\ultimate-workforge` och lägg
  tillbaka din kopia på samma plats.
- **Efter en uppgradering som ändrade databasformatet:** stäng WorkForge. Ersätt `project.sqlite` med
  `project.sqlite.pre-migration-v<N>.bak`. Lägg undan den nyare filen först. Detta fungerar bara med den äldre
  WorkForge-versionen.

## Avinstallera utan att förlora data

Avinstallationen, via *Inställningar > Appar*, tar **aldrig** bort datamappen. Installerar du WorkForge igen hittar
programmet dina projekt automatiskt.

## Säkerhetskopia gjord den 7 december 2026

Innan denna version byggdes kopierades projektets git-historik, testbevisen och din datamapp till
`%USERPROFILE%\Documents\WorkForge-backups\2026-12-07\`.
