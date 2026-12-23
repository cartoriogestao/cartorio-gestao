"""A ALTERAÇÃO DO ACERVO PELA API — um assento por vez, pela mão do ADMIN.

PARA QUÊ
    A averbação, a anotação ou a retificação lavrada AQUI sobre um assento do
    acervo não ia ao SIRC por caminho nenhum: a remessa do dia tira o acervo pela
    origem (`sirc_remessa.ORIGENS_QUE_NAO_SE_REMETEM`), e a carga do acervo subiu
    a inclusão sem os atos. O gestor cobra (`gestor_conferencia.
    regra_sirc_alteracao_do_acervo`, #738). Esta tela manda a ALTERAÇÃO de UM
    assento pelo `sirc_cliente.enviar`, montada pelo MESMO montador da remessa
    (`sirc_remessa.montar`, com os blocos na ordem do XSD do #777).

O PERIGO É O DE `sirc_alteracao`
    «Os campos que não forem enviados terão seus valores considerados NULL»
    (manual, seções 6.1 a 6.3): um campo a menos APAGA no SIRC. O web service não
    tem consulta; o que esta casa sabe do que está lá é o ARQUIVO que subiu. Por
    isso a tela só serve ao assento cuja única entrada no SIRC é UMA inclusão
    desta casa por arquivo da carga — e o ADMIN envia aquele `.mrc`: o MD5 dele
    tem de começar pelo hash anotado no protocolo do envio, a tela o abre (o
    inverso de `sirc_remessa.arquivo_mrc`), acha o registro pela matrícula e o
    compara campo a campo com a alteração. Só são permitidos os blocos dos atos
    e o `nomeEspecial` que a inclusão não levava (#770). O resto recusa.

O COMPLEMENTO NÃO SE CONSERTA AQUI
    `dadosComplementares` de 10 a 1.000 caracteres, e a averbação com motivo
    OUTROS nunca sem ele. O que não passa fica RETIDO, com o motivo: não se corta,
    não se completa e não se tira nada do teor (a escolha é do titular). A régua
    é desta tela; a remessa do dia segue como está.
    A ÚNICA EXCEÇÃO (T061, decisão do titular de 10/12/2026): a referência
    interna do sistema — «(assento N)», «; pendência rc_anotacoes N» e o
    «(alvo …)» colado a ela — sai na montagem, em
    `sirc_remessa.complemento_para_o_sirc`, para a remessa e para esta tela; a
    régua mede o que sobra, e a tela mostra o trecho cortado.

O DESFECHO, E POR QUE O INCERTO NASCE ANTES DA CHAMADA
    A linha em `ge_envios` (central SIRC, referência `rc_atos:<id>:<data do ato
    mais novo>`, a chave do #738) é gravada ANTES de falar com o SIRC, como
    INCERTO, e só depois se lê a resposta:
      · ACEITO — o relatório lido diz sucesso para a matrícula, na operação de
        alteração, e nada diz erro: a linha vira ENVIADO, e a pendência fecha;
      · RECUSADO — o relatório lido diz erro para o registro: segue REJEITADO,
        com o motivo. Novo envio pela tela só com OUTRO XML (o SIRC já disse não
        a este; mandar de novo o mesmo é pedir a mesma recusa);
      · INCERTO — falha SOAP, rede, ou resposta que não se sabe ler (a resposta
        da alteração nunca foi medida: em dúvida, é INCERTO). Segue REJEITADO,
        que o gestor não conta (`gestor_conferencia._envios`), e BLOQUEIA a tela
        para esse assento até um ADMIN conferir no SIRC-Web e dizer o que achou
        (`resolver_incerto`). Se o servidor cair no meio da chamada, a linha já
        está lá, como INCERTO: o bloqueio não depende de a resposta chegar.
    O estado mora no começo do `protocolo` (`RECUSADO:`, `INCERTO:`, ...): a
    tabela não tem coluna para ele, e `situacao` tem de ser REJEITADO para o
    gestor não dar baixa. Sem migração.

DE PÉ SOBRE A PRODUÇÃO SEM O #738 (hotfix)
    A tela vai à produção antes do #738 e do RC017: lá não existem
    `gestor_conferencia.regra_sirc_alteracao_do_acervo`, `gestor_conferencia.
    _ultimo_envio_da_alteracao` nem `gestor_envios.DISPENSADO`. Por isso o
    critério do «ato pendente» e a lista moram AQUI (`_pendentes`, `pendentes`),
    escritos com a MESMA régua do #738, e a situação da dispensa é o literal. Do
    `gestor_conferencia` e do `gestor_envios` só se usa o que é igual na produção
    e na main (`ORIGENS_DO_ACERVO`, `IMPLANTACAO`, `antes_do_corte`, `_dia`,
    `_referencias_enviadas`, `_REF_ASSENTO`, `ENVIADO`, `JA_NO_SIRC`). Que a régua
    daqui e a do gestor não se separem, o teste
    `test_a_regua_e_a_do_gestor` confere na main.

A AVERBAÇÃO QUE MUDA DADO, E A FICHA (decisão do titular, 09/12/2026)
    O piloto mostrou o furo: a averbação de retificação foi, e a ficha ainda
    dizia o que a averbação corrigiu — a alteração mandaria ao SIRC o dado
    VELHO por cima do registro. Por isso, quando um ato PENDENTE muda dado
    (`muda_dado`: art. 109 ou 110, natureza de retificação, de nome, de
    prenome ou de filiação, ou ato de RETIFICAÇÃO; o CPF não muda dado):
      · a diferença de VALOR, em campo que existe nos dois lados, deixa de
        recusar: vai listada ao lado do texto do ato, e o ADMIN a confirma UMA
        A UMA no formulário do envio (conferida de novo no clique). Campo a
        menos e campo a mais continuam recusando sempre — salvo o CPF
        averbado depois da inclusão (11/12/2026, `cpf_dos_atos`): com ato de
        CPF pendente da pessoa e o mesmo número do teor, o número a mais e o
        marcador de ignorado que sai também vão a confirmar;
      · e se NÃO houver diferença de valor nenhuma, fica RETIDA: a ficha está
        como antes, e a tela diz onde corrigi-la.
    Sem ato que muda dado, qualquer diferença recusa, como antes.

A CORREÇÃO DA CARGA (T067-B, 11/12/2026)
    A carga subiu um valor errado (erro de leitura da transcrição), e a ficha
    está certa pelo livro — sem ato nenhum que mude dado. O manual do SIRC,
    seção 5.9: «para a simples correção de erro de digitação no SIRC basta
    alterar o campo correspondente». Por isso o ADMIN pode DECLARAR, na tela, a
    correção da carga (`conferir_correcao_da_carga`):
      · com o motivo, que diz onde se conferiu (livro, folha, termo ou a
        digitalização), de `MINIMO_DO_MOTIVO_DA_CORRECAO` a
        `MAXIMO_DO_MOTIVO_DA_CORRECAO` caracteres;
      · e só no assento com a digitalização do termo anexada
        (`rc_assentos.digi_sha256`, a mesma régua da fila RC_DADOS_DO_ASSENTO).
    Declarada e de pé, a diferença de VALOR em campo que existe nos dois lados
    vai a confirmar, uma a uma, como a do ato que muda dado, com o porquê
    `PORQUE_CORRECAO_DA_CARGA` e o motivo. Campo a menos e campo a mais
    continuam recusando; o CPF e o nome depois do casamento seguem a régua
    deles (`_fora_da_correcao_da_carga`). A declaração vai de novo no clique
    do envio (nada do primeiro clique é guardado), e o motivo e quem declarou
    ficam na linha do envio em `ge_envios` e na auditoria.

A IDADE QUE A CARGA LEVOU COMO IGNORADA (11/12/2026)
    A carga subiu a idade da filiação como «ignorada» quando a ficha a
    escrevia com texto («32 anos»): o montador só leva a idade que é número
    (`sirc_remessa`, data OU idade). Arrumada a ficha («32»), a alteração leva
    a idade e tira os marcadores `idadeIgnorada` e `dataNascimentoIgnorada` —
    era «campo a mais» e «campo a menos», e o assento ficava sem caminho
    (`_idade_ignorada_na_carga`). Agora, SÓ na filiação, SÓ com a inclusão
    dizendo `idadeIgnorada` true e sem idade nem data de nascimento, e SÓ
    com idade de 1 a 3 dígitos na alteração (sem data de nascimento), a idade
    e os marcadores que saem vão a confirmar, uma a uma, como o CPF averbado.
    Qualquer outro campo a mais ou a menos recusa como antes.

A DATA DO MOTIVO
    `sirc_remessa.data_do_motivo` (09/12/2026): a averbação judicial sem a data
    da sentença fica retida pelo montador, e a data se informa na tela «SIRC:
    data do motivo» (`gravar_data_do_motivo`), aberta também à escrevente.

O ARQUIVO DA INCLUSÃO GUARDADO (T075, decisões do titular de 14/12/2026)
    D1 e D2: o `.mrc` do lote fica guardado no banco, cifrado
    (`sirc_carga_arquivo`) — gravado quando o lote é registrado na tela da carga,
    ou importado uma vez pelo ADMIN (`conferir_arquivo_da_carga`: MD5 do
    protocolo, aberto com o CNS da casa, os registros do lote dentro, todos
    inclusões). Com o arquivo guardado, a tela compara sem pedir o upload, e o
    envio confere de novo com ele; sem arquivo guardado, o upload continua, como
    antes. O arquivo guardado passa pelas MESMAS conferências do enviado
    (`abrir_mrc`, `registro_da_matricula`).
    D3: a carga «digo» (`carga-digo-NNN`, protocolo da forma do «nome atual»)
    também é inclusão desta casa por arquivo — mas SÓ com o arquivo dela
    guardado: o protocolo dela foi escrito à mão, e é o arquivo conferido que
    prova que ela é desta casa (`_inclusao_desta_casa`).

A MATRÍCULA REFEITA DEPOIS DO ENVIO (T075-B, decisão do titular de 14/12/2026)
    O termo corrigido no livro («digo» ou anotação) refaz a matrícula, e o SIRC
    fica com a de ANTES até o titular excluir e incluir de novo no SIRC-Web. O
    assento cuja matrícula mudou DEPOIS do envio do lote — a troca registrada na
    auditoria (`RCPN_ASSENTO_CORRIGIDO`, «matricula» nos campos e o de/para) —
    se procura no arquivo pela matrícula que tinha no envio, o «de» da primeira
    troca (`matricula_no_envio`), e não pela de agora: a de agora pode ser a de
    antes de OUTRO assento do mesmo lote (termos que andaram juntos), e o
    registro achado por ela seria o do outro. A importação aceita o arquivo
    assim, com esses assentos marcados no arquivo guardado; qualquer outra falta
    recusa o arquivo inteiro, como antes. Na tela da alteração, esse assento não
    compara nem envia (`MATRICULA_MUDADA`): a alteração com a matrícula de agora
    não acharia o registro no SIRC, ou acharia o de outro. Os outros do lote
    seguem com o mesmo arquivo.

O ROBÔ DA ALTERAÇÃO (T075-C, decisões D4 a D7 do titular de 14/12/2026)
    `sirc_alteracao_auto` manda sozinho SÓ a averbação de CPF do nascimento cuja
    única diferença para o arquivo guardado é o par do CPF (o número entra, o
    marcador de ignorado sai). Ele não tem caminho próprio: usa `preparar` e
    `enviar` daqui, com a régua dele no lugar das caixas (`enviar(conferir=)`),
    a mesma linha INCERTO antes da chamada, o mesmo `ler_desfecho` e a mesma
    trava. O INCERTO dele bloqueia este assento como o da tela, e se resolve
    no mesmo botão.
    D5: o nascimento cuja inclusão levou o CPF «ignorado» no arquivo guardado
    não é «CPF já foi na inclusão» (`cpf_foi_ignorado_na_inclusao`, lido pela
    régua do gestor).

O QUE NÃO FAZ
    Não entra na rotina das inclusões (`sirc_envio_auto`), não faz lote, não
    manda dois de uma vez (intervalo de 60 s contado pelo banco, de qualquer
    envio ao SIRC: a tela, o robô das inclusões e o da alteração —
    `sirc_intervalo`), não grava o XML decifrado nem o `.mrc` enviado no upload
    (só a importação o guarda, cifrado), e nada disso vai para log.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import re
import time
from collections import Counter
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

import centrais_cred as CRED
import gestor_conferencia as GC
import gestor_envios as GENV
import rc_cpf as RCPF
import rc_matricula as RCM
import sirc_carga_arquivo as SCA
import sirc_cliente as SC
import sirc_intervalo as SINT
import sirc_remessa as SIRC
from bd_nativo import banco

#: `ge_envios.origem` das linhas desta tela — é por ela que se mede o intervalo
#: e se acha a tentativa sem desfecho.
ORIGEM_DA_TELA = "SIRC_ALTERACAO_API"
CENTRAL = "SIRC"
REJEITADO = "REJEITADO"

# O começo do `protocolo` de cada linha desta tela. ACEITO é a situação
# ENVIADO; os outros quatro ficam em REJEITADO (o gestor não os conta).
ACEITO = "ACEITO"
RECUSADO = "RECUSADO"
INCERTO = "INCERTO"
NAO_CONSTA = "NÃO CONSTA"           # INCERTO resolvido: o SIRC-Web não tem
NAO_ENVIADO = "NÃO ENVIADO"         # parou antes da rede (sem credencial)

MINIMO_DO_COMPLEMENTO = 10
MAXIMO_DO_COMPLEMENTO = 1000
INTERVALO_SEGUNDOS = SIRC.INTERVALO_MINIMO_SEGUNDOS
MINIMO_DA_NOTA = 10
# O `.mrc` de um lote cabe no limite do arquivo (1 MiB de XML); comprimido e
# cifrado, nunca passa disto. O XML aberto também não.
MAXIMO_DO_MRC = SIRC.MAXIMO_DE_BYTES + 4096
MAXIMO_DO_XML = SIRC.MAXIMO_DE_BYTES

TIPOS_DOS_ATOS = ("AVERBACAO", "ANOTACAO", "RETIFICACAO")
_BLOCOS_DOS_ATOS = ("averbacoes", "anotacoes", "retificacoes")
# A marca que o #770 pôs no nome (`sirc_remessa._tag_nome_especial`), e que a
# inclusão subida antes dele não leva.
_ESPECIAIS = ("nomeEspecial", "nomeDeclaranteEspecial")

PASTA_DOS_XSD = Path(__file__).resolve().parent / "schemas" / "sirc"
_XSD_DA_ESPECIE = {
    "NASCIMENTO": "MovimentoNascimentoTO.xsd",
    "CASAMENTO": "MovimentoCasamentoTO.xsd",
    "CASAMENTO_RELIGIOSO": "MovimentoCasamentoTO.xsd",
    "OBITO": "MovimentoObitoTO.xsd",
    "NATIMORTO": "MovimentoObitoTO.xsd",
}

# AS DUAS FORMAS DE PROTOCOLO DA CARGA POR ARQUIVO, medidas na produção em
# 09/12/2026. Por inteiro, de propósito: «SIRC: já constava (recusado no
# carga-acervo-060, arquivo …)» também cita a carga e o hash, e é o contrário de
# inclusão desta casa.
_PROTOCOLOS_DA_CARGA = (
    re.compile(r"^SIRC-Web \d{2}/\d{2}/\d{4}, (carga-acervo-\d{3}) "
               r"\(arquivo ([0-9a-f]{8,32})(?:…|\.\.\.)?\)$"),
    re.compile(r"^SIRC (carga-nome-atual-\d{3}), arquivo ([0-9a-f]{8,32})"
               r"(?:…|\.\.\.)?, \d{2}/\d{2}/\d{4}[^:]*: \d+ inseridos, \d+ erros$"),
)
# A CARGA «DIGO» (D3, decisão do titular de 14/12/2026): a mesma forma do «nome
# atual», arquivo desta casa com o MD5 anotado. Só vale como inclusão com o
# arquivo GUARDADO (`_inclusao_desta_casa`): sem ele, recusa como antes.
_PROTOCOLO_DA_CARGA_DIGO = re.compile(
    r"^SIRC (carga-digo-\d{3}), arquivo ([0-9a-f]{8,32})"
    r"(?:…|\.\.\.)?, \d{2}/\d{2}/\d{4}[^:]*: \d+ inseridos, \d+ erros$")
_MD5_NA_MENSAGEM = re.compile(r"\bxml md5 ([0-9a-f]{32})\b")
# A anotação de óbito lavrada pela fila das anotações leva no fim a referência
# interna («(assento N); pendência rc_anotacoes N»). Só se AVISA: tirar do
# teor é decisão do titular, e não desta tela.
_REFERENCIA_INTERNA = re.compile(r"\(assento \d+\)|\bpend[eê]ncia rc_\w+|\brc_[a-z]+_?[a-z]*:\d+")

# Os nove campos da matrícula no `registroCivil` do XSD, e a chave de
# `rc_matricula.partes` de cada um.
_DA_MATRICULA = (("acervo", "acervo"), ("anoRegistro", "ano"),
                 ("codServentia", "cns"), ("folha", "folha"),
                 ("numeroLivro", "livro"), ("termo", "termo"),
                 ("tipoLivro", "livro_tipo"), ("tipoServico", "servico"),
                 ("dvMatricula", "dv"))


class AlteracaoAcervoError(ValueError):
    """Recusa antes do envio, com a frase para a tela. Nada foi enviado."""


def _texto(v: Any) -> str:
    return SIRC._texto(v)


# ------------------------------------------------ o que já foi ao SIRC


def estado(envio: dict) -> str:
    """O que uma linha DESTA tela diz. O que não se lê é INCERTO."""
    if _texto(envio.get("situacao")).upper() != REJEITADO:
        return ACEITO
    protocolo = _texto(envio.get("protocolo"))
    for marca in (RECUSADO, NAO_CONSTA, NAO_ENVIADO, INCERTO):
        if protocolo.startswith(marca + ":"):
            return marca
    return INCERTO


def inclusao_da_carga(protocolo: Any) -> dict | None:
    """`{carga, hash}` do protocolo da inclusão por arquivo, ou None."""
    texto = _texto(protocolo)
    for padrao in _PROTOCOLOS_DA_CARGA:
        achado = padrao.match(texto)
        if achado:
            return {"carga": achado.group(1), "hash": achado.group(2).lower()}
    return None


def lote_do_protocolo(protocolo: Any) -> dict | None:
    """`{carga, hash}` de qualquer lote da carga por arquivo — as formas de
    `inclusao_da_carga` e a da carga «digo». É a régua da importação do arquivo
    (D2), e não a da elegibilidade."""
    achado = _PROTOCOLO_DA_CARGA_DIGO.match(_texto(protocolo))
    if achado:
        return {"carga": achado.group(1), "hash": achado.group(2).lower()}
    return inclusao_da_carga(protocolo)


def _inclusao_desta_casa(con, protocolo: Any) -> dict | None:
    """`{carga, hash}` da inclusão desta casa por arquivo, ou None. A carga
    «digo» (D3) só conta com o arquivo dela guardado e conferido. Só lê."""
    lote = inclusao_da_carga(protocolo)
    if lote:
        return lote
    achado = _PROTOCOLO_DA_CARGA_DIGO.match(_texto(protocolo))
    if achado and SCA.do_lote(con, achado.group(1), achado.group(2)):
        return {"carga": achado.group(1), "hash": achado.group(2).lower()}
    return None


def cpf_foi_ignorado_na_inclusao(con, assento_id: int,
                                 _abertos: dict | None = None) -> bool | None:
    """Se a inclusão do NASCIMENTO pela carga por arquivo levou o CPF do
    registrado «ignorado» (True) ou o número (False), lido no `.mrc` guardado
    (T075). None quando não se sabe: sem uma inclusão só, sem o arquivo
    guardado, ele não abre, ou a matrícula mudou depois do envio (T075-B: a de
    agora acharia outro registro). Só lê; `_abertos` guarda o XML de cada
    arquivo aberto, para quem pergunta de muitos assentos.

    D5 (T075): a averbação do CPF desse nascimento não «já foi na inclusão»,
    ainda que lavrada antes da carga."""
    a = _assento(con, assento_id)
    if a is None or _texto(a.get("especie")).upper() != "NASCIMENTO":
        return None
    inclusoes = [e for e in envios_do_assento(con, assento_id)
                 if e.get("central") == CENTRAL
                 and _texto(e.get("situacao")).upper() == GENV.ENVIADO
                 and e.get("origem") != ORIGEM_DA_TELA
                 and _texto(e.get("referencia")).startswith("rc_assentos:")
                 and _inclusao_desta_casa(con, e.get("protocolo"))]
    if len(inclusoes) != 1:
        return None
    if _matricula_mudada(con, a, inclusoes[0].get("enviado_em")):
        return None
    lote = _inclusao_desta_casa(con, inclusoes[0]["protocolo"])
    abertos = {} if _abertos is None else _abertos
    chave = (lote["carga"], lote["hash"])
    if chave not in abertos:
        abertos[chave] = None
        mrc = SCA.ler(con, lote["carga"], lote["hash"])
        if mrc is not None:
            bd = banco(con)
            cns = ""
            for nome in ("serventia_cns", "ri_cns"):
                linha = bd.um("SELECT value FROM settings WHERE key = %s", (nome,))
                cns = cns or _texto(linha["value"] if linha else "")
            try:
                abertos[chave] = abrir_mrc(mrc, cns=cns, hash_anotado=lote["hash"])
            except AlteracaoAcervoError:
                pass
    if abertos[chave] is None:
        return None
    try:
        registro = achatar(registro_da_matricula(abertos[chave], a.get("matricula")))
    except (AlteracaoAcervoError, RCM.MatriculaError):
        return None
    return (not _texto(registro.get("cpf"))
            or _texto(registro.get("cpfIgnorado")).lower() == "true")


def envios_do_assento(con, assento_id: int) -> list[dict]:
    """Todas as linhas de `ge_envios` do assento no SIRC (inclusão, alteração e
    cancelamento), de qualquer origem e situação. Só lê."""
    bd = banco(con)
    if not bd.tem_tabela("ge_envios"):
        return []
    aid = int(assento_id)
    return bd.ler(
        """SELECT * FROM ge_envios
            WHERE central IN ('SIRC', 'SIRC_CANCELAMENTO')
              AND (referencia = %s OR referencia LIKE %s OR referencia LIKE %s)
         ORDER BY id""",
        (f"rc_assentos:{aid}", f"rc_assentos:{aid}:%", f"rc_atos:{aid}:%"))


def _o_que_e(envio: dict) -> str:
    """A outra entrada, dita para a tela."""
    ref = _texto(envio.get("referencia"))
    situacao = _texto(envio.get("situacao")).upper()
    if envio.get("origem") == ORIGEM_DA_TELA:
        porque = "a alteração já foi aceita por esta tela"
    elif situacao == GENV.JA_NO_SIRC:
        porque = "o SIRC disse que o registro já estava lá (outro canal)"
    elif situacao == DISPENSADO:
        porque = "há dispensa registrada"
    elif _texto(envio.get("central")) == "SIRC_CANCELAMENTO":
        porque = "há cancelamento de termo registrado"
    elif ref.startswith("rc_atos:"):
        porque = "já há alteração registrada"
    else:
        porque = "há outra entrada no SIRC"
    return (f"{porque}: {ref} ({situacao.lower()}), «{_texto(envio.get('protocolo'))[:120]}»")


# ------------------------------------------------ o assento e os atos


def _assento(con, assento_id: int) -> dict | None:
    linha = banco(con).um("SELECT * FROM rc_assentos WHERE id = %s",
                          (int(assento_id),))
    return dict(linha) if linha else None


def atos_do_assento(con, assento_id: int) -> list[dict]:
    """Todos os atos que vão no bloco — os MESMOS que `pendentes_de_remessa`
    junta na alteração: cada alteração leva o registro inteiro de novo, e o ato
    que ficasse de fora seria apagado lá."""
    bd = banco(con)
    # `data_motivo` é coluna nova (`rc_schema.MIGRACOES`, 09/12/2026); sem ela,
    # vazia — e a averbação judicial fica retida, que é o lado seguro.
    data_motivo = ("data_motivo" if bd.tem_coluna("rc_atos", "data_motivo")
                   else "NULL AS data_motivo")
    return bd.ler(
        f"""SELECT id, tipo, data_ato, fundamento, origem, natureza, teor,
                  criado_por, origem_chave, {data_motivo} FROM rc_atos
            WHERE assento_id = %s AND tipo IN ('AVERBACAO','ANOTACAO','RETIFICACAO')
         ORDER BY data_ato NULLS FIRST, id""", (int(assento_id),))


# ------------------------------------------------ o ato que muda dado
#
# Decisão do titular (09/12/2026): muda dado o art. 109 e o art. 110; as
# naturezas de retificação, de nome, de prenome e de filiação; e o ato do tipo
# RETIFICAÇÃO. O CPF averbado (art. 347) NÃO muda dado — acrescenta um.
NATUREZAS_QUE_MUDAM_DADO = frozenset({
    "retificacao", "alteracao_nome", "prenome_art56", "prenome_genero",
    "reconhecimento_filiacao"})
_ARTIGO_QUE_MUDA_DADO = re.compile(r"\bart(igo|\.)?\s*(109|110)\b")
# O nome depois do casamento. Desde o T062 o montador o manda
# (`nomeConjugePosCasamento`, em `sirc_remessa._conjuge`), e corrigi-lo na ficha
# muda o XML como qualquer outro campo.
_NOME_DE_CASADO = re.compile(r"\bnome\b[^.;]{0,60}\bcasad[ao]\b|\bnome de casad[ao]\b"
                             r"|\b(apos|pos)[ -]?(o )?casamento\b")


def _texto_do_ato(ato: dict) -> str:
    return SIRC._sem_acento_minusculo(
        f"{_texto(ato.get('fundamento'))} \n {_texto(ato.get('teor'))}")


def muda_dado(ato: dict) -> bool:
    """O ato muda dado do registro? Só calcula. Ver a decisão acima."""
    tipo = _texto(ato.get("tipo")).upper()
    if tipo == "RETIFICACAO":
        return True
    if tipo != "AVERBACAO":
        return False
    if _texto(ato.get("natureza")).lower() in NATUREZAS_QUE_MUDAM_DADO:
        return True
    if (_texto(ato.get("natureza")).lower() == SIRC.NATUREZA_DO_CPF
            or SIRC._motivo_averbacao(ato.get("fundamento")) == "ANOTACAO_CPF"):
        return False
    return bool(_ARTIGO_QUE_MUDA_DADO.search(_texto_do_ato(ato)))


def _muda_nome_de_casado(especie: str, atos: list[dict]) -> bool:
    """O ato muda o nome de casado(a)? Só calcula."""
    return especie in ("CASAMENTO", "CASAMENTO_RELIGIOSO") and any(
        _NOME_DE_CASADO.search(_texto_do_ato(a)) for a in atos)


#: A régua (iii), com as palavras da decisão.
FICHA_COMO_ANTES = ("a averbação muda dado do registro e a ficha está como antes: "
                    "atualize a ficha antes de enviar")


#: A situação da dispensa com motivo do RC017 (`gestor_envios.DISPENSADO` na
#: main). LITERAL de propósito: a produção ainda não tem a constante (hotfix).
DISPENSADO = "DISPENSADO"

_TIPOS_DOS_ATOS = ("AVERBACAO", "ANOTACAO", "RETIFICACAO")

# O NOME DEPOIS DO CASAMENTO QUE A INCLUSÃO NÃO LEVAVA (T062). A carga do acervo
# subiu sem `nomeConjugePosCasamento`; a alteração montada hoje o leva para quem
# mudou de nome. Não é «campo a mais» que recusa: é dado novo para o SIRC, e por
# isso vai a confirmar, com a caixa dele, como a diferença de valor. A marca de
# nome especial dele passa como as outras marcas.
NOME_POS_CASAMENTO = "nomeConjugePosCasamento"
_MARCA_DO_NOME_POS = "nomeConjugePosCasamentoEspecial"
PORQUE_NOME_POS_NOVO = ("nome depois do casamento, que a inclusão não levava "
                        "(T062): o SIRC passa a tê-lo")

# O CÔNJUGE «IGNORADO» (T063-C, 11/12/2026). Desde a decisão do titular, o
# montador manda, em cada cônjuge, o dado da ficha ou o marcador de ignorado
# (`sirc_remessa._conjuge`): data de nascimento, ocupação, nome depois do
# casamento, documentos sem CPF e o endereço. A inclusão da carga anterior não
# levava nem um nem outro. Na alteração:
#   · o MARCADOR em `true` que a inclusão não tinha não é mudança de dado: o
#     SIRC tinha o campo nulo, e «ignorado» diz o mesmo — passa, sem caixa;
#   · o DADO que a inclusão não tinha é dado novo no SIRC: vai a confirmar, com
#     a caixa, como o nome depois do casamento da T062. Não prova que a ficha
#     foi corrigida pelo ato (`_diferencas_do_ato`);
#   · o MARCADOR em `true` que a inclusão tinha e sai porque o dado dele entra
#     (a inclusão feita depois da T063-C) passa, sem caixa: quem se confirma é
#     o dado.
# Só no nível do cônjuge (`conjuge1[1]/...`): as filiações seguem como estão.
_MARCADORES_DO_CONJUGE = frozenset(SIRC.MARCADORES_DO_CONJUGE)
_DADOS_DO_CONJUGE = frozenset(SIRC.DADOS_DO_CONJUGE)
_NIVEL_DO_CONJUGE = re.compile(r"conjuge[12]\[1\]/(\w+)")
PORQUE_MARCADOR_DO_CONJUGE = ("marcador de ignorado do cônjuge (T063-C): a "
                              "inclusão não tinha o dado, e ele continua sem")
PORQUE_DADO_DO_CONJUGE_NOVO = ("dado do cônjuge que a inclusão não levava "
                               "(T063-C): o SIRC passa a tê-lo")
PORQUE_MARCADOR_DO_CONJUGE_SAI = ("marcador de ignorado do cônjuge (T063-C) que "
                                  "sai porque o dado entra")
# O marcador → o campo dele, no nível do cônjuge. O de documentos fica com a
# régua do CPF averbado (`CAMINHOS_DO_CPF`).
_DADO_DO_MARCADOR = {
    **{SIRC.MARCADOR_IGNORADO[d]: d for d in SIRC.DADOS_DO_CONJUGE},
    "nomeConjugePosCasamentoIgnorado": NOME_POS_CASAMENTO}


def _do_conjuge(caminho: str, nomes: frozenset) -> bool:
    """Se o caminho é um destes campos no nível do cônjuge. Só calcula."""
    m = _NIVEL_DO_CONJUGE.fullmatch(caminho)
    return bool(m) and m.group(1) in nomes

# O CPF AVERBADO DEPOIS DA INCLUSÃO (11/12/2026). A carga subiu com o CPF
# «ignorado»; averbado o CPF, a alteração leva o número e o marcador sai (ou
# vira false) — o par que o montador escreve (o valor OU o marcador; o XSD deixa
# os dois opcionais, e a regra «nunca os dois» é do manual). Era «campo a mais» e
# «campo a menos», e toda averbação de CPF posterior à inclusão ficava sem
# caminho. Com ato de CPF PENDENTE daquela pessoa, o número e o marcador vão a
# confirmar, com a caixa, SE o número que vai é o que o teor do ato averba (só
# os dígitos); outro número recusa. Só a pessoa A QUEM O ATO SE REFERE, pelos
# caminhos do XSD (`schemas/sirc`), como `achatar` os lê:
#   · NASCIMENTO — o registrado: `cpf` e `cpfIgnorado`, na raiz do registro;
#   · ÓBITO — o falecido: `documentosFalecido[CPF]` (dono, número e tipo) e os
#     marcadores `cpfFalecidoIgnorado` e `documentosFalecidoIgnorado`;
#   · CASAMENTO — o cônjuge do «primeiro/segundo nubente» do teor (ou, sem o
#     rótulo, do nome do teor, se for de um nubente só): `conjugeN[1]/
#     documentosConjuge[CPF]` e os marcadores `conjugeN[1]/cpfConjugeIgnorado` e
#     `documentosConjugeIgnorado` (este desde a T063-C).
# A filiação, o declarante e o resto seguem a régua de sempre. O dono e o tipo do
# documento (valores fixos, conferidos) vão como diferença permitida.
PORQUE_CPF_AVERBADO = ("CPF averbado depois da inclusão (ato de CPF pendente, o "
                       "mesmo número do teor): o SIRC passa a tê-lo")
PORQUE_MARCA_DO_CPF = ("o marcador de CPF ignorado sai porque o CPF averbado "
                       "passa a ir (ato de CPF pendente)")
PORQUE_DOC_DO_CPF = "dono e tipo do documento do CPF averbado (ato de CPF pendente)"

# A CORREÇÃO DA CARGA (T067-B): ver o cabeçalho. O porquê leva o motivo.
PORQUE_CORRECAO_DA_CARGA = "correção da carga (manual 5.9)"
MINIMO_DO_MOTIVO_DA_CORRECAO = 20
MAXIMO_DO_MOTIVO_DA_CORRECAO = 300
_ONDE_SE_CONFERIU = re.compile(r"\b(livro|folha|fls?|termo|digitaliza\w*|imagem)\b")


# A IDADE QUE A CARGA LEVOU COMO IGNORADA: ver o cabeçalho. Os três porquês
# começam por `_PORQUE_IDADE`, que o template lê para dizer «como está na ficha».
_PORQUE_IDADE = "idade que a carga levou como ignorada"
PORQUE_IDADE_IGNORADA = (f"{_PORQUE_IDADE} (o texto «NN anos» não era só "
                         "número): o SIRC passa a tê-la, como está na ficha")
PORQUE_MARCA_DA_IDADE = (f"{_PORQUE_IDADE}: o marcador idadeIgnorada sai porque "
                         "a idade passa a ir")
PORQUE_MARCA_DA_DATA = (f"{_PORQUE_IDADE}: o marcador dataNascimentoIgnorada sai "
                        "porque vai a idade (data OU idade, como o montador escreve)")
_IDADE_DE_NUMERO = re.compile(r"\d{1,3}")


def _doc_do_cpf(bloco: str, dono: str) -> dict:
    return {"numero": f"{bloco}[CPF]/numero",
            "junto": {f"{bloco}[CPF]/dono": dono, f"{bloco}[CPF]/tipo": "CPF"}}


#: De quem é o CPF, por espécie, e os caminhos dele no registro achatado:
#: `numero`; `junto` (os outros campos do documento, com o valor fixo);
#: `marcas` (os marcadores de ignorado que eram true e saem ou viram false).
CAMINHOS_DO_CPF: dict[str, dict[str, dict]] = {
    "NASCIMENTO": {"REGISTRADO": {"numero": "cpf", "junto": {},
                                  "marcas": ("cpfIgnorado",)}},
    "OBITO": {"FALECIDO": {**_doc_do_cpf("documentosFalecido", "FALECIDO"),
                           "marcas": ("cpfFalecidoIgnorado",
                                      "documentosFalecidoIgnorado")}},
    **{especie: {f"NUBENTE{n}": {
        **_doc_do_cpf(f"conjuge{n}[1]/documentosConjuge", f"CONJUGE{n}"),
        # `documentosConjugeIgnorado` sai com o CPF desde a T063-C.
        "marcas": (f"conjuge{n}[1]/cpfConjugeIgnorado",
                   f"conjuge{n}[1]/documentosConjugeIgnorado")} for n in (1, 2)}
       for especie in ("CASAMENTO", "CASAMENTO_RELIGIOSO")},
}
_NUBENTE_DO_TEOR = re.compile(r"referente\s+ao?\s+(primeiro|segundo)\s+nubente\b")
_NOME_DO_TEOR = re.compile(r"referente\s+a[oa]?\s+([^,.]+?)\s*(?:,\s*([^.]+?))?\s*\.",
                           re.I)


def eh_ato_de_cpf(ato: dict) -> bool:
    """Averbação ou anotação de CPF: natureza `cpf_347`, teor de CPF
    (`rc_cpf.eh_teor_cpf`) ou motivo ANOTACAO_CPF pelo fundamento. Só calcula."""
    if _texto(ato.get("tipo")).upper() not in ("AVERBACAO", "ANOTACAO"):
        return False
    return (_texto(ato.get("natureza")).lower() == SIRC.NATUREZA_DO_CPF
            or RCPF.eh_teor_cpf(ato.get("teor"))
            or SIRC._motivo_averbacao(ato.get("fundamento")) == "ANOTACAO_CPF")


def _so_digitos(valor: Any) -> str:
    return re.sub(r"\D", "", _texto(valor))


def _de_quem(especie: str, ato: dict, nubentes: dict[str, list[str]]) -> str:
    """A pessoa do ato de CPF, ou "" quando o teor não diz. Só calcula.

    Nascimento e óbito têm um principal só. No casamento vale o rótulo que o
    sistema escreve no teor («referente ao primeiro/segundo nubente»); sem ele,
    o nome do teor, se for o (nome ou nome depois do casamento) de UM nubente."""
    pessoas = list(CAMINHOS_DO_CPF.get(especie, {}))
    if len(pessoas) == 1:
        return pessoas[0]
    teor = _texto(ato.get("teor"))
    rotulo = _NUBENTE_DO_TEOR.search(SIRC._sem_acento_minusculo(teor))
    if rotulo:
        return "NUBENTE1" if rotulo.group(1) == "primeiro" else "NUBENTE2"
    achado = _NOME_DO_TEOR.search(teor)
    if not achado:
        return ""
    nome = SIRC._letras(achado.group(2) or achado.group(1))
    donos = [papel for papel, nomes in nubentes.items() if nome and nome in nomes]
    return donos[0] if len(donos) == 1 else ""


def nubentes(con, assento_id: int) -> dict[str, list[str]]:
    """Os nomes (e o nome depois do casamento) de cada nubente. Só lê."""
    saida: dict[str, list[str]] = {}
    for r in banco(con).ler(
            "SELECT * FROM rc_pessoas WHERE assento_id = %s "
            "AND papel IN ('NUBENTE1','NUBENTE2')", (int(assento_id),)):
        saida.setdefault(_texto(r.get("papel")).upper(), []).extend(
            SIRC._letras(r.get(c)) for c in ("nome", "nome_pos") if _texto(r.get(c)))
    return saida


def cpf_dos_atos(especie: str, pendentes: list[dict],
                 nomes: dict[str, list[str]] | None = None) -> dict | None:
    """O CPF que os atos de CPF pendentes averbam, por pessoa. Só calcula.

    None sem ato de CPF pendente (ou em espécie sem CPF: o natimorto): nada
    muda. Senão `{pessoa: {numero, problema, caminhos}}` — `numero` só com
    dígitos, lido do teor (`rc_cpf.extrair_cpf_do_teor`, que confere o dígito);
    `problema` diz por que não há um número só. O ato de casamento que não diz
    de qual nubente é põe problema nos dois: na dúvida, nenhum se confirma."""
    especie = _texto(especie).upper()
    caminhos = CAMINHOS_DO_CPF.get(especie)
    atos = [a for a in pendentes if eh_ato_de_cpf(a)]
    if not caminhos or not atos:
        return None
    por_pessoa: dict[str, list[dict]] = {}
    for a in atos:
        por_pessoa.setdefault(_de_quem(especie, a, nomes or {}), []).append(a)
    saida = {}
    for pessoa, seus in por_pessoa.items():
        if not pessoa:
            continue
        numeros = {_so_digitos(n) for n in (RCPF.extrair_cpf_do_teor(a.get("teor"))
                                            for a in seus) if n}
        um = len(numeros) == 1
        saida[pessoa] = {
            "numero": next(iter(numeros)) if um else "",
            "caminhos": caminhos[pessoa],
            "problema": "" if um else (
                "os atos de CPF pendentes desta pessoa averbam números diferentes"
                if numeros else
                "o teor do ato de CPF pendente não traz um CPF que se leia (com o "
                "dígito que fecha)")}
    if "" in por_pessoa:
        for pessoa in caminhos:
            saida[pessoa] = {"numero": "", "caminhos": caminhos[pessoa],
                             "problema": "há ato de CPF pendente que não diz de qual "
                                         "nubente é (nem pelo rótulo, nem pelo nome)"}
    return saida


# ------------------------------------------------ a cópia da margem em dobro (T084)
#
# Os scripts da margem («lancar_margem», ordem do oficial de 10/11/2026, e o
# «atos_a_margem_do_acervo», de 09/11) copiaram para a ficha, como ato, as
# etiquetas da margem do livro de papel: origem IMPORTACAO,
# `origem_chave` ACERVO_TRANSCRITO:MARGEM:…, sem selo. Em algumas fichas a
# averbação de CPF já estava lavrada aqui, e a alteração, que leva TODOS os atos
# do assento, mandou ao SIRC duas «Anotação de CPF». A cópia de CPF que repete
# a lavrada sai da ALTERAÇÃO (o banco não muda): mesmo CPF (só os dígitos), ou
# cópia sem número nenhum quando há CPF lavrado. CPF diferente, número que não
# se lê inteiro e cópia de outra natureza ficam. A tela diz o que saiu.
CRIADO_PELO_SCRIPT_DA_MARGEM = "lancar_margem"
CHAVE_DA_MARGEM = "ACERVO_TRANSCRITO:MARGEM:"
_CPF_NO_TEOR = re.compile(
    r"(?<![\dA-Za-z])(?<!\d[\s.\-–!])\d(?:[\s.\-–!]{0,2}\d){10}(?![\dA-Za-z])")
_ALGUM_NUMERO = re.compile(r"\d(?:[\s.\-–!]{0,2}\d){7,}")
_O_ATO = {"AVERBACAO": "averbação", "ANOTACAO": "anotação"}


def eh_copia_da_margem(ato: dict) -> bool:
    """O ato que um script da margem copiou do livro (ver acima). Só calcula."""
    return (_texto(ato.get("criado_por")).startswith(CRIADO_PELO_SCRIPT_DA_MARGEM)
            or _texto(ato.get("origem_chave")).startswith(CHAVE_DA_MARGEM))


def cpfs_do_teor(teor: Any) -> set[str]:
    """Os números de 11 dígitos do teor, só os dígitos (sem conferir o dígito
    verificador: a cópia da margem traz o número como o livro o escreveu)."""
    return {_so_digitos(m) for m in _CPF_NO_TEOR.findall(_texto(teor))}


def copias_da_margem_repetidas(atos: list[dict]) -> list[dict]:
    """As cópias da margem que repetem a averbação de CPF lavrada (ver acima),
    cada uma `{ato, lavrado}` (o ato lavrado que é o mesmo). Só calcula."""
    lavrados = [a for a in atos if not eh_copia_da_margem(a) and eh_ato_de_cpf(a)]
    saida = []
    for a in atos if lavrados else []:
        natureza = _texto(a.get("natureza")).lower()
        if not eh_copia_da_margem(a) or not eh_ato_de_cpf(a) or (
                natureza and natureza != SIRC.NATUREZA_DO_CPF):
            continue
        numeros = cpfs_do_teor(a.get("teor"))
        if numeros:
            mesmo = next((x for x in lavrados
                          if numeros <= cpfs_do_teor(x.get("teor"))), None)
        elif _ALGUM_NUMERO.search(_texto(a.get("teor"))):
            mesmo = None                  # número que não se lê inteiro: fica
        else:
            mesmo = lavrados[0]           # «CPF n.» sem número
        if mesmo is not None:
            saida.append({"ato": a, "lavrado": mesmo})
    return saida


def nota_da_copia_omitida(omitida: dict) -> str:
    """O que a tela mostra da cópia que não vai."""
    lavrado = omitida["lavrado"]
    return (f"cópia da margem omitida: a "
            f"{_O_ATO.get(_texto(lavrado.get('tipo')).upper(), 'averbação')} "
            f"lavrada nº {lavrado.get('id')} é a mesma (a cópia é o ato "
            f"{omitida['ato'].get('id')}; fica na ficha e não vai ao SIRC)")


def _ultimo_envio_da_alteracao(enviados: set[str], assento_id: int):
    """A data do ato mais novo já enviado como alteração daquele assento.

    CÓPIA de `gestor_conferencia._ultimo_envio_da_alteracao` (#738), que a
    produção ainda não tem. Mudou lá, muda aqui: `test_a_regua_e_a_do_gestor`."""
    datas = [GC._dia(r.split(":", 2)[2]) for r in enviados
             if r.startswith(f"rc_atos:{int(assento_id)}:")]
    datas = [d for d in datas if d]
    return max(datas) if datas else None


def _ja_enviado(con, assento_id: int, enviados: set[str] | None = None):
    """A data do ato mais novo já registrado como alteração (tudo o que não é
    REJEITADO conta, como no gestor: o ENVIADO, o JA_NO_SIRC e a DISPENSA).
    `enviados`: as referências já lidas (`GC._referencias_enviadas`), para quem
    pergunta de muitos assentos (o robô da alteração)."""
    if enviados is None:
        if not banco(con).tem_tabela("ge_envios"):
            return None
        enviados = GC._referencias_enviadas(con, CENTRAL)
    return _ultimo_envio_da_alteracao(enviados, assento_id)


def _pendentes(con, assento_id: int, atos: list[dict],
               enviados: set[str] | None = None) -> list[dict]:
    """Os atos que o #738 cobra deste assento: lavrados AQUI (a origem do ato não
    é do acervo), do corte em diante, e depois da última alteração registrada.
    A régua é a de `regra_sirc_alteracao_do_acervo`, e não outra — mas escrita
    aqui, porque a produção não tem o #738 (ver o cabeçalho)."""
    ja = _ja_enviado(con, assento_id, enviados)
    saida = []
    for ato in atos:
        if _texto(ato.get("origem")) in GC.ORIGENS_DO_ACERVO:
            continue
        dia = GC._dia(ato.get("data_ato"))
        if dia is None or GC.antes_do_corte(dia) or (ja is not None and dia <= ja):
            continue
        saida.append(ato)
    return saida


