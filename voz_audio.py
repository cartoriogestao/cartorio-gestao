"""O SOM DA COBRANÇA POR VOZ — o único pedaço que conhece a máquina.

O resto do programa só pede `falar(texto)`. Outra máquina, ou outro motor de voz, é outra
classe com esse método e mais uma linha em `do_sistema`: nem a regra, nem a leitura, nem o
registro mudam.

HOJE: A VOZ DO PRÓPRIO WINDOWS (SAPI), pelo PowerShell 5.1 que já vem com ele. Nada se
instala, e o texto não sai da máquina.

O QUE FALTA NÃO VIRA PADRÃO. A voz ou a caixa de som pedida que não existe é ERRO, e não
«usa a outra»: a saída padrão pode ser a do balcão, e quem escolheu a de dentro da casa
escolheu por causa do público.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys

from voz_cobranca import Config, VozErro

PRAZO_S = 90

# O pedido chega pelo ambiente, em JSON só com ASCII: não passa pela linha de comando, e o
# console não troca os acentos. 416 é o português do Brasil, em hexadecimal, no SAPI. O 16
# do Speak (SVSFIsNotXML) faz «<» ser texto, e não marca.
_ROTEIRO = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
function Itens($colecao) { for ($i = 0; $i -lt $colecao.Count; $i++) { $colecao.Item($i) } }
function Achar($itens, [string]$pedaco) {
    $itens | Where-Object { $_.GetDescription().IndexOf($pedaco, [StringComparison]::OrdinalIgnoreCase) -ge 0 } |
        Select-Object -First 1
}
try {
    $p = $env:CG_VOZ_PEDIDO | ConvertFrom-Json
    $v = New-Object -ComObject SAPI.SpVoice
    $vozes = @(Itens $v.GetVoices('Language=416'))
    $saidas = @(Itens $v.GetAudioOutputs())
    if ($p.acao -eq 'listar') {
        $r = @{ vozes = @($vozes | ForEach-Object { $_.GetDescription() })
                saidas = @($saidas | ForEach-Object { $_.GetDescription() }) }
    } else {
        if ($vozes.Count -eq 0) { throw 'SEM_VOZ' }
        $voz = Achar $vozes $p.voz
        if (-not $voz) { throw 'VOZ_NAO_ACHADA' }
        if ($saidas.Count -eq 0) { throw 'SEM_SAIDA' }
        if ($p.saida) {
            $saida = Achar $saidas $p.saida
            if (-not $saida) { throw 'SAIDA_NAO_ACHADA' }
            $v.AudioOutput = $saida
        }
        $v.Voice = $voz
        $v.Volume = [int]$p.volume
        $v.Rate = [int]$p.velocidade
        [void]$v.Speak([string]$p.texto, 16)
        $r = @{ ok = $true }
    }
} catch { $r = @{ erro = $_.Exception.Message } }
$r | ConvertTo-Json -Compress
"""

_ERROS = {
    "SEM_VOZ": "O Windows não tem voz em português do Brasil. Instale em Configurações → Hora e idioma → "
               "Fala → Adicionar vozes.",
    "VOZ_NAO_ACHADA": "A voz pedida no config.json não está neste Windows. Veja a lista com --vozes.",
    "SEM_SAIDA": "O Windows não mostra nenhuma caixa de som nesta sessão.",
    "SAIDA_NAO_ACHADA": "A caixa de som pedida no config.json não está ligada. Veja a lista com --vozes.",
}


class VozDoWindows:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    def _pedir(self, pedido: dict) -> dict:
        try:
            feito = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                 base64.b64encode(_ROTEIRO.encode("utf-16-le")).decode("ascii")],
                env={**os.environ, "CG_VOZ_PEDIDO": json.dumps(pedido)}, stdin=subprocess.DEVNULL,
                capture_output=True, timeout=PRAZO_S, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as erro:
            raise VozErro(f"A fala não terminou em {PRAZO_S} s.") from erro
        except OSError as erro:
            raise VozErro(f"O PowerShell não abriu ({type(erro).__name__}).") from erro
        try:
            resposta = json.loads(feito.stdout.decode("utf-8", errors="replace").strip().lstrip("\ufeff"))
        except ValueError as erro:
            raise VozErro(f"O Windows não respondeu à fala (código {feito.returncode}).") from erro
        if recado := resposta.get("erro"):
            raise VozErro(_ERROS.get(recado, f"O Windows recusou a fala: {recado}"))
        return resposta

    def falar(self, texto: str) -> None:
        """Fala e só volta quando terminou. Levanta `VozErro` se não saiu som."""
        self._pedir({"acao": "falar", "texto": texto, "voz": self.cfg.voz, "saida": self.cfg.saida,
                     "volume": self.cfg.volume, "velocidade": self.cfg.velocidade})

    def listar(self) -> dict[str, list[str]]:
        """As vozes em português do Brasil e as caixas de som que esta sessão enxerga."""
        r = self._pedir({"acao": "listar"})
        return {"vozes": list(r.get("vozes") or []), "saidas": list(r.get("saidas") or [])}


def do_sistema(cfg: Config) -> VozDoWindows:
    if sys.platform != "win32":
        raise VozErro("Nesta versão o som só sai no Windows. O ensaio funciona em qualquer máquina.")
    return VozDoWindows(cfg)
