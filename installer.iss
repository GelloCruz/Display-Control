; Inno Setup script for Tanghal Deck  (compiled by build_exe.bat)
#define AppName "Tanghal Deck"
#ifndef AppVersion
#define AppVersion "1.0"
#endif
#define AppExe "DisplayControl.exe"

[Setup]
AppId={{8C1B3A52-5E0F-4D6B-9A44-DC2026D15B1A}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Tanghal Deck
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=installer_output
OutputBaseFilename=TanghalDeck_Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "firewall"; Description: "Allow phone remote access over Tailscale (asks for admin permission)"; GroupDescription: "Remote access:"

[Files]
Source: "dist\DisplayControl\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; remove the shortcuts that used the old name
Type: files; Name: "{autoprograms}\Display Control.lnk"
Type: files; Name: "{autodesktop}\Display Control.lnk"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
; port 8765, Tailscale addresses only; any older copy of the rule is removed first so it is never doubled
Filename: "{cmd}"; Parameters: "/c netsh advfirewall firewall delete rule name=""TanghalDeck Remote"" & netsh advfirewall firewall add rule name=""TanghalDeck Remote"" dir=in action=allow protocol=TCP localport=8765 remoteip=100.64.0.0/10 profile=any"; Verb: "runas"; Flags: shellexec runhidden waituntilterminated skipifsilent; Tasks: firewall; StatusMsg: "Allowing remote access through Windows Firewall..."
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/c netsh advfirewall firewall delete rule name=""TanghalDeck Remote"""; Verb: "runas"; Flags: shellexec runhidden waituntilterminated; RunOnceId: "RemoveRemoteFirewallRule"

[UninstallDelete]
Type: files; Name: "{app}\settings.json"
Type: files; Name: "{app}\display_names.json"
Type: files; Name: "{app}\error_log.txt"
