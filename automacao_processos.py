"""O catálogo da automação — as verificações que o despachante roda, e os processos de fábrica.

O CONTRATO, DE UMA LINHA
    def verificar(contexto) -> {"situacao": "OK"|"AVISO"|"ERRO", "relato": str,
                                "achados": [...], "acoes": [...]}

    `relato` é para gente (é o que vai no e-mail e na tarefa), e por isso fala
    em NÚMEROS e não em nomes: o nome da parte fica nos achados, no banco. As
    `acoes` dizem o que a verificação FEZ — vazias quando ela só olhou.

AS TRÊS REGRAS
    1. **«Não mediu» não é «zero».** A que não conseguiu medir devolve ERRO com
       o motivo. Lista vazia porque a tabela não existe não é casa em ordem.
    2. **Credencial que falta é AVISO, e não queda.** «A credencial da CRA não
       está cadastrada» é trabalho para alguém; não é defeito do programa.
    3. **Quem age só age com `pode_agir`.** Desligado, a verificação lê e
       propõe; ligado, ela pode gravar o que é da casa (baixar a pendência,
       conferir a fila) — e diz em `acoes` o que fez. NADA AQUI LAVRA, SELA,
       COBRA OU MANDA À CENTRAL O QUE A CASA NÃO MANDARIA SOZINHA.

DE ONDE VEM CADA MEDIDA, E O QUE CADA UMA NÃO FAZ
    - CRA: **não chama `RemessaPendente`** — a operação está entre as que podem
      marcar o arquivo como baixado do lado de lá (`cra21_api.
      OPERACOES_QUE_ESCREVEM`). Confere a ligação pela única operação sem
      parâmetro (`diagnostico`), lê no log das Centrais se alguém consultou
      hoje e compara a cópia de cada remessa baixada com as recebidas
      (`protesto_cra_recebidas`).
    - SIRC e CRC: as Centrais não têm consulta de «o que está pendente». A
      medida é a que o sistema JÁ calcula (`sirc_remessa`, `crc_carga`).
    - Backup e minutas do CNIB: rodam fora do pacote, pelo Agendador. Aqui se
      lê o arquivo de estado (ou o log) cujo caminho o oficial configurou.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import automacao_schema as SCH
from bd_nativo import banco


# ------------------------------------------------------------------ o contexto


@dataclass
class Contexto:
    """O que a verificação recebe. Ela não precisa saber de onde foi chamada."""
    db: Any
    agora: datetime
    pasta_dados: Path
    raiz: Path
    processo: dict
    execucao_id: int = 0
    _feriados: set | None = field(default=None, repr=False)

    @property
    def hoje(self) -> date:
        return self.agora.date()

    @property
    def parametros(self) -> dict:
        return dict(self.processo.get("parametros") or {})

    @property
    def pode_agir(self) -> bool:
        return bool(self.processo.get("pode_agir"))

    @property
    def estado(self) -> dict:
        return dict(self.processo.get("estado") or {})

    def config(self, chave: str) -> str:
        with self.db.connect() as con:
            return SCH.ler_config(con, chave)

    def setting(self, chave: str, padrao: str = "") -> str:
        with self.db.connect() as con:
            linha = banco(con).um("SELECT value FROM settings WHERE key=%s", (chave,))
        return str(linha["value"]) if linha and linha["value"] is not None else padrao

    def feriados(self) -> set:
        if self._feriados is None:
            from ri_schema import ler_feriados_locais
            self._feriados = ler_feriados_locais(self.setting("ri_feriados_locais", ""))
        return self._feriados

    def credencial(self) -> dict:
        """O segredo do cofre que este processo usa. Só no despachante."""
        import automacao_cofre as COFRE
        nome = self.processo.get("usa_credencial")
        if not nome:
            raise COFRE.CofreError("Este processo não tem credencial do cofre configurada.")
        return COFRE.ler(nome, caminho=COFRE.caminho_do_cofre(self.pasta_dados), quem="despachante",
                         processo=str(self.processo.get("codigo") or ""))


def resultado(situacao: str, relato: str, achados: Any = (), acoes: Any = (), **extra) -> dict:
    return {"situacao": situacao, "relato": relato, "achados": list(achados),
            "acoes": list(acoes), **extra}


def _sem_credencial(central: str, onde: str) -> dict:
    return resultado(SCH.AVISO, f"A credencial da {central} não está cadastrada — a "
                     f"verificação não tem como falar com a Central. Cadastre-a em {onde}.",
                     erro="credencial não cadastrada")


def _nao_mediu(o_que: str, erro: BaseException | str) -> dict:
    motivo = erro if isinstance(erro, str) else f"{type(erro).__name__}: {erro}"
    return resultado(SCH.ERRO, f"Não deu para medir {o_que}: {motivo}"[:600],
                     erro=str(motivo)[:500])


# ------------------------------------------------------------------ Protesto


#: As obrigações do roteiro que `verificar_cra` cobra, com a régua do roteiro
#: (`protesto_roteiro._cobrar_retorno`, que é `_atos_sem_arquivo_da_cra` mais
#: os arquivos não aceitos, e `_cobrar_remessa`). A `remessa_do_dia` fica de
#: fora: a baixa da remessa se mede aqui, pelo log das Centrais.
OBRIGACOES_DA_CRA_COBRADAS = ("atos_sem_retorno", "apontamentos_sem_andamento",
                              "retornos_nao_aceitos", "titulos_sem_apontamento",
                              "confirmacoes_nao_aceitas")


def _prazos_da_cra(ctx: Contexto) -> tuple[list[dict], str | None]:
    """As obrigações da casa com a CRA que passaram da hora — o ato lavrado
    sem arquivo aceito depois das 11h30 do dia útil seguinte, a confirmação
    (`SDTBFOCRT`) não aceita depois das 14h10, o título recebido e não
    apontado. SÓ LÊ o banco: não fala com a Central.

    A CONTA É A DO ROTEIRO, e não uma cópia: até 20/11/2026 esta verificação
    só olhava a baixa da remessa, e os retornos fora do prazo de out–nov
    (auditoria PR003, P6 e P14) passaram sem alarme nenhum — só a tela do
    roteiro os mostrava, e só para quem a abria.

    Devolve (as obrigações com atraso, o motivo de não ter medido — ou None).
    """
    import protesto_roteiro as PRT
    try:
        with ctx.db.connect() as con:
            c = PRT._contexto(con, ctx.agora.isoformat(timespec="seconds"))
            todas = [o for o in PRT._cobrar_retorno(con, c) + PRT._cobrar_remessa(con, c)
                     if o["chave"] in OBRIGACOES_DA_CRA_COBRADAS]
    except Exception as erro:                       # noqa: BLE001 — vira «não mediu»
        return [], f"{type(erro).__name__}: {erro}"
    sem = [o for o in todas if o["situacao"] == PRT.SEM_MEDIDA]
    atrasadas = [o for o in todas if o["situacao"] == PRT.ATRASADO]
    motivo = ("; ".join(f"{o['rotulo']}: {o['motivo']}" for o in sem) or None)
    return atrasadas, motivo


def _frase_dos_prazos(atrasadas: list[dict]) -> str:
    """Em números: quantos de cada obrigação passaram da hora."""
    return "; ".join(f"{o['atrasados']} em «{o['rotulo']}»" for o in atrasadas)


def _achados_dos_prazos(atrasadas: list[dict]) -> list[dict]:
    return [{"obrigacao": o["chave"], "atrasados": o["atrasados"], "faltam": o["faltam"],
             "regra": o["regra"],
             "lista": [i["texto"] for i in o["lista"] if i.get("atrasado")]}
            for o in atrasadas]


def _remessas_baixadas(ctx: Contexto) -> tuple[dict | None, str | None]:
    """Cada remessa baixada foi recebida? SÓ LÊ a pasta das cópias e o banco.

    Devolve (a medida de `protesto_cra_recebidas`, o motivo de não ter medido).
    """
    import modo_reserva as MRES
    import protesto_cra_recebidas as CREC
    try:
        raiz = (MRES.raiz_dos_arquivos() if MRES.ativo() else None)
        if raiz is None:        # a regra de `app.archive_root`
            configurada = ctx.setting("archive_root", "").strip()
            raiz = Path(configurada).expanduser() if configurada else ctx.pasta_dados / "arquivos"
        with ctx.db.connect() as con:
            return CREC.medir(con, raiz, agora=ctx.agora,
                              dias=int(ctx.parametros.get("dias_das_copias") or CREC.DIAS)), None
    except Exception as erro:                       # noqa: BLE001 — vira «não mediu»
        return None, (str(erro) if isinstance(erro, CREC.MedidaError)
                      else f"{type(erro).__name__}: {erro}")


#: O TESTE DE LIGAÇÃO DA CRA TEM TETO PRÓPRIO (G018, 03/12/2026). A rodada
#: tem 120 s, e o teste baixa a lista de apresentantes (uns 3 MB) com o prazo
#: de socket de 180 s e mais duas tentativas — sem teto nenhum para a chamada
#: inteira. Em 03/11, 24/11 e 01/12 (terças) a rodada foi morta aos 120 s sem
#: dizer nada, e o que ela existe para dizer — a remessa não tinha sido baixada
#: nem às 11:30 nem às 14:10 — ficou calado. O banco leva décimos de segundo.
PRAZO_DO_TESTE_DA_CRA_S = 45


def _prazo_do_teste_da_cra(ctx: Contexto) -> int:
    """Metade da rodada, no máximo `PRAZO_DO_TESTE_DA_CRA_S`: sobra tempo para o
    resto da rodada dizer o que mediu mesmo quando a CRA não responde. Desde a
    T052 é o prazo do SILÊNCIO (o do socket); o do relógio é
    `_teto_do_teste_da_cra`."""
    try:
        rodada = int(ctx.processo.get("timeout_s") or 120)
    except (TypeError, ValueError):
        rodada = 120
    return max(1, min(PRAZO_DO_TESTE_DA_CRA_S, rodada // 2))


#: LENTA NÃO É FORA DO AR (T052, 08/12/2026). Na 3.7.24 o teto do relógio era
#: igual ao prazo do socket, e a CRA que mandava a lista devagar dava o mesmo
#: ERRO da CRA calada: 07/12 às 11:30 e às 14:10 e 08/12 às 11:30, enquanto às
#: 12:48 de 07/12 a mesma lista chegou em 16,7 s e as chamadas pequenas da CRA
#: respondiam em menos de 3 s. Desde 14/10, 7 das 11 rodadas de terça foram
#: lentas (quarta e quinta, nenhuma); a lista não cresceu (≈3,1 MB). Agora o
#: socket é o prazo do SILÊNCIO (`_prazo_do_teste_da_cra`, sem retentativa) e o
#: relógio ganha esta folga: calada por esse prazo, a CRA não respondeu (ERRO);
#: falando até o fim do relógio sem terminar a lista, ela está lenta.
FOLGA_DA_CRA_LENTA_S = 15

#: CALADA DEPOIS DE ACEITAR É LENTA (T053, 08/12/2026). Com o T052 já na
#: produção, a rodada antecipada das 13:25 deu ERRO com «The read operation
#: timed out»: a CRA abriu a ligação, passou o TLS, recebeu o pedido e ficou
#: 45 s sem mandar a lista — enquanto as chamadas pequenas das 13:00
#: (RemessaPendente, Desistencia, Cancelamento, Autorizacao) tinham voltado
#: 200 em 0,3 s. A CRA não tem chamada pequena que não mexa em nada (as outras
#: marcam o arquivo como baixado), e por isso quem diz se ela está no ar é a
#: fase em que a ligação parou: antes de o pedido chegar (DNS, recusa, prazo
#: da conexão, aperto de mão do TLS, escrita) é ERRO; esperando a resposta,
#: ela está lenta. O texto é o do `ssl` do Python, o mesmo em toda versão.
LEITURA_DA_CRA_PAROU = "the read operation timed out"


def _cra_calou_depois_de_aceitar(diag: dict) -> bool:
    return (not diag.get("ok") and not diag.get("estourou")
            and LEITURA_DA_CRA_PAROU in str(diag.get("motivo") or "").lower())


#: LENTA TODO DIA PODE SER TRAVADA (T054, 08/12/2026). Com o T053, a CRA que
#: aceita o pedido e não entrega a lista é «lenta», e a rodada fica com o
#: veredito do banco. Se a CRA travar de vez, a rotina diria «lenta» para
#: sempre e nunca mais daria ERRO. Volta a ser ERRO quando as duas coisas
#: valem juntas: esta rodada e as anteriores, sem interrupção, foram lentas
#: (`RODADAS_LENTAS_PARA_ERRO` ao todo; a agenda roda às 11:30 e às 14:10,
#: então três é pelo menos um dia e meio), e nenhuma chamada da CRA deu certo
#: DESDE A PRIMEIRA DESSAS RODADAS — qualquer operação, no banco ou no arquivo
#: de `CLOG.fora_do_banco`. Uma chamada que deu certo nesse meio-tempo mostra a
#: CRA de pé, e a lentidão continua só lentidão. A conta vem de `au_execucoes`,
#: e não do `estado` do processo, porque a rodada que morre no prazo ou sai
#: cedo não grava estado e deixaria o contador velho de pé.
#:
#: A JANELA NÃO É «HOJE» NEM 24 H (verificação do #755, R1). De 28/11 a 08/12,
#: as chamadas da CRA que deram certo caíram entre 12:36 e 19:15. Às 11:30,
#: «nada deu certo hoje» vale quase sempre. Com «hoje», a sequência
#: lenta 11:30 → lenta 14:10 (com 200 às 13:00) → lenta 11:30 do dia seguinte
#: dava ERRO com a CRA respondendo na véspera. Com 24 h, o mesmo erro
#: aparecia na segunda depois da sexta. A janela começa na mais velha das
#: `RODADAS_LENTAS_PARA_ERRO` rodadas contadas, e não no começo da sequência
#: inteira: um 200 de dias atrás não segura a CRA travada para sempre.
RODADAS_LENTAS_PARA_ERRO = 3
#: Até onde a conta das rodadas lentas olha para trás (≈ 2 semanas de agenda).
RODADAS_LENTAS_OLHADAS = 20


def _rodadas_lentas_antes(ctx: Contexto) -> list[str]:
    """Quando começou cada rodada deste processo que, logo antes desta e sem
    interrupção, achou a ligação lenta; a mais nova primeiro. SÓ LÊ
    `au_execucoes`; sem o id do processo, nenhuma."""
    processo_id = ctx.processo.get("id")
    if not processo_id:
        return []
    with ctx.db.connect() as con:
        linhas = banco(con).ler(
            """SELECT iniciada_em, achados FROM au_execucoes
                WHERE processo_id=%s AND id < %s AND situacao <> %s
                ORDER BY id DESC LIMIT %s""",
            (processo_id, int(ctx.execucao_id) or 2 ** 62, SCH.RODANDO,
             RODADAS_LENTAS_OLHADAS))
    inicios = []
    for linha in linhas:
        try:
            achados = json.loads(linha["achados"] or "[]")
        except (TypeError, ValueError):
            break
        if not (isinstance(achados, list) and any(
                isinstance(a, dict) and a.get("ligacao") == "lenta" for a in achados)):
            break
        inicios.append(str(linha["iniciada_em"] or ""))
    return inicios


def _deu_certo(status: Any, nivel: Any) -> bool:
    try:
        return 200 <= int(status) < 300 and nivel != "ERRO"
    except (TypeError, ValueError):
        return False


def _chamadas_da_cra_que_deram_certo(ctx: Contexto, desde: str) -> int:
    """As chamadas da CRA desde `desde` que voltaram 2xx sem nível ERRO, de
    qualquer operação, no `centrais_log` e no arquivo das que o banco recusou.
    SÓ LÊ."""
    import centrais_cred as CRED
    import centrais_log as CLOG
    with ctx.db.connect() as con:
        linha = banco(con).um(
            """SELECT COUNT(*) AS n FROM centrais_log
                WHERE central=%s AND quando >= %s AND nivel <> 'ERRO'
                  AND status_http BETWEEN 200 AND 299""", (CRED.CRA, desde))
    fora = [x for x in CLOG.fora_do_banco(ctx.db, central=CRED.CRA, operacoes=None,
                                         desde=desde)
            if _deu_certo(x.get("status_http"), x.get("nivel"))]
    return int(linha["n"] or 0) + len(fora)


def _teto_do_teste_da_cra(ctx: Contexto, silencio: int) -> int:
    """O relógio da chamada inteira: o prazo do silêncio mais a folga, sem
    passar de 3/4 da rodada (120 s → 60 s), para o resto da rodada ainda
    dizer o que mediu."""
    try:
        rodada = int(ctx.processo.get("timeout_s") or 120)
    except (TypeError, ValueError):
        rodada = 120
    return max(silencio, min(silencio + FOLGA_DA_CRA_LENTA_S, rodada * 3 // 4))


def _com_teto(medir, segundos: float, estourou: str) -> dict:
    """`medir()` com teto de relógio. O prazo do socket vale para cada leitura,
    e uma resposta grande que chega aos pedaços passa dele sem estourar; aqui o
    teto é da chamada inteira. A linha que estourou fica para trás (daemon) e
    morre com o processo da rodada, que termina logo depois."""
    import threading
    caixa: dict = {}

    def correr():
        try:
            caixa["r"] = medir()
        except Exception as erro:                   # noqa: BLE001 — vira «não respondeu»
            caixa["r"] = {"ok": False, "motivo": f"{type(erro).__name__}: {erro}"}

    linha = threading.Thread(target=correr, name="teste-de-ligacao", daemon=True)
    linha.start()
    linha.join(segundos)
    if linha.is_alive() or "r" not in caixa:
        return {"ok": False, "estourou": True, "motivo": estourou}
    return caixa["r"]


def verificar_cra(ctx: Contexto) -> dict:
    """A casa está em dia com a CRA? Toda remessa baixada foi recebida, alguém
    consultou hoje, a ligação responde, e nenhum prazo da casa passou: o
    retorno e o andamento (11h30 do dia útil seguinte ao ato) e a confirmação
    (14h10).

    BAIXADA NÃO É RECEBIDA. Até 01/12/2026 a chamada à CRA bastava para o OK,
    e as remessas de 05/11 (recebida cinco dias depois) e de 30/11 (três horas
    e meia) ficaram verdes sem ter entrado (PR012). A cobrança vale também no
    dia sem expediente: o título baixado e não protocolizado continua na rua.

    NÃO BAIXA NADA: `RemessaPendente` pode marcar o arquivo como baixado do
    lado de lá, e baixar sem receber no sistema faria a remessa sumir das duas
    pontas. A medida da baixa é o log das Centrais (`centrais_log`), onde toda
    chamada da CRA feita pelo sistema fica anotada; a dos prazos é o banco, com
    a conta do roteiro (`_prazos_da_cra`) — e não precisa da Central nem da
    credencial.

    EM DIA SEM EXPEDIENTE NÃO HÁ REMESSA A BAIXAR. A agenda só conhece o dia da
    semana, e o aviso de 02/11/2026 (Finados) cobrou do balcão a remessa de um
    feriado nacional. Feriado nacional, estadual ou municipal (a lista de
    `ri_feriados_locais`) não fala com a Central; só o prazo que já passou
    (o retorno de ontem, por exemplo) continua cobrado.
    """
    from ri_schema import eh_dia_util
    atrasadas, nao_mediu = _prazos_da_cra(ctx)
    prazos = _achados_dos_prazos(atrasadas)
    atraso = (f" Passaram da hora: {_frase_dos_prazos(atrasadas)}. Veja Protesto → "
              "O dia da CRA." if atrasadas else "")
    import protesto_cra_recebidas as CREC
    medida, copias_sem_medida = _remessas_baixadas(ctx)
    if copias_sem_medida:
        r = _nao_mediu("se as remessas baixadas da CRA foram recebidas", copias_sem_medida)
        r["relato"] = (r["relato"] + atraso)[:600]
        r["achados"] = prazos
        return r
    falta_receber = CREC.frase(medida)
    if falta_receber:
        prazos = [{"remessas_nao_recebidas": medida["nao_recebidas"],
                   "baixadas_sem_copia": medida["sem_copia"]}, *prazos]
        atraso = f" {falta_receber}.{atraso}"
    if not eh_dia_util(ctx.hoje, ctx.feriados()):
        if falta_receber:
            return resultado(SCH.AVISO, f"Hoje ({ctx.hoje:%d/%m/%Y}) não é dia útil, mas há "
                             f"remessa da CRA por receber.{atraso}",
                             [{"dia_util": False}, *prazos])
        if atrasadas:
            return resultado(SCH.AVISO, f"Hoje ({ctx.hoje:%d/%m/%Y}) não é dia útil e não "
                             f"há remessa a cobrar, mas há prazo da CRA vencido.{atraso}",
                             [{"dia_util": False}, *prazos])
        return resultado(SCH.OK, f"Hoje ({ctx.hoje:%d/%m/%Y}) não é dia útil: não há "
                         "remessa da CRA a cobrar.", [{"dia_util": False}])
    if nao_mediu:
        r = _nao_mediu("os prazos da casa com a CRA (retorno, andamento e confirmação)",
                       nao_mediu)
        r["relato"] = (r["relato"] + atraso)[:600]
        r["achados"] = prazos
        return r
    import centrais_cred as CRED
    if not CRED.tem(CRED.CRA, CRED.PRODUCAO, ctx.pasta_dados):
        r = _sem_credencial("CRA", "Administrativo → Configurações → Centrais")
        r["relato"] += atraso
        r["achados"] = prazos
        return r
    achados, acoes = list(prazos), []
    # O BANCO ANTES DA CENTRAL (G018): a baixa e os prazos se medem em décimos
    # de segundo; a ligação com a CRA pode demorar. Medidos antes, eles entram
    # no relato mesmo quando a CRA não responde.
    with ctx.db.connect() as con:
        bd = banco(con)
        if not bd.tem_tabela("centrais_log"):
            return _nao_mediu("se a remessa foi baixada", "a tabela centrais_log não existe")
        linha = bd.um(
            """SELECT COUNT(*) AS n, MAX(quando) AS ultima FROM centrais_log
                WHERE central=%s AND operacao IN ('Remessa','RemessaPendente')
                  AND nivel <> 'ERRO' AND quando >= %s""",
            (CRED.CRA, ctx.hoje.isoformat()))
    baixadas = int(linha["n"] or 0)
    ultima = linha["ultima"]
    # A CHAMADA QUE O BANCO NÃO ACEITOU NO LOG (T051, 07/12/2026): com o banco
    # ocupado, a linha de `centrais_log` desiste em 800 ms e vai para o
    # arquivo ao lado do banco. Sem contá-la, a rodada das 12:42 de 07/12 disse
    # «ninguém baixou» sobre a remessa baixada às 12:39.
    import centrais_log as CLOG
    fora = [x for x in CLOG.fora_do_banco(ctx.db, central=CRED.CRA,
                                         operacoes=("Remessa", "RemessaPendente"),
                                         desde=ctx.hoje.isoformat())
            if x.get("nivel") != "ERRO"]
    if fora:
        baixadas += len(fora)
        ultima = max([str(ultima or "")] + [str(x.get("quando") or "") for x in fora])
    if baixadas:
        feito = (f"A CRA foi consultada hoje ({baixadas} chamada(s), a última às "
                 f"{str(ultima)[11:16]}).")
        if fora:
            feito += (f" {len(fora)} dessas chamada(s) não entrou no log das Centrais "
                      "no banco, que estava ocupado por outra gravação: ficou em "
                      f"{CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO}, na pasta do banco.")
    else:
        feito = f"Ninguém baixou a remessa da CRA hoje até as {ctx.agora:%H:%M}."
    lenta = ""
    if ctx.parametros.get("testar_conexao", True):
        import cra21_api as CRA
        silencio = _prazo_do_teste_da_cra(ctx)
        teto = _teto_do_teste_da_cra(ctx, silencio)
        # SEM RETENTATIVA: com uma segunda tentativa, a CRA calada na primeira
        # chegaria ao fim do relógio e passaria por lenta.
        diag = _com_teto(
            lambda: CRA.diagnostico(CRED.PRODUCAO, pasta=ctx.pasta_dados, prazo=silencio,
                                    tentativas=0),
            teto, f"a lista de apresentantes não chegou inteira em {teto} s")
        if diag.get("estourou"):
            # Não ficou `silencio` segundos calada (o socket teria estourado
            # antes, e isso volta como «não respondeu»): está mandando, devagar.
            # A ligação está de pé; o veredito é o do banco.
            nesta = f"{str(diag.get('motivo')).rstrip('. ')}, sem ficar {silencio} s calada"
            lenta = f" A CRA respondeu devagar: {nesta}."
            achados.append({"ligacao": "lenta", "motivo": diag.get("motivo"),
                            "silencio_s": silencio, "teto_s": teto})
        elif _cra_calou_depois_de_aceitar(diag):
            # O pedido chegou e a CRA não começou (ou parou) de mandar: está no
            # ar, devagar. O «confira a internet» do transporte não cabe aqui.
            nesta = (f"aceitou o pedido da lista de apresentantes e ficou {silencio} s "
                     "sem mandar nada")
            lenta = f" A CRA respondeu devagar: {nesta}."
            achados.append({"ligacao": "lenta", "motivo": diag.get("motivo"),
                            "silencio_s": silencio, "teto_s": teto,
                            "parou_na_leitura": True})
        elif not diag.get("ok"):
            achados.append({"baixadas_hoje": baixadas, "ultima": ultima,
                            **({"fora_do_banco": len(fora)} if fora else {})})
            motivo = str(diag.get("motivo") or "").rstrip(". ")
            return resultado(SCH.ERRO, (f"A CRA não respondeu como devia: {motivo}. "
                                        + feito + atraso)[:600],
                             achados, erro=str(diag.get("motivo"))[:500])
        else:
            achados.append({"ligacao": "ok", "motivo": diag.get("motivo")})
        if lenta:
            antes = _rodadas_lentas_antes(ctx)
            seguidas = 1 + len(antes)
            # A janela começa na mais velha das N rodadas contadas (esta é a mais nova).
            desde = (antes[RODADAS_LENTAS_PARA_ERRO - 2]
                     if seguidas >= RODADAS_LENTAS_PARA_ERRO >= 2 else "")
            if desde and not _chamadas_da_cra_que_deram_certo(ctx, desde):
                # TRAVADA (T054): lenta de novo e de novo, e nada da CRA deu
                # certo nesse tempo. O achado continua `ligacao: lenta`, para a
                # conta seguir na próxima rodada enquanto ela não se mexer.
                mais = " ou mais" if seguidas > RODADAS_LENTAS_OLHADAS else ""
                quando = (f"{desde[8:10]}/{desde[5:7]} às {desde[11:16]}"
                          if len(desde) >= 16 else desde)
                achados[-1].update(travada=True, rodadas_lentas_seguidas=seguidas,
                                   chamadas_certas_desde=desde)
                achados.append({"baixadas_hoje": baixadas, "ultima": ultima,
                                **({"fora_do_banco": len(fora)} if fora else {})})
                return resultado(
                    SCH.ERRO,
                    (f"A CRA aceita o pedido e não responde há {seguidas}{mais} rodadas "
                     f"seguidas, e nenhuma chamada à CRA deu certo desde a rodada de "
                     f"{quando} (nesta rodada, {nesta}). " + feito + atraso)[:600],
                    achados,
                    erro=(f"CRA travada: lenta em {seguidas}{mais} rodadas seguidas e "
                          f"nenhuma chamada 2xx desde {desde}")[:500])
    achados.append({"baixadas_hoje": baixadas, "ultima": ultima,
                    **({"fora_do_banco": len(fora)} if fora else {}),
                    "copias_conferidas": medida["lidas"], "dias_das_copias": medida["dias"]})
    if not baixadas:
        return resultado(
            SCH.AVISO,
            feito + " Pelo roteiro das Centrais, o retorno e o andamento vão até as 11:30 e a "
            "confirmação até as 14:10. Baixe em Protesto → O dia da CRA." + atraso + lenta,
            achados, acoes)
    if falta_receber or atrasadas:
        return resultado(SCH.AVISO, feito + atraso + lenta, achados, acoes)
    return resultado(
        SCH.OK, feito + f" Toda remessa baixada nos últimos {medida['dias']} dias está recebida "
        f"({medida['lidas']} cópia(s) conferida(s)). Nenhum prazo da casa com a CRA passou da "
        "hora." + lenta, achados, acoes)


def verificar_roteiro_do_protesto(ctx: Contexto) -> dict:
    """O roteiro do protesto do dia, cobrado pelo sistema e não só pela tela.

    PR012 (PR2), 02/12/2026: `protesto_roteiro.cobrar_o_dia` já sabe o que
    está PENDENTE e o que passou da hora, mas só para quem abre a tela; as
    quatro rotinas do protesto (ROT-PRO-01 a 04) não tinham uma marcação desde
    26/11. Aqui a mesma conta roda nos horários da agenda e vira aviso.

    SÓ LÊ O BANCO: não fala com nenhuma Central. O que `PROTESTO_CRA` já cobra
    (`OBRIGACOES_DA_CRA_COBRADAS`) fica de fora, para o mesmo atraso não tocar
    duas vezes. ATRASADO vira AVISO; PENDENTE só se conta. Sem medida em tudo
    é ERRO: não medir não é estar em dia.
    """
    import protesto_roteiro as PRT
    try:
        with ctx.db.connect() as con:
            condutas = PRT.cobrar_o_dia(con, agora=ctx.agora.isoformat(timespec="seconds"))
    except Exception as erro:                       # noqa: BLE001 — vira «não mediu»
        return _nao_mediu("o roteiro do protesto", erro)
    fora = set(OBRIGACOES_DA_CRA_COBRADAS) | {PRT.OBRIGACAO_DO_PROPRIO_ENCERRAMENTO}
    todas = [(c, o) for c in condutas for o in c["obrigacoes"] if o["chave"] not in fora]
    if not todas or all(o["situacao"] == PRT.SEM_MEDIDA for _, o in todas):
        motivos = "; ".join(f"{o['rotulo']}: {o.get('motivo') or 'sem medida'}"
                            for _, o in todas) or "nenhuma obrigação para medir"
        return _nao_mediu("o roteiro do protesto", motivos)
    atrasadas = [(c, o) for c, o in todas if o["situacao"] == PRT.ATRASADO]
    pendentes = [(c, o) for c, o in todas if o["situacao"] == PRT.PENDENTE]
    sem_medida = [o for _, o in todas if o["situacao"] == PRT.SEM_MEDIDA]
    achados = [{"conduta": c["n"], "obrigacao": o["chave"], "situacao": o["situacao"],
                "atrasados": o["atrasados"], "faltam": o["faltam"], "regra": o.get("regra"),
                "lista": [i["texto"] for i in o.get("lista") or [] if i.get("atrasado")]}
               for c, o in atrasadas]
    achados += [{"conduta": c["n"], "obrigacao": o["chave"], "situacao": o["situacao"],
                 "faltam": o["faltam"]} for c, o in pendentes]
    if sem_medida:
        achados.append({"sem_medida": [o["chave"] for o in sem_medida]})
    medidas = len(todas) - len(sem_medida)
    nota_sem = (f" {len(sem_medida)} obrigação(ões) sem como medir nesta instalação."
                if sem_medida else "")
    if atrasadas:
        frase = "; ".join(f"{o['atrasados'] or o['faltam']} em «{o['rotulo']}»"
                          for _, o in atrasadas)
        return resultado(SCH.AVISO, (f"Passaram da hora no roteiro do protesto: {frase}. "
                                     f"Veja Protesto → Roteiro do dia.{nota_sem}")[:600], achados)
    if pendentes:
        frase = "; ".join(f"{o['faltam']} em «{o['rotulo']}»" for _, o in pendentes)
        return resultado(SCH.OK, (f"Nada passou da hora. Ainda no prazo: {frase}."
                                  f"{nota_sem}")[:600], achados)
    return resultado(SCH.OK, f"Roteiro do protesto em dia: {medidas} obrigação(ões) "
                     f"conferida(s), nenhuma pendente.{nota_sem}", achados)


def verificar_cenprot(ctx: Contexto) -> dict:
    """Pedidos de protesto que chegaram pela CENPROT hoje e ainda não estão na casa."""
    import cenprot_api as API
    import cenprot_pendencias as CP
    import centrais_cred as CRED
    import cn_schema as CN
    if not CRED.tem(CRED.CENPROT, CRED.PRODUCAO, ctx.pasta_dados):
        return _sem_credencial("CENPROT", "Administrativo → Configurações → Centrais")
    acoes = []
    try:
        if ctx.pode_agir:
            r = CP.baixar(ctx.db, CN.PEDIDO_PROTESTO, ambiente=CRED.PRODUCAO,
                          quem="AUTOMACAO", pasta=ctx.pasta_dados, data=ctx.hoje.isoformat())
            acoes.append({"acao": "baixou os pedidos de protesto de hoje", **{
                k: r.get(k) for k in ("vieram", "entraram", "repetidas", "sem_titulo")}})
            novos = 0
            vieram = int(r.get("vieram") or 0)
        else:
            # A MESMA LEITURA DA BAIXA (`_lista_da_resposta` e `_procurar`), e não
            # uma parecida: duas leituras da mesma resposta divergiriam.
            itens = CP._lista_da_resposta(API.pedidos_de_protesto(
                CRED.PRODUCAO, data=ctx.hoje.isoformat(), pasta=ctx.pasta_dados))
            campo = CP.CODIGO_DA_ESPECIE[CN.PEDIDO_PROTESTO]
            codigos = {str(CP._procurar(i, campo) or "").strip() for i in itens} - {""}
            with ctx.db.connect() as con:
                ja = {str(x["codigo"]) for x in banco(con).ler(
                    "SELECT codigo FROM cn_pendencias WHERE especie=%s AND ambiente=%s",
                    (CN.PEDIDO_PROTESTO, CRED.PRODUCAO))}
            novos = len(codigos - ja)
            vieram = len(codigos)
    except (API.CenprotError, CRED.CredencialError, CP.PendenciaError) as erro:
        return _nao_mediu("os pedidos da CENPROT", erro)
    with ctx.db.connect() as con:
        painel = {p["especie"]: p for p in CP.painel(con)}
    esperando = int((painel.get(CN.PEDIDO_PROTESTO) or {}).get("esperando") or 0)
    achados = [{"vieram_hoje": vieram, "ainda_nao_baixados": novos, "esperando_resposta": esperando}]
    if novos or esperando:
        partes = []
        if novos:
            partes.append(f"{novos} pedido(s) de protesto chegaram hoje na CENPROT e ainda não "
                          "foram baixados para o sistema")
        if esperando:
            partes.append(f"{esperando} pedido(s) baixados esperam resposta do balcão")
        return resultado(SCH.AVISO, "; ".join(partes) + ". Veja em Protesto → CENPROT.",
                         achados, acoes)
    return resultado(SCH.OK, f"CENPROT em dia: {vieram} pedido(s) hoje, nenhum esperando.",
                     achados, acoes)


def verificar_conferencia_cenprot(ctx: Contexto) -> dict:
    """A conferência CENPROT × sistema do dia — decisão do oficial, 29/10/2026.

    COM «PODE AGIR», pergunta à CENPROT por cada pedido (`GET /pedidos/
    consulta`, que lá só LÊ) e grava a resposta em `cn_conferencias`, que é da
    casa. **NUNCA GRAVA NADA NA CENPROT.** Sem «pode agir», lê a última
    conferência guardada e diz o que ela mostra. O relato é em NÚMEROS; quais
    títulos, a tela da conferência diz.
    """
    import cenprot_api as API
    import cenprot_conferencia as CONF
    import centrais_cred as CRED
    if not CRED.tem(CRED.CENPROT, CRED.PRODUCAO, ctx.pasta_dados):
        return _sem_credencial("CENPROT", "Administrativo → Configurações → Centrais")
    with ctx.db.connect() as con:
        faltam = CONF.faltam_tabelas(con)
    if faltam:
        return _nao_mediu("a conferência CENPROT × sistema",
                          f"as tabelas {', '.join(faltam)} não existem")
    acoes = []
    if ctx.pode_agir:
        try:
            r = CONF.consultar(ctx.db, quem="AUTOMACAO", pasta=ctx.pasta_dados)
        except (API.CenprotError, CRED.CredencialError, CONF.ConferenciaError) as erro:
            return _nao_mediu("a conferência CENPROT × sistema", erro)
        acoes.append({"acao": "consultou a CENPROT pedido a pedido e guardou a conferência "
                              "do dia (nada foi gravado na CENPROT)", **{
            k: r.get(k) for k in ("titulos", "achados", "nao_achados", "sem_pedido",
                                  "com_erro", "nao_perguntados")}})
        if r.get("parou"):
            # «NÃO MEDIU» NÃO É «ZERO»: a Central caiu no meio, e o que ficou sem
            # perguntar continua com a resposta de antes.
            return resultado(
                SCH.ERRO, (f"A conferência CENPROT parou: a Central não respondeu "
                           f"({r['parou']}). {r['nao_perguntados']} título(s) ficaram com "
                           f"a resposta anterior.")[:600], [], acoes,
                erro=str(r["parou"])[:500])
    with ctx.db.connect() as con:
        q = CONF.quadro(con)
    c = q["contagem"]
    travam = sum(1 for linha in q["linhas"] if linha["trava"])
    pago = sum(1 for linha in q["linhas"] if linha["contraria_o_pago"])
    reenviar = sum(1 for linha in q["linhas"] for a in linha["achados"]
                   if a["regra"] == "REENVIAR_XML")
    # OS ACHADOS SÃO NÚMEROS E CÓDIGOS DE REGRA — o título pelo id, e nenhum nome.
    achados = [{"titulos": c["titulos"], "divergem": c["divergem"],
                "a_conferir": c["conferir"], "travam_o_protesto": travam,
                "pagos_por_liquidacao": pago, "reenviar_xml": reenviar,
                "nunca_consultados": c["nunca_consultados"], "com_erro": c["com_erro"],
                "ultima_consulta": q["ultima_consulta"]}]
    achados += [{"titulo_id": linha["id"],
                 "regras": sorted({a["regra"] for a in linha["achados"]})}
                for linha in q["linhas"] if linha["nivel"] == CONF.DIVERGE]
    if not q["ultima_consulta"]:
        return resultado(
            SCH.AVISO, ("A conferência CENPROT × sistema ainda não consultou a Central: "
                        "ligue «pode agir» neste processo para a rodada da manhã gravar a "
                        "conferência (na CENPROT ela só lê)."), achados, acoes)
    relato = (f"Conferência CENPROT × sistema ({str(q['ultima_consulta'])[:16].replace('T', ' ')}): "
              f"{c['titulos']} título(s) de origem CENPROT, {c['divergem']} divergem "
              f"({travam} travam o protesto, {pago} pagos por liquidação na CENPROT, "
              f"{reenviar} esperam o XML com a situação nova), {c['conferir']} a conferir")
    if c["com_erro"]:
        relato += f", {c['com_erro']} com erro na última tentativa"
    if c["divergem"] or c["com_erro"]:
        return resultado(SCH.AVISO, relato + ". Veja em Protesto → Conferência CENPROT × "
                         "sistema.", achados, acoes)
    return resultado(SCH.OK, relato + ".", achados, acoes)


# ------------------------------------------------------------------ RI


def verificar_onr_fila(ctx: Contexto) -> dict:
    """O que subiu ao ONR e a fila dele ainda não aceitou (ou recusou)."""
    import centrais_cred as CRED
    import onr_api as API
    import ri_onr_central as ROC
    import ri_onr_central_schema as ESQ
    ambiente = API.ambiente_da_casa()
    if not CRED.tem(CRED.ONR, ambiente, ctx.pasta_dados):
        return _sem_credencial("ONR", "Administrativo → Configurações → Centrais")
    horas = int(ctx.parametros.get("horas_sem_resposta", 24))
    acoes, achados = [], []
    try:
        if ctx.pode_agir:
            r = ROC.conferir_a_fila(ctx.db, agora=ctx.agora.isoformat(timespec="seconds"),
                                    pasta=ctx.pasta_dados)
            acoes.append({"acao": "conferiu a fila do ONR", **r})
        else:
            linhas = API.fila(pasta=ctx.pasta_dados)
            linhas = linhas if isinstance(linhas, list) else ([linhas] if linhas else [])
            recusadas = sum(1 for i in linhas if isinstance(i, dict) and ROC._situacao_da_fila(
                i.get("situacao") or i.get("status")) == ESQ.RECUSADO)
            achados.append({"fila_do_onr": len(linhas), "recusadas_na_fila": recusadas})
    except (API.OnrError, CRED.CredencialError) as erro:
        return _nao_mediu("a fila do ONR", erro)
    limite = (ctx.agora - timedelta(hours=horas)).isoformat(timespec="seconds")
    with ctx.db.connect() as con:
        bd = banco(con)
        if not bd.tem_tabela("ri_onr_envios"):
            return _nao_mediu("os envios ao ONR", "a tabela ri_onr_envios não existe")
        presos = int(bd.valor("SELECT COUNT(*) FROM ri_onr_envios WHERE situacao=%s AND enviado_em < %s",
                              (ESQ.ENVIADO, limite)) or 0)
        recusados = int(bd.valor("SELECT COUNT(*) FROM ri_onr_envios WHERE situacao=%s",
                                 (ESQ.RECUSADO,)) or 0)
    achados.append({"enviados_sem_resposta": presos, "recusados": recusados, "horas": horas})
    recusadas_remotas = sum(int(a.get("recusadas_na_fila") or 0) for a in achados)
    if presos or recusados or recusadas_remotas:
        return resultado(SCH.AVISO,
                         f"ONR: {recusados} envio(s) recusado(s), {presos} sem resposta há mais de "
                         f"{horas} h" + (f", {recusadas_remotas} recusa(s) na fila" if recusadas_remotas else "")
                         + ". Veja em Registro de Imóveis → ONR.", achados, acoes)
    return resultado(SCH.OK, "ONR em dia: nada recusado e nada parado na fila.", achados, acoes)


def verificar_wsoficio(ctx: Contexto) -> dict:
    """Ofícios e penhoras do Ofício Eletrônico (WSOfício) que chegaram desde a última olhada."""
    import onr_wsoficio as WS
    ambiente = ctx.setting("onr_certidoes_ambiente", WS.PRODUCAO) or WS.PRODUCAO
    ambiente = ambiente if ambiente in WS.BASE else WS.PRODUCAO
    sit = WS.situacao(ambiente, pasta=ctx.pasta_dados)
    if not (sit["tem_chave"] and sit["id_parceiro"] and sit["cpf"] and sit["email"]):
        return _sem_credencial("WSOfício (ID do parceiro, chave, CPF e e-mail)",
                               "Registro de Imóveis → Certidões do ONR")
    dias = int(ctx.parametros.get("dias", 7))
    de = (ctx.hoje - timedelta(days=dias)).isoformat()
    try:
        sessao = WS.Sessao(ambiente=ambiente, pasta=ctx.pasta_dados)
        sessao.entrar()
        oficios = int(sessao.pedidos_de_oficio(de=de, ate=ctx.hoje.isoformat()).get("QtdeRegistros") or 0)
        penhoras = int(sessao.pedidos_de_penhora(de=de, ate=ctx.hoje.isoformat()).get("QtdeRegistros") or 0)
    except (WS.WSOficioError, ValueError, OSError) as erro:
        return _nao_mediu("os ofícios e penhoras do WSOfício", erro)
    antes = ctx.estado
    estado = {"oficios": oficios, "penhoras": penhoras, "dias": dias, "medido_em": ctx.hoje.isoformat()}
    achados = [estado]
    if not antes:
        novos = oficios + penhoras
    else:
        novos = max(0, oficios - int(antes.get("oficios") or 0)) + max(0, penhoras - int(antes.get("penhoras") or 0))
    if novos:
        return resultado(SCH.AVISO,
                         f"WSOfício: {oficios} ofício(s) e {penhoras} penhora(s) nos últimos {dias} dias — "
                         f"{novos} a mais que na última verificação. Confira se foram respondidos.",
                         achados, estado=estado)
    return resultado(SCH.OK, f"WSOfício: {oficios} ofício(s) e {penhoras} penhora(s) nos últimos "
                     f"{dias} dias, nenhum novo desde a última verificação.", achados, estado=estado)


#: CNN 320-AB (Provimento CN 224/2026): verificar o Constrijud na abertura, no
#: encerramento e «em intervalos não superiores a 2 (duas) horas».
CONSTRIJUD_MINUTOS_SEM_LEITURA = 120


def _e_constricao(p: dict) -> bool:
    """O título do e-Protocolo traz `DadosConstricao` (tipo ou número do processo)."""
    return bool(str(p.get("constricao_tipo") or "").strip()
                or str(p.get("constricao_processo") or "").strip())


def verificar_constrijud(ctx: Contexto) -> dict:
    """«Conferir o Constrijud» (ROT-RI-04) sem ninguém entrar no ONR (A008, 26/11/2026).

    POR ONDE O CONSTRIJUD CHEGA
        Não há API do Constrijud para o cartório. O ONR, no lançamento
        (25/05/2026): para o registrador a rotina não muda, «os pedidos
        continuam sendo recebidos via e-Protocolo», com a integração por API
        no XML versão 5. O e-Protocolo do RI esta casa já lê
        (`onr_eprotocolo`, processo `RI_ONR_EPROTOCOLO`, a cada 15 minutos), e
        a ficha da ordem traz `DadosConstricao`. **Este processo não sai à
        rede**: lê o que aquela leitura gravou.

    O QUE ELE CONFERE
        1. Que a leitura do e-Protocolo está ligada e que houve leitura BOA nas
           últimas 2 horas (CNN 320-AB). Se não houve, é ERRO: a rotina parou,
           e a faixa das cadeias automáticas acende para a TI, o gestor e o
           administrador.
        2. As ordens de constrição que chegaram e ninguém prenotou. Enquanto
           houver uma, a rodada é AVISO e a tarefa do setor RI fica aberta —
           ela se fecha sozinha quando a última for prenotada (o ONR passa o
           título para «em andamento»). Prenotar é na ordem da remessa, com o
           prazo, e depois atualizar o Constrijud (CNN 320-AC).

    O relato vai em números; o número do protocolo do ONR e o tipo da
    constrição ficam nos achados. Nome de parte não sai daqui.
    """
    import onr_eprotocolo as EP
    amb = EP.ambiente(ctx.setting)
    try:
        limite = int(ctx.parametros.get("minutos_sem_leitura") or CONSTRIJUD_MINUTOS_SEM_LEITURA)
    except (TypeError, ValueError):
        limite = CONSTRIJUD_MINUTOS_SEM_LEITURA
    with ctx.db.connect() as con:
        ligado = EP.processo_ligado(con)
        ultima = EP.ultima_leitura(con, amb)
        abertos = EP.fila(con, amb=amb)
    if not ligado:
        return resultado(SCH.ERRO,
                         "Constrijud: a leitura do e-Protocolo do ONR («ONR — e-Protocolo do RI») "
                         "está desligada na central de automação. É por ela que as ordens do "
                         "Constrijud chegam; desligada, ninguém confere as ordens de constrição "
                         "(CNN 320-AB). Quem liga é o oficial.",
                         erro="a leitura do e-Protocolo do ONR está desligada")
    quando = None
    if ultima:
        try:
            quando = datetime.fromisoformat(str(ultima.get("terminada_em") or "")[:19])
        except ValueError:
            quando = None
    if quando is None or ctx.agora - quando > timedelta(minutes=limite):
        desde = (f"a última leitura boa foi em {quando:%d/%m às %H:%M}" if quando
                 else "nenhuma leitura boa até hoje")
        return resultado(SCH.ERRO,
                         f"Constrijud: o e-Protocolo do ONR não foi lido nas últimas {limite // 60} "
                         f"hora(s) — {desde}. O CNN 320-AB pede a verificação na abertura, no "
                         "encerramento e a cada 2 horas, no máximo. Veja a rodada de «ONR — "
                         "e-Protocolo do RI» na central de automação.",
                         erro="sem leitura boa do e-Protocolo no prazo")

    constricoes = [p for p in abertos if _e_constricao(p)]
    a_prenotar = [p for p in constricoes if p.get("situacao") == "A_PRENOTAR"]
    em_andamento = len(constricoes) - len(a_prenotar)
    sem_ficha = sum(1 for p in abertos
                    if p.get("situacao") == "A_PRENOTAR" and not int(p.get("ficha_lida") or 0))
    vistas = {int(x) for x in (ctx.estado.get("vistas") or []) if str(x).isdigit()}
    novas = [p for p in a_prenotar if int(p["id_contrato"]) not in vistas]
    estado = {"vistas": sorted(int(p["id_contrato"]) for p in a_prenotar),
              "a_prenotar": len(a_prenotar), "em_andamento": em_andamento,
              "leitura_em": quando.isoformat(), "medido_em": ctx.agora.isoformat(timespec="seconds")}
    rodape = f" Leitura do e-Protocolo de {quando:%d/%m às %H:%M}."
    if em_andamento:
        rodape += f" {em_andamento} já prenotada(s), em andamento."
    if sem_ficha:
        rodape += (f" {sem_ficha} título(s) do e-Protocolo ainda sem a ficha lida: se algum for "
                   "ordem de constrição, entra na próxima conferência.")
    achados = [{"protocolo": p.get("protocolo"), "id_contrato": int(p["id_contrato"]),
                "remessa": p.get("data_remessa") or p.get("data_solicitacao"),
                "tipo": p.get("constricao_tipo") or "",
                "nova": int(p["id_contrato"]) not in vistas} for p in a_prenotar]
    if a_prenotar:
        primeira = a_prenotar[0]
        remessa = str(primeira.get("data_remessa") or primeira.get("data_solicitacao") or "")[:10]
        return resultado(SCH.AVISO,
                         f"Constrijud: {len(a_prenotar)} ordem(ns) de constrição esperando "
                         f"prenotação ({len(novas)} nova(s) desde a última conferência)"
                         + (f", a primeira remetida em {remessa[8:10]}/{remessa[5:7]}/{remessa[:4]}"
                            if len(remessa) == 10 else "")
                         + ". Passe ao escrevente do RI: prenotar na ordem da remessa, com o prazo, "
                         "e atualizar o Constrijud (CNN 320-AC). Registro de Imóveis → ONR: "
                         "e-Protocolo." + rodape,
                         achados, estado=estado)
    return resultado(SCH.OK, "Constrijud: nenhuma ordem de constrição esperando prenotação." + rodape,
                     estado=estado)


def _um_dia_util_antes(ctx: Contexto) -> datetime:
    """A mesma hora do dia útil anterior: «pendente há mais de 1 dia útil»."""
    from ri_schema import eh_dia_util
    dia = ctx.hoje - timedelta(days=1)
    while not eh_dia_util(dia, ctx.feriados()):
        dia -= timedelta(days=1)
    return datetime.combine(dia, ctx.agora.time())


def verificar_onr_acompanhamento(ctx: Contexto) -> dict:
    """O andamento dos títulos no Acompanhamento Registral do ONR (A008, 26/11/2026).

    Com o envio LIGADO na tela do acompanhamento E «pode agir» no processo,
    MANDA: chama `onr_acompanhamento.enviar_pendentes` por dentro (a rota é
    vedada ao robô, `selo_robo`), com a carência, o limite por rodada e um
    prazo abaixo do `timeout_s`. Na primeira rodada que pode mandar, tudo o
    que já estava na fila vira ATRASADO e espera a liberação do titular.
    Sem um dos dois, SÓ MEDE e avisa. Em qualquer caso o relato diz, em
    números: a fila acumulando, as recusas do ONR, o que espera dado, o que
    precisa de decisão, as exigências por revisar e os atrasados.

    ERRO é a rodada que parou (login, rede, certificado) ou a medida que não
    deu: é da TI. AVISO é trabalho do RI. O resumo do dia vai no relato da
    rodada depois de `hora_do_resumo`."""
    import onr_acompanhamento as ACOMP
    import onr_wsoficio as WS
    par = ctx.parametros
    amb = ACOMP.ambiente(ctx.setting)
    ligado = ACOMP.ligado(ctx.setting)
    carencia_h = float(par.get("carencia_horas", 2))
    limite = max(1, int(par.get("limite_por_rodada", 60)))
    # A rodada para antes do prazo do processo, e o que sobrou vai na próxima.
    prazo_s = max(30, int(ctx.processo.get("timeout_s") or 600) * 0.7)
    agora_txt = ctx.agora.isoformat(timespec="seconds")
    criado_ate = (ctx.agora - timedelta(hours=carencia_h)).isoformat(timespec="seconds")
    acoes, feito, marcados = [], None, 0
    manda = ctx.pode_agir and ligado
    if manda:
        sit = WS.situacao(amb, pasta=ctx.pasta_dados)
        if not (sit["tem_chave"] and sit["id_parceiro"] and sit["cpf"] and sit["email"]):
            return _sem_credencial("WSOfício (ID do parceiro, chave, CPF e e-mail)",
                                   "Registro de Imóveis → Certidões do ONR")
        try:
            marcados = ACOMP.travar_atrasados(ctx.db, agora=agora_txt)
            if marcados:
                acoes.append({"acao": "marcou os atrasados (aguardam a liberação do titular)",
                              "eventos": marcados})
            feito = ACOMP.enviar_pendentes(
                ctx.db, lambda: WS.Sessao(ambiente=amb, pasta=ctx.pasta_dados), amb=amb,
                quem="automação (RI_ONR_ACOMPANHAMENTO)",
                agora=lambda: datetime.now().isoformat(timespec="seconds"),
                limite=limite, criado_ate=criado_ate, prazo_s=prazo_s)
        except (ACOMP.AcompanhamentoError, WS.WSOficioError, OSError) as erro:
            return _nao_mediu("o envio do andamento ao ONR", erro)
        acoes.append({"acao": "enviou o andamento ao ONR", "ambiente": amb,
                      **{k: feito[k] for k in ("enviados", "titulos_novos", "recusados",
                                               "anulados", "esperando", "atrasados",
                                               "em_carencia")}})
    try:
        with ctx.db.connect() as con:
            m = ACOMP.medir(con, amb=amb, criado_ate=criado_ate,
                            acumulado_antes_de=_um_dia_util_antes(ctx).isoformat(timespec="seconds"))
    except Exception as erro:                       # noqa: BLE001 — «não mediu» não é zero
        return _nao_mediu("a fila do Acompanhamento do ONR", erro)

    por = m["por_espera"]
    # O RESUMO DO DIA: soma das rodadas de hoje, guardada no estado.
    antes = ctx.estado
    dia = antes if antes.get("dia") == ctx.hoje.isoformat() else {"dia": ctx.hoje.isoformat()}
    for k in ("enviados", "recusados", "anulados", "titulos_novos"):
        dia[k] = int(dia.get(k) or 0) + int((feito or {}).get(k) or 0)
    estado = {**dia, "esperando": sum(por.values()), "pendentes": m["pendentes"],
              "auto_desde": antes.get("auto_desde") or (agora_txt if marcados else None)}

    partes, aviso = [], False
    if feito and feito["parou"]:
        estado["resumo_dado"] = antes.get("resumo_dado")
        return resultado(SCH.ERRO,
                         f"ONR — a rodada do acompanhamento parou (login ou rede): "
                         f"{feito['parou']}"[:400] + f". {feito['enviados']} andamento(s) "
                         "enviado(s) antes de parar; o resto tenta na próxima rodada.",
                         [{"medida": {k: v for k, v in m.items() if k != "precisam_de_decisao"}}],
                         acoes, erro=str(feito["parou"])[:500], estado=estado)
    if manda:
        partes.append(f"{feito['enviados']} andamento(s) enviado(s) agora"
                      + (f" ({feito['titulos_novos']} título(s) novo(s) no ONR)"
                         if feito["titulos_novos"] else "")
                      + (f", {feito['anulados']} anulado(s)" if feito["anulados"] else ""))
        if feito["no_limite"] or feito["tempo_esgotado"]:
            partes.append("a rodada chegou ao " + ("limite de chamadas" if feito["no_limite"]
                                                   else "prazo") + "; o resto vai na próxima")
    elif not ligado:
        partes.append(f"envio DESLIGADO na tela do acompanhamento: nada foi enviado; "
                      f"{m['pendentes']} andamento(s) na fila")
        aviso = aviso or bool(m["pendentes"])
    else:
        partes.append(f"sem «pode agir»: só medi; {m['subiriam']} andamento(s) iriam agora")
    if m["acumulando"]:
        partes.append(f"{m['acumulando']} pendente(s) há mais de 1 dia útil")
        aviso = True
    if m["recusas"]:
        codigos: dict[str, int] = {}
        for r in m["recusas"]:
            achado = re.search(r"\(código ([^)]+)\): (.*)", r["erro"])
            chave = f"código {achado.group(1)} «{achado.group(2)[:120]}»" if achado else r["erro"][:120]
            codigos[chave] = codigos.get(chave, 0) + 1
        partes.append(f"{len(m['recusas'])} recusa(s) do ONR: "
                      + "; ".join(f"{n}× {c}" for c, n in codigos.items()))
        aviso = True
    rotulos = (("DADO", "esperando dado do cadastro (a frase está na ficha do protocolo)"),
               ("DECISAO", "precisam de decisão do titular (título sem «prenotado» na fila)"),
               ("BLOQUEIO", "exigência(s) bloqueada(s) (sem exigência no texto ou com rascunho)"),
               ("REVISAO", "exigência(s) aguardando revisão"),
               ("ATRASADO", "atrasado(s) aguardando a liberação do titular"),
               ("SELO", "esperando o selo do ato"))
    for chave, rotulo in rotulos:
        if por.get(chave):
            partes.append(f"{por[chave]} {rotulo}")
            aviso = aviso or chave != "SELO"
    titulos_decisao = len(m["precisam_de_decisao"])
    if titulos_decisao:
        partes.append(f"{titulos_decisao} título(s) sem «prenotado»")
    resumo = ""
    hora = str(par.get("hora_do_resumo") or "17:30")
    if ctx.agora.strftime("%H:%M") >= hora and antes.get("resumo_dado") != ctx.hoje.isoformat():
        resumo = (f"Resumo do dia: {dia['enviados']} enviado(s), {dia['recusados']} recusado(s), "
                  f"{dia['anulados']} anulado(s), {estado['esperando']} esperando. ")
        estado["resumo_dado"] = ctx.hoje.isoformat()
    else:
        estado["resumo_dado"] = antes.get("resumo_dado")
    achados = [{"medida": {k: v for k, v in m.items() if k not in ("precisam_de_decisao",)},
                "precisam_de_decisao": [str(t.get("protocolo_numero") or t["protocolo_id"])
                                        for t in m["precisam_de_decisao"]]}]
    if feito and feito["recusas"]:
        achados.append({"recusas_desta_rodada": feito["recusas"]})
    relato = (resumo + "ONR — acompanhamento: " + "; ".join(partes) + ". Veja em Registro de "
              "Imóveis → ONR → Acompanhamento.")
    return resultado(SCH.AVISO if aviso else SCH.OK, relato[:3000], achados, acoes,
                     estado=estado)


def _caso_cnib(p: dict) -> str:
    """A identidade de um caso: matrícula, ordem e pessoa (a mesma chave de `pendentes`).

    Vai para o `estado` do processo só o resumo (SHA-256), e não o nome e o
    CPF/CNPJ: a base serve para dizer «já vi», não para guardar outra cópia
    de quem é atingido.
    """
    import hashlib
    o = p["ordem"]
    chave = (f"{int(p['matricula_id'])}:{o.get('protocolo_cnib') or ''}:"
             f"{o.get('documento') or ''}:{o.get('nome') or ''}")
    return hashlib.sha256(chave.encode("utf-8")).hexdigest()[:20]


def verificar_cnib(ctx: Contexto) -> dict:
    """Caso NOVO da CNIB abre tarefa; os já conhecidos, não.

    ORDENS DO OFICIAL:
    - 24/11/2026 (tarefa 486): minuta só no caso devido (o CPF/CNPJ da ordem é
      o de quem é dono hoje); o resto fica como aviso na ficha da matrícula,
      para o escrevente conferir ao abri-la.
    - 25/11/2026 (tarefa 704, que repetia a 486): «é só se continuar esses
      1669 docs. se tiver qualquer outro doc novo, é para abrir tarefa de
      rotina». Os casos que já estavam na lista ficam como BASE (`estado`), e
      só caso fora dela põe a rodada em AVISO, e por isso abre tarefa. Os
      conhecidos seguem nas tarefas do plano e na ficha.

    A BASE É GRAVADA NA PRIMEIRA RODADA desta versão, com o que estiver
    pendente naquele dia, e não cresce sozinha: caso novo continua novo até ser
    decidido ou lavrado, quando sai da lista. Sem isso, a tarefa aberta num dia
    fecharia sozinha no seguinte («normalizou») sem ninguém ter olhado.

    Com `pode_agir`, prepara a minuta do caso devido que ainda não tem nenhuma
    (não lavra, não sela). Desligado, só conta.
    """
    import ri_cnib
    import ri_minuta as MIN
    acoes = []
    with ctx.db.connect() as con:
        if not banco(con).tem_tabela("ri_cnib_decisoes"):
            return _nao_mediu("as pendências da CNIB", "a tabela ri_cnib_decisoes não existe")
    if ctx.pode_agir:
        with ctx.db.transaction() as con:
            feito = ri_cnib.preparar_minutas_devidas(con, agora=ctx.agora.isoformat(timespec="seconds"),
                                                      usuario="AUTOMACAO")
        if feito["preparadas"]:
            acoes.append({"acao": "preparou minutas de averbação devida",
                          "minutas": feito["preparadas"]})
    with ctx.db.connect() as con:
        pendentes = ri_cnib.pendentes(con, com_teor=False)
    situacao = lambda p: (p["ordem"].get("minuta") or {}).get("situacao")

    def quadro(casos: list[dict]) -> str:
        devidas = [p for p in casos if p["devida"]]
        texto = f"{len(devidas)} averbação(ões) devida(s)"
        if devidas:
            prontas = sum(1 for p in devidas if situacao(p) == MIN.A_REVISAR)
            descartadas = sum(1 for p in devidas if situacao(p) == MIN.DESCARTADA)
            partes = [f"{prontas} com minuta pronta"]
            if len(devidas) - prontas - descartadas:
                partes.append(f"{len(devidas) - prontas - descartadas} sem minuta")
            if descartadas:
                partes.append(f"{descartadas} com a minuta descartada")
            texto += f" ({', '.join(partes)})"
        return texto + f" e {len(casos) - len(devidas)} aviso(s) para conferir na ficha"

    base = ctx.estado.get("conhecidos")
    primeira = not isinstance(base, list)
    if primeira:
        base = sorted({_caso_cnib(p) for p in pendentes})
        estado = {"conhecidos": base, "base_em": ctx.agora.isoformat(timespec="seconds"),
                  "base_tamanho": len(base)}
    else:
        estado = dict(ctx.estado)
    # A AVERBAÇÃO DEVIDA SEM MINUTA (A006): a faixa das cadeias automáticas
    # (`cadeias_automaticas`) a lê daqui, com o dia em que apareceu — contá-la
    # na tela custaria esta busca inteira a cada tela.
    sem_minuta = sum(1 for p in pendentes if p["devida"] and not p["ordem"].get("minuta"))
    estado["devidas_sem_minuta"] = sem_minuta
    estado["sem_minuta_desde"] = ((ctx.estado.get("sem_minuta_desde") if ctx.estado.get(
        "devidas_sem_minuta") else None) or ctx.hoje.isoformat()) if sem_minuta else None
    estado["sem_minuta_medido_em"] = ctx.agora.isoformat(timespec="seconds")
    conhecidos = set(base)
    novos = [p for p in pendentes if _caso_cnib(p) not in conhecidos]
    velhos = [p for p in pendentes if _caso_cnib(p) in conhecidos]
    base_em = str(estado.get("base_em") or "")[:10]
    sobre_os_velhos = (f"Dos {len(conhecidos)} já conhecidos em {base_em}, {len(velhos)} seguem "
                       f"pendentes — {quadro(velhos)}; esses não abrem tarefa (Registro de "
                       "Imóveis → CNIB e ficha da matrícula).")
    if primeira:
        r = resultado(SCH.OK, f"CNIB: base gravada com os {len(base)} caso(s) pendentes hoje, por "
                      "ordem do oficial de 25/11/2026; daqui em diante, só caso novo abre tarefa. "
                      f"{sobre_os_velhos}", estado=estado)
    elif novos:
        achados = [{"matricula": p.get("matricula_numero"), "protocolo": p["ordem"].get("protocolo_cnib"),
                    "criterio": p.get("criterio"), "devida": p["devida"],
                    "minuta": (p["ordem"].get("minuta") or {}).get("id"),
                    "situacao_da_minuta": situacao(p)} for p in novos[:200]]
        r = resultado(SCH.AVISO,
                      f"CNIB: {len(novos)} caso(s) novo(s) desde {base_em}: {quadro(novos)}. Devida "
                      "é quando o documento da ordem é o do dono de hoje: lavre ou decida; nos "
                      "avisos, confira na ficha se corresponde e grave a decisão em Registro de "
                      f"Imóveis → CNIB. {sobre_os_velhos}", achados, estado=estado)
    else:
        r = resultado(SCH.OK, f"CNIB: nenhum caso novo desde {base_em}. {sobre_os_velhos}",
                      estado=estado)
    if acoes:
        r["acoes"] = acoes
    return r


# ------------------------------------------------------------------ RCPN


def verificar_sirc(ctx: Contexto) -> dict:
    """O que o SIRC ainda não recebeu — prazo de UM dia útil (art. 225).

    A medida é a do sistema (`sirc_remessa`), e não uma consulta ao SIRC: a
    Central não tem por onde perguntar «o que falta». O acervo não entra
    (`pendentes_de_remessa` já o deixa de fora).
    """
    import gestor_conferencia as GCF
    import sirc_remessa as SR
    from ri_schema import dias_uteis_entre
    with ctx.db.connect() as con:
        # A MESMA RÉGUA DO GESTOR (26/11/2026, RC006): o acervo (pela origem) e
        # o termo sem número não têm o prazo de 1 dia útil. Sem isto, os dois
        # nascimentos de 1982 e 1984 lançados do livro em 16/11 contavam como
        # «vencidos há onze mil dias úteis» em toda rodada.
        fora = GCF.assentos_fora_da_cobranca(con)
        pendentes = [r for r in SR.sem_os_ja_enviados(con, SR.pendentes_de_remessa(con))
                     if int(r.get("assento_id") or 0) not in fora]
    feriados = ctx.feriados()
    vencidos, hoje_vence = 0, 0
    achados = []
    for r in pendentes:
        datas = [str(a.get("data_ato") or "")[:10] for a in (r.get("atos") or [])] or \
                [str(r.get("data_ato") or "")[:10]]
        datas = [d for d in datas if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d)]
        if not datas or GCF.antes_do_corte(max(datas)):
            continue
        uteis = dias_uteis_entre(date.fromisoformat(max(datas)), ctx.hoje, feriados)
        if uteis > 1:
            vencidos += 1
        elif uteis == 1:
            hoje_vence += 1
        achados.append({"assento_id": r.get("assento_id"), "tipo": r.get("tipo"),
                        "data": max(datas), "dias_uteis": uteis})
    if vencidos:
        return resultado(SCH.ERRO,
                         f"SIRC: {vencidos} comunicação(ões) com o prazo de 1 dia útil VENCIDO e "
                         f"{len(pendentes) - vencidos} outra(s) pendente(s). Envie em Registro Civil → SIRC.",
                         achados[:300])
    if pendentes:
        return resultado(SCH.AVISO,
                         f"SIRC: {len(pendentes)} comunicação(ões) a enviar"
                         + (f", {hoje_vence} vencendo hoje" if hoje_vence else "") + ".", achados[:300])
    return resultado(SCH.OK, "SIRC em dia: nada pendente de remessa.")


def verificar_crc(ctx: Contexto) -> dict:
    """Assentos recentes que a CRC ainda não recebeu.

    A carga da CRC leva também o acervo histórico (é para isso que ela
    existe), e por isso o total é grande de propósito: a medida que pede gente
    é a dos assentos lavrados nos últimos `dias` (parâmetro, padrão 10).
    """
    import crc_carga as CRC
    import gestor_conferencia as GCF
    dias = int(ctx.parametros.get("dias", 10))
    with ctx.db.connect() as con:
        pendentes = CRC.pendentes_de_carga(con)
        # O acervo lançado do livro grava a data da digitação (RC006): pela
        # data ele parecia «recente». A régua é a do gestor.
        fora = GCF.assentos_fora_da_cobranca(con)
    limite = (ctx.hoje - timedelta(days=dias)).isoformat()
    recentes = [p for p in pendentes if str(p.get("data_ato") or "")[:10] >= limite
                and int(p["id"]) not in fora]
    achados = [{"total_pendente": len(pendentes), "recentes": len(recentes), "dias": dias}]
    if recentes:
        return resultado(SCH.AVISO,
                         f"CRC: {len(recentes)} assento(s) dos últimos {dias} dias ainda não foram à "
                         f"carga (no total, com o acervo, são {len(pendentes)}).", achados)
    return resultado(SCH.OK, f"CRC: nenhum assento dos últimos {dias} dias sem carga "
                     f"(o total com o acervo é {len(pendentes)}).", achados)


# ------------------------------------------------------------------ a casa


def verificar_malote(ctx: Contexto) -> dict:
    """O Malote Digital responde? Sem credencial — nunca manda login nem senha."""
    import malote_agente as MA
    r = MA.sondar_malote_digital(timeout=int(ctx.parametros.get("timeout", 20)))
    if not r.get("responde"):
        return resultado(SCH.ERRO, f"O Malote Digital não respondeu: {r.get('erro')}"[:600],
                         [r], erro=str(r.get("erro"))[:500])
    return resultado(SCH.OK, f"O Malote Digital respondeu (versão {r.get('versao') or 'não informada'}).", [r])


def verificar_censec(ctx: Contexto) -> dict:
    """O envio automático à CENSEC: ligado? falhou? o que ficou impedido?"""
    import censec_automatico as AUTO
    ligado = AUTO.envio_ligado(ctx.db)
    desde = (ctx.agora - timedelta(days=3)).isoformat(timespec="seconds")
    with ctx.db.connect() as con:
        bd = banco(con)
        achados = AUTO.regra(con, ctx.hoje)
        ultimo_ok = bd.valor("SELECT MAX(ts) FROM audit_logs WHERE action=%s AND ts >= %s",
                             (AUTO.ACAO_ENVIOU, desde))
        ultima_falha = bd.valor("SELECT MAX(ts) FROM audit_logs WHERE action=%s AND ts >= %s",
                                (AUTO.ACAO_FALHOU, desde))
    resumo = [{"chave": a["chave"], "gravidade": a["gravidade"], "titulo": a["titulo"]} for a in achados]
    if ultima_falha and (not ultimo_ok or str(ultima_falha) > str(ultimo_ok)):
        return resultado(SCH.ERRO, f"CENSEC: o último envio automático FALHOU ({str(ultima_falha)[:16]}).",
                         resumo)
    vencidos = sum(1 for a in achados if a["gravidade"] == "VENCIDO")
    if vencidos:
        return resultado(SCH.ERRO, f"CENSEC: {vencidos} ponto(s) com prazo vencido e "
                         f"{len(achados) - vencidos} outro(s).", resumo)
    if achados or not ligado:
        texto = f"CENSEC: {len(achados)} ponto(s) a resolver" if achados else "CENSEC"
        if not ligado:
            texto += " — e o envio automático está DESLIGADO nas configurações"
        return resultado(SCH.AVISO, texto + ".", resumo)
    return resultado(SCH.OK, "CENSEC em dia: envio automático ligado e nada impedido.")


# O ARQUIVO QUE A VERIFICAÇÃO LÊ TEM DE MORAR NAS PASTAS DA CASA (revisão de
# segurança de 26/10/2026, PR #11, achado M3). Os caminhos do estado do backup
# e do log do CNIB vêm da tela de configuração, e até aqui valia QUALQUER
# arquivo da máquina: quem gravasse ali o `pgpass.conf`, o `guardiao.json` do
# cofre ou o lançador do servidor, com `padrao_erro` «.», via o fim do arquivo
# em `detalhe_tecnico` — que o gerente lê. Agora:
#   - só arquivo DENTRO da pasta de dados do servidor ou da raiz das cópias
#     (a de fábrica — a `backup_dir` da tela não conta, porque ela também se
#     edita pela tela), e nunca dentro da pasta do cofre;
#   - o estado do backup tem de se chamar `ESTADO_DO_BACKUP.json`, e o log
#     tem de ser .log ou .txt;
#   - o texto do log NÃO vai mais para a tela: vai só quantas linhas bateram.
NOME_DO_ESTADO_DO_BACKUP = "ESTADO_DO_BACKUP.json"
SUFIXOS_DE_LOG = (".log", ".txt")


def _raizes_de_leitura(ctx: Contexto) -> list[Path]:
    from pasta_das_copias import raiz_das_copias
    raizes = [Path(ctx.pasta_dados)]
    try:
        raizes.append(raiz_das_copias(Path(ctx.pasta_dados)))
    except Exception:                          # noqa: BLE001 — sem a raiz das cópias, vale só a de dados
        pass
    return [r.resolve() for r in raizes]


def arquivo_de_leitura_permitido(ctx: Contexto, caminho: str, *, sufixos: tuple[str, ...] = (),
                                 nome: str | None = None) -> Path:
    """O caminho configurado, se ele mora nas pastas da casa. Senão, `ValueError` com a frase."""
    import automacao_cofre as COFRE
    alvo = Path(str(caminho or "").strip()).expanduser().resolve()
    dentro = False
    for raiz in _raizes_de_leitura(ctx):
        try:
            alvo.relative_to(raiz)
            dentro = True
            break
        except ValueError:
            continue
    if not dentro:
        raise ValueError("o arquivo configurado está fora da pasta de dados do servidor e da pasta "
                         "das cópias — a verificação só lê arquivo de lá")
    if COFRE.NOME_DA_PASTA in [p.lower() for p in alvo.parts]:
        raise ValueError("a pasta do cofre não se lê por esta verificação")
    if nome and alvo.name.lower() != nome.lower():
        raise ValueError(f"o arquivo tem de se chamar {nome}")
    if sufixos and alvo.suffix.lower() not in sufixos:
        raise ValueError("o arquivo tem de ser " + " ou ".join(sufixos))
    return alvo


def _backup_do_servidor(ctx: Contexto) -> dict:
    """O backup que roda no servidor, julgado pelo `ESTADO_DO_BACKUP.json` configurado.

    Até 02/12/2026 era o julgamento inteiro do `CASA_BACKUP`; agora é só a
    informação que acompanha o do Mac (ver `verificar_backup`).
    """
    caminho = ctx.config(SCH.CHAVE_BACKUP_ESTADO).strip()
    if not caminho:
        return resultado(SCH.AVISO, "O caminho do estado do backup não está configurado — informe "
                         "em Automação → Configuração.", erro="caminho não configurado")
    try:
        alvo = arquivo_de_leitura_permitido(ctx, caminho, nome=NOME_DO_ESTADO_DO_BACKUP)
    except ValueError as recusa:
        return resultado(SCH.AVISO, f"O caminho do estado do backup não vale: {recusa}. Corrija em "
                         "Automação → Configuração.", erro="caminho fora das pastas permitidas")
    if not alvo.is_file():
        return _nao_mediu("o backup", f"o arquivo de estado não existe ({alvo.name})")
    try:
        estado = json.loads(alvo.read_text(encoding="utf-8"))
    except (OSError, ValueError) as erro:
        return _nao_mediu("o backup", erro)
    horas = int(ctx.parametros.get("horas", 26))
    terminou = estado.get("terminou") or estado.get("quando")
    try:
        idade = (ctx.agora - datetime.fromisoformat(str(terminou)[:19])).total_seconds() / 3600
    except ValueError:
        return _nao_mediu("o backup", "o arquivo de estado não diz quando terminou")
    achados = [{"terminou": terminou, "horas": round(idade, 1), "ok": estado.get("ok"),
                "ok_local": estado.get("ok_local"), "ok_fora": estado.get("ok_fora"),
                "avisos": estado.get("avisos") or []}]
    if idade > horas:
        return resultado(SCH.ERRO, f"O último backup terminou há {idade:.0f} h (o limite é {horas} h).", achados)
    if estado.get("erro"):
        return resultado(SCH.ERRO, f"O backup da noite FALHOU: {estado['erro']}"[:600], achados)
    if not estado.get("ok"):
        if estado.get("ok_local"):
            return resultado(SCH.AVISO, "O backup local está OK, mas a cópia fora da casa ficou pendente.", achados)
        return resultado(SCH.ERRO, "O backup da noite não terminou bem.", achados)
    if estado.get("avisos"):
        return resultado(SCH.AVISO, "Backup OK, com aviso(s): " + "; ".join(map(str, estado["avisos"]))[:500], achados)
    return resultado(SCH.OK, f"Backup OK (terminou há {idade:.0f} h, local e fora).", achados)


def _quando_terminou(item: Any) -> datetime | None:
    """O `terminou` de um item do recibo, na hora local e sem fuso (como `ctx.agora`)."""
    if not isinstance(item, dict):
        return None
    try:
        quando = datetime.fromisoformat(str(item.get("terminou") or ""))
    except ValueError:
        return None
    return quando.astimezone().replace(tzinfo=None) if quando.tzinfo else quando


def _avisos_do_recibo(recibo: dict) -> list[str]:
    """O que o próprio recibo diz que não saiu bem.

    Lido com folga, porque o Mac vai ganhando campos (02/12/2026: a réplica
    atrasada): `avisos` (lista ou texto), `aviso`, `replica_atrasada`,
    `replica.atrasada`, `ok: false` e `situacao` diferente de OK. Campo que
    não se conhece é ignorado.
    """
    frases: list[str] = []
    avisos = recibo.get("avisos")
    if isinstance(avisos, (list, tuple)):
        frases += [str(a) for a in avisos if a]
    elif avisos:
        frases.append(str(avisos))
    if recibo.get("aviso"):
        frases.append(str(recibo["aviso"]))
    replica = recibo.get("replica")
    atrasada = recibo.get("replica_atrasada") or (isinstance(replica, dict) and replica.get("atrasada"))
    if atrasada and not any("plica" in f.lower() for f in frases):
        frases.append("a réplica estava atrasada quando o backup saiu")
    if recibo.get("ok") is False:
        frases.append("o recibo diz que o backup não terminou bem")
    situacao = str(recibo.get("situacao") or "").strip().upper()
    if situacao and situacao != "OK" and not frases:
        frases.append(f"o recibo traz a situação {situacao}")
    return frases


def _arquivo_do_item(item: Any) -> str | None:
    return item.get("arquivo") if isinstance(item, dict) else None


def _ensaio_do_recibo(recibo: dict, agora: datetime, dias: int) -> tuple[str | None, str | None, datetime | None]:
    """O ensaio de restauração que o recibo traz em `ensaio` (`terminou`, `ok`).

    Devolve (erro, aviso, quando). Reprovado é erro; sem registro, sem
    resultado, com mais de `dias` ou com data adiante de agora é aviso: sem
    ensaio medido, o backup não se dá por conferido.
    """
    item = recibo.get("ensaio")
    quando = _quando_terminou(item)
    if isinstance(item, dict) and item.get("ok") is False:
        dia = f" de {quando:%d/%m/%Y}" if quando else ""
        return f"O último ensaio de restauração{dia} REPROVOU.", None, quando
    if quando is None:
        return None, "não há ensaio de restauração registrado no recibo", None
    if item.get("ok") is not True:
        return None, f"o recibo não diz se o ensaio de restauração de {quando:%d/%m/%Y} passou", quando
    if quando > agora + timedelta(hours=1):
        return None, f"o recibo traz o ensaio de restauração com data adiante de agora ({quando:%d/%m/%Y})", quando
    if (agora - quando).days > dias:
        return None, (f"o último ensaio de restauração é de {quando:%d/%m/%Y} "
                      f"(o limite é {dias} dias)"), quando
    return None, None, quando


def verificar_backup(ctx: Contexto) -> dict:
    """O backup que vale terminou bem? Lê o recibo que o Mac deixa no servidor.

    DESDE 15/11/2026 O BACKUP SAI NO MAC DA CASA, e não no servidor; o Mac
    grava o `RECIBO_DO_BACKUP.json` e o copia para `<backups>/mac/` do
    servidor, onde a regra BACKUP do gestor já o lê (PR #543). Até 02/12/2026
    este processo julgava só o `ESTADO_DO_BACKUP.json` do backup do servidor,
    que deixou de ser o principal, e saía em AVISO todo dia («cópia fora da
    casa pendente»). Agora quem julga é o recibo, pela mesma leitura do gestor
    (`gestor_conferencia.ler_recibos_do_backup`, nas mesmas pastas):
      - sem recibo, ilegível, sem a hora do banco, com erro, com o banco
        além de `horas` (26 h) ou com o ensaio de restauração reprovado → ERRO;
      - recibo que traz aviso (réplica atrasada, por exemplo), completo
        além do prazo da semana, ou sem ensaio de restauração aprovado nos
        últimos `dias_ensaio` (8) dias → AVISO;
      - recibo em dia, limpo e com ensaio aprovado → OK.
    O backup do Mac conta como a cópia fora da casa (decisão do oficial,
    04/12/2026): não se cobra outra aqui. A cópia imutável é outro assunto
    (docs/BACKUP.md, seção 8).
    O estado do backup do servidor vai junto, nos achados, só como informação:
    ele não muda a situação, nem para melhor nem para pior.
    """
    import gestor_conferencia as GC
    horas = float(ctx.parametros.get("horas", 26))
    with ctx.db.connect() as con:
        pastas = GC.pastas_do_backup(con, Path(ctx.pasta_dados))
    recibos, problemas = GC.ler_recibos_do_backup(pastas)
    servidor = _backup_do_servidor(ctx)
    info_servidor = {"backup_do_servidor": servidor["situacao"], "relato": servidor["relato"],
                     "so_informacao": True}
    onde = " e ".join(str(Path(p) / GC.PASTA_DO_RECIBO / GC.NOME_DO_RECIBO) for p in pastas)

    if not recibos:
        if problemas:
            return resultado(SCH.ERRO, ("O recibo do backup do Mac não se leu: " + "; ".join(problemas)
                                        + ".")[:600], [info_servidor], erro="recibo ilegível")
        return resultado(SCH.ERRO, f"Não há recibo do backup do Mac ({onde}). Sem ele, o backup "
                         "que vale não se confirma.", [info_servidor], erro="recibo ausente")

    # Mais de uma pasta com recibo: vale o do banco mais novo.
    arquivo, recibo = max(recibos, key=lambda r: _quando_terminou(r[1].get("banco")) or datetime.min)
    banco_terminou = _quando_terminou(recibo.get("banco"))
    completo_terminou = _quando_terminou(recibo.get("completo"))
    achado = {"recibo": str(arquivo), "gerado_em": recibo.get("gerado_em"),
              "banco": _arquivo_do_item(recibo.get("banco")),
              "banco_terminou": banco_terminou.isoformat(timespec="minutes") if banco_terminou else None,
              "completo": _arquivo_do_item(recibo.get("completo")),
              "completo_terminou": completo_terminou.isoformat(timespec="minutes") if completo_terminou else None}
    if banco_terminou is None:
        return resultado(SCH.ERRO, f"O recibo do backup do Mac não diz quando o backup do banco "
                         f"terminou ({arquivo}).", [achado, info_servidor], erro="recibo sem hora do banco")
    idade = (ctx.agora - banco_terminou).total_seconds() / 3600
    achado["horas"] = round(idade, 1)
    if idade > horas:
        return resultado(SCH.ERRO, f"O último backup do banco no Mac terminou há {idade:.0f} h, "
                         f"em {banco_terminou:%d/%m/%Y %H:%M} (o limite é {horas:.0f} h).",
                         [achado, info_servidor])
    if recibo.get("erro"):
        return resultado(SCH.ERRO, f"O recibo do backup do Mac traz erro: {recibo['erro']}"[:600],
                         [achado, info_servidor])

    erro_ensaio, aviso_ensaio, ensaiado_em = _ensaio_do_recibo(
        recibo, ctx.agora, int(ctx.parametros.get("dias_ensaio", 8)))
    achado["ensaio_terminou"] = ensaiado_em.isoformat(timespec="minutes") if ensaiado_em else None
    if erro_ensaio:
        return resultado(SCH.ERRO, erro_ensaio, [achado, info_servidor])

    avisos = _avisos_do_recibo(recibo)
    if aviso_ensaio:
        avisos.append(aviso_ensaio)
    if idade < -1:
        avisos.append(f"o recibo traz o banco com hora adiante de agora ({banco_terminou:%d/%m/%Y %H:%M})")
    if completo_terminou is None:
        avisos.append("o recibo não traz o backup completo")
    elif (ctx.agora - completo_terminou).days > GC.BACKUP_COMPLETO_DIAS_TOLERADOS:
        avisos.append(f"o último completo é de {completo_terminou:%d/%m/%Y} (o limite é "
                      f"{GC.BACKUP_COMPLETO_DIAS_TOLERADOS} dias)")
    avisos += problemas
    achado["avisos"] = avisos
    if avisos:
        return resultado(SCH.AVISO, ("Backup do Mac em dia, com aviso(s): " + "; ".join(avisos) + ".")[:600],
                         [achado, info_servidor])
    completo = f"; completo de {completo_terminou:%d/%m/%Y}" if completo_terminou else ""
    return resultado(SCH.OK, f"Backup do Mac OK (o banco terminou há {idade:.0f} h{completo}; "
                     f"ensaio de restauração de {ensaiado_em:%d/%m/%Y}).",
                     [achado, info_servidor])


def verificar_log(ctx: Contexto) -> dict:
    """Uma rotina de fora do pacote, julgada pelo log que ela deixa.

    Parâmetros: `chave_config` (a configuração que guarda o caminho), `horas`,
    `padrao_ok` e `padrao_erro` (expressões procuradas nas últimas linhas).
    """
    p = ctx.parametros
    chave = p.get("chave_config") or SCH.CHAVE_CNIB_LOG
    caminho = ctx.config(chave).strip()
    nome = p.get("nome", "a rotina")
    if not caminho:
        return resultado(SCH.AVISO, f"O caminho do log de {nome} não está configurado — informe "
                         "em Automação → Configuração.", erro="caminho não configurado")
    try:
        alvo = arquivo_de_leitura_permitido(ctx, caminho, sufixos=SUFIXOS_DE_LOG)
    except ValueError as recusa:
        return resultado(SCH.AVISO, f"O caminho do log de {nome} não vale: {recusa}. Corrija em "
                         "Automação → Configuração.", erro="caminho fora das pastas permitidas")
    if not alvo.is_file():
        return _nao_mediu(nome, f"o log não existe ({alvo.name})")
    horas = int(p.get("horas", 26))
    idade = (ctx.agora.timestamp() - alvo.stat().st_mtime) / 3600
    with alvo.open("rb") as f:
        f.seek(max(0, alvo.stat().st_size - 64 * 1024))
        fim = f.read().decode("utf-8", "replace").splitlines()[-int(p.get("linhas", 40)):]
    texto = "\n".join(fim)
    achados = [{"horas_desde_a_ultima_escrita": round(idade, 1)}]
    if idade > horas:
        return resultado(SCH.ERRO, f"O log de {nome} não é escrito há {idade:.0f} h (limite {horas} h): "
                         "a rotina não está rodando.", achados)
    # Só a CONTAGEM vai para a tela (26/10/2026, M3): o texto do arquivo não sai daqui.
    if p.get("padrao_erro") and re.search(p["padrao_erro"], texto):
        bateram = sum(1 for linha in fim if re.search(p["padrao_erro"], linha))
        return resultado(SCH.ERRO, f"A última rodada de {nome} registrou erro no log.", achados,
                         detalhe_tecnico=f"{bateram} linha(s) das últimas {len(fim)} do log bateram com o "
                                         f"padrão de erro. Abra o log na máquina do servidor para ler.")
    if p.get("padrao_ok") and not re.search(p["padrao_ok"], texto):
        return resultado(SCH.AVISO, f"A última rodada de {nome} não registrou o fim esperado.", achados,
                         detalhe_tecnico=f"Nenhuma das últimas {len(fim)} linhas do log bateu com o padrão "
                                         f"de fim. Abra o log na máquina do servidor para ler.")
    return resultado(SCH.OK, f"{nome[:1].upper() + nome[1:]}: rodou há {idade:.0f} h e terminou bem.", achados)


def verificar_disco(ctx: Contexto) -> dict:
    """Espaço livre: menos de 20 GB pede atenção, menos de 5 GB é crítico."""
    p = ctx.parametros
    alvo = Path(p.get("caminho") or ctx.pasta_dados)
    try:
        livre = shutil.disk_usage(alvo).free / 1024 ** 3
    except OSError as erro:
        return _nao_mediu("o espaço do disco", erro)
    aviso, critico = float(p.get("aviso_gb", 20)), float(p.get("critico_gb", 5))
    achados = [{"livre_gb": round(livre, 1), "aviso_gb": aviso, "critico_gb": critico}]
    if livre < critico:
        return resultado(SCH.ERRO, f"Disco com {livre:.1f} GB livres — CRÍTICO (menos de {critico:.0f} GB). "
                         "O backup e o banco podem parar.", achados)
    if livre < aviso:
        return resultado(SCH.AVISO, f"Disco com {livre:.1f} GB livres (menos de {aviso:.0f} GB).", achados)
    return resultado(SCH.OK, f"Disco com {livre:.1f} GB livres.", achados)


def verificar_selador(ctx: Contexto) -> dict:
    """O selador responde, e é a mesma máquina conferida? Não pede token, não sela."""
    import selador_cliente as SCL
    import selador_config as SC
    with ctx.db.connect() as con:
        estado = SC.situacao(con, ctx.pasta_dados)
        fixado = SCL.certificado_fixado(con)
    if estado.get("faltas"):
        return resultado(SCH.AVISO, "O selador não está configurado: " + " ".join(estado["faltas"]),
                         erro="selador não configurado")
    try:
        visto = SCL.espiar_certificado(estado["base_em_uso"], int(ctx.parametros.get("prazo", 20)))
    except SCL.SeladorIndisponivel as erro:
        return resultado(SCH.ERRO, f"O selador não respondeu: {erro}"[:600], erro=str(erro)[:500])
    if not fixado:
        return resultado(SCH.AVISO, "O selador respondeu, mas o certificado dele ainda não foi "
                         "conferido e fixado (Administrativo → Selador).")
    if fixado != visto.sha256:
        return resultado(SCH.ERRO, "O certificado do selador MUDOU desde a conferência — o sistema "
                         "não sela até alguém conferir de novo.", erro="certificado mudou")
    return resultado(SCH.OK, "O selador respondeu, com o certificado conferido.")


def verificar_validade_do_cofre(ctx: Contexto) -> dict:
    """As credenciais do cofre com validade: avisa `dias_antes` (90) dias antes de vencer.

    Lê só os metadados — funciona com o cofre trancado. O certificado do banco
    vale um ano; o aviso de 90 dias dá tempo de pedir o novo.
    """
    import automacao_cofre as COFRE
    dias_antes = int(ctx.parametros.get("dias_antes", 90))
    itens = [i for i in COFRE.listar(caminho=COFRE.caminho_do_cofre(ctx.pasta_dados)) if i.get("validade")]
    vencidas = [i for i in itens if i["dias_para_vencer"] is not None and i["dias_para_vencer"] < 0]
    perto = [i for i in itens if i["dias_para_vencer"] is not None and 0 <= i["dias_para_vencer"] <= dias_antes]
    achados = [{"nome": i["nome"], "validade": i["validade"], "dias": i["dias_para_vencer"]} for i in vencidas + perto]
    if vencidas:
        return resultado(SCH.ERRO, "Cofre: " + ", ".join(f"«{i['nome']}» venceu em {i['validade']}" for i in vencidas)
                         + ". Troque a credencial em Automação → Cofre.", achados)
    if perto:
        return resultado(SCH.AVISO, "Cofre: " + ", ".join(f"«{i['nome']}» vence em {i['dias_para_vencer']} dias "
                                                          f"({i['validade']})" for i in perto)
                         + ". Peça a nova antes do vencimento.", achados)
    return resultado(SCH.OK, f"Cofre: nenhuma credencial vence nos próximos {dias_antes} dias "
                     f"({len(itens)} com validade cadastrada).", achados)


# ------------------------------------------------------------------ as rotinas que já existiam


def rodar_conferencia_diaria(ctx: Contexto) -> dict:
    """A conferência diária do gestor (`gestor_rotina.rodada_diaria`), pelo despachante."""
    import gestor_rotina
    linhas: list[str] = []
    pasta_rel = ctx.parametros.get("pasta_relatorio")
    codigo = gestor_rotina.rodada_diaria(
        Path(ctx.db.db_path), ctx.pasta_dados,
        (ctx.pasta_dados / pasta_rel) if pasta_rel else None,
        hoje=ctx.hoje, escrever=lambda t: linhas.append(str(t)))
    fim = "\n".join(linhas)[-3000:]
    if codigo != 0:
        return resultado(SCH.ERRO, f"A conferência diária terminou com o código {codigo}.",
                         erro=(linhas[-1] if linhas else "sem saída")[:500], detalhe_tecnico=fim)
    return resultado(SCH.OK, "A conferência diária rodou: " + " · ".join(l.strip() for l in linhas[-4:])[:800],
                     acoes=[{"acao": "rodou a conferência diária do gestor"}], detalhe_tecnico=fim)


def rodar_compliance(ctx: Contexto) -> dict:
    """A rodada do compliance (`compliance.rodar`), pelo despachante."""
    import compliance as CP
    try:
        versao = (ctx.raiz / "VERSAO.txt").read_text(encoding="utf-8").strip()
    except OSError:
        versao = None
    pasta_rel = ctx.parametros.get("pasta_relatorio")
    with ctx.db.connect() as con:
        resumo = CP.rodar(con, CP.Contexto(con=con, agora=ctx.agora, pasta_dados=ctx.pasta_dados,
                                           versao_instalada=versao),
                          (ctx.pasta_dados / pasta_rel) if pasta_rel else None)
    # O RELATÓRIO VAI AO OFICIAL COMO AVISO, NÃO TAREFA (ordem do titular de
    # 04/12/2026, S012): a ação diz o aviso, e o motivo quando ele não saiu.
    achado = {k: resumo.get(k) for k in ("achados", "novos", "resolvidos", "criticos", "nao_mediu",
                                         "aviso", "aviso_recusado")}
    acoes = [{"acao": "rodou o compliance", "aviso": resumo.get("aviso"),
              "tarefas_canceladas": resumo.get("tarefas_canceladas") or []}]
    if resumo.get("criticos") or resumo.get("nao_mediu"):
        return resultado(SCH.AVISO, f"Compliance: {resumo.get('criticos')} crítico(s) e "
                         f"{resumo.get('nao_mediu')} regra(s) sem medir.", [achado], acoes)
    return resultado(SCH.OK, f"Compliance sem ponto crítico ({resumo.get('achados')} achado(s)).", [achado], acoes)


def rodar_censec_envio(ctx: Contexto) -> dict:
    """O envio automático à CENSEC (`censec_automatico.enviar`) — ESTE ENVIA."""
    import censec_automatico as AUTO
    from serventia import dados as dados_da_serventia
    cns = ctx.setting("ri_cns", "") or dados_da_serventia(ctx.db.get_settings)["ri_cns"]
    resultados = AUTO.enviar(ctx.db, ctx.hoje, cns=cns)
    falhas = [r for r in resultados if r.get("situacao") in ("FALHOU", "RECUSADA")]
    enviados = [r for r in resultados if r.get("situacao") not in ("FALHOU", "RECUSADA", "NADA_A_ENVIAR",
                                                                  AUTO.DESLIGADO)]
    resumo = [{k: r.get(k) for k in ("ano", "mes", "quinzena", "situacao", "motivo")} for r in resultados]
    acoes = [{"acao": "enviou à CENSEC", **{k: r.get(k) for k in ("ano", "mes", "quinzena", "situacao")}}
             for r in enviados]
    if any(r.get("situacao") == AUTO.DESLIGADO for r in resultados):
        return resultado(SCH.AVISO, "O envio automático à CENSEC está desligado nas configurações.", resumo)
    if falhas:
        return resultado(SCH.ERRO, f"CENSEC: {len(falhas)} quinzena(s) falharam no envio.", resumo, acoes)
    return resultado(SCH.OK, f"CENSEC: {len(enviados)} quinzena(s) enviada(s), nenhuma falha.", resumo, acoes)


# ------------------------------------------------------------------ o agente de IA


def rodar_agente(ctx: Contexto) -> dict:
    """O processo do tipo AGENTE_IA: o pedido vai ao agente do sistema.

    `pode_agir` desligado → o agente roda SÓ LENDO (as ferramentas de escrita
    nem são oferecidas) e propõe; ligado → ele escreve sem esperar o clique, e
    tudo o que mudou vem para o relatório. **Nenhum segredo do cofre vai ao
    modelo**: processo de IA não pode ter credencial (`automacao.salvar`).
    """
    import agente as AGT
    import agente_schema as AGS
    pedido = str(ctx.processo.get("alvo") or "").strip()
    if not pedido:
        return resultado(SCH.ERRO, "O processo de IA não tem pedido escrito.")
    try:
        with AGS.escrita_do_processo(ligada=ctx.pode_agir, sem_confirmacao=ctx.pode_agir):
            retrato = AGT.pedir(ctx.db, pedido=pedido, pasta_de_dados=ctx.pasta_dados, raiz=ctx.raiz,
                                agora=lambda: datetime.now().isoformat(timespec="seconds"),
                                usuario="automacao", onde=f"automação: {ctx.processo.get('codigo')}")
    except AGT.AgenteRecusado as erro:
        return resultado(SCH.AVISO, f"O agente não rodou: {erro}"[:600], erro=str(erro)[:500])
    sessao = retrato.get("sessao") or {}
    textos = [p for p in retrato.get("passos") or [] if p.get("tipo") == AGS.TEXTO]
    relato = (textos[-1].get("conteudo") if textos else "") or "(o agente não escreveu conclusão)"
    acoes = [{"acao": "mudança do agente", "ferramenta": m.get("ferramenta"), "alvo": m.get("alvo"),
              "situacao": m.get("situacao"), "reversivel": bool(m.get("reversivel"))}
             for m in retrato.get("mudancas") or []]
    achados = [{"sessao_do_agente": sessao.get("id"), "estado": sessao.get("estado"),
                "pode_agir": ctx.pode_agir, "turnos": sessao.get("turnos")}]
    estado = sessao.get("estado")
    situacao = {AGS.CONCLUIDA: SCH.OK, AGS.LIMITE: SCH.AVISO}.get(estado, SCH.ERRO)
    return resultado(situacao, relato[:3500], achados, acoes,
                     erro=(sessao.get("erro") or None) if situacao == SCH.ERRO else None)


# ------------------------------------------------------------------ o catálogo

#: As verificações que a tela oferece. O nome é o que vai em `alvo`.
CATALOGO: dict[str, Any] = {
    "automacao_processos:verificar_cra": verificar_cra,
    "automacao_processos:verificar_roteiro_do_protesto": verificar_roteiro_do_protesto,
    "automacao_processos:verificar_cenprot": verificar_cenprot,
    "automacao_processos:verificar_conferencia_cenprot": verificar_conferencia_cenprot,
    "automacao_processos:verificar_onr_fila": verificar_onr_fila,
    "automacao_processos:verificar_wsoficio": verificar_wsoficio,
    "automacao_processos:verificar_constrijud": verificar_constrijud,
    "automacao_processos:verificar_onr_acompanhamento": verificar_onr_acompanhamento,
    "automacao_processos:verificar_cnib": verificar_cnib,
    "automacao_processos:verificar_sirc": verificar_sirc,
    "automacao_processos:verificar_crc": verificar_crc,
    "automacao_processos:verificar_malote": verificar_malote,
    "automacao_processos:verificar_censec": verificar_censec,
    "automacao_processos:verificar_backup": verificar_backup,
    "automacao_processos:verificar_log": verificar_log,
    "automacao_processos:verificar_disco": verificar_disco,
    "automacao_processos:verificar_selador": verificar_selador,
    "automacao_processos:verificar_validade_do_cofre": verificar_validade_do_cofre,
    "automacao_processos:rodar_conferencia_diaria": rodar_conferencia_diaria,
    "automacao_processos:rodar_compliance": rodar_compliance,
    "automacao_processos:rodar_censec_envio": rodar_censec_envio,
}

_UTEIS = [0, 1, 2, 3, 4]
_TODOS = [0, 1, 2, 3, 4, 5, 6]

#: OS PROCESSOS DE FÁBRICA — todos nascem DESLIGADOS, e quem liga é o oficial.
#: As rotinas que já têm tarefa própria no Agendador (gestor, compliance,
#: CENSEC) entram aqui para poderem ser movidas depois; ligar as duas ao mesmo
#: tempo faria a rotina rodar duas vezes.
SEMENTES: tuple[dict, ...] = (
    {"codigo": "PROTESTO_CRA", "nome": "CRA — a remessa do dia foi baixada?", "setor": "PROTESTO",
     "alvo": "automacao_processos:verificar_cra", "robo_oficial": "PROTESTO", "timeout_s": 120,
     "agenda": {"dias": _UTEIS, "horarios": ["11:30", "14:10"]},
     "descricao": "Às 11:30 e 14:10 (os prazos da CRA): confere a ligação com a CRA, se alguém "
                  "consultou a remessa hoje, se toda remessa baixada foi RECEBIDA no sistema "
                  "(a cópia salva contra o banco) e se algum ato ficou sem arquivo "
                  "aceito depois das 11:30 do dia útil seguinte ou alguma confirmação depois "
                  "das 14:10. Não baixa nem envia nada sozinho."},
    # O ROTEIRO DO DIA COBRADO PELO SISTEMA (PR012, PR2, 02/12/2026). Os
    # horários são os do papel: abertura, antes do prazo das 11:30 da CRA,
    # depois do almoço e antes de fechar. Só lê o banco.
    {"codigo": "PROTESTO_ROTEIRO", "nome": "Protesto — o roteiro do dia está em dia?",
     "setor": "PROTESTO", "alvo": "automacao_processos:verificar_roteiro_do_protesto",
     "robo_oficial": "PROTESTO", "timeout_s": 120,
     "agenda": {"dias": _UTEIS, "horarios": ["08:00", "10:30", "13:30", "17:00"]},
     "descricao": "Às 08:00, 10:30, 13:30 e 17:00: a mesma conta da tela Protesto → Roteiro do "
                  "dia (remessa, retorno, CENPROT, repasse, edital, encerramento). O que passou "
                  "da hora vira aviso; o que ainda está no prazo só se conta. O que «CRA — a "
                  "remessa do dia» já cobra não entra de novo. Só lê o banco; não fala com "
                  "nenhuma Central."},
    {"codigo": "PROTESTO_CENPROT", "nome": "CENPROT — pedidos de protesto pendentes", "setor": "PROTESTO",
     "alvo": "automacao_processos:verificar_cenprot", "robo_oficial": "PROTESTO", "timeout_s": 180,
     "agenda": {"dias": _UTEIS, "intervalo_min": 60, "janela": ["08:00", "17:00"]},
     "descricao": "De hora em hora: pedidos que chegaram na CENPROT e ainda não foram baixados, e os "
                  "que esperam resposta. Com «pode agir», baixa os de hoje para o sistema."},
    # A CONFERÊNCIA CENPROT × SISTEMA TODA MANHÃ — decisão do oficial, 29/10/2026.
    # O horário proposto é 08:15 (antes do balcão abrir os protestos do dia);
    # muda-se na agenda do processo, sem versão nova.
    {"codigo": "PROTESTO_CONFERENCIA_CENPROT", "nome": "CENPROT × sistema — a conferência do dia",
     "setor": "PROTESTO", "alvo": "automacao_processos:verificar_conferencia_cenprot",
     "robo_oficial": "PROTESTO", "timeout_s": 1200,
     "agenda": {"dias": _UTEIS, "horarios": ["08:15"]},
     "descricao": "Às 08:15 (horário proposto; mude na agenda): com «pode agir», pergunta à CENPROT "
                  "a situação de cada pedido de protesto e grava a conferência do dia; sem, lê a "
                  "última. NUNCA grava nada na CENPROT. O relato vai em números; os títulos estão "
                  "em Protesto → Conferência CENPROT × sistema."},
    {"codigo": "RI_ONR_FILA", "nome": "ONR — fila dos envios", "setor": "RI",
     "alvo": "automacao_processos:verificar_onr_fila", "robo_oficial": "CARGAS_RI", "timeout_s": 180,
     "agenda": {"dias": _UTEIS, "horarios": ["09:00", "15:00"]},
     "descricao": "Envios ao ONR recusados ou sem resposta. Com «pode agir», confere a fila e atualiza "
                  "a situação dos envios."},
    {"codigo": "RI_WSOFICIO", "nome": "WSOfício — ofícios e penhoras", "setor": "RI",
     "alvo": "automacao_processos:verificar_wsoficio", "robo_oficial": "RI", "timeout_s": 300,
     "parametros": {"dias": 7}, "agenda": {"dias": _UTEIS, "horarios": ["08:30", "13:30"]},
     "descricao": "Entra no Ofício Eletrônico e conta os ofícios e penhoras dos últimos dias; avisa "
                  "quando chegou coisa nova. Usa o certificado configurado no WSOfício."},
    # «Conferir o Constrijud» (ROT-RI-04) — A008, 26/11/2026. O CNN 320-AB pede
    # a abertura, o encerramento e no máximo 2 horas entre uma e outra; a
    # leitura do e-Protocolo (15 min, das 8h às 18h) é a que fala com o ONR, e
    # cada horário daqui confere que ela leu nas 2 horas anteriores — às 08:30
    # isso só fecha com a leitura da abertura, e às 18:15 com a do fim.
    {"codigo": "RI_CONSTRIJUD", "nome": "Constrijud — ordem de constrição a prenotar", "setor": "RI",
     "alvo": "automacao_processos:verificar_constrijud", "robo_oficial": "RI", "timeout_s": 60,
     "parametros": {"minutos_sem_leitura": CONSTRIJUD_MINUTOS_SEM_LEITURA},
     "agenda": {"dias": _UTEIS, "horarios": ["08:30", "10:30", "12:30", "14:30", "16:30", "18:15"]},
     "descricao": "Na abertura, a cada 2 horas e no encerramento (CNN 320-AB): confere que a leitura "
                  "do e-Protocolo do ONR — por onde chegam as ordens do Constrijud — rodou nas 2 "
                  "horas anteriores (senão, ERRO e faixa para a TI, o gestor e o administrador), e "
                  "abre tarefa do RI enquanto houver ordem de constrição esperando prenotação. Não "
                  "sai à rede: lê o que a leitura do e-Protocolo gravou. Não prenota nada."},
    # O ACOMPANHAMENTO REGISTRAL DO ONR (A008, 26/11/2026). Nasce DESLIGADO e
    # sem «pode agir», como todos; os horários são a proposta (início, meio e
    # fim do expediente). Os avisos de trabalho vão ao responsável do ONR que
    # a A005 tornou configurável (`onr_pedidos_responsavel_id`), senão ao do
    # setor RI, senão ao de sempre.
    {"codigo": "RI_ONR_ACOMPANHAMENTO", "nome": "ONR — andamento dos títulos (Acompanhamento Registral)",
     "setor": "RI", "alvo": "automacao_processos:verificar_onr_acompanhamento",
     "robo_oficial": "RI", "timeout_s": 600,
     "parametros": {"carencia_horas": 2, "limite_por_rodada": 60, "hora_do_resumo": "17:30",
                    "responsavel_chave": "onr_pedidos_responsavel_id", "responsavel_setor": "RI"},
     "agenda": {"dias": _UTEIS, "horarios": ["08:30", "12:30", "17:30"]},
     "descricao": "Às 08:30, 12:30 e 17:30 (proposta; mude na agenda): com o envio ligado na tela "
                  "do acompanhamento e «pode agir», manda ao ONR o andamento dos títulos que está "
                  "há mais de 2 horas na fila — o ONR avisa o apresentante. A exigência só sobe "
                  "revisada; o que já estava na fila quando a rotina começou espera a liberação "
                  "do titular. Sem «pode agir», só mede e avisa."},
    {"codigo": "RI_CNIB", "nome": "CNIB — ordens sem decisão", "setor": "RI",
     "alvo": "automacao_processos:verificar_cnib", "robo_oficial": "RI", "timeout_s": 900,
     "agenda": {"dias": _UTEIS, "horarios": ["07:45"]},
     "descricao": "Caso novo da CNIB (fora dos já conhecidos na 1ª rodada) abre tarefa; com "
                  "«pode agir», prepara a minuta da averbação devida (documento da ordem = dono de "
                  "hoje). O resto fica como aviso na ficha da matrícula."},
    {"codigo": "RI_CNIB_MINUTAS", "nome": "CNIB — minutas diárias (rotina de fora)", "setor": "RI",
     "alvo": "automacao_processos:verificar_log", "robo_oficial": "RI", "timeout_s": 60,
     "parametros": {"chave_config": SCH.CHAVE_CNIB_LOG, "nome": "as minutas do CNIB", "horas": 26,
                    "padrao_ok": r"FEITO:", "padrao_erro": r"Traceback|ERRO:"},
     "agenda": {"dias": _UTEIS, "horarios": ["09:15"]},
     "descricao": "Lê o log da rotina de minutas do CNIB (que roda no Agendador, fora do pacote) e "
                  "diz se ela rodou e terminou bem."},
    {"codigo": "RCPN_SIRC", "nome": "SIRC — comunicações pendentes (1 dia útil)", "setor": "RCPN",
     "alvo": "automacao_processos:verificar_sirc", "robo_oficial": "CARGAS_RCPN", "timeout_s": 300,
     "agenda": {"dias": _UTEIS, "horarios": ["08:00", "16:00"]},
     "descricao": "O que o SIRC ainda não recebeu, medido pelo sistema; prazo de 1 dia útil."},
    {"codigo": "RCPN_CRC", "nome": "CRC — carga dos assentos recentes", "setor": "RCPN",
     "alvo": "automacao_processos:verificar_crc", "robo_oficial": "CARGAS_RCPN", "timeout_s": 300,
     "parametros": {"dias": 10}, "agenda": {"dias": _UTEIS, "horarios": ["08:10"]},
     "descricao": "Assentos lavrados nos últimos dias que ainda não foram à carga da CRC."},
    {"codigo": "CASA_MALOTE", "nome": "Malote Digital responde?", "setor": "GESTAO",
     "alvo": "automacao_processos:verificar_malote", "robo_oficial": "MALOTE", "timeout_s": 60,
     "agenda": {"dias": _UTEIS, "intervalo_min": 120, "janela": ["08:00", "18:00"]},
     "descricao": "Sonda a porta do Malote Digital, sem login nem senha."},
    {"codigo": "CASA_CENSEC", "nome": "CENSEC — situação do envio automático", "setor": "NOTAS",
     "alvo": "automacao_processos:verificar_censec", "robo_oficial": "NOTAS", "timeout_s": 300,
     "agenda": {"dias": _TODOS, "horarios": ["07:40"]},
     "descricao": "O envio automático da madrugada falhou? Há ato impedido ou quinzena vencendo?"},
    {"codigo": "CASA_BACKUP", "nome": "Backup da noite", "setor": "TI",
     "alvo": "automacao_processos:verificar_backup", "robo_oficial": "CASA", "timeout_s": 60,
     "parametros": {"horas": 26},
     "agenda": {"dias": _TODOS, "horarios": ["07:15"]},
     "descricao": "Lê o recibo que o Mac deixa no servidor (mac/RECIBO_DO_BACKUP.json, o backup que vale "
                  "desde 15/11/2026) e diz se o backup do banco terminou bem e há quanto tempo, e se houve "
                  "ensaio de restauração aprovado nos últimos 8 dias. O "
                  "ESTADO_DO_BACKUP.json do servidor vai junto só como informação."},
    {"codigo": "CASA_DISCO", "nome": "Espaço livre no disco", "setor": "TI",
     "alvo": "automacao_processos:verificar_disco", "robo_oficial": "CASA", "timeout_s": 30,
     "parametros": {"aviso_gb": 20, "critico_gb": 5},
     "agenda": {"dias": _TODOS, "intervalo_min": 60},
     "descricao": "Menos de 20 GB livres pede atenção; menos de 5 GB é crítico."},
    {"codigo": "CASA_SELADOR", "nome": "Selador responde?", "setor": "TI",
     "alvo": "automacao_processos:verificar_selador", "robo_oficial": "CASA", "timeout_s": 60,
     "agenda": {"dias": _UTEIS, "intervalo_min": 30, "janela": ["07:30", "18:00"]},
     "descricao": "O aparelho do selo responde e é a mesma máquina conferida. Não pede selo nem token."},
    {"codigo": "COFRE_VALIDADE", "nome": "Cofre — validade das credenciais", "setor": "TI",
     "alvo": "automacao_processos:verificar_validade_do_cofre", "robo_oficial": "CASA", "timeout_s": 30,
     "parametros": {"dias_antes": 90}, "agenda": {"dias": _TODOS, "horarios": ["07:20"]},
     "descricao": "Avisa 90 dias antes de vencer o certificado ou a chave guardada no cofre (o "
                  "certificado do banco vale um ano). Lê só os metadados: roda com o cofre trancado."},
    {"codigo": "ROTINA_CONFERENCIA_DIARIA", "nome": "Conferência diária do gestor (rotina)", "setor": "GESTAO",
     "alvo": "automacao_processos:rodar_conferencia_diaria", "robo_oficial": "GESTOR", "timeout_s": 1800,
     "agenda": {"dias": _TODOS, "horarios": ["07:30", "14:00", "14:30"]},
     "descricao": "A mesma rodada da tarefa «Conferência diária» do Agendador. NÃO ligue aqui enquanto "
                  "a tarefa do Agendador estiver ligada — rodaria duas vezes."},
    {"codigo": "ROTINA_COMPLIANCE", "nome": "Compliance (rotina)", "setor": "GESTAO",
     "alvo": "automacao_processos:rodar_compliance", "robo_oficial": "COMPLIANCE", "timeout_s": 1800,
     "agenda": {"dias": _TODOS, "horarios": ["08:00", "15:00"]},
     "descricao": "A mesma rodada da tarefa do compliance no Agendador. NÃO ligue aqui enquanto a "
                  "tarefa do Agendador estiver ligada."},
    {"codigo": "ROTINA_CENSEC_ENVIO", "nome": "Envio automático à CENSEC (rotina)", "setor": "NOTAS",
     "alvo": "automacao_processos:rodar_censec_envio", "robo_oficial": "NOTAS", "timeout_s": 1800,
     "agenda": {"dias": _TODOS, "horarios": ["02:00"]},
     "descricao": "ESTE ENVIA à CENSEC — o mesmo envio da tarefa «CENSEC-Envio» do Agendador. NÃO ligue "
                  "aqui enquanto a tarefa do Agendador estiver ligada."},
)


# -------------------------------------------- processos que outros módulos trazem

#: Módulos que trazem processos próprios para a central: cada um expõe
#: `CATALOGO`, uma lista de {codigo, nome, setor, funcao («modulo.funcao»),
#: e opcionalmente descricao, agenda, timeout_s e parametros}. O primeiro é o das despesas
#: e do Banco Inter (agente financeiro, 24/10/2026). O import é protegido:
#: o PR de um pode entrar antes do outro, e módulo ausente só não semeia.
#: O terceiro é o dos avisos de andamento ao cliente (26/10/2026), que traz
#: também os `parametros` de fábrica (os dias antes do vencimento). O quarto,
#: o do backup (26/10/2026): o pacote no horário e o teste de restauração
#: (`backup_automacao`) — que não substituem o `CASA_BACKUP` daqui, o leitor do
#: estado de uma rotina de backup que roda FORA do pacote.
#: Os dois últimos (27/10/2026, na instalação da VPS): o envio do portal do
#: cliente e a busca na caixa-postal do WhatsApp, que só aconteciam no botão.
#: E a relação da guia de repasse do Protesto (29/10/2026), que nasce sozinha
#: no dia do pagamento — a guia em si sai do portal da Central —, e o robô que
#: emite o boleto de repasse no portal da CRA (29/10/2026, ordem do oficial).
MODULOS_COM_PROCESSOS = ("despesas_automacao", "onr_certidoes_auto", "andamento_avisos",
                         "backup_automacao", "satisfacao_envio", "cobranca_automacao", "caixa_automacao",
                         "portal_cliente", "wa_puxar", "protesto_repasse_automacao",
                         "protesto_repasse_portal",
                         # o crédito dos PIX do Protesto no extrato (29/10/2026)
                         "protesto_pix",
                         # o robô do malote: a ciência diária das 8h (29/10/2026)
                         "malote_robo",
                         # Unidade Interligada e e-Óbito (31/10/2026)
                         "eprotocolo",
                         # as custas de retirada e cancelamento à CRA (18/11/2026)
                         "protesto_cra_custas",
                         # o aviso diário da NFS-e, só leitura (23/11/2026)
                         "nfse_aviso",
                         # a entrada do e-Protocolo do RI pelo ONR, só leitura (RI013 P1, 24/11/2026)
                         "onr_eprotocolo",
                         # os avisos dos pedidos do ONR parados à escrevente (A005, 26/11/2026)
                         "onr_pedidos_avisos",
                         # a e-Intimação do RI pelo ONR, só leitura (A005, 27/11/2026)
                         "onr_intimacoes",
                         # o termo do dia nos três Livros de Protocolo (01/12/2026)
                         "encerramento_automatico",
                         # o envio automático ao SIRC: só inclusão, nasce no piloto (A025, 30/11/2026)
                         "sirc_envio_auto",
                         # o robô da alteração do acervo no SIRC: só o CPF averbado
                         # do nascimento; nasce desligado e no piloto (T075-C, 14/12/2026)
                         "sirc_alteracao_auto",
                         # as desistências da CRA várias vezes por dia útil, sem
                         # esperar o clique; nasce sem «pode agir» (T040, 02/12/2026)
                         "protesto_desistencia_rotina",
                         # a remessa da CRA já baixada entra sozinha (PR012, 02/12/2026)
                         "protesto_remessa_automacao",
                         # o retorno à CRA dos atos selados, gerado e não
                         # enviado (PR012, fase 2, 04/12/2026)
                         "protesto_retorno_automacao",
                         # os avisos de intimação dos apontados limpos, emitidos
                         # e não impressos (PR012, fase 2, 04/12/2026)
                         "protesto_avisos_automacao",
                         # os cancelamentos (CP) e as autorizações (AC) da CRA,
                         # sem esperar o clique (PR012, fase 2, PR6, 04/12/2026)
                         "protesto_pedidos_rotina",
                         # o XML diário da CENPROT (P e D) gerado sem o clique;
                         # subir no portal segue com o escrevente (PR012, fase 2,
                         # 09/12/2026)
                         "protesto_xml_automacao",
                         # o instrumento dos protestos selados emitido sem o
                         # clique; assinar com o A3 segue com o titular (PR012,
                         # fase 2, 09/12/2026)
                         "protesto_instrumento_automacao",
                         # o arquivo de emolumentos à CENPROT pela API, sem o
                         # clique: o primeiro envio da fase 4 (PR012, 09/12/2026)
                         "protesto_emolumentos_automacao",
                         # o retorno que a automação gerou, enviado à CRA antes
                         # das 11h30; falha incerta não se repete (PR012, fase 4,
                         # 09/12/2026)
                         "protesto_retorno_envio_automacao",
                         # o protocolo do pedido de protesto devolvido à
                         # CENPROT sem o clique; só a pendência que ela decidiu
                         # (PR012, fase 4, 16/12/2026)
                         "protesto_cenprot_protocolo_automacao",
                         # o aviso não entregue mandado à Resolve, e a pergunta
                         # pelas que estão em curso (PR012, fase 4, 22/12/2026)
                         "protesto_resolve_automacao",
                         # a carta de anuência da CRA lida pela IA, em sombra:
                         # compara com o título e não muda nada (PR012, fase 3,
                         # 23/12/2026)
                         "protesto_ia_anuencia",
                         # o envio contínuo do CNM ao PGV-CNM da ONR; a carga
                         # inicial só por clique do titular (RI028, 14/12/2026)
                         "ri_pgv_cnm_envios")

#: A agenda sugerida por quem escreveu o processo, para quando o catálogo
#: dele não trouxer uma. O processo nasce DESLIGADO do mesmo jeito.
AGENDA_SUGERIDA = {
    "DESPESAS_PAGAR": {"dias": _UTEIS, "intervalo_min": 15, "janela": ["08:00", "17:00"]},
    "DESPESAS_CONCILIAR": {"dias": _UTEIS, "horarios": ["09:00", "16:00"]},
}


def _alvo_de(funcao: str) -> str:
    """«despesas_automacao.pagar» → «despesas_automacao:pagar», a forma do `alvo`."""
    funcao = str(funcao or "").strip()
    if ":" in funcao:
        return funcao
    modulo, _, nome = funcao.rpartition(".")
    return f"{modulo}:{nome}" if modulo else funcao


def sementes_de_outros_modulos() -> list[dict]:
    """As sementes que os módulos de `MODULOS_COM_PROCESSOS` declaram, se instalados."""
    import importlib
    saida: list[dict] = []
    for nome_modulo in MODULOS_COM_PROCESSOS:
        try:
            modulo = importlib.import_module(nome_modulo)
        except ImportError:
            continue
        for item in getattr(modulo, "CATALOGO", None) or ():
            codigo = str(item.get("codigo") or "").strip()
            alvo = _alvo_de(item.get("funcao") or item.get("alvo") or "")
            if not codigo or ":" not in alvo:
                continue
            saida.append({
                "codigo": codigo,
                "nome": item.get("nome") or codigo,
                "setor": item.get("setor") or "GESTAO",
                "alvo": alvo,
                "robo_oficial": str(item.get("robo_oficial") or "").strip() or None,
                "descricao": item.get("descricao") or f"Processo trazido por «{nome_modulo}».",
                "agenda": item.get("agenda") or AGENDA_SUGERIDA.get(codigo)
                          or {"dias": _UTEIS, "horarios": ["09:00"]},
                "timeout_s": int(item.get("timeout_s") or 600),
                # Os parâmetros de fábrica que o módulo declarar (26/10/2026, o
                # limite de idade do teste de restauração). Sem eles a semente
                # nascia com `{}` e o processo dependia só do padrão do código.
                "parametros": dict(item.get("parametros") or {}),
                # As agendas e descrições de fábrica que a de hoje substituiu
                # (RI013, 24/11/2026): `automacao.semear` troca só onde o
                # cadastro ainda está com uma delas — o que o oficial mexeu fica.
                "agendas_antigas": tuple(item.get("agendas_antigas") or ()),
                "descricoes_antigas": tuple(item.get("descricoes_antigas") or ()),
            })
    return saida


def todas_as_sementes() -> list[dict]:
    """As de fábrica mais as dos outros módulos, sem repetir código."""
    vistas = {s["codigo"] for s in SEMENTES}
    return list(SEMENTES) + [s for s in sementes_de_outros_modulos() if s["codigo"] not in vistas]


#: Robôs que não estão no quadro antigo (`oficial_robos.ROBOS`): a casa (backup,
#: disco, selador, cofre), o malote e o atendimento. Bater ponto neles não pinta
#: um dos doze como parado.
_ROBOS_DA_CENTRAL = {
    "CASA": "Casa",
    "MALOTE": "Malote",
    "ATENDIMENTO": "Atendimento",
}

_mapa_de_fabrica: dict[str, str] | None = None


def _mapa_dos_robos_de_fabrica() -> dict[str, str]:
    global _mapa_de_fabrica
    if _mapa_de_fabrica is None:
        mapa = {}
        for s in todas_as_sementes():
            robo = str(s.get("robo_oficial") or "").strip()
            if robo:
                mapa[s["codigo"]] = robo
        _mapa_de_fabrica = mapa
    return _mapa_de_fabrica


def robo_de_fabrica(codigo: str) -> str | None:
    """O robô que a semente declara. None quando o processo não é de fábrica."""
    return _mapa_dos_robos_de_fabrica().get(str(codigo or ""))


def robo_que_responde(processo: dict | None) -> str | None:
    """O robô do processo: o que está gravado, senão o de fábrica.

    Vazio no cadastro não apaga o arranjo — volta o de fábrica. Quem quiser
    outro robô grava o código. Processo sem os dois não bate ponto.
    """
    marcado = str((processo or {}).get("robo_oficial") or "").strip()
    if marcado:
        return marcado
    return robo_de_fabrica(str((processo or {}).get("codigo") or ""))


def nome_do_robo(codigo: str | None) -> str:
    """O nome para gente. Código desconhecido aparece como está."""
    codigo = str(codigo or "").strip()
    if not codigo or codigo == "CASA":
        return _ROBOS_DA_CENTRAL["CASA"]
    if codigo in _ROBOS_DA_CENTRAL:
        return _ROBOS_DA_CENTRAL[codigo]
    import oficial_robos
    return oficial_robos.NOME_DO_ROBO.get(codigo, codigo)


def codigos_de_robo() -> tuple[str, ...]:
    """Os códigos que o cadastro aceita.

    O robô oficial mede os outros e não recebe processo: uma falha de rotina
    não pode pintá-lo de parado.
    """
    import oficial_robos
    codigos = [r["codigo"] for r in oficial_robos.ROBOS if r["codigo"] != "OFICIAL"]
    codigos.extend(_ROBOS_DA_CENTRAL)
    return tuple(codigos)


def robos_para_o_cadastro() -> list[dict]:
    """A lista fechada da tela, na ordem do quadro."""
    itens = [{"codigo": codigo, "nome": nome_do_robo(codigo)} for codigo in codigos_de_robo()]
    itens.sort(key=lambda item: ordem_do_robo(item["codigo"]))
    return itens


def ordem_do_robo(codigo: str | None) -> tuple:
    """A ordem do quadro antigo, e depois malote, atendimento e a casa."""
    import oficial_robos
    codigo = str(codigo or "").strip() or "CASA"
    quadro = [r["codigo"] for r in oficial_robos.ROBOS]
    extras = ("MALOTE", "ATENDIMENTO", "CASA")
    if codigo in quadro:
        return (0, quadro.index(codigo), "")
    if codigo in extras:
        return (1, extras.index(codigo), "")
    return (2, 0, nome_do_robo(codigo))
