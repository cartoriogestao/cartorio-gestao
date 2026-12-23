# Libera no Firewall do servidor a porta do HTTPS, so para a rede local.
# Rodar uma vez, no SERVIDOR. Depois: Configuracoes > Rede > ligar o HTTPS e reiniciar.
param([int]$Porta=8443)
$ErrorActionPreference='Stop'
$admin=([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if(-not $admin){
  Start-Process powershell.exe -Verb RunAs -Wait -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Porta $Porta"
  exit 0
}
$regra='Cartorio Gestao - HTTPS'
& netsh.exe advfirewall firewall delete rule name="$regra" | Out-Null
& netsh.exe advfirewall firewall add rule name="$regra" dir=in action=allow protocol=TCP localport=$Porta remoteip=localsubnet profile=any | Out-Null
if($LASTEXITCODE -ne 0){Write-Host 'Nao foi possivel criar a regra no Firewall.' -ForegroundColor Red; Start-Sleep 8; exit 1}
Write-Host "Porta $Porta liberada para a rede local." -ForegroundColor Green
Write-Host 'Agora: Configuracoes > Rede > ligar o HTTPS, e reiniciar o servidor.'
Start-Sleep 5
