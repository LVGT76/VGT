; Inno Setup: gera VGT-Instalador.exe a partir da pasta dist\VGT (gerada por build-windows.bat)  (compilar com: iscc packaging\instalador.iss)
[Setup]
AppName=VGT Facturação
AppVersion=1.0.0-rc.3
AppPublisher=VGT
DefaultDirName={autopf}\VGT
DefaultGroupName=VGT
OutputDir=..\dist
OutputBaseFilename=VGT-Instalador
SetupIconFile=vgt.ico
UninstallDisplayIcon={app}\VGT.exe
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\Portuguese.isl"
[Files]
Source: "..\dist\VGT\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\VGT"; Filename: "{app}\VGT.exe"
Name: "{autodesktop}\VGT"; Filename: "{app}\VGT.exe"
[Run]
Filename: "{app}\VGT.exe"; Description: "Abrir o VGT"; Flags: nowait postinstall skipifsilent
