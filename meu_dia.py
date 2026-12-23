"""MEU DIA DO REGISTRO CIVIL — fatia 1, «Ver». SÓ LÊ.

    «Preciso que o checklist do dia tenha controle sobre o que não foi feito
     dos atos do dia (comunicação deve ser enviada no mesmo dia da prática do
     ato) [...] Coisas que ainda não estão em débito, mas precisam ser feitas,
     não têm espaço de trabalho dos escreventes.»      — o oficial, 30/11/2026

    Desenho aprovado e fatia 1 autorizada pelo oficial em 22/12/2026 («Aprovo,
    fatia 1»): a tela «Meu dia» do RCPN, SÓ LEITURA, ligada para uma pessoa e
    para o oficial. As fatias 2 a 7 (enviar, travou, confirmar, fechar o dia,
    limpar a janela, régua da CRC) NÃO estão aqui.

O QUE ESTE MÓDULO FAZ
    Junta, por pessoa, o que nasceu dos atos do RCPN e ainda falta — CRC, SIRC,
    digitalização, anotação e FUNAI —, com o prazo legal, a meta da casa e o
    nível:

    | nível        | quando                                          | tom       |
    |--------------|-------------------------------------------------|-----------|
    | HOJE         | o ato é de hoje                                 | neutro    |
    | ANTERIOR     | o ato é de antes, e o prazo legal ainda não venceu | amarelo |
    | EXTRAORDINARIO | o prazo legal venceu                          | segue nos avisos e tarefas, como já é |

    A META DA CASA É «NO DIA» para tudo; o PRAZO é o que o sistema já cobra.

NÃO É UMA RÉGUA NOVA
    Cada item sai da mesma função que o gestor usa para cobrar: CRC e SIRC de
    `gestor_conferencia.regra_crc`/`regra_sirc` (a régua do acervo, do sem
    número e da baixa por «Envios às Centrais», RC006 e RC017), anotação de
    `gestor_rcpn.conferir_anotacoes`, FUNAI de `gestor_conferencia.regra_funai`
    e digitalização de `rc_digitalizacao.pendentes`. Uma régua só: o que some
    daqui some do gestor, e o contrário. O prazo da CRC continua o do sistema
    (5 dias corridos); o do CNN art. 234 (1 dia útil) é a fatia 7, não aprovada.

DE QUEM É O ITEM (decisão do oficial de 30/11/2026, «Quem lavrou»)
    De quem lavrou o ato: `criado_por` é TEXTO (o nome), e casa com o cadastro
    pelo nome ou pelo login, sem acento e sem caixa. O ato do robô, e o que não
    casa com ninguém, vai ao responsável do setor RCPN (`ge_responsaveis`), com
    o porquê escrito. Nada se adivinha.

QUEM VÊ (`pode_abrir`)
    O oficial (ADMIN, e o TI que equivale a ele) vê o de todos e o de cada um. O
    escrevente só vê o próprio, e só se o login dele estiver na chave
    `meu_dia_rcpn_usuarios` (logins separados por vírgula). A CHAVE NASCE
    VAZIA: desligada para todos os escreventes até o oficial dizer para quem.

O QUE NÃO FAZ
    Não grava, não envia, não cobra, não abre tarefa e não esconde nada de
    lugar nenhum: o painel, a janela de avisos, a Checklist do dia e «Minha
    rotina» seguem iguais.
"""
from __future__ import annotations

import unicodedata
from datetime import date, timedelta
from typing import Any

import papeis as PAP
from bd_nativo import banco

#: Logins (separados por vírgula) dos escreventes que já veem «Meu dia».
#: Vazia = desligada para todos, que é como nasce.
CHAVE_DOS_HABILITADOS = "meu_dia_rcpn_usuarios"

HOJE, ANTERIOR, EXTRAORDINARIO = "HOJE", "ANTERIOR", "EXTRAORDINARIO"