def elegibilidade(con, assento_id: int) -> dict:
    """Se este assento pode ter a alteração mandada por esta tela. Só lê.

    Devolve `assento`, `recusas`, `inclusao` (a linha e `{carga, hash}`),
    `atos` (os que vão), `omitidas` (as cópias da margem que não vão, T084),
    `pendentes`, `tentativas` (as linhas desta tela), `incerto` (a tentativa
    sem desfecho) e `avisos`.
    """
    saida: dict = {"assento": None, "recusas": [], "inclusao": None, "atos": [],
                   "omitidas": [], "pendentes": [], "tentativas": [],
                   "incerto": None, "avisos": []}
    a = _assento(con, assento_id)
    if a is None:
        saida["recusas"].append("o assento não existe")
        return saida
    saida["assento"] = a
    recusas = saida["recusas"]
    aid = int(a["id"])
    origem = _texto(a.get("origem")).upper()
    if origem not in GC.ORIGENS_DO_ACERVO:
        recusas.append(f"a origem do assento é «{origem or 'vazia'}», e não do "
                       "acervo: a alteração dele vai pela remessa do dia")
    if _texto(a.get("situacao") or "ATIVO").upper() != "ATIVO":
        recusas.append("o assento não está ativo")
    # A cópia da margem que repete o CPF lavrado não vai (T084): a tela avisa.
    todos = atos_do_assento(con, aid)
    saida["omitidas"] = copias_da_margem_repetidas(todos)
    fora = {int(x["ato"]["id"]) for x in saida["omitidas"]}
    saida["atos"] = [x for x in todos if int(x["id"]) not in fora]
    saida["avisos"].extend(nota_da_copia_omitida(x) for x in saida["omitidas"])
    saida["pendentes"] = _pendentes(con, aid, saida["atos"])
    if not saida["pendentes"]:
        recusas.append("não há averbação, anotação ou retificação lavrada aqui "
                       "pendente de envio (a régua da cobrança do gestor, #738)")

    envios = envios_do_assento(con, aid)
    saida["tentativas"] = [e for e in envios if e.get("origem") == ORIGEM_DA_TELA]
    abertos = [e for e in saida["tentativas"] if estado(e) == INCERTO]
    if abertos:
        saida["incerto"] = abertos[-1]
        recusas.append(
            "há tentativa anterior desta tela SEM DESFECHO (INCERTO, registrada "
            f"em {_texto(abertos[-1].get('registrado_em'))[:16]}): confira no "
            "SIRC-Web e diga o que achou antes de qualquer reenvio")
    vivos = [e for e in envios if _texto(e.get("situacao")).upper() != REJEITADO]
    inclusoes = [e for e in vivos
                 if e.get("central") == CENTRAL
                 and _texto(e.get("situacao")).upper() == GENV.ENVIADO
                 and e.get("origem") != ORIGEM_DA_TELA
                 and _texto(e.get("referencia")).startswith("rc_assentos:")
                 and _inclusao_desta_casa(con, e.get("protocolo"))]
    if len(inclusoes) == 1:
        saida["inclusao"] = {**inclusoes[0],
                             **_inclusao_desta_casa(con, inclusoes[0]["protocolo"])}
    elif not inclusoes:
        recusas.append("não há inclusão deste assento por arquivo da carga "
                       "(carga-acervo ou carga-nome-atual, com o hash do arquivo; "
                       "carga-digo, com o arquivo guardado) registrada em Envios "
                       "às Centrais")
    else:
        recusas.append(f"há {len(inclusoes)} inclusões registradas: não se sabe "
                       "qual delas é o que o SIRC tem")
    for e in vivos:
        if e not in inclusoes:
            recusas.append(_o_que_e(e))

    # A CARGA DA CRC NÃO É ENTRADA NO SIRC: a inclusão do SIRC subiu depois e
    # foi aceita, o que prova que a CRC não a tinha repassado. Fica o aviso.
    if banco(con).tem_tabela("rc_crc_lote_assentos"):
        lotes = banco(con).ler(
            "SELECT lote_id FROM rc_crc_lote_assentos WHERE assento_id = %s "
            "ORDER BY lote_id", (aid,))
        if lotes:
            saida["avisos"].append(
                "o assento também foi na carga da CRC (lote "
                + ", ".join(str(x["lote_id"]) for x in lotes)
                + "); isso não é entrada no SIRC, e não impede")
    return saida


