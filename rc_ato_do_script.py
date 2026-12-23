"""Tirar pela tela, com motivo, o ato que o script da margem gravou por engano (T088).

O DEFEITO (decisão do titular, 15/12/2026)
    Os scripts da margem (`lancar_margem`, de 10/11/2026, e
    `atos_a_margem_do_acervo`, de 09/11/2026) copiaram para a ficha, como ato,
    o que estava escrito na margem do livro de papel. Em algumas fichas a cópia
    é a «obs» da própria lavratura, e virou averbação. Nenhuma tela tirava esse
    ato: a ficha só oferece fundamento, etiqueta e «selar novamente»; a fila de
    correções de ofício não tem tipo de ato do RCPN; e o único `DELETE FROM
    rc_atos` da casa é o que desfaz o ato quando o selo falha.

O QUE ESTE MÓDULO FAZ
    O oficial (ADMIN, e só ele: nem o TI nem conta de robô) tira o ato pela
    ficha. A tela mostra o ato antes (`conferir`), pede o motivo escrito e o
    número do ato digitado, e só então apaga a linha (`tirar`).

AS REGRAS
    - só ato gravado por script da margem: `criado_por` começando com
      `lancar_margem` ou `atos_a_margem`, ou `origem_chave` começando com
      `ACERVO_TRANSCRITO:MARGEM:`; o lavrado aqui, o MANUAL e o resto, não;
    - sem selo, e nunca o REGISTRO; nem ato de assento cancelado;
    - nada pode apontar para ele: selo, caixa, folha de segurança, lugar no
      livro, checklist, leitura, PLD, retificação, certidão (`VINCULOS` e as
      chaves estrangeiras que o banco tiver para `rc_atos`);
    - a certidão do assento emitida depois do ato, sem cancelar, que traz o
      teor dele, recusa; a que não traz, só avisa;
    - a alteração do assento já aceita no SIRC depois que o ato foi gravado NÃO
      recusa, mas avisa: tirar aqui não tira lá.

O CAMINHO DE VOLTA
    A linha inteira (todas as colunas) vai para a auditoria, na MESMA transação
    do DELETE (`identidade_do_robo.registrar`): sem auditoria gravada, nada se
    apaga. `desfazer` lê essa auditoria e devolve a linha com o mesmo id.
    Não há tabela nova: a auditoria é o registro da correção.

    O ato sai de todo lugar que lê `rc_atos` direto: a ficha, a tela A
    (`sirc_alteracao_acervo.atos_do_assento`), o robô da alteração, a remessa,
    as certidões e a tela do fundamento. Por isso apagar basta — uma «marca»
    exigiria que cada leitor a respeitasse.
"""
from __future__ import annotations

import json
import re
from typing import Any

import identidade_do_robo as IDR
import papeis as PAP
from bd_nativo import banco


class AtoDoScriptError(Exception):
    """Recusa com a mensagem pronta para a tela."""


#: A auditoria da retirada (com a linha inteira) e a da volta.
ACAO_TIRADO = "RCPN_ATO_DO_SCRIPT_TIRADO"
ACAO_DEVOLVIDO = "RCPN_ATO_DO_SCRIPT_DEVOLVIDO"

#: Quem gravou o ato, nas palavras dos dois scripts da margem.
CRIADORES_DO_SCRIPT = ("lancar_margem", "atos_a_margem")
#: A chave de origem dos atos da margem copiados pelos scripts.
CHAVE_DO_SCRIPT = "ACERVO_TRANSCRITO:MARGEM:"

#: Só estes tipos se tiram. O REGISTRO, nunca.
TIPOS_QUE_SE_TIRAM = ("AVERBACAO", "ANOTACAO", "RETIFICACAO")

#: O motivo tem de dizer o que se conferiu.
MINIMO_DE_LETRAS = 20

#: O papel VERDADEIRO de quem tira e de quem devolve (o TI equivale ao ADMIN
#: para entrar nas telas, mas não decide isto).
QUEM_TIRA = ("ADMIN",)

#: O SIRC aceitou o envio.
ACEITO_NO_SIRC = ("ENVIADO", "JA_NO_SIRC")