#: O que cada obrigação pede, na ordem em que a tela as mostra no ato.
OBRIGACOES: dict[str, dict[str, str]] = {
    "CRC": {"rotulo": "Enviar à CRC", "onde": "rcpn_crc",
            "prazo": "5 dias corridos, como o sistema já cobra (arts. 243 e 367)"},
    "SIRC": {"rotulo": "Enviar ao SIRC", "onde": "rcpn_sirc",
             "prazo": "1 dia útil (art. 225 do Código de Normas; Lei 8.212, art. 68)"},
    "DIGITALIZACAO": {"rotulo": "Digitalizar o termo assinado", "onde": "rcpn_assento",
                      "prazo": "regra da casa: 7 dias (prazo legal não localizado)"},
    "ANOTACAO": {"rotulo": "Anotar no assento anterior", "onde": "rcpn_anotacoes",
                 "prazo": "5 dias (art. 367 do Código de Normas)"},
    "FUNAI": {"rotulo": "Comunicar à FUNAI", "onde": "rcpn_funai",
              "prazo": "imediatamente (art. 253, § 2º, do Código de Normas)"},
}
ORDEM = tuple(OBRIGACOES)

#: As espécies que vão à CRC como registro (as de `crc_carga.pendentes_de_carga`).
ESPECIES_DA_CRC = ("NASCIMENTO", "NATIMORTO", "CASAMENTO", "CASAMENTO_RELIGIOSO", "OBITO")
TIPOS_DE_ALTERACAO = ("AVERBACAO", "ANOTACAO", "RETIFICACAO")

#: O nome da espécie na tela (o banco guarda em maiúsculas e sem acento).
ESPECIE_NA_TELA = {"NASCIMENTO": "Nascimento", "NATIMORTO": "Natimorto", "CASAMENTO": "Casamento",
                   "CASAMENTO_RELIGIOSO": "Casamento religioso", "OBITO": "Óbito",
                   "PROCLAMAS": "Proclamas"}
TIPO_NA_TELA = {"AVERBACAO": "Averbação", "ANOTACAO": "Anotação", "RETIFICACAO": "Retificação"}

#: Marcas de quem não é gente, no `criado_por`.
_MARCAS_DE_ROBO = ("ROBO", "AGENTE", "CLAUDE", "SCRIPT", "ORDEM DO", "LANCAR_")


# ------------------------------------------------------------- quem vê

def habilitados(con) -> set[str]:
    """Os logins (minúsculos) que a chave liga. Só lê."""
    bd = banco(con)
    if not bd.tem_tabela("settings"):
        return set()
    bruto = bd.valor("SELECT value FROM settings WHERE key = %s", (CHAVE_DOS_HABILITADOS,))
    return {p.strip().lower() for p in str(bruto or "").replace(";", ",").split(",")
            if p.strip()}


def ve_os_outros(papel: str) -> bool:
    """Só o oficial (e o TI, que equivale ao ADMIN) vê o dia dos outros."""
    return PAP.equivale_a(papel, "ADMIN")


def pode_abrir(con, *, papel: str, login: str) -> bool:
    """O oficial sempre; o escrevente só se a chave o liga."""
    return ve_os_outros(papel) or (bool(login) and login.strip().lower() in habilitados(con))


# ------------------------------------------------------------- de quem é

def _forma(texto: Any) -> str:
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.upper().split())


class Pessoas:
    """O cadastro, para achar quem lavrou a partir do texto `criado_por`."""

    def __init__(self, con):
        bd = banco(con)
        self.ativos: dict[int, dict] = {}
        if bd.tem_tabela("users"):
            for u in bd.ler("SELECT id, username, full_name, role, active FROM users ORDER BY id"):
                if str(u.get("active") if u.get("active") is not None else 1) in ("0", "False"):
                    continue
                self.ativos[int(u["id"])] = dict(u)
        self.setor: int | None = None
        if bd.tem_tabela("ge_responsaveis"):
            r = bd.um("SELECT user_id FROM ge_responsaveis WHERE setor = 'RCPN'")
            if r and r.get("user_id") and int(r["user_id"]) in self.ativos:
                self.setor = int(r["user_id"])

    def nome(self, uid: int | None) -> str:
        u = self.ativos.get(int(uid)) if uid else None
        return (u.get("full_name") or u.get("username") or f"usuário {uid}") if u else "sem dono"

    def _casar(self, texto: Any) -> int | None:
        s = str(texto or "").strip()
        if s.isdigit():
            return int(s) if int(s) in self.ativos else None
        f = _forma(s)
        if not f:
            return None
        exatos = [i for i, u in self.ativos.items()
                  if f in (_forma(u.get("full_name")), _forma(u.get("username")))]
        if len(exatos) == 1:
            return exatos[0]
        prefixo = [i for i, u in self.ativos.items()
                   if _forma(u.get("full_name")) and (
                       _forma(u.get("full_name")).startswith(f + " ")
                       or f.startswith(_forma(u.get("full_name")) + " "))]
        return prefixo[0] if len(prefixo) == 1 else None

    def dono(self, criado_por: Any) -> tuple[int | None, str]:
        """(usuário, por quê). Sem dono identificado → o responsável do setor RCPN."""
        f = _forma(criado_por)
        if f and not any(m in f for m in _MARCAS_DE_ROBO):
            uid = self._casar(criado_por)
            if uid is not None:
                return uid, "lavrou"
            porque = "quem lavrou não casa com nenhum usuário ativo"
        elif f:
            porque = "ato de robô ou de rotina"
        else:
            porque = "o ato não diz quem lavrou"
        if self.setor is not None:
            return self.setor, f"responsável do setor RCPN ({porque})"
        return None, f"sem dono: {porque}, e o setor RCPN não tem responsável"


