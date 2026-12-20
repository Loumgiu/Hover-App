# Installe Hover sur ce PC : Python si besoin, dépendances, démarrage automatique et raccourci sur le Bureau.
# À lancer depuis le dossier du projet : powershell -ExecutionPolicy Bypass -File install.ps1
param([string]$Venv = "$env:USERPROFILE\.venvs\hover", [switch]$NoAutostart)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Find-Python {
    $p = "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe"
    if (Test-Path $p) { return $p }
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) { try { $x = & $py.Source -3.11 -c "import sys; print(sys.executable)" 2>$null; if ($x) { return $x } } catch {} }
    return $null
}

if (-not (Test-Path "$Venv\Scripts\python.exe")) {
    $python = Find-Python
    if (-not $python) {
        "Installation de Python 3.11..."
        winget install --id Python.Python.3.11 --exact --source winget --scope user --accept-source-agreements --accept-package-agreements | Out-Null
        $python = Find-Python
        if (-not $python) { throw "Python 3.11 introuvable après l'installation. Ouvre un nouveau terminal et relance ce script." }
    }
    "Création de l'environnement..."
    & $python -m venv $Venv
    if ($LASTEXITCODE) { throw "Création de l'environnement impossible." }
}
"Installation des dépendances (une à deux minutes)..."
& "$Venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE) { throw "Installation des dépendances impossible." }

# Nouveau PC : seuls les téléphones associés peuvent entrer, l'ancien accès par lien reste fermé
if (-not (Test-Path .devices.json) -and -not (Test-Path .token)) {
    [IO.File]::WriteAllText("$PSScriptRoot\.devices.json", '{"legacy": false, "devices": []}')
}
if ($NoAutostart) { "Installé, sans démarrage automatique."; exit }
& "$PSScriptRoot\autostart.ps1" -Python "$Venv\Scripts\pythonw.exe"
if (-not (Test-Path "$env:ProgramFiles\Tailscale\tailscale.exe")) {
    "Pour l'accès hors de la maison, installe Tailscale et connecte-toi au même compte que le téléphone : winget install Tailscale.Tailscale"
}
"Terminé. La fenêtre Hover s'ouvre : clique sur « Associer un téléphone »."
& "$Venv\Scripts\pythonw.exe" "$PSScriptRoot\hover_pc.pyw"
