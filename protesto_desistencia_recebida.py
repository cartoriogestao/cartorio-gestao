"""O PEDIDO DE DESISTÊNCIA QUE NÃO VEM PELA CRA — balcão, e-mail, CENPROT.

O FURO (T040, 02/12/2026)
    A desistência que chega pela CRA entra em `pt_cra_pedidos` e trava a
    lavratura enquanto não se efetiva. A que chega pelo balcão, por e-mail ou
    de título da CENPROT não passava por lugar nenhum: ela só existia quando a
    escrevente a aplicava na ficha, e até lá o título podia ser intimado ou
    protestado com o pedido em cima da mesa.

O QUE ESTE MÓDULO FAZ
    `registrar` — a escrevente registra na ficha que o pedido CHEGOU: o dia,
        de quem, como chegou e, se houver, o papel (o anexo vai a
        `attachments`, pela rota). O pedido fica PENDENTE, e a régua única
        (`protesto.desistencia_pendente`) passa a vê-lo: a lavratura, a
        intimação, o aviso, o edital e as filas o respeitam.
    `recusar` — o pedido que não se aplica (de quem não pode desistir, de
        título errado, retirado pelo próprio credor) sai com o motivo escrito.
    A APLICAÇÃO NÃO É DAQUI: é o fluxo de desistência que já existe — o ato
        DESISTENCIA na ficha, com o caixa aberto (`protesto.lancar_desistencia`).
        Lavrado o ato, o pedido fica APLICADO, com o ato ao lado.

O QUE ELE NÃO FAZ
    Não lavra, não sela e não cobra. Não decide se a desistência antes da
    intimação paga emolumento (CN-MA art. 881, § 2º): é decisão do titular,
    ainda não tomada, e a conta das custas não muda aqui.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from bd_nativo import banco
import protesto as PT

#: Os estados do pedido.
PENDENTE = "PENDENTE"
APLICADO = "APLICADO"
RECUSADO = "RECUSADO"

#: Como o pedido chegou — a mesma lista que a régua usa para dizer de onde veio.
CANAIS = PT.CANAIS_DA_DESISTENCIA

#: O tipo do anexo em `attachments` (o papel do pedido). Abre na ficha do
#: título (`app.TELA_DO_ANEXO`).
ENTIDADE_DO_ANEXO = "PT_DESISTENCIA_RECEBIDA"

#: Em que situação o título aceita o registro: antes do protesto lavrado. A
#: desistência de título já protestado não é desistência — é cancelamento.
SITUACOES_QUE_ACEITAM = ("RECEBIDO", "APONTADO", "INTIMADO")

#: Quantas letras o motivo da recusa precisa ter — a régua de
#: `protesto_cra_pedidos.MINIMO_DE_LETRAS`: «ok» não é motivo.
MINIMO_DE_LETRAS = 15

#: Quantas letras o nome de quem pediu precisa ter.
MINIMO_DO_NOME = 3


class DesistenciaRecebidaError(ValueError):
    """Erro de regra do pedido registrado na ficha, com a frase pronta."""


def _letras(texto: Any) -> int:
    return sum(1 for ch in str(texto or "") if ch.isalpha())


def _dia(valor: Any, *, hoje: str) -> str:
    texto = str(valor or "").strip()[:10]
    try:
        dia = date.fromisoformat(texto)
    except ValueError:
        raise DesistenciaRecebidaError(
            "Informe o dia em que o pedido de desistência chegou.") from None
    if dia.isoformat() > str(hoje)[:10]:
        raise DesistenciaRecebidaError(
            "O dia em que o pedido chegou não pode ser depois de hoje.")
    return dia.isoformat()


def registrar(con, titulo_id: int, *, recebido_em: Any, quem_pediu: Any,
              canal: Any, agora: str, usuario: str | None = None,
              observacao: Any = None) -> dict:
    """Registra que o pedido de desistência CHEGOU. ESCREVE.

    Um pedido pendente por título: o segundo papel do mesmo pedido vai como
    anexo, e não como outro pedido.
    """
    bd = banco(con)
    tit = PT.titulo_para_gravar(bd, titulo_id)        # a linha fica presa
    if not tit:
        raise DesistenciaRecebidaError(f"Título {titulo_id} não encontrado.")
    if tit["situacao"] not in SITUACOES_QUE_ACEITAM:
        raise DesistenciaRecebidaError(
            f"O título {tit['numero_titulo']} está {tit['situacao']}. O pedido "
            f"de desistência se registra antes do protesto lavrado; depois "
            f"dele, o caminho é o cancelamento — avise o oficial.")
    dia = _dia(recebido_em, hoje=str(agora)[:10])
    nome = " ".join(str(quem_pediu or "").split())
    if _letras(nome) < MINIMO_DO_NOME:
        raise DesistenciaRecebidaError(
            "Escreva de quem é o pedido de desistência (o credor ou quem o "
            "representa).")
    como = str(canal or "").strip().upper()
    if como not in CANAIS:
        raise DesistenciaRecebidaError(
            "Escolha como o pedido chegou: "
            + ", ".join(CANAIS.values()) + ".")
    ja = bd.um(
        """SELECT id FROM pt_desistencias_recebidas
            WHERE titulo_id = %s AND estado = %s LIMIT 1""",
        (int(titulo_id), PENDENTE))
    if ja:
        raise DesistenciaRecebidaError(
            f"O título {tit['numero_titulo']} já tem um pedido de desistência "
            f"pendente registrado na ficha. Aplique-o ou registre a recusa; um "
            f"papel novo do mesmo pedido vai como anexo.")
    obs = " ".join(str(observacao or "").split())[:2000] or None
    pedido_id = int(bd.escrever(
        """INSERT INTO pt_desistencias_recebidas(titulo_id, recebido_em,
               quem_pediu, canal, observacao, estado, registrado_em,
               registrado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (int(titulo_id), dia, nome[:300], como, obs, PENDENTE, agora,
         usuario))[0]["id"])
    return {"pedido_id": pedido_id, "titulo_id": int(titulo_id),
            "numero_titulo": tit["numero_titulo"], "recebido_em": dia,
            "canal": como, "estado": PENDENTE}