# ------------------------------------------------ a montagem e a régua


def registro_da_alteracao(assento: dict, atos: list[dict]) -> dict:
    """O registro na forma em que `pendentes_de_remessa` o entrega a `montar`."""
    return {**assento, "tipo": _texto(assento.get("especie")).upper(),
            "assento_id": int(assento["id"]), "onde": "rc_atos",
            "atos": [{"id": x.get("id"), "tipo": x["tipo"], "data_ato": x["data_ato"],
                      "fundamento": x["fundamento"], "natureza": x.get("natureza"),
                      "teor": x.get("teor"), "data_motivo": x.get("data_motivo")}
                     for x in atos]}


@lru_cache(maxsize=4)
def _esquema(arquivo: str):
    from lxml import etree
    caminho = PASTA_DOS_XSD / arquivo
    if not caminho.is_file():
        raise AlteracaoAcervoError(
            f"Falta o arquivo {caminho.name} em schemas/sirc na instalação.")
    return etree.XMLSchema(etree.parse(str(caminho)))


def fora_do_xsd(especie: str, xml: str) -> list[str]:
    from lxml import etree
    arquivo = _XSD_DA_ESPECIE.get(especie)
    if not arquivo:
        return [f"não há XSD para «{especie}»"]
    esquema = _esquema(arquivo)
    if esquema.validate(etree.fromstring(xml.encode("utf-8"))):
        return []
    return [f"o XML não passa no XSD: {e.message}" for e in esquema.error_log]


