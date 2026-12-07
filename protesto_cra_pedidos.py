"""OS PEDIDOS DA CRA NO CLIQUE DO DIA — desistência (DP), cancelamento (CP) e
autorização (AC/AD), trazidos no mesmo clique em que a escrevente já traz a
remessa.

O QUE MOTIVOU (29/10/2026, medido só com leitura na produção)
    Desde a virada de 14/10/2026, o registro das Centrais (`centrais_log`,
    central CRA) tem Confirmacao (2), RemessaPendente (9), Retorno (31) e
    TituloComplemento (2) — e NENHUMA chamada a `Desistencia`, `Cancelamento`
    ou `Autorizacao`. `pt_desistencias` está vazia, e nenhum ato DESISTENCIA
    foi lançado pelo sistema desde a virada. Se algum credor desistiu ou
    autorizou cancelamento pela CRA nesse tempo, o sistema não soube — e um
    título desistido pode ter sido protestado. A ordem do oficial é simplificar
    sem nunca deixar título para trás: o clique diário da remessa passa a
    trazer tudo.

NUNCA BAIXAR SEM RECEBER
    As três operações estão em `cra21_api.OPERACOES_QUE_ESCREVEM`: baixar pode
    marcar o arquivo como baixado do lado da CRA. Por isso a resposta INTEIRA
    se grava em `pt_cra_consultas`, numa transação própria, LOGO DEPOIS da
    rede e ANTES de qualquer leitura. Se o banco recusar, ela vai para um
    arquivo na pasta dos arquivos; se o disco também recusar, ela volta à tela
    (`bruto_sem_lugar`) para não sumir das duas pontas. Só depois se lê.

    E NUNCA SE REPETE DEPOIS DE FALHA INCERTA. Cada operação vai UMA vez por
    clique, como a remessa: a falha de rede numa operação que escreve não se
    sabe se a CRA marcou — `cra21_api` já não repete sozinha, e este módulo
    também não. A falha incerta vira PENDÊNCIA («confira no portal da CRA»),
    porque o arquivo pode ter sido marcado como baixado e não ter chegado.

«NADA VEIO» TAMBÉM É REGISTRO
    A consulta que volta com o relatório de «não existe ... na data
    informada» (0006 na desistência, 0007 no cancelamento — página
    «Mensagens» do manual da P21) é uma linha `NADA`, e vai à auditoria como
    `cra_baixar` — a mesma ação que o roteiro do protesto já lê para saber se
    a consulta foi feita. O código de «nada» da AUTORIZAÇÃO não está no
    manual: até ele aparecer, a resposta de relatório na autorização é `AVISO`
    (amarelo), com o código e a frase da CRA, e não «nada» por palpite.

O NOME DO ARQUIVO PEDIDO
    `userArq` é o nome FEBRABAN (manual da P21, «Nomenclatura de arquivos»):
    prefixo + apresentante + dia + mês + `.AA` + sequência. Para trazer de
    TODOS os apresentantes, o apresentante vai `000` — é o precedente do
    E-Ofício nesta casa (as 47 remessas de 2026 da pasta «8. CRA» se chamam
    `B000ddmm.26s`, e a desistência de 26/08/2022 do apresentante 1LV veio
    como `DP0002608.221`) e é como `cra21_api.remessas_pendentes` já pede. O
    manual diz que a CRA confere o prefixo e a data.

O QUE SE FAZ COM O QUE VEIO
    DP — o arquivo se guarda e cada título que cabe vira PENDÊNCIA. O ato e
        o selo só saem na ficha, depois do pagamento no caixa. Título já
        PROTESTADO continua o caso grave. Título INTIMADO vem destacado para
        não ser protestado antes desse pagamento.
    CP, AC e AD — NÃO se lavram sozinhos: o cancelamento (e a desistência
        autorizada) exige o pagamento das custas pelo devedor. Cada título vira
        uma pendência, visível na ficha e na lista, com o arquivo guardado, até
        a escrevente lavrar o ato ou registrar por que não lavra.

A AUTORIZAÇÃO DE CANCELAMENTO ESPERA O DEVEDOR (decisão do oficial, 30/10/2026)
    A AC de título PROTESTADO depende de o devedor pagar as custas, e a casa não
    tem o que fazer até lá. Ela nasce AGUARDANDO_DEVEDOR: não conta como pendência
    do dia, não prende o encerramento, e continua em «Pedidos da CRA» e na ficha.
    As que nasceram PENDENTE antes desta regra valem o mesmo, sem gravar nada: quem
    decide é `_espera_o_devedor`, na leitura. Se o título deixar de estar
    PROTESTADO sem ser cancelado, ela volta a cobrar. DP e CP não mudam.

UMA PENDÊNCIA SE FECHA DE DOIS JEITOS
    Pelo ato: o título chega à situação que o pedido pede (DESISTIDO para DP
    e AD, CANCELADO para CP e AC) — isso se mede na leitura, sem gravar nada.
    Ou pela escrevente, que registra o motivo de não lavrar (`tratar_pedido`).
    A desistência de título já protestado só o oficial ou o substituto
    encerram: manter um protesto de que o credor desistiu é decisão de quem
    responde pela serventia.
"""
from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
from datetime import date
import hashlib
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Callable, Iterator
import uuid

from bd_nativo import banco
import centrais_cred as CRED
import centrais_http as HTTP
import cra21_api as CRA
import protesto as PT
import protesto_desistencia as DS


class PedidoCraError(ValueError):
    """Erro de regra dos pedidos da CRA, com a frase pronta para o balcão."""


# AS TRÊS CONSULTAS, NA ORDEM DO CLIQUE. `o_que` é a opção de
# `cra21_web._trazer` — a MESMA porta da remessa, de propósito: quem simula a
# CRA num teste simula as quatro de uma vez, e nenhuma chamada escapa para a
# Central de verdade. `com_imagem` pede o anexo (a carta de anuência vem em
# `t10`, segundo o manual): sem ele, a pendência ficaria sem o papel que a
# fundamenta.
CONSULTAS: tuple[dict, ...] = (
    {"tipo": "DP", "operacao": "Desistencia", "o_que": "desistencias",
     "com_imagem": False, "rotulo": "Desistências (DP)"},
    {"tipo": "CP", "operacao": "Cancelamento", "o_que": "cancelamentos",
     "com_imagem": True, "rotulo": "Cancelamentos (CP)"},
    {"tipo": "AC", "operacao": "Autorizacao", "o_que": "autorizacoes",
     "com_imagem": True, "rotulo": "Autorizações de cancelamento (AC)"},
)
OPERACAO_DO_TIPO = {c["tipo"]: c["operacao"] for c in CONSULTAS}

# O «NADA VEIO» DE CADA OPERAÇÃO, do manual da P21 (página «Mensagens»). A
# autorização não tem código lá: o dela é o medido na produção (abaixo).
NADA_VEIO: dict[str, frozenset[str]] = {
    "DP": frozenset({"0006"}),
    "CP": frozenset({"0007"}),
    # A AUTORIZAÇÃO TEM O SEU «NADA» — medido em 04/12/2026 na produção (PR012,
    # PR6): 45 das 56 consultas de AC desde 30/10 voltaram com o relatório
    # código 0008, «NÃO EXISTEM AUTORIZAÇÕES PARA OS PARÂMETROS INFORMADOS», e
    # eram contadas como AVISO («código não medido»). As outras 11 trouxeram
    # arquivo. Nenhuma voltou com outro código.
    "AC": frozenset({"0008"}),
}
# OS CÓDIGOS QUE DIZEM QUE O PEDIDO ESTAVA ERRADO — medidos na homologação em
# 12/09/2026 (`cra21_api.CODIGOS_MEDIDOS`): nome inválido e XML corrompido.
PEDIDO_RECUSADO = frozenset({"0002", "10000"})

# O resultado de cada consulta.
GUARDADO = "GUARDADO"      # o bruto entrou e a leitura não terminou
RECEBIDO = "RECEBIDO"      # veio arquivo, e ele foi lido
NADA = "NADA"              # a CRA disse que não há nada
AVISO = "AVISO"            # a CRA respondeu algo cujo sentido não está medido
FALHA = "FALHA"            # não houve resposta utilizável
NAO_LIDO = "NAO_LIDO"      # veio arquivo, ficou guardado, e não se leu
# Outra consulta da mesma operação estava chamando a CRA: esta NÃO chamou, e
# não grava linha em `pt_cra_consultas` (T040, ajustes de 02/12/2026).
EM_ANDAMENTO = "EM_ANDAMENTO"
RESULTADOS_QUE_PEDEM_ACAO = (GUARDADO, NAO_LIDO)

# O estado de cada pedido (um por título).
PENDENTE = "PENDENTE"
AGUARDANDO_DEVEDOR = "AGUARDANDO_DEVEDOR"  # a AC, até o devedor pagar as custas
ESTADOS_ABERTOS = (PENDENTE, AGUARDANDO_DEVEDOR)
APLICADO = "APLICADO"      # o sistema lavrou (só a desistência)
RESOLVIDO = "RESOLVIDO"    # o título já estava como o pedido pede
TRATADO = "TRATADO"        # a escrevente registrou por que não lavra

# A SITUAÇÃO QUE FECHA CADA PEDIDO.
SITUACAO_QUE_FECHA = {"DP": "DESISTIDO", "AD": "DESISTIDO",
                      "CP": "CANCELADO", "AC": "CANCELADO"}

# O DESTAQUE. PROTESTADO é o caso grave; INTIMADO é a desistência que chegou
# a tempo, por pouco.
GRAVE = "PROTESTADO"
POR_POUCO = "INTIMADO"

