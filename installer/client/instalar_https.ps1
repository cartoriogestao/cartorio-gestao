# Instala neste computador o certificado do Cartorio Gestao e cria o atalho HTTPS.
# Rodar uma vez em cada computador. O certificado so vale para a rede local.
param([string]$Servidor='')
$ErrorActionPreference='Stop'
function Sair([string]$texto){Write-Host $texto -ForegroundColor Red; exit 1}

if(-not $Servidor){
  $localizar=Join-Path $PSScriptRoot 'localizar_servidor.ps1'
  $Servidor=(& $localizar -NoOpen | Select-Object -Last 1)
}
if(-not $Servidor){Sair 'Servidor nao localizado. Rode CONFIGURAR_SERVIDOR.cmd e tente de novo.'}
$Servidor=([string]$Servidor).TrimEnd('/')
$saude=Invoke-RestMethod -UseBasicParsing -Uri "$Servidor/saude" -TimeoutSec 5
if(-not $saude.https_port){Sair 'O HTTPS ainda nao esta ligado no servidor (Configuracoes > Rede).'}

$Arquivo=Join-Path $env:TEMP 'cartorio-gestao-rede.crt'
Invoke-WebRequest -UseBasicParsing -Uri "$Servidor/https/certificado.crt" -OutFile $Arquivo -TimeoutSec 10
$sha=[System.Security.Cryptography.SHA256]::Create()
$soma=([BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($Arquivo)))).Replace('-','')
$impressao=($soma -replace '(.{4})','$1 ').Trim()

Write-Host ''
Write-Host 'Confira: o codigo abaixo tem de ser IGUAL ao da tela Configuracoes > Rede do sistema.'
Write-Host ''
Write-Host "  $impressao" -ForegroundColor Cyan
Write-Host ''
if((Read-Host 'E igual? (S/N)') -notmatch '^[sS]'){Sair 'Nada foi instalado. Avise o responsavel pelo sistema.'}

$comando="Import-Certificate -FilePath '$($Arquivo.Replace("'","''"))' -CertStoreLocation Cert:\LocalMachine\Root | Out-Null"
$codificado=[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($comando))
$p=Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList "-NoProfile -EncodedCommand $codificado"
if($p.ExitCode -ne 0){Sair 'O certificado nao foi instalado (precisa de administrador).'}

# O nome da maquina nao muda quando o endereco IP muda; o IP e a alternativa.
$porta=[int]$saude.https_port
$nome=([string]$saude.hostname).Split('.')[0].ToLower()
$enderecos=@("https://${nome}:$porta","https://$(([Uri]$Servidor).Host):$porta")
[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
$seguro=''
foreach($e in $enderecos){
  try{ Invoke-RestMethod -UseBasicParsing -Uri "$e/saude" -TimeoutSec 5 | Out-Null; $seguro=$e; break }catch{}
}
if(-not $seguro){Sair "Certificado instalado, mas a porta $porta nao respondeu. No servidor, rode LIGAR_HTTPS.cmd."}

$shell=New-Object -ComObject WScript.Shell
$atalho=$shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Cartorio Gestao (seguro).url'))
$atalho.TargetPath=$seguro
$atalho.Save()
Write-Host "Pronto. Atalho 'Cartorio Gestao (seguro)' na Area de Trabalho: $seguro" -ForegroundColor Green
Start-Process $seguro
exit 0
