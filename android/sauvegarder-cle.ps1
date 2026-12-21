<#
 Sauvegarde chiffrée de la clé de signature Android de Hover (android\hover.keystore).

 Sans cette clé, plus aucune mise à jour de l'application ne s'installe par-dessus l'ancienne : il faudrait désinstaller
 Hover sur chaque téléphone et réassocier tous les ordinateurs. La copie doit donc vivre AILLEURS que sur ce PC
 (clé USB rangée, gestionnaire de mots de passe, autre ordinateur).

 Sauvegarder :  .\sauvegarder-cle.ps1 -Vers E:\          (le script demande une phrase secrète que tu choisis et notes toi-même)
 Restaurer   :  .\sauvegarder-cle.ps1 -Restaurer E:\hover-cle-android.hovercle -Dossier C:\Temp

 La phrase secrète n'est jamais enregistrée. Elle est transformée en clé (PBKDF2, 600 000 tours), la clé protège le fichier
 (AES-256 + contrôle d'intégrité). Le fichier est relu et comparé à l'original avant de te dire que c'est bon.
 Mot de passe interne du keystore : « hoverapp », sauf si la variable HOVER_KEY_PASS était définie à la création de la clé.
#>
param(
    [string]$Vers,
    [string]$Restaurer,
    [string]$Dossier,
    [securestring]$Phrase   # pour les tests ; sinon la phrase est demandée au clavier
)
$ErrorActionPreference = 'Stop'
$magic = [Text.Encoding]::ASCII.GetBytes('HOVERKEY1')

function Get-Keys([securestring]$secret, [byte[]]$salt) {
    $plain = [Net.NetworkCredential]::new('', $secret).Password
    $kdf = [Security.Cryptography.Rfc2898DeriveBytes]::new($plain, $salt, 600000, [Security.Cryptography.HashAlgorithmName]::SHA256)
    try { $kdf.GetBytes(64) } finally { $kdf.Dispose() }
}

function Protect-Bytes([byte[]]$data, [securestring]$secret) {
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $salt = New-Object byte[] 16; $iv = New-Object byte[] 16; $rng.GetBytes($salt); $rng.GetBytes($iv)
    $keys = Get-Keys $secret $salt
    $aes = [Security.Cryptography.Aes]::Create(); $aes.Key = $keys[0..31]; $aes.IV = $iv
    $enc = $aes.CreateEncryptor().TransformFinalBlock($data, 0, $data.Length)
    $body = [byte[]]($magic + $salt + $iv + $enc)
    $mac = [Security.Cryptography.HMACSHA256]::new([byte[]]$keys[32..63]).ComputeHash($body)
    [byte[]]($body + $mac)
}

function Unprotect-Bytes([byte[]]$blob, [securestring]$secret) {
    if ($blob.Length -lt 9 + 32 + 32 -or [Text.Encoding]::ASCII.GetString($blob[0..8]) -ne 'HOVERKEY1') { throw "Ce fichier n'est pas une sauvegarde Hover." }
    $salt = $blob[9..24]; $iv = $blob[25..40]; $body = $blob[0..($blob.Length - 33)]; $mac = $blob[($blob.Length - 32)..($blob.Length - 1)]
    $keys = Get-Keys $secret ([byte[]]$salt)
    $calc = [Security.Cryptography.HMACSHA256]::new([byte[]]$keys[32..63]).ComputeHash([byte[]]$body)
    $diff = 0; for ($i = 0; $i -lt 32; $i++) { $diff = $diff -bor ($calc[$i] -bxor $mac[$i]) }
    if ($diff -ne 0) { throw "Phrase secrète incorrecte, ou fichier abîmé." }
    $aes = [Security.Cryptography.Aes]::Create(); $aes.Key = [byte[]]$keys[0..31]; $aes.IV = [byte[]]$iv
    $cipher = [byte[]]$blob[41..($blob.Length - 33)]
    $aes.CreateDecryptor().TransformFinalBlock($cipher, 0, $cipher.Length)
}

function Read-Secret([string]$label, [bool]$twice) {
    if ($Phrase) { return $Phrase }
    $a = Read-Host $label -AsSecureString
    if ($twice) {
        if ([Net.NetworkCredential]::new('', $a).Password.Length -lt 10) { throw 'Choisis une phrase d''au moins 10 caractères.' }
        $b = Read-Host 'Répète la phrase secrète' -AsSecureString
        if ([Net.NetworkCredential]::new('', $a).Password -ne [Net.NetworkCredential]::new('', $b).Password) { throw 'Les deux phrases sont différentes.' }
    }
    $a
}

function Get-Sha([byte[]]$bytes) { [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($bytes)).Replace('-', '') }

if ($Restaurer) {
    if (-not $Dossier) { throw 'Indique le dossier de destination avec -Dossier.' }
    $out = Unprotect-Bytes ([IO.File]::ReadAllBytes($Restaurer)) (Read-Secret 'Phrase secrète de la sauvegarde' $false)
    New-Item -ItemType Directory -Force $Dossier | Out-Null
    $dest = Join-Path $Dossier 'hover.keystore'
    [IO.File]::WriteAllBytes($dest, $out)
    Write-Host "Clé restaurée : $dest (empreinte $((Get-Sha $out).Substring(0, 12)))"
    return
}

$ks = Join-Path $PSScriptRoot 'hover.keystore'
if (-not (Test-Path $ks)) { throw "Introuvable : $ks" }
if (-not $Vers) { $Vers = Read-Host 'Dossier de la sauvegarde (de préférence une clé USB, pas ce PC)' }
New-Item -ItemType Directory -Force $Vers | Out-Null
$original = [IO.File]::ReadAllBytes($ks)
$blob = Protect-Bytes $original (Read-Secret 'Choisis une phrase secrète (10 caractères ou plus, note-la ailleurs)' $true)
$file = Join-Path $Vers 'hover-cle-android.hovercle'
[IO.File]::WriteAllBytes($file, $blob)
# Vérification : on relit le fichier écrit, on le déchiffre, on compare à l'original
$secretAgain = if ($Phrase) { $Phrase } else { Read-Host 'Tape encore la phrase pour vérifier la copie' -AsSecureString }
$back = Unprotect-Bytes ([IO.File]::ReadAllBytes($file)) $secretAgain
if ((Get-Sha $back) -ne (Get-Sha $original)) { Remove-Item $file; throw 'La copie relue est différente de l''original : sauvegarde annulée.' }
Write-Host "Sauvegarde vérifiée : $file"
Write-Host 'Garde-la HORS de ce PC, avec ta phrase secrète notée à part.'