def _parser():
    from lxml import etree
    return etree.XMLParser(resolve_entities=False, no_network=True,
                           load_dtd=False, huge_tree=False)


def _nome(no) -> str:
    from lxml import etree
    return etree.QName(no).localname


def _filhos(no) -> list:
    return [f for f in no if isinstance(f.tag, str)]


def _registros(xml: str) -> list:
    """Os `registro*` do movimento. Texto de fora: DTD recusada."""
    from lxml import etree
    raiz = etree.fromstring(xml.encode("utf-8"), _parser())
    if raiz.getroottree().docinfo.doctype:
        raise AlteracaoAcervoError("o arquivo traz DTD; não se abre")
    return [f for f in _filhos(raiz) if _nome(f).startswith("registro")]


def blocos_dos_atos(registro) -> list[dict]:
    """Os blocos de averbação/anotação/retificação do registro, na ordem."""
    from lxml import etree
    saida = []
    for no in _filhos(registro):
        nome = _nome(no)
        if not nome.startswith(_BLOCOS_DOS_ATOS):
            continue
        campos = {_nome(c): (c.text or "") for c in _filhos(no)}
        tipo = ("AVERBACAO" if nome.startswith("averbacoes") else
                "ANOTACAO" if nome.startswith("anotacoes") else "RETIFICACAO")
        data = next((v for k, v in campos.items() if k.startswith("data")), "")
        motivo = next((v for k, v in campos.items() if k.startswith("motivo")), "")
        saida.append({"bloco": nome, "tipo": tipo, "data": data, "motivo": motivo,
                      "complemento": campos.get("dadosComplementares"),
                      "xml": etree.tostring(no, encoding="unicode")})
    return saida


def _na_ordem_do_bloco(atos: list[dict]) -> list[dict]:
    """Os atos na ordem em que `sirc_remessa._bloco_dos_atos` os escreve:
    averbações, anotações, retificações; dentro de cada tipo, a data."""
    por_data = sorted(atos, key=lambda a: _texto(a.get("data_ato")))
    return [a for tipo in TIPOS_DOS_ATOS for a in por_data
            if _texto(a.get("tipo")).upper() == tipo]


def regua_do_complemento(atos: list[dict], blocos: list[dict]) -> list[str]:
    """O que retém pelo complemento. Só lê; não corta e não completa nada."""
    if len(atos) != len(blocos):
        return [f"o XML leva {len(blocos)} bloco(s) de ato e o assento tem "
                f"{len(atos)}"]
    retidos = []
    for n, (ato, bloco) in enumerate(zip(_na_ordem_do_bloco(atos), blocos), 1):
        rotulo = (f"{bloco['tipo'].lower()} de "
                  f"{_texto(ato.get('data_ato'))[:10] or 'sem data'} (bloco {n})")
        # O texto do ato como vai ao SIRC: sem a referência interna (T061).
        texto_do_ato = SIRC.complemento_para_o_sirc(ato.get("fundamento"))[0]
        complemento = bloco["complemento"]
        if bloco["tipo"] in ("ANOTACAO", "RETIFICACAO") and not texto_do_ato:
            retidos.append(f"{rotulo}: o ato não tem texto, e a remessa poria "
                           f"«{complemento}» no lugar; não se inventa o complemento")
            continue
        if (bloco["tipo"] == "AVERBACAO" and bloco["motivo"] == "OUTROS"
                and not _texto(complemento)):
            retidos.append(f"{rotulo}: motivo OUTROS sem complemento; o SIRC exige "
                           "o texto, e o ato não o tem")
            continue
        # O ATO SEM FUNDAMENTO (T061): a régua é a da remessa
        # (`sirc_remessa.fundamento_valido`); com motivo estruturado, vai sem
        # complemento e não retém.
        if (not SIRC.fundamento_valido(ato.get("fundamento"))
                and (bloco["tipo"] != "AVERBACAO" or bloco["motivo"] == "OUTROS")):
            retidos.append(f"{rotulo}: o ato não tem fundamento para o SIRC (vazio, "
                           "curto ou só a marca da importação do acervo); escreva-o "
                           "em «SIRC: fundamento do ato»")
            continue
        if complemento is not None:
            tamanho = len(complemento)
            if tamanho < MINIMO_DO_COMPLEMENTO:
                retidos.append(f"{rotulo}: o complemento tem {tamanho} caractere(s), "
                               f"e o mínimo é {MINIMO_DO_COMPLEMENTO}")
            elif tamanho > MAXIMO_DO_COMPLEMENTO:
                retidos.append(f"{rotulo}: o complemento tem {tamanho} caracteres, "
                               f"e o máximo é {MAXIMO_DO_COMPLEMENTO}; não se corta")
    return retidos


def montar(con, assento: dict, atos: list[dict], *, cns: str) -> dict:
    """A alteração pelo montador da remessa, validada. Só lê.

    Devolve `xml` (o movimento inteiro, vazio se retido), `registro` (o
    elemento), `referencia`, `blocos`, `retidos` e `avisos`.
    """
    especie = _texto(assento.get("especie")).upper()
    registro = registro_da_alteracao(assento, atos)
    saida: dict = {"xml": "", "registro": None, "blocos": [], "retidos": [],
                   "avisos": [], "especie": especie,
                   "referencia": SIRC.referencia_do_envio(registro)}
    if not GENV._REF_ASSENTO.match(saida["referencia"]):
        saida["retidos"].append(f"a referência «{saida['referencia']}» não é a da "
                                "cobrança (falta a data do ato)")
    m = SIRC.montar(con, [registro], cns=cns)
    for r in m["retidos"]:
        saida["retidos"].extend(r["faltas"])
    for r in m["a_conferir"]:
        saida["avisos"].extend(r["conferir"])
    if m["retidos"] or not m["lotes"] or not m["lotes"][0]["quantos"]:
        if not saida["retidos"]:
            saida["retidos"].append("o montador da remessa não montou o registro")
        return saida
    lote = m["lotes"][0]
    xml = lote["xml"]
    saida["retidos"].extend(lote["avisos"])            # marcador e valor juntos
    if not lote["cabe"]:
        saida["retidos"].append("o XML passou do tamanho que o SIRC aceita")
    saida["retidos"].extend(fora_do_xsd(especie, xml))
    registros = _registros(xml)
    if len(registros) != 1 or not _nome(registros[0]).endswith("Alteracao"):
        saida["retidos"].append("o montador não devolveu UMA alteração")
        return saida
    saida["registro"] = registros[0]
    saida["blocos"] = blocos_dos_atos(registros[0])
    # O QUE FOI CORTADO DO COMPLEMENTO (T061): o ADMIN vê, por bloco, o trecho
    # do fundamento que não vai ao SIRC.
    # E A DATA QUE É A DO REGISTRO (T061): lida do fundamento ORIGINAL. Só avisa.
    if len(atos) == len(saida["blocos"]):
        for ato, bloco in zip(_na_ordem_do_bloco(atos), saida["blocos"]):
            bloco["cortado"] = SIRC.complemento_para_o_sirc(ato.get("fundamento"))[1]
            bloco["data_do_registro"] = SIRC.data_e_a_do_registro(ato.get("fundamento"))
    saida["retidos"].extend(regua_do_complemento(atos, saida["blocos"]))
    saida["avisos"].extend(
        f"o complemento do bloco {n} ({b['bloco']}) cita referência interna do "
        f"sistema («{_REFERENCIA_INTERNA.search(b['complemento']).group(0)}»), e ela "
        "vai ao SIRC como está" for n, b in enumerate(saida["blocos"], 1)
        if b["complemento"] and _REFERENCIA_INTERNA.search(b["complemento"]))
    saida["xml"] = xml
    return saida


