"""Corrigir o resumo (`rc_atos.fundamento`) de averbação ou retificação já lavrada.

O QUE É O RESUMO
    A averbação de retificação (Art. 110, erro material) nasce com dois textos
    (`rc_averbacao_modelos`): o TEOR, que vai ao livro e à certidão, e o resumo
    em `rc_atos.fundamento` («Art. 110 da Lei 6.015/1973 - erro material: …»).
    O resumo é o que vai ao SIRC como complemento do ato
    (`sirc_remessa._bloco_dos_atos`, `sirc_alteracao_acervo.atos_do_assento`).

O DEFEITO (T067-D, 11/12/2026)
    Um resumo saiu com erro de digitação, e o teor, certo. Nenhuma tela corrigia
    o resumo depois de lavrado: a correção da ficha (`rc_assento.
    corrigir_informacoes`) só alcança o teor do REGISTRO, e a tela «SIRC:
    fundamento do ato» só escreve onde ele falta. A decisão do titular foi
    corrigir pela tela, com motivo e auditoria — e não por SQL na produção.

AS REGRAS
    - motivo obrigatório, com pelo menos dez letras (o mesmo piso de
      `corrigir_informacoes`);
    - texto novo não vazio, até `LIMITE_DO_FUNDAMENTO` caracteres (o mesmo
      limite de quem o escreve), e diferente do de antes;
    - só AVERBACAO e RETIFICACAO, de assento ATIVO;
    - grava SÓ `fundamento`: o teor, o selo e a data do ato não mudam;
    - a linha do ato fica presa (FOR UPDATE) até o fim da transação.
    O papel (ADMIN e MANAGER) e a auditoria com o texto de antes e o de depois
    são da rota (`atribuicoes_web.rcpn_ato_corrigir_fundamento`): `audit` abre
    transação própria, fora da que grava.
"""
from __future__ import annotations

from typing import Any

from bd_nativo import banco
from rc_assento import RcError
from rc_averbacao_modelos import LIMITE_DO_FUNDAMENTO

#: O mesmo piso do motivo de `rc_assento.corrigir_informacoes`.
MINIMO_DO_MOTIVO = 10

#: Os atos cujo resumo esta correção alcança.
TIPOS_QUE_SE_CORRIGEM = ("AVERBACAO", "RETIFICACAO")


def corrigir_fundamento(con: Any, ato_id: int, *, fundamento: Any, motivo: Any,
                        usuario: str | None = None) -> dict:
    """Troca o resumo (`fundamento`) de um ato lavrado. ESCREVE.

    Devolve `ato_id`, `assento_id`, `tipo`, `de`, `para`, `motivo` e `usuario`
    — o que a rota leva à auditoria. Recusa com `RcError`, mensagem pronta.
    """
    motivo_limpo = str(motivo or "").strip()
    if len(motivo_limpo) < MINIMO_DO_MOTIVO:
        raise RcError(
            "Escreva o motivo da correção do resumo com pelo menos dez letras — "
            "quem abrir o assento depois precisa entender por que mudou.")
    novo = str(fundamento or "").strip()
    if not novo:
        raise RcError("O resumo do ato não pode ficar em branco.")
    if len(novo) > LIMITE_DO_FUNDAMENTO:
        raise RcError(
            f"O resumo do ato tem {len(novo)} caracteres, e o limite é "
            f"{LIMITE_DO_FUNDAMENTO}.")

    bd = banco(con)
    bd._escrita()
    ato = bd.um("SELECT id, assento_id, tipo, fundamento FROM rc_atos "
                "WHERE id = %s FOR UPDATE", (int(ato_id),))
    if not ato:
        raise RcError(f"O ato {ato_id} não existe.")
    tipo = str(ato["tipo"] or "").strip().upper()
    if tipo not in TIPOS_QUE_SE_CORRIGEM:
        raise RcError("Só se corrige por aqui o resumo de averbação ou de "
                      "retificação.")
    assento = bd.um("SELECT situacao FROM rc_assentos WHERE id = %s",
                    (int(ato["assento_id"]),))
    if not assento or str(assento["situacao"] or "").strip().upper() != "ATIVO":
        raise RcError("Só é possível corrigir o resumo de ato de assento ativo.")
    antes = ato["fundamento"]
    if str(antes or "").strip() == novo:
        raise RcError("Nada foi alterado — o resumo novo é igual ao que está "
                      "gravado.")
    bd.escrever("UPDATE rc_atos SET fundamento = %s WHERE id = %s",
                (novo, int(ato["id"])))
    return {
        "ato_id": int(ato["id"]),
        "assento_id": int(ato["assento_id"]),
        "tipo": tipo,
        "de": antes,
        "para": novo,
        "motivo": motivo_limpo,
        "usuario": usuario,
    }
