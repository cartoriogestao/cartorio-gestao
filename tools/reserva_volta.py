"""DESLIGAR O MAC COMO PRINCIPAL: o que SÓ o Mac gravou vai ao Windows, e a réplica é refeita.

Pedido do oficial, 08/12/2026, no dia em que o Mac assumiu: um aplicativo para ligar e desligar
o servidor reserva como principal, e «o desligar precisa incluir a transmissão da cópia».

O QUE O PRIMEIRO DESLIGAR SUPUNHA, E NÃO ACONTECEU (08/12/2026)
    Que o Windows ficasse parado enquanto o Mac lançava. Naquele dia só a rede do Windows caiu: o
    banco seguiu no ar, a automação de lá gravou a tarde inteira, e um protocolo lançado no Mac
    foi lançado de novo no Windows. A volta foi feita à mão, e a correção (ordem do oficial,
    «Corrigir agora») é esta: a volta leva só o que é do Mac, linha a linha, e o resto fica.

AS TRÊS FOTOGRAFIAS
    MAC      o banco do Mac agora;
    WINDOWS  o banco do Windows agora (lido pela conexão da réplica, que só lê);
    MARCO    o Mac na hora em que assumiu (o pg_dump que o botão de ligar guardou), restaurado num
             banco temporário do Mac.

A DECISÃO, LINHA A LINHA (pela chave primária)
    - o Mac não mexeu (Mac igual ao marco): a linha é do Windows, fica como está lá;
    - o Mac mexeu e o Windows já tem igual: nada a fazer (uma volta repetida não duplica);
    - o Mac mexeu e o Windows não (Windows igual ao marco): vale a do Mac — levar, ou apagar;
    - os dois mexeram, cada um de um jeito: CONFLITO. Nada é gravado; a diferença vai para um
      arquivo, e quem decide é o oficial (foi o caso do protocolo refeito no Windows).
    Tabela sem chave primária vale pelo conjunto das linhas: troca inteira só se o Windows não
    mexeu nela; se os dois mexeram, conflito.

AS EXCEÇÕES
    - A AUDITORIA (`ID_NOVO`): a linha nova do Mac entra no Windows com id novo, e o gatilho de lá
      refaz o encadeamento (o hash de cada linha aponta para a anterior). O id do Mac colide com o
      que o Windows deu à própria auditoria naquela tarde. Auditoria alterada ou apagada no Mac é
      conflito: ela não muda.
    - NUNCA VÃO (`fora`): as configurações de pasta que o assumir apontou para o Mac
      (`archive_root` e as outras), porque o caminho é do Mac.
    - AS TABELAS DA AUTOMAÇÃO QUE OS DOIS GRAVAM (`SO_DO_WINDOWS`, `CONFLITO_FICA_NO_WINDOWS`,
      11/12/2026): o WhatsApp, a IA e os dois fatores ficam com o Windows; nas dispensas de aviso
      e nas tarefas, o conflito fica com o Windows. Não param a volta automática.
    - A NUMERAÇÃO PRÓPRIA (`NUMERACAO` e os índices únicos do Windows): linha levada cujo número
      (selo, recibo, número do protocolo) já exista no Windows em OUTRA linha para a volta. Dois
      atos com o mesmo selo não se resolvem sozinhos.

COMO GRAVA
    Um arquivo SQL, numa transação só, rodado NO WINDOWS pelo `psql` de lá, com o usuário do próprio
    sistema (`cg_sistema`) e o arquivo de senha do próprio serviço: a senha não sai do Windows, não
    passa por aqui e não vai a log. O arquivo vai por `scp` e é apagado lá ao fim.
    Condição do oficial (08/12/2026): cada linha só é gravada se, no Windows, ainda estiver como na
    prévia. O UPDATE e o DELETE levam a condição «hash igual ao da prévia»; o INSERT, «a chave não
    existe»; e cada um confere quantas linhas afetou. Não bateu: exceção, o Windows desfaz a
    transação inteira e a tela mostra quais linhas não estavam como na prévia. A numeração (selo,
    recibo, número) é conferida de novo dentro da transação, antes de qualquer escrita. A linha que
    já existe é ATUALIZADA (apagar e reinserir arrastaria, numa chave em cascata, as linhas
    filhas); a nova é inserida, as mães antes das filhas.

A ORDEM (`executar_desligar`)
    Sem `--gravar`, é só a PRÉVIA: confere, monta o marco, planeja, mostra o que levaria e apaga o
    marco. Nada é gravado em lado nenhum.
    Com `--gravar` (o «sim» na tela):
        1. confere o que dá sem mexer (o Mac principal, o marco, a leitura do Windows, o psql e o
           arquivo de senha de lá);
        2. o Mac fica somente leitura (reserva.env no modo reserva; o servidor reinicia);
        3. um pg_dump do Mac, e os arquivos novos separados numa pasta para o Windows;
        4. o marco e o plano, de novo (o Mac já não grava) — conflito ou número repetido para aqui;
        5. a gravação no Windows (uma transação, com as conferências);
        6. a conferência: cada linha levada está no Windows igual à do Mac;
        7. a réplica é refeita do zero (o Mac não tem o que o Windows gravou à tarde);
        8. o banco temporário é apagado.
    O Windows não é travado: ele continua atendendo, e a conferência dentro da transação é o que
    impede gravar por cima de quem lançou nele. Se parar depois do passo 2, o Mac fica só lendo e
    nada se perde: o botão de ligar devolve o lançamento a ele, e o desligar pode ser repetido.
"""
from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

FRASE = "DESLIGAR"
BANCO_DO_MARCO = "cg_volta_marco"

#: O mesmo formato de saída nos três bancos: o hash de uma linha tem de sair igual no Mac e no
#: Windows, e a data com fuso e o número com vírgula dependem da sessão.
FORMATO = ("SET TIME ZONE 'UTC'", "SET DateStyle = 'ISO, YMD'", "SET IntervalStyle = 'postgres'",
           "SET extra_float_digits = 1", "SET bytea_output = 'hex'")

#: Tabelas em que a linha nova do Mac entra com id novo, e as colunas que o Windows refaz.
ID_NOVO = {"audit_logs": ("id", "hash_anterior", "hash_linha", "hash_versao")}

#: Numeração própria: coluna que não pode repetir no Windows em outra linha (além dos índices
#: únicos de lá). Vazio não conta.
NUMERACAO = ("selo", "recibo_id", "numero", "numero_selo", "codigo_selo")

#: TABELAS DA AUTOMAÇÃO QUE OS DOIS SERVIDORES GRAVAM (regra do oficial, 11/12/2026: «a
#: sincronização do que foi feito no reserva para o principal precisa ser automática»).
#: Naquele dia o Windows voltou com o Mac ainda principal, e os dois puxaram as mesmas mensagens
#: do WhatsApp, cada um com o seu número: todo o WhatsApp deu conflito e a volta parou.
#:   - só do Windows: o que o Mac mexeu nelas não vai. O WhatsApp é puxado de novo pelo vigia de
#:     lá, a contagem da IA é só contagem, o código de dois fatores vence em minutos;
#:   - conflito fica com o Windows: o que só o Mac mexeu vai; a linha que os dois mexeram fica
#:     como está no Windows (dispensa de aviso do dia, tarefa).
#: Nas outras tabelas (os atos, o caixa, os envios), conflito continua parando a volta.
SO_DO_WINDOWS = ("dois_fatores",)
SO_DO_WINDOWS_PREFIXOS = ("wa_", "ia_")
CONFLITO_FICA_NO_WINDOWS = ("nu_aviso_dispensa", "tasks")