# ------------------------------------------------ o fundamento do ato (T061)


def atos_e_fundamento(con, assento_id: int) -> list[dict]:
    """Os atos do assento, cada um com o que vai ao SIRC, se fica retido e se o
    fundamento pode ser escrito na tela. Só lê."""
    assento = _assento(con, assento_id) or {}
    especie = _texto(assento.get("especie")).upper()
    saida = []
    for ato in atos_do_assento(con, assento_id):
        valido = SIRC.fundamento_valido(ato.get("fundamento"))
        saida.append({**ato, "valido": valido, "pode_escrever": not valido,
                      "motivo": (SIRC.motivo_da_averbacao(especie, ato)
                                 if _texto(ato.get("tipo")).upper() == "AVERBACAO"
                                 else ""),
                      "falta": SIRC.falta_do_fundamento(especie, ato)})
    return saida


def gravar_fundamento_do_ato(con, assento_id: int, ato_id: int, texto: Any) -> dict:
    """Escreve o fundamento do ato SEM fundamento. GRAVA; devolve `{de, para}`.

    Só onde ele está vazio, curto ou é só a marca da importação do acervo
    (`sirc_remessa.fundamento_valido`). O fundamento válido não se sobrescreve
    aqui: corrigi-lo é correção de ofício, pela fila."""
    novo = _texto(texto)
    if not MINIMO_DO_COMPLEMENTO <= len(novo) <= MAXIMO_DO_COMPLEMENTO:
        raise AlteracaoAcervoError(
            f"O fundamento tem de ter de {MINIMO_DO_COMPLEMENTO} a "
            f"{MAXIMO_DO_COMPLEMENTO} caracteres (tem {len(novo)}).")
    if not SIRC.fundamento_valido(novo):
        raise AlteracaoAcervoError(
            "O texto não serve de fundamento: sem a referência interna do sistema, "
            "ou sendo só a marca da importação do acervo, não sobra o que dizer.")
    ato = next((x for x in atos_do_assento(con, assento_id)
                if int(x["id"]) == int(ato_id)), None)
    if ato is None:
        raise AlteracaoAcervoError("Esse ato não é deste assento.")
    if SIRC.fundamento_valido(ato.get("fundamento")):
        raise AlteracaoAcervoError(
            "O ato já tem fundamento. Corrigir fundamento válido é correção de "
            "ofício, pela fila; esta tela só escreve o que falta.")
    antes = ato.get("fundamento")
    feito = banco(con).escrever(
        "UPDATE rc_atos SET fundamento = %s WHERE id = %s AND assento_id = %s "
        "AND COALESCE(fundamento, '') = %s RETURNING id",
        (novo, int(ato_id), int(assento_id), antes or ""))
    if not feito:
        raise AlteracaoAcervoError("O fundamento mudou enquanto a tela estava aberta; "
                                   "abra de novo.")
    return {"de": antes, "para": novo}


# ------------------------------------------------ o .mrc da inclusão


def abrir_mrc(conteudo: bytes, *, cns: Any, hash_anotado: str) -> str:
    """O XML de dentro do `.mrc` — o inverso de `sirc_remessa.arquivo_mrc`
    (AES-128-ECB, PKCS#7, chave = MD5 do CNS sem zeros à esquerda; depois o
    GZIP). Antes de abrir, o MD5 do arquivo tem de começar pelo hash anotado no
    envio: é ele que prova que este é o arquivo que subiu. Não grava nada."""
    if not conteudo:
        raise AlteracaoAcervoError("Envie o arquivo .mrc da inclusão.")
    if len(conteudo) > MAXIMO_DO_MRC:
        raise AlteracaoAcervoError("O arquivo é maior do que um .mrc da carga pode ser.")
    md5 = hashlib.md5(conteudo).hexdigest()
    esperado = _texto(hash_anotado).lower()
    if len(esperado) < 8 or not md5.startswith(esperado):
        raise AlteracaoAcervoError(
            f"Este não é o arquivo da inclusão: o MD5 dele começa com {md5[:8]}, e "
            f"o envio anotado diz {esperado[:8] or '(nada)'}.")
    try:
        decifrador = Cipher(algorithms.AES(SIRC._chave_do_arquivo(cns)),
                            modes.ECB()).decryptor()
        preenchido = decifrador.update(conteudo) + decifrador.finalize()
        tirador = padding.PKCS7(128).unpadder()
        comprimido = tirador.update(preenchido) + tirador.finalize()
        with gzip.GzipFile(fileobj=io.BytesIO(comprimido)) as gz:
            cru = gz.read(MAXIMO_DO_XML + 1)
        if len(cru) > MAXIMO_DO_XML:
            raise ValueError("grande demais")
        return cru.decode(SIRC.CODIFICACAO)
    except (ValueError, OSError, EOFError, UnicodeDecodeError) as erro:
        raise AlteracaoAcervoError(
            "O arquivo bate com o hash, mas não abriu com o CNS da casa "
            f"({type(erro).__name__}).") from None


def _chave_da_matricula(valores: dict[str, str]) -> tuple:
    def forma(campo, v):
        v = _texto(v)
        return v if campo == "dvMatricula" else (v.lstrip("0") or "0")
    return tuple(forma(campo, valores.get(campo)) for campo, _ in _DA_MATRICULA)


def registro_da_matricula(xml_do_movimento: str, matricula: Any):
    """O registro daquela matrícula no movimento. Só um, ou erro."""
    p = RCM.partes(_texto(matricula))
    alvo = _chave_da_matricula({campo: p[chave] for campo, chave in _DA_MATRICULA})
    try:
        registros = _registros(xml_do_movimento)
    except AlteracaoAcervoError:
        raise
    except Exception:                       # noqa: BLE001 — XML de fora
        raise AlteracaoAcervoError("O XML de dentro do .mrc não se lê.") from None
    achados = [r for r in registros if _chave_da_matricula(
        {_nome(c): (c.text or "") for c in _filhos(r)}) == alvo]
    if not achados:
        raise AlteracaoAcervoError(
            f"O arquivo abriu ({len(registros)} registro(s)), e a matrícula deste "
            "assento não está nele.")
    if len(achados) > 1:
        raise AlteracaoAcervoError("A matrícula aparece mais de uma vez no arquivo.")
    return achados[0]


# ------------------------------------------------ o arquivo da carga, importado (D2)


_ESPECIE_DO_REGISTRO = re.compile(r"^registro(Nascimento|Casamento|Obito)Inclusao$")


def lotes_da_carga(con) -> list[dict]:
    """Os lotes da carga por arquivo registrados em Envios às Centrais, um por
    `{carga, hash}`, com os assentos que entraram (ENVIADO) e o arquivo guardado,
    se há. `enviados`: o primeiro `enviado_em` de cada assento (T075-B). Só lê."""
    bd = banco(con)
    if not bd.tem_tabela("ge_envios"):
        return []
    linhas = bd.ler(
        """SELECT referencia, protocolo, registrado_em, enviado_em FROM ge_envios
            WHERE central = %s AND situacao = %s AND COALESCE(origem, '') <> %s
              AND referencia LIKE %s AND protocolo LIKE %s
         ORDER BY id""",
        (CENTRAL, GENV.ENVIADO, ORIGEM_DA_TELA, "rc_assentos:%", "%carga-%"))
    lotes: dict[tuple, dict] = {}
    for r in linhas:
        lote = lote_do_protocolo(r["protocolo"])
        if not lote:
            continue
        g = lotes.setdefault((lote["carga"], lote["hash"]), {
            **lote, "protocolo": _texto(r["protocolo"]),
            "registrado_em": _texto(r["registrado_em"]), "assentos": [],
            "enviados": {}})
        try:
            aid = int(_texto(r["referencia"]).split(":")[1])
        except (IndexError, ValueError):
            continue
        if aid not in g["assentos"]:
            g["assentos"].append(aid)
        enviado = _texto(r["enviado_em"])
        if enviado and (aid not in g["enviados"] or enviado < g["enviados"][aid]):
            g["enviados"][aid] = enviado
    guardados = SCA.guardados(con)
    saida = []
    for g in sorted(lotes.values(), key=lambda x: (x["carga"], x["hash"])):
        meta = guardados.get(g["carga"])
        g["guardado"] = meta if meta and meta["md5"].startswith(g["hash"]) else None
        saida.append(g)
    return saida


#: A ação da auditoria de «Editar informações» do assento, que traz o de/para
#: da matrícula refeita (`atribuicoes_web`, T061).
ACAO_DA_CORRECAO = "RCPN_ASSENTO_CORRIGIDO"

#: A tela da alteração não compara nem envia o assento cuja matrícula mudou
#: depois do envio (T075-B).
MATRICULA_MUDADA = ("a matrícula mudou depois do envio (termo corrigido); o acerto "
                    "é a exclusão e nova inclusão no SIRC-Web, ato do titular")


def _chave_da_matricula_do_assento(matricula: Any) -> tuple | None:
    try:
        p = RCM.partes(_texto(matricula))
        return _chave_da_matricula({campo: p[ch] for campo, ch in _DA_MATRICULA})
    except (RCM.MatriculaError, KeyError, TypeError):
        return None


def _chaves_do_arquivo(registros) -> Counter:
    return Counter(_chave_da_matricula({_nome(c): (c.text or "") for c in _filhos(r)})
                   for r in registros)


def matricula_no_envio(con, assento_id: int, *, desde: Any) -> dict | None:
    """A matrícula que o assento tinha no envio do lote (`desde`), quando ela
    mudou depois: o «de» da PRIMEIRA troca registrada na auditoria depois do
    envio. Devolve `{assento, auditoria, em, chave}` (`chave` None: a troca está
    lá, mas o «de» não se lê), ou None (sem troca depois do envio, ou sem
    `desde`). Só lê.

    A prova é a linha de «Editar informações» (`ACAO_DA_CORRECAO`): «matricula»
    nos `campos` e o `de_para.matricula.de`."""
    bd = banco(con)
    desde = _texto(desde)[:19]
    if not desde or not bd.tem_tabela("audit_logs"):
        return None
    for linha in bd.ler(
            """SELECT id, ts, details FROM audit_logs
                WHERE action = %s AND entity_type = 'rc_assentos'
                  AND entity_id = %s AND ts > %s
             ORDER BY id""", (ACAO_DA_CORRECAO, int(assento_id), desde)):
        try:
            detalhe = json.loads(_texto(linha["details"]) or "{}")
        except ValueError:
            continue
        campos = detalhe.get("campos") if isinstance(detalhe, dict) else None
        if not isinstance(campos, list) or "matricula" not in campos:
            continue
        # A correção de antes do T061 (10/12/2026) não tem o de/para: a troca
        # está lá, e a matrícula do envio não se sabe (`chave` None).
        de_para = detalhe.get("de_para")
        troca = de_para.get("matricula") if isinstance(de_para, dict) else None
        de = troca.get("de") if isinstance(troca, dict) else None
        return {"assento": int(assento_id), "auditoria": int(linha["id"]),
                "em": _texto(linha["ts"])[:19],
                "chave": _chave_da_matricula_do_assento(de) if de else None}
    return None


def _matricula_mudada(con, assento: dict, desde: Any) -> dict | None:
    """`matricula_no_envio` quando ela se lê e não é a de agora; senão None
    (sem prova, vale a de agora, como antes). Só lê."""
    antes = matricula_no_envio(con, assento["id"], desde=desde)
    if (antes and antes["chave"] is not None
            and antes["chave"] != _chave_da_matricula_do_assento(assento.get("matricula"))):
        return antes
    return None


def conferir_arquivo_da_carga(con, conteudo: bytes, *, cns: str) -> dict:
    """Confere um `.mrc` de lote já registrado, para guardá-lo (D2). Só lê.

    Só passa o arquivo que: (1) tem o MD5 começando pelo hash anotado num lote
    ENVIADO, e num só; (2) abre com o CNS da casa (`abrir_mrc`); (3) só tem
    inclusões; e (4) tem dentro, uma vez cada, a matrícula de TODOS os assentos
    que entraram com aquele lote. Recusa com `AlteracaoAcervoError`.

    T075-B: o assento cuja matrícula mudou depois do envio se procura pela que
    tinha no envio (`matricula_no_envio`), e fica em `matricula_mudada`; o
    registro dele não pode ser também o de outro assento do lote. Sem troca
    provada, vale a de agora, como antes.

    Devolve `{lote, md5, especie, quantos, conferidos, matricula_mudada}`."""
    if not conteudo:
        raise AlteracaoAcervoError("O arquivo está vazio.")
    if len(conteudo) > MAXIMO_DO_MRC:
        raise AlteracaoAcervoError("O arquivo é maior do que um .mrc da carga pode ser.")
    md5 = hashlib.md5(conteudo).hexdigest()
    candidatos = [x for x in lotes_da_carga(con) if md5.startswith(x["hash"])]
    if not candidatos:
        raise AlteracaoAcervoError(
            f"Nenhum lote da carga registrado em Envios às Centrais tem este arquivo "
            f"(o MD5 dele começa com {md5[:8]}).")
    if len(candidatos) > 1:
        raise AlteracaoAcervoError(
            "Mais de um lote registrado bate com este arquivo ("
            + ", ".join(x["carga"] for x in candidatos[:5]) + "): não se sabe qual é.")
    lote = candidatos[0]
    xml = abrir_mrc(conteudo, cns=cns, hash_anotado=lote["hash"])
    try:
        registros = _registros(xml)
    except AlteracaoAcervoError:
        raise
    except Exception:                       # noqa: BLE001 — XML de fora
        raise AlteracaoAcervoError("O XML de dentro do .mrc não se lê.") from None
    especies = {(_ESPECIE_DO_REGISTRO.match(_nome(r)) or [None, None])[1]
                for r in registros}
    if not registros or None in especies:
        raise AlteracaoAcervoError(
            "O arquivo abriu, mas não é um lote só de inclusões.")
    if len(especies) > 1:
        raise AlteracaoAcervoError("O arquivo abriu, mas mistura espécies.")
    chaves = _chaves_do_arquivo(registros)
    no_envio, mudadas = {}, []
    for aid in lote["assentos"]:
        a = _assento(con, aid) or {}
        antes = (_matricula_mudada(con, a, lote["enviados"].get(aid))
                 if a.get("id") is not None else None)
        if antes:
            mudadas.append(antes)
        no_envio[aid] = (antes["chave"] if antes
                         else _chave_da_matricula_do_assento(a.get("matricula")))
    # O registro de quem mudou não pode ser também o de outro assento do lote
    # (a matrícula de agora de um pode ser a de antes do outro).
    usadas = Counter(no_envio.values())
    das_mudadas = {x["chave"] for x in mudadas}
    faltam = [aid for aid, chave in no_envio.items()
              if chave is None or chaves.get(chave) != 1
              or (usadas[chave] > 1 and chave in das_mudadas)]
    if faltam:
        raise AlteracaoAcervoError(
            f"O arquivo abriu ({len(registros)} registro(s)), mas {len(faltam)} dos "
            f"{len(lote['assentos'])} assento(s) registrados com a {lote['carga']} "
            "não estão nele uma vez só (assento "
            + ", ".join(str(x) for x in faltam[:5]) + "): não é o arquivo do lote.")
    especie = especies.pop().upper()
    return {"lote": lote, "md5": md5, "especie": especie, "quantos": len(registros),
            "conferidos": len(lote["assentos"]),
            "matricula_mudada": [{k: x[k] for k in ("assento", "auditoria", "em")}
                                 for x in mudadas]}


