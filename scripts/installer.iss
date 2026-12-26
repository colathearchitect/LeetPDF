; Inno Setup 6: instalare pentru utilizatorul curent, fara drepturi de administrator
[Setup]
AppId={{636F6C61-7468-6561-7263-686974656374}
AppName=LeetPDF
AppVersion=0.1.0
DefaultDirName={autopf}\LeetPDF
DefaultGroupName=LeetPDF
PrivilegesRequired=lowest
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=LeetPDF-setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\LeetPDF.exe
Compression=lzma2/max
SolidCompression=yes
ChangesAssociations=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: desktop; Description: "Desktop icon"
Name: pdf; Description: "Show LeetPDF in Open with and Default apps for PDF files"

[Files]
Source: "..\build\nou\LeetPDF\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\LeetPDF"; Filename: "{app}\LeetPDF.exe"
Name: "{autodesktop}\LeetPDF"; Filename: "{app}\LeetPDF.exe"; Tasks: desktop

[Run]
Filename: "{app}\leetpdf-cli.exe"; Parameters: "register"; Flags: runhidden; Tasks: pdf
Filename: "{app}\LeetPDF.exe"; Description: "Start LeetPDF"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\leetpdf-cli.exe"; Parameters: "unregister --delete-data"; Flags: runhidden; RunOnceId: "LeetPDFUnregister"