#: Onde um ato do RCPN é apontado por (tabela, id) — o que não é chave
#: estrangeira de verdade. A chave estrangeira o banco diz (`_chaves_estrangeiras`).
VINCULOS: tuple[tuple[str, str, str], ...] = (
    ("sd_selos", "tabela", "ato_id"),
    ("sd_selos_retificacoes", "tabela", "ato_id"),
    ("cx_item_do_ato", "tabela", "ato_id"),
    ("cx_selo_aguardando", "tabela", "ato_id"),
    ("cx_selo_coberturas", "tabela", "ato_id"),
    ("cx_selo_creditos", "tabela", "ato_id"),
    ("cx_selo_creditos", "usado_por_tabela", "usado_por_ato_id"),
    ("cx_selo_liberacoes", "tabela", "ato_id"),
    ("cx_deposito_usos", "tabela", "ato_id"),
    ("pp_folhas", "tabela", "ato_id"),
    ("pp_movimentos", "tabela", "ato_id"),
    ("rc_checklists", "tabela", "ato_id"),
    ("ge_leituras", "tabela", "ato_id"),
    ("pld_casos", "tabela", "ato_id"),
    ("nu_lugares", "tabela", "referencia"),
    ("at_certidoes", "tabela", "registro_id"),
)

#: Quanto do teor a tela mostra, e quanto dele se procura na certidão.
TEOR_RESUMIDO = 300
TRECHO_DA_CERTIDAO = 40

_IDENTIFICADOR = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


# ------------------------------------------------------------ o que calcula

def _texto(valor: Any) -> str:
    return str(valor or "").strip()


def _letras(texto: Any) -> int:
    return sum(1 for ch in str(texto or "") if ch.isalpha())


def _corrido(texto: Any) -> str:
    return re.sub(r"\s+", " ", str(texto or "")).strip().lower()


def _instante(texto: Any) -> str:
    """O ISO com «T», para comparar a data do banco com a do ato."""
    return _texto(texto).replace(" ", "T")


def _data_br(texto: Any) -> str:
    bruto = _texto(texto)[:10]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", bruto):
        return f"{bruto[8:10]}/{bruto[5:7]}/{bruto[0:4]}"
    return bruto or "—"


def e_do_script(ato: Any) -> bool:
    """O ato foi gravado por um dos scripts da margem? Só calcula."""
    if not ato:
        return False
    criado_por = _texto(ato.get("criado_por"))
    chave = _texto(ato.get("origem_chave"))
    return (any(criado_por.startswith(c) for c in CRIADORES_DO_SCRIPT)
            or chave.startswith(CHAVE_DO_SCRIPT))


def pode_oferecer(ato: Any) -> bool:
    """A ficha mostra o link? Só a regra que se vê na linha (script, sem selo,
    não é REGISTRO); o resto a tela confere. Só calcula."""
    return (e_do_script(ato) and not _texto(ato.get("selo"))
            and _texto(ato.get("tipo")).upper() in TIPOS_QUE_SE_TIRAM)


def _pessoa(quem: Any) -> dict | None:
    """A linha do usuário como dict (a da sessão é `Linha`/`Row`)."""
    if not quem:
        return None
    try:
        return dict(quem)
    except (TypeError, ValueError):
        return None


def _recusa_de_quem(quem: Any) -> str | None:
    quem = _pessoa(quem)
    if not quem:
        return "Entre com a sua conta para tirar o ato."
    try:
        robo = int(quem.get("eh_robo") or 0) == 1
    except (TypeError, ValueError):
        robo = True
    if robo:
        return "Conta de robô não tira ato da ficha: quem decide é o oficial."
    if PAP.papel_de(quem) not in QUEM_TIRA:
        return "Só o oficial (ADMIN) tira da ficha o ato gravado pelo script da margem."
    return None


def _recusa_do_motivo(motivo: Any) -> str | None:
    if _letras(motivo) < MINIMO_DE_LETRAS:
        return (f"Escreva o motivo com pelo menos {MINIMO_DE_LETRAS} letras — "
                "por exemplo, «conferido na imagem do termo: obs da lavratura, "
                "não averbação».")
    return None