def importar_arquivo_da_carga(con, conteudo: bytes, *, cns: str,
                              registrado_por: str) -> dict:
    """Confere (`conferir_arquivo_da_carga`) e guarda o arquivo, cifrado. GRAVA,
    na transação de `con`. Nada vai a disco nem ao SIRC."""
    c = conferir_arquivo_da_carga(con, conteudo, cns=cns)
    try:
        g = SCA.guardar(con, conteudo, carga=c["lote"]["carga"],
                        hash_anotado=c["lote"]["hash"], especie=c["especie"],
                        quantos=c["quantos"], origem=SCA.IMPORTACAO,
                        registrado_por=registrado_por,
                        matricula_mudada=c["matricula_mudada"])
    except SCA.ArquivoDaCargaError as erro:
        raise AlteracaoAcervoError(str(erro)) from None
    return {**c, **g}


# ------------------------------------------------ a comparação


def achatar(registro) -> dict[str, str]:
    """O registro por caminho (`conjuge1/filiacoesConjuge[2]/nome`), lido do XML.
    Bloco que se repete leva o `tipo` dele (`documentosFalecido[CPF]`) ou a
    ordem (`filiacoesNascimento[1]`). Serve aos dois lados igual."""
    saida: dict[str, str] = {}

    def desce(no, prefixo):
        filhos = _filhos(no)
        nomes = [_nome(f) for f in filhos]
        vistos: Counter = Counter()
        for f, nome in zip(filhos, nomes):
            if not _filhos(f):
                chave = prefixo + nome
                if nomes.count(nome) > 1:
                    vistos[nome] += 1
                    chave += f"[{vistos[nome]}]"
                saida[chave] = (f.text or "").strip()
                continue
            tipo = _texto(f.findtext("tipo"))
            vistos[(nome, tipo)] += 1
            n = vistos[(nome, tipo)]
            indice = (f"{tipo}#{n}" if n > 1 else tipo) if tipo else str(n)
            desce(f, f"{prefixo}{nome}[{indice}]/")
    desce(registro, "")
    return saida


def _do_bloco_de_ato(caminho: str) -> str:
    """O bloco de ato a que o caminho pertence (`averbacoesNascimento[1]`), ou ""."""
    primeiro = caminho.split("/")[0]
    return primeiro if primeiro.split("[")[0].startswith(_BLOCOS_DOS_ATOS) else ""


#: Os caminhos do CPF (número, documento e marcadores), de todas as espécies.
_CAMINHOS_DO_CPF = frozenset(
    c for pessoas in CAMINHOS_DO_CPF.values() for d in pessoas.values()
    for c in (d["numero"], *d["junto"], *d["marcas"]))


def _fora_da_correcao_da_carga(campo: str) -> bool:
    """O CPF e o nome depois do casamento seguem a régua deles: a correção da
    carga não os alcança. Só calcula."""
    return (campo in _CAMINHOS_DO_CPF or "cpf" in campo.lower()
            or campo.split("/")[-1] in (NOME_POS_CASAMENTO, _MARCA_DO_NOME_POS))


def conferir_correcao_da_carga(assento: dict | None, motivo: Any) -> tuple[str, list[str]]:
    """A declaração de correção da carga (ver o cabeçalho). Só calcula.

    Devolve `(motivo, problemas)`: o motivo com os espaços arrumados e o que a
    impede — motivo curto, longo ou que não diz onde se conferiu, e o assento
    sem a digitalização do termo anexada. Com problema, a declaração não vale."""
    motivo = " ".join(_texto(motivo).split())
    problemas = []
    if len(motivo) < MINIMO_DO_MOTIVO_DA_CORRECAO:
        problemas.append(
            "correção da carga sem motivo: escreva onde se conferiu o valor certo "
            f"(livro, folha, termo ou a digitalização), com ao menos "
            f"{MINIMO_DO_MOTIVO_DA_CORRECAO} caracteres")
    elif len(motivo) > MAXIMO_DO_MOTIVO_DA_CORRECAO:
        problemas.append(f"o motivo da correção da carga passa de "
                         f"{MAXIMO_DO_MOTIVO_DA_CORRECAO} caracteres")
    elif not _ONDE_SE_CONFERIU.search(SIRC._sem_acento_minusculo(motivo)):
        problemas.append("o motivo da correção da carga não diz onde se conferiu "
                         "(livro, folha, termo ou a digitalização)")
    if not _texto((assento or {}).get("digi_sha256")):
        problemas.append(
            "o assento não tem a digitalização do termo anexada: a correção da "
            "carga só vale conferida com a imagem do livro (anexe-a na ficha)")
    return motivo, problemas


def token_da_diferenca(item: dict) -> str:
    """A caixa de UMA diferença: o campo e os dois valores. Se a ficha mudar
    entre a conferência e o clique, a caixa marcada não serve mais.

    SHA-256, e não o MD5 do XML: o valor do campo pode ser dado pessoal, e o
    CodeQL recusa MD5 sobre ele (o MD5 fica só onde o SIRC o pede)."""
    texto = f"{item['campo']}\x00{item.get('inclusao')}\x00{item.get('alteracao')}"
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:16]


def _igual_no_sirc(na_inclusao: Any, na_alteracao: Any) -> bool:
    """Os dois valores são o mesmo texto no SIRC (T087, D1). Só calcula.

    Desde a T087 o texto vai ao SIRC com «—», «–», aspas curvas e «…» trocados
    pelos de Latin-1 (`sirc_remessa.texto_para_o_sirc`). A inclusão antiga
    pode ter subido com o «—»; a alteração de agora leva o «-». Os dois lados
    passam pela mesma troca antes de comparar: a troca não é diferença, e não
    recusa. Qualquer outra diferença continua diferença."""
    return (na_inclusao == na_alteracao
            or SIRC.texto_para_o_sirc(na_inclusao) == SIRC.texto_para_o_sirc(na_alteracao))


def comparar(inclusao: dict[str, str], alteracao: dict[str, str], *,
             muda_dado: bool = False, cpf_do_ato: dict | None = None,
             correcao_da_carga: str = "") -> dict:
    """Campo a campo. RECUSA campo a menos, campo a mais e valor diferente;
    só o bloco dos atos e o `nomeEspecial` ausente na inclusão passam.

    O `nomeConjugePosCasamento` que a inclusão não tinha (T062) vai SEMPRE para
    `a_confirmar`: é diferença, e só vai com a caixa dela.

    T063-C: o marcador de ignorado do cônjuge em `true` que a inclusão não
    tinha passa (`permitidas`); o dado do cônjuge que ela não tinha (data de
    nascimento, endereço) vai a `a_confirmar`, com a caixa.

    Com `muda_dado` (há ato pendente que muda dado), o valor diferente em campo
    que existe nos dois lados não recusa: vai para `a_confirmar`, com o
    `token` da caixa que o ADMIN marca. Campo a menos e a mais recusam igual.

    Com `cpf_do_ato` (`cpf_dos_atos`: há ato de CPF pendente), o CPF da pessoa
    do ato que a inclusão não tinha e o marcador de ignorado que sai (ou vira
    false) vão para `a_confirmar` — só se o número é o do teor do ato (só os
    dígitos); senão recusam, dizendo por quê (`_cpf_averbado`).

    A idade da filiação que a carga levou como ignorada (`_idade_ignorada_na_
    carga`) e os marcadores que saem com ela vão para `a_confirmar`, com ou sem
    ato.

    Com `correcao_da_carga` (o motivo da declaração já conferida por
    `conferir_correcao_da_carga`), o valor diferente em campo que existe nos
    dois lados vai para `a_confirmar`, com o porquê da correção da carga e o
    `token` — salvo o CPF e o nome depois do casamento, que seguem a régua
    deles. Campo a menos e a mais recusam igual.

    T087 (D1): o valor que só difere pela troca dos sinais para Latin-1
    (`_igual_no_sirc`) conta como igual.

    Devolve `iguais` (a conta), `permitidas`, `a_confirmar` e `recusas` (listas
    de `{campo, inclusao, alteracao, porque}`)."""
    saida: dict = {"iguais": 0, "permitidas": [], "a_confirmar": [], "recusas": []}
    blocos_vistos: set[str] = set()
    do_cpf = {**_idade_ignorada_na_carga(inclusao, alteracao),
              **_cpf_averbado(inclusao, alteracao, cpf_do_ato)}
    for c in list(alteracao) + [c for c in inclusao if c not in alteracao]:
        na_inc, na_alt = c in inclusao, c in alteracao
        item = {"campo": c, "inclusao": inclusao.get(c), "alteracao": alteracao.get(c)}
        if c in do_cpf:
            lista, porque = do_cpf[c]
            saida[lista].append({**item, "porque": porque, **(
                {"token": token_da_diferenca(item)} if lista == "a_confirmar" else {})})
        elif na_inc and na_alt:
            if _igual_no_sirc(inclusao[c], alteracao[c]):
                saida["iguais"] += 1
            elif muda_dado:
                saida["a_confirmar"].append(
                    {**item, "porque": "valor diferente, com ato que muda dado",
                     "token": token_da_diferenca(item)})
            elif correcao_da_carga and not _fora_da_correcao_da_carga(c):
                saida["a_confirmar"].append(
                    {**item, "porque": f"{PORQUE_CORRECAO_DA_CARGA}: {correcao_da_carga}",
                     "token": token_da_diferenca(item)})
            else:
                saida["recusas"].append({**item, "porque": "valor diferente"})
        elif na_alt:
            bloco = _do_bloco_de_ato(c)
            if bloco:
                if bloco not in blocos_vistos:
                    blocos_vistos.add(bloco)
                    saida["permitidas"].append(
                        {"campo": bloco, "inclusao": None, "alteracao": "(bloco)",
                         "porque": "bloco do ato, que a inclusão não levava"})
            elif c.split("/")[-1] in _ESPECIAIS:
                saida["permitidas"].append(
                    {**item, "porque": "marca do nome especial (#770), que a "
                                       "inclusão não levava"})
            elif c.split("/")[-1] == NOME_POS_CASAMENTO:
                saida["a_confirmar"].append(
                    {**item, "porque": PORQUE_NOME_POS_NOVO,
                     "token": token_da_diferenca(item)})
            elif c.split("/")[-1] == _MARCA_DO_NOME_POS:
                saida["permitidas"].append(
                    {**item, "porque": "marca do nome especial do nome depois do "
                                       "casamento (T062), que a inclusão não levava"})
            elif (_do_conjuge(c, _MARCADORES_DO_CONJUGE)
                  and _texto(alteracao[c]).lower() == "true"):
                saida["permitidas"].append(
                    {**item, "porque": PORQUE_MARCADOR_DO_CONJUGE})
            elif _do_conjuge(c, _DADOS_DO_CONJUGE):
                saida["a_confirmar"].append(
                    {**item, "porque": PORQUE_DADO_DO_CONJUGE_NOVO,
                     "token": token_da_diferenca(item)})
            else:
                saida["recusas"].append(
                    {**item, "porque": "campo a mais: a inclusão não tinha"})
        elif _marcador_que_sai_com_o_dado(c, inclusao, alteracao):
            saida["permitidas"].append(
                {**item, "porque": PORQUE_MARCADOR_DO_CONJUGE_SAI})
        else:
            saida["recusas"].append(
                {**item, "porque": "campo a menos: o SIRC o apagaria"})
    return saida


def _marcador_que_sai_com_o_dado(campo: str, inclusao: dict[str, str],
                                 alteracao: dict[str, str]) -> bool:
    """O marcador do cônjuge em `true` na inclusão que sai porque o dado dele
    entra na alteração (e a inclusão não o tinha). Só calcula."""
    m = _NIVEL_DO_CONJUGE.fullmatch(campo)
    if not m or m.group(1) not in _DADO_DO_MARCADOR:
        return False
    dado = campo[: m.start(1)] + _DADO_DO_MARCADOR[m.group(1)]
    return (_texto(inclusao.get(campo)).lower() == "true"
            and dado in alteracao and dado not in inclusao)


def _idade_ignorada_na_carga(inclusao: dict[str, str],
                             alteracao: dict[str, str]) -> dict[str, tuple[str, str]]:
    """A idade da filiação que a carga levou como ignorada (ver o cabeçalho):
    os campos, cada um com a lista (`a_confirmar`) e o porquê. Só calcula.

    Vale por filiação (o prefixo de `.../idade`) só se: a inclusão diz
    `idadeIgnorada` true e não tem idade nem data de nascimento; a alteração
    leva a idade com 1 a 3 dígitos, sem data de nascimento e sem
    `idadeIgnorada` true. Fora disso, nada: os campos ficam na régua de
    sempre (e recusam)."""
    saida: dict[str, tuple[str, str]] = {}
    for campo in alteracao:
        if not campo.endswith("/idade") or "filiac" not in campo.lower():
            continue
        pre = campo[: -len("idade")]
        marca_idade, marca_data = f"{pre}idadeIgnorada", f"{pre}dataNascimentoIgnorada"
        if (campo in inclusao
                or _texto(inclusao.get(marca_idade)).lower() != "true"
                or f"{pre}dataNascimento" in inclusao
                or f"{pre}dataNascimento" in alteracao
                or _texto(alteracao.get(marca_idade)).lower() == "true"
                or not _IDADE_DE_NUMERO.fullmatch(_texto(alteracao[campo]))):
            continue
        saida[campo] = ("a_confirmar", PORQUE_IDADE_IGNORADA)
        if marca_idade not in alteracao:
            saida[marca_idade] = ("a_confirmar", PORQUE_MARCA_DA_IDADE)
        if (_texto(inclusao.get(marca_data)).lower() == "true"
                and marca_data not in alteracao):
            saida[marca_data] = ("a_confirmar", PORQUE_MARCA_DA_DATA)
    return saida


