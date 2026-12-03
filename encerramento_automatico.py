"""O encerramento do dia nos três protocolos (RCPJ, RTD e Protesto), sozinho.

    «encerramento do dia deve ser automático [...] (rtd, rcpj e protesto)» e
    «implementa a geração automática, com encerramento automático diário, e
     consolidação mensal para assinar com o botão» — o oficial, 01/12/2026

REVOGA A DECISÃO DE 23/10/2026 (encerramento só à mão, todo dia). O de outubro
saiu por regularização e novembro ficou sem termo nenhum: a rotina manual não
aconteceu. O botão «Encerrar o dia» continua na tela.

O QUE FAZ, A CADA RODADA
    1. encerra o dia de hoje, se já passou do fim do expediente (`FIM_DO_DIA`);
    2. encerra o que ficou para trás desde o mês configurado, com a RESSALVA de
       quando foi elaborado: o termo não finge que foi escrito no dia;
    3. junta o mês que terminou e o deixa esperando a assinatura.

O QUE NÃO FAZ
    Não assina (é o A3 do delegatário, na tela), não mexe em mês assinado e não
    encerra nada antes do mês configurado (`CHAVE_DESDE`) — o passado é decisão
    do oficial, tomada na tela do encerramento. Só grava com «pode agir».
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import encerramento_mensal as EM
import escrituracao as ESC
import livro_nucleo as LN

CODIGO = "LIVROS_ENCERRAMENTO_DO_DIA"
QUEM = "Encerramento automático"
#: Antes desta hora o dia ainda está correndo, e não se encerra.
FIM_DO_DIA = 20
CATALOGO = ({
    "codigo": CODIGO,
    "nome": "Livros de Protocolo — encerrar o dia e juntar o mês (RCPJ, RTD e Protesto)",
    "descricao": "Às 23:40 escreve o termo de encerramento do dia nos três Livros de "
                 "Protocolo, com ou sem movimento. Às 07:30 recupera o dia em que o servidor "
                 "estava desligado (o termo diz quando foi elaborado) e junta o mês que "
                 "terminou, para a assinatura do oficial. Não assina. Só grava com «pode agir».",
    "setor": "GESTAO", "funcao": "encerramento_automatico.encerrar_e_juntar",
    "robo_oficial": "RTDPJ",
    "agenda": {"dias": list(range(7)), "horarios": ["07:30", "23:40"]},
},)


def _br(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def ressalva(dia: str, hoje: str) -> str:
    """O que o termo de dia passado diz a mais. Vazia no próprio dia. Só monta."""
    if dia >= hoje:
        return ""
    return (f"Termo elaborado automaticamente pelo sistema em {_br(hoje)}; "
            f"data de referência: {_br(dia)}.")


def dias_a_encerrar(con: Any, serie: str, *, desde: str, hoje: str,
                    fecha_hoje: bool, e_dia_util) -> list[str]:
    """Dia útil ou com movimento, do mês configurado até hoje, sem termo. SÓ LÊ."""
    d, fim = date.fromisoformat(f"{desde}-01"), date.fromisoformat(hoje)
    if not fecha_hoje:
        fim -= timedelta(days=1)
    feitos = EM.dias_encerrados(con, serie, d.isoformat(), fim.isoformat())
    movimento = ESC.dias_com_movimento(con, serie, d.isoformat(), fim.isoformat())
    saida = []
    while d <= fim:
        iso = d.isoformat()
        if iso not in feitos and (iso in movimento or e_dia_util(d)):
            saida.append(iso)
        d += timedelta(days=1)
    return saida


def _meses(desde: str, hoje: str) -> list[str]:
    """Os meses já terminados, do configurado em diante."""
    ano, mes = EM.competencia(desde)
    saida = []
    while f"{ano:04d}-{mes:02d}" < hoje[:7]:
        saida.append(f"{ano:04d}-{mes:02d}")
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return saida


def encerrar_e_juntar(contexto: Any) -> dict:
    """O processo da central de automação. Sem «pode agir», só diz o que faria."""
    import identidade_do_robo as IDR
    from ri_schema import eh_dia_util
    from serventia import dados as dados_serventia

    db = contexto.db
    processo = contexto.processo or {}
    agir = bool(processo.get("pode_agir"))
    mandante = (str(processo.get("alterado_por") or processo.get("criado_por") or "").strip()
                or IDR.PELO_RESPONSAVEL)
    agora = contexto.agora.isoformat(timespec="seconds")
    hoje = agora[:10]
    feriados = contexto.feriados()

    def util(d: date) -> bool:
        return eh_dia_util(d, feriados)

    achados: list[dict] = []
    acoes: list[str] = []
    try:
        desde = EM.desde(db.get_setting)
        series = EM.series(db.get_setting)
    except EM.EncerramentoMensalError as erro:
        return {"situacao": "ERRO", "relato": str(erro), "erro": str(erro),
                "achados": [], "acoes": []}
    sv = dados_serventia(db.get_settings)

    encerrados = 0
    for serie in series:
        with db.connect() as con:
            dias = dias_a_encerrar(con, serie, desde=desde, hoje=hoje,
                                   fecha_hoje=contexto.agora.hour >= FIM_DO_DIA,
                                   e_dia_util=util)
        for dia in dias:
            if not agir:
                achados.append({"tipo": "DIA_SEM_TERMO", "serie": serie, "dia": dia})
                continue
            try:
                with db.transaction() as con:
                    r = ESC.encerrar_o_dia(
                        con, serie, dia, sv=sv, agora=agora,
                        dia_extenso=EM.dia_por_extenso(dia), usuario=QUEM,
                        ressalva=ressalva(dia, hoje))
            except LN.LivroError as erro:
                achados.append({"tipo": "NAO_ENCERROU", "serie": serie, "dia": dia,
                                "motivo": str(erro)})
                continue
            encerrados += 1
            db.log(None, "automação", "NUCLEO_DIA_ENCERRADO", "nu_encerramentos_diarios",
                   None, {"serie": serie, "dia": dia, "quantidade": r["quantidade"],
                          "automatico": True},
                   agente="automação — encerramento dos livros", a_mando_de=mandante)
            acoes.append(f"{serie} {dia}: encerrado ({r['quantidade']} lançamento(s))")

    juntados = 0
    for comp in _meses(desde, hoje):
        try:
            with db.connect() as con:
                ja = EM.mensal(con, comp)
            if ja and ja.get("assinado_em"):
                continue
            if not agir:
                if not ja:
                    achados.append({"tipo": "MES_SEM_JUNTAR", "mes": comp})
                continue
            with db.transaction() as con:
                r = EM.gerar_se_mudou(con, comp, series_do_mes=series, e_dia_util=util,
                                      hoje=hoje, sv=sv, agora=agora, usuario=QUEM)
        except EM.EncerramentoMensalError as erro:
            achados.append({"tipo": "MES_NAO_JUNTOU", "mes": comp, "motivo": str(erro)})
            continue
        if r:
            juntados += 1
            db.log(None, "automação", "NUCLEO_MES_JUNTADO", EM.ENTIDADE, r["id"],
                   {"mes": comp, "termos": r["quantidade"], "refeito": r["refeito"],
                    "automatico": True},
                   agente="automação — encerramento dos livros", a_mando_de=mandante)
            acoes.append(f"{EM.nome_do_mes(comp)}: {r['quantidade']} termo(s) juntados")

    relato = (f"{encerrados} termo(s) do dia lavrado(s) e {juntados} mês(es) juntado(s)."
              if agir else f"{len(achados)} pendência(s); «pode agir» desligado, nada foi gravado.")
    if agir and achados:
        relato += f" {len(achados)} não saíram."
    return {"situacao": "AVISO" if achados else "OK", "relato": relato,
            "achados": achados, "acoes": acoes}