#: A volta automática (`reserva.py volta-automatica`, pela sincronia de 5 em 5 minutos): o
#: Windows tem de responder sem falha por este tempo antes de o Mac devolver o lançamento.
ESPERA_DO_WINDOWS_S = 10 * 60

#: Quem grava no Windows, quando a variável não diz outro.
USUARIO_DA_VOLTA = "cg_sistema"


# ------------------------------------------------------------------ o plano (sem banco)

@dataclass(frozen=True)
class Tabela:
    nome: str
    colunas: tuple[str, ...]   # em ordem de nome, sem as geradas: a ordem física pode diferir
    # A chave primária (vazia: a tabela vale pelo conjunto das linhas). Fora da comparação: o marco
    # é restaurado sem as constraints (é só para ler); a do Mac e a do Windows são conferidas à parte.
    chave: tuple[str, ...] = field(default=(), compare=False)
    #: Sem chave, apagar só passa com REPLICA IDENTITY FULL (a publicação publica o DELETE).
    apaga_sem_chave: bool = field(default=True, compare=False)


@dataclass
class Plano:
    tabela: str
    levar: list = field(default_factory=list)      # inserir ou atualizar com a linha do Mac
    apagar: list = field(default_factory=list)
    id_novo: list = field(default_factory=list)    # entram com id novo (ID_NOVO)
    iguais: list = field(default_factory=list)     # o Mac mexeu e o Windows já tem igual
    fora: list = field(default_factory=list)       # o Mac mexeu, mas não vai (o caminho do Mac)
    do_windows: list = field(default_factory=list)  # o Mac mexeu, mas vale a do Windows (a regra)
    trocar_tudo: bool = False
    conflitos: list = field(default_factory=list)
    #: Os grupos de colunas de numeração própria da tabela (conferidos de novo na transação).
    numeracao: list = field(default_factory=list)

    @property
    def mexe(self) -> bool:
        return bool(self.apagar or self.levar or self.id_novo or self.trocar_tudo)


def decidir_por_chave(tabela: str, mac: dict, windows: dict, marco: dict, *,
                      id_novo: bool = False, fora=()) -> Plano:
    """{chave: hash da linha} nos três. Ausente = a linha não existe ali. Só olha o que o Mac
    mexeu desde o marco: o que só o Windows mexeu é do Windows."""
    plano = Plano(tabela)
    fora = set(fora)
    for chave in sorted(set(mac) | set(marco), key=repr):
        m, s = mac.get(chave), marco.get(chave)
        if m == s:
            continue
        if chave in fora:
            plano.fora.append(chave)
            continue
        w = windows.get(chave)
        if id_novo:
            # a nova entra com id novo; a que mudou ou sumiu no Mac não se conserta por cima
            (plano.id_novo if s is None else plano.conflitos).append(chave)
        elif w == m:
            plano.iguais.append(chave)
        elif w == s:
            (plano.apagar if m is None else plano.levar).append(chave)
        else:
            plano.conflitos.append(chave)
    return plano


def so_do_windows(tabela: str) -> bool:
    return tabela in SO_DO_WINDOWS or tabela.startswith(SO_DO_WINDOWS_PREFIXOS)


def aplicar_regras(plano: Plano) -> Plano:
    """As tabelas da automação que os dois gravam (SO_DO_WINDOWS, CONFLITO_FICA_NO_WINDOWS)."""
    if so_do_windows(plano.tabela):
        plano.do_windows.extend(plano.levar + plano.apagar + plano.id_novo + plano.conflitos)
        if plano.trocar_tudo:
            plano.do_windows.append("(a tabela inteira)")
        plano.levar, plano.apagar, plano.id_novo, plano.conflitos = [], [], [], []
        plano.trocar_tudo = False
    elif plano.tabela in CONFLITO_FICA_NO_WINDOWS and plano.conflitos:
        plano.do_windows.extend(plano.conflitos)
        plano.conflitos = []
    return plano