# ------------------------------------------------------------ o que lê

def _chaves_estrangeiras(bd) -> list[tuple[str, str]]:
    """As (tabela, coluna) que o banco diz apontar para `rc_atos`."""
    linhas = bd.ler(
        """SELECT c.conrelid::regclass::text AS tabela, a.attname AS coluna
             FROM pg_constraint c
             JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
            WHERE c.contype = 'f' AND c.confrelid = to_regclass('rc_atos')
              AND array_length(c.conkey, 1) = 1
            ORDER BY 1, 2""")
    return [(r["tabela"], r["coluna"]) for r in linhas]


def _vinculos(bd, ato: dict) -> list[str]:
    """O que aponta para o ato: «tabela (n)». Só lê."""
    ato_id = int(ato["id"])
    achados = []
    for tabela, col_tabela, col_id in VINCULOS:
        if not (bd.tem_tabela(tabela) and bd.tem_coluna(tabela, col_tabela)
                and bd.tem_coluna(tabela, col_id)):
            continue
        n = int(bd.valor(
            f"SELECT COUNT(*) FROM {tabela} WHERE {col_tabela} = 'rc_atos' "
            f"AND {col_id} = %s", (ato_id,)) or 0)
        if n:
            achados.append(f"{tabela} ({n})")
    for tabela, coluna in _chaves_estrangeiras(bd):
        coluna_segura = '"' + coluna.replace('"', '""') + '"'
        n = int(bd.valor(f"SELECT COUNT(*) FROM {tabela} WHERE {coluna_segura} = %s",
                         (ato_id,)) or 0)
        if n:
            achados.append(f"{tabela} ({n})")
    # A certidão das atribuições que lista os atos do assento em `atos_ids`.
    if bd.tem_tabela("at_certidoes") and bd.tem_coluna("at_certidoes", "atos_ids"):
        for r in bd.ler("SELECT id, atos_ids FROM at_certidoes WHERE tabela = 'rc_assentos' "
                        "AND registro_id = %s AND atos_ids IS NOT NULL",
                        (int(ato["assento_id"]),)):
            try:
                ids = {int(x) for x in (json.loads(r["atos_ids"]) or [])}
            except (TypeError, ValueError):
                continue
            if ato_id in ids:
                achados.append(f"at_certidoes nº {r['id']}")
    return achados


def _certidoes(bd, ato: dict) -> tuple[list[str], list[str]]:
    """(recusas, avisos) das certidões do assento emitidas depois do ato."""
    if not bd.tem_tabela("rc_certidoes"):
        return [], []
    recusas: list[str] = []
    avisos: list[str] = []
    desde = _instante(ato.get("criado_em"))
    trecho = _corrido(ato.get("teor"))[:TRECHO_DA_CERTIDAO]
    for c in bd.ler("SELECT id, numero, ano, modalidade, teor, emitida_em, cancelada_em "
                    "FROM rc_certidoes WHERE assento_id = %s ORDER BY id",
                    (int(ato["assento_id"]),)):
        if desde and _instante(c.get("emitida_em")) < desde:
            continue
        nome = (f"a certidão nº {c.get('numero')}/{c.get('ano')}"
                f"{' (' + _texto(c.get('modalidade')).lower() + ')' if c.get('modalidade') else ''}"
                f", emitida em {_data_br(c.get('emitida_em'))}")
        cita = bool(trecho) and trecho in _corrido(c.get("teor"))
        if cita and not c.get("cancelada_em"):
            recusas.append(f"{nome}, traz o teor deste ato — cancele a certidão antes")
        elif cita:
            avisos.append(f"{nome} e cancelada, trazia o teor deste ato")
        else:
            avisos.append(f"{nome} depois deste ato, não traz o teor dele no texto "
                          "guardado; confira se ela não o cita")
    return recusas, avisos


