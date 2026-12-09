#define AppName "Kweet-kee Demo"
#define AppExe "Kweet-kee-Demo.exe"

[Setup]
AppId=Kweet-kee-Standalone-Demo
AppName={#AppName}
AppVersion=1.0.0
DefaultDirName={localappdata}\Programs\Kweet-kee-Demo
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=Kweet-kee-Demo-Setup-1.0.0-x64
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\{#AppExe}

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "dist\Kweet-kee-Demo\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "demo-preview.png"; DestDir: "{app}"; Flags: ignoreversion
Source: "FONT-LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