# ------------------------------------------------------------- datas

def _dia(texto: Any) -> date | None:
    if isinstance(texto, date):
        return texto
    bruto = str(texto or "")[:10]
    try:
        return date(int(bruto[:4]), int(bruto[5:7]), int(bruto[8:10]))
    except (ValueError, IndexError):
        return None


def _hora(texto: Any) -> str:
    s = str(texto or "")
    return s[11:16] if len(s) >= 16 and s[10] in "T " else ""


def nivel(lavrado: date | None, prazo: date | None, hoje: date) -> str:
    """HOJE, ANTERIOR ou EXTRAORDINARIO. Só calcula."""
    if prazo is not None and hoje > prazo:
        return EXTRAORDINARIO
    if lavrado is None or lavrado >= hoje:
        return HOJE
    return ANTERIOR


# ------------------------------------------------------------- os pendentes

def _chave_partes(chave: str) -> list[str]:
    return str(chave or "").split(":")


def _pendentes(con, hoje: date, erros: list[str]) -> list[dict]:
    """Tudo o que falta, da casa inteira, como as réguas do gestor dizem. Só lê.

    Cada fonte vai num `try`: a que falha vira um erro na tela, e não «nada a
    fazer» — zero por engano não é zero."""
    import gestor_conferencia as GC
    saida: list[dict] = []

    def _fonte(nome: str, funcao):
        try:
            saida.extend(funcao())
        except Exception as falha:                        # noqa: BLE001 — vira aviso na tela
            erros.append(f"{nome}: {str(falha) or falha.__class__.__name__}")

    def crc():
        for a in GC.regra_crc(con, hoje):
            aid = int(_chave_partes(a["chave"])[2])
            yield {"obrigacao": "CRC", "tabela": "rc_assentos", "ato_id": aid,
                   "assento_id": aid, "prazo": _dia(a.get("prazo"))}

    def sirc():
        for a in GC.regra_sirc(con, hoje):
            _, onde, aid, ultima = (_chave_partes(a["chave"]) + ["", "", "", ""])[:4]
            item = {"obrigacao": "SIRC", "tabela": onde, "assento_id": int(aid),
                    "ato_id": int(aid), "prazo": _dia(a.get("prazo")), "data": ultima}
            if onde == "rc_atos":
                ato = banco(con).um(
                    """SELECT id FROM rc_atos
                        WHERE assento_id = %s AND tipo IN ('AVERBACAO','ANOTACAO','RETIFICACAO')
                          AND substr(data_ato, 1, 10) = %s
                     ORDER BY id DESC LIMIT 1""", (int(aid), ultima))
                if not ato:
                    continue
                item["ato_id"] = int(ato["id"])
            yield item

    def funai():
        for a in GC.regra_funai(con, hoje):
            aid = int(_chave_partes(a["chave"])[2])
            yield {"obrigacao": "FUNAI", "tabela": "rc_assentos", "ato_id": aid,
                   "assento_id": aid, "prazo": _dia(a.get("prazo"))}

    def anotacao():
        import gestor_rcpn as GR
        for a in GR.conferir_anotacoes(con, hoje):
            if a["regra"] != "RCPN_ANOTACAO":
                continue
            partes = _chave_partes(a["chave"])
            aid = int(partes[2])
            yield {"obrigacao": "ANOTACAO", "tabela": "rc_assentos", "ato_id": aid,
                   "assento_id": aid, "prazo": _dia(a.get("prazo")),
                   "anotacao_id": int(partes[3]), "detalhe": a.get("titulo", "")}

    def digitalizacao():
        import rc_digitalizacao as DIGI
        fora = GC.assentos_fora_da_cobranca(con)
        for p in DIGI.pendentes(con, hoje):
            if int(p["id"]) in fora:
                continue
            yield {"obrigacao": "DIGITALIZACAO", "tabela": "rc_assentos", "ato_id": int(p["id"]),
                   "assento_id": int(p["id"]), "prazo": _dia(p.get("prazo"))}

    _fonte("CRC", lambda: list(crc()))
    _fonte("SIRC", lambda: list(sirc()))
    _fonte("FUNAI", lambda: list(funai()))
    _fonte("anotação", lambda: list(anotacao()))
    _fonte("digitalização", lambda: list(digitalizacao()))
    return saida