def _sirc(bd, ato: dict) -> list[str]:
    """Os avisos do SIRC: o que já foi aceito lá depois que o ato foi gravado."""
    if not bd.tem_tabela("ge_envios"):
        return []
    aid = int(ato["assento_id"])
    desde = _instante(ato.get("criado_em"))
    avisos = []
    for e in bd.ler(
            """SELECT referencia, situacao, registrado_em FROM ge_envios
                WHERE central = 'SIRC' AND situacao IN (%s, %s)
                  AND (referencia LIKE %s OR referencia = %s OR referencia LIKE %s)
             ORDER BY registrado_em, id""",
            (*ACEITO_NO_SIRC, f"rc_atos:{aid}:%", f"rc_assentos:{aid}",
             f"rc_assentos:{aid}:%")):
        if desde and _instante(e.get("registrado_em")) <= desde:
            continue
        quando = _data_br(e.get("registrado_em"))
        if _texto(e.get("referencia")).startswith("rc_atos:"):
            avisos.append(f"este ato já foi ao SIRC na alteração de {quando}; "
                          "tirar aqui não tira lá")
        else:
            avisos.append(f"a inclusão do assento no SIRC foi registrada em {quando}, "
                          "depois deste ato; a inclusão que este sistema monta não "
                          "leva averbação, mas confira no SIRC se ele não foi lançado lá")
    return avisos


def _conferir(bd, ato: dict) -> dict:
    recusas: list[str] = []
    avisos: list[str] = []
    tipo = _texto(ato.get("tipo")).upper()
    if not e_do_script(ato):
        recusas.append("este ato não foi gravado pelo script da margem "
                       f"(gravado por «{_texto(ato.get('criado_por')) or '—'}», "
                       f"origem {_texto(ato.get('origem')) or '—'}); por aqui só sai "
                       "o ato do script")
    if tipo not in TIPOS_QUE_SE_TIRAM:
        recusas.append(f"o ato é {tipo or 'sem tipo'}; o REGISTRO não se tira")
    if _texto(ato.get("selo")):
        recusas.append("o ato tem selo; ato selado não se tira por aqui")
    for coluna in ("cancelado_em", "cancelada_em"):
        if ato.get(coluna):
            recusas.append("o ato está cancelado")
    assento = bd.um("SELECT id, situacao, especie FROM rc_assentos WHERE id = %s",
                    (int(ato["assento_id"]),))
    if not assento:
        recusas.append("o assento do ato não existe")
    elif _texto(assento.get("situacao")).upper() == "CANCELADO":
        recusas.append("o assento está cancelado")
    vinculos = _vinculos(bd, ato)
    if vinculos:
        recusas.append("há o que aponte para este ato: " + ", ".join(vinculos))
    r_cert, a_cert = _certidoes(bd, ato)
    recusas += r_cert
    avisos += a_cert
    avisos = _sirc(bd, ato) + avisos
    return {"assento": dict(assento) if assento else None,
            "recusas": recusas, "avisos": avisos}


def _resumo(ato: dict) -> dict:
    teor = _texto(ato.get("teor"))
    return {
        "id": int(ato["id"]), "assento_id": int(ato["assento_id"]),
        "tipo": _texto(ato.get("tipo")).upper(), "natureza": ato.get("natureza"),
        "data_ato": ato.get("data_ato"), "data_br": _data_br(ato.get("data_ato")),
        "teor_resumido": (teor[:TEOR_RESUMIDO] + "…") if len(teor) > TEOR_RESUMIDO else teor,
        "fundamento": ato.get("fundamento"), "origem": ato.get("origem"),
        "origem_chave": ato.get("origem_chave"), "criado_por": ato.get("criado_por"),
        "criado_em": ato.get("criado_em"), "selo": ato.get("selo"),
    }


def conferir(con: Any, ato_id: int) -> dict | None:
    """O ato, as recusas e os avisos, para a tela antes de confirmar. Só LÊ.

    None quando o ato não existe."""
    bd = banco(con)
    ato = bd.um("SELECT * FROM rc_atos WHERE id = %s", (int(ato_id),))
    if not ato:
        return None
    ato = dict(ato)
    return {"ato": _resumo(ato), **_conferir(bd, ato)}


# ------------------------------------------------------------ o que escreve