# Quantas letras o motivo de não lavrar precisa ter. Não é a afirmação
# expressa da casa (30 letras e a fórmula): aqui não se insiste num erro, se
# registra uma decisão — mas «ok» não é motivo.
MINIMO_DE_LETRAS = 15

# Quem encerra a desistência de título já protestado sem lavrar nada.
QUEM_ENCERRA_O_GRAVE = ("ADMIN", "MANAGER")

# DESDE QUANDO SE CONTA: a virada do protesto para o sistema.
VIRADA = "2026-10-14"

# O nome na tela de cada tipo.
NOME_DO_TIPO = {"DP": "desistência", "CP": "pedido de cancelamento",
                "AC": "autorização de cancelamento",
                "AD": "autorização de desistência"}


# ------------------------------------------------------------ o nome


def _dia(dia: Any) -> date:
    if isinstance(dia, date):
        return dia
    return date.fromisoformat(str(dia or "")[:10])


def nome_do_pedido(tipo: str, dia: Any) -> str:
    """`DP0002910.261` — prefixo + `000` + dia + mês + `.AA` + `1`."""
    d = _dia(dia)
    return f"{tipo}000{d:%d%m}.{d:%y}1"


# -------------------------------------------------------- classificar

_RAIZ = re.compile(r"^\s*(?:<\?xml[^>]{0,500}\?>\s*)?<([A-Za-z_][\w.-]{0,60})")
_CODIGO = re.compile(r"<codigo[^>]{0,100}>(.{0,40}?)</codigo>",
                     re.DOTALL | re.IGNORECASE)
_OCORRENCIA = re.compile(
    r"<(?:ocorrencia|mensagem)[^>]{0,100}>(.{0,500}?)</(?:ocorrencia|mensagem)>",
    re.DOTALL | re.IGNORECASE)


#: O fim da frase da resposta vazia, que só vale quando a consulta entrou no
#: banco: `_fora_do_banco` o tira (T051).
_FICOU_REGISTRADA = "; a consulta ficou registrada"


def classificar(tipo: str, bruto: str) -> tuple[str, str | None, str]:
    """O que a CRA respondeu, sem ler título nenhum: (resultado, código, frase).

    `resultado` é NADA, AVISO, FALHA, ou `None` quando veio conteúdo a ler.
    Só olha a RAIZ: um relatório ou um erro da Central é a resposta inteira, e
    não uma palavra solta no meio de um arquivo.
    """
    texto = str(bruto or "").lstrip("\ufeff").strip()
    if not texto:
        return (AVISO, None,
                "a CRA respondeu vazio — o que isso quer dizer nesta "
                "operação não está medido" + _FICOU_REGISTRADA)
    achado = _RAIZ.match(texto)
    raiz = (achado.group(1).lower() if achado else "")
    if raiz not in ("relatorio", "erro"):
        return None, None, ""
    codigo_achado = _CODIGO.search(texto)
    codigo = codigo_achado.group(1).strip() if codigo_achado else None
    frase_achada = _OCORRENCIA.search(texto)
    frase = (frase_achada.group(1).strip() if frase_achada else "") or \
        "sem a frase da Central"
    com_codigo = f"{frase} (código {codigo})" if codigo else frase
    if raiz == "erro":
        return FALHA, codigo, f"a CRA recusou: {com_codigo}"
    if codigo and codigo in NADA_VEIO.get(tipo, frozenset()):
        return NADA, codigo, f"nada veio — {com_codigo}"
    if codigo and codigo in PEDIDO_RECUSADO:
        return FALHA, codigo, f"a CRA recusou o pedido: {com_codigo}"
    return (AVISO, codigo,
            f"a CRA respondeu com um relatório: {com_codigo} — este código "
            f"não está medido para esta operação; confira na CRA")


def _falha_incerta(erro: BaseException) -> bool:
    """A falha em que NÃO se sabe se a CRA marcou o arquivo como baixado.

    É CERTA só a que não chegou a pedir nada: sem credencial, endereço que não
    é https, nome recusado aqui — e a credencial que a CRA recusou (401), que
    não passa da porta. É INCERTA a de transporte (`cra21_api._bater` a
    encadeia a `CentralHttpError`), a resposta fora do combinado
    (`CraRecusou`: falha SOAP, resposta sem `<return>` — a Central pode ter
    feito o trabalho e devolvido outra coisa) e qualquer outra que este
    módulo não conheça. Na dúvida, pendência: quem confere no portal encerra.
    """
    if isinstance(erro, CRED.CredencialError):
        return False
    if isinstance(erro, CRA.CraRecusou):
        return True
    if isinstance(erro, CRA.CraError):
        return isinstance(erro.__cause__, HTTP.CentralHttpError)
    return True


# ----------------------------------------------------------- guardar


def _hash(bruto: str) -> str:
    return hashlib.sha256(bruto.encode("utf-8", errors="surrogatepass")
                          ).hexdigest()


def _gravar_em_disco(pasta: Any, consulta: dict, nome: str, bruto: str,
                     agora: str) -> Path:
    """A reserva do bruto quando o banco recusou. O nome é todo nosso.

    OS BYTES SÃO OS DO BANCO (T051): sem tradução de fim de linha
    (`newline=""`), o arquivo é exatamente `bruto` em UTF-8, e o hash dele
    bate com o `hash_bruto` que a mesma resposta ganha ao entrar no banco —
    no Windows o modo texto gravava CR CR LF onde a CRA mandou CR LF.
    """
    marca = re.sub(r"[^0-9]", "", str(agora))[:14] or "0"
    seguro = re.sub(r"[^A-Za-z0-9._-]", "_", nome)[:40]
    destino = Path(pasta) / PASTA_DA_RESERVA
    destino.mkdir(parents=True, exist_ok=True)
    arquivo = destino / f"{marca}_{consulta['tipo']}_{seguro}.txt"
    arquivo.write_text(bruto, encoding="utf-8", errors="surrogatepass",
                       newline="")
    return arquivo


# ------------------------------------------ as respostas fora do banco
#
# A RESERVA NÃO TINHA LEITOR (T051, 07/12/2026). O bruto que o banco recusava
# ia para `cra_pedidos/` e nenhuma tela o mostrava: sem linha em
# `pt_cra_consultas`, nenhuma pendência nascia. Se fosse uma desistência de
# verdade — que a CRA já marcou como baixada —, a única cópia ficaria num
# arquivo que ninguém abre. Agora «Pedidos da CRA» lista a pasta.

#: A pasta da reserva, dentro da pasta dos arquivos (`_gravar_em_disco`).
PASTA_DA_RESERVA = "cra_pedidos"
_NOME_DA_RESERVA = re.compile(r"^(\d{1,14})_([A-Z]{2})_([A-Za-z0-9._-]{0,40})\.txt$")


def _quando_da_marca(marca: str) -> str:
    if len(marca) < 12:
        return marca
    return (f"{marca[0:4]}-{marca[4:6]}-{marca[6:8]}T{marca[8:10]}:"
            f"{marca[10:12]}" + (f":{marca[12:14]}" if len(marca) >= 14 else ""))


#: Quanto do conteúdo a tela mostra de cada resposta fora do banco. O arquivo
#: inteiro continua na pasta; a tela é para saber o que veio.
MOSTRA_NA_TELA = 6000

#: Quantas respostas SEM pendência (nada veio, aviso, a que já está no banco)
#: a tela mostra. A que pede ação aparece SEMPRE, fora desta conta.
APAGADAS_NA_TELA = 50


def _uma_da_reserva(raiz: Path, nome_do_arquivo: str) -> dict:
    """Uma resposta da reserva, lida e classificada. Nunca estoura.

    LÊ OS BYTES (T051, verificação do #741): o hash é o dos bytes, que é o do
    banco (`_hash` do mesmo texto em UTF-8) — ler em modo texto trocava
    CR LF por LF e a resposta CRLF nunca saía do vermelho. E o arquivo
    ilegível (UTF-8 cortado, sem permissão, link) vira linha vermelha, e não
    erro da tela inteira.
    """
    marca, tipo, pedido = _NOME_DA_RESERVA.match(nome_do_arquivo).groups()
    linha = {"arquivo": nome_do_arquivo, "tipo": tipo, "nome": pedido,
             "quando": _quando_da_marca(marca), "tamanho": None,
             "resultado": None, "codigo": None, "frase": "",
             "com_conteudo": True, "hash": None, "conteudo": "",
             "cortado": False, "no_banco": False, "pede_acao": True,
             # O que não se leu inteiro pede outro título na tela: «veio
             # conteúdo» seria afirmar o que não se sabe (T051, seguimento).
             "nao_abriu": False}
    caminho = raiz / nome_do_arquivo
    try:
        # O LINK NÃO SE SEGUE: a reserva é só do que `_gravar_em_disco` grava.
        if caminho.is_symlink():
            linha["frase"] = "o arquivo não abriu: é um atalho, e não uma resposta gravada aqui"
            linha["nao_abriu"] = True
            return linha
        dados = caminho.read_bytes()
    except OSError as erro:
        linha["frase"] = f"o arquivo não abriu: {erro}"
        linha["nao_abriu"] = True
        return linha
    try:
        bruto = dados.decode("utf-8", errors="surrogatepass")
        estragado = ""
    except UnicodeDecodeError as erro:
        bruto = dados.decode("utf-8", errors="replace")
        estragado = f"o arquivo não abriu inteiro (UTF-8 inválido: {erro.reason})"
    resultado, codigo, frase = classificar(tipo, bruto)
    if estragado:
        # Arquivo cortado não se classifica: pode ser o começo de qualquer coisa.
        resultado, codigo, frase = None, None, estragado
    linha.update({"tamanho": len(bruto), "resultado": resultado, "codigo": codigo,
                  "frase": frase or "veio arquivo com conteúdo, que não foi lido",
                  "com_conteudo": resultado is None,
                  "hash": hashlib.sha256(dados).hexdigest(),
                  "conteudo": bruto[:MOSTRA_NA_TELA] if resultado is None else "",
                  "cortado": resultado is None and len(bruto) > MOSTRA_NA_TELA,
                  "nao_abriu": bool(estragado)})
    return linha


