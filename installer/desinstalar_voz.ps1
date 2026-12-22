# TIRA A COBRANCA POR VOZ (docs/COBRANCA_POR_VOZ.md). Rode como Administrador:
#   powershell -ExecutionPolicy Bypass -File installer\desinstalar_voz.ps1
#
# Tira a tarefa agendada e os atalhos. A configuracao e o registro do que foi
# falado FICAM em <dados>\voz_cobranca; com -ApagarRegistro, saem tambem.
# NAO mexe no servidor, no banco nem nas outras tarefas.
# Arquivo em ASCII de proposito (PowerShell 5 le UTF-8 sem BOM errado).
param([switch]$ApagarRegistro)
$ErrorActionPreference = 'Stop'
$TaskName = 'CartorioGestao-Voz'
$VozDir = Join-Path (Join-Path $env:ProgramData 'CartorioGestao') 'voz_cobranca'

$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$p = New-Object Security.Principal.WindowsPrincipal($id)
if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host 'PAROU: rode como Administrador.' -ForegroundColor Red; exit 1
}

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Tarefa $TaskName retirada."
} else { Write-Host "A tarefa $TaskName nao estava registrada." }

$Atalhos = Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) 'Cobranca por voz'
if (Test-Path $Atalhos) { Remove-Item -Recurse -Force $Atalhos; Write-Host 'Atalhos retirados.' }

if ($ApagarRegistro -and (Test-Path $VozDir)) {
    Remove-Item -Recurse -Force $VozDir
    Write-Host "Configuracao e registro apagados: $VozDir"
} elseif (Test-Path $VozDir) { Write-Host "A configuracao e o registro ficaram em $VozDir" }