def _ultima_auditoria(bd, acao: str, assento_id: int) -> int | None:
    valor = bd.valor("SELECT MAX(id) FROM audit_logs WHERE action = %s "
                     "AND entity_type = 'rc_assentos' AND entity_id = %s",
                     (acao, int(assento_id)))
    return int(valor) if valor is not None else None


def tirar(con: Any, ato_id: int, *, motivo: Any, confirmacao: Any, quem: Any,
          agora: str, ip: str | None = None) -> dict:
    """Apaga o ato do script e grava a auditoria com a linha inteira. ESCREVE.

    Tudo na transação de quem chama: a auditoria que não grava desfaz o DELETE.
    Recusa com `AtoDoScriptError`, mensagem pronta."""
    recusa = _recusa_de_quem(quem) or _recusa_do_motivo(motivo)
    if recusa:
        raise AtoDoScriptError(recusa)
    quem = _pessoa(quem)
    if re.sub(r"\D", "", _texto(confirmacao)) != str(int(ato_id)):
        raise AtoDoScriptError(
            f"Para confirmar, digite o número do ato ({int(ato_id)}).")
    bd = banco(con)
    bd._escrita()
    ato = bd.um("SELECT * FROM rc_atos WHERE id = %s FOR UPDATE", (int(ato_id),))
    if not ato:
        raise AtoDoScriptError(f"O ato {int(ato_id)} não existe (já foi tirado?).")
    linha = dict(ato)
    conferido = _conferir(bd, linha)
    if conferido["recusas"]:
        raise AtoDoScriptError("Não tirei o ato: " + "; ".join(conferido["recusas"]) + ".")
    motivo_limpo = _texto(motivo)
    bd.escrever("DELETE FROM rc_atos WHERE id = %s", (int(ato_id),))
    assento_id = int(linha["assento_id"])
    IDR.registrar(
        con, ts=agora, user_id=quem.get("id"), username=quem.get("username"),
        action=ACAO_TIRADO, entity_type="rc_assentos", entity_id=assento_id,
        details={"ato_id": int(ato_id), "motivo": motivo_limpo,
                 "avisos": conferido["avisos"], "linha": linha},
        ip_address=ip)
    return {"ato_id": int(ato_id), "assento_id": assento_id,
            "auditoria_id": _ultima_auditoria(bd, ACAO_TIRADO, assento_id),
            "motivo": motivo_limpo, "avisos": conferido["avisos"],
            "ato": _resumo(linha)}


def _ler_detalhes(texto: Any) -> dict:
    try:
        valor = json.loads(texto or "{}")
    except (TypeError, ValueError):
        return {}
    return valor if isinstance(valor, dict) else {}


def _devolucoes(bd, assento_id: int) -> dict[int, dict]:
    """{auditoria da retirada: a auditoria da volta}."""
    saida = {}
    for r in bd.ler("SELECT id, ts, username_snapshot, details FROM audit_logs "
                    "WHERE action = %s AND entity_type = 'rc_assentos' AND entity_id = %s "
                    "ORDER BY id", (ACAO_DEVOLVIDO, int(assento_id))):
        d = _ler_detalhes(r["details"])
        try:
            saida[int(d.get("auditoria_do_tirado"))] = {
                "id": int(r["id"]), "ts": r["ts"], "quem": r["username_snapshot"],
                "motivo": d.get("motivo")}
        except (TypeError, ValueError):
            continue
    return saida


def tirados_do_assento(con: Any, assento_id: int) -> list[dict]:
    """Os atos do script tirados deste assento, e se já voltaram. Só LÊ."""
    bd = banco(con)
    if not bd.tem_tabela("audit_logs"):
        return []
    voltas = _devolucoes(bd, assento_id)
    saida = []
    for r in bd.ler("SELECT id, ts, username_snapshot, details FROM audit_logs "
                    "WHERE action = %s AND entity_type = 'rc_assentos' AND entity_id = %s "
                    "ORDER BY id DESC", (ACAO_TIRADO, int(assento_id))):
        d = _ler_detalhes(r["details"])
        linha = d.get("linha") if isinstance(d.get("linha"), dict) else {}
        if not linha.get("id"):
            continue
        saida.append({"auditoria_id": int(r["id"]), "ts": r["ts"],
                      "quem": r["username_snapshot"], "motivo": d.get("motivo"),
                      "avisos": d.get("avisos") or [], "ato": _resumo(linha),
                      "devolvido": voltas.get(int(r["id"]))})
    return saida


