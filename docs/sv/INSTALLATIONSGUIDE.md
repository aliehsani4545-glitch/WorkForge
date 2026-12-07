# Installera WorkForge (Windows 11)

WorkForge 1.0.0 är en privat, **osignerad** version för din egen dator. Installationen kräver inga
administratörsrättigheter och ingen internetuppkoppling. Inget installeras utanför ditt eget användarkonto.

## Installera

0. (Rekommenderas) Kontrollera zip-filen. Kör i PowerShell, i mappen där zip-filen ligger:
   ```powershell
   (Get-FileHash .\WorkForge-1.0.0-private-win-x64.zip -Algorithm SHA256).Hash
   ```
   Värdet ska vara samma som i `SHA256SUMS-release.txt`. Skillnad i versaler och gemener spelar ingen roll.
1. Packa upp `WorkForge-1.0.0-private-win-x64.zip` till en valfri mapp, till exempel `Hämtade filer`.
2. Öppna mappen `WorkForge-1.0.0-win-x64-portable` och dubbelklicka på **`Install WorkForge.cmd`**.
3. Ett terminalfönster öppnas. Där sker följande:
   - Varje programfil kontrolleras mot `SHA256SUMS.txt`. Om någon fil avviker installeras ingenting.
   - Programmet kopieras till `%LOCALAPPDATA%\Programs\WorkForge`.
   - Genvägar skapas på skrivbordet och i Start-menyn.
   - WorkForge läggs till under **Inställningar > Appar > Installerade appar**.
4. Tryck på valfri tangent när det står `Installed WorkForge 1.0.0 ...`.
5. Starta WorkForge från skrivbordsgenvägen **WorkForge**. Allt som behövs finns med: Python-backend,
   OR-Tools, SciPy/HiGHS och databasen. Du behöver ingen terminal, ingen Python-installation och ingen
   konfiguration.

### Varningar från Windows (programmet är osignerat)

WorkForge är inte kodsignerat. Det är ett medvetet val för en privat version, och därför kan Windows visa
varningar:

- **Microsoft Defender SmartScreen** ("Windows skyddade datorn", okänd utgivare). Det kan hända om zip-filen har
  hämtats från internet. På denna dator byggdes filerna lokalt, och ingen sådan varning visades vid testet.
  Om varningen visas: kontrollera först zip-filens SHA-256 (se `SHA256SUMS-release.txt`). Välj sedan
  *Mer information > Kör ändå*, men bara om summan stämmer.
- **Smart App Control** kan blockera osignerade filer helt. Det går inte att välja "kör ändå". Stäng **inte** av
  Smart App Control för att komma runt det. På denna dator, med Smart App Control på, startade WorkForge och alla
  funktioner testades utan blockeringar. Windows omprövar osignerade filer löpande, så det kan ändras i framtiden.

## Uppgradera till en ny version

Installera den nya versionen på samma sätt, ovanpå den gamla (stäng WorkForge först):

- Programmappen byts ut.
- Dina projekt i `%APPDATA%\ultimate-workforge\data` berörs inte.
- Om databasformatet ändras sparar WorkForge först en kopia av varje databas (`*.pre-migration-v<N>.bak`).
- Testat på denna dator: version 0.1.0 uppgraderades till 1.0.0, och projektet som skapades i 0.1.0 fanns kvar.

## Avinstallera

Gå till **Inställningar > Appar > Installerade appar > WorkForge > Avinstallera**. Det som tas bort:

- programmappen;
- genvägarna;
- posten under Appar.

**Dina projekt, databaser och säkerhetskopior finns kvar** i `%APPDATA%\ultimate-workforge\data`. Vill du ta bort
dem också gör du det själv, efter att ha sparat det du vill behålla (se
[DATA_OCH_SAKERHETSKOPIERING.md](DATA_OCH_SAKERHETSKOPIERING.md)).

Alternativ: kör `Uninstall-WorkForge.ps1` i installationsmappen.

## Om något går fel

- **"WorkForge is running from the installation folder"**: stäng WorkForge och kör installationen igen.
- **"Verification failed for N file(s)"**: zip-filen är skadad eller ofullständig. Packa upp den igen.
- **Loggar**: `%APPDATA%\ultimate-workforge\data\logs`. De lämnar aldrig datorn.