def windows_de_volta(estado: Path, responde: bool, agora: float,
                     espera: float = ESPERA_DO_WINDOWS_S) -> bool:
    """O Windows voltou de vez? `estado` guarda desde quando ele responde sem falha; uma falha
    zera a conta. Só depois de `espera` segundos seguidos a volta automática começa."""
    if not responde:
        estado.unlink(missing_ok=True)
        return False
    try:
        desde = float(estado.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        desde = agora
        estado.write_text(f"{agora}\n", encoding="utf-8")
    return agora - desde >= espera


def separar_ja_levadas(novas: dict, windows: Counter) -> tuple[list, list]:
    """Linhas de id novo: {chave no Mac: hash sem as colunas refeitas} contra o mesmo hash das
    linhas do Windows. A que o Windows já tem (de uma volta anterior) não vai de novo."""
    sobra = Counter(windows)
    levar, iguais = [], []
    for chave in sorted(novas, key=repr):
        if sobra[novas[chave]] > 0:
            sobra[novas[chave]] -= 1
            iguais.append(chave)
        else:
            levar.append(chave)
    return levar, iguais


def decidir_sem_chave(tabela: str, mac: Counter, windows: Counter, marco: Counter) -> Plano:
    """Tabela sem chave primária: vale o conjunto das linhas (com repetição)."""
    plano = Plano(tabela)
    if mac == marco or mac == windows:
        return plano
    if windows == marco:
        plano.trocar_tudo = True
    else:
        plano.conflitos.append("o Mac e o Windows mudaram esta tabela (sem chave) depois da queda")
    return plano


def diferenca_de_estrutura(mac: dict[str, Tabela], windows: dict[str, Tabela],
                           marco: dict[str, Tabela]) -> list[str]:
    """Tabela ou coluna que não é igual nos três: a volta não adivinha, para antes."""
    falhas = []
    for nome in sorted(set(mac) | set(windows) | set(marco)):
        a, b, c = mac.get(nome), windows.get(nome), marco.get(nome)
        if a is None or b is None or c is None:
            onde = [q for q, t in (("Mac", a), ("Windows", b), ("marco", c)) if t is None]
            falhas.append(f"{nome}: falta no {', '.join(onde)}")
        elif not (a == b == c):
            falhas.append(f"{nome}: as colunas não são as mesmas")
        elif a.chave != b.chave:
            falhas.append(f"{nome}: a chave primária não é a mesma no Mac e no Windows")
    return falhas


def ordem_das_tabelas(nomes, maes: dict[str, set]) -> list[str]:
    """As mães antes das filhas (chave estrangeira), para inserir sem a réplica desligar as
    chaves; empate e ciclo em ordem de nome."""
    nomes = sorted(set(nomes))
    faltam = {n: {m for m in maes.get(n, ()) if m in nomes and m != n} for n in nomes}
    ordem = []
    while faltam:
        prontas = sorted(n for n, ms in faltam.items() if not ms)
        if not prontas:                      # ciclo: segue pela ordem de nome
            prontas = [sorted(faltam)[0]]
        for n in prontas:
            ordem.append(n)
            faltam.pop(n)
        for ms in faltam.values():
            ms.difference_update(prontas)
    return ordem


def chave_de_texto(*valores) -> str:
    """A chave como o `ROW(...)::text` do PostgreSQL a escreve, para valores simples."""
    return "(" + ",".join(str(v) for v in valores) + ")"


def resumo_do_plano(planos: list[Plano]) -> list[str]:
    linhas = []
    for p in planos:
        partes = []
        for rotulo, lista in (("levar", p.levar), ("apagar", p.apagar), ("com id novo", p.id_novo),
                              ("já iguais no Windows", p.iguais), ("fora (caminho do Mac)", p.fora),
                              ("fica a do Windows (automação dos dois)", p.do_windows),
                              ("CONFLITO", p.conflitos)):
            if lista:
                partes.append(f"{rotulo} {len(lista)}")
        if p.trocar_tudo:
            partes.append("tabela inteira (sem chave)")
        if partes:
            linhas.append(f"{p.tabela}: " + ", ".join(partes))
    return linhas


# ------------------------------------------------------------------ o reserva.env

def env_de_reserva(texto: str) -> str:
    """O reserva.env do modo principal, de volta ao modo reserva (o inverso do emergencia.sh).

    Só a conexão do sistema (CG_PG_DSN) volta ao usuário que só lê: a CG_RESERVA_LOCAL_DSN é a das
    ferramentas, e continua com o dono.
    """
    saida = []
    for linha in texto.splitlines(keepends=True):
        if re.match(r"\s*(export\s+)?CG_MODO_RESERVA=", linha):
            fim = "\n" if linha.endswith("\n") else ""
            linha = re.sub(r"CG_MODO_RESERVA=.*", "CG_MODO_RESERVA=1", linha.rstrip("\n")) + fim
        elif re.match(r"\s*(export\s+)?CG_PG_DSN=", linha):
            linha = re.sub(r"\buser=cg(?![A-Za-z0-9_])", "user=cg_leitor", linha)
        saida.append(linha)
    return "".join(saida)


def modo_principal(texto: str) -> bool:
    """O reserva.env diz que este Mac grava?"""
    for linha in texto.splitlines():
        m = re.match(r"\s*(?:export\s+)?CG_MODO_RESERVA=\"?([^\"\s#]*)", linha)
        if m:
            return m.group(1) == "0"
    return False


# ------------------------------------------------------------------ a ordem

def executar_desligar(*, confirmacao: str, gravar: bool, conferir, montar_marco, planejar, mostrar,
                      apagar_marco, mac_so_le, despejar_mac, separar_arquivos, transmitir,
                      conferir_levadas, refazer_replica, limpar) -> int:
    """A ordem do desligar (ver o cabeçalho). Cada passo é uma função: o teste prova a ordem.

    Sai 0 pronto (ou prévia sem problema), 2 sem a frase ou sem condição de começar, 3 com
    conflito ou número repetido, 1 se a gravação ou a conferência depois dela não fechou.
    """
    if confirmacao != FRASE:
        print(f"para desligar, repita com --confirmo {FRASE}. Nada foi mexido.")
        return 2
    faltas = conferir()
    if faltas:
        print("PAROU antes de mexer em qualquer coisa:")
        for falta in faltas:
            print(f"  - {falta}")
        return 2
    if not gravar:
        montar_marco()
        planos, problemas = planejar()
        mostrar(planos, problemas)
        apagar_marco()
        if problemas:
            print("PRÉVIA: com os problemas acima, a volta não grava. Nada foi mexido.")
            return 3
        print("PRÉVIA: nada foi gravado. Para gravar no Windows, confirme com --gravar.")
        return 0
    mac_so_le()
    despejar_mac()
    separar_arquivos()
    montar_marco()
    planos, problemas = planejar()
    mostrar(planos, problemas)
    if problemas:
        print("PAROU: nada foi gravado no Windows. O Mac está só lendo e tem tudo.")
        print("Para o Mac voltar a lançar enquanto se decide: o botão de ligar.")
        return 3
    if transmitir(planos):
        print("PAROU: o Windows recusou a gravação e desfez tudo (o motivo está acima).")
        print("O Mac está só lendo e tem tudo. O desligar pode ser repetido.")
        return 1
    divergentes = conferir_levadas(planos)
    if divergentes:
        print("PAROU: depois da gravação, estas linhas não bateram no Windows:")
        for d in divergentes:
            print(f"  - {d}")
        return 1
    refazer_replica()
    limpar()
    return 0


# ------------------------------------------------------------------ os bancos

def abrir(dsn: str, *, autocommit: bool = True):
    import psycopg
    con = psycopg.connect(dsn, autocommit=autocommit, connect_timeout=15)
    with con.cursor() as c:
        for comando in FORMATO:
            c.execute(comando)
    if not autocommit:
        con.commit()
    return con


def tabelas(c, schema: str) -> dict[str, Tabela]:
    c.execute("""SELECT k.relname, a.attname
                   FROM pg_class k
                   JOIN pg_namespace n ON n.oid = k.relnamespace
                   JOIN pg_attribute a ON a.attrelid = k.oid
                  WHERE n.nspname = %s AND k.relkind = 'r' AND a.attnum > 0
                    AND NOT a.attisdropped AND a.attgenerated = ''
                  ORDER BY 1, 2""", (schema,))
    colunas: dict[str, list[str]] = {}
    for tabela, coluna in c.fetchall():
        colunas.setdefault(tabela, []).append(coluna)
    c.execute("""SELECT k.relname, a.attname
                   FROM pg_index i
                   JOIN pg_class k ON k.oid = i.indrelid
                   JOIN pg_namespace n ON n.oid = k.relnamespace
                   JOIN pg_attribute a ON a.attrelid = k.oid AND a.attnum = ANY(i.indkey)
                  WHERE n.nspname = %s AND i.indisprimary
                  ORDER BY 1, array_position(i.indkey::int2[], a.attnum)""", (schema,))
    chaves: dict[str, list[str]] = {}
    for tabela, coluna in c.fetchall():
        chaves.setdefault(tabela, []).append(coluna)
    c.execute("""SELECT k.relname, k.relreplident IN ('f', 'i') FROM pg_class k
                   JOIN pg_namespace n ON n.oid = k.relnamespace
                  WHERE n.nspname = %s AND k.relkind = 'r'""", (schema,))
    apaga = dict(c.fetchall())
    return {t: Tabela(t, tuple(cs), tuple(chaves.get(t, ())), bool(apaga.get(t)))
            for t, cs in colunas.items()}


def maes(c, schema: str) -> dict[str, set]:
    """{tabela: as tabelas a que ela aponta por chave estrangeira}."""
    c.execute("""SELECT f.relname, m.relname FROM pg_constraint k
                   JOIN pg_class f ON f.oid = k.conrelid
                   JOIN pg_class m ON m.oid = k.confrelid
                   JOIN pg_namespace n ON n.oid = f.relnamespace
                  WHERE k.contype = 'f' AND n.nspname = %s""", (schema,))
    saida: dict[str, set] = {}
    for filha, mae in c.fetchall():
        saida.setdefault(filha, set()).add(mae)
    return saida


def unicos(c, schema: str, tabela: str) -> list[tuple[str, ...]]:
    """Os índices únicos que não são a chave primária, pelas colunas."""
    c.execute("""SELECT array_agg(a.attname ORDER BY array_position(i.indkey::int2[], a.attnum))
                   FROM pg_index i
                   JOIN pg_class k ON k.oid = i.indrelid
                   JOIN pg_namespace n ON n.oid = k.relnamespace
                   JOIN pg_attribute a ON a.attrelid = k.oid AND a.attnum = ANY(i.indkey)
                  WHERE n.nspname = %s AND k.relname = %s AND i.indisunique AND NOT i.indisprimary
                    AND i.indexprs IS NULL AND i.indpred IS NULL
                  GROUP BY i.indexrelid""", (schema, tabela))
    return [tuple(r[0]) for r in c.fetchall()]


def _alvo(schema: str, tabela: str):
    from psycopg import sql as S
    return S.SQL("{}.{}").format(S.Identifier(schema), S.Identifier(tabela))


def _row(colunas) -> object:
    from psycopg import sql as S
    return S.SQL("ROW({})::text").format(
        S.SQL(", ").join(S.SQL("t.{}").format(S.Identifier(c)) for c in colunas))


def _hash_da_linha(tab: Tabela, sem=()):
    from psycopg import sql as S
    return S.SQL("md5({})").format(_row([c for c in tab.colunas if c not in sem]))


def resumo(c, schema: str, tab: Tabela) -> tuple[int, str]:
    """Quantas linhas e um hash do conjunto (ordenado pelo hash: não depende da ordem física)."""
    from psycopg import sql as S
    c.execute(S.SQL("SELECT count(*), md5(coalesce(string_agg(h, '' ORDER BY h), '')) "
                    "FROM (SELECT {} AS h FROM {} AS t) x").format(
        _hash_da_linha(tab), _alvo(schema, tab.nome)))
    n, h = c.fetchone()
    return int(n), h or ""


def linhas(c, schema: str, tab: Tabela, sem=()):
    from psycopg import sql as S
    if tab.chave:
        c.execute(S.SQL("SELECT {}, {} FROM {} AS t").format(
            _row(tab.chave), _hash_da_linha(tab, sem), _alvo(schema, tab.nome)))
        return dict(c.fetchall())
    c.execute(S.SQL("SELECT {} FROM {} AS t").format(_hash_da_linha(tab, sem), _alvo(schema, tab.nome)))
    return Counter(h for (h,) in c.fetchall())


def grupos_de_numeracao(cw, schema: str, tab: Tabela) -> list[tuple[str, ...]]:
    """As colunas que não podem repetir no Windows em outra linha: os índices únicos de lá e as da
    `NUMERACAO`; a chave primária não conta (é ela que separa a linha das outras)."""
    grupos = [g for g in unicos(cw, schema, tab.nome) if set(g) <= set(tab.colunas)]
    grupos += [(c,) for c in NUMERACAO if c in tab.colunas and (c,) not in grupos]
    return [g for g in grupos if not set(g) <= set(tab.chave)]


def colisoes_de_numeracao(cm, cw, schema: str, tab: Tabela, chaves: list, grupos=None) -> list[str]:
    """Linha levada cujo número (selo, recibo, número; ou um índice único) já está no Windows em
    OUTRA linha. Só lê. A transação da volta confere o mesmo de novo, na hora de gravar."""
    from psycopg import sql as S
    if not chaves or not tab.chave:
        return []
    if grupos is None:
        grupos = grupos_de_numeracao(cw, schema, tab)
    achadas = []
    for grupo in grupos:
        lista = S.SQL(", ").join(S.Identifier(c) for c in grupo)
        cm.execute(S.SQL("SELECT {}, {} FROM {} AS t WHERE {} = ANY(%s)").format(
            _row(tab.chave), lista, _alvo(schema, tab.nome), _row(tab.chave)), (list(chaves),))
        for chave, *valores in cm.fetchall():
            if any(v is None or (isinstance(v, str) and not v.strip()) for v in valores):
                continue
            cw.execute(S.SQL("SELECT {} FROM {} AS t WHERE ({}) = ({}) AND {} <> %s LIMIT 1").format(
                _row(tab.chave), _alvo(schema, tab.nome),
                S.SQL(", ").join(S.SQL("t.{}").format(S.Identifier(c)) for c in grupo),
                S.SQL(", ").join(S.Placeholder() for _ in grupo), _row(tab.chave)),
                (*valores, chave))
            outra = cw.fetchone()
            if outra:
                desc = ", ".join(f"{c}={v}" for c, v in zip(grupo, valores))
                achadas.append(f"número repetido em {tab.nome}: a linha {chave} do Mac tem {desc}, "
                               f"que o Windows já deu à linha {outra[0]}")
    return achadas


def planejar(cm, cw, cs, schema: str, *, fora: dict | None = None):
    """cm, cw, cs: cursores no Mac, no Windows e no marco. Só lê.

    Devolve (planos, problemas, tabelas, esperado): `esperado[tabela][chave]` é o hash que a linha
    tem de ter no Windows na hora de gravar (o do marco; None = não pode existir); na tabela sem
    chave, `"*"` é o hash do conjunto e `"#"` quantas linhas."""
    fora = fora or {}
    tm, tw, ts = tabelas(cm, schema), tabelas(cw, schema), tabelas(cs, schema)
    problemas = diferenca_de_estrutura(tm, tw, ts)
    if problemas:
        return [], [f"estrutura: {p}" for p in problemas], tm, {}
    planos, esperado = [], {}
    for nome in sorted(tm):
        tab = tm[nome]
        if resumo(cm, schema, tab) == resumo(cs, schema, tab):
            continue                                    # o Mac não mexeu nesta tabela
        mac, marco = linhas(cm, schema, tab), linhas(cs, schema, tab)
        if not tab.chave:
            plano = aplicar_regras(decidir_sem_chave(nome, mac, linhas(cw, schema, tab), marco))
            if plano.trocar_tudo and not tw[nome].apaga_sem_chave:
                problemas.append(f"{nome}: sem chave primária e sem REPLICA IDENTITY FULL no Windows: "
                                 "não dá para apagar as linhas de lá")
            n, h = resumo(cs, schema, tab)
            esperado[nome] = {"*": h, "#": n}
        else:
            refeitas = ID_NOVO.get(nome)
            plano = aplicar_regras(decidir_por_chave(nome, mac, linhas(cw, schema, tab), marco,
                                                     id_novo=bool(refeitas), fora=fora.get(nome, ())))
            if refeitas and plano.id_novo:
                novas = {k: h for k, h in linhas(cm, schema, tab, refeitas).items() if k in set(plano.id_novo)}
                plano.id_novo, ja = separar_ja_levadas(novas, Counter(linhas(cw, schema, tab, refeitas).values()))
                plano.iguais.extend(ja)
            esperado[nome] = {k: marco.get(k) for k in plano.levar + plano.apagar}
            if plano.levar:
                plano.numeracao = grupos_de_numeracao(cw, schema, tab)
                problemas.extend(colisoes_de_numeracao(cm, cw, schema, tab, plano.levar, plano.numeracao))
        if plano.conflitos:
            amostra = ", ".join(str(x) for x in plano.conflitos[:10])
            mais = f" (e mais {len(plano.conflitos) - 10})" if len(plano.conflitos) > 10 else ""
            problemas.append(f"conflito em {nome}: {amostra}{mais}")
        planos.append(plano)
    return planos, problemas, tm, esperado


# ------------------------------------------------------------------ o SQL que roda no Windows

LIMITE_DA_DIFERENCA = 20


def _lit(valor) -> str:
    if valor is None:
        return "NULL"
    return "'" + str(valor).replace("'", "''") + "'"


def _id(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def _bloco_de_escrita(nome: str, o_que: str, escrita: str, esperadas: int, diferenca: str) -> str:
    """Uma escrita (`... RETURNING <texto> AS chave`) que tem de afetar exatamente `esperadas`
    linhas. Se não afetar, a exceção desfaz a transação inteira e diz quais linhas não estavam
    como na prévia: `diferenca` é um SELECT de `linha`, e pode usar `feitas` (as chaves gravadas)."""
    aviso = (f"o Windows mudou {nome} depois da prévia ({o_que}: %s de %s linhas como na prévia): "
             f"%s. Nada foi gravado.")
    return (f"DO $w$ DECLARE n bigint; feitas text[]; dif text; BEGIN\n"
            f"  WITH w AS ({escrita}) SELECT count(*), coalesce(array_agg(chave), '{{}}') INTO n, feitas FROM w;\n"
            f"  IF n <> {int(esperadas)} THEN\n"
            f"    SELECT string_agg(linha, '; ') INTO dif FROM "
            f"(SELECT linha FROM ({diferenca}) d ORDER BY linha LIMIT {LIMITE_DA_DIFERENCA}) z;\n"
            f"    RAISE EXCEPTION '%', format({_lit(aviso)}, n, {int(esperadas)}, coalesce(dif, '?'));\n"
            f"  END IF;\nEND $w$;")


def _bloco_de_numeracao(nome: str, alvo: str, tmp: str, chave, grupo) -> str:
    """O número (selo, recibo, número; ou um índice único) de uma linha levada que o Windows já deu
    a OUTRA linha, conferido dentro da transação, antes de qualquer escrita. Vazio não conta."""
    def row(apelido, cols):
        return "ROW(" + ", ".join(f"{apelido}.{_id(c)}" for c in cols) + ")::text"
    iguais = " AND ".join(f"t.{_id(c)} = x.{_id(c)}" for c in grupo)
    cheios = " AND ".join(f"nullif(btrim(x.{_id(c)}::text), '') IS NOT NULL" for c in grupo)
    rotulo = ", ".join(grupo)
    valor = row("x", grupo) if len(grupo) > 1 else f"x.{_id(grupo[0])}::text"
    return (f"DO $n$ DECLARE dif text; BEGIN\n"
            f"  SELECT string_agg(linha, '; ') INTO dif FROM (SELECT format('a linha %s do Mac tem "
            f"{rotulo.replace(chr(39), chr(39) * 2)}=%s, que o Windows já deu à linha %s', {row('x', chave)}, "
            f"{valor}, {row('t', chave)}) AS linha FROM {tmp} x JOIN {alvo} t ON {iguais} "
            f"AND {row('t', chave)} <> {row('x', chave)} WHERE {cheios} ORDER BY 1 LIMIT {LIMITE_DA_DIFERENCA}) z;\n"
            f"  IF dif IS NOT NULL THEN RAISE EXCEPTION '%', "
            f"format('número repetido em %s: %s. Nada foi gravado.', {_lit(nome)}, dif); END IF;\n"
            f"END $n$;")


def sql_da_volta(planos: list[Plano], tabs: dict[str, Tabela], esperado: dict, dados: dict[str, str],
                 schema: str, ordem: list[str]) -> str:
    """O arquivo que o psql do Windows roda, numa transação só (condição do oficial, 08/12/2026):

    1. as linhas do Mac vão para tabelas temporárias, com o que a prévia viu no Windows de cada uma
       (`_esp_`: a chave, o hash e o que fazer);
    2. a numeração é conferida contra o Windows de agora, antes de qualquer escrita;
    3. UPDATE só na linha que ainda está como na prévia (o hash); INSERT só se a chave não existe;
       as mães antes das filhas; DELETE só da linha como na prévia, das filhas para as mães;
    4. cada escrita confere quantas linhas afetou: se não bater, exceção — o psql para, o Windows
       desfaz tudo, e a mensagem diz quais linhas não estavam como na prévia.

    `dados[tabela]` é o COPY (texto) das linhas do Mac que vão."""
    por_nome = {p.tabela: p for p in planos if p.mexe}
    sch = _id(schema)
    saida = ["\\set ON_ERROR_STOP on", "BEGIN;", "SET LOCAL lock_timeout = '30s';"]
    saida += [f.replace("SET ", "SET LOCAL ", 1) + ";" for f in FORMATO]

    def row(apelido, cols):
        return "ROW(" + ", ".join(f"{apelido}.{_id(c)}" for c in cols) + ")::text"

    def hash_(apelido, tab):
        return "md5(" + row(apelido, tab.colunas) + ")"

    def copiar(destino, tab, nome):
        saida.append(f"COPY {destino} ({', '.join(_id(c) for c in tab.colunas)}) FROM STDIN;")
        if dados.get(nome):
            saida.append(dados[nome].rstrip("\n"))
        saida.append("\\.")

    def nomes(nome):
        return f"{sch}.{_id(nome)}", _id(f"_volta_{nome}"), _id(f"_esp_{nome}")

    # 1. o que vai, e o que a prévia viu
    for nome in ordem:
        p, tab = por_nome.get(nome), tabs.get(nome)
        if not p:
            continue
        alvo, tmp, esp = nomes(nome)
        if p.trocar_tudo:
            # sem chave não há linha a condicionar: a tabela fica travada e tem de estar inteira
            # como na prévia
            saida.append(f"LOCK TABLE {alvo} IN SHARE ROW EXCLUSIVE MODE;")
            saida.append(
                f"DO $g$ BEGIN IF (SELECT md5(coalesce(string_agg(h, '' ORDER BY h), '')) FROM "
                f"(SELECT {hash_('t', tab)} AS h FROM {alvo} AS t) x) IS DISTINCT FROM "
                f"{_lit(esperado[nome]['*'])} THEN RAISE EXCEPTION "
                f"{_lit(f'o Windows mudou {nome} depois da prévia (a tabela sem chave). Nada foi gravado.')}; "
                f"END IF; END $g$;")
        if p.levar or p.id_novo or p.trocar_tudo:
            saida.append(f"CREATE TEMP TABLE {tmp} (LIKE {alvo}) ON COMMIT DROP;")
            copiar(tmp, tab, nome)
        if p.levar or p.apagar:
            saida.append(f"CREATE TEMP TABLE {esp} (chave text PRIMARY KEY, hash text, acao text NOT NULL) "
                         f"ON COMMIT DROP;")
            valores = []
            for chave in p.levar:
                h = esperado[nome].get(chave)
                valores.append(f"({_lit(chave)}, {_lit(h)}, {_lit('inserir' if h is None else 'atualizar')})")
            valores += [f"({_lit(k)}, {_lit(esperado[nome].get(k))}, 'apagar')" for k in p.apagar]
            saida.append(f"INSERT INTO {esp} VALUES\n  " + ",\n  ".join(valores) + ";")

    # 2. a numeração, contra o Windows de agora
    for nome in ordem:
        p, tab = por_nome.get(nome), tabs.get(nome)
        if p and p.levar:
            alvo, tmp, _ = nomes(nome)
            for grupo in p.numeracao:
                saida.append(_bloco_de_numeracao(nome, alvo, tmp, tab.chave, grupo))

    # 3. as escritas, das mães para as filhas
    for nome in ordem:
        p, tab = por_nome.get(nome), tabs.get(nome)
        if not p or not (p.levar or p.id_novo or p.trocar_tudo):
            continue
        alvo, tmp, esp = nomes(nome)
        lista = ", ".join(_id(c) for c in tab.colunas)
        if p.trocar_tudo:
            saida.append(_bloco_de_escrita(
                nome, "apagar a tabela sem chave",
                f"DELETE FROM {alvo} t RETURNING ''::text AS chave", esperado[nome]["#"],
                "SELECT 'a tabela mudou'::text AS linha"))
            saida.append(_bloco_de_escrita(
                nome, "a tabela sem chave",
                f"INSERT INTO {alvo} AS t ({lista}) SELECT {', '.join('x.' + _id(c) for c in tab.colunas)} "
                f"FROM {tmp} x RETURNING ''::text AS chave",
                len(dados.get(nome, "").splitlines()), "SELECT 'a tabela mudou'::text AS linha"))
            continue
        if p.id_novo:
            cols = [c for c in tab.colunas if c not in ID_NOVO[nome]]
            saida.append(_bloco_de_escrita(
                nome, "auditoria com id novo",
                f"INSERT INTO {alvo} AS t ({', '.join(_id(c) for c in cols)}) "
                f"SELECT {', '.join('x.' + _id(c) for c in cols)} FROM {tmp} x "
                f"ORDER BY {', '.join('x.' + _id(c) for c in tab.chave)} RETURNING {row('t', tab.chave)} AS chave",
                len(p.id_novo), "SELECT 'a auditoria não entrou inteira'::text AS linha"))
            continue
        junta = " AND ".join(f"t.{_id(c)} = x.{_id(c)}" for c in tab.chave)
        resto = [c for c in tab.colunas if c not in tab.chave]
        atualizar = [k for k in p.levar if esperado[nome].get(k) is not None]
        inserir = [k for k in p.levar if esperado[nome].get(k) is None]
        if atualizar and resto:
            saida.append(_bloco_de_escrita(
                nome, "atualizar",
                f"UPDATE {alvo} t SET ({', '.join(_id(c) for c in resto)}) = "
                f"ROW({', '.join('x.' + _id(c) for c in resto)}) FROM {tmp} x JOIN {esp} e "
                f"ON e.chave = {row('x', tab.chave)} AND e.acao = 'atualizar' "
                f"WHERE {junta} AND {hash_('t', tab)} = e.hash RETURNING e.chave",
                len(atualizar),
                f"SELECT e.chave || CASE WHEN t.{_id(tab.chave[0])} IS NULL THEN ' sumiu do Windows' "
                f"ELSE ' mudou no Windows' END AS linha FROM {esp} e JOIN {tmp} x "
                f"ON e.chave = {row('x', tab.chave)} LEFT JOIN {alvo} t ON {junta} "
                f"WHERE e.acao = 'atualizar' AND e.chave <> ALL(feitas)"))
        if inserir:
            saida.append(_bloco_de_escrita(
                nome, "inserir",
                f"INSERT INTO {alvo} AS t ({lista}) SELECT {', '.join('x.' + _id(c) for c in tab.colunas)} "
                f"FROM {tmp} x JOIN {esp} e ON e.chave = {row('x', tab.chave)} AND e.acao = 'inserir' "
                f"WHERE NOT EXISTS (SELECT 1 FROM {alvo} t WHERE {junta}) RETURNING {row('t', tab.chave)} AS chave",
                len(inserir),
                f"SELECT e.chave || ' já existe no Windows' AS linha FROM {esp} e "
                f"WHERE e.acao = 'inserir' AND e.chave <> ALL(feitas)"))
        if tab.chave == ("id",):
            saida.append(
                f"DO $s$ DECLARE s text := pg_get_serial_sequence({_lit(f'{_id(schema)}.{_id(nome)}')}, 'id'); "
                f"m bigint; BEGIN IF s IS NOT NULL THEN SELECT max(id) INTO m FROM {alvo}; "
                f"IF m > coalesce((SELECT last_value FROM pg_sequences "
                f"WHERE format('%I.%I', schemaname, sequencename) = s), 0) THEN "
                f"PERFORM setval(s, m); END IF; END IF; END $s$;")

    # 4. os apagados, das filhas para as mães
    for nome in reversed(ordem):
        p, tab = por_nome.get(nome), tabs.get(nome)
        if not (p and p.apagar):
            continue
        alvo, _, esp = nomes(nome)
        saida.append(_bloco_de_escrita(
            nome, "apagar",
            f"DELETE FROM {alvo} t USING {esp} e WHERE e.acao = 'apagar' AND e.chave = {row('t', tab.chave)} "
            f"AND {hash_('t', tab)} = e.hash RETURNING e.chave",
            len(p.apagar),
            f"SELECT e.chave || CASE WHEN t.{_id(tab.chave[0])} IS NULL THEN ' já não existe no Windows' "
            f"ELSE ' mudou no Windows' END AS linha FROM {esp} e LEFT JOIN {alvo} t "
            f"ON {row('t', tab.chave)} = e.chave WHERE e.acao = 'apagar' AND e.chave <> ALL(feitas)"))
    saida.append("COMMIT;")
    return "\n".join(saida) + "\n"


def dados_do_mac(cm, schema: str, planos: list[Plano], tabs: dict[str, Tabela]) -> dict[str, str]:
    """O COPY (texto), com todas as colunas, das linhas do Mac que vão: as levadas, as de id novo
    (a transação deixa de fora as colunas que o Windows refaz) e as tabelas sem chave inteiras."""
    from psycopg import sql as S
    saida = {}
    for p in planos:
        if not (p.levar or p.id_novo or p.trocar_tudo):
            continue
        tab = tabs[p.tabela]
        alvo = _alvo(schema, tab.nome)
        if p.id_novo:
            origem = S.SQL("SELECT {} FROM {} AS t WHERE {} = ANY(%s) ORDER BY {}").format(
                S.SQL(", ").join(S.Identifier(c) for c in tab.colunas), alvo, _row(tab.chave),
                S.SQL(", ").join(S.Identifier(c) for c in tab.chave))
            parametros = (list(p.id_novo),)
        elif p.trocar_tudo:
            origem = S.SQL("SELECT {} FROM {} AS t").format(
                S.SQL(", ").join(S.Identifier(c) for c in tab.colunas), alvo)
            parametros = None
        else:
            origem = S.SQL("SELECT {} FROM {} AS t WHERE {} = ANY(%s)").format(
                S.SQL(", ").join(S.Identifier(c) for c in tab.colunas), alvo, _row(tab.chave))
            parametros = (list(p.levar),)
        partes = []
        with cm.copy(S.SQL("COPY ({}) TO STDOUT").format(origem), parametros) as cp:
            for bloco in cp:
                partes.append(bytes(bloco).decode("utf-8"))
        saida[p.tabela] = "".join(partes)
    return saida


def conferir_levadas(cm, cw, schema: str, planos: list[Plano], tabs: dict[str, Tabela]) -> list[str]:
    """Depois da gravação: cada linha levada está no Windows igual à do Mac; a apagada sumiu; a de
    id novo está lá (pelo conteúdo). Só lê."""
    falhas = []
    for p in planos:
        if not p.mexe:
            continue
        tab = tabs[p.tabela]
        if p.trocar_tudo:
            if resumo(cm, schema, tab) != resumo(cw, schema, tab):
                falhas.append(f"{p.tabela}: a tabela inteira não bateu")
            continue
        if p.levar or p.apagar:
            mac, win = linhas(cm, schema, tab), linhas(cw, schema, tab)
            falhas += [f"{p.tabela} {k}" for k in p.levar if win.get(k) != mac.get(k)]
            falhas += [f"{p.tabela} {k} (devia ter sumido)" for k in p.apagar if k in win]
        if p.id_novo:
            refeitas = ID_NOVO[p.tabela]
            novas = {k: h for k, h in linhas(cm, schema, tab, refeitas).items() if k in set(p.id_novo)}
            faltam, _ = separar_ja_levadas(novas, Counter(linhas(cw, schema, tab, refeitas).values()))
            falhas += [f"{p.tabela} {k} (id novo) não chegou" for k in faltam]
    return falhas


# ------------------------------------------------------------------ a gravação, no Windows

@dataclass(frozen=True)
class Destino:
    """Onde e como o psql do Windows roda. A senha mora no arquivo de senha de lá."""
    ssh: str                    # o apelido no ~/.ssh/config do Mac
    psql: str                   # o psql.exe do Windows
    arquivo_de_senha: str       # o PGPASSFILE do serviço do sistema, no Windows
    pasta: str                  # onde o SQL fica enquanto roda (é apagado ao fim)
    usuario: str = USUARIO_DA_VOLTA
    porta: int = 5434
    banco: str = "cartorio"

    @classmethod
    def do_ambiente(cls, env=os.environ) -> "Destino | None":
        valores = {k: (env.get(v) or "").strip() for k, v in (
            ("ssh", "CG_RESERVA_VOLTA_SSH"), ("psql", "CG_RESERVA_VOLTA_PSQL"),
            ("arquivo_de_senha", "CG_RESERVA_VOLTA_PGPASS"), ("pasta", "CG_RESERVA_VOLTA_PASTA"))}
        if not all(valores.values()):
            return None
        return cls(**valores, usuario=(env.get("CG_RESERVA_VOLTA_USUARIO") or USUARIO_DA_VOLTA).strip(),
                   porta=int(env.get("CG_RESERVA_VOLTA_PORTA") or 5434))


def _ps(texto: str) -> str:
    return "'" + texto.replace("'", "''") + "'"


def powershell_da_volta(d: Destino, nome: str, *, so_testar: bool = False) -> str:
    """O roteiro que o PowerShell do Windows roda: o psql com o arquivo de senha do serviço, a saída
    num arquivo ao lado, e os dois apagados ao fim. Nenhuma senha aparece aqui."""
    sql = d.pasta.rstrip("\\/") + "\\" + nome
    saida = sql + ".saida.txt"
    # UTF-8 na volta pelo ssh (o console do Windows fala cp850: «prévia» chegava quebrada) e sem a
    # barra de progresso, que sai em CLIXML pelo canal de erro
    base = ("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $ProgressPreference = 'SilentlyContinue'; "
            f"$env:PGPASSFILE = {_ps(d.arquivo_de_senha)}; $env:PGCLIENTENCODING = 'UTF8'; "
            f"$p = {_ps(d.psql)}; ")
    if so_testar:
        return base + (f"if (-not (Test-Path $p)) {{ 'FALTA psql' }}; "
                       f"if (-not (Test-Path $env:PGPASSFILE)) {{ 'FALTA senha' }}; "
                       f"& $p -w -X -At -h 127.0.0.1 -p {d.porta} -U {d.usuario} -d {d.banco} "
                       f"-c 'select current_user'")
    return base + (f"& $p -w -X -h 127.0.0.1 -p {d.porta} -U {d.usuario} -d {d.banco} -f {_ps(sql)} "
                   f"*> {_ps(saida)}; $codigo = $LASTEXITCODE; "
                   f"Get-Content {_ps(saida)} | Select-Object -Last 40; "
                   f"Remove-Item {_ps(sql)}, {_ps(saida)} -Force -ErrorAction SilentlyContinue; "
                   f"'SAIDA ' + $codigo")


def codificado(roteiro: str) -> str:
    """O -EncodedCommand do PowerShell: UTF-16LE em base64 (nada de aspas a escapar no ssh)."""
    return base64.b64encode(roteiro.encode("utf-16-le")).decode("ascii")


def _texto(dado) -> str:
    """A resposta do Windows: UTF-8; se não for (a mensagem que o PowerShell solta antes de o
    roteiro trocar a codificação vem em cp850), lê como cp850 em vez de quebrar."""
    if isinstance(dado, str):
        return dado
    try:
        return (dado or b"").decode("utf-8")
    except UnicodeDecodeError:
        return dado.decode("cp850", "replace")


def _ssh(d: Destino, roteiro: str, rodar=subprocess.run):
    # o tempo-limite: a volta automática testa o Windows a cada 5 minutos, e com ele fora do ar o
    # ssh esperaria o tempo do TCP
    feito = rodar(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", d.ssh,
                   f"powershell -NoProfile -NonInteractive -EncodedCommand {codificado(roteiro)}"],
                  capture_output=True, check=False)
    return subprocess.CompletedProcess(feito.args, feito.returncode, _texto(feito.stdout), _texto(feito.stderr))


def _limpo(texto: str) -> str:
    """A saída do PowerShell sem o lixo do progresso (CLIXML)."""
    return "\n".join(l for l in texto.replace("\r", "").splitlines()
                     if not l.startswith("#< CLIXML") and not l.startswith("<Objs"))


def testar_destino(d: Destino | None, rodar=subprocess.run) -> list[str]:
    if d is None:
        return ["faltam CG_RESERVA_VOLTA_SSH, CG_RESERVA_VOLTA_PSQL, CG_RESERVA_VOLTA_PGPASS e "
                "CG_RESERVA_VOLTA_PASTA no reserva.env (o psql e o arquivo de senha do serviço, no Windows)"]
    feito = _ssh(d, powershell_da_volta(d, "", so_testar=True), rodar)
    saida = _limpo(feito.stdout + feito.stderr)
    if "FALTA psql" in saida:
        return [f"o psql não está em {d.psql} no Windows"]
    if "FALTA senha" in saida:
        return [f"o arquivo de senha não está em {d.arquivo_de_senha} no Windows"]
    if d.usuario not in saida.split():
        return [f"o Windows não respondeu como {d.usuario} pelo ssh {d.ssh}: {saida.strip()[-300:]}"]
    return []


def transmitir_por_ssh(arquivo: Path, d: Destino, rodar=subprocess.run) -> int:
    """Leva o SQL ao Windows, roda e apaga. 0 = gravou (COMMIT); outro = o Windows desfez tudo."""
    remoto = d.pasta.rstrip("\\/").replace("\\", "/") + "/" + arquivo.name
    copia = rodar(["scp", "-q", "-o", "BatchMode=yes", str(arquivo), f"{d.ssh}:{remoto}"],
                  capture_output=True, text=True, check=False)
    if copia.returncode != 0:
        print(f"o scp para o Windows falhou: {copia.stderr.strip()[-300:]}")
        return 1
    feito = _ssh(d, powershell_da_volta(d, arquivo.name), rodar)
    saida = _limpo(feito.stdout + feito.stderr)
    print(saida.strip())
    m = re.search(r"SAIDA (\d+)", saida)
    return 0 if (m and m.group(1) == "0" and "COMMIT" in saida) else 1


# ------------------------------------------------------------------ o marco e os arquivos

def dsn_do_marco(local_dsn: str) -> str:
    from psycopg.conninfo import make_conninfo
    return make_conninfo(local_dsn, dbname=BANCO_DO_MARCO)


def sql_do_public(collations: list[tuple], extensoes: list[str]) -> list[str]:
    """O que o marco precisa no `public` antes do pg_restore do schema da casa: o despejo leva só
    o schema, e a coluna com `COLLATE public.cg_nocase` não nasce sem a collation."""
    comandos = [f"CREATE EXTENSION IF NOT EXISTS {_id(e)} SCHEMA public" for e in extensoes]
    for nome, provedor, local, deterministica in collations:
        tipo = {"i": "icu", "c": "libc"}.get(provedor)
        if not tipo or not local:
            continue
        comandos.append(f"CREATE COLLATION IF NOT EXISTS public.{_id(nome)} (provider = {tipo}, "
                        f"locale = {_lit(local)}, deterministic = {'true' if deterministica else 'false'})")
    return comandos


def montar_marco(local_dsn: str, despejo: Path, pg_restore: str) -> None:
    """O Mac na hora em que assumiu, num banco temporário: só tabelas e dados (sem índice nem
    gatilho: é para ler uma vez)."""
    with abrir(local_dsn) as pg, pg.cursor() as c:
        c.execute("""SELECT k.collname, k.collprovider, coalesce(k.colllocale, k.collcollate),
                            k.collisdeterministic
                       FROM pg_collation k JOIN pg_namespace n ON n.oid = k.collnamespace
                      WHERE n.nspname = 'public' ORDER BY 1""")
        collations = c.fetchall()
        c.execute("SELECT extname FROM pg_extension WHERE extname <> 'plpgsql' ORDER BY 1")
        extensoes = [r[0] for r in c.fetchall()]
        c.execute(f'DROP DATABASE IF EXISTS "{BANCO_DO_MARCO}" WITH (FORCE)')
        c.execute(f'CREATE DATABASE "{BANCO_DO_MARCO}"')
    with abrir(dsn_do_marco(local_dsn)) as pg, pg.cursor() as c:
        for comando in sql_do_public(collations, extensoes):
            c.execute(comando)
    feito = subprocess.run([pg_restore, "--no-owner", "--no-privileges", "--section=pre-data",
                            "--section=data", "--no-password", "-d", dsn_do_marco(local_dsn),
                            str(despejo)], capture_output=True, text=True, check=False)
    erros = [l for l in feito.stderr.splitlines() if "error" in l.lower()]
    # uma função de fora do schema (o gatilho da auditoria mora em public) dá erro e não faz falta
    graves = [l for l in erros if "function" not in l.lower() and "função" not in l.lower()]
    if feito.returncode != 0 and graves:
        raise SystemExit("o marco não restaurou:\n" + "\n".join(graves[-20:]))
    print(f"marco restaurado de {despejo.name}")


def apagar_marco(local_dsn: str) -> None:
    with abrir(local_dsn) as pg, pg.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS "{BANCO_DO_MARCO}" WITH (FORCE)')


def arquivos_novos(raizes: list[Path], desde: float) -> list[tuple[Path, Path]]:
    """(raiz, arquivo) de cada arquivo mudado depois de `desde` (o marco)."""
    achados = []
    for raiz in raizes:
        if not raiz.is_dir():
            continue
        for pasta, _, nomes in os.walk(raiz):
            for nome in nomes:
                if nome.startswith(".") or nome.startswith("~$") or nome.endswith(".tmp"):
                    continue
                caminho = Path(pasta) / nome
                try:
                    if caminho.stat().st_mtime > desde:
                        achados.append((raiz, caminho))
                except OSError:
                    continue
    return achados


def separar_arquivos(raizes: dict[str, Path], desde: float, destino: Path) -> int:
    """Copia para `destino/<nome da raiz>/...` o que o Mac gravou nas pastas de arquivos depois do
    marco. A cópia para o Windows é à mão: o compartilhamento de lá não é gravável daqui."""
    total = 0
    linhas_do_aviso = []
    for nome, raiz in raizes.items():
        for _, arquivo in arquivos_novos([raiz], desde):
            relativo = arquivo.relative_to(raiz)
            alvo = destino / nome / relativo
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(arquivo, alvo)
            linhas_do_aviso.append(f"{nome}/{relativo}")
            total += 1
    if total:
        destino.mkdir(parents=True, exist_ok=True)
        (destino / "LEIA-ME.txt").write_text(
            "Arquivos que o Mac gravou enquanto era o principal.\n"
            "Copie cada pasta para a pasta de mesmo papel no Windows (arquivos → a pasta de arquivos;\n"
            "as outras → a pasta configurada), sem apagar nada de lá.\n\n" + "\n".join(linhas_do_aviso) + "\n",
            encoding="utf-8")
    print(f"arquivos: {total} novo(s) ou alterado(s) desde o marco" + (f", em {destino}" if total else ""))
    return total


def carimbo() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")
