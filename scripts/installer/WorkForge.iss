; Inno Setup definition for a per-user WorkForge installer.
;
; STATUS: alternative definition, NOT built and NOT tested. The tested installer is Install-WorkForge.ps1
; ("Install WorkForge.cmd"), which adds the same shortcuts and Settings > Apps entry without any extra tool.
; Inno Setup is not installed on the development machine, and an unsigned
; installer would be blocked by Smart App Control there (docs/RELEASE_PREREQUISITES.md). Build it on the release
; machine, after the portable folder has been signed (every PE file) and SHA256SUMS.txt regenerated:
;
;   npm run package:portable
;   (sign every .exe/.dll/.pyd, then regenerate SHA256SUMS.txt - see docs/PACKAGING.md "Releasing with signing")
;   iscc /DAppVersion=0.1.0 /DPortableDir=..\..\out\WorkForge-0.1.0-win-x64-portable scripts\installer\WorkForge.iss
;
; Design (matches the requirements in docs/RELEASE_PREREQUISITES.md section 2 and docs/INSTALL_AND_UPGRADE.md):
; - per user, no administrator rights (PrivilegesRequired=lowest), into %LOCALAPPDATA%\Programs\WorkForge;
; - Start Menu entry and a per-user uninstall entry (Settings > Apps);
; - the data folder %APPDATA%\ultimate-workforge\data is never written, upgraded or removed by the installer or
;   the uninstaller (nothing below refers to it; [UninstallDelete] is deliberately absent);
; - upgrades: the same AppId installs over the previous version in place; the app folder is replaced, user data is
;   untouched, and the databases are migrated by WorkForge itself on first start (with a pre-migration copy);
; - no network component, no auto-updater, no services, no scheduled tasks, no PATH changes, no registry keys
;   outside the per-user uninstall entry that Inno Setup writes.

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef PortableDir
  #define PortableDir "..\..\out\WorkForge-" + AppVersion + "-win-x64-portable"
#endif

[Setup]
; Never change AppId: it is what makes a new version an upgrade of the old one rather than a second install.
AppId={{6F1C2B7E-5A43-4C8E-9B1D-3E7A0F2D9C41}
AppName=WorkForge
AppVersion={#AppVersion}
AppVerName=WorkForge {#AppVersion}
AppPublisher=<publisher name - must match the code-signing certificate>
DefaultDirName={localappdata}\Programs\WorkForge
DisableDirPage=yes
DefaultGroupName=WorkForge
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\out\installer
OutputBaseFilename=WorkForge-{#AppVersion}-setup-x64
Compression=lzma2/max
SolidCompression=yes
UninstallDisplayIcon={app}\WorkForge.exe
CloseApplications=yes
RestartApplications=no
; Code signing: configure a sign tool named "signtool" in the Inno Setup IDE or with /S on the iscc command line,
; e.g. /Ssigntool="signtool sign /fd SHA256 /tr <timestamp-url> /td SHA256 /n <publisher> $f", then uncomment:
; SignTool=signtool
; SignedUninstaller=yes

[Files]
; The whole signed portable folder. The PowerShell install scripts are not needed inside an installed copy.
Source: "{#PortableDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; \
  Excludes: "Install-WorkForge.ps1,Uninstall-WorkForge.ps1,Install WorkForge.cmd,install-manifest.json"

[InstallDelete]
; On upgrade, remove the previous version's program files first so no stale module from the old version survives
; next to the new one. {app} holds program files only; user data lives elsewhere.
Type: filesandordirs; Name: "{app}\resources"

[Icons]
Name: "{autoprograms}\WorkForge"; Filename: "{app}\WorkForge.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\WorkForge"; Filename: "{app}\WorkForge.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\WorkForge.exe"; Description: "Start WorkForge"; Flags: nowait postinstall skipifsilent
