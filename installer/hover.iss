; Installateur de Hover pour Windows. Compilé par installer/build.py. Installation par utilisateur, sans droits administrateur
; (seule la règle du pare-feu, facultative, en demande).
#ifdef Essai
  #define Name "Hover Essai"
  #define Port "8016"
  #define Output "Hover-Essai"
  #define Id "{{B2E5B0B9-5D0E-4B0C-9C53-6F0A5D7C1E02}"
#else
  #define Name "Hover"
  #define Port "8000"
  #define Output "Hover-Setup"
  #define Id "{{6C1B1F3E-0A7D-4E55-9B1E-2B7E3D4A9F01}"
#endif

[Setup]
AppId={#Id}
AppName={#Name}
AppVersion={#Version}
AppPublisher=Hover
AppPublisherURL=https://github.com/Loumgiu/Hover-App
AppSupportURL=https://github.com/Loumgiu/Hover-App/issues
DefaultDirName={localappdata}\Programs\{#Name}
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
CloseApplications=no
OutputDir=dist
OutputBaseFilename={#Output}
SetupIconFile=..\static\hover.ico
UninstallDisplayIcon={app}\static\hover.ico
UninstallDisplayName={#Name}
WizardStyle=modern
DisableWelcomePage=no
DisableReadyPage=yes
WizardImageFile=art\side.png
WizardSmallImageFile=art\small.png
Compression=lzma2/max
SolidCompression=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Messages]
fr.WelcomeLabel1=Ton PC, dans ta poche
fr.WelcomeLabel2=Hover affiche les fenêtres de ce PC sur ton téléphone, et te laisse les utiliser au doigt.%n%nL'installation prend une minute. Ensuite, un QR code à scanner installe l'application sur ton téléphone et le relie à ce PC.
fr.ClickNext=Clique sur Suivant pour continuer.
fr.WizardSelectTasks=Réglages
fr.SelectTasksDesc=Comment Hover doit-il se comporter sur ce PC ?
fr.WizardInstalling=Installation
fr.InstallingLabel=Hover s'installe, encore un instant.
fr.SelectTasksLabel2=Laisse tout coché si tu hésites, puis clique sur Installer.
fr.FinishedHeadingLabel=Hover est installé
fr.FinishedLabel=Il reste à associer ton téléphone : la fenêtre Hover va te guider.
fr.FinishedLabelNoIcons=Il reste à associer ton téléphone : la fenêtre Hover va te guider.
fr.ClickFinish=Clique sur Terminer pour continuer.

[Tasks]
Name: "autostart"; Description: "Démarrer Hover à l'ouverture de la session (nécessaire pour y accéder quand tu n'es pas devant le PC)"
Name: "desktop"; Description: "Mettre un raccourci sur le Bureau"
Name: "firewall"; Description: "Autoriser les téléphones du même Wi-Fi et de Tailscale (Windows demandera une confirmation)"

[Files]
Source: "work\hover\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

Source: "art\net.png"; Flags: dontcopy

[InstallDelete]
; mise à jour : pas de restes de l'ancienne version ; les téléphones associés sont gardés
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\static"

[Icons]
Name: "{userprograms}\{#Name}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\hover_tray.pyw"" {#Port} --open"; WorkingDir: "{app}"; IconFilename: "{app}\static\hover.ico"; Comment: "Associer un téléphone à ce PC"; AppUserModelID: "Hover.PC"
Name: "{userdesktop}\{#Name}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\hover_tray.pyw"" {#Port} --open"; WorkingDir: "{app}"; IconFilename: "{app}\static\hover.ico"; Comment: "Associer un téléphone à ce PC"; AppUserModelID: "Hover.PC"; Tasks: desktop
Name: "{userprograms}\{#Name} - activer le déverrouillage à distance"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\activer-deverrouillage.ps1"""; WorkingDir: "{app}"; IconFilename: "{app}\static\hover.ico"; Comment: "Permet de déverrouiller ce PC depuis le téléphone quand il est verrouillé"
Name: "{userprograms}\{#Name} - autoriser le réveil du PC"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\activer-reveil.ps1"""; WorkingDir: "{app}"; IconFilename: "{app}\static\hover.ico"; Comment: "Permet à un autre PC Hover de réveiller celui-ci quand il est en veille"
Name: "{userprograms}\{#Name} - tout remettre comme avant"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\secours.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\static\hover.ico"; Comment: "Remet l'écran à l'horizontale et les fenêtres à leur taille d'origine"
Name: "{userstartup}\{#Name}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\hover_tray.pyw"" {#Port}"; WorkingDir: "{app}"; IconFilename: "{app}\static\hover.ico"; Tasks: autostart

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\hover_tray.pyw"" {#Port} --open"; WorkingDir: "{app}"; Description: "Ouvrir Hover et associer un téléphone"; Flags: postinstall nowait skipifsilent
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\hover_tray.pyw"" {#Port}"; WorkingDir: "{app}"; Flags: nowait; Check: WizardSilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\static"
Type: filesandordirs; Name: "{app}\.icons_cache"
Type: filesandordirs; Name: "{app}\.browser_profile"
Type: filesandordirs; Name: "{app}\.certs"
Type: files; Name: "{app}\.*"
Type: files; Name: "{app}\hover.log*"
Type: files; Name: "{app}\shortcuts.json"
Type: dirifempty; Name: "{app}"

[Code]
var
  NetPage: TWizardPage;
  NetNow, NetLater: TNewRadioButton;

function HasTailscale: Boolean;
begin
  Result := FileExists(ExpandConstant('{commonpf64}\Tailscale\tailscale.exe'));
end;

procedure OpenTerms(Sender: TObject);
var
  Code: Integer;
begin
  ShellExec('open', 'https://tailscale.com/terms', '', '', SW_SHOWNORMAL, ewNoWait, Code);
end;

function AddText(Caption: String; Top, Height: Integer): TNewStaticText;
begin
  Result := TNewStaticText.Create(NetPage);
  Result.Parent := NetPage.Surface;
  Result.AutoSize := False;
  Result.WordWrap := True;
  Result.SetBounds(0, Top, NetPage.SurfaceWidth, Height);
  Result.Caption := Caption;
end;

function AddChoice(Caption: String; Top: Integer): TNewRadioButton;
begin
  Result := TNewRadioButton.Create(NetPage);
  Result.Parent := NetPage.Surface;
  Result.SetBounds(0, Top, NetPage.SurfaceWidth, ScaleY(20));
  Result.Caption := Caption;
end;

{ Écran Tailscale : à quoi ça sert, et installation en un clic. Sauté s'il est déjà là. }
procedure InitializeWizard;
var
  Image: TBitmapImage;
  Link: TNewStaticText;
  Y: Integer;
begin
  NetPage := CreateCustomPage(wpWelcome, 'Utiliser Hover en dehors de chez toi', 'En 4G, en 5G ou depuis un autre Wi-Fi, Hover a besoin de Tailscale.');
  ExtractTemporaryFile('net.png');
  Image := TBitmapImage.Create(NetPage);
  Image.Parent := NetPage.Surface;
  Image.SetBounds(0, 0, NetPage.SurfaceWidth, NetPage.SurfaceWidth * 136 div 500);
  Image.Stretch := True;
  Image.PngImage.LoadFromFile(ExpandConstant('{tmp}\net.png'));
  Y := Image.Height + ScaleY(12);
  AddText('Tailscale relie ton téléphone et ton PC par un lien privé, sans rien ouvrir sur ta box. C''est un service indépendant de Hover, gratuit pour un usage personnel. Il te faudra un compte, et la même application sur ton téléphone : Hover te guidera.', Y, ScaleY(50));
  Y := Y + ScaleY(56);
  NetNow := AddChoice('Installer Tailscale maintenant (conseillé)', Y);
  NetLater := AddChoice('Pas maintenant : Hover marchera seulement sur le même Wi-Fi que ce PC', Y + ScaleY(24));
  NetNow.Checked := True;
  Link := AddText('En l''installant, tu acceptes ses conditions d''utilisation (tailscale.com/terms).', Y + ScaleY(52), ScaleY(18));
  Link.Cursor := crHand;
  Link.Font.Style := [fsUnderline];
  Link.OnClick := @OpenTerms;
end;

procedure CurPageChanged(PageID: Integer);
begin
  if PageID = wpSelectTasks then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);
  if PageID = wpFinished then
  begin
    WizardForm.FinishedHeadingLabel.Caption := 'Hover est installé';
    WizardForm.FinishedHeadingLabel.Visible := True;
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = NetPage.ID) and HasTailscale and (ExpandConstant('{param:MontrerTailscale|0}') <> '1');
end;

{ Installe Tailscale avec winget, qui vérifie le fichier ; sinon, ouvre la page officielle }
procedure InstallTailscale;
var
  Code: Integer;
  Winget: String;
begin
  WizardForm.StatusLabel.Caption := 'Installation de Tailscale... Windows va te demander une confirmation.';
  WizardForm.FilenameLabel.Caption := '';
  Winget := ExpandConstant('{localappdata}\Microsoft\WindowsApps\winget.exe');
  if FileExists(Winget) then
    Exec(Winget, 'install --id Tailscale.Tailscale --exact --source winget --silent --accept-source-agreements --accept-package-agreements', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if not HasTailscale then
  begin
    SuppressibleMsgBox('Tailscale n''a pas pu être installé automatiquement. Sa page de téléchargement officielle va s''ouvrir.', mbInformation, MB_OK, IDOK);
    ShellExec('open', 'https://tailscale.com/download/windows', '', '', SW_SHOWNORMAL, ewNoWait, Code);
  end;
end;

{ Arrête le Hover de ce dossier, et lui seul }
procedure StopHover;
var
  Locator, Wmi, List, Proc: Variant;
  I: Integer;
  Path: String;
begin
  try
    Path := ExpandConstant('{app}\python\pythonw.exe');
    StringChangeEx(Path, '\', '\\', True);
    StringChangeEx(Path, '''', '\''', True);
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Wmi := Locator.ConnectServer('.', 'root\cimv2');
    List := Wmi.ExecQuery('SELECT * FROM Win32_Process WHERE ExecutablePath = ''' + Path + '''');
    for I := 0 to List.Count - 1 do
    begin
      Proc := List.ItemIndex(I);
      Proc.Terminate();
    end;
    if List.Count > 0 then Sleep(1500);
  except
    Log('Arrêt de Hover : ' + GetExceptionMessage);
  end;
end;

function Netsh(Params: String): Boolean;
var
  Code: Integer;
begin
  Result := ShellExec('runas', ExpandConstant('{sys}\netsh.exe'), 'advfirewall firewall ' + Params, '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

#ifndef Essai
function InitializeSetup: Boolean;
var
  Code: Integer;
begin
  Result := True;
  { version du projet déjà lancée par une tâche planifiée : les deux se disputeraient le même port }
  if Exec(ExpandConstant('{sys}\schtasks.exe'), '/query /tn Hover', '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0) then
    Result := SuppressibleMsgBox('Hover est déjà installé sur ce PC à partir du dossier du projet. Les deux ne peuvent pas fonctionner en même temps.' + #13#10#13#10 + 'Installer quand même ?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES;
end;
#endif

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopHover;
  Result := '';
end;

procedure CurStepChanged(Step: TSetupStep);
begin
  if Step <> ssPostInstall then exit;
  { premier lancement : seuls les téléphones associés peuvent entrer, pas d'accès par simple lien }
  if not FileExists(ExpandConstant('{app}\.devices.json')) then
    SaveStringToFile(ExpandConstant('{app}\.devices.json'), '{"legacy": false, "devices": []}', False);
  if NetNow.Checked and not HasTailscale and not WizardSilent then InstallTailscale;
  if WizardIsTaskSelected('firewall') and not RegValueExists(HKCU, 'Software\{#Name}', 'Firewall') then
  begin
    if Netsh('add rule name="{#Name}" dir=in action=allow protocol=TCP localport={#Port} remoteip=localsubnet,100.64.0.0/10 program="' + ExpandConstant('{app}\python\pythonw.exe') + '"') then
      RegWriteDWordValue(HKCU, 'Software\{#Name}', 'Firewall', 1)
    else
      SuppressibleMsgBox('Le pare-feu n''a pas été réglé. Si le téléphone ne trouve pas ce PC, relance cet installateur et accepte la demande de Windows.', mbInformation, MB_OK, IDOK);
  end;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usUninstall then
  begin
    StopHover;
    if RegValueExists(HKCU, 'Software\{#Name}', 'Firewall') then
      Netsh('delete rule name="{#Name}"');
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\{#Name}');
  end;
end;