def contar_tirados(con: Any, assento_id: int) -> int:
    """Quantos atos do script já se tiraram deste assento. Só LÊ."""
    bd = banco(con)
    if not bd.tem_tabela("audit_logs"):
        return 0
    return int(bd.valor("SELECT COUNT(*) FROM audit_logs WHERE action = %s "
                        "AND entity_type = 'rc_assentos' AND entity_id = %s",
                        (ACAO_TIRADO, int(assento_id))) or 0)


def desfazer(con: Any, auditoria_id: int, *, motivo: Any, quem: Any, agora: str,
             ip: str | None = None) -> dict:
    """Devolve à ficha, com o mesmo id e as mesmas colunas, o ato que `tirar`
    apagou. ESCREVE. Recusa com `AtoDoScriptError`."""
    recusa = _recusa_de_quem(quem) or _recusa_do_motivo(motivo)
    if recusa:
        raise AtoDoScriptError(recusa)
    quem = _pessoa(quem)
    bd = banco(con)
    bd.travar(f"rc_ato_do_script:{int(auditoria_id)}")
    registro = bd.um("SELECT id, entity_id, details FROM audit_logs WHERE id = %s "
                     "AND action = %s AND entity_type = 'rc_assentos'",
                     (int(auditoria_id), ACAO_TIRADO))
    if not registro:
        raise AtoDoScriptError(f"A auditoria {int(auditoria_id)} não é de ato do "
                               "script tirado da ficha.")
    assento_id = int(registro["entity_id"])
    linha = _ler_detalhes(registro["details"]).get("linha")
    if not isinstance(linha, dict) or not linha.get("id"):
        raise AtoDoScriptError("A auditoria não guardou a linha do ato; não há o que devolver.")
    ato_id = int(linha["id"])
    if int(auditoria_id) in _devolucoes(bd, assento_id):
        raise AtoDoScriptError(f"O ato {ato_id} já foi devolvido à ficha.")
    if bd.um("SELECT 1 AS x FROM rc_atos WHERE id = %s", (ato_id,)):
        raise AtoDoScriptError(f"Já há um ato {ato_id} na ficha; não devolvi.")
    if int(linha.get("assento_id") or 0) != assento_id or not bd.um(
            "SELECT 1 AS x FROM rc_assentos WHERE id = %s", (assento_id,)):
        raise AtoDoScriptError(f"O assento {assento_id} do ato não está mais lá; não devolvi.")
    colunas_agora = {r["column_name"] for r in bd.ler(
        """SELECT column_name FROM information_schema.columns
            WHERE table_schema = current_schema() AND table_name = 'rc_atos'""")}
    faltam = sorted(set(linha) - colunas_agora)
    if faltam:
        raise AtoDoScriptError("A tabela dos atos não tem mais a(s) coluna(s) "
                               f"{', '.join(faltam)}; devolver perderia dado.")
    colunas = [c for c in linha if _IDENTIFICADOR.match(c)]
    if len(colunas) != len(linha):
        raise AtoDoScriptError("A linha guardada tem coluna de nome estranho; não devolvi.")
    bd.escrever(
        f"INSERT INTO rc_atos ({', '.join(colunas)}) "
        f"VALUES ({', '.join(['%s'] * len(colunas))})",
        tuple(linha[c] for c in colunas))
    motivo_limpo = _texto(motivo)
    IDR.registrar(
        con, ts=agora, user_id=quem.get("id"), username=quem.get("username"),
        action=ACAO_DEVOLVIDO, entity_type="rc_assentos", entity_id=assento_id,
        details={"auditoria_do_tirado": int(auditoria_id), "ato_id": ato_id,
                 "motivo": motivo_limpo},
        ip_address=ip)
    return {"ato_id": ato_id, "assento_id": assento_id, "motivo": motivo_limpo,
            "auditoria_id": _ultima_auditoria(bd, ACAO_DEVOLVIDO, assento_id)}