def respostas_fora_do_banco(con, pasta: Any, *,
                            limite: int = APAGADAS_NA_TELA) -> list[dict]:
    """As respostas da CRA que ficaram SÓ no disco, mais novas primeiro. Só LÊ.

    Cada uma diz o que a CRA respondeu (`classificar`) e se o MESMO conteúdo
    está no banco (pelo hash, de uma consulta de antes ou de depois).
    `pede_acao` é a resposta com conteúdo que não está no banco: essa é
    pendência de verdade, vem com o `conteudo` (até `MOSTRA_NA_TELA`
    caracteres) e aparece SEMPRE. O `limite` corta só as outras — antes, o
    corte vinha antes de classificar, e uma desistência sumia atrás de
    cinquenta «nada veio» (verificação do #741).
    """
    if not pasta:
        return []
    raiz = Path(pasta) / PASTA_DA_RESERVA
    try:
        nomes = sorted((a.name for a in raiz.glob("*.txt")
                        if _NOME_DA_RESERVA.match(a.name)), reverse=True)
    except OSError:
        return []
    todas = [_uma_da_reserva(raiz, n) for n in nomes]
    hashes = sorted({s["hash"] for s in todas if s["hash"]})
    ja: set[str] = set()
    if hashes and banco(con).tem_tabela("pt_cra_consultas"):
        for i in range(0, len(hashes), 500):
            parte = hashes[i:i + 500]
            ja |= {r["hash_bruto"] for r in banco(con).ler(
                "SELECT DISTINCT hash_bruto FROM pt_cra_consultas WHERE hash_bruto IN ("
                + ",".join(["%s"] * len(parte)) + ")", tuple(parte))}
    for s in todas:
        s["no_banco"] = bool(s["hash"]) and s["hash"] in ja
        s["pede_acao"] = s["com_conteudo"] and not s["no_banco"]
    apagadas = [s for s in todas if not s["pede_acao"]][:max(0, int(limite))]
    mostrar = {id(s) for s in apagadas}
    return [s for s in todas if s["pede_acao"] or id(s) in mostrar]


# --------------------------------- conferir a resposta fora do banco (A4)
#
# A VERMELHA SÓ SAÍA SE A CRA MANDASSE O MESMO ARQUIVO DE NOVO (verificação do
# #741, A4; escolha do titular em 07/12/2026: «neste PR»). Baixar pela API
# marca o arquivo como baixado do lado de lá, e a casa conferia no portal ou
# lavrava à mão sem ter como dizer isso ao sistema — a linha ficava vermelha
# para sempre, e só o TI apagando o arquivo resolvia. É também a saída para os
# arquivos que o Windows gravou em modo texto antes desta correção (CR CR LF),
# que nunca casam pelo hash com o que entrou no banco.
#
# O ARQUIVO NÃO SE APAGA: vai para `conferidas/`, com a decisão ao lado
# (`.conferida.json`: quem, quando, por quê e o hash). Quem chama registra a
# auditoria. Só o oficial e o substituto (`QUEM_ENCERRA_O_GRAVE`): pode ser
# uma desistência que a casa decidiu não lavrar.

#: Para onde vai a resposta da reserva que alguém conferiu.
PASTA_DAS_CONFERIDAS = "conferidas"


def conferir_resposta_fora_do_banco(pasta: Any, nome_do_arquivo: str, *,
                                    motivo: Any, agora: str,
                                    usuario: str | None, papel: str) -> dict:
    """Tira da lista uma resposta da reserva que alguém conferiu. ESCREVE no
    disco (e não no banco). `PedidoCraError` com a frase para a tela."""
    if papel not in QUEM_ENCERRA_O_GRAVE:
        raise PedidoCraError("Só o oficial ou o substituto registram a "
                             "conferência de uma resposta que não entrou no banco.")
    texto = _conferir_motivo(motivo)
    nome = str(nome_do_arquivo or "").strip()
    if not pasta or not _NOME_DA_RESERVA.match(nome):
        raise PedidoCraError("Essa resposta não está na pasta da reserva.")
    raiz = Path(pasta) / PASTA_DA_RESERVA
    # O NOME VEM DA PASTA, E NÃO DO FORMULÁRIO (CodeQL py/path-injection, no
    # #741): a regex já barra a barra, mas o caminho só se monta com o nome
    # que a própria pasta devolve — o do formulário só serve para achá-lo.
    try:
        listados = list(raiz.iterdir())
    except OSError:
        listados = []
    achado = next((a for a in listados if a.name == nome), None)
    if achado is None and any(a.name.lower() == nome.lower() for a in listados):
        # A FRASE NÃO MENTE (verificação do #746): o arquivo está lá, só com
        # outra caixa — e o nome tem de ser o exato.
        raise PedidoCraError("Esse nome não é exatamente o do arquivo da "
                             "reserva (maiúsculas e minúsculas): recarregue "
                             "a tela e tente de novo.")
    if achado is None or not (achado.is_file() or achado.is_symlink()):
        raise PedidoCraError("Essa resposta não está mais na pasta da reserva — "
                             "alguém já a conferiu?")
    nome, origem = achado.name, achado
    linha = _uma_da_reserva(raiz, nome)
    destino = raiz / PASTA_DAS_CONFERIDAS
    destino.mkdir(parents=True, exist_ok=True)
    if (destino / nome).exists():
        raise PedidoCraError("Já há uma resposta conferida com este nome; "
                             "avise o TI.")
    registro = {"arquivo": nome, "tipo": linha["tipo"], "nome": linha["nome"],
                "recebida_em": linha["quando"], "resultado": linha["resultado"],
                "hash": linha["hash"], "motivo": texto, "conferida_por": usuario,
                "papel": papel, "conferida_em": agora}
    # A DECISÃO RESERVA O NOME (reconferência do #741, R1 e R2): o `.json`
    # nasce só se não existir («x»), e o segundo clique simultâneo para aqui,
    # sem trocar o autor do primeiro. Se o arquivo não puder ser movido, a
    # decisão sai junto — não fica `.json` de uma resposta que segue vermelha.
    decisao = destino / f"{nome}.conferida.json"
    try:
        with decisao.open("x", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False, indent=1))
    except FileExistsError:
        raise PedidoCraError("Outra pessoa já está registrando a conferência "
                             "desta resposta.") from None
    try:
        os.replace(origem, destino / nome)
    except OSError:
        decisao.unlink(missing_ok=True)
        raise
    return registro


#: Quantas conferidas a tela mostra, das mais novas.
CONFERIDAS_NA_TELA = 50
#: O motivo que a tela mostra: a rota de conferir já limita o que grava, mas
#: um `.conferida.json` posto à mão não passa por ela (verificação do #746, D5).
MOTIVO_NA_TELA = 500


def respostas_conferidas(pasta: Any, *, limite: int = CONFERIDAS_NA_TELA) -> list[dict]:
    """As respostas da reserva que alguém conferiu, mais novas primeiro. Só LÊ.

    É a decisão gravada ao lado de cada uma (`.conferida.json`): quem, quando,
    por quê. A tela de «Pedidos da CRA» as mostra sem botão nenhum — a
    conferência não se desfaz por ela (T051, R4 da verificação do #741).
    Decisão que não se lê vira linha com o aviso, e não erro da tela.
    """
    if not pasta:
        return []
    raiz = Path(pasta) / PASTA_DA_RESERVA / PASTA_DAS_CONFERIDAS
    try:
        decisoes = [a for a in raiz.glob("*.conferida.json")
                    if not a.is_symlink()]
    except OSError:
        return []
    saida = []
    for arquivo in decisoes:
        nome = arquivo.name[:-len(".conferida.json")]
        try:
            dados = json.loads(arquivo.read_bytes().decode("utf-8", errors="replace"))
            if not isinstance(dados, dict):
                raise ValueError("não é um registro")
        except (OSError, ValueError) as erro:
            dados = {"motivo": f"a decisão não se lê: {erro}"}
        saida.append({"arquivo": nome, "tipo": dados.get("tipo") or nome[15:17],
                      "nome": dados.get("nome") or "",
                      "recebida_em": dados.get("recebida_em") or "",
                      "resultado": dados.get("resultado"),
                      "motivo": _cortar(dados.get("motivo"), MOTIVO_NA_TELA),
                      "conferida_por": dados.get("conferida_por") or "",
                      "papel": str(dados.get("papel") or ""),
                      "hash": str(dados.get("hash") or ""),
                      "conferida_em": str(dados.get("conferida_em") or "")})
    saida.sort(key=lambda d: (d["conferida_em"], d["arquivo"]), reverse=True)
    return saida[:max(0, int(limite))]


