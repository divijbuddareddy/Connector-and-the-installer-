; Inno Setup 6 script. Build after PyInstaller:  iscc installer\connector.iss
; Produces dist\FaceAttendanceConnector-Setup.exe
#define AppName "Face Attendance Connector"
#define AppVersion "0.1.0"
#define SrcDir "..\dist\FaceAttendanceConnector"
#define SvcExe "FaceConnectorService.exe"

[Setup]
AppId={{6C1B7B52-5A0E-4E27-9F4B-FACE0A77E0D1}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\FaceAttendanceConnector
DefaultGroupName={#AppName}
OutputDir=..\dist
OutputBaseFilename=FaceAttendanceConnector-Setup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayName={#AppName}
CloseApplications=yes
; Sign the installer here once a code-signing certificate exists (PRD SEC-07):
; SignTool=signtool

[Files]
Source: "{#SrcDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion createallsubdirs

[Dirs]
; Shared by the service (SYSTEM) and the settings window (the logged-in user): both must write.
Name: "{commonappdata}\FaceAttendanceConnector"; Permissions: users-modify

[Icons]
Name: "{group}\{#AppName} settings"; Filename: "{app}\FaceConnectorSettings.exe"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"

[Run]
; Repair rights on files an older version (or the service) already created, e.g. connector.db-wal.
; *S-1-5-32-545 = the local "Users" group in any Windows language.
Filename: "{sys}\icacls.exe"; Parameters: """{commonappdata}\FaceAttendanceConnector"" /grant *S-1-5-32-545:(OI)(CI)M /T /C /Q"; Flags: runhidden; StatusMsg: "Setting folder rights..."
; Register the service, make it start at boot, restart it after a crash (CON-14), start it.
Filename: "{app}\{#SvcExe}"; Parameters: "--startup auto install"; Flags: runhidden; StatusMsg: "Installing service..."
Filename: "{sys}\sc.exe"; Parameters: "failure FaceAttendanceConnector reset= 86400 actions= restart/5000/restart/5000/restart/30000"; Flags: runhidden
Filename: "{app}\{#SvcExe}"; Parameters: "start"; Flags: runhidden
; Keep the PC awake while plugged in, otherwise attendance silently stops (PRD risk: PC sleeping).
Filename: "{sys}\powercfg.exe"; Parameters: "/change standby-timeout-ac 0"; Flags: runhidden
Filename: "{sys}\powercfg.exe"; Parameters: "/change hibernate-timeout-ac 0"; Flags: runhidden
Filename: "{app}\FaceConnectorSettings.exe"; Description: "Open the settings window to connect this PC"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\{#SvcExe}"; Parameters: "stop"; Flags: runhidden; RunOnceId: "StopSvc"
Filename: "{app}\{#SvcExe}"; Parameters: "remove"; Flags: runhidden; RunOnceId: "RemoveSvc"

; Data in %ProgramData%\FaceAttendanceConnector (settings, queue, templates) is kept on uninstall
; so a reinstall does not lose queued events. Delete that folder by hand to remove everything.
