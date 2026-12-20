# Lance Hover sans fenêtre à l'ouverture de la session Windows, et met un raccourci « Hover » sur le Bureau. Enlever : autostart.ps1 -Remove
param([switch]$Remove, [string]$Python = "$env:USERPROFILE\.venvs\hover\Scripts\pythonw.exe")
$ErrorActionPreference = 'Stop'
$name = 'Hover'
$link = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Hover.lnk'
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false; if (Test-Path $link) { Remove-Item $link }; "Démarrage automatique enlevé."; exit }
if (-not (Test-Path $Python)) { throw "Python introuvable : $Python" }
$me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $Python -Argument 'run.py --log hover.log' -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $me
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$who = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $who -Description 'Hover : bureau à distance depuis le téléphone' -Force | Out-Null
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$s.TargetPath = $Python; $s.Arguments = '"' + (Join-Path $PSScriptRoot 'hover_pc.pyw') + '"'; $s.WorkingDirectory = $PSScriptRoot
$s.IconLocation = Join-Path $PSScriptRoot 'static\hover.ico'; $s.Description = 'Associer un téléphone à ce PC'; $s.Save()
"Hover démarrera à l'ouverture de ta session."