def _especie(bruto: Any) -> str:
    b = str(bruto or "").upper()
    return ESPECIE_NA_TELA.get(b, b.replace("_", " ").capitalize())


def resumo_da_falta(texto: Any) -> str:
    """A falta da CRC em uma linha: sem a explicação técnica que vem depois do
    travessão e sem as marcas de ênfase do texto da carga. Só calcula."""
    t = str(texto or "").replace("**", "").replace("`", "")
    return " ".join(t.split(" — ")[0].split()).rstrip(" ,;.")


def _atos(con, chaves: set[tuple[str, int]]) -> dict[tuple[str, int], dict]:
    """Os dados de cada ato (registro ou alteração) que aparece. Só lê."""
    bd = banco(con)
    saida: dict[tuple[str, int], dict] = {}
    ids_a = sorted({i for t, i in chaves if t == "rc_assentos"})
    ids_t = sorted({i for t, i in chaves if t == "rc_atos"})
    if ids_a:
        marcas = ",".join(["%s"] * len(ids_a))
        for r in bd.ler(f"""SELECT id, especie, numero, nome, data_ato, criado_por
                              FROM rc_assentos WHERE id IN ({marcas})""", tuple(ids_a)):
            saida[("rc_assentos", int(r["id"]))] = {
                "tabela": "rc_assentos", "id": int(r["id"]), "assento_id": int(r["id"]),
                "o_que": _especie(r["especie"]),
                "numero": r["numero"], "nome": r["nome"] or "",
                "data": _dia(r["data_ato"]), "hora": _hora(r["data_ato"]),
                "criado_por": r["criado_por"]}
    if ids_t:
        marcas = ",".join(["%s"] * len(ids_t))
        for r in bd.ler(f"""SELECT t.id, t.assento_id, t.tipo, t.data_ato, t.criado_por,
                                   s.especie, s.numero, s.nome
                              FROM rc_atos t JOIN rc_assentos s ON s.id = t.assento_id
                             WHERE t.id IN ({marcas})""", tuple(ids_t)):
            saida[("rc_atos", int(r["id"]))] = {
                "tabela": "rc_atos", "id": int(r["id"]), "assento_id": int(r["assento_id"]),
                "o_que": (f"{TIPO_NA_TELA.get(str(r['tipo'] or ''), str(r['tipo'] or '').capitalize())}"
                          f" em {_especie(r['especie']).lower()}"),
                "numero": r["numero"], "nome": r["nome"] or "",
                "data": _dia(r["data_ato"]), "hora": _hora(r["data_ato"]),
                "criado_por": r["criado_por"]}
    return saida


def _atos_de_hoje(con, hoje: date) -> list[dict]:
    """Os atos lavrados hoje nesta casa, fora o acervo e o sem número. Só lê."""
    import gestor_conferencia as GC
    bd = banco(con)
    fora = GC.assentos_fora_da_cobranca(con)
    dia = hoje.isoformat()
    saida = []
    for r in bd.ler("""SELECT id, especie FROM rc_assentos
                        WHERE substr(data_ato, 1, 10) = %s
                          AND COALESCE(situacao,'ATIVO') = 'ATIVO' ORDER BY id""", (dia,)):
        if int(r["id"]) not in fora:
            saida.append({"tabela": "rc_assentos", "id": int(r["id"]),
                          "assento_id": int(r["id"]), "especie": r["especie"]})
    if bd.tem_tabela("rc_atos"):
        for r in bd.ler("""SELECT t.id, t.assento_id FROM rc_atos t
                             JOIN rc_assentos s ON s.id = t.assento_id
                            WHERE substr(t.data_ato, 1, 10) = %s
                              AND t.tipo IN ('AVERBACAO','ANOTACAO','RETIFICACAO')
                              AND COALESCE(s.situacao,'ATIVO') = 'ATIVO'
                         ORDER BY t.id""", (dia,)):
            if int(r["assento_id"]) not in fora:
                saida.append({"tabela": "rc_atos", "id": int(r["id"]),
                              "assento_id": int(r["assento_id"]), "especie": ""})
    return saida


