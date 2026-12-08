"""DESLIGAR O MAC COMO PRINCIPAL: tudo o que ele gravou volta ao Windows, e a réplica religa.

Pedido do oficial, 08/12/2026, no dia em que o Mac assumiu: um aplicativo para ligar e desligar
o servidor reserva como principal, e «o desligar precisa incluir a transmissão da cópia».

POR QUE NÃO BASTAVA O `reserva.py voltar`: ele leva só as linhas de id novo. Em horas de balcão o
Mac também ALTERA e APAGA linhas (um protocolo que muda de situação, o login que grava a data), e
a conferência dele parava sempre. Aqui a comparação é linha a linha, nos três bancos:

    MAC      o banco do Mac agora (o que vale);
    WINDOWS  o banco do Windows agora;
    MARCO    o Mac na hora em que assumiu (o pg_dump que o botão de ligar guardou).

Para cada linha (pela chave primária; tabela sem chave, pelo conjunto das linhas):
    - Windows igual ao Mac: nada a fazer;
    - Windows igual ao MARCO: o Windows não mexeu nela depois da queda; vale a do Mac
      (levar, ou apagar se o Mac apagou);
    - Windows diferente dos dois: o Windows gravou depois que a réplica parou. CONFLITO: nada é
      transmitido, e a lista vai para um arquivo. Quem decide é o oficial.

A transmissão é UMA transação no Windows, com `session_replication_role = replica` (como a própria
réplica aplica as linhas: sem gatilho, sem a ordem das chaves estrangeiras). Ou entra tudo, ou nada.

A ORDEM (`executar_desligar`), para nunca haver dois gravando nem linha perdida:
    1. confere tudo o que dá para conferir sem mexer em nada (conexão e permissões no Windows);
    2. o Windows fica somente leitura (a trava em `public.cg_contingencia`);
    3. o Mac fica somente leitura (reserva.env de volta ao modo reserva; o servidor reinicia);
    4. um pg_dump do Mac, e os arquivos novos separados numa pasta para o Windows;
    5. o MARCO é restaurado num banco temporário do Mac (sem índices: só os dados);
    6. as pastas que o assumir apontou para o Mac voltam ao valor do Windows;
    7. o plano: o que levar, o que apagar, e os conflitos — conflito para aqui;
    8. a transmissão (e as sequências do Windows, na mesma transação);
    9. a conferência tabela por tabela: Mac e Windows iguais, senão para aqui;
   10. a réplica é refeita sem copiar de novo (o slot velho seguraria log e traria de volta o
       que acabou de ir);
   11. o Windows pode gravar de novo; o banco temporário é apagado.

Se parar entre 3 e 11, os dois ficam só lendo e nada se perde: o Mac continua com tudo. O botão
de ligar devolve o lançamento ao Mac, e o desligar pode ser repetido (o que já foi fica igual).
"""
from __future__ import annotations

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
    apagar: list = field(default_factory=list)
    levar: list = field(default_factory=list)
    trocar_tudo: bool = False
    conflitos: list = field(default_factory=list)

    @property
    def mexe(self) -> bool:
        return bool(self.apagar or self.levar or self.trocar_tudo)


def decidir_por_chave(tabela: str, mac: dict, windows: dict, marco: dict) -> Plano:
    """{chave: hash da linha} nos três. Ausente = a linha não existe ali."""
    plano = Plano(tabela)
    for chave in sorted(set(mac) | set(windows), key=repr):
        m, w = mac.get(chave), windows.get(chave)
        if m == w:
            continue
        if w != marco.get(chave):
            plano.conflitos.append(chave)
        elif m is None:
            plano.apagar.append(chave)
        else:
            plano.levar.append(chave)
    return plano


def decidir_sem_chave(tabela: str, mac: Counter, windows: Counter, marco: Counter) -> Plano:
    """Tabela sem chave primária: vale o conjunto das linhas (com repetição)."""
    plano = Plano(tabela)
    if mac == windows:
        return plano
    if windows != marco:
        plano.conflitos.append("o Windows mudou esta tabela (sem chave) depois que a réplica parou")
    else:
        plano.trocar_tudo = True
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


