# Active (ou retire avec -Retirer) le déverrouillage à distance de ce PC depuis Hover. Demande l'autorisation de l'administrateur.
param([switch]$Retirer)
$moi = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $suite = if ($Retirer) { ' -Retirer' } else { '' }
    Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`"$suite -Utilisateur $moi"
    exit
}
$ErrorActionPreference = 'Stop'
$dossier = Join-Path $env:ProgramData 'HoverUnlock'
$app = Split-Path -Parent $PSCommandPath
$tache = 'HoverUnlock'
function Fin($m) { Write-Host "`n$m"; Read-Host "Appuie sur Entrée pour fermer"; exit }
if ($args -contains '-Utilisateur') { $moi = $args[[array]::IndexOf($args, '-Utilisateur') + 1] }

if ($Retirer) {
    Stop-ScheduledTask -TaskName $tache -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $tache -Confirm:$false -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$dossier\*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep 1
    Remove-Item $dossier -Recurse -Force -ErrorAction SilentlyContinue
    Fin "Déverrouillage à distance retiré de ce PC. Le code mémorisé a été effacé."
}

Write-Host "Hover - déverrouillage à distance`n"
Stop-ScheduledTask -TaskName $tache -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$dossier\*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep 1
New-Item -ItemType Directory -Force "$dossier\runtime\Lib\site-packages", "$dossier\vault" | Out-Null

# copie de l'interpréteur (l'aide ne dépend pas du dossier de Hover : une mise à jour de Hover n'a donc jamais à l'arrêter)
$py = Join-Path $app 'python'
Get-ChildItem $py -File | Copy-Item -Destination "$dossier\runtime" -Force
Copy-Item (Join-Path $py 'Lib\site-packages\PIL') "$dossier\runtime\Lib\site-packages" -Recurse -Force
Copy-Item (Join-Path $app 'app\unlock_helper.py') "$dossier\unlock_helper.py" -Force

# clé secrète : lisible par toi (Hover) et le système, pas par les autres utilisateurs ; le coffre du code, par le système seul
if (-not (Test-Path "$dossier\key")) {
    $octets = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($octets)
    [IO.File]::WriteAllText("$dossier\key", (($octets | ForEach-Object { $_.ToString('x2') }) -join ''))
}
icacls $dossier /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*${moi}:(OI)(CI)RX" | Out-Null
icacls "$dossier\vault" /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null

$action = New-ScheduledTaskAction -Execute "$dossier\runtime\pythonw.exe" -Argument "`"$dossier\unlock_helper.py`" --launcher" -WorkingDirectory $dossier
$declencheur = New-ScheduledTaskTrigger -AtStartup
$compte = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$reglages = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $tache -Action $action -Trigger $declencheur -Principal $compte -Settings $reglages -Force | Out-Null
Start-ScheduledTask -TaskName $tache
Start-Sleep 6

$cle = (Get-Content "$dossier\key" -Raw).Trim()
try {
    $etat = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/state' -Headers @{ 'x-key' = $cle } -TimeoutSec 5
    Fin "C'est activé. Quand ce PC est verrouillé, Hover sur le téléphone affiche l'écran de connexion et permet de le déverrouiller (version $($etat.version))."
} catch {
    Fin "L'aide est installée mais ne répond pas encore. Redémarre le PC puis ouvre Hover : l'activation sera alors complète."
}