def _devidas_de_hoje(con, atos_hoje: list[dict]) -> dict[tuple[str, int], set[str]]:
    """O que cada ato de hoje devia gerar, para o «feito» do dia. Só lê.

    É a mesma lista das réguas: registro → CRC e SIRC (e a digitalização, se o
    corte a exige); alteração → SIRC (uma por assento e dia, a mais nova); a
    anotação, se o registro a gerou. A FUNAI só conta quando está pendente."""
    import rc_digitalizacao as DIGI
    bd = banco(con)
    desde = None
    try:
        desde = DIGI.obrigatoria_desde(con)
    except Exception:                                      # noqa: BLE001 — sem corte, não obriga
        desde = None
    devidas: dict[tuple[str, int], set[str]] = {}
    ultima_alteracao: dict[int, int] = {}
    for a in atos_hoje:
        if a["tabela"] == "rc_atos":
            ultima_alteracao[a["assento_id"]] = max(a["id"], ultima_alteracao.get(a["assento_id"], 0))
    for a in atos_hoje:
        k = (a["tabela"], a["id"])
        if a["tabela"] == "rc_atos":
            if ultima_alteracao.get(a["assento_id"]) == a["id"]:
                devidas[k] = {"SIRC"}
            continue
        d = set()
        if str(a["especie"] or "").upper() in ESPECIES_DA_CRC:
            d |= {"CRC", "SIRC"}
        linha = bd.um("SELECT id, especie, origem, situacao, criado_em FROM rc_assentos "
                      "WHERE id = %s", (a["id"],))
        if linha and DIGI.obriga(linha, desde):
            d.add("DIGITALIZACAO")
        if bd.tem_tabela("rc_anotacoes") and bd.um(
                "SELECT 1 AS x FROM rc_anotacoes WHERE assento_id = %s LIMIT 1", (a["id"],)):
            d.add("ANOTACAO")
        if d:
            devidas[k] = d
    return devidas


def _o_que_falta_na_crc(con, assento_id: int) -> list[str]:
    import crc_carga as CRC
    assento = banco(con).um("SELECT * FROM rc_assentos WHERE id = %s", (assento_id,))
    if not assento:
        return []
    faltas = CRC.o_que_falta(con, dict(assento), CRC._pessoas_do_assento(con, assento_id))
    return [r for r in dict.fromkeys(resumo_da_falta(f) for f in faltas) if r]


# ------------------------------------------------------------- o dia

