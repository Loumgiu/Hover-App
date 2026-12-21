# Autorise ce PC à être réveillé par un autre PC Hover (« Wake-on-LAN »). Demande l'autorisation de l'administrateur.
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}
$ErrorActionPreference = 'Stop'
Write-Host "Hover - réveil du PC par le réseau`n"
$cartes = Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' }
if (-not $cartes) { Write-Host "Aucune carte réseau active trouvée."; Read-Host "Appuie sur Entrée pour fermer"; exit }
foreach ($c in $cartes) {
    Write-Host "Carte : $($c.InterfaceDescription)"
    try { Enable-NetAdapterPowerManagement -Name $c.Name -WakeOnMagicPacket Enabled -ErrorAction Stop; Write-Host "  réveil par paquet magique : activé" }
    catch { Write-Host "  réglage Windows : $($_.Exception.Message)" }
    foreach ($nom in 'Wake on Magic Packet', 'Shutdown Wake-On-Lan', 'Shutdown Wake Up', 'Energy Efficient Ethernet', 'Green Ethernet') {
        try {
            $p = Get-NetAdapterAdvancedProperty -Name $c.Name -DisplayName $nom -ErrorAction Stop
            $voulu = if ($nom -like '*Efficient*' -or $nom -like 'Green*') { 'Disabled' } else { 'Enabled' }
            if ($p.DisplayValue -ne $voulu) { Set-NetAdapterAdvancedProperty -Name $c.Name -DisplayName $nom -DisplayValue $voulu -ErrorAction Stop; Write-Host "  $nom : $voulu" }
        } catch { }
    }
    try { powercfg /deviceenablewake "$($c.InterfaceDescription)" | Out-Null; Write-Host "  autorisée à réveiller le PC" } catch { }
}
Write-Host "`nÀ vérifier une seule fois dans le BIOS du PC (touche Suppr au démarrage) : l'option « Wake on LAN » ou « Power On By PCI-E » doit être activée."
Write-Host "Ensuite : mets le PC en veille et, depuis un autre PC Hover, appuie sur « Réveiller »."
Read-Host "`nAppuie sur Entrée pour fermer"