def executar_desligar(*, confirmacao: str, conferir, travar_windows, mac_so_le, despejar_mac,
                      separar_arquivos, montar_marco, devolver_pastas, planejar, transmitir,
                      novo_marco, conferir_igual, remontar, soltar_windows, limpar) -> int:
    """A ordem do desligar (ver o cabeçalho). Cada passo é uma função: o teste prova a ordem.

    Sai 0 pronto, 2 sem a frase ou sem condição de começar, 3 com conflito, 1 se a conferência
    depois da transmissão não fechou.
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
    travar_windows()
    mac_so_le()
    despejar_mac()
    separar_arquivos()
    montar_marco()
    devolver_pastas()
    planos, problemas = planejar()
    if problemas:
        print("PAROU: nada foi transmitido. O Windows e o Mac continuam só lendo.")
        for problema in problemas:
            print(f"  - {problema}")
        print("Para o Mac voltar a lançar enquanto se decide: o botão de ligar.")
        return 3
    transmitir(planos)
    novo_marco()
    divergentes = conferir_igual()
    if divergentes:
        print("PAROU: depois da transmissão, estas tabelas não bateram: " + ", ".join(divergentes))
        print("O Windows continua só lendo. O Mac continua com tudo (e só lendo).")
        return 1
    remontar()
    soltar_windows()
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


def _alvo(schema: str, tabela: str):
    from psycopg import sql as S
    return S.SQL("{}.{}").format(S.Identifier(schema), S.Identifier(tabela))


def _row(colunas) -> object:
    from psycopg import sql as S
    return S.SQL("ROW({})::text").format(
        S.SQL(", ").join(S.SQL("t.{}").format(S.Identifier(c)) for c in colunas))


def _hash_da_linha(tab: Tabela):
    from psycopg import sql as S
    return S.SQL("md5({})").format(_row(tab.colunas))


def resumo(c, schema: str, tab: Tabela) -> tuple[int, str]:
    """Quantas linhas e um hash do conjunto (ordenado pelo hash: não depende da ordem física)."""
    from psycopg import sql as S
    c.execute(S.SQL("SELECT count(*), md5(coalesce(string_agg(h, '' ORDER BY h), '')) "
                    "FROM (SELECT {} AS h FROM {} AS t) x").format(
        _hash_da_linha(tab), _alvo(schema, tab.nome)))
    n, h = c.fetchone()
    return int(n), h or ""


def linhas(c, schema: str, tab: Tabela):
    from psycopg import sql as S
    if tab.chave:
        c.execute(S.SQL("SELECT {}, {} FROM {} AS t").format(
            _row(tab.chave), _hash_da_linha(tab), _alvo(schema, tab.nome)))
        return dict(c.fetchall())
    c.execute(S.SQL("SELECT {} FROM {} AS t").format(_hash_da_linha(tab), _alvo(schema, tab.nome)))
    return Counter(h for (h,) in c.fetchall())


def planejar(cm, cw, cs, schema: str) -> tuple[list[Plano], list[str], dict[str, Tabela]]:
    """cm, cw, cs: cursores no Mac, no Windows e no marco. Só lê."""
    tm, tw, ts = tabelas(cm, schema), tabelas(cw, schema), tabelas(cs, schema)
    problemas = diferenca_de_estrutura(tm, tw, ts)
    if problemas:
        return [], [f"estrutura: {p}" for p in problemas], tm
    planos = []
    for nome in sorted(tm):
        tab = tm[nome]
        if resumo(cm, schema, tab) == resumo(cw, schema, tab):
            continue
        mac, win, marco = linhas(cm, schema, tab), linhas(cw, schema, tab), linhas(cs, schema, tab)
        plano = (decidir_por_chave if tab.chave else decidir_sem_chave)(nome, mac, win, marco)
        if plano.trocar_tudo and not tw[nome].apaga_sem_chave and sum(win.values()):
            problemas.append(f"{nome}: sem chave primária e sem REPLICA IDENTITY FULL no Windows: "
                             "não dá para apagar as linhas de lá")
        if plano.conflitos:
            amostra = ", ".join(str(x) for x in plano.conflitos[:10])
            mais = f" (e mais {len(plano.conflitos) - 10})" if len(plano.conflitos) > 10 else ""
            problemas.append(f"conflito em {nome}: {amostra}{mais}")
        planos.append(plano)
    return planos, problemas, tm


def transmitir(mac_dsn: str, windows_dsn: str, schema: str, planos: list[Plano],
               tabs: dict[str, Tabela], acertar_sequencias) -> None:
    """Uma transação no Windows. Sem gatilho e sem a ordem das chaves estrangeiras, como a réplica."""
    from psycopg import sql as S
    with abrir(mac_dsn) as mac, abrir(windows_dsn, autocommit=False) as win:
        with win.cursor() as cw:
            cw.execute("SET LOCAL session_replication_role = replica")
            cw.execute("SET LOCAL lock_timeout = '30s'")
            for plano in planos:
                if not plano.mexe:
                    continue
                tab = tabs[plano.tabela]
                alvo = _alvo(schema, tab.nome)
                colunas = S.SQL(", ").join(S.Identifier(c) for c in tab.colunas)
                if plano.trocar_tudo:
                    cw.execute(S.SQL("DELETE FROM {}").format(alvo))
                    origem, parametros = S.SQL("SELECT {} FROM {}").format(colunas, alvo), None
                else:
                    cw.execute(S.SQL("DELETE FROM {} AS t WHERE {} = ANY(%s)").format(alvo, _row(tab.chave)),
                               (list(plano.apagar) + list(plano.levar),))
                    if not plano.levar:
                        print(f"  {tab.nome}: {len(plano.apagar)} apagada(s)")
                        continue
                    origem = S.SQL("SELECT {} FROM {} AS t WHERE {} = ANY(%s)").format(
                        colunas, alvo, _row(tab.chave))
                    parametros = (list(plano.levar),)
                with (mac.cursor() as cm,
                      cm.copy(S.SQL("COPY ({}) TO STDOUT").format(origem), parametros) as de,
                      cw.copy(S.SQL("COPY {} ({}) FROM STDIN").format(alvo, colunas)) as para):
                    for bloco in de:
                        para.write(bloco)
                if plano.trocar_tudo:
                    print(f"  {tab.nome}: tabela inteira (sem chave)")
                else:
                    print(f"  {tab.nome}: {len(plano.levar)} levada(s), {len(plano.apagar)} apagada(s)")
            n = acertar_sequencias(cw, schema)
            print(f"  {n} sequência(s) do Windows acertadas")
        win.commit()
    print("transmissão gravada no Windows")


def conferir_igual(mac_dsn: str, windows_dsn: str, schema: str) -> list[str]:
    with abrir(mac_dsn) as mac, mac.cursor() as cm, abrir(windows_dsn) as win, win.cursor() as cw:
        tm, tw = tabelas(cm, schema), tabelas(cw, schema)
        divergentes = [n for n in sorted(set(tm) | set(tw)) if tm.get(n) != tw.get(n)]
        for nome in sorted(set(tm) & set(tw)):
            if tm[nome] == tw[nome] and resumo(cm, schema, tm[nome]) != resumo(cw, schema, tw[nome]):
                divergentes.append(nome)
    return divergentes


def faltas_no_windows(c, schema: str) -> list[str]:
    """O usuário da volta pode gravar tudo o que a volta grava? (só lê)"""
    faltas = []
    c.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
    super_ = bool(c.fetchone()[0])
    if not super_:
        c.execute("SELECT has_parameter_privilege('session_replication_role', 'SET')")
        if not c.fetchone()[0]:
            faltas.append("o usuário da volta não pode SET session_replication_role "
                          "(precisa ser superusuário ou ter GRANT SET nesse parâmetro)")
        c.execute("""SELECT k.relname FROM pg_class k JOIN pg_namespace n ON n.oid = k.relnamespace
                      WHERE n.nspname = %s AND k.relkind = 'r'
                        AND NOT (has_table_privilege(k.oid, 'SELECT') AND has_table_privilege(k.oid, 'INSERT')
                                 AND has_table_privilege(k.oid, 'DELETE'))
                      ORDER BY 1""", (schema,))
        sem = [r[0] for r in c.fetchall()]
        if sem:
            faltas.append(f"sem SELECT/INSERT/DELETE em {len(sem)} tabela(s), como {', '.join(sem[:5])}")
        c.execute("""SELECT k.relname FROM pg_class k JOIN pg_namespace n ON n.oid = k.relnamespace
                      WHERE n.nspname = %s
                        AND CASE WHEN k.relkind = 'S' THEN NOT has_sequence_privilege(k.oid, 'UPDATE')
                                 ELSE false END""",
                  (schema,))
        sem = [r[0] for r in c.fetchall()]
        if sem:
            faltas.append(f"sem UPDATE em {len(sem)} sequência(s)")
        c.execute("SELECT to_regclass('public.cg_contingencia') IS NOT NULL")
        if c.fetchone()[0]:
            c.execute("SELECT has_table_privilege('public.cg_contingencia', 'INSERT') "
                      "AND has_table_privilege('public.cg_contingencia', 'DELETE')")
            ok = c.fetchone()[0]
        else:
            c.execute("SELECT has_schema_privilege('public', 'CREATE')")
            ok = c.fetchone()[0]
        if not ok:
            faltas.append("não consegue gravar a trava de somente leitura (public.cg_contingencia)")
    return faltas


# ------------------------------------------------------------------ o marco e os arquivos

def dsn_do_marco(local_dsn: str) -> str:
    from psycopg.conninfo import make_conninfo
    return make_conninfo(local_dsn, dbname=BANCO_DO_MARCO)


def montar_marco(local_dsn: str, despejo: Path, pg_restore: str) -> None:
    """O Mac na hora em que assumiu, num banco temporário: só tabelas e dados (sem índice nem
    gatilho: é para ler uma vez)."""
    with abrir(local_dsn) as pg, pg.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS "{BANCO_DO_MARCO}" WITH (FORCE)')
        c.execute(f'CREATE DATABASE "{BANCO_DO_MARCO}"')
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


def devolver_pastas(cm, cs, schema: str, chaves: tuple[str, ...]) -> int:
    """As configurações de pasta que o assumir apontou para o Mac voltam ao valor do Windows."""
    from psycopg import sql as S
    consulta = S.SQL("SELECT key, value FROM {}.settings WHERE key = ANY(%s)").format(S.Identifier(schema))
    cs.execute(consulta, (list(chaves),))
    antes = dict(cs.fetchall())
    cm.execute(consulta, (list(chaves),))
    agora = dict(cm.fetchall())
    trocadas = 0
    for chave, valor in antes.items():
        if chave in agora and agora[chave] != valor:
            cm.execute(S.SQL("UPDATE {}.settings SET value = %s WHERE key = %s").format(
                S.Identifier(schema)), (valor, chave))
            trocadas += 1
    print(f"pastas: {trocadas} configuração(ões) de volta ao caminho do Windows")
    return trocadas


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