def montar(con, hoje: date, *, usuario_id: int | None = None) -> dict:
    """O «Meu dia» de uma pessoa (`usuario_id`) ou da casa (None). SÓ LÊ.

    Devolve:
      hoje      [ {ato, itens} ] — os atos de hoje, com o que falta E o que já
                se fez (o item feito vem com `feito=True`)
      anterior  [ {ato, itens} ] — de antes, ainda no prazo legal
      extra     [ item ]         — prazo legal vencido (segue nos avisos e tarefas)
      feitos, nascidos           — o progresso de hoje
      pessoas   {uid: {nome, hoje, anterior, extra}} — a conta por pessoa
      erros     [texto]          — a fonte que não deu para ler
    """
    erros: list[str] = []
    gente = Pessoas(con)
    pendentes = _pendentes(con, hoje, erros)
    try:
        atos_hoje = _atos_de_hoje(con, hoje)
        devidas = _devidas_de_hoje(con, atos_hoje)
    except Exception as falha:                            # noqa: BLE001 — vira aviso na tela
        erros.append(f"atos de hoje: {str(falha) or falha.__class__.__name__}")
        atos_hoje, devidas = [], {}
    retidos: dict[int, str] = {}
    try:
        import gestor_cargas_rcpn as GCR
        retidos = GCR.retidos(con)
    except Exception as falha:                            # noqa: BLE001
        erros.append(f"retidos: {str(falha) or falha.__class__.__name__}")

    chaves = {(p["tabela"], p["ato_id"]) for p in pendentes} | set(devidas)
    atos = _atos(con, chaves)
    for ato in atos.values():
        ato["dono_id"], ato["dono_como"] = gente.dono(ato["criado_por"])
        ato["dono_nome"] = gente.nome(ato["dono_id"])
        ato["retido"] = retidos.get(ato["assento_id"], "")

    itens: list[dict] = []
    abertas: dict[tuple[str, int], set[str]] = {}
    for p in pendentes:
        ato = atos.get((p["tabela"], p["ato_id"]))
        if ato is None:
            continue
        lavrado = _dia(p.get("data")) or ato["data"]
        item = {**OBRIGACOES[p["obrigacao"]], "obrigacao": p["obrigacao"], "ato": ato,
                "lavrado": lavrado, "prazo_legal": p["prazo"],
                "nivel": nivel(lavrado, p["prazo"], hoje), "feito": False,
                "detalhe": p.get("detalhe", ""), "espera": []}
        itens.append(item)
        abertas.setdefault((p["tabela"], p["ato_id"]), set()).add(p["obrigacao"])

    # Os feitos de hoje: o que o ato devia gerar e já não está pendente.
    for k, obrigacoes in devidas.items():
        ato = atos.get(k)
        if ato is None:
            continue
        for o in obrigacoes - abertas.get(k, set()):
            itens.append({**OBRIGACOES[o], "obrigacao": o, "ato": ato, "lavrado": ato["data"],
                          "prazo_legal": None, "nivel": HOJE, "feito": True,
                          "detalhe": "", "espera": []})

    pessoas: dict[int | None, dict] = {}
    for i in itens:
        if i["feito"]:
            continue
        uid = i["ato"]["dono_id"]
        conta = pessoas.setdefault(uid, {"nome": i["ato"]["dono_nome"], HOJE: 0,
                                         ANTERIOR: 0, EXTRAORDINARIO: 0})
        conta[i["nivel"]] += 1

    if usuario_id is not None:
        itens = [i for i in itens if i["ato"]["dono_id"] == int(usuario_id)]

    # O dado que falta para a CRC, só no que ainda está no prazo (é pouco).
    for i in itens:
        if i["obrigacao"] == "CRC" and not i["feito"] and i["nivel"] != EXTRAORDINARIO:
            try:
                i["espera"] = _o_que_falta_na_crc(con, i["ato"]["assento_id"])
            except Exception as falha:                    # noqa: BLE001
                erros.append(f"o que falta na CRC: {str(falha) or falha.__class__.__name__}")

    def _agrupar(lista: list[dict]) -> list[dict]:
        grupos: dict[tuple[str, int], dict] = {}
        for i in lista:
            g = grupos.setdefault((i["ato"]["tabela"], i["ato"]["id"]),
                                  {"ato": i["ato"], "itens": []})
            g["itens"].append(i)
        for g in grupos.values():
            g["itens"].sort(key=lambda i: (i["feito"], ORDEM.index(i["obrigacao"])))
            g["abertos"] = sum(1 for i in g["itens"] if not i["feito"])
        return sorted(grupos.values(),
                      key=lambda g: (g["ato"]["data"] or hoje, g["ato"]["hora"], g["ato"]["id"]))

    do_hoje = [i for i in itens if i["nivel"] == HOJE]
    return {
        "hoje": _agrupar(do_hoje),
        "anterior": _agrupar([i for i in itens if i["nivel"] == ANTERIOR]),
        "extra": sorted([i for i in itens if i["nivel"] == EXTRAORDINARIO],
                        key=lambda i: (i["prazo_legal"] or hoje, i["ato"]["id"])),
        "feitos": sum(1 for i in do_hoje if i["feito"]),
        "nascidos": len(do_hoje),
        "pessoas": pessoas,
        "erros": erros,
        "dia": hoje,
    }


def dia_anterior_util(hoje: date) -> date:
    """O último dia útil antes de hoje — o rótulo «Ficou de sexta». Só calcula."""
    from ri_schema import eh_dia_util
    d = hoje - timedelta(days=1)
    while not eh_dia_util(d):
        d -= timedelta(days=1)
    return d