def _cpf_averbado(inclusao: dict[str, str], alteracao: dict[str, str],
                  cpf_do_ato: dict | None) -> dict[str, tuple[str, str]]:
    """Os campos do CPF averbado, cada um com a lista (`a_confirmar`,
    `permitidas` ou `recusas`) e o porquê. Só calcula.

    Só o CPF da pessoa do ato que a inclusão NÃO tinha. Número que não é o do
    teor (ou ato sem número que se leia) recusa o número, e os outros campos do
    CPF dela ficam na régua de sempre."""
    saida: dict[str, tuple[str, str]] = {}
    for d in (cpf_do_ato or {}).values():
        caminhos = d["caminhos"]
        numero = caminhos["numero"]
        if numero in inclusao or numero not in alteracao:
            continue
        if d["problema"]:
            saida[numero] = ("recusas", f"CPF a mais, e {d['problema']}: não se "
                                        "confirma")
            continue
        if _so_digitos(alteracao[numero]).zfill(11) != d["numero"].zfill(11):
            saida[numero] = ("recusas", "o CPF que vai não é o que o teor do ato de "
                                        "CPF pendente averba: corrija a ficha (ou o "
                                        "ato) antes de enviar")
            continue
        saida[numero] = ("a_confirmar", PORQUE_CPF_AVERBADO)
        for campo, valor in caminhos["junto"].items():
            if campo not in inclusao and alteracao.get(campo) == valor:
                saida[campo] = ("permitidas", PORQUE_DOC_DO_CPF)
        for campo in caminhos["marcas"]:
            if (_texto(inclusao.get(campo)).lower() == "true"
                    and _texto(alteracao.get(campo, "false")).lower() == "false"):
                saida[campo] = ("a_confirmar", PORQUE_MARCA_DO_CPF)
    return saida


# ------------------------------------------------ tudo junto, para a tela


def _md5(texto: str) -> str:
    return hashlib.md5(texto.encode("utf-8")).hexdigest()


def preparar(con, assento_id: int, *, cns: str, mrc: bytes | None = None,
             correcao_da_carga: Any = None) -> dict:
    """Elegibilidade, montagem, régua e — com o `.mrc` — a comparação. Só lê.

    `correcao_da_carga`: o motivo da correção da carga que o ADMIN declarou
    (None: não declarou). Fica em `p["correcao_da_carga"]` (`{motivo,
    problemas}`); com problema, não vale e não deixa enviar.

    Sem `mrc`, e com o arquivo da inclusão guardado (T075, `sirc_carga_arquivo`),
    a comparação usa o guardado: `p["mrc_guardado"]` diz qual, e
    `p["mrc_de_onde"]` diz de onde veio o arquivo comparado («enviado»,
    «guardado» ou vazio).

    T075-B: o assento cuja matrícula mudou depois do envio dele
    (`matricula_no_envio`) não compara: vai a recusa `MATRICULA_MUDADA`, e
    `p["matricula_mudada"]` diz a troca (`{assento, auditoria, em}`).

    `pode_enviar` só é verdade com tudo isso limpo e a comparação feita."""
    p = elegibilidade(con, assento_id)
    p.update({"xml": "", "xml_md5": "", "referencia": "", "blocos": [],
              "retidos": [], "comparacao": None, "erro_do_mrc": "",
              "mrc_md5": "", "pode_enviar": False, "especie": "",
              "mudam_dado": [], "incerto_md5": "", "cpf_do_ato": None,
              "correcao_da_carga": None, "mrc_guardado": None,
              "mrc_de_onde": "enviado" if mrc is not None else "",
              "matricula_mudada": None})
    if p["incerto"]:
        achado = _MD5_NA_MENSAGEM.search(_texto(p["incerto"].get("mensagem")))
        p["incerto_md5"] = achado.group(1) if achado else ""
    a = p["assento"]
    if a is None:
        return p
    p["especie"] = _texto(a.get("especie")).upper()
    # SÓ OS PENDENTES: o ato antigo que mudou dado já estava na ficha quando a
    # carga subiu, e não explica diferença nenhuma de agora.
    p["mudam_dado"] = [x for x in p["pendentes"] if muda_dado(x)]
    p["cpf_do_ato"] = cpf_dos_atos(
        p["especie"], p["pendentes"],
        nubentes(con, a["id"]) if p["especie"].startswith("CASAMENTO") else None)
    if correcao_da_carga is not None:
        motivo, problemas = conferir_correcao_da_carga(a, correcao_da_carga)
        p["correcao_da_carga"] = {"motivo": motivo, "problemas": problemas}
    if not p["atos"]:
        return p
    m = montar(con, a, p["atos"], cns=cns)
    p["avisos"].extend(m["avisos"])
    p.update({"referencia": m["referencia"], "blocos": m["blocos"],
              "retidos": m["retidos"]})
    if m["xml"]:
        p["xml"], p["xml_md5"] = m["xml"], _md5(m["xml"])
        for t in p["tentativas"]:
            if (estado(t) == RECUSADO and p["xml_md5"] in
                    _MD5_NA_MENSAGEM.findall(_texto(t.get("mensagem")))):
                p["recusas"].append(
                    "o SIRC já recusou este mesmo XML (em "
                    f"{_texto(t.get('registrado_em'))[:16]}: "
                    f"«{_texto(t.get('protocolo'))[:160]}»); corrija o que ele "
                    "apontou antes de mandar de novo")
    # O ARQUIVO GUARDADO (T075): o upload, quando há, vale; sem ele, o guardado.
    # Ele passa pelas MESMAS conferências do enviado, logo abaixo.
    if mrc is None and p["inclusao"]:
        p["mrc_guardado"] = SCA.do_lote(con, p["inclusao"]["carga"], p["inclusao"]["hash"])
        if p["mrc_guardado"]:
            mrc = SCA.ler(con, p["inclusao"]["carga"], p["inclusao"]["hash"])
            if mrc is None:
                p["mrc_guardado"] = None
                p["avisos"].append(
                    "o arquivo guardado desta carga não abriu (o cofre da pasta de "
                    "dados não tem a chave dele): envie o .mrc, ou importe-o de novo")
            else:
                p["mrc_de_onde"] = "guardado"
    # A MATRÍCULA REFEITA DEPOIS DO ENVIO (T075-B): o SIRC tem a de antes, e a
    # alteração com a de agora não acharia o registro — ou acharia o de outro
    # assento. Não compara nem envia.
    antes = (_matricula_mudada(con, a, p["inclusao"].get("enviado_em"))
             if p["inclusao"] else None)
    if antes:
        p["matricula_mudada"] = {k: antes[k] for k in ("assento", "auditoria", "em")}
        p["recusas"].append(MATRICULA_MUDADA)
        mrc = None
    if mrc is not None and not p["inclusao"]:
        p["erro_do_mrc"] = "Sem a inclusão por arquivo registrada, não há com que comparar."
    elif mrc is not None and m["registro"] is None:
        p["erro_do_mrc"] = "A alteração ficou retida; não há o que comparar."
    elif mrc is not None:
        p["mrc_md5"] = hashlib.md5(mrc).hexdigest()
        try:
            xml_da_inclusao = abrir_mrc(mrc, cns=cns, hash_anotado=p["inclusao"]["hash"])
            inclusao = registro_da_matricula(xml_da_inclusao, a.get("matricula"))
            if not _nome(inclusao).endswith("Inclusao"):
                raise AlteracaoAcervoError(
                    f"O registro desta matrícula no arquivo é «{_nome(inclusao)}», "
                    "e não uma inclusão.")
            p["comparacao"] = comparar(achatar(inclusao), achatar(m["registro"]),
                                       muda_dado=bool(p["mudam_dado"]),
                                       cpf_do_ato=p["cpf_do_ato"],
                                       correcao_da_carga=_correcao_que_vale(p))
            if p["mudam_dado"] and not _diferencas_do_ato(p):
                p["retidos"].append(_ficha_como_antes(a, p["especie"], p["mudam_dado"]))
        except AlteracaoAcervoError as erro:
            p["erro_do_mrc"] = str(erro)
        except RCM.MatriculaError as erro:
            p["erro_do_mrc"] = f"A matrícula do assento não se lê: {erro}"
    p["pode_enviar"] = bool(
        not p["recusas"] and not p["retidos"] and p["xml"]
        and p["comparacao"] is not None and not p["comparacao"]["recusas"]
        and not (p["correcao_da_carga"] or {}).get("problemas"))
    return p


def _correcao_que_vale(p: dict) -> str:
    """O motivo da correção da carga declarada e sem problema, ou ""."""
    c = p.get("correcao_da_carga") or {}
    return "" if c.get("problemas") else _texto(c.get("motivo"))


def _diferencas_do_ato(p: dict) -> list[dict]:
    """As diferenças que mostram a ficha corrigida pelo ato. O nome depois do
    casamento que a inclusão não levava (T062) só conta quando o ato é sobre o
    nome de casado(a): sem isso, ele não prova que a ficha foi atualizada. O
    CPF averbado (e o marcador dele) é do ato de CPF, e não prova nada aqui;
    nem o dado do cônjuge que a inclusão não levava (T063-C), que sai da ficha
    com ou sem ato."""
    dif = [x for x in p["comparacao"]["a_confirmar"]
           if x["porque"] not in (PORQUE_CPF_AVERBADO, PORQUE_MARCA_DO_CPF,
                                  PORQUE_DADO_DO_CONJUGE_NOVO)]
    if _muda_nome_de_casado(p["especie"], p["mudam_dado"]):
        return dif
    return [x for x in dif if x["porque"] != PORQUE_NOME_POS_NOVO]


def _ficha_como_antes(assento: dict, especie: str, atos: list[dict]) -> str:
    """A régua (iii), dizendo a verdade sobre onde se corrige."""
    onde = (f"em «Editar informações» do assento (/rcpn/{int(assento['id'])}/editar), "
            "com o motivo da correção")
    if _muda_nome_de_casado(especie, atos):
        return (f"{FICHA_COMO_ANTES} — o ato muda o nome de casado(a): corrija o "
                f"«nome após o casamento» do cônjuge {onde}. Desde o T062 ele vai "
                "ao SIRC (nomeConjugePosCasamento)")
    return f"{FICHA_COMO_ANTES} — {onde}"


def diferencas_sem_confirmacao(p: dict, confirmados: Any) -> list[dict]:
    """As diferenças de valor cuja caixa não veio marcada. Só calcula."""
    marcados = {_texto(x) for x in (confirmados or ())}
    return [x for x in ((p.get("comparacao") or {}).get("a_confirmar") or [])
            if x["token"] not in marcados]


def confirmacao_confere(p: dict, marcado: Any, digitado: Any) -> bool:
    """A caixa marcada, e a matrícula (só os dígitos) ou o id do assento digitado."""
    a = p.get("assento") or {}
    digitos = re.sub(r"\D", "", _texto(digitado))
    return bool(marcado) and bool(digitos) and digitos in (
        re.sub(r"\D", "", _texto(a.get("matricula"))), str(a.get("id")))


# ------------------------------------------------ o envio


def segundos_que_faltam(con, agora: datetime) -> int:
    """Quanto falta para o minuto entre envios. Desde a T075-C, contado de
    QUALQUER envio ao SIRC — esta tela, o robô da alteração e o das inclusões
    (`sirc_intervalo`), e não só das linhas desta tela."""
    return SINT.segundos_que_faltam(con, agora)


def ler_desfecho(resultado: Any, *, matricula: Any, referencia: str) -> tuple[str, str]:
    """(ACEITO | RECUSADO | INCERTO, o resumo lido). Só lê.

    ACEITO só com sucesso na operação de alteração DESTA matrícula e nenhum item
    dela dizendo outra coisa; RECUSADO só com erro lido para ela; o resto —
    resposta que não é relatório, matrícula ausente, operação com outro nome,
    itens que se contradizem — é INCERTO."""
    itens = SC.ler_relatorio(resultado)
    digitos = SC._so_digitos(matricula)
    meus = [x for x in itens if digitos and x["matricula"] == digitos]
    if not meus:
        return INCERTO, ("a resposta não é um relatório que fale desta matrícula"
                         if itens else "a resposta não é um relatório que se leia")
    marca = {True: "sucesso", False: "erro"}
    resumo = "; ".join(dict.fromkeys(
        f"{x['operacao'] or 'sem operação'} {marca.get(x['sucesso'], 'sem marca')}"
        + (f" «{x['mensagem'][:200]}»" if x["mensagem"] else "") for x in meus))
    r = SC.separar_por_relatorio({referencia: _texto(matricula)}, itens, central=CENTRAL)
    if r["aceitos"] and all(x["sucesso"] is True for x in meus):
        return ACEITO, resumo
    if r["recusados"]:
        return RECUSADO, resumo
    return INCERTO, resumo


def _gravar_inicio(con, p: dict, *, registrado_por: str, agora: datetime) -> int:
    agora_txt = agora.isoformat(timespec="seconds")
    # A CORREÇÃO DA CARGA fica na linha do envio: o motivo e quem declarou.
    correcao = _correcao_que_vale(p)
    correcao = (f"; {PORQUE_CORRECAO_DA_CARGA}, declarada por {registrado_por}: "
                f"{correcao}" if correcao else "")
    return int(banco(con).escrever(
        """INSERT INTO ge_envios (central, competencia, referencia, canal, situacao,
               protocolo, recibo_caminho, quantos, mensagem, enviado_em,
               registrado_em, registrado_por, origem)
           VALUES (%s, NULL, %s, 'API', %s, %s, NULL, 1, %s, %s, %s, %s, %s)
           RETURNING id""",
        (CENTRAL, p["referencia"], REJEITADO,
         f"{INCERTO}: alteração mandada pela API, sem desfecho lido; confira no "
         "SIRC-Web antes de qualquer reenvio",
         f"Alteração do acervo, assento {p['assento']['id']}; xml md5 "
         f"{p['xml_md5']}; mrc md5 {p['mrc_md5']}{correcao}",
         agora_txt, agora_txt, registrado_por, ORIGEM_DA_TELA))[0]["id"])