def _guardar_bruto(transacao: Callable[[], AbstractContextManager], consulta: dict,
                   nome: str, bruto: str, *, agora: str, usuario: str | None,
                   pasta_reserva: Any) -> tuple[int | None, str | None, str]:
    """Grava a resposta INTEIRA antes de qualquer leitura. Nunca estoura.

    Devolve (consulta_id, onde ficou, erro). `onde` é «banco», o caminho do
    arquivo de reserva, ou None quando nem o banco nem o disco aceitaram.
    """
    try:
        with transacao() as con:
            novo = banco(con).escrever(
                """INSERT INTO pt_cra_consultas(tipo, operacao, nome_pedido,
                       pedida_em, pedida_por, resultado, bruto, hash_bruto,
                       tamanho)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (consulta["tipo"], consulta["operacao"], nome, agora, usuario,
                 GUARDADO, bruto, _hash(bruto), len(bruto)))
        return int(novo[0]["id"]), "banco", ""
    except Exception as erro:  # noqa: BLE001 — o bruto não pode sumir
        falha = f"{type(erro).__name__}: {erro}"
    if pasta_reserva:
        try:
            caminho = _gravar_em_disco(pasta_reserva, consulta, nome, bruto,
                                       agora)
            return None, str(caminho), falha
        except OSError as erro:
            falha += f"; e o disco também recusou: {erro}"
    return None, None, falha


def _anotar(con, consulta_id: int | None, **campos: Any) -> None:
    """O resultado da consulta, na linha dela."""
    if consulta_id is None or not campos:
        return
    nomes = sorted(campos)
    banco(con).escrever(
        f"UPDATE pt_cra_consultas SET {', '.join(f'{n} = %s' for n in nomes)} "
        f"WHERE id = %s",
        (*[campos[n] for n in nomes], int(consulta_id)))


def _registrar_falha(transacao, consulta: dict, nome: str, *, agora: str,
                     usuario: str | None, mensagem: str,
                     incerta: bool) -> int | None:
    """A consulta que não trouxe nada, registrada. Nunca estoura."""
    try:
        with transacao() as con:
            novo = banco(con).escrever(
                """INSERT INTO pt_cra_consultas(tipo, operacao, nome_pedido,
                       pedida_em, pedida_por, resultado, mensagem, incerta,
                       tamanho)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0) RETURNING id""",
                (consulta["tipo"], consulta["operacao"], nome, agora, usuario,
                 FALHA, mensagem[:2000], 1 if incerta else 0))
        return int(novo[0]["id"])
    except Exception:  # noqa: BLE001 — a frase já vai à tela
        return None


# ----------------------------------------------------------- receber


def _chave(tipo: str, protocolo: Any, numero: Any, titulo_id: Any) -> str:
    return (f"{tipo}|{str(protocolo or '').strip()}|"
            f"{DS.numero_comparavel(numero)}|{titulo_id or '-'}")


def _gravar_pedido(con, *, consulta_id: int, tipo: str, pedido: dict,
                   titulo: dict | None, estado: str, explicacao: str,
                   agora: str, destaque: str | None = None,
                   ato_id: int | None = None) -> int | None:
    """Uma linha por título (ou por pedido sem título). O MESMO pedido que
    volta noutro arquivo não entra de novo — a chave é tipo, protocolo, número
    e título."""
    linha = banco(con).escrever(
        """INSERT INTO pt_cra_pedidos(consulta_id, tipo, chave, protocolo,
               data_protocolo, numero_titulo, devedor_nome, valor_centavos,
               titulo_id, situacao_ao_chegar, destaque, estado, explicacao,
               ato_id, tem_anexo, recebido_em)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (chave) DO NOTHING RETURNING id""",
        (int(consulta_id), tipo,
         _chave(tipo, pedido.get("protocolo"), pedido.get("numero_do_titulo"),
                (titulo or {}).get("id")),
         pedido.get("protocolo") or None, pedido.get("data"),
         pedido.get("numero_do_titulo") or None,
         pedido.get("devedor_nome") or None, pedido.get("valor_centavos"),
         (titulo or {}).get("id"), (titulo or {}).get("situacao"), destaque,
         estado, explicacao[:2000], ato_id,
         1 if pedido.get("tem_anexo") else 0, agora))
    return int(linha[0]["id"]) if linha else None


def _br(iso: Any) -> str:
    s = str(iso or "")[:10]
    return f"{s[8:10]}/{s[5:7]}/{s[:4]}" if len(s) == 10 else "data não lida"


def _protesto_lavrado_em(con, titulo_id: int) -> str | None:
    linha = banco(con).um(
        """SELECT data_ato FROM pt_atos
            WHERE titulo_id = %s AND tipo = 'PROTESTO' AND cancelado = 0
            ORDER BY id DESC LIMIT 1""", (int(titulo_id),))
    return (linha or {}).get("data_ato")


def receber_desistencias(con, bruto: str, *, consulta_id: int,
                         nome_arquivo: str, agora: str,
                         usuario: str | None) -> dict:
    """O arquivo DP que veio no clique. ESCREVE.

    NÃO LAVRA. A desistência e o selo só se efetivam na ficha, depois do
    pagamento no caixa. O arquivo fica guardado e cada título que cabe vira
    pendência. Título já protestado continua grave. Enquanto a pendência
    existe, a régua `protesto.desistencia_pendente` a vê: a intimação, o
    aviso, o edital e o protesto recusam, e as filas não mostram o título
    (T040).
    """
    visto = DS.conferir(con, bruto)
    nome = visto.get("nome_arquivo") or nome_arquivo
    # O MESMO ARQUIVO PODE CHEGAR DUAS VEZES (a rotina e o clique, ou a CRA
    # que serve de novo): é o mesmo arquivo, e os pedidos não se repetem
    # (`_gravar_pedido`, pela chave). Ver `DS.guardar_arquivo_uma_vez`.
    desistencia_id, novo = DS.guardar_arquivo_uma_vez(
        con, visto, nome_arquivo=nome, agora=agora, usuario=usuario)
    dia = visto.get("dia")
    resumo = {"titulos": len(visto["titulos"]), "aplicados": 0,
              "pendentes": 0, "graves": 0, "por_pouco": 0,
              "desistencia_id": desistencia_id,
              "apresentante": visto.get("apresentante_codigo"),
              "recusados": 0, "ja_lido": not novo}
    # O TÍTULO SE CONTA UMA VEZ: dois devedores do mesmo protocolo são duas
    # linhas do arquivo, e cada uma casa com os dois irmãos — o ato sai uma
    # vez por título (`aplicar`), e o resumo contava linha × título.
    contados: set[int] = set()
    for linha in visto["titulos"]:
        if not linha["titulos"]:
            _gravar_pedido(con, consulta_id=consulta_id, tipo="DP",
                           pedido=linha, titulo=None, estado=PENDENTE,
                           explicacao=linha["porque"], agora=agora)
            resumo["pendentes"] += 1
            continue
        for x in linha["titulos"]:
            tid = int(x["id"])
            ordem = PT.sustacao_em_vigor(con, tid)
            if x.get("cabe") and x["situacao"] != "PROTESTADO" and not ordem:
                por_pouco = x["situacao"] == "INTIMADO"
                _gravar_pedido(
                    con, consulta_id=consulta_id, tipo="DP", pedido=linha,
                    titulo=x, estado=PENDENTE,
                    destaque=POR_POUCO if por_pouco else None,
                    agora=agora,
                    explicacao=(
                        "A desistência da CRA chegou. O título só fica "
                        "desistido, e o selo só sai, depois do pagamento no "
                        "caixa — na ficha do título."
                        + (" Estava INTIMADO: não proteste antes desse "
                           "pagamento." if por_pouco else "")))
                if tid not in contados:
                    contados.add(tid)
                    resumo["pendentes"] += 1
                    resumo["por_pouco"] += int(por_pouco)
            elif x["situacao"] == "DESISTIDO":
                _gravar_pedido(con, consulta_id=consulta_id, tipo="DP",
                               pedido=linha, titulo=x, estado=RESOLVIDO,
                               agora=agora,
                               explicacao="O título já estava DESISTIDO.")
            elif x["situacao"] == "PROTESTADO":
                lavrado = _protesto_lavrado_em(con, tid)
                _gravar_pedido(
                    con, consulta_id=consulta_id, tipo="DP", pedido=linha,
                    titulo=x, estado=PENDENTE, destaque=GRAVE, agora=agora,
                    explicacao=(
                        f"GRAVE: o credor desistiu (arquivo de {_br(dia)}) e o "
                        f"título está PROTESTADO (protesto de "
                        f"{_br(lavrado)}). Se o protesto foi lavrado depois da "
                        f"desistência, ele não devia existir — o caminho é o "
                        f"cancelamento. Decide o oficial."))
                resumo["pendentes"] += 1
                resumo["graves"] += 1
            elif ordem:
                _gravar_pedido(
                    con, consulta_id=consulta_id, tipo="DP", pedido=linha,
                    titulo=x, estado=PENDENTE, agora=agora,
                    explicacao=(
                        "O título está SUSTADO por ordem judicial"
                        + (f" ({ordem.get('juizo')})" if ordem.get("juizo") else "")
                        + " — a desistência só se faz com autorização "
                          "judicial (Lei 9.492/1997, art. 17, § 1º)."))
                resumo["pendentes"] += 1
            else:
                _gravar_pedido(
                    con, consulta_id=consulta_id, tipo="DP", pedido=linha,
                    titulo=x, estado=PENDENTE, agora=agora,
                    explicacao=(x.get("porque")
                                or f"O título está {x['situacao']}."))
                resumo["pendentes"] += 1
    return resumo


def _tipo_da_autorizacao(arquivo: dict, titulo: dict) -> str:
    """AC ou AD. A letra `t07` diz (C cancelamento, S desistência — manual da
    P21); sem ela, a raiz ou o nome do arquivo; sem nada, AC, que é o que se
    pediu."""
    letra = str(titulo.get("reservado_90") or "").strip().upper()
    if letra == "S":
        return "AD"
    if letra == "C":
        return "AC"
    raiz = str(arquivo.get("raiz") or "")
    nome = str(arquivo.get("nome_arquivo") or "").upper()
    if raiz == "autoriza_desistencia" or nome.startswith("AD"):
        return "AD"
    return "AC"


def _explicacao_do_pedido(tipo: str, situacao: str) -> str:
    if tipo == "CP":
        base = ("A CRA mandou o pedido de cancelamento. Lavre o cancelamento "
                "quando o devedor pagar as custas, ou registre por que não.")
    elif tipo == "AD":
        base = ("O credor autorizou a desistência. Ela se lavra quando o "
                "devedor pagar as custas, ou registre por que não.")
    else:
        base = ("O credor autorizou o cancelamento (a carta de anuência vem no "
                "arquivo). Lavre o cancelamento quando o devedor pagar as "
                "custas, ou registre por que não.")
    alvo = "PROTESTADO" if tipo in ("CP", "AC") else None
    if alvo and situacao != alvo:
        base += (f" Atenção: o título está {situacao}, e cancelamento é de "
                 f"protesto lavrado.")
    return base


def receber_pedidos(con, tipo: str, bruto: str, *, consulta_id: int,
                    agora: str) -> dict:
    """O arquivo CP ou AC que veio no clique. ESCREVE só pendências.

    NADA SE LAVRA AQUI: cancelamento e desistência autorizada exigem o
    pagamento das custas pelo devedor. Cada título vira uma pendência.
    """
    arquivo = DS.ler(bruto)
    resumo = {"titulos": len(arquivo["titulos"]), "pendentes": 0,
              "resolvidos": 0, "aguardando": 0, "por_tipo": {}}
    for t in arquivo["titulos"]:
        sub = _tipo_da_autorizacao(arquivo, t) if tipo == "AC" else tipo
        resumo["por_tipo"][sub] = resumo["por_tipo"].get(sub, 0) + 1
        casados, como, todos = DS.casar(con, t)
        if not casados:
            _gravar_pedido(con, consulta_id=consulta_id, tipo=sub, pedido=t,
                           titulo=None, estado=PENDENTE, agora=agora,
                           explicacao=DS.porque_nao_casou(t, como, todos))
            resumo["pendentes"] += 1
            continue
        for x in casados:
            if x["situacao"] == SITUACAO_QUE_FECHA[sub]:
                _gravar_pedido(con, consulta_id=consulta_id, tipo=sub,
                               pedido=t, titulo=x, estado=RESOLVIDO,
                               agora=agora,
                               explicacao=f"O título já estava {x['situacao']}.")
                resumo["resolvidos"] += 1
            elif sub == "AC" and x["situacao"] == GRAVE:
                _gravar_pedido(con, consulta_id=consulta_id, tipo=sub,
                               pedido=t, titulo=x, estado=AGUARDANDO_DEVEDOR,
                               agora=agora,
                               explicacao=_explicacao_do_pedido(
                                   sub, x["situacao"]))
                resumo["aguardando"] += 1
            else:
                _gravar_pedido(con, consulta_id=consulta_id, tipo=sub,
                               pedido=t, titulo=x, estado=PENDENTE,
                               agora=agora,
                               explicacao=_explicacao_do_pedido(
                                   sub, x["situacao"]))
                resumo["pendentes"] += 1
    return resumo


# ----------------------------------------------------- o clique do dia


def _frase(c: dict, linha: dict) -> tuple[str, str]:
    """A frase e a cor do aviso de cada consulta, para a tela.

    A MENSAGEM SE CORTA: o aviso mora no cookie da sessão, e a frase da CRA
    (uma falha SOAP, por exemplo) pode ter quilobytes. A inteira fica na linha
    da consulta.
    """
    r = linha["resultado"]
    rotulo = c["rotulo"]
    # A DE FORA DO BANCO NÃO SE CORTA AQUI (T051, seguimento): o corte em
    # 300 levava o fim — onde estava o arquivo e o que a CRA respondeu. Cada
    # pedaço dela já tem teto próprio em `_fora_do_banco`.
    mensagem = str(linha.get("mensagem") or "")
    if not linha.get("fora_do_banco"):
        mensagem = mensagem[:300]
    if r == FALHA:
        extra = (" Não se sabe se a CRA marcou o arquivo como baixado: confira "
                 "no portal antes de repetir." if linha.get("incerta") else "")
        return f"{rotulo} — falhou: {mensagem}{extra}", "danger"
    if r == EM_ANDAMENTO:
        return f"{rotulo}: {mensagem}.", "info"
    if r == NAO_LIDO and linha.get("fora_do_banco"):
        # NÃO «FICOU GUARDADO» (T051): sem linha no banco, nenhuma pendência
        # nasce, e a única cópia é o arquivo da reserva (ou esta tela).
        onde = (" Ele aparece em «Pedidos da CRA», em «Respostas que não "
                "entraram no banco»." if linha.get("onde") else "")
        return (f"{rotulo}: o arquivo veio e NÃO entrou no sistema "
                f"({mensagem}).{onde} Baixar de novo pode não trazê-lo: a CRA "
                f"pode já tê-lo marcado como baixado.", "danger")
    if r in (NADA, AVISO) and linha.get("fora_do_banco"):
        return f"{rotulo}: {mensagem}.", "warning"
    if r in (NAO_LIDO, GUARDADO):
        return (f"{rotulo}: o arquivo veio e ficou guardado, mas não foi lido "
                f"({mensagem}). Abra «Pedidos da CRA».", "danger")
    if r == NADA:
        return f"{rotulo}: {mensagem}.", "info"
    if r == AVISO:
        return f"{rotulo}: {mensagem}.", "warning"
    if c["tipo"] == "DP":
        partes = [f"{linha['titulos']} título(s)",
                  f"{linha['aplicados']} aplicada(s)"]
        if linha["pendentes"]:
            partes.append(f"{linha['pendentes']} pendente(s)")
        frase = f"{rotulo}: " + ", ".join(partes) + "."
        if linha.get("ja_lido"):
            frase += (" (O mesmo arquivo já tinha chegado e sido lido: nenhum "
                      "pedido novo.)")
        if linha["graves"]:
            return (frase + f" {linha['graves']} de título JÁ PROTESTADO — "
                    f"veja «Pedidos da CRA».", "danger")
        if linha["pendentes"]:
            return frase + " Veja «Pedidos da CRA».", "warning"
        return frase, "success"
    frase = (f"{rotulo}: {linha['titulos']} título(s); {linha['pendentes']} "
             f"pendente(s) até o ato ser lavrado")
    if linha.get("aguardando"):
        frase += f"; {linha['aguardando']} aguardando o devedor"
    return frase + ". Veja «Pedidos da CRA».", ("warning" if linha["pendentes"]
                                               else "success")


# ------------------------------------------------- a vez de chamar a CRA
#
# UMA CHAMADA POR VEZ, ENTRE A ROTINA E O CLIQUE (T040, ajustes de
# 02/12/2026). A regra «uma chamada por vez» valia dentro de cada caminho, e
# não entre eles: a rotina das desistências (`protesto_desistencia_rotina`) e
# o clique do dia podiam chamar `Desistencia` no mesmo instante — duas
# chamadas numa operação que escreve na CRA, e a leitura que chegava em
# segundo ficava NAO_LIDO, com a rotina em ERRO até alguém conferir no portal.
# Agora quem vai chamar pega a VEZ daquela operação (`pt_cra_vez`) e a solta
# no fim; quem chega com a vez tomada NÃO chama: devolve EM_ANDAMENTO, e o que
# a outra consulta trouxer aparece em «Pedidos da CRA».
#
# POR QUE UMA LINHA, E NÃO A TRAVA DE TRANSAÇÃO: a rede fica FORA da
# transação (o bruto se grava numa transação própria, logo depois dela), e a
# trava consultiva de transação se soltaria antes da chamada. É o molde de
# `automacao.adquirir_trava`: a linha com dono e prazo, que vence sozinha se
# o dono morre no meio (`VEZ_DURA_S`, no relógio do banco).

#: Quanto a vez dura sem ser solta. A chamada à CRA tem 180 s
#: (`cra21_api.PRAZO_PADRAO`) e a rodada da rotina, 300 s: passado isso, quem
#: pegou a vez morreu no meio, e ela vence sozinha.
VEZ_DURA_S = 600

_LOG = logging.getLogger(__name__)


def pegar_a_vez(transacao: Callable[[], AbstractContextManager],
                operacao: str, *, quem: str | None, agora: str) -> dict:
    """Tenta pegar a vez de chamar a CRA nesta operação. ESCREVE, numa
    transação própria e curta.

    Devolve `{"pegou": True, "operacao", "dono"}` ou, com a vez de outro,
    `{"pegou": False, "operacao", "quem", "desde"}`. O erro de banco SOBE:
    quem chama decide o que fazer sem a vez.
    """
    marca = uuid.uuid4().hex
    with transacao() as con:
        bd = banco(con)
        bd.escrever("INSERT INTO pt_cra_vez (operacao) VALUES (%s) "
                    "ON CONFLICT (operacao) DO NOTHING", (operacao,))
        pegou = bd.escrever(
            """UPDATE pt_cra_vez
                  SET dono = %s, quem = %s, desde = %s,
                      vence_em = clock_timestamp() + %s * interval '1 second'
                WHERE operacao = %s
                  AND (dono IS NULL OR vence_em IS NULL
                       OR vence_em < clock_timestamp())
            RETURNING operacao""",
            (marca, str(quem or "")[:200] or None, agora, int(VEZ_DURA_S),
             operacao))
        if pegou:
            return {"pegou": True, "operacao": operacao, "dono": marca}
        atual = bd.um("SELECT quem, desde FROM pt_cra_vez WHERE operacao = %s",
                      (operacao,)) or {}
    return {"pegou": False, "operacao": operacao, "quem": atual.get("quem"),
            "desde": atual.get("desde")}


def soltar_a_vez(transacao: Callable[[], AbstractContextManager],
                 vez: dict | None) -> None:
    """Solta a vez que ESTE dono pegou. Nunca estoura: se o banco recusar, a
    vez vence sozinha em `VEZ_DURA_S`, e o registro do servidor diz."""
    if not vez or not vez.get("pegou"):
        return
    try:
        with transacao() as con:
            banco(con).escrever(
                """UPDATE pt_cra_vez SET dono = NULL, vence_em = NULL
                    WHERE operacao = %s AND dono = %s""",
                (vez["operacao"], vez["dono"]))
    except Exception:  # noqa: BLE001 — a vez vence sozinha
        _LOG.warning("a vez de chamar a CRA (%s) não se soltou; vence em %s s",
                     vez["operacao"], VEZ_DURA_S, exc_info=True)


@contextmanager
def vez_de_chamar(transacao: Callable[[], AbstractContextManager],
                  operacao: str, *, quem: str | None, agora: str
                  ) -> Iterator[dict]:
    """`pegar_a_vez` e `soltar_a_vez` num `with`. O erro de banco ao pegar
    SOBE (é a rotina que usa: sem a vez, ela não chama)."""
    vez = pegar_a_vez(transacao, operacao, quem=quem, agora=agora)
    try:
        yield vez
    finally:
        soltar_a_vez(transacao, vez)


def frase_da_vez_tomada(vez: dict) -> str:
    """Quem está com a vez, e desde quando, para a tela e o relato. Só calcula."""
    quem = str(vez.get("quem") or "").strip() or "outra consulta"
    desde = str(vez.get("desde") or "")
    return (f"outra consulta já está chamando a CRA ({quem}"
            + (f", desde {desde[11:16]}" if len(desde) >= 16 else "")
            + ") — esta não chamou de novo, para não baixar o mesmo arquivo "
              "duas vezes. O que vier aparece em «Pedidos da CRA»")


def _uma(transacao, trazer, c: dict, *, dia: Any, agora: str,
         usuario: str | None, pasta_reserva: Any,
         vez: dict | None = None) -> dict:
    """Uma consulta, COM A VEZ da operação (ver «a vez de chamar a CRA»).

    `vez` é a que quem chama já pegou (a rotina, que confere as consultas
    abertas com ela na mão). Sem ela, a consulta pega a sua. A VEZ TOMADA
    não chama: a linha volta EM_ANDAMENTO. SEM BANCO PARA PEGAR A VEZ, o
    clique segue como sempre seguiu — chama, e o bruto vai ao disco se o
    banco continuar recusando (`_guardar_bruto`): é a mesma falha que já
    impediria qualquer um de gravar a vez, e a chamada é a mão do usuário.
    """
    propria = None
    if vez is None:
        try:
            propria = pegar_a_vez(transacao, c["operacao"],
                                  quem=usuario, agora=agora)
        except Exception:  # noqa: BLE001 — sem banco, o caminho de sempre
            _LOG.warning("a vez de chamar a CRA (%s) não pôde ser pega; "
                         "segue sem ela", c["operacao"], exc_info=True)
        else:
            if not propria["pegou"]:
                return _em_andamento(c, dia, propria)
    try:
        return _uma_com_a_vez(transacao, trazer, c, dia=dia, agora=agora,
                              usuario=usuario, pasta_reserva=pasta_reserva)
    finally:
        soltar_a_vez(transacao, propria)


def _linha_vazia(c: dict, nome: str) -> dict:
    return {"tipo": c["tipo"], "operacao": c["operacao"],
            "o_que": c["o_que"], "rotulo": c["rotulo"], "nome": nome,
            "resultado": None, "mensagem": "", "consulta_id": None,
            "codigo": None, "incerta": False, "tamanho": 0,
            "titulos": 0, "aplicados": 0, "pendentes": 0, "graves": 0,
            "aguardando": 0,
            "desistencia_id": None, "apresentante": None,
            "recusados": 0, "onde": None, "bruto_sem_lugar": None,
            "ja_lido": False}


def _em_andamento(c: dict, dia: Any, vez: dict) -> dict:
    linha = _linha_vazia(c, nome_do_pedido(c["tipo"], dia))
    linha["resultado"] = EM_ANDAMENTO
    linha["mensagem"] = frase_da_vez_tomada(vez)
    linha["vez_de"] = vez.get("quem")
    linha["frase"], linha["cor"] = _frase(c, linha)
    return linha


def _uma_com_a_vez(transacao, trazer, c: dict, *, dia: Any, agora: str,
                   usuario: str | None, pasta_reserva: Any) -> dict:
    nome = nome_do_pedido(c["tipo"], dia)
    linha: dict = _linha_vazia(c, nome)
    # 1) A REDE, UMA VEZ SÓ.
    try:
        bruto = trazer(c["o_que"], nome, c["com_imagem"])
    except Exception as erro:  # noqa: BLE001 — a falha de um não derruba os outros
        linha["resultado"] = FALHA
        linha["mensagem"] = str(erro) or type(erro).__name__
        linha["incerta"] = _falha_incerta(erro)
        linha["consulta_id"] = _registrar_falha(
            transacao, c, nome, agora=agora, usuario=usuario,
            mensagem=linha["mensagem"], incerta=linha["incerta"])
        linha["frase"], linha["cor"] = _frase(c, linha)
        return linha
    bruto = "" if bruto is None else str(bruto)
    linha["tamanho"] = len(bruto)

    # 2) GUARDAR ANTES DE LER.
    cid, onde, falha = _guardar_bruto(transacao, c, nome, bruto, agora=agora,
                                      usuario=usuario,
                                      pasta_reserva=pasta_reserva)
    linha["consulta_id"], linha["onde"] = cid, onde
    # A CLASSIFICAÇÃO SÓ OLHA O TEXTO (T051, 07/12/2026): ela vem antes de
    # saber se o banco aceitou, para a tela dizer O QUE a CRA respondeu mesmo
    # quando a consulta não ficou registrada.
    resultado, codigo, frase = classificar(c["tipo"], bruto)
    linha["codigo"] = codigo
    if cid is None:
        return _fora_do_banco(c, linha, bruto, resultado=resultado,
                              frase=frase, onde=onde, falha=falha)

    # 3) LER.
    try:
        with transacao() as con:
            if resultado is not None:
                _anotar(con, cid, resultado=resultado, codigo=codigo,
                        mensagem=frase, lida_em=agora)
                linha["resultado"], linha["mensagem"] = resultado, frase
            elif c["tipo"] == "DP":
                r = receber_desistencias(con, bruto, consulta_id=cid,
                                         nome_arquivo=nome, agora=agora,
                                         usuario=usuario)
                linha.update({k: r[k] for k in (
                    "titulos", "aplicados", "pendentes", "graves",
                    "desistencia_id", "apresentante", "recusados")})
                linha["ja_lido"] = bool(r.get("ja_lido"))
                _anotar(con, cid, resultado=RECEBIDO, titulos=r["titulos"],
                        desistencia_id=r["desistencia_id"], lida_em=agora,
                        mensagem=f"{r['titulos']} título(s), {r['aplicados']} "
                                 f"aplicada(s), {r['pendentes']} pendente(s)"
                                 + (" — o mesmo arquivo já tinha chegado e "
                                    "sido lido; nenhum pedido novo"
                                    if r.get("ja_lido") else ""))
                linha["resultado"] = RECEBIDO
            else:
                r = receber_pedidos(con, c["tipo"], bruto, consulta_id=cid,
                                    agora=agora)
                linha["titulos"], linha["pendentes"] = (r["titulos"],
                                                        r["pendentes"])
                linha["aguardando"] = r["aguardando"]
                _anotar(con, cid, resultado=RECEBIDO, titulos=r["titulos"],
                        lida_em=agora,
                        mensagem=f"{r['titulos']} título(s), "
                                 f"{r['pendentes']} pendente(s), "
                                 f"{r['aguardando']} aguardando o devedor")
                linha["resultado"] = RECEBIDO
    except Exception as erro:  # noqa: BLE001 — o bruto já está guardado
        linha["resultado"] = NAO_LIDO
        linha["mensagem"] = f"{type(erro).__name__}: {erro}"[:500]
        try:
            with transacao() as con:
                _anotar(con, cid, resultado=NAO_LIDO,
                        mensagem=linha["mensagem"], lida_em=agora)
        except Exception:  # noqa: BLE001 — fica GUARDADO, que também cobra
            pass
    linha["frase"], linha["cor"] = _frase(c, linha)
    return linha


#: Tetos dos pedaços da frase da resposta fora do banco: o aviso mora no
#: cookie da sessão (`_frase`).
FRASE_DA_CRA_NA_TELA = 200
FALHA_NA_TELA = 120


def _cortar(texto: str, teto: int) -> str:
    texto = str(texto or "")
    return texto if len(texto) <= teto else texto[:teto - 1] + "…"


def _cortar_sem_perder_o_codigo(frase: str, codigo: str | None, teto: int) -> str:
    """Corta a frase da CRA no `teto`, mas o «(código 0006)» fica.

    O CÓDIGO É O QUE SE CONFERE (verificação do #746, D3): `classificar` o
    põe depois da ocorrência, e uma ocorrência longa o levava no corte. Corta
    só a ocorrência; o código e o que vem depois dele ficam inteiros.
    """
    marca = f" (código {codigo})" if codigo else ""
    if len(frase) <= teto or not marca or marca not in frase:
        return _cortar(frase, teto)
    antes, _, depois = frase.partition(marca)
    resto = _cortar(marca + depois, teto // 2)
    return _cortar(antes, teto - len(resto)) + resto


def _com_maiuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def _fora_do_banco(c: dict, linha: dict, bruto: str, *, resultado: str | None,
                   frase: str, onde: str | None, falha: str) -> dict:
    """A resposta que o banco NÃO aceitou (T051, 07/12/2026). Só calcula.

    ATÉ AQUI TODA RESPOSTA SEM LINHA VIRAVA NAO_LIDO antes de alguém olhar o
    texto: um «nada veio» (DP 0006), com o banco ocupado por outra gravação,
    saía em vermelho como «o arquivo veio e ficou guardado, mas não foi lido.
    Abra Pedidos da CRA» — e aquela tela não lia a pasta da reserva. Agora:

    - a resposta que se classifica sozinha (nada veio, aviso, recusa) fica com
      o resultado DELA, e a frase diz que a consulta não ficou registrada;
    - só a resposta COM CONTEÚDO é NAO_LIDO, e a frase diz onde ela está — o
      arquivo da reserva aparece em «Pedidos da CRA»
      (`respostas_fora_do_banco`).
    """
    linha["fora_do_banco"] = True
    # «a consulta ficou registrada», da resposta vazia, aqui seria mentira.
    frase = _cortar_sem_perder_o_codigo(frase.removesuffix(_FICOU_REGISTRADA),
                                        linha.get("codigo"), FRASE_DA_CRA_NA_TELA)
    falha = _cortar(falha, FALHA_NA_TELA)
    # SÓ O NOME DO ARQUIVO (T051, seguimento): o caminho inteiro da pasta dos
    # arquivos tomava a frase; o caminho fica em `linha["onde"]`.
    if onde:
        lugar = (f"a resposta ficou no arquivo {Path(onde).name}, na pasta "
                 f"{PASTA_DA_RESERVA} dos arquivos")
    else:
        lugar = "nem o disco aceitou: a resposta está nesta tela — copie-a"
    if resultado is not None:
        linha["resultado"] = resultado
        nao_registrada = (f"a consulta NÃO ficou registrada no sistema — o "
                          f"banco não aceitou ({falha}); {lugar}")
        # SEM «A CRA respondeu: a CRA respondeu» (D4): a frase de
        # `classificar` que já fala da CRA entra sem o prefixo.
        da_cra = (_com_maiuscula(frase) if frase.lower().startswith("a cra ")
                  else f"A CRA respondeu: {frase}")
        if resultado == FALHA:
            # NA RECUSA, A RECUSA PRIMEIRO: «falhou: a CRA recusou …», e
            # depois o que não se registrou.
            linha["mensagem"] = f"{frase}. {_com_maiuscula(nao_registrada)}"
        else:
            # NO RESTO, O QUE NÃO SE FEZ VEM PRIMEIRO: é o que pede atenção.
            linha["mensagem"] = f"{nao_registrada}. {da_cra}"
        # O «nada veio» que não coube em lugar nenhum não tem o que perder.
        if not onde and resultado != NADA:
            linha["bruto_sem_lugar"] = bruto
    else:
        linha["resultado"] = NAO_LIDO
        linha["mensagem"] = f"o banco não aceitou ({falha}); {lugar}"
        if not onde:
            linha["bruto_sem_lugar"] = bruto
    linha["frase"], linha["cor"] = _frase(c, linha)
    return linha


def trazer_do_dia(transacao: Callable[[], AbstractContextManager],
                  trazer: Callable[[str, str, bool], str], *, dia: Any,
                  agora: str, usuario: str | None = None,
                  pasta_reserva: Any = None) -> list[dict]:
    """DP, CP e AC, nesta ordem, uma chamada cada. NUNCA estoura.

    `transacao` abre uma transação curta (a rede fica FORA dela, como no
    envio pós-remessa); `trazer(o_que, nome, com_imagem)` é a porta da CRA —
    na tela, `cra21_web._trazer` em produção. Devolve uma linha por consulta,
    com `frase` e `cor` para o aviso da tela e o que a auditoria precisa.
    """
    return [_uma(transacao, trazer, c, dia=dia, agora=agora, usuario=usuario,
                 pasta_reserva=pasta_reserva) for c in CONSULTAS]


def trazer_desistencias(transacao: Callable[[], AbstractContextManager],
                        trazer: Callable[[str, str, bool], str], *, dia: Any,
                        agora: str, usuario: str | None = None,
                        pasta_reserva: Any = None,
                        vez: dict | None = None) -> dict:
    """SÓ a consulta DP, pelo MESMO caminho do clique. NUNCA estoura.

    É a rotina das desistências (`protesto_desistencia_rotina`, T040): a
    mesma linha de `CONSULTAS`, o mesmo `_uma` — uma chamada, o bruto gravado
    antes de ler, a falha incerta registrada e não repetida —, sem trazer CP
    e AC, que não travam a intimação nem o protesto. `vez` é a vez da
    operação que quem chama já pegou (`vez_de_chamar`); sem ela, pega a sua.
    """
    dp = next(c for c in CONSULTAS if c["tipo"] == "DP")
    return _uma(transacao, trazer, dp, dia=dia, agora=agora, usuario=usuario,
                pasta_reserva=pasta_reserva, vez=vez)


def trazer_pedidos(transacao: Callable[[], AbstractContextManager],
                   trazer: Callable[[str, str, bool], str], tipo: str, *,
                   dia: Any, agora: str, usuario: str | None = None,
                   pasta_reserva: Any = None, vez: dict | None = None) -> dict:
    """SÓ a consulta `tipo` (CP ou AC), pelo MESMO caminho do clique. NUNCA
    estoura. É a rotina dos cancelamentos (`protesto_pedidos_rotina`, PR012,
    PR6): a mesma linha de `CONSULTAS` e o mesmo `_uma` de
    `trazer_desistencias`."""
    c = next(c for c in CONSULTAS if c["tipo"] == tipo)
    return _uma(transacao, trazer, c, dia=dia, agora=agora, usuario=usuario,
                pasta_reserva=pasta_reserva, vez=vez)


def consultas_que_pedem_acao(con, tipo: str) -> list[dict]:
    """As consultas do `tipo` que pedem ação (ver `consultas_dp_que_pedem_acao`).
    Só LÊ."""
    return [c for c in _consultas_abertas(con) if c.get("tipo") == tipo]


def consultas_dp_que_pedem_acao(con) -> list[dict]:
    """As consultas de DESISTÊNCIA ainda sem tratamento que pedem ação: a
    falha incerta (não se sabe se a CRA marcou o arquivo como baixado) e o
    arquivo que veio e não se leu. Enquanto houver uma, a rotina não chama a
    CRA de novo. Só LÊ."""
    return [c for c in _consultas_abertas(con) if c.get("tipo") == "DP"]


# ------------------------------------------------------------- ler


_SEM_BRUTO = ("id, tipo, operacao, nome_pedido, pedida_em, pedida_por, "
              "resultado, hash_bruto, tamanho, codigo, mensagem, incerta, "
              "titulos, desistencia_id, lida_em, tratada_em, tratada_por, "
              "motivo")


def consulta(con, consulta_id: int) -> dict | None:
    """A consulta guardada, COM o bruto. Só LÊ."""
    return banco(con).um("SELECT * FROM pt_cra_consultas WHERE id = %s",
                         (int(consulta_id),))


def nome_para_baixar(linha: dict) -> str:
    """O nome do arquivo que a tela entrega — só letras, números e `._-`."""
    base = re.sub(r"[^A-Za-z0-9._-]", "_",
                  str(linha.get("nome_pedido") or "cra"))[:40]
    return f"cra-{int(linha['id'])}-{base}.txt"


def consultas_do_dia(con, dia: Any) -> list[dict]:
    d = _dia(dia).isoformat()
    return banco(con).ler(
        f"""SELECT {_SEM_BRUTO} FROM pt_cra_consultas
             WHERE pedida_em >= %s AND pedida_em < %s ORDER BY id""",
        (d, d + "~"))


def contagem_desde_a_virada(con) -> dict:
    """Quantas vezes a CRA foi consultada para DP, CP e AC desde 14/10/2026.

    A FONTE É O REGISTRO DAS CENTRAIS (`centrais_log`), e não esta tela: toda
    chamada SOAP se anota lá, venha do clique do dia ou da tela técnica da
    API. Foi por ele que se mediu o zero de 29/10/2026. Sem a tabela, a
    contagem é `None` — e a tela diz «sem medida», e não zero.
    """
    bd = banco(con)
    saida: dict = {"desde": VIRADA, "desde_br": _br(VIRADA),
                   "DP": None, "CP": None, "AC": None, "pelo_clique": {}}
    if bd.tem_tabela("centrais_log"):
        contas = {r["operacao"]: int(r["n"]) for r in bd.ler(
            """SELECT operacao, COUNT(*) AS n FROM centrais_log
                WHERE central = %s AND operacao IN (%s, %s, %s)
                  AND quando >= %s
                GROUP BY operacao""",
            (CRA.CENTRAL_NO_LOG, "Desistencia", "Cancelamento", "Autorizacao",
             VIRADA))}
        for tipo, operacao in OPERACAO_DO_TIPO.items():
            saida[tipo] = contas.get(operacao, 0)
    saida["pelo_clique"] = {r["tipo"]: int(r["n"]) for r in bd.ler(
        """SELECT tipo, COUNT(*) AS n FROM pt_cra_consultas
            WHERE pedida_em >= %s GROUP BY tipo""", (VIRADA,))}
    return saida


def _espera_o_devedor(p: dict) -> bool:
    """A AC de título ainda PROTESTADO espera o devedor pagar as custas. Só
    calcula. A situação é a de AGORA: é isso que devolve à cobrança a AC cujo
    título deixou de estar protestado sem ser cancelado."""
    return (p.get("tipo") == "AC" and p.get("estado") in ESTADOS_ABERTOS
            and p.get("situacao_agora") == GRAVE)


def _pedidos_abertos(con, titulo_id: int | None = None) -> list[dict]:
    """Os pedidos em aberto, com a situação de AGORA do título e a marca
    `aguardando_devedor`."""
    filtro, args = "", []
    if titulo_id is not None:
        filtro, args = "AND p.titulo_id = %s", [int(titulo_id)]
    linhas = banco(con).ler(
        f"""SELECT p.*, t.situacao AS situacao_agora,
                   t.numero_titulo AS numero_na_casa,
                   c.nome_pedido AS arquivo, c.pedida_em
              FROM pt_cra_pedidos p
              JOIN pt_cra_consultas c ON c.id = p.consulta_id
              LEFT JOIN pt_titulos t ON t.id = p.titulo_id
             WHERE p.estado IN (%s, %s) {filtro}
             ORDER BY CASE WHEN p.destaque = %s THEN 0 ELSE 1 END, p.id""",
        (*ESTADOS_ABERTOS, *args, GRAVE))
    saida = []
    for p in linhas:
        p = dict(p)
        # FECHA PELO ATO: o título chegou à situação que o pedido pede.
        if p.get("titulo_id") and p.get("situacao_agora") == \
                SITUACAO_QUE_FECHA.get(p["tipo"]):
            continue
        p["aguardando_devedor"] = _espera_o_devedor(p)
        saida.append(p)
    return saida


def aguardando_o_devedor(con) -> list[dict]:
    """A lista própria: as AC que esperam o devedor. Só LÊ. Sai quando o
    cancelamento se lavra (`_pedidos_abertos`) ou alguém registra o motivo."""
    return [p for p in _pedidos_abertos(con) if p["aguardando_devedor"]]


def _consultas_abertas(con) -> list[dict]:
    """As consultas que pedem ação: arquivo que veio e não se leu, e falha em
    que não se sabe se a CRA marcou como baixado."""
    return banco(con).ler(
        f"""SELECT {_SEM_BRUTO} FROM pt_cra_consultas
             WHERE tratada_em IS NULL
               AND (resultado IN (%s, %s) OR (resultado = %s AND incerta = 1))
             ORDER BY id""", (GUARDADO, NAO_LIDO, FALHA))


def pendencias(con) -> list[dict]:
    """O que veio da CRA e ainda não foi tratado — a forma do roteiro. Só LÊ.

    Uma linha por título pendente (a desistência de título já protestado
    primeiro) e uma por consulta que pede ação. Ver
    `protesto_desistencia.pendencias_da_cra`, que é o nome que o roteiro chama.
    """
    saida: list[dict] = []
    for p in _pedidos_abertos(con):
        # A AC QUE ESPERA O DEVEDOR NÃO É PENDÊNCIA DO DIA (30/10/2026).
        if p["aguardando_devedor"]:
            continue
        numero = p.get("numero_na_casa") or p.get("numero_titulo")
        saida.append({
            "titulo_id": p.get("titulo_id"), "numero_titulo": numero,
            "protocolo": p.get("protocolo"),
            "explicacao": (f"{NOME_DO_TIPO.get(p['tipo'], p['tipo'])} da CRA "
                           f"({p.get('arquivo') or 'arquivo'}): "
                           f"{p.get('explicacao') or ''}").strip(),
            "origem": f"CRA_{p['tipo']}", "tipo": p["tipo"],
            "destaque": p.get("destaque"), "pedido_id": int(p["id"]),
            "consulta_id": int(p["consulta_id"]),
            "situacao_agora": p.get("situacao_agora"),
            "recebido_em": p.get("recebido_em")})
    for c in _consultas_abertas(con):
        quando = str(c.get("pedida_em") or "")
        if c["resultado"] == FALHA:
            texto = (f"a consulta de {c['tipo']} de {_br(quando)} "
                     f"{quando[11:16]} falhou sem saber se a CRA marcou o "
                     f"arquivo como baixado — confira no portal da CRA "
                     f"({c.get('mensagem') or 'sem detalhe'})")
        else:
            texto = (f"o arquivo de {c['tipo']} trazido em {_br(quando)} "
                     f"{quando[11:16]} ficou guardado e não foi lido — "
                     f"{c.get('mensagem') or 'sem detalhe'}")
        saida.append({"titulo_id": None, "numero_titulo": None,
                      "protocolo": None, "explicacao": texto,
                      "origem": f"CRA_{c['tipo']}", "tipo": c["tipo"],
                      "destaque": None, "pedido_id": None,
                      "consulta_id": int(c["id"]), "situacao_agora": None,
                      "recebido_em": quando})
    return saida


def do_titulo(con, titulo_id: int) -> dict:
    """Para a ficha: os pedidos abertos e o histórico deste título. Só LÊ."""
    historico = banco(con).ler(
        """SELECT p.id, p.tipo, p.estado, p.destaque, p.explicacao,
                  p.recebido_em, p.tratado_em, p.tratado_por, p.motivo,
                  p.consulta_id, c.nome_pedido AS arquivo
             FROM pt_cra_pedidos p
             JOIN pt_cra_consultas c ON c.id = p.consulta_id
            WHERE p.titulo_id = %s ORDER BY p.id DESC""", (int(titulo_id),))
    return {"abertos": _pedidos_abertos(con, titulo_id),
            "historico": historico}


def recentes(con, limite: int = 60) -> list[dict]:
    """Os pedidos que chegaram, do mais novo para o mais velho. Só LÊ.

    A AC que nasceu PENDENTE e espera o devedor aparece com o estado que vale."""
    linhas = banco(con).ler(
        """SELECT p.id, p.tipo, p.estado, p.destaque, p.protocolo,
                  p.numero_titulo, p.devedor_nome, p.titulo_id,
                  p.situacao_ao_chegar, p.explicacao, p.recebido_em,
                  p.tratado_em, p.tratado_por, p.motivo, p.consulta_id,
                  t.situacao AS situacao_agora
             FROM pt_cra_pedidos p
             LEFT JOIN pt_titulos t ON t.id = p.titulo_id
            ORDER BY p.id DESC LIMIT %s""", (max(1, min(int(limite), 500)),))
    return [dict(r, estado=AGUARDANDO_DEVEDOR) if _espera_o_devedor(r) else r
            for r in linhas]


def quadro_do_dia(con, *, dia: Any) -> dict:
    """O quadro da tela da remessa e da lista: a contagem desde a virada, as
    consultas de hoje e quantas pendências. Só LÊ."""
    abertas = pendencias(con)
    return {"dia": _dia(dia).isoformat(),
            "contagem": contagem_desde_a_virada(con),
            "consultas": consultas_do_dia(con, dia),
            "pendentes": len(abertas),
            "aguardando_devedor": len(aguardando_o_devedor(con)),
            "graves": sum(1 for p in abertas if p.get("destaque") == GRAVE)}


# ------------------------------------------------------------ tratar


def _letras(texto: Any) -> int:
    return sum(1 for ch in str(texto or "") if ch.isalpha())


def _conferir_motivo(motivo: Any) -> str:
    texto = str(motivo or "").strip()
    if _letras(texto) < MINIMO_DE_LETRAS:
        raise PedidoCraError(
            f"Escreva o motivo — pelo menos {MINIMO_DE_LETRAS} letras. Ele "
            f"fica com o pedido e na auditoria, com o seu nome.")
    return texto[:2000]


def tratar_pedido(con, pedido_id: int, *, motivo: Any, agora: str,
                  usuario: str | None, papel: str) -> dict:
    """Registra por que o pedido da CRA não vira ato. ESCREVE.

    A desistência de título já protestado só o oficial ou o substituto
    encerram: manter o protesto de que o credor desistiu é decisão de quem
    responde pela serventia.
    """
    texto = _conferir_motivo(motivo)
    bd = banco(con)
    bd._escrita()      # a linha fica presa até o fim da transação
    p = bd.um("SELECT * FROM pt_cra_pedidos WHERE id = %s FOR UPDATE",
              (int(pedido_id),))
    if not p:
        raise PedidoCraError(f"Pedido {pedido_id} não encontrado.")
    if p["estado"] not in ESTADOS_ABERTOS:
        raise PedidoCraError(
            f"Este pedido já está {p['estado']} — não há o que registrar.")
    if p.get("destaque") == GRAVE and str(papel or "") not in \
            QUEM_ENCERRA_O_GRAVE:
        raise PedidoCraError(
            "A desistência de título já protestado só o oficial ou o "
            "substituto encerram. Avise-os.")
    bd.escrever(
        """UPDATE pt_cra_pedidos SET estado = %s, tratado_em = %s,
               tratado_por = %s, motivo = %s WHERE id = %s""",
        (TRATADO, agora, usuario, texto, int(pedido_id)))
    return {**dict(p), "estado": TRATADO, "motivo": texto}


def tratar_consulta(con, consulta_id: int, *, motivo: Any, agora: str,
                    usuario: str | None) -> dict:
    """Registra o que se fez com a consulta que pedia ação (arquivo não lido,
    falha incerta) — por exemplo, «conferido no portal da CRA». ESCREVE."""
    texto = _conferir_motivo(motivo)
    bd = banco(con)
    bd._escrita()
    c = bd.um(f"SELECT {_SEM_BRUTO} FROM pt_cra_consultas WHERE id = %s "
              f"FOR UPDATE", (int(consulta_id),))
    if not c:
        raise PedidoCraError(f"Consulta {consulta_id} não encontrada.")
    if c.get("tratada_em"):
        raise PedidoCraError("Esta consulta já foi tratada.")
    bd.escrever(
        """UPDATE pt_cra_consultas SET tratada_em = %s, tratada_por = %s,
               motivo = %s WHERE id = %s""",
        (agora, usuario, texto, int(consulta_id)))
    return {**dict(c), "tratada_em": agora, "motivo": texto}