def recusar(con, pedido_id: int, *, motivo: Any, agora: str,
            usuario: str | None = None) -> dict:
    """Registra por que o pedido não se aplica, e ele deixa de travar. ESCREVE."""
    texto = str(motivo or "").strip()
    if _letras(texto) < MINIMO_DE_LETRAS:
        raise DesistenciaRecebidaError(
            f"Escreva o motivo — pelo menos {MINIMO_DE_LETRAS} letras. Ele "
            f"fica com o pedido e na auditoria, com o seu nome.")
    bd = banco(con)
    bd._escrita()      # a linha fica presa até o fim da transação
    p = bd.um("SELECT * FROM pt_desistencias_recebidas WHERE id = %s "
              "FOR UPDATE", (int(pedido_id),))
    if not p:
        raise DesistenciaRecebidaError(f"Pedido {pedido_id} não encontrado.")
    if p["estado"] != PENDENTE:
        raise DesistenciaRecebidaError(
            f"Este pedido já está {p['estado']} — não há o que recusar.")
    bd.escrever(
        """UPDATE pt_desistencias_recebidas
              SET estado = %s, tratado_em = %s, tratado_por = %s, motivo = %s
            WHERE id = %s""",
        (RECUSADO, agora, usuario, texto[:2000], int(pedido_id)))
    return {**dict(p), "estado": RECUSADO, "motivo": texto[:2000]}


def anexos(con, pedido_id: int) -> list[dict]:
    """Os papéis do pedido. Só LÊ."""
    bd = banco(con)
    if not bd.tem_tabela("attachments"):
        return []
    return [dict(r) for r in bd.ler(
        """SELECT id, original_name, uploaded_at FROM attachments
            WHERE entity_type = %s AND entity_id = %s ORDER BY id""",
        (ENTIDADE_DO_ANEXO, int(pedido_id)))]


def do_titulo(con, titulo_id: int) -> dict:
    """Para a ficha: os pedidos deste título, o pendente primeiro. Só LÊ."""
    bd = banco(con)
    linhas = [dict(r) for r in bd.ler(
        """SELECT * FROM pt_desistencias_recebidas WHERE titulo_id = %s
            ORDER BY CASE WHEN estado = %s THEN 0 ELSE 1 END, id DESC""",
        (int(titulo_id), PENDENTE))]
    for p in linhas:
        p["canal_rotulo"] = CANAIS.get(str(p.get("canal") or ""), "—")
        p["anexos"] = anexos(bd, int(p["id"]))
    return {"pendentes": [p for p in linhas if p["estado"] == PENDENTE],
            "historico": [p for p in linhas if p["estado"] != PENDENTE]}


def pendentes(con, limite: int = 200) -> list[dict]:
    """Os pedidos registrados na ficha que ainda travam o título. Só LÊ."""
    return [dict(r) for r in banco(con).ler(
        """SELECT p.id, p.titulo_id, p.recebido_em, p.canal, p.registrado_em,
                  t.numero_titulo, t.protocolo, t.situacao,
                  t.apresentante_codigo
             FROM pt_desistencias_recebidas p
             JOIN pt_titulos t ON t.id = p.titulo_id
            WHERE p.estado = %s AND t.situacao <> 'DESISTIDO'
            ORDER BY p.recebido_em, p.id LIMIT %s""",
        (PENDENTE, int(limite)))]
