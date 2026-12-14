"""O MINUTO ENTRE DOIS ENVIOS AO SIRC, contado pelo banco (T075, D7).

POR QUE EXISTE
    O manual do SIRC pede ao menos um minuto entre dois envios
    (`sirc_remessa.INTERVALO_MINIMO_SEGUNDOS`). `sirc_cliente._bater` o impõe,
    mas só dentro do MESMO processo (`_ULTIMO_ENVIO`), e quem manda roda em
    processos diferentes: a tela, no servidor web; o robô das inclusões
    (`sirc_envio_auto`) e o da alteração do acervo (`sirc_alteracao_auto`), cada
    rodada no seu corredor da automação. A conta comum só pode morar no banco.

A MARCA É O QUE CADA UM JÁ GRAVA
    Nada de tabela nova. Vale a mais nova destas:
      · a linha de `ge_envios` do SIRC pelo canal API — a INCERTO que a tela e o
        robô da alteração gravam ANTES da chamada, e a baixa que a remessa pela
        API e o robô das inclusões gravam depois;
      · a marca de tentativa do robô das inclusões em `audit_logs`
        (`MARCAS_DE_TENTATIVA`), gravada ANTES da chamada. O robô da alteração
        não precisa dela: ele manda por `sirc_alteracao_acervo.enviar`, que grava
        a linha INCERTO antes (e a marca dele, que vem antes da conferência do
        minuto, não pode contar contra ele mesmo).
    Só se olha a janela perto de agora (o índice de `audit_logs.ts` faz o resto),
    e a marca «no futuro» também conta: na dúvida, espera.

Só lê.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

import sirc_remessa as SIRC
from bd_nativo import banco

INTERVALO_SEGUNDOS = SIRC.INTERVALO_MINIMO_SEGUNDOS

#: As centrais do SIRC em `ge_envios` (a alteração e a inclusão moram em «SIRC»).
CENTRAIS = ("SIRC", "SIRC_CANCELAMENTO")

#: A marca que o robô das inclusões grava na auditoria ANTES de falar com o
#: SIRC (`sirc_envio_auto.TENTATIVA`; o teste confere).
MARCAS_DE_TENTATIVA = ("SIRC_AUTO_TENTATIVA",)


def _quando(texto) -> datetime | None:
    try:
        return datetime.fromisoformat(str(texto or "").strip().replace(" ", "T")[:19])
    except ValueError:
        return None


def ultimo_envio(con, agora: datetime) -> datetime | None:
    """A marca mais nova de envio ao SIRC perto de `agora`, ou None. Só lê."""
    bd = banco(con)
    desde = (agora - timedelta(seconds=2 * INTERVALO_SEGUNDOS)).isoformat(timespec="seconds")
    marcas = []
    if bd.tem_tabela("ge_envios"):
        centrais = ",".join(["%s"] * len(CENTRAIS))
        marcas.append(bd.valor(
            f"""SELECT MAX(registrado_em) FROM ge_envios
                 WHERE central IN ({centrais}) AND canal = 'API'
                   AND registrado_em >= %s""", (*CENTRAIS, desde)))
    if bd.tem_tabela("audit_logs"):
        acoes = ",".join(["%s"] * len(MARCAS_DE_TENTATIVA))
        marcas.append(bd.valor(
            f"SELECT MAX(ts) FROM audit_logs WHERE action IN ({acoes}) AND ts >= %s",
            (*MARCAS_DE_TENTATIVA, desde)))
    datas = [d for d in (_quando(m) for m in marcas if m) if d]
    return max(datas) if datas else None


def segundos_que_faltam(con, agora: datetime) -> int:
    """Quanto falta para o minuto desde o último envio ao SIRC, de quem for. Só lê."""
    ultimo = ultimo_envio(con, agora)
    if ultimo is None:
        return 0
    passado = (agora - ultimo).total_seconds()
    if passado >= INTERVALO_SEGUNDOS:
        return 0
    # Marca com hora no futuro (relógio adiantado de quem gravou): espera o
    # minuto, e não a diferença inteira — senão o robô dormiria até o tempo
    # dele acabar.
    return min(INTERVALO_SEGUNDOS, math.ceil(INTERVALO_SEGUNDOS - passado))