def _gravar_desfecho(con, envio_id: int, desfecho: str, resumo: str,
                     matricula: str) -> None:
    situacao = GENV.ENVIADO if desfecho == ACEITO else REJEITADO
    protocolo = {
        ACEITO: f"SIRC API, alteração aceita: matrícula {matricula}",
        RECUSADO: f"{RECUSADO}: o SIRC recusou a alteração da matrícula {matricula}",
        NAO_ENVIADO: f"{NAO_ENVIADO}: parou antes de falar com o SIRC",
        INCERTO: (f"{INCERTO}: alteração mandada pela API, sem desfecho lido; "
                  "confira no SIRC-Web antes de qualquer reenvio"),
    }[desfecho]
    bd = banco(con)
    anterior = _texto(bd.valor("SELECT mensagem FROM ge_envios WHERE id = %s",
                               (int(envio_id),)))
    bd.escrever(
        "UPDATE ge_envios SET situacao = %s, protocolo = %s, mensagem = %s "
        "WHERE id = %s AND origem = %s",
        (situacao, protocolo, f"{anterior}. Lido: {resumo}"[:1000], int(envio_id),
         ORIGEM_DA_TELA))


def enviar(db, assento_id: int, *, mrc: bytes | None, cns: str, marcado: Any,
           digitado: Any, registrado_por: str,
           agora: datetime | None = None, confirmados: Any = (),
           correcao_da_carga: Any = None,
           conferir: Callable[[dict], str] | None = None,
           pasta: Any = None) -> dict:
    """Confere tudo de novo, grava o INCERTO, chama o SIRC e grava o desfecho.

    `confirmados`: os `token` das diferenças de valor que o ADMIN marcou, uma a
    uma. Faltando qualquer uma, não vai.

    `correcao_da_carga`: o motivo da correção da carga, declarada de novo no
    clique (None: não declarada). Vai para a linha do envio, com quem declarou.

    `mrc` None: vale o arquivo guardado da inclusão (T075), conferido de novo
    aqui; sem ele, não vai.

    `conferir` (T075-C, o robô da alteração): a régua de quem manda sem gente.
    Recebe o `p` refeito aqui — o MESMO que vai — e o motivo que ela devolver
    impede o envio, antes do INCERTO. `pasta`: a pasta de dados da credencial
    do SIRC (o corredor da automação); None, a de sempre.

    Recusa antes do envio com `AlteracaoAcervoError` (nada enviado, nada
    gravado). Devolve `{desfecho, resumo, envio_id, referencia, xml_md5,
    correcao_da_carga}`."""
    if not _texto(registrado_por):
        raise AlteracaoAcervoError("Diga quem envia.")
    with db.connect() as con:
        p = preparar(con, assento_id, cns=cns, mrc=mrc,
                     correcao_da_carga=correcao_da_carga)
    if not p["mrc_de_onde"] and p["inclusao"]:
        raise AlteracaoAcervoError(
            "Não enviado: não há arquivo guardado desta carga; escolha de novo o "
            "arquivo .mrc da inclusão — a tela confere tudo outra vez no clique.")
    if not p["pode_enviar"]:
        motivos = (p["recusas"] + p["retidos"]
                   + (p["correcao_da_carga"] or {}).get("problemas", [])
                   + ([p["erro_do_mrc"]] if
                   p["erro_do_mrc"] else []) + [
                   f"«{x['campo']}»: {x['porque']}"
                   for x in (p["comparacao"] or {}).get("recusas", [])])
        raise AlteracaoAcervoError(
            "Não enviado: " + ("; ".join(motivos[:5]) or "falta a conferência do .mrc"))
    faltam_caixas = diferencas_sem_confirmacao(p, confirmados)
    if faltam_caixas:
        raise AlteracaoAcervoError(
            "Não enviado: confirme, uma a uma, as diferenças de valor — falta "
            + ", ".join(f"«{x['campo']}»" for x in faltam_caixas[:5]))
    if not confirmacao_confere(p, marcado, digitado):
        raise AlteracaoAcervoError(
            "Não enviado: marque a caixa e digite a matrícula (ou o id) do assento.")
    motivo = conferir(p) if conferir is not None else ""
    if motivo:
        raise AlteracaoAcervoError(f"Não enviado: {motivo}")
    # O minuto também vale para o processo: `sirc_cliente._bater` recusa antes
    # da rede, e essa recusa, depois do INCERTO gravado, bloquearia à toa.
    ultimo = getattr(SC, "_ULTIMO_ENVIO", None)
    if ultimo is not None and time.monotonic() - ultimo < INTERVALO_SEGUNDOS:
        raise AlteracaoAcervoError(
            f"Não enviado: o SIRC exige {INTERVALO_SEGUNDOS} s entre dois envios, e "
            "houve um agora há pouco. Espere e tente de novo.")
    agora = agora or datetime.now()
    a = p["assento"]
    with db.transaction() as con:
        # Dois ADMIN no mesmo minuto: um só passa, e o outro vê a linha dele.
        banco(con).travar("sirc_alteracao_acervo.envio")
        de_novo = elegibilidade(con, assento_id)
        if de_novo["recusas"]:
            raise AlteracaoAcervoError("Não enviado: " + "; ".join(de_novo["recusas"][:3]))
        faltam = segundos_que_faltam(con, agora)
        if faltam:
            raise AlteracaoAcervoError(
                f"Não enviado: o SIRC exige {INTERVALO_SEGUNDOS} s entre dois envios "
                f"(desta tela ou dos robôs). Faltam {faltam} s.")
        envio_id = _gravar_inicio(con, p, registrado_por=registrado_por, agora=agora)
    matricula = _texto(a.get("matricula"))
    try:
        resultado = SC.enviar(p["especie"], p["xml"], cns=cns,
                              **({"pasta": pasta} if pasta is not None else {}))
    except CRED.CredencialError as erro:
        # A credencial se lê antes de abrir conexão (`sirc_cliente._bater`).
        desfecho, resumo = NAO_ENVIADO, f"sem credencial do SIRC: {erro}"[:300]
    except Exception as erro:                 # noqa: BLE001 — na dúvida, INCERTO
        desfecho, resumo = INCERTO, f"{type(erro).__name__}: {erro}"[:300]
    else:
        desfecho, resumo = ler_desfecho(resultado, matricula=matricula,
                                        referencia=p["referencia"])
    with db.transaction() as con:
        _gravar_desfecho(con, envio_id, desfecho, resumo, matricula)
    return {"desfecho": desfecho, "resumo": resumo, "envio_id": envio_id,
            "referencia": p["referencia"], "xml_md5": p["xml_md5"],
            "correcao_da_carga": _correcao_que_vale(p)}


def resolver_incerto(con, envio_id: int, *, consta: bool, nota: Any,
                     registrado_por: str, digitado: Any,
                     agora: datetime | None = None, recusado: bool = False) -> str:
    """O ADMIN conferiu no SIRC-Web a tentativa sem desfecho. GRAVA.

    Consta: a linha vira ENVIADO e a pendência fecha. Não consta: fica
    REJEITADO como NÃO CONSTA, e a tela volta a deixar mandar. Recusado
    (`recusado`, o «Relatório de Movimentos com Erro» achou o código de
    identificação = MD5 do XML): fica RECUSADO, com o motivo copiado em `nota`,
    e o reenvio só com OUTRO XML — como o RECUSADO lido da resposta."""
    if recusado and consta:
        raise AlteracaoAcervoError("Ou consta, ou foi recusada — não as duas.")
    nota = " ".join(_texto(nota).split())
    if len(nota) < MINIMO_DA_NOTA:
        raise AlteracaoAcervoError("Escreva o que o SIRC-Web mostrou (ao menos uma frase).")
    if not _texto(registrado_por):
        raise AlteracaoAcervoError("Diga quem confere.")
    bd = banco(con)
    e = bd.um("SELECT * FROM ge_envios WHERE id = %s AND origem = %s",
              (int(envio_id), ORIGEM_DA_TELA))
    if e is None or estado(e) != INCERTO:
        raise AlteracaoAcervoError("Essa tentativa não está sem desfecho.")
    aid = int(_texto(e["referencia"]).split(":")[1])
    a = _assento(con, aid) or {}
    if not confirmacao_confere({"assento": a}, True, digitado):
        raise AlteracaoAcervoError("Digite a matrícula (ou o id) do assento.")
    dia = (agora or datetime.now()).strftime("%d/%m/%Y")
    if recusado:
        bd.escrever(
            "UPDATE ge_envios SET situacao = %s, protocolo = %s, mensagem = %s "
            "WHERE id = %s AND origem = %s",
            (REJEITADO,
             f"{RECUSADO}: o SIRC recusou a alteração (Relatório de Movimentos com "
             f"Erro, conferido {dia} por {registrado_por}): {nota}"[:500],
             f"{_texto(e.get('mensagem'))}. Relatório: {nota}"[:1000],
             int(envio_id), ORIGEM_DA_TELA))
        return RECUSADO
    if consta:
        situacao = GENV.ENVIADO
        protocolo = (f"SIRC-Web conferido {dia} por {registrado_por}: a alteração "
                     "consta")
    else:
        situacao = REJEITADO
        protocolo = f"{NAO_CONSTA}: SIRC-Web conferido {dia} por {registrado_por}"
    bd.escrever(
        "UPDATE ge_envios SET situacao = %s, protocolo = %s, mensagem = %s "
        "WHERE id = %s AND origem = %s",
        (situacao, protocolo,
         f"{_texto(e.get('mensagem'))}. Conferência: {nota}"[:1000],
         int(envio_id), ORIGEM_DA_TELA))
    return ACEITO if consta else NAO_CONSTA


# ------------------------------------------------ a data do motivo


def averbacoes_e_motivo(con, assento_id: int) -> list[dict]:
    """As averbações do assento, cada uma com a natureza do motivo, a data que
    vai ao SIRC e o que falta. Só lê."""
    saida = []
    for ato in atos_do_assento(con, assento_id):
        if _texto(ato.get("tipo")).upper() != "AVERBACAO":
            continue
        saida.append({**ato, "natureza_do_motivo": SIRC.natureza_do_motivo(ato),
                      "vai": SIRC.data_do_motivo(ato)[:10],
                      "falta": SIRC.falta_da_data_do_motivo(ato)})
    return saida


def gravar_data_do_motivo(con, assento_id: int, ato_id: int, data: Any, *,
                          hoje: date | None = None) -> dict:
    """Grava a data da sentença na averbação judicial. GRAVA; devolve `{de, para}`.

    Só na judicial (a administrativa vai com a data do ato); a data é um dia
    que existe, não depois da averbação (manual, 4.8) nem depois de hoje."""
    bd = banco(con)
    if not bd.tem_coluna("rc_atos", "data_motivo"):
        raise AlteracaoAcervoError("O banco ainda não tem a coluna da data do motivo; "
                                   "reinicie o sistema para a atualização rodar.")
    ato = next((x for x in atos_do_assento(con, assento_id)
                if int(x["id"]) == int(ato_id)), None)
    if ato is None or _texto(ato.get("tipo")).upper() != "AVERBACAO":
        raise AlteracaoAcervoError("Essa averbação não é deste assento.")
    if SIRC.natureza_do_motivo(ato) != SIRC.JUDICIAL:
        raise AlteracaoAcervoError("Esta averbação é administrativa: vai ao SIRC com "
                                   "a data do próprio ato, e não há data a informar.")
    bruto = _texto(data)
    try:
        dia = date.fromisoformat(bruto[:10]) if len(bruto) == 10 else None
    except ValueError:
        dia = None
    if dia is None:
        raise AlteracaoAcervoError("Informe a data da sentença (dia, mês e ano).")
    do_ato = _texto(ato.get("data_ato"))[:10]
    if dia.isoformat() > do_ato:
        raise AlteracaoAcervoError(
            f"A data da sentença ({dia:%d/%m/%Y}) não pode ser depois da averbação "
            f"({do_ato}).")
    if dia > (hoje or date.today()):
        raise AlteracaoAcervoError("A data da sentença não pode ser depois de hoje.")
    antes = _texto(ato.get("data_motivo")) or None
    bd.escrever("UPDATE rc_atos SET data_motivo = %s WHERE id = %s AND assento_id = %s",
                (dia.isoformat(), int(ato_id), int(assento_id)))
    return {"de": antes, "para": dia.isoformat()}


def pendentes(con) -> list[dict]:
    """Os assentos do acervo com ato lavrado aqui ainda por mandar, para a lista
    da tela. Só lê.

    A MESMA seleção de `gestor_conferencia.regra_sirc_alteracao_do_acervo`
    (#738), reescrita aqui porque a produção não tem o #738 (ver o cabeçalho):
    assento do acervo e ATIVO, ato de averbação, anotação ou retificação de origem
    que não é do acervo, do corte em diante, e mais novo que a última alteração
    registrada. Sem o prazo do achado — esse é do gestor; aqui vai a data do ato
    pendente mais antigo. `test_a_regua_e_a_do_gestor` confere, na main, que as
    duas listas são a mesma."""
    origens = tuple(GC.ORIGENS_DO_ACERVO)
    marcas = ",".join(["%s"] * len(origens))
    tipos = ",".join(["%s"] * len(_TIPOS_DOS_ATOS))
    linhas = banco(con).ler(
        f"""SELECT a.assento_id, a.data_ato, a.tipo, s.especie, s.numero, s.nome
              FROM rc_atos a JOIN rc_assentos s ON s.id = a.assento_id
             WHERE a.tipo IN ({tipos})
               AND COALESCE(s.situacao,'ATIVO') = 'ATIVO'
               AND COALESCE(s.origem,'') IN ({marcas})
               AND COALESCE(a.origem,'') NOT IN ({marcas})
               AND a.data_ato >= %s
          ORDER BY a.assento_id, a.data_ato, a.id""",
        (*_TIPOS_DOS_ATOS, *origens, *origens, GC.IMPLANTACAO))
    grupos: dict[int, dict] = {}
    for r in linhas:
        g = grupos.setdefault(int(r["assento_id"]), {**r, "datas": [], "tipos": []})
        d = GC._dia(r["data_ato"])
        if d:
            g["datas"].append(d)
            g["tipos"].append(_texto(r["tipo"]).lower())
    enviados = (GC._referencias_enviadas(con, CENTRAL)
                if banco(con).tem_tabela("ge_envios") else set())
    saida = []
    for aid, g in grupos.items():
        if not g["datas"]:
            continue
        ja = _ultimo_envio_da_alteracao(enviados, aid)
        datas = [d for d in g["datas"] if ja is None or d > ja]
        if not datas:
            continue
        saida.append({
            "assento_id": aid, "datas": datas, "ultima": max(g["datas"]),
            "desde": min(datas),
            "titulo": (f"{_texto(g['especie']).lower()} nº {_texto(g['numero'])} "
                       f"({_texto(g['nome'])})"),
            "detalhe": (f"{len(datas)} ato(s) lavrado(s) aqui desde "
                        f"{min(datas):%d/%m/%Y} "
                        f"({', '.join(sorted(set(g['tipos'])))})")})
    return saida
