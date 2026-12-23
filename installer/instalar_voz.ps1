# INSTALA A COBRANCA POR VOZ (docs/COBRANCA_POR_VOZ.md).
# Rode como Administrador, da pasta do sistema instalado:
#   powershell -ExecutionPolicy Bypass -File installer\instalar_voz.ps1
#
# O que faz (e pode rodar de novo):
#   1. cria <dados>\voz_cobranca com o config.json de fabrica, em modo ENSAIO:
#      enquanto ninguem trocar para VOZ, nada toca;
#   2. registra a tarefa agendada CartorioGestao-Voz: a cada minuto, NA SESSAO
#      do usuario (o servico do sistema roda na sessao 0, que nao tem o som dele);
#   3. cria na area de trabalho a pasta "Cobranca por voz", com os atalhos.
# NAO mexe no servidor, no banco nem nas outras tarefas. NAO instala programa.
#
# -Conta: quem fica com a sessao aberta nesta maquina. O padrao e quem esta
# usando a tela agora (e nao a conta de administrador que abriu este instalador).
# Arquivo em ASCII de proposito (PowerShell 5 le UTF-8 sem BOM errado).
param([string]$Conta = '')
$ErrorActionPreference = 'Stop'
$TaskName = 'CartorioGestao-Voz'
$InstallDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$DataDir = Join-Path $env:ProgramData 'CartorioGestao'
$VozDir = Join-Path $DataDir 'voz_cobranca'
$Python = Join-Path $DataDir 'runtime\Scripts\python.exe'
$PythonW = Join-Path $DataDir 'runtime\Scripts\pythonw.exe'
$Programa = Join-Path $InstallDir 'tools\cobrar_por_voz.py'

function Parar([string]$Texto) { Write-Host "PAROU: $Texto" -ForegroundColor Red; exit 1 }

$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$p = New-Object Security.Principal.WindowsPrincipal($id)
if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Parar 'rode como Administrador.' }
if (-not (Test-Path $Programa)) { Parar "o sistema em $InstallDir ainda nao tem a cobranca por voz (atualize o sistema)." }
foreach ($exe in @($Python, $PythonW)) { if (-not (Test-Path $exe)) { Parar "nao achei o Python do servidor em $exe." } }
if (-not $Conta) { $Conta = (Get-CimInstance Win32_ComputerSystem).UserName }
if (-not $Conta) { Parar 'nao ha ninguem com a sessao aberta na tela. Diga a conta: -Conta MAQUINA\usuario' }

New-Item -ItemType Directory -Force -Path $VozDir | Out-Null
# Quem usa a sessao grava o registro e a pausa, e ajusta o config.json. So nesta pasta.
& icacls.exe $VozDir /grant "${Conta}:(OI)(CI)M" | Out-Null
if ($LASTEXITCODE -ne 0) { Parar "o Windows nao deu a $Conta a permissao na pasta $VozDir." }
$env:CARTORIO_GESTAO_DATA = $DataDir
& $Python $Programa --criar-config
if ($LASTEXITCODE -ne 0) { Parar 'nao consegui criar o config.json.' }

# pythonw: sem janela piscando a cada minuto. Prioridade 7, abaixo do servidor (3).
$quem = New-ScheduledTaskPrincipal -UserId $Conta -LogonType Interactive -RunLevel Limited
$acao = New-ScheduledTaskAction -Execute $PythonW -Argument "`"$Programa`" --tique" -WorkingDirectory $InstallDir
$gatilho = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 1)
$ajustes = New-ScheduledTaskSettingsSet -Priority 7 -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 15) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $TaskName -Principal $quem -Action $acao -Trigger $gatilho -Settings $ajustes -Force | Out-Null

$Atalhos = Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) 'Cobranca por voz'
New-Item -ItemType Directory -Force -Path $Atalhos | Out-Null
$shell = New-Object -ComObject WScript.Shell
function Atalho([string]$Nome, [string]$Alvo, [string]$Argumentos) {
    $lnk = $shell.CreateShortcut((Join-Path $Atalhos "$Nome.lnk"))
    $lnk.TargetPath = $Alvo
    $lnk.Arguments = $Argumentos
    $lnk.WorkingDirectory = $InstallDir
    $lnk.Save()
}
$cmd = "$env:SystemRoot\System32\cmd.exe"
$opcoes = [ordered]@{
    'Silenciar por 1 hora' = '--silenciar 60'; 'Pausar' = '--pausar'; 'Retomar' = '--retomar'
    'Ensaio (sem som)' = '--ensaio'; 'Testar o som' = '--testar-som'; 'Vozes e caixas de som' = '--vozes'
}
foreach ($nome in $opcoes.Keys) {
    Atalho $nome $cmd "/d /s /c `"`"$Python`" `"$Programa`" $($opcoes[$nome]) & pause`""
}
Atalho 'Configuracao' "$env:SystemRoot\System32\notepad.exe" "`"$(Join-Path $VozDir 'config.json')`""

Write-Host "Tarefa $TaskName registrada para $Conta, a cada minuto, com a sessao aberta."
Write-Host "Atalhos em $Atalhos"
Write-Host 'Esta em modo ENSAIO: escreve o que falaria e nao toca som. Para ligar, abra'
Write-Host '"Configuracao" e troque "modo": "ENSAIO" por "modo": "VOZ".'
