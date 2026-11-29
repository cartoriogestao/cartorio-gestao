"""A NFS-e DOS EMOLUMENTOS — uma nota por recibo, pelo emissor nacional.

POR QUE EXISTE (LG01, 19/10/2026)
    O oficial precisa começar a emitir NFS-e, uma por cliente (o tomador), dos
    emolumentos recebidos. A prefeitura usa o EMISSOR NACIONAL (Sefin Nacional
    / ADN — confirmado por ele em 19/10). O ponto de partida é o RECIBO: é ele
    a prova do pagamento (Código de Normas do MA, art. 87, IX — «dar recibo dos
    emolumentos percebidos»), tem número por exercício e teor congelado, e já
    diz quem pagou. A nota nasce do recibo, e o número e a chave dela voltam
    para ele (`cx_recibos.nfse_numero` e `nfse_chave`).

A BASE DO ISS É O EMOLUMENTO, E SÓ ELE — A ESCOLHA, E POR QUÊ
    O recibo junta duas coisas que não são da mesma natureza: o EMOLUMENTO,
    que é o preço do serviço do delegatário, e os FUNDOS (FERC, FADEP, FEMP,
    FERRFIS), que a lei manda cobrar junto e que a serventia só repassa. O
    sistema já separa os dois em cada lançamento (`cx_lancamentos.emolumentos`
    e as colunas de cada fundo), e o ISS nunca entra na conta do cliente
    (`custas.py`, conferido em 400 valores reais de 2026). O Código de Normas
    do MA também os escritura separados: o Livro Diário Auxiliar leva «valor
    discriminado dos emolumentos», «do FERJ» e «do ISSQN» em colunas próprias
    (art. 190, I, j a l).

    **NO MARANHÃO, A BASE É O EMOLUMENTO MENOS O FERJ** (o oficial, em
    25/10/2026: «no Maranhão a base de cálculo do tributo deve ser
    Emolumentos − FERJ»). O FERJ NÃO é o FERC — correção do mesmo dia, do
    oficial: «ferj e ferc são diferentes; ferj é uns 12%, ferc é 3%, mas não
    abate dos emolumentos». O FERJ é a taxa de fiscalização de 12% «sobre os
    valores efetivamente devidos de emolumentos» (LC estadual 48/2000, art.
    3º, V), que a serventia recolhe toda semana ao Tribunal: sai de DENTRO do
    emolumento, e não é coluna do caixa. O FERC (3%) é cobrado por cima e
    não se desconta. O percentual é configuração (`nfse_percentual_ferj`,
    12,00 por padrão — e vazio também vale 12,00, desde 27/10/2026), porque
    lei muda e outra unidade da federação não o tem. A leitura é a de
    `custas.percentual_ferj`, a mesma do Livro Diário.

    Por isso o valor do serviço na DPS é a SOMA DOS EMOLUMENTOS MENOS O FERJ
    dos lançamentos do recibo, e os fundos ficam fora — ditos na descrição, para
    quem ler a nota saber que o cliente pagou mais do que o serviço. Repasse
    a terceiro não é receita do prestador, e tributá-lo seria pagar ISS sobre
    dinheiro do Tribunal, do MP e da Defensoria. **Se a lei do município
    disser outra coisa, a regra muda aqui, em `base_do_recibo`, e em mais
    lugar nenhum** — conferir com a prefeitura antes de ligar a produção.

    Lançamento que não separa emolumento de fundo (lançamento manual sem as
    parcelas) NÃO vira base por palpite: vira pendência, com o número do
    lançamento. Recibo cujo emolumento é zero (ato gratuito) não tem nota.

QUEM É O TOMADOR
    Quem está no recibo: `pagador` e `pagador_documento`. O recibo não guarda
    endereço em partes (CEP, município, logradouro), e o leiaute pede em
    partes; o balcão completa na tela da pendência e o cadastro fica em
    `nfse_tomadores`, pelo CPF/CNPJ, para o próximo recibo da mesma pessoa.
    O teor do recibo NÃO se corrige: quando falta o documento ou o nome
    nele, o que o balcão digita mora em `nfse_tomador_do_recibo`. É dado
    pessoal tratado por obrigação legal (LGPD, art. 7º, II) e não sai em
    rastro nenhum: a auditoria leva o CPF mascarado.

O CAMINHO DA NOTA, E POR QUE SÃO DUAS TRANSAÇÕES
    1. `preparar` (na transação da rota): confere as pendências, numera a DPS
       sob trava, monta, assina e grava a nota como ENVIANDO.
    2. `enviar` (fora de qualquer transação): fala com o emissor, e grava o
       resultado numa transação curta. **A rede nunca roda com a trava do
       banco presa** — um emissor lento não pode parar o caixa inteiro.

    O REENVIO É IDEMPOTENTE: a DPS tem `Id` fixo (município + prestador +
    série + número). Uma nota que ficou ENVIANDO porque a rede caiu é
    reenviada com o MESMO XML; antes de reenviar, a casa pergunta à Sefin se
    aquela DPS já virou nota, e só manda de novo se não virou. Dois cliques
    juntos mandam a mesma DPS e recebem a mesma chave.

DESLIGADA POR PADRÃO
    `nfse_ligada` nasce «0» e o ambiente nasce «homologacao». Quem liga é o
    ADMIN, no Gestor. O certificado A1 (`.pfx`) e a senha dele moram FORA do
    banco e fora do código, na mesma pasta do `selador.cred` e dos `.cred`
    das Centrais (`centrais_cred.pasta_de_dados`) — o backup do banco sai da
    serventia, e o certificado não pode ir junto.

BASE NORMATIVA
    LC 116/2003, item 21.01 da lista (serviços de registros públicos,
    cartorários e notariais) e art. 8º, II (alíquota máxima de 5%); Código de
    Normas do MA (Prov. COGEX 28/2026), arts. 87, IX, e 190, I, j a l; o
    leiaute da DPS e a API da Sefin Nacional estão na documentação técnica do
    emissor nacional (gov.br/nfse) — conferir no texto oficial a versão
    vigente antes de ligar a produção.
"""
from __future__ import annotations

import dataclasses
import html
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

import cpf_cnpj
import ibge_schema as IB
import custas as CU
import nfse_dps as DPS
import nfse_provedor as PROV
from bd_nativo import banco
from caixa_schema import centavos, reais
from serventia import mascarar_documento

ENVIANDO, EMITIDA, REJEITADA, CANCELADA = "ENVIANDO", "EMITIDA", "REJEITADA", "CANCELADA"
SITUACOES = {
    ENVIANDO: "Enviada, aguardando a resposta do emissor",
    EMITIDA: "Emitida",
    REJEITADA: "Recusada pelo emissor — corrija e reenvie",
    CANCELADA: "Cancelada",
}

ARQUIVO_DO_CERTIFICADO = "nfse_a1.pfx"
ARQUIVO_DA_SENHA = "nfse.cred"

FUNDOS_FORA_DA_BASE = ("ferc", "fadep", "femp", "ferrfis")

# A CONFIGURAÇÃO, COM O PADRÃO DE QUEM NUNCA MEXEU. Mora em `settings`; o que
# não está gravado vale isto. **Ligada nasce «0» e o ambiente nasce
# homologação**: começar pela produção por omissão é emitir nota de verdade
# no primeiro teste.
PADRAO: dict[str, str] = {
    "nfse_ligada": "0",
    "nfse_provedor": PROV.NACIONAL,
    "nfse_ambiente": "homologacao",
    "nfse_municipio": "",                 # código IBGE do município (7 dígitos)
    "nfse_prestador_documento": "",       # CNPJ da serventia ou CPF do delegatário
    "nfse_inscricao_municipal": "",
    "nfse_codigo_tributacao": "210101",   # cTribNac: item 21.01 da LC 116
    "nfse_codigo_municipal": "",
    "nfse_aliquota": "",                  # «5,00»; vazio = a do cadastro do município
    "nfse_optante_simples": "1",          # opSimpNac: 1 = não optante
    "nfse_regime_especial": "4",          # regEspTrib: 4 = notário ou registrador
    "nfse_serie": "1",
    "nfse_exige_endereco": "1",
    "nfse_inicio": "",                    # só recibos emitidos a partir desta data
    # cNBS: «1.1304.00.00 — Serviços notariais e de registro», Anexo B v1.01
    # (lista NBS 2.0) do gov.br/nfse, medido em 24/10/2026.
    "nfse_codigo_nbs": "113040000",
    # O FERJ (Maranhão): 12% «sobre os valores efetivamente devidos de
    # emolumentos» (LC estadual 48/2000, art. 3º, V). Sai da base da nota.
    "nfse_percentual_ferj": "12,00",
    # O CONVÊNIO DO MUNICÍPIO NO SISTEMA NACIONAL: «1» ativo, «0» não, vazio
    # não conferido. Quem marca é o ADMIN, depois de ler os parâmetros que o
    # emissor devolve (`conferir_no_emissor`). Ele decide a alíquota: com
    # convênio ativo e serventia fora do Simples, a regra E0617 do Anexo I
    # recusa a DPS que informa a alíquota (ela vem do cadastro do município).
    "nfse_convenio_ativo": "",
    # O GRUPO DO IBS/CBS (LC 214/2025). Vazios, a nota sai sem o grupo — o
    # que a NT 004 v2.0 (10/12/2025) manteve aceito. CST e classificação são
    # decisão de quem responde pelo tributo, e por isso não têm padrão; o
    # indicador da operação nasce em 100301 (Anexo C: «demais serviços, em
    # operações onerosas — local do domicílio principal do adquirente»), que
    # também se confere com o contador.
    "nfse_ibscbs_cst": "",
    "nfse_ibscbs_classificacao": "",
    "nfse_ibscbs_indicador_operacao": "100301",
}

ROTULOS: dict[str, str] = {
    "nfse_ligada": "Emissão ligada",
    "nfse_provedor": "Provedor",
    "nfse_ambiente": "Ambiente",
    "nfse_municipio": "Município (código IBGE)",
    "nfse_prestador_documento": "CNPJ/CPF do prestador",
    "nfse_inscricao_municipal": "Inscrição municipal",
    "nfse_codigo_tributacao": "Código de tributação nacional",
    "nfse_codigo_municipal": "Código de tributação municipal",
    "nfse_aliquota": "Alíquota do ISS (%)",
    "nfse_optante_simples": "Simples Nacional",
    "nfse_regime_especial": "Regime especial de tributação",
    "nfse_serie": "Série da DPS",
    "nfse_exige_endereco": "Exigir endereço do tomador",
    "nfse_inicio": "Emitir para recibos a partir de",
    "nfse_codigo_nbs": "Código NBS",
    "nfse_percentual_ferj": "Percentual do FERJ descontado da base (%)",
    "nfse_convenio_ativo": "Convênio do município no emissor nacional",
    "nfse_ibscbs_cst": "CST do IBS/CBS",
    "nfse_ibscbs_classificacao": "Classificação tributária do IBS/CBS (cClassTrib)",
    "nfse_ibscbs_indicador_operacao": "Indicador da operação (cIndOp)",
}

CONVENIO = {"": "Não conferido", "1": "Ativo", "0": "Não ativo"}

REGIMES_ESPECIAIS = {
    "0": "Nenhum", "1": "Ato cooperado", "2": "Estimativa",
    "3": "Microempresa municipal", "4": "Notário ou registrador",
    "5": "Profissional autônomo", "6": "Sociedade de profissionais",
}
OPCOES_SIMPLES = {"1": "Não optante", "2": "MEI", "3": "ME/EPP"}
AMBIENTES = {"homologacao": "Homologação (produção restrita, sem valor fiscal)",
             "producao": "Produção"}

CAMPOS_DO_TOMADOR = ("documento", "nome", "cep", "municipio", "logradouro",
                     "numero", "complemento", "bairro", "email")

# TABELAS NOVAS, UM COMANDO POR LINHA, E CADA UM SÓ SE O OBJETO FALTA — o
# `to_regclass` acha tabela e índice. As duas colunas do recibo entram pelo
# `tem_coluna`, logo abaixo.
SCHEMA: tuple[tuple[str, str], ...] = (
    ("nfse_notas", """
        CREATE TABLE IF NOT EXISTS nfse_notas (
            id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            recibo_id bigint NOT NULL REFERENCES cx_recibos(id),
            provedor TEXT NOT NULL,
            ambiente TEXT NOT NULL CHECK (ambiente IN ('homologacao', 'producao')),
            situacao TEXT NOT NULL
                CHECK (situacao IN ('ENVIANDO', 'EMITIDA', 'REJEITADA', 'CANCELADA')),
            serie TEXT NOT NULL,
            numero_dps bigint NOT NULL,
            id_dps TEXT NOT NULL,
            tomador_documento TEXT NOT NULL,
            tomador_nome TEXT NOT NULL,
            valor_servico bigint NOT NULL,
            aliquota TEXT NOT NULL DEFAULT '',
            valor_iss bigint,
            xml_dps TEXT NOT NULL,
            chave TEXT,
            numero_nfse TEXT,
            xml_nfse TEXT,
            danfse bytea,
            mensagem TEXT NOT NULL DEFAULT '',
            tentativas integer NOT NULL DEFAULT 0,
            criado_em TEXT NOT NULL,
            criado_por TEXT NOT NULL DEFAULT '',
            enviado_em TEXT,
            emitida_em TEXT,
            cancelada_em TEXT,
            cancelada_por TEXT,
            motivo_cancelamento TEXT,
            UNIQUE (ambiente, id_dps),
            UNIQUE (ambiente, serie, numero_dps)
        )"""),
    # UMA NOTA VIVA POR RECIBO EM CADA AMBIENTE, e a trava mora no banco. A
    # cancelada sai da regra, porque cancelar por erro e emitir de novo é o
    # caminho legítimo. O ambiente entra na chave porque a nota da homologação
    # não tem valor fiscal: o teste do oficial não pode impedir a nota de
    # verdade do mesmo recibo quando a casa passar à produção.
    ("ux_nfse_notas_recibo", """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_nfse_notas_recibo
            ON nfse_notas (recibo_id, ambiente) WHERE situacao <> 'CANCELADA'"""),
    ("ux_nfse_notas_chave", """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_nfse_notas_chave
            ON nfse_notas (ambiente, chave) WHERE chave IS NOT NULL"""),
    ("ix_nfse_notas_situacao",
     "CREATE INDEX IF NOT EXISTS ix_nfse_notas_situacao ON nfse_notas (situacao, id)"),
    ("nfse_eventos", """
        CREATE TABLE IF NOT EXISTS nfse_eventos (
            id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            nota_id bigint NOT NULL REFERENCES nfse_notas(id),
            quando TEXT NOT NULL,
            operacao TEXT NOT NULL,
            resultado TEXT NOT NULL,
            mensagem TEXT NOT NULL DEFAULT '',
            usuario TEXT NOT NULL DEFAULT ''
        )"""),
    ("ix_nfse_eventos_nota",
     "CREATE INDEX IF NOT EXISTS ix_nfse_eventos_nota ON nfse_eventos (nota_id, id)"),
    ("nfse_tomadores", """
        CREATE TABLE IF NOT EXISTS nfse_tomadores (
            documento TEXT PRIMARY KEY,
            nome TEXT NOT NULL DEFAULT '',
            cep TEXT NOT NULL DEFAULT '',
            municipio TEXT NOT NULL DEFAULT '',
            logradouro TEXT NOT NULL DEFAULT '',
            numero TEXT NOT NULL DEFAULT '',
            complemento TEXT NOT NULL DEFAULT '',
            bairro TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '',
            atualizado_por TEXT NOT NULL DEFAULT '',
            atualizado_em TEXT NOT NULL DEFAULT ''
        )"""),
    ("nfse_tomador_do_recibo", """
        CREATE TABLE IF NOT EXISTS nfse_tomador_do_recibo (
            recibo_id bigint PRIMARY KEY REFERENCES cx_recibos(id),
            documento TEXT NOT NULL,
            nome TEXT NOT NULL DEFAULT '',
            atualizado_por TEXT NOT NULL DEFAULT '',
            atualizado_em TEXT NOT NULL DEFAULT ''
        )"""),
)

# `nfse_sem_condicao` (P1, 23/11/2026): o que faltava para gerar a nota quando o
# balcão emitiu o recibo, em texto. Vazio = o recibo nasceu com condição. É uma
# marca À PARTE: o teor do recibo (`corpo`, `discriminacao`, `hash_recibo`) não
# muda, e a segunda via sai idêntica à primeira.
COLUNAS_DO_RECIBO = (("nfse_numero", "TEXT"), ("nfse_chave", "TEXT"),
                     ("nfse_sem_condicao", "TEXT"))


class NfseError(ValueError):
    """Impedimento da emissão, com a frase pronta para o balcão."""


class Pendente(NfseError):
    """O recibo ainda não pode virar nota. `pendencias` diz o que falta."""

    def __init__(self, pendencias: list[str]):
        super().__init__("; ".join(pendencias))
        self.pendencias = list(pendencias)


def init_nfse_schema(con) -> None:
    """Cria as tabelas `nfse_*` e as colunas do recibo que faltarem. Idempotente.

    Depois do caixa: as notas apontam para `cx_recibos`.
    """
    bd = banco(con)
    for nome, comando in SCHEMA:
        if not bd.tem_tabela(nome):
            bd.escrever(comando)
    for coluna, tipo in COLUNAS_DO_RECIBO:
        if not bd.tem_coluna("cx_recibos", coluna):
            bd.escrever(f"ALTER TABLE cx_recibos ADD COLUMN {coluna} {tipo}")
    # `escolha` (interessado | pagador): quem o escrevente escolheu como tomador da nota. A
    # linha com escolha manda inteira (documento e nome, mesmo em branco): é uma pessoa só.
    if not bd.tem_coluna("nfse_tomador_do_recibo", "escolha"):
        bd.escrever("ALTER TABLE nfse_tomador_do_recibo ADD COLUMN escolha TEXT")
    # `confirmada`: «é a mesma pessoa, escrita de outro jeito», dita pelo escrevente. Guarda o par
    # (documento, nome normalizado) confirmado e só vale para ESTE recibo, ESTE documento e ESTE nome.
    if not bd.tem_coluna("nfse_tomador_do_recibo", "confirmada"):
        bd.escrever("ALTER TABLE nfse_tomador_do_recibo ADD COLUMN confirmada TEXT")
    # `homonimo`: «são pessoas diferentes com o mesmo nome», dita pelo escrevente: as chaves
    # (documento|outro documento|nome) confirmadas, separadas por «;». Vale só para este recibo.
    if not bd.tem_coluna("nfse_tomador_do_recibo", "homonimo"):
        bd.escrever("ALTER TABLE nfse_tomador_do_recibo ADD COLUMN homonimo TEXT")


def _agora() -> datetime:
    """A hora da emissão, com o fuso, calculada no Python (regra da casa)."""
    return datetime.now().astimezone().replace(microsecond=0)


def _carimbo(quando: datetime) -> str:
    return quando.replace(tzinfo=None).isoformat(timespec="seconds")


def _curto(valor: Any, limite: int = 300) -> str:
    return " ".join(str(valor or "").split())[:limite]


# ------------------------------------------------------------ a configuração

def configuracao(con) -> dict[str, str]:
    """O que está gravado, sobre o padrão. Só LÊ."""
    gravado = {r["key"]: r["value"] for r in banco(con).ler(
        "SELECT key, value FROM settings WHERE key = ANY(%s) ORDER BY key",
        (list(PADRAO),))}
    return {k: (gravado.get(k) if gravado.get(k) is not None else v)
            for k, v in PADRAO.items()}


def ligada(cfg: Mapping[str, str]) -> bool:
    return str(cfg.get("nfse_ligada") or "0") == "1"


def conferir_configuracao(valores: Mapping[str, Any]) -> dict[str, str]:
    """Normaliza o formulário do Gestor e recusa o que não cabe. Só calcula."""
    novo = {k: _curto(valores.get(k, PADRAO[k]), 60) for k in PADRAO}
    novo["nfse_ligada"] = "1" if str(valores.get("nfse_ligada") or "") in ("1", "on") else "0"
    novo["nfse_exige_endereco"] = (
        "1" if str(valores.get("nfse_exige_endereco") or "") in ("1", "on") else "0")
    if novo["nfse_ambiente"] not in AMBIENTES:
        raise NfseError("Ambiente desconhecido.")
    if novo["nfse_provedor"] not in PROV.PROVEDORES:
        raise NfseError("Provedor desconhecido.")
    if novo["nfse_regime_especial"] not in REGIMES_ESPECIAIS:
        raise NfseError("Regime especial desconhecido.")
    if novo["nfse_optante_simples"] not in OPCOES_SIMPLES:
        raise NfseError("Opção do Simples Nacional desconhecida.")
    for chave in ("nfse_municipio", "nfse_prestador_documento", "nfse_inscricao_municipal",
                  "nfse_codigo_tributacao", "nfse_codigo_municipal", "nfse_serie",
                  "nfse_codigo_nbs", "nfse_ibscbs_cst", "nfse_ibscbs_classificacao",
                  "nfse_ibscbs_indicador_operacao"):
        novo[chave] = DPS.digitos(novo[chave])
    if novo["nfse_convenio_ativo"] not in CONVENIO:
        raise NfseError("Situação do convênio desconhecida.")
    percentual_ferj(novo)
    if novo["nfse_codigo_nbs"] and len(novo["nfse_codigo_nbs"]) != 9:
        raise NfseError("O código NBS tem 9 dígitos (1.1304.00.00 = 113040000).")
    if novo["nfse_ibscbs_cst"] or novo["nfse_ibscbs_classificacao"]:
        try:
            DPS.conferir_ibscbs(_ibscbs(novo, exigir=True))
        except DPS.DpsError as erro:
            raise NfseError(str(erro)) from erro
    if novo["nfse_municipio"] and len(novo["nfse_municipio"]) != 7:
        raise NfseError("O código IBGE do município tem 7 dígitos.")
    doc = novo["nfse_prestador_documento"]
    if doc and cpf_cnpj.documento_valido(doc) is not True:
        raise NfseError("O CNPJ/CPF do prestador não confere.")
    if novo["nfse_codigo_tributacao"] and len(novo["nfse_codigo_tributacao"]) != 6:
        raise NfseError("O código de tributação nacional tem 6 dígitos (210101 = item 21.01).")
    if novo["nfse_aliquota"]:
        try:
            DPS.aliquota_decimal(novo["nfse_aliquota"])
        except DPS.DpsError as erro:
            raise NfseError(str(erro)) from erro
    if novo["nfse_inicio"]:
        try:
            datetime.strptime(novo["nfse_inicio"], "%Y-%m-%d")
        except ValueError as erro:
            raise NfseError("A data de início é dia/mês/ano (AAAA-MM-DD).") from erro
    return novo


def gravar_configuracao(con, valores: Mapping[str, Any]) -> dict[str, tuple[str, str]]:
    """Grava a configuração do Gestor. ESCREVE. Devolve o que mudou (de, para).

    O que mudou vai ao rastro inteiro — não há segredo aqui: o certificado e
    a senha dele não passam por `settings`.
    """
    novo = conferir_configuracao(valores)
    bd = banco(con)
    antes = configuracao(bd)
    for chave, valor in novo.items():
        bd.escrever(
            "INSERT INTO settings (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (chave, valor))
    return {k: (antes[k], v) for k, v in novo.items() if antes[k] != v}


# --------------------------------------------------------- o certificado A1

def pasta_da_credencial(pasta: Any = None) -> Path:
    """Onde o backup não alcança — a mesma do `selador.cred` e das Centrais."""
    if pasta:
        return Path(pasta)
    import centrais_cred
    return centrais_cred.pasta_de_dados()


def gravar_certificado(conteudo: bytes, senha: str, pasta: Any = None) -> dict:
    """Confere e guarda o `.pfx` e a senha. ESCREVE EM DISCO, não no banco."""
    if not conteudo:
        raise NfseError("Escolha o arquivo .pfx do certificado A1.")
    try:
        cert = DPS.abrir_pfx(conteudo, senha)
    except DPS.DpsError as erro:
        raise NfseError(str(erro)) from erro
    destino = pasta_da_credencial(pasta)
    destino.mkdir(parents=True, exist_ok=True)
    for nome, dados in ((ARQUIVO_DO_CERTIFICADO, conteudo),
                        (ARQUIVO_DA_SENHA, json.dumps({"senha": senha}).encode("utf-8"))):
        alvo = destino / nome
        provisorio = alvo.with_suffix(alvo.suffix + ".novo")
        provisorio.write_bytes(dados)
        try:
            os.chmod(provisorio, 0o600)
        except OSError:      # o Windows ignora o modo; a pasta já é só do serviço
            pass
        os.replace(provisorio, alvo)
        # o `.pfx` e a senha dele só do serviço, na hora (22/10/2026, M6)
        import centrais_cred as _CRED
        _CRED._so_do_servico(alvo)
    return _resumo_do_certificado(cert)


def apagar_certificado(pasta: Any = None) -> None:
    for nome in (ARQUIVO_DO_CERTIFICADO, ARQUIVO_DA_SENHA):
        (pasta_da_credencial(pasta) / nome).unlink(missing_ok=True)


def tem_certificado(pasta: Any = None) -> bool:
    p = pasta_da_credencial(pasta)
    return (p / ARQUIVO_DO_CERTIFICADO).is_file() and (p / ARQUIVO_DA_SENHA).is_file()


def ler_certificado(pasta: Any = None) -> DPS.CertificadoA1:
    """Abre o A1 guardado. Quem chama está prestes a ASSINAR — e só ele."""
    p = pasta_da_credencial(pasta)
    if not tem_certificado(p):
        raise NfseError("O certificado A1 da serventia não foi gravado. "
                        "Grave-o no Gestor → NFS-e.")
    try:
        senha = json.loads((p / ARQUIVO_DA_SENHA).read_text(encoding="utf-8-sig"))["senha"]
    except (OSError, ValueError, KeyError) as erro:
        raise NfseError("O arquivo da senha do certificado está ilegível. "
                        "Grave o certificado de novo no Gestor.") from erro
    try:
        return DPS.abrir_pfx((p / ARQUIVO_DO_CERTIFICADO).read_bytes(), senha)
    except DPS.DpsError as erro:
        raise NfseError(str(erro)) from erro


def _resumo_do_certificado(cert: DPS.CertificadoA1) -> dict:
    agora = datetime.now().astimezone()
    return {"titular": cert.titular,
            "valido_ate": cert.valido_ate.astimezone().date().isoformat(),
            "vencido": cert.valido_ate < agora}


def resumo_do_certificado(pasta: Any = None) -> dict | None:
    """Titular e validade do A1 guardado, para a tela. **Sem a senha.**"""
    if not tem_certificado(pasta):
        return None
    try:
        return _resumo_do_certificado(ler_certificado(pasta))
    except NfseError as erro:
        return {"titular": "", "valido_ate": "", "vencido": True, "erro": str(erro)}


def _ibscbs(cfg: Mapping[str, str], *, exigir: bool = False) -> DPS.IbsCbs | None:
    """O grupo do IBS/CBS da configuração, ou None quando a casa não o preencheu."""
    cst = DPS.digitos(cfg.get("nfse_ibscbs_cst"))
    classe = DPS.digitos(cfg.get("nfse_ibscbs_classificacao"))
    if not (cst or classe) and not exigir:
        return None
    return DPS.IbsCbs(cst=cst, classificacao=classe,
                      indicador_operacao=DPS.digitos(cfg.get("nfse_ibscbs_indicador_operacao")))


def aliquota_para_a_dps(cfg: Mapping[str, str]) -> str:
    """A alíquota que VAI na DPS — que nem sempre é a configurada.

    Regra E0617 do Anexo I v1.01: prestador fora do Simples (opSimpNac = 1)
    com o convênio do município ATIVO não pode informar `pAliq` — a Sefin a
    tira do cadastro do município. A configurada continua servindo à
    estimativa do ISS na fila; na nota, a que vale é a da Sefin.
    """
    if (str(cfg.get("nfse_optante_simples") or "1") == "1"
            and str(cfg.get("nfse_convenio_ativo") or "") == "1"):
        return ""
    return cfg.get("nfse_aliquota") or ""


def avisos_da_configuracao(cfg: Mapping[str, str]) -> list[str]:
    """O que não impede a nota, mas o ADMIN precisa saber. Só calcula."""
    avisos = []
    if not str(cfg.get("nfse_convenio_ativo") or ""):
        avisos.append("O convênio do município no emissor nacional não foi conferido: "
                      "use «Consultar os parâmetros do município» e marque a situação. "
                      "Ele decide se a alíquota pode ir na nota (regra E0617).")
    if _ibscbs(cfg) is None:
        avisos.append("A nota sai sem o grupo do IBS/CBS da reforma tributária (aceito "
                      "pela NT 004 v2.0 enquanto as validações dele estão suspensas). "
                      "Preencha o CST e a classificação tributária com o contador.")
    return avisos


def pendencias_da_configuracao(cfg: Mapping[str, str], pasta: Any = None) -> list[str]:
    """O que falta na casa para qualquer nota sair. Só LÊ."""
    faltas = []
    if not ligada(cfg):
        faltas.append("A emissão de NFS-e está desligada (Gestor → NFS-e).")
    if len(cfg.get("nfse_municipio") or "") != 7:
        faltas.append("Falta o código IBGE do município.")
    if cpf_cnpj.documento_valido(cfg.get("nfse_prestador_documento")) is not True:
        faltas.append("Falta o CNPJ/CPF do prestador.")
    if len(DPS.digitos(cfg.get("nfse_codigo_tributacao"))) != 6:
        faltas.append("Falta o código de tributação nacional (210101 = item 21.01).")
    # O FERJ ILEGÍVEL GRAVADO FORA DA TELA (27/10/2026) é falta da casa, e não
    # HTTP 500: sem ele não há base, e nota nenhuma sai até corrigir.
    try:
        percentual_ferj(cfg)
    except NfseError as erro:
        faltas.append(str(erro))
    resumo = resumo_do_certificado(pasta)
    if resumo is None:
        faltas.append("Falta o certificado A1 da serventia.")
    elif resumo.get("erro"):
        faltas.append(resumo["erro"])
    elif resumo["vencido"]:
        faltas.append(f"O certificado A1 venceu em {resumo['valido_ate']}.")
    return faltas


# ------------------------------------------------------- o recibo e a base

def lancamento_sem_separacao(natureza: Any, forma: Any, valores: Mapping[str, Any]) -> bool:
    """O lançamento de ato pago que não separa o emolumento dos fundos? Só calcula.

    P3 (23/11/2026): 39 recibos de 2026 ficaram com base 0,00 porque o caixa
    aceitou o lançamento sem as parcelas, e a NFS-e só o recusou depois. É o
    mesmo teste de `base_do_recibo`: nenhuma das cinco parcelas preenchida.
    «Ato gratuito» não é o caso (não há emolumento), e a saída, o estorno e o
    depósito prévio (adiantamento, ainda não é emolumento) também não.
    """
    if natureza not in ("RECEBIMENTO", "COMPLEMENTO") or forma == "GRATUITO":
        return False
    return all(_vazio(valores.get(c)) for c in ("emolumentos",) + FUNDOS_FORA_DA_BASE)


def pendencias_do_iss(cfg: Mapping[str, str]) -> list[str]:
    """A configuração que deixa o ISS «—» na fila (P4, 23/11/2026). Só LÊ.

    NÃO TRAVA a emissão (a trava de `preparar` é a de sempre): com a alíquota
    vazia e o convênio em ordem, a Sefin pode devolver o ISS no XML. É o que o
    ADMIN precisa ver ANTES do lote, e não depois, na apuração zerada.
    """
    faltas = []
    if not str(cfg.get("nfse_convenio_ativo") or ""):
        faltas.append("O convênio do município no emissor nacional não foi conferido "
                      "(Gestor → NFS-e → «Consultar os parâmetros do município»).")
    da_sefin = (str(cfg.get("nfse_optante_simples") or "1") == "1"
                and str(cfg.get("nfse_convenio_ativo") or "") == "1")
    if not str(cfg.get("nfse_aliquota") or "").strip() and not da_sefin:
        faltas.append("A alíquota do ISS está vazia: o ISS da fila fica «—» e a apuração "
                      "só o terá do XML da Sefin. Informe a alíquota ou confira o convênio.")
    return faltas


def _vazio(valor: Any) -> bool:
    return valor is None or not str(valor).strip()


def percentual_ferj(cfg: Mapping[str, Any]) -> int:
    """O percentual do FERJ em centésimos de ponto (12,00% → 1200). Só calcula.

    UMA LEITURA SÓ DA CHAVE — correção de 27/10/2026 (decisão do oficial: «12%
    para os dois»). Até essa data esta função lia `nfse_percentual_ferj` por
    conta própria, e com a chave VAZIA dava 0% (`or "0"`), enquanto o Livro
    Diário (`custas.percentual_ferj`) dava 12%: a nota saía com a base cheia e
    o livro com o FERJ descontado, sobre o mesmo emolumento. Agora a leitura é
    a de `custas`: vazio vale 12,00, e o ilegível é recusa com a frase de onde
    corrigir — aqui como `NfseError`, que as telas da NFS-e já tratam.
    """
    try:
        return CU.percentual_ferj(cfg)
    except CU.CustasError as erro:
        raise NfseError(str(erro)) from erro


def ferj_do_emolumento(emolumento: int, pct_centesimos: int) -> int:
    """O FERJ que sai de dentro do emolumento, em centavos, arredondado ao
    centavo. É a conta de `custas` (27/10/2026), e não uma cópia dela."""
    return CU.ferj_do_emolumento(emolumento, pct_centesimos)


#: A natureza do caixa que nunca é base (`caixa_schema.NATUREZAS`).
NATUREZA_DE_TERCEIRO = "VALOR_DE_TERCEIRO"


def valor_de_terceiros_do_recibo(recibo: Mapping[str, Any]) -> int:
    """Quanto do recibo é valor de terceiro, pela discriminação congelada. Só calcula."""
    try:
        dados = json.loads(recibo.get("discriminacao") or "{}") or {}
    except ValueError:
        return 0
    return sum(centavos(t.get("valor")) for t in (dados.get("terceiros") or [])
               if isinstance(t, dict))


def base_do_recibo(recibo: Mapping[str, Any],
                   lancamentos: Iterable[Mapping[str, Any]],
                   pct_ferj: int = 0) -> tuple[int, list[str]]:
    """O valor do serviço (em centavos) e o que impede de calculá-lo. Só calcula.

    A SOMA DOS EMOLUMENTOS dos lançamentos do recibo, MENOS O FERJ — e não o
    total, que leva os fundos (ver o topo deste módulo). O FERJ não é coluna
    do caixa: é um percentual do emolumento que a serventia recolhe ao
    Tribunal (`pct_ferj`, em centésimos de ponto). Estornado, excluído e saída
    não contam. Lançamento sem parcela nenhuma separada é pendência: adivinhar
    a base é declarar ao fisco um número que ninguém conferiu.
    """
    vivos = [l for l in lancamentos
             if not l.get("estornado") and not l.get("excluido")
             and (l.get("sentido") or "ENTRADA") == "ENTRADA"]
    # O VALOR DE TERCEIRO NÃO É BASE (F010, 25/11/2026): é o que o outro
    # cartório cobra pela certidão que esta casa materializa, e sai inteiro
    # para lá. Tributá-lo seria pagar ISS sobre dinheiro alheio — a mesma razão
    # dos fundos. O recibo só de valor de terceiro tem base zero, e não nota.
    terceiros = [l for l in vivos if l.get("natureza") == NATUREZA_DE_TERCEIRO]
    vivos = [l for l in vivos if l.get("natureza") != NATUREZA_DE_TERCEIRO]
    if terceiros and not vivos:
        return 0, []
    pendencias = []
    if vivos:
        base = 0
        for l in vivos:
            if all(_vazio(l.get(c)) for c in ("emolumentos",) + FUNDOS_FORA_DA_BASE):
                # O lançamento marcado «Ato gratuito» sem parcelas é o gratuito
                # de verdade (P3, 23/11/2026): não há emolumento, e não é
                # lançamento a corrigir.
                if l.get("forma_pagamento") == "GRATUITO":
                    continue
                numero = f"{l['numero']}/{l['ano']}" if l.get("numero") else f"id {l['id']}"
                pendencias.append(
                    f"O lançamento {numero} não separa o emolumento dos fundos: "
                    f"corrija-o no caixa antes de emitir.")
                continue
            base += centavos(l.get("emolumentos"))
        return base - ferj_do_emolumento(base, pct_ferj), pendencias
    # Recibo sem lançamento ligado (o que veio de carga antiga): vale a
    # discriminação congelada nele, se ela disser o emolumento.
    try:
        fundos = (json.loads(recibo.get("discriminacao") or "{}") or {}).get("fundos") or {}
    except ValueError:
        fundos = {}
    if "emolumentos" in fundos:
        emolumento = centavos(fundos["emolumentos"])
        return emolumento - ferj_do_emolumento(emolumento, pct_ferj), []
    return 0, ["O recibo não diz quanto do valor é emolumento."]


def valor_do_iss(base: int, aliquota: Any) -> int | None:
    """O ISS da nota, em centavos, arredondado ao centavo. None sem alíquota."""
    texto = DPS.aliquota_decimal(aliquota)
    if not texto:
        return None
    centesimos = int(round(float(texto) * 100))
    return (int(base) * centesimos + 5000) // 10000


def descricao_do_servico(recibo: Mapping[str, Any], base: int) -> str:
    """O texto da nota: o que se pagou, sem dado pessoal do tomador."""
    try:
        dados = json.loads(recibo.get("discriminacao") or "{}") or {}
    except ValueError:
        dados = {}
    itens = []
    for item in dados.get("itens") or []:
        if not isinstance(item, dict):
            continue
        rotulo = " ".join(p for p in (str(item.get("codigo_ato") or "").strip(),
                                      str(item.get("descricao") or "").strip()) if p)
        qtd = int(item.get("quantidade") or 1)
        if rotulo:
            itens.append(f"{rotulo}{f' (x{qtd})' if qtd > 1 else ''}")
    protocolo = recibo.get("protocolo_numero")
    partes = [f"Emolumentos de serviços notariais e de registro (LC 116, item 21.01) — "
              f"recibo nº {recibo['numero']}/{recibo['ano']}"
              + (f", protocolo {protocolo}" if protocolo else "") + "."]
    if itens:
        partes.append("Atos: " + "; ".join(itens) + ".")
    total = centavos(recibo.get("valor_total"))
    terceiros = valor_de_terceiros_do_recibo(recibo)
    if terceiros:
        total -= terceiros
        partes.append(
            f"O recibo leva também R$ {reais(terceiros)} de valores de terceiros "
            f"(o que o cartório de origem cobra pela certidão materializada aqui, "
            f"repassado a ele), que não são emolumento desta serventia e não "
            f"integram a base.")
    if total > base:
        partes.append(
            # Sem a lista fechada de fundos: o lançamento também tem `fermoju`
            # e `outros` (caixa_schema.FUNDOS), e a frase não pode deixá-los de fora.
            f"Valor total do recibo R$ {reais(total)}, dos quais R$ {reais(total - base)} "
            f"não integram a base do serviço: fundos e taxas cobrados por força de lei "
            f"(como FERC, FADEP, FEMP e FERRFIS) e o FERJ, que sai do emolumento; no "
            f"Maranhão, a base é o emolumento menos o FERJ.")
    return " ".join(partes)


def _lancamentos_de(bd, recibo_ids: list[int]) -> dict[int, list[dict]]:
    por_recibo: dict[int, list[dict]] = {r: [] for r in recibo_ids}
    if not recibo_ids:
        return por_recibo
    for l in bd.ler(
            """SELECT id, recibo_id, numero, ano, sentido, natureza, valor,
                      emolumentos, ferc, fadep, femp, ferrfis, estornado,
                      forma_pagamento,
                      COALESCE(excluido, 0) AS excluido
                 FROM cx_lancamentos WHERE recibo_id = ANY(%s)
                ORDER BY recibo_id, id""", (recibo_ids,)):
        por_recibo[int(l["recibo_id"])].append(l)
    return por_recibo


def _tomadores_de(bd, recibos: list[Mapping[str, Any]]) -> dict[int, DPS.Tomador]:
    """O tomador de cada recibo: o do recibo, corrigido pelo balcão e com o cadastro."""
    ids = [int(r["id"]) for r in recibos]
    sobre = {int(s["recibo_id"]): s for s in bd.ler(
        "SELECT * FROM nfse_tomador_do_recibo WHERE recibo_id = ANY(%s) ORDER BY recibo_id",
        (ids,))} if ids else {}
    documentos = {}
    for r in recibos:
        s = sobre.get(int(r["id"]))
        if s and s.get("escolha"):
            # A ESCOLHA É UMA PESSOA INTEIRA: nunca o nome de um com o documento do outro.
            doc, nome = DPS.digitos(s.get("documento")), (s.get("nome") or "").strip()
        else:
            doc = DPS.digitos((s or {}).get("documento") or r.get("pagador_documento"))
            nome = ((s or {}).get("nome") or "").strip() or (r.get("pagador") or "").strip()
        if nome.casefold() == "não informado":
            nome = ""
        documentos[int(r["id"])] = (doc, nome)
    cadastro = {c["documento"]: c for c in bd.ler(
        "SELECT * FROM nfse_tomadores WHERE documento = ANY(%s) ORDER BY documento",
        (sorted({d for d, _ in documentos.values() if d}),))} if documentos else {}
    saida = {}
    for rid, (doc, nome) in documentos.items():
        c = cadastro.get(doc) or {}
        saida[rid] = DPS.Tomador(
            documento=doc, nome=nome or (c.get("nome") or ""),
            **{k: (c.get(k) or "") for k in CAMPOS_DO_TOMADOR if k not in ("documento", "nome")})
    return saida


UFS_DO_IBGE = frozenset({11, 12, 13, 14, 15, 16, 17, 21, 22, 23, 24, 25, 26, 27, 28, 29, 31, 32, 33, 35,
                         41, 42, 43, 50, 51, 52, 53})


def municipio_ibge_valido(codigo: Any) -> bool:
    """O código IBGE de 7 dígitos fecha? UF existente e dígito verificador (pesos 1,2,1,2,1,2). Só calcula.

    Vale com a tabela `ib_municipios` vazia: 2111300, 2105302 e 2100055 fecham; 9999999 não.
    """
    cod = DPS.digitos(codigo)
    if len(cod) != 7 or int(cod[:2]) not in UFS_DO_IBGE:
        return False
    soma = 0
    for d, peso in zip(cod[:6], (1, 2, 1, 2, 1, 2)):
        p = int(d) * peso
        soma += p // 10 + p % 10
    return (10 - soma % 10) % 10 == int(cod[6])


def faltas_do_municipio(con, municipio: Any, existentes: set[str] | None = None) -> list[str]:
    """O município de 7 dígitos fecha (UF e dígito) e existe em `ib_municipios` (se há tabela)? Só LÊ."""
    cod = DPS.digitos(municipio)
    if len(cod) != 7:
        return []
    if not municipio_ibge_valido(cod):
        return [f"O código de município {cod} não é um código IBGE válido (UF ou dígito verificador): confira."]
    if existentes is None and con is None:
        return []
    if existentes is None:
        if not municipios_carregados(con):
            return []
        achou = banco(con).um("SELECT 1 AS um FROM ib_municipios WHERE codigo_ibge = %s", (int(cod),))
        return [] if achou else [f"O município {cod} não existe na tabela do IBGE: confira o código."]
    return [] if cod in existentes else [f"O município {cod} não existe na tabela do IBGE: confira o código."]


def faltas_do_documento(tomador: DPS.Tomador, quem: str = "tomador") -> list[str]:
    """CPF/CNPJ do tomador ausente ou com dígito que não fecha. Só calcula.

    É a parte da regra que TRAVA o recibo (a pedido do titular, 29/11/2026); o resto
    de `pendencias_do_tomador` (nome, endereço) segue no aviso «sem condição».
    """
    if not tomador.documento:
        return [f"Falta o CPF ou CNPJ do {quem}."]
    if cpf_cnpj.documento_valido(tomador.documento) is not True:
        return [f"O CPF/CNPJ do {quem} não confere (dígito verificador)."]
    return []


def pendencias_do_tomador(tomador: DPS.Tomador, cfg: Mapping[str, str]) -> list[str]:
    faltas = faltas_do_documento(tomador)
    if not tomador.nome.strip():
        faltas.append("Falta o nome do tomador.")
    if str(cfg.get("nfse_exige_endereco") or "1") == "1" and not tomador.tem_endereco:
        faltas.append("Falta o endereço do tomador (CEP, município IBGE, logradouro, "
                      "número e bairro).")
    elif tomador.tem_endereco and (len(DPS.digitos(tomador.cep)) != 8
                                   or len(DPS.digitos(tomador.municipio)) != 7):
        faltas.append("O CEP do tomador tem 8 dígitos e o município, 7 (código IBGE).")
    return faltas


def _nota_viva(bd, recibo_id: int, ambiente: str, *, prender: bool = False) -> dict | None:
    return bd.um(
        "SELECT * FROM nfse_notas WHERE recibo_id = %s AND ambiente = %s "
        "AND situacao <> 'CANCELADA' ORDER BY id DESC LIMIT 1"
        + (" FOR UPDATE" if prender else ""), (int(recibo_id), ambiente))


def avaliar(con, recibos: list[Mapping[str, Any]], cfg: Mapping[str, str]) -> list[dict]:
    """Para cada recibo: base, ISS, tomador, pendências e a nota viva. Só LÊ."""
    bd = banco(con)
    ids = [int(r["id"]) for r in recibos]
    lancamentos = _lancamentos_de(bd, ids)
    tomadores = _tomadores_de(bd, list(recibos))
    linhas_do_tomador = {int(l["recibo_id"]): l for l in bd.ler(
        "SELECT * FROM nfse_tomador_do_recibo WHERE recibo_id = ANY(%s) ORDER BY recibo_id",
        (ids,))} if ids else {}
    pessoas_por_recibo = _pessoas_dos_recibos(bd, list(recibos))
    docs_conhecidos = {DPS.digitos(t.documento) for t in tomadores.values()}
    for pessoas_ in pessoas_por_recibo.values():
        for k, p_ in pessoas_.items():
            if (k == "interessado" or re.fullmatch(r"pagador\d*", k)) and p_:
                docs_conhecidos.add(DPS.digitos(p_.get("documento")))
    codigos = sorted({DPS.digitos(t.municipio) for t in tomadores.values() if len(DPS.digitos(t.municipio)) == 7})
    municipios_ok = None
    if codigos and municipios_carregados(bd):
        municipios_ok = {str(int(m["codigo_ibge"])) for m in bd.ler(
            "SELECT codigo_ibge FROM ib_municipios WHERE codigo_ibge = ANY(%s) ORDER BY codigo_ibge",
            ([int(c) for c in codigos],))}
    nomes_do_cadastro = {c["documento"]: (c["nome"] or "") for c in bd.ler(
        "SELECT documento, nome FROM nfse_tomadores WHERE documento = ANY(%s) ORDER BY documento",
        (sorted(d for d in docs_conhecidos if d),))}
    notas = {int(n["recibo_id"]): n for n in bd.ler(
        """SELECT id, recibo_id, situacao, numero_nfse, chave, mensagem, tentativas,
                  valor_servico, valor_iss, numero_dps, serie, ambiente
             FROM nfse_notas WHERE recibo_id = ANY(%s) AND ambiente = %s
              AND situacao <> 'CANCELADA'
            ORDER BY recibo_id, id""", (ids, cfg.get("nfse_ambiente")))} if ids else {}
    # O PERCENTUAL DO FERJ SE LÊ UMA VEZ, E O ILEGÍVEL VIRA PENDÊNCIA (27/10/2026).
    # Até essa data um valor ilegível gravado fora da tela levantava
    # `NfseError` aqui dentro, e a fila e a ficha do recibo — que não o
    # esperam — davam HTTP 500. Sem percentual não há base: ela fica `None`
    # («—» na tela), e não zero nem a base cheia.
    try:
        pct_ferj, erro_do_ferj = percentual_ferj(cfg), ""
    except NfseError as erro:
        pct_ferj, erro_do_ferj = 0, str(erro)
    saida = []
    for r in recibos:
        rid = int(r["id"])
        if erro_do_ferj:
            base, pend = None, [erro_do_ferj]
        else:
            base, pend = base_do_recibo(r, lancamentos[rid], pct_ferj)
        tomador = tomadores[rid]
        pendencias = []
        if r.get("cancelado"):
            pendencias.append("O recibo foi cancelado.")
        pendencias += pend
        gratuito = not pend and base <= 0
        if gratuito:
            pendencias.append("Sem emolumento a tributar (ato gratuito, ou recibo só de "
                              "fundos ou de valores de terceiros).")
        pendencias += pendencias_do_tomador(tomador, cfg)
        if tomador.tem_endereco:
            pendencias += faltas_do_municipio(None, tomador.municipio, municipios_ok)
        # A INVARIANTE: o par (documento, nome) do tomador é de uma pessoa só. Conflito não emite.
        conflito = ""
        if not gratuito and not r.get("cancelado"):
            linha = linhas_do_tomador.get(rid) or {}
            pessoas = pessoas_por_recibo[rid]
            confirmada = linha.get("confirmada") == _par_confirmado(tomador.documento, tomador.nome)
            if confirmada:
                # CONFIRMADA «a mesma pessoa»: a nota leva o nome do DONO do documento, nunca o outro nome
                dono = nome_do_dono_do_documento(con, tomador.documento, pessoas,
                                                 cadastro_nome=nomes_do_cadastro.get(tomador.documento))
                if dono:
                    tomador = dataclasses.replace(tomador, nome=dono)
            conflito = conflito_do_tomador(
                con, tomador.documento, tomador.nome, pessoas=pessoas, escolha=linha.get("escolha"),
                confirmada=confirmada, homonimos=(linha.get("homonimo") or "").split(";"),
                cadastro={"nome": nomes_do_cadastro.get(DPS.digitos(tomador.documento), ""),
                          "existe": DPS.digitos(tomador.documento) in nomes_do_cadastro})
            if conflito:
                pendencias.append("Conflito no tomador: " + conflito)
        try:
            iss = None if base is None else valor_do_iss(base, cfg.get("nfse_aliquota"))
        except DPS.DpsError as erro:
            iss, pendencias = None, pendencias + [str(erro)]
        saida.append({"recibo": dict(r), "base": base, "iss": iss, "tomador": tomador,
                      "gratuito": gratuito, "conflito": conflito,
                      "configuracao_pendente": pendencias_do_iss(cfg),
                      "documento_mascarado": mascarar_documento(tomador.documento),
                      "pendencias": pendencias, "nota": notas.get(rid)})
    return saida


def recibo(con, recibo_id: int) -> dict | None:
    return banco(con).um("SELECT * FROM cx_recibos WHERE id = %s", (int(recibo_id),))


def avaliar_recibo(con, recibo_id: int, cfg: Mapping[str, str]) -> dict | None:
    r = recibo(con, recibo_id)
    return avaliar(con, [r], cfg)[0] if r else None


def condicao_do_recibo(con, recibo_id: int, cfg: Mapping[str, str] | None = None) -> list[str]:
    """O que falta para este recibo virar nota, ou [] se ele tem condição. Só LÊ.

    P1 (23/11/2026): é o `avaliar` de sempre, sem o recibo cancelado e sem o ato
    gratuito (que não gera nota, e por isso não é «sem condição»). Com a
    emissão desligada devolve [] — a marca só tem sentido onde a nota existe.
    """
    cfg = cfg if cfg is not None else configuracao(con)
    if not ligada(cfg):
        return []
    item = avaliar_recibo(con, recibo_id, cfg)
    if item is None or item["gratuito"] or item["recibo"].get("cancelado"):
        return []
    return list(item["pendencias"])


def marcar_condicao_do_recibo(con, recibo_id: int, cfg: Mapping[str, str] | None = None) -> list[str]:
    """Grava (ou limpa) a marca «sem condição de gerar nota» do recibo. ESCREVE.

    Só mexe em `nfse_sem_condicao`: o teor do recibo, o hash e a numeração não
    mudam. Devolve as faltas, para o balcão ver na hora.
    """
    faltas = condicao_do_recibo(con, recibo_id, cfg)
    banco(con).escrever("UPDATE cx_recibos SET nfse_sem_condicao = %s WHERE id = %s",
                        (" ".join(faltas) or None, int(recibo_id)))
    return faltas


def _recibo_que_exige_tomador(con, recibo_id: int, cfg: Mapping[str, str]) -> dict | None:
    """O `avaliar` do recibo quando ele exige o tomador completo; None quando não exige. Só LÊ.

    DECISÃO DO TITULAR (29/11/2026): com a NFS-e ligada e emolumento a tributar, o recibo não
    sai sem o tomador da nota. A conta é a da nota (`avaliar`): a mesma base, o mesmo ato
    gratuito. Fica de fora a NFS-e desligada, o ato gratuito ou só de fundos/terceiros, o
    lançamento que não separa o emolumento dos fundos (chega com base 0 e uma pendência de
    lançamento, que vai para o aviso; `base is None` é só o percentual do FERJ ilegível), o
    recibo anterior a `nfse_inicio` (a nota não o alcança) e o cancelado.
    """
    if not ligada(cfg):
        return None
    r = recibo(con, recibo_id)
    if r is None or r.get("cancelado"):
        return None
    if cfg.get("nfse_inicio") and str(r["data_emissao"])[:10] < cfg["nfse_inicio"]:
        return None
    item = avaliar(con, [r], cfg)[0]
    if item["gratuito"] or item["base"] is None or item["base"] <= 0:
        return None
    return item


# ------------------------------------------- o tomador do recibo: interessado ou pagador

def _nome_normal(nome: Any) -> str:
    """O nome para comparar: sem acento, caixa, espaço a mais e pontuação («J. da Silva» = «j da silva»)."""
    base = re.sub(r"['\u2019`]", "", IB.normalizar_nome(nome))       # D'Ávila = Davila
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", base).split())


def _par_confirmado(documento: Any, nome: Any) -> str:
    return f"{DPS.digitos(documento)}|{_nome_normal(nome)}"


def relacao_entre_pessoas(a: Mapping[str, Any], b: Mapping[str, Any]) -> str:
    """«sim», «nao» ou «duvida»: o pagador e o interessado são a mesma pessoa? Só calcula.

    Documentos diferentes = pessoas diferentes, mesmo com o nome igual (homônimos). Mesmo documento com
    nomes diferentes (além de acento, caixa, espaço e pontuação) = DÚVIDA, e o escrevente responde.
    Nome igual e um dos lados SEM documento = a MESMA pessoa, sem pergunta (é o atendimento comum: o
    lançamento não traz CPF); a nota leva nome e CPF do lado que tem o documento, inteiros. Sem documento
    nos dois, o nome igual é a mesma pessoa; nome diferente, pessoas diferentes.
    """
    da, db = DPS.digitos(a.get("documento")), DPS.digitos(b.get("documento"))
    na, nb = _nome_normal(a.get("nome")), _nome_normal(b.get("nome"))
    if da and db:
        if da != db:
            return "nao"
        return "duvida" if (na and nb and na != nb) else "sim"
    return "sim" if na == nb else "nao"


def mesma_pessoa(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Só a certeza: mesma pessoa sem pergunta (`relacao_entre_pessoas` == «sim»)."""
    return relacao_entre_pessoas(a, b) == "sim"


def chave_do_homonimo(documento: Any, outro_documento: Any, nome: Any) -> str:
    return f"{DPS.digitos(documento)}|{DPS.digitos(outro_documento)}|{_nome_normal(nome)}"


def conflitos_do_tomador(con, documento: Any, nome: Any, *, pessoas: Mapping[str, Any],
                         escolha: str | None = None, confirmada: bool = False,
                         homonimos: Iterable[str] = (), cadastro: Mapping[str, Any] | None = None,
                         fixar_nome: bool = False) -> list[dict]:
    """Os conflitos do par (documento, nome) do tomador: `[{"tipo", "frase", "chave"}]`. Só LÊ.

    Tipos: «mesma_pessoa» (o documento é o de outra pessoa do recibo, ou o do cadastro, com outro
    nome: se for a mesma pessoa, escrita de outro jeito, o escrevente confirma) e «homonimo» (o nome é o
    de outra pessoa do recibo, com outro documento: se forem pessoas diferentes, o escrevente confirma
    «são pessoas diferentes com o mesmo nome»; a confirmação é da chave documento|outro|nome).
    `cadastro`: `{"nome", "existe"}` do documento, se já lido (evita consulta). Tipo «sem_nome»: o cadastro
    do CPF/CNPJ existe e não tem nome — o nome só entra por ação explícita (`fixar_nome`), nunca calado.
    Tipo «cadastro» também é a correção do nome errado do cadastro (`corrigir_nome_do_cadastro`).
    """
    doc, n = DPS.digitos(documento), _nome_normal(nome)
    if not doc and not n:
        return []
    homonimos = set(homonimos or ())
    achados: list[dict] = []
    # a pessoa escolhida compara o nome com o que ELA mesma já tinha (a ficha não a transforma em outra)
    propria = pessoas.get(escolha) if escolha else None
    if propria and doc and DPS.digitos(propria.get("documento")) == doc and _nome_normal(propria.get("nome")) \
            and n and _nome_normal(propria.get("nome")) != n and not confirmada:
        achados.append({"tipo": "mesma_pessoa", "chave": "", "frase": (
            f"O tomador escolhido é «{propria['nome']}» e o nome informado é «{str(nome).strip()}». Se for a "
            "mesma pessoa, escrita de outro jeito, confirme; se não, corrija.")})
    quem_compara = [k for k in pessoas if (k == "interessado" or re.fullmatch(r"pagador\d*", k))
                    and pessoas.get(k) and k != escolha]
    for k in quem_compara:
        outra = pessoas[k]
        od, on = DPS.digitos(outra.get("documento")), _nome_normal(outra.get("nome"))
        rotulo = "o interessado do protocolo" if k == "interessado" else "um dos pagadores"
        if doc and od and doc == od and on and n and on != n and not confirmada:
            achados.append({"tipo": "mesma_pessoa", "chave": "", "frase": (
                f"O CPF/CNPJ {mascarar_documento(doc)} é de «{outra['nome']}» ({rotulo}) e o nome "
                f"do tomador é «{str(nome).strip()}». Se for a mesma pessoa, escrita de outro jeito, "
                "confirme; se não, corrija o CPF/CNPJ.")})
        if n and on and n == on and doc and od and doc != od:
            chave = chave_do_homonimo(doc, od, nome)
            if chave not in homonimos:
                achados.append({"tipo": "homonimo", "chave": chave, "frase": (
                    f"O nome «{str(nome).strip()}» é também {'do interessado do protocolo' if k == 'interessado' else 'de um dos pagadores'}, "
                    f"que tem outro CPF/CNPJ ({mascarar_documento(od)}). Se forem pessoas diferentes com o mesmo "
                    "nome, confirme; se não, corrija o CPF/CNPJ ou o nome.")})
    if doc:
        cad_reg = cadastro if cadastro is not None else cadastro_do_tomador(con, doc)
        cad = cad_reg.get("nome", "")
        existe = bool(cad_reg.get("existe", bool(cad_reg)))
        if _nome_normal(cad) and n and _nome_normal(cad) != n and not confirmada:
            achados.append({"tipo": "cadastro", "chave": "", "frase": (
                f"O cadastro do CPF/CNPJ {mascarar_documento(doc)} é de «{cad}», e o nome do tomador "
                f"é «{str(nome).strip()}». Se for a mesma pessoa, escrita de outro jeito, confirme (o nome "
                "do cadastro e os dados dele não mudam); se o nome do cadastro é que está errado, corrija-o "
                "(com motivo, fica registrado); se não, corrija o CPF/CNPJ.")})
        elif existe and not _nome_normal(cad) and n and not fixar_nome:
            achados.append({"tipo": "sem_nome", "chave": "", "frase": (
                f"O CPF/CNPJ {mascarar_documento(doc)} está no cadastro sem nome: fixe «{str(nome).strip()}» como "
                "o nome dele para emitir (fica registrado) ou corrija o CPF/CNPJ.")})
    return achados


def conflito_do_tomador(con, documento: Any, nome: Any, *, pessoas: Mapping[str, Any],
                        escolha: str | None = None, confirmada: bool = False,
                        homonimos: Iterable[str] = (), cadastro: Mapping[str, Any] | None = None,
                        fixar_nome: bool = False) -> str:
    """A frase do primeiro conflito do par (documento, nome), ou "". Só LÊ.

    A INVARIANTE DA NFS-e: nunca sai nota, nem se grava cadastro, com o nome de um e o CPF/CNPJ de outro.
    Os nomes se comparam sem acento, caixa, espaço nem pontuação; cadastro sem nome não conflita; documento
    ou nome em branco não conflitam por si (faltar é outra pendência). `escolha`: a pessoa escolhida é a
    «própria» e só se compara com as OUTRAS. `confirmada`: «é a mesma pessoa, escrita de outro jeito»;
    `homonimos`: as confirmações «são pessoas diferentes com o mesmo nome» (ver `conflitos_do_tomador`).
    """
    achados = conflitos_do_tomador(con, documento, nome, pessoas=pessoas, escolha=escolha,
                                   confirmada=confirmada, homonimos=homonimos, cadastro=cadastro,
                                   fixar_nome=fixar_nome)
    return achados[0]["frase"] if achados else ""


def chaves_de_homonimo(con, recibo_id: int, documento: Any, nome: Any, escolha: str | None = None) -> set[str]:
    """As chaves de homônimo (nome igual, outro documento) deste par que o escrevente pode confirmar. Só LÊ."""
    achados = conflitos_do_tomador(con, documento, nome, pessoas=pessoas_do_recibo(con, recibo_id),
                                   escolha=escolha, confirmada=True)
    return {a["chave"] for a in achados if a["tipo"] == "homonimo"}


def nome_do_dono_do_documento(con, documento: Any, pessoas: Mapping[str, Any],
                              cadastro_nome: str | None = None) -> str:
    """O nome do dono do documento: o do cadastro ou, na falta, o da pessoa do recibo que o tem. Só LÊ."""
    doc = DPS.digitos(documento)
    if not doc:
        return ""
    cad = cadastro_nome if cadastro_nome is not None else cadastro_do_tomador(con, doc).get("nome", "")
    if cad:
        return cad
    for k, p in pessoas.items():
        if (k == "interessado" or re.fullmatch(r"pagador\d*", k)) and p and DPS.digitos(p.get("documento")) == doc \
                and (p.get("nome") or "").strip():
            return str(p["nome"]).strip()
    return ""


def _pagadores_do_registro(r: Mapping[str, Any], interessado: Mapping[str, Any] | None,
                           lancamentos: list[Mapping[str, Any]],
                           depositantes: list[Mapping[str, Any]]) -> list[dict]:
    """Cada pagador do recibo, o do recibo primeiro. Só calcula (os dados vêm lidos em lote)."""
    entradas = []
    for l in list(lancamentos) + list(depositantes):
        nome = (l.get("pagador") or l.get("depositante") or "").strip()
        doc = str(l.get("pagador_documento") or l.get("depositante_documento") or "").strip()
        if nome or doc:
            entradas.append({"nome": nome, "documento": doc})
    unicas, vistas = [], set()
    for e in entradas:
        chave = (DPS.digitos(e["documento"]), _nome_normal(e["nome"]))
        if chave not in vistas:
            vistas.add(chave)
            unicas.append(e)
    nome_do_recibo = (r.get("pagador") or "").strip()
    nome_do_recibo = "" if nome_do_recibo.casefold() == "não informado" else nome_do_recibo
    doc_do_recibo = str(r.get("pagador_documento") or "").strip()
    if interessado and DPS.digitos(doc_do_recibo) == DPS.digitos(interessado["documento"]):
        doc_do_recibo = ""                                    # herdado do interessado: não é do pagador
    unicas.sort(key=lambda e: _nome_normal(e["nome"]) != _nome_normal(nome_do_recibo))   # o do recibo primeiro
    if not unicas:
        return [{"nome": nome_do_recibo, "documento": doc_do_recibo}]
    if not unicas[0]["documento"] and doc_do_recibo and _nome_normal(unicas[0]["nome"]) == _nome_normal(nome_do_recibo):
        unicas[0] = {**unicas[0], "documento": doc_do_recibo}  # o CPF que o balcão informou no recibo
    return unicas


def _pessoas_dos_recibos(bd, recibos: list[Mapping[str, Any]]) -> dict[int, dict]:
    """`pessoas_do_recibo` de vários recibos, com poucas consultas (independentes do número de recibos). Só LÊ."""
    ids = [int(r["id"]) for r in recibos]
    if not ids:
        return {}
    protocolos = {int(p["id"]): p for p in bd.ler(
        "SELECT id, interessado, interessado_documento FROM cx_protocolos WHERE id = ANY(%s) ORDER BY id",
        (sorted({int(r["protocolo_id"]) for r in recibos if r.get("protocolo_id")}),))}
    lancamentos: dict[int, list] = {}
    for l in bd.ler("SELECT recibo_id, pagador, pagador_documento FROM cx_lancamentos "
                    "WHERE recibo_id = ANY(%s) ORDER BY id", (ids,)):
        lancamentos.setdefault(int(l["recibo_id"]), []).append(l)
    por_deposito = {int(x["recibo_id"]) for x in bd.ler(
        "SELECT DISTINCT recibo_id FROM cx_protocolo_atos WHERE recibo_id = ANY(%s) "
        "AND lancamento_id IS NULL ORDER BY recibo_id", (ids,))}
    depositantes: dict[int, list] = {}
    if por_deposito and bd.tem_tabela("cx_deposito_usos"):
        for d in bd.ler(
                """SELECT DISTINCT a.recibo_id, d.id, d.depositante, d.depositante_documento
                     FROM cx_protocolo_atos a JOIN cx_deposito_usos u ON u.item_id = a.id
                     JOIN cx_depositos d ON d.id = u.deposito_id
                    WHERE a.recibo_id = ANY(%s) AND a.lancamento_id IS NULL ORDER BY d.id""", (ids,)):
            depositantes.setdefault(int(d["recibo_id"]), []).append(d)
    saida = {}
    for r in recibos:
        rid = int(r["id"])
        p = protocolos.get(int(r["protocolo_id"])) if r.get("protocolo_id") else None
        interessado = None
        if p and ((p["interessado"] or "").strip() or (p["interessado_documento"] or "").strip()):
            interessado = {"nome": (p["interessado"] or "").strip(),
                           "documento": (p["interessado_documento"] or "").strip()}
        pagadores = _pagadores_do_registro(r, interessado, lancamentos.get(rid, []), depositantes.get(rid, []))
        pessoas: dict[str, Any] = {"interessado": interessado, "pagadores": pagadores}
        candidatos = ["interessado"] if interessado else []
        duvida = False
        for i, pg in enumerate(pagadores):
            chave = "pagador" if i == 0 else f"pagador{i + 1}"
            pessoas[chave] = pg
            relacao = relacao_entre_pessoas(pg, interessado) if interessado else "nao"
            duvida = duvida or relacao == "duvida"
            if relacao != "sim" or not interessado:
                candidatos.append(chave)
        pessoas.update({"candidatos": candidatos, "diferente": len(candidatos) > 1, "duvida": duvida,
                        "varios_pagadores": len(pagadores) > 1, "deposito": rid in por_deposito})
        saida[rid] = pessoas
    return saida


def pessoas_do_recibo(con, recibo_id: int) -> dict:
    """Quem pagou e quem é o interessado do protocolo do recibo. Só LÊ.

    `pagador` é o do recibo (o do primeiro item); `pagador2`, `pagador3`… são os outros pagadores do
    mesmo recibo (cada um com o documento do PRÓPRIO lançamento ou depósito: nunca o do interessado,
    que o recibo pode ter herdado, e nunca o nome de um com o documento de outro; lançamento só com
    CPF vira pagador de nome desconhecido). `candidatos` são as chaves que o escrevente pode escolher
    como tomador, o interessado primeiro; `diferente` é haver mais de uma. `duvida`: mesmo documento
    com nomes diferentes, ou homônimo com documento só de um lado. `interessado` é None sem protocolo.
    """
    r = recibo(con, recibo_id)
    return _pessoas_dos_recibos(banco(con), [r])[int(recibo_id)] if r else {
        "interessado": None, "pagadores": [], "pagador": {"nome": "", "documento": ""},
        "candidatos": [], "diferente": False, "duvida": False, "varios_pagadores": False, "deposito": False}


def _valores_da_pessoa(pessoa: Mapping[str, Any], form: Mapping[str, Any]) -> dict[str, str]:
    """Os campos da nota de UMA pessoa: o que veio no formulário manda sobre o que ela já tinha."""
    v = {k: str(form.get(f"tomador_{k}") or "").strip() for k in CAMPOS_DO_TOMADOR}
    v["documento"] = v["documento"] or str(form.get("pagador_documento_informado") or "").strip() \
        or str(pessoa.get("documento") or "").strip()
    v["nome"] = v["nome"] or str(pessoa.get("nome") or "").strip()
    return v


def resolver_tomador_do_recibo(con, recibo_id: int, *, form: Mapping[str, Any], por: str,
                               agora: str, cfg: Mapping[str, str] | None = None) -> dict:
    """Quem é o tomador do recibo e se ele está completo, antes de o recibo sair. ESCREVE só se tudo está em ordem.

    Chamada DENTRO da transação do recibo (os lançamentos já ligados a ele). Devolve
    `{"ok": True, ...}` ou `{"ok": False, "pergunta": bool, "faltas": [...], "pessoas": ...,
    "escolha": ..., "valores": ...}`; quem recebe `ok` falso desfaz a transação — o número não
    é gasto e nada fica pela metade.

    O TOMADOR É UMA PESSOA INTEIRA: o interessado (padrão) ou o pagador, à escolha do escrevente,
    que só é perguntada quando eles são pessoas diferentes (`mesma_pessoa`). A regra é a da
    abertura do protocolo, sem cópia: `faltas_do_tomador_do_protocolo` (CPF/CNPJ com dígito, nome e,
    com `nfse_exige_endereco`, endereço), preenchida pelo cadastro `nfse_tomadores`. O recibo não
    muda: só a linha de `nfse_tomador_do_recibo` (com a `escolha`) e o cadastro.
    """
    cfg = cfg if cfg is not None else configuracao(con)
    if _recibo_que_exige_tomador(con, recibo_id, cfg) is None:
        return {"ok": True, "escolha": None}
    pessoas = pessoas_do_recibo(con, recibo_id)
    escolha = str(form.get("tomador_escolha") or "")
    if pessoas["diferente"] and escolha not in pessoas["candidatos"]:
        return {"ok": False, "pergunta": True, "faltas": [], "pessoas": pessoas, "escolha": "",
                "valores": {}, "origem": "", "veio": {}}
    if pessoas["diferente"]:
        quem = escolha
    else:
        # A MESMA PESSOA (o atendimento comum): a pessoa INTEIRA é a que tem o documento — nome e CPF do
        # mesmo lado, nunca misturados; sem documento em nenhum, o interessado.
        presentes = [k for k in ("interessado", "pagador") if pessoas.get(k)]
        quem = next((k for k in presentes if DPS.digitos(pessoas[k].get("documento"))),
                    next((k for k in presentes if str(pessoas[k].get("nome") or "").strip()), None)
                    or (presentes[0] if presentes else "pagador"))
    pessoa = dict(pessoas[quem])
    # A PESSOA ESCOLHIDA NÃO VIRA OUTRA NESTA TELA: o CPF/CNPJ válido e o nome que ela já tem não
    # mudam (o que se digitou de terceiro é ignorado); só se completa o que falta ou se corrige o
    # documento inválido. O endereço, esse sim, se completa e se corrige.
    doc_da_pessoa = str(pessoa.get("documento") or "").strip()
    documento_firme = cpf_cnpj.documento_valido(DPS.digitos(doc_da_pessoa)) is True
    nome_firme = bool(str(pessoa.get("nome") or "").strip())
    digitado = _valores_da_pessoa(pessoa, form)
    valores = dict(digitado)
    if documento_firme:
        valores["documento"] = doc_da_pessoa
    if nome_firme:
        valores["nome"] = str(pessoa["nome"]).strip()
    # O CPF/CNPJ trocado depois do preenchimento automático não leva o cadastro do outro (defeito B):
    # o navegador limpa o que veio dele; aqui é a rede do servidor, e a tela volta com a origem limpa.
    origem = DPS.digitos(form.get("tomador_origem"))
    # TAMBÉM CONTRA O CPF/CNPJ DAS OUTRAS PESSOAS DO RECIBO (sem JavaScript, a tela manda o endereço da outra):
    # a prova é a estrita (logradouro E número, ou o nome); a saída é «o endereço é o mesmo» (mesma casa).
    origens = {origem} | {DPS.digitos(p.get("documento")) for k, p in pessoas.items()
                          if (k == "interessado" or re.fullmatch(r"pagador\d*", k)) and p and k != quem}
    origens = {o for o in origens if o and o != DPS.digitos(valores["documento"])}
    herdados: list[str] = []
    if str(form.get("tomador_origem_confere") or "") != "1":
        for o in sorted(origens):
            herdados = herdados_de_outro_cadastro(con, valores, o, com_nome=not nome_firme)
            if herdados:
                break
    faltas, conflito, tipo_do_conflito, homonimos, eventos = [], "", "", set(), []
    tipos_do_conflito: list[str] = []
    confirmou = str(form.get("tomador_mesma_pessoa") or "") == "1"
    confirmou_homonimos = str(form.get("tomador_pessoas_diferentes") or "") == "1"
    fixar = str(form.get("tomador_fixar_nome") or "") == "1"
    corrigir = str(form.get("tomador_corrigir_nome") or "") == "1"
    motivo = str(form.get("tomador_motivo") or "").strip()
    if herdados:
        faltas = ["Estão na tela dados do cadastro de outra pessoa "
                  f"({', '.join(herdados)}): o CPF/CNPJ foi trocado depois do preenchimento automático. Confira e "
                  "corrija; se o endereço é mesmo o mesmo (mesma casa), marque «o endereço é o mesmo» e salve de novo."]
    else:
        faltas = faltas_do_tomador_do_protocolo(con, valores, cfg)
        # A INVARIANTE: o par (documento, nome) é de uma pessoa só — a tela pergunta de quem é o documento
        achados = conflitos_do_tomador(con, valores["documento"], valores["nome"], pessoas=pessoas,
                                       escolha=quem if pessoas["diferente"] else None, confirmada=confirmou)
        # NOME EM BRANCO NO CADASTRO: o que o protocolo já provou (a pessoa do recibo que tem ESTE documento e
        # ESTE nome) fixa o nome sem perguntar — é o recibo comum; sem essa prova, só por ação explícita.
        if any(a["tipo"] == "sem_nome" for a in achados) and any(
                DPS.digitos(p.get("documento")) == DPS.digitos(valores["documento"])
                and _nome_normal(p.get("nome")) == _nome_normal(valores["nome"])
                for k, p in pessoas.items() if (k == "interessado" or re.fullmatch(r"pagador\d*", k)) and p):
            fixar = True
        if fixar:
            achados = [a for a in achados if a["tipo"] != "sem_nome"]
        if corrigir:                    # a correção do nome do cadastro (com motivo) resolve o conflito de cadastro
            achados = [a for a in achados if a["tipo"] != "cadastro"]
        if confirmou_homonimos:         # «são pessoas diferentes com o mesmo nome»: vale para estas chaves
            homonimos = {a["chave"] for a in achados if a["tipo"] == "homonimo"}
            achados = [a for a in achados if a["tipo"] != "homonimo"]
        if achados:
            conflito, tipo_do_conflito = achados[0]["frase"], achados[0]["tipo"]
            tipos_do_conflito = [a["tipo"] for a in achados]
            faltas = [a["frase"] for a in achados] + faltas
    # recibo em que nada foi digitado e sem escolha só CONFERE: regravar o cadastro a cada recibo
    # apagaria complemento e e-mail e trocaria o nome pelo do caixa.
    digitou = any(str(form.get(f"tomador_{k}") or "").strip() for k in CAMPOS_DO_TOMADOR) \
        or bool(str(form.get("pagador_documento_informado") or "").strip())
    if not faltas and (digitou or pessoas["diferente"] or fixar or corrigir or confirmou or homonimos):
        # o nome do cadastro só muda se a pessoa de fato o editou (≠ do que a tela preencheu)
        preenchido = str(pessoa.get("nome") or "").strip() \
            or cadastro_do_tomador(con, valores["documento"]).get("nome", "")
        editou_o_nome = (not nome_firme) and bool(digitado["nome"]) and digitado["nome"] != preenchido
        try:
            gravar_tomador(con, recibo_id, completar_do_cadastro(con, valores), por=por,
                           agora=agora, escolha=quem if pessoas["diferente"] else None,
                           preservar_cadastro=True, preservar_nome=not editou_o_nome,
                           confirmada=confirmou, atualizar_cadastro=digitou or fixar or corrigir,
                           homonimos=homonimos, fixar_nome=fixar, corrigir_nome=corrigir, motivo=motivo,
                           eventos=eventos)
        except NfseError as erro:
            faltas = [str(erro)]
    if faltas:
        origem_devolvida = "" if herdados else origem
        veio = preenchido_pelo_cadastro(con, valores, origem_devolvida, com_nome=not nome_firme) \
            if origem_devolvida else {}
        return {"ok": False, "pergunta": False, "faltas": faltas, "pessoas": pessoas, "escolha": quem,
                "valores": valores, "origem": origem_devolvida, "veio": veio,
                "documento_firme": documento_firme, "conflito": bool(conflito),
                "conflito_tipo": tipo_do_conflito, "conflito_tipos": tipos_do_conflito, "confirmou": confirmou,
                "herdado": bool(herdados),
                "confirmou_homonimos": confirmou_homonimos}
    return {"ok": True, "escolha": quem if pessoas["diferente"] else None, "documento": valores["documento"],
            "confirmou": confirmou, "confirmou_homonimos": bool(homonimos), "eventos": eventos}


def escolher_tomador(con, recibo_id: int, escolha: str, *, por: str, agora: str,
                     cfg: Mapping[str, str] | None = None) -> dict:
    """A escolha do tomador na fila Caixa → NFS-e, enquanto não há nota viva. ESCREVE.

    Grava a pessoa inteira em `nfse_tomador_do_recibo`, mesmo incompleta: o que falta aparece
    nas pendências do recibo, que seguem a regra de `pendencias_do_tomador`. Nota emitida ou
    enviando não troca de tomador; a REJEITADA pode ser corrigida.
    """
    cfg = cfg if cfg is not None else configuracao(con)
    pessoas = pessoas_do_recibo(con, recibo_id)
    if escolha not in pessoas["candidatos"]:
        raise NfseError("Escolha o interessado ou um dos pagadores do recibo.")
    if not pessoas["diferente"]:
        raise NfseError("O pagador e o interessado são a mesma pessoa: não há o que escolher.")
    viva = _nota_viva(banco(con), recibo_id, cfg.get("nfse_ambiente"))
    if viva and viva["situacao"] in (EMITIDA, ENVIANDO):
        raise NfseError("A nota deste recibo já foi emitida ou está sendo enviada: o tomador não troca.")
    pessoa = pessoas[escolha]
    banco(con).escrever(
        """INSERT INTO nfse_tomador_do_recibo
               (recibo_id, documento, nome, escolha, atualizado_por, atualizado_em)
           VALUES (%s, %s, %s, %s, %s, %s)
           ON CONFLICT (recibo_id) DO UPDATE SET documento = excluded.documento,
               nome = excluded.nome, escolha = excluded.escolha,
               atualizado_por = excluded.atualizado_por, atualizado_em = excluded.atualizado_em""",
        (int(recibo_id), DPS.digitos(pessoa["documento"]), pessoa["nome"], escolha, por, agora))
    marcar_condicao_do_recibo(con, recibo_id, cfg)
    return {"escolha": escolha, "documento": DPS.digitos(pessoa["documento"])}


def recibo_exigira_tomador(con, lancamentos: list[Mapping[str, Any]], *,
                           emolumentos_sem_lancamento: int | None = None) -> bool:
    """O recibo que está para nascer, com estes lançamentos, exigirá o tomador da nota? Só LÊ.

    A mesma conta de `avaliar` (`base_do_recibo`): NFS-e ligada, base > 0, não gratuito, de hoje em diante
    de `nfse_inicio`. Serve para saber, ANTES de gravar o recibo, se o CPF/CNPJ digitado na tela do tomador
    pode ir ao recibo (D9): ato gratuito ou com a NFS-e desligada não aceita documento de terceiro por POST.
    """
    cfg = configuracao(con)
    if not ligada(cfg):
        return False
    if cfg.get("nfse_inicio") and datetime.now().date().isoformat() < cfg["nfse_inicio"]:
        return False
    try:
        pct = percentual_ferj(cfg)
    except NfseError:
        return False
    stub = {"id": 0, "discriminacao": json.dumps(
        {"fundos": {"emolumentos": reais(emolumentos_sem_lancamento)}}) if emolumentos_sem_lancamento else "{}"}
    base, pendencias = base_do_recibo(stub, list(lancamentos), pct)
    return not pendencias and base is not None and base > 0


def _remarcar_do_documento(con, documento: str) -> None:
    """Refaz a marca dos recibos já marcados deste CPF/CNPJ: o endereço gravado
    para um vale para todos os dele, e a marca velha não pode ficar mentindo."""
    bd = banco(con)
    cfg = configuracao(con)
    for r in bd.ler("SELECT r.id, coalesce(nullif(t.documento, ''), r.pagador_documento) AS documento "
                    "FROM cx_recibos r LEFT JOIN nfse_tomador_do_recibo t ON t.recibo_id = r.id "
                    "WHERE r.nfse_sem_condicao IS NOT NULL ORDER BY r.id"):
        if DPS.digitos(r["documento"]) == documento:
            marcar_condicao_do_recibo(con, r["id"], cfg)


def fila(con, cfg: Mapping[str, str], *, data: str | None = None,
         limite: int = 300) -> dict[str, list[dict]]:
    """A fila do balcão: o que falta dado, o que está pronto, o que ficou no meio.

    SÓ LÊ. Recibo cancelado sem nota não aparece; recibo cancelado COM nota
    emitida aparece — a nota continua valendo para o fisco até ser cancelada.
    """
    bd = banco(con)
    onde, params = ["(r.cancelado = 0 OR n.id IS NOT NULL)"], [cfg.get("nfse_ambiente")]
    if cfg.get("nfse_inicio"):
        onde.append("r.data_emissao >= %s")
        params.append(cfg["nfse_inicio"])
    if data:
        onde.append("r.data_emissao = %s")
        params.append(data)
    recibos = bd.ler(
        f"""SELECT r.* FROM cx_recibos r
              LEFT JOIN nfse_notas n ON n.recibo_id = r.id AND n.ambiente = %s
                                    AND n.situacao = 'EMITIDA'
             WHERE {' AND '.join(onde)}
             ORDER BY r.data_emissao DESC, r.id DESC LIMIT %s""",
        (*params, int(limite)))
    grupos: dict[str, list[dict]] = {"pendentes": [], "prontos": [], "enviando": [],
                                     "rejeitadas": [], "emitidas": [], "a_cancelar": []}
    for item in avaliar(bd, recibos, cfg):
        nota, cancelado = item["nota"], bool(item["recibo"].get("cancelado"))
        if nota and nota["situacao"] == EMITIDA:
            grupos["a_cancelar" if cancelado else "emitidas"].append(item)
        elif nota and nota["situacao"] == ENVIANDO:
            grupos["enviando"].append(item)
        elif nota and nota["situacao"] == REJEITADA:
            grupos["rejeitadas"].append(item)
        elif cancelado:
            continue
        elif item["gratuito"]:
            continue          # ato gratuito não é pendência: não há nota a emitir
        elif item["pendencias"]:
            grupos["pendentes"].append(item)
        else:
            grupos["prontos"].append(item)
    return grupos


def _conferir_campos_do_tomador(valores: Mapping[str, Any],
                                documento_padrao: Any = "") -> tuple[str, dict[str, str]]:
    """Lê e confere os campos do tomador. Só calcula; recusa com `NfseError`."""
    campos = {k: _curto(valores.get(k), 255) for k in CAMPOS_DO_TOMADOR}
    doc = DPS.digitos(campos["documento"] or documento_padrao)
    if not doc or cpf_cnpj.documento_valido(doc) is not True:
        raise NfseError("Informe um CPF ou CNPJ válido do tomador.")
    campos["cep"] = DPS.digitos(campos["cep"])
    campos["municipio"] = DPS.digitos(campos["municipio"])
    if campos["cep"] and len(campos["cep"]) != 8:
        raise NfseError("O CEP tem 8 dígitos.")
    if campos["municipio"] and len(campos["municipio"]) != 7:
        raise NfseError("O município é o código IBGE, de 7 dígitos.")
    return doc, campos


def _gravar_no_cadastro(bd, doc: str, campos: Mapping[str, str], *, por: str, agora: str,
                        preservar_opcionais: bool = False,
                        preservar_nome: bool = False,
                        so_completar: bool = False) -> dict[str, str]:
    """O upsert de `nfse_tomadores`, a única tabela do cadastro do tomador.

    `preservar_opcionais`: complemento e e-mail em branco NÃO apagam o que o cadastro já guarda.
    `preservar_nome`: o nome que o cadastro já tem FICA (só se completa o vazio). `so_completar`: nenhum
    campo que o cadastro já tem é sobrescrito — só os vazios se preenchem («é a mesma pessoa» não escreve
    endereço, complemento nem e-mail por cima do que existe). Sem mudança nenhuma, não grava (autor e data
    do cadastro não se mexem à toa).
    """
    endereco = {k: campos[k] for k in CAMPOS_DO_TOMADOR if k not in ("documento",)}
    opcionais = ("complemento", "email") if preservar_opcionais else ()

    def mantem_o_existente(k: str) -> bool:
        return so_completar or (k == "nome" and preservar_nome)

    def atribuicao(k: str) -> str:
        if mantem_o_existente(k):               # o que o cadastro já tem FICA; só se completa o vazio
            return f"{k} = COALESCE(NULLIF(nfse_tomadores.{k}, ''), excluded.{k})"
        if k in opcionais:                      # em branco não apaga
            return f"{k} = COALESCE(NULLIF(excluded.{k}, ''), nfse_tomadores.{k})"
        return f"{k} = excluded.{k}"
    existente = bd.um("SELECT * FROM nfse_tomadores WHERE documento = %s", (doc,))
    if existente:
        def final(k: str) -> str:
            antigo, novo = str(existente.get(k) or ""), str(endereco[k] or "")
            if mantem_o_existente(k):
                return antigo or novo
            if k in opcionais:
                return novo or antigo
            return novo
        if all(final(k) == str(existente.get(k) or "") for k in endereco):
            return endereco                      # nada mudaria: não se grava (autor e data ficam)
    bd.escrever(
        f"""INSERT INTO nfse_tomadores (documento, {', '.join(endereco)},
                   atualizado_por, atualizado_em)
            VALUES (%s, {', '.join(['%s'] * len(endereco))}, %s, %s)
            ON CONFLICT (documento) DO UPDATE SET
                {', '.join(atribuicao(k) for k in endereco)},
                atualizado_por = excluded.atualizado_por,
                atualizado_em = excluded.atualizado_em""",
        (doc, *endereco.values(), por, agora))
    return endereco


def corrigir_nome_do_cadastro(con, documento: Any, nome: Any, motivo: Any, *, por: str, agora: str) -> dict:
    """A correção PRÓPRIA do nome errado do cadastro de um CPF/CNPJ: com motivo, e quem chama audita. ESCREVE.

    É a única via que TROCA o nome de um cadastro que já tem nome (a ficha não o apaga, a confirmação «é a
    mesma pessoa» não o muda). Não aceita nome em branco nem motivo curto (o mínimo de sempre).
    """
    doc, novo, motivo = DPS.digitos(documento), str(nome or "").strip(), str(motivo or "").strip()
    if not doc or cpf_cnpj.documento_valido(doc) is not True:
        raise NfseError("Informe o CPF/CNPJ válido do cadastro a corrigir.")
    if not novo:
        raise NfseError("Informe o nome correto: o nome do cadastro não se apaga.")
    if len(motivo) < 10:
        raise NfseError("Escreva o motivo da correção do nome do cadastro (pelo menos 10 caracteres).")
    bd = banco(con)
    antigo = (bd.um("SELECT nome FROM nfse_tomadores WHERE documento = %s", (doc,)) or {}).get("nome", "")
    if not bd.um("SELECT 1 AS um FROM nfse_tomadores WHERE documento = %s", (doc,)):
        raise NfseError("Este CPF/CNPJ não tem cadastro: grave o tomador, que o cria com o nome.")
    bd.escrever("UPDATE nfse_tomadores SET nome = %s, atualizado_por = %s, atualizado_em = %s WHERE documento = %s",
                (novo, por, agora, doc))
    return {"documento": doc, "tinha_nome": bool(antigo), "motivo": motivo}


def gravar_tomador(con, recibo_id: int, valores: Mapping[str, Any], *,
                   por: str, agora: str, escolha: str | None = None,
                   preservar_cadastro: bool = False,
                   preservar_nome: bool = False,
                   confirmada: bool = False, origem: Any = None,
                   atualizar_cadastro: bool = True, origem_confere: bool = False,
                   homonimos: Iterable[str] = (), fixar_nome: bool = False,
                   corrigir_nome: bool = False, motivo: str = "",
                   eventos: list | None = None) -> DPS.Tomador:
    """Completa o tomador do recibo. ESCREVE. O teor do recibo não muda.

    O NOME DO CADASTRO: nome em branco na ficha NÃO o apaga (mantém o que o recibo/cadastro já tinham); o
    cadastro sem nome só ganha nome com `fixar_nome` (ação explícita); o nome errado só se troca com
    `corrigir_nome` e `motivo` (`corrigir_nome_do_cadastro`). `eventos` recebe o que a rota deve auditar.

    NUNCA GRAVA CONFLITO (`conflito_do_tomador`): o par (documento, nome) é de uma pessoa só, e o
    cadastro de um CPF/CNPJ não é sobrescrito com o de outro (`herdados_de_outro_cadastro`, com a
    `origem` da tela e com o CPF/CNPJ da outra pessoa do recibo). A recusa é `NfseError`, e nada é escrito.

    A tela Caixa → NFS-e chama sem `preservar_cadastro`: o que se grava ali vale inteiro, e apagar
    o complemento ou o e-mail de propósito é possível. O recibo, não: ele só acrescenta.
    """
    bd = banco(con)
    r = bd.um("SELECT id, pagador, pagador_documento FROM cx_recibos WHERE id = %s",
              (int(recibo_id),))
    if not r:
        raise NfseError("Recibo não encontrado.")
    doc, campos = _conferir_campos_do_tomador(valores, r["pagador_documento"])
    linha = bd.um("SELECT escolha, nome FROM nfse_tomador_do_recibo WHERE recibo_id = %s", (int(recibo_id),)) or {}
    pessoas = pessoas_do_recibo(con, recibo_id)
    propria = escolha or linha.get("escolha")
    if not campos["nome"]:               # nome em branco não apaga nada: vale o que já se sabia
        campos = {**campos, "nome": (linha.get("nome") or cadastro_do_tomador(con, doc).get("nome")
                                     or (pessoas.get(propria) or {}).get("nome") or r["pagador"] or "")}
    nome = campos["nome"]
    for frase in faltas_do_municipio(con, campos["municipio"]):        # D8: município que não existe não se grava
        raise NfseError(frase)
    if corrigir_nome:                    # a correção PRÓPRIA do nome do cadastro (motivo + auditoria)
        feito = corrigir_nome_do_cadastro(con, doc, nome, motivo, por=por, agora=agora)
        if eventos is not None:
            eventos.append({"acao": "NFSE_CADASTRO_NOME_CORRIGIDO", "documento": doc, "motivo": feito["motivo"]})
    # SÓ A ORIGEM DA TELA (o CPF/CNPJ de que o navegador tirou o preenchimento), com a saída
    # «o endereço é o mesmo» (`origem_confere`): o cônjuge que mora na mesma casa não fica sem saída.
    herdou = [DPS.digitos(origem)] if (DPS.digitos(origem) and DPS.digitos(origem) != doc
                                       and not origem_confere) else []
    for o in herdou:
        vindos = herdados_de_outro_cadastro(con, {**campos, "documento": doc}, o, com_nome=False)
        if vindos:
            raise NfseError("Estão na tela dados do cadastro de outro CPF/CNPJ "
                            f"({', '.join(vindos)}). Confira e corrija; nada foi gravado.")
    homonimos = set(homonimos or ())
    if confirmada:                       # confirmada «a mesma pessoa»: a nota leva o nome do dono do documento
        nome = nome_do_dono_do_documento(con, doc, pessoas) or nome
        campos = {**campos, "nome": nome}
    conflito = conflito_do_tomador(con, doc, nome, pessoas=pessoas, escolha=propria, confirmada=confirmada,
                                   homonimos=homonimos, fixar_nome=fixar_nome)
    if conflito:
        raise NfseError(conflito)
    if fixar_nome and not cadastro_do_tomador(con, doc).get("nome", "") and cadastro_do_tomador(con, doc):
        if eventos is not None:
            eventos.append({"acao": "NFSE_CADASTRO_NOME_FIXADO", "documento": doc})
    if (escolha or linha or DPS.digitos(r["pagador_documento"]) != doc
            or (nome and nome != (r["pagador"] or "")) or confirmada or homonimos):
        bd.escrever(
            """INSERT INTO nfse_tomador_do_recibo
                   (recibo_id, documento, nome, escolha, confirmada, homonimo, atualizado_por, atualizado_em)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (recibo_id) DO UPDATE SET documento = excluded.documento,
                   nome = excluded.nome,
                   escolha = coalesce(excluded.escolha, nfse_tomador_do_recibo.escolha),
                   confirmada = excluded.confirmada, homonimo = excluded.homonimo,
                   atualizado_por = excluded.atualizado_por,
                   atualizado_em = excluded.atualizado_em""",
            (int(recibo_id), doc, nome, escolha, _par_confirmado(doc, nome) if confirmada else None,
             ";".join(sorted(set(homonimos))) or None, por, agora))
    if atualizar_cadastro:
        # confirmar «é a mesma pessoa» NÃO troca o nome do cadastro
        endereco = _gravar_no_cadastro(bd, doc, campos, por=por, agora=agora,
                                       preservar_opcionais=preservar_cadastro,
                                       preservar_nome=True, so_completar=confirmada)
    else:
        endereco = {k: campos[k] for k in CAMPOS_DO_TOMADOR if k != "documento"}
    marcar_condicao_do_recibo(con, recibo_id)
    _remarcar_do_documento(con, doc)
    return DPS.Tomador(documento=doc, nome=nome or r["pagador"] or "",
                       **{k: v for k, v in endereco.items() if k != "nome"})


# ------------------------------------------- o tomador no atendimento (protocolo)
#
# O balcão informa o tomador UMA VEZ, ao salvar o protocolo (o interessado é o
# pagador do recibo que sai dele), e não depois, na fila da NFS-e. As regras
# são as de `pendencias_do_tomador` — as mesmas da emissão —, e o cadastro é o
# `nfse_tomadores` de sempre, por CPF/CNPJ.

ROTULOS_DO_TOMADOR = {"documento": "CPF/CNPJ", "nome": "nome", "cep": "CEP",
                      "municipio": "município (código IBGE)", "logradouro": "logradouro",
                      "numero": "número", "bairro": "bairro", "complemento": "complemento",
                      "email": "e-mail"}
CAMPOS_DO_ENDERECO = ("cep", "municipio", "logradouro", "numero", "bairro")


def cadastro_do_tomador(con, documento: Any) -> dict[str, str]:
    """O que o cadastro guarda para este CPF/CNPJ, ou {}. Só LÊ."""
    doc = DPS.digitos(documento)
    if not doc:
        return {}
    c = banco(con).um("SELECT * FROM nfse_tomadores WHERE documento = %s", (doc,))
    return {k: (c.get(k) or "") for k in CAMPOS_DO_TOMADOR} if c else {}


def completar_do_cadastro(con, valores: Mapping[str, Any]) -> dict[str, str]:
    """Os campos do tomador, com o que falta preenchido pelo cadastro. Só LÊ.

    O que a pessoa digitou manda; o cadastro só entra onde o campo veio em
    branco — e só no nome e no endereço: complemento e e-mail são opcionais, e
    em branco querem dizer em branco.
    """
    saida = {k: str(valores.get(k) or "").strip() for k in CAMPOS_DO_TOMADOR}
    cadastro = cadastro_do_tomador(con, saida["documento"])
    for k in ("nome",) + CAMPOS_DO_ENDERECO:
        saida[k] = saida[k] or cadastro.get(k, "")
    return saida


def _norma(k: str, v: Any) -> str:
    v = str(v or "").strip()
    return DPS.digitos(v) if k in ("cep", "municipio") else v


def preenchido_pelo_cadastro(con, valores: Mapping[str, Any], origem: Any, *,
                             com_nome: bool = True) -> dict[str, str]:
    """Dos campos da tela, os que ainda são iguais ao cadastro do CPF/CNPJ `origem`. Só LÊ.

    É o que o preenchimento automático pôs e ninguém mexeu: o navegador o limpa ao
    trocar o documento, e a tela devolvida pelo servidor o recebe de volta para
    continuar limpando. `com_nome=False` na ficha, onde o nome é o do protocolo.
    """
    cad = cadastro_do_tomador(con, origem)
    campos = (("nome",) if com_nome else ()) + CAMPOS_DO_ENDERECO + ("complemento", "email")
    return {k: str(valores.get(k) or "").strip() for k in campos
            if _norma(k, valores.get(k)) and _norma(k, valores.get(k)) == _norma(k, cad.get(k))}


def herdados_de_outro_cadastro(con, valores: Mapping[str, Any], origem: Any, *,
                               com_nome: bool = True) -> list[str]:
    """Os campos que a tela preencheu pelo cadastro de OUTRO CPF/CNPJ e ficaram. Só LÊ.

    `origem` é o CPF/CNPJ de que o navegador tirou o preenchimento automático. Se o
    documento foi trocado depois e o endereço (ou o nome) do cadastro antigo seguiu
    na tela, gravar daria ao novo CPF/CNPJ o endereço de outra pessoa. O navegador
    limpa esses campos ao trocar o documento; isto é a rede de proteção do servidor.
    Valor igual ao que o cadastro do documento novo já guarda não conta.
    """
    antigo, doc = DPS.digitos(origem), DPS.digitos(valores.get("documento"))
    if not antigo or antigo == doc:
        return []
    de_agora = cadastro_do_tomador(con, doc)
    iguais = [k for k in preenchido_pelo_cadastro(con, valores, antigo, com_nome=com_nome)
              if _norma(k, valores.get(k)) != _norma(k, de_agora.get(k))]
    # PROVA DE HERANÇA: o logradouro E o número copiados, ou o nome (onde ele vem do cadastro). Município
    # e CEP iguais, sozinhos, não provam nada (a mesma cidade, o mesmo bairro): não barram.
    prova = ("logradouro" in iguais and "numero" in iguais) or (com_nome and "nome" in iguais)
    return [ROTULOS_DO_TOMADOR[k] for k in iguais] if prova else []


def mudou_o_tomador(con, valores: Mapping[str, Any], documento_antigo: Any) -> bool:
    """O CPF/CNPJ mudou, ou o endereço digitado difere do que o cadastro já guardava? Só LÊ.

    A ficha antiga só ganha a regra da nota quando se mexe nela: o endereço que
    veio do cadastro (mesmo incompleto) não é «mexer», e trocar só o telefone salva.
    """
    if DPS.digitos(valores.get("documento")) != DPS.digitos(documento_antigo):
        return True
    cad = cadastro_do_tomador(con, documento_antigo)
    return any(_norma(k, valores.get(k)) != _norma(k, cad.get(k))
               for k in CAMPOS_DO_ENDERECO + ("complemento",))


# --------------------------------------------- município por nome (só com `ib_municipios`)

def municipios_carregados(con) -> bool:
    """A tabela do IBGE tem linhas? Só a carga do acervo a popula; sem ela, a tela é a de sempre."""
    bd = banco(con)
    return bd.tem_tabela("ib_municipios") and bd.um("SELECT 1 AS um FROM ib_municipios LIMIT 1") is not None


def buscar_municipios(con, termo: Any = "", codigo: Any = "", limite: int = 15) -> list[dict]:
    """Municípios por nome (e UF, se vier no fim: «são luís ma», «sao luis/MA»), ou pelo código. Só LÊ.

    Sem a tabela povoada devolve []. O nome é comparado pela mesma normalização de
    quem grava (`ibge_schema.normalizar_nome`: sem acento e em minúscula).
    """
    if not municipios_carregados(con):
        return []
    bd = banco(con)
    cod = DPS.digitos(codigo)
    if cod:
        linhas = bd.ler("SELECT codigo_ibge, nome, uf FROM ib_municipios WHERE codigo_ibge = %s",
                        (int(cod),)) if len(cod) == 7 else []
    else:
        palavras = IB.normalizar_nome(str(termo or "").replace("/", " ").replace("-", " ")).split()

        def procurar(nome: str, uf: str) -> list:
            if len(nome) < 2:
                return []
            return bd.ler(
                """SELECT codigo_ibge, nome, uf FROM ib_municipios
                    WHERE nome_norm LIKE %s AND (%s = '' OR uf = %s)
                    ORDER BY (nome_norm = %s) DESC, nome_norm, uf LIMIT %s""",
                (nome.replace("%", "").replace("_", "") + "%", uf, uf, nome, int(limite)))
        linhas = []
        # a última palavra de duas letras pode ser a UF («são luís ma») ou o começo do nome
        # («são lu»): vale como UF se a tabela a tem e acha algo; senão, é parte do nome.
        if len(palavras) > 1 and len(palavras[-1]) == 2:
            linhas = procurar(" ".join(palavras[:-1]), palavras[-1].upper())
        if not linhas:
            linhas = procurar(" ".join(palavras), "")
    return [{"codigo": str(int(l["codigo_ibge"])), "nome": l["nome"], "uf": l["uf"]} for l in linhas]


def faltas_do_tomador_do_protocolo(con, valores: Mapping[str, Any],
                                   cfg: Mapping[str, str] | None = None) -> list[str]:
    """O que impede o protocolo de ser salvo por causa da nota, ou [] se está em ordem. Só LÊ.

    Com a emissão desligada devolve [] — não há nota a exigir. As frases são as de
    `pendencias_do_tomador` (CPF/CNPJ com dígito, nome, endereço), e a última
    diz, campo a campo, o que preencher.
    """
    cfg = cfg if cfg is not None else configuracao(con)
    if not ligada(cfg):
        return []
    v = completar_do_cadastro(con, valores)
    doc = DPS.digitos(v["documento"])
    tomador = DPS.Tomador(documento=doc, nome=v["nome"],
                          **{k: v[k] for k in CAMPOS_DO_TOMADOR
                             if k not in ("documento", "nome")})
    frases = pendencias_do_tomador(tomador, cfg)
    if not frases and tomador.tem_endereco:
        frases = faltas_do_municipio(con, tomador.municipio)           # município que não existe
    if not frases:
        return []
    faltam = []
    if not doc or cpf_cnpj.documento_valido(doc) is not True:
        faltam.append("documento")
    if not v["nome"]:
        faltam.append("nome")
    if str(cfg.get("nfse_exige_endereco") or "1") == "1":
        faltam += [k for k in CAMPOS_DO_ENDERECO
                   if not (DPS.digitos(v[k]) if k in ("cep", "municipio") else v[k])]
    if faltam:
        frases.append("Preencha: " + ", ".join(ROTULOS_DO_TOMADOR[k] for k in faltam) + ".")
    return frases


def gravar_tomador_do_protocolo(con, valores: Mapping[str, Any], *,
                                por: str, agora: str) -> DPS.Tomador:
    """Grava o tomador do protocolo no cadastro `nfse_tomadores`. ESCREVE.

    Chamada depois de `faltas_do_tomador_do_protocolo` dar []. Nenhum recibo é
    tocado, exceto a MARCA «sem condição» dos que já a tinham e são deste
    CPF/CNPJ (`_remarcar_do_documento`): o teor e o hash não mudam.
    """
    doc, campos = _conferir_campos_do_tomador(completar_do_cadastro(con, valores))
    # o protocolo nunca troca o nome que o cadastro já tem para o CPF/CNPJ (só completa o que falta)
    endereco = _gravar_no_cadastro(banco(con), doc, campos, por=por, agora=agora,
                                   preservar_opcionais=True, preservar_nome=True)
    _remarcar_do_documento(con, doc)
    return DPS.Tomador(documento=doc, **endereco)


# ------------------------------------------------------------ a emissão

def _prestador(cfg: Mapping[str, str]) -> DPS.Prestador:
    return DPS.Prestador(documento=cfg["nfse_prestador_documento"],
                         inscricao_municipal=cfg.get("nfse_inscricao_municipal") or "",
                         municipio=cfg["nfse_municipio"],
                         optante_simples=cfg.get("nfse_optante_simples") or "1",
                         regime_especial=cfg.get("nfse_regime_especial") or "4")


def _evento(bd, nota_id: int, operacao: str, resultado: str, mensagem: str,
            usuario: str, quando: str) -> None:
    bd.escrever(
        """INSERT INTO nfse_eventos (nota_id, quando, operacao, resultado, mensagem, usuario)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (int(nota_id), quando, operacao, resultado, _curto(mensagem), usuario or ""))


def _data_do_recibo(recibo: Mapping) -> Any:
    """A data do recibo, que é a competência da nota (27/10/2026). Só calcula.
    Data que não se lê devolve None — e a DPS fica com a data da emissão."""
    from datetime import date
    try:
        return date.fromisoformat(str(recibo.get("data_emissao") or "")[:10])
    except ValueError:
        return None


def preparar(con, recibo_id: int, *, cfg: Mapping[str, str],
             certificado: DPS.CertificadoA1, usuario: str,
             agora: datetime | None = None) -> dict:
    """Numera, monta, assina e grava a DPS do recibo como ENVIANDO. ESCREVE.

    Devolve a nota a enviar. Nota EMITIDA volta como está (nada a fazer);
    ENVIANDO volta com o MESMO XML (é o reenvio); REJEITADA é remontada com o
    MESMO número, porque o dado pode ter sido corrigido e a DPS recusada não
    virou nota.

    A TRAVA DO NÚMERO VEM ANTES DA LINHA DO RECIBO (a ordem do `renumerar`):
    dois recibos emitidos juntos não pegam o mesmo número, e dois cliques no
    mesmo recibo não criam duas notas — o segundo espera e acha a do primeiro.
    """
    if not ligada(cfg):
        raise NfseError("A emissão de NFS-e está desligada. O ADMIN a liga no Gestor → NFS-e.")
    bd = banco(con)
    quando = agora or _agora()
    bd.travar("nfse_notas.numero_dps")
    bd._escrita()
    r = bd.um("SELECT * FROM cx_recibos WHERE id = %s FOR UPDATE", (int(recibo_id),))
    if not r:
        raise NfseError("Recibo não encontrado.")
    nota = _nota_viva(bd, recibo_id, cfg["nfse_ambiente"], prender=True)
    if nota and nota["situacao"] in (EMITIDA, ENVIANDO):
        return nota
    item = avaliar(bd, [r], cfg)[0]
    if item["pendencias"]:
        raise Pendente(item["pendencias"])
    serie = DPS.digitos(cfg.get("nfse_serie")) or "1"
    if nota:
        numero = int(nota["numero_dps"])
        serie = nota["serie"]
    else:
        numero = int(bd.valor(
            "SELECT COALESCE(max(numero_dps), 0) AS n FROM nfse_notas "
            "WHERE ambiente = %s AND serie = %s",
            (cfg["nfse_ambiente"], serie)) or 0) + 1
    servico = DPS.Servico(codigo_tributacao=cfg["nfse_codigo_tributacao"],
                          codigo_municipal=cfg.get("nfse_codigo_municipal") or "",
                          descricao=descricao_do_servico(r, item["base"]),
                          valor_centavos=item["base"], aliquota=aliquota_para_a_dps(cfg),
                          codigo_nbs=cfg.get("nfse_codigo_nbs") or "")
    prestador = _prestador(cfg)
    try:
        xml = DPS.assinar(DPS.montar_dps(
            ambiente=cfg["nfse_ambiente"], emitida_em=quando, serie=serie, numero=numero,
            prestador=prestador, tomador=item["tomador"], servico=servico,
            ibscbs=_ibscbs(cfg), competencia=_data_do_recibo(r)), certificado)
    except DPS.DpsError as erro:
        raise NfseError(str(erro)) from erro
    # CONFERIR O QUE VAI SAIR ANTES DE SAIR: certificado trocado pela metade
    # (chave de um, certificado de outro) assina sem erro e é recusado lá.
    if not DPS.conferir_assinatura(xml):
        raise NfseError("A assinatura da DPS não confere com o certificado gravado. "
                        "Grave o certificado A1 de novo no Gestor.")
    id_dps = DPS.id_da_dps(prestador.municipio, prestador.documento, serie, numero)
    valores = (cfg["nfse_provedor"], cfg["nfse_ambiente"], serie, numero, id_dps,
               item["tomador"].documento, item["tomador"].nome, item["base"],
               DPS.aliquota_decimal(cfg.get("nfse_aliquota")), item["iss"],
               xml.decode("utf-8"))
    if nota:
        bd.escrever(
            """UPDATE nfse_notas SET provedor = %s, ambiente = %s, serie = %s,
                      numero_dps = %s, id_dps = %s, tomador_documento = %s,
                      tomador_nome = %s, valor_servico = %s, aliquota = %s,
                      valor_iss = %s, xml_dps = %s, situacao = 'ENVIANDO',
                      mensagem = '', tentativas = 0
                WHERE id = %s""", (*valores, int(nota["id"])))
        nota_id = int(nota["id"])
    else:
        nota_id = int(bd.escrever(
            """INSERT INTO nfse_notas (provedor, ambiente, serie, numero_dps, id_dps,
                   tomador_documento, tomador_nome, valor_servico, aliquota, valor_iss,
                   xml_dps, recibo_id, situacao, criado_em, criado_por)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'ENVIANDO', %s, %s)
               RETURNING id""",
            (*valores, int(recibo_id), _carimbo(quando), usuario or ""))[0]["id"])
    _evento(bd, nota_id, "PREPARAR", "ok", f"DPS {serie}/{numero}", usuario, _carimbo(quando))
    return bd.um("SELECT * FROM nfse_notas WHERE id = %s", (nota_id,))


def _registrar(db, nota_id: int, *, operacao: str, resultado: str, mensagem: str,
               usuario: str, emitida: PROV.Emitida | None = None,
               situacao: str | None = None, visto: Mapping[str, Any] | None = None) -> dict:
    """Grava o que o emissor respondeu, numa transação curta. ESCREVE.

    `visto` é a nota como o CANCELAMENTO a leu, antes da rede. Entre aquela
    leitura e esta trava, um reenvio (outro clique, o lote do dia) pode ter
    feito a DPS virar nota: cancelar só aqui o que é NFS-e válida na Sefin
    seria imposto declarado sem registro na casa. Por isso o cancelamento só
    grava se, sob o `FOR UPDATE`, a nota ainda está como foi vista.
    """
    quando = _carimbo(_agora())
    conflito = ""
    with db.transaction() as con:
        bd = banco(con)
        bd._escrita()
        nota = bd.um("SELECT * FROM nfse_notas WHERE id = %s FOR UPDATE", (int(nota_id),))
        if nota is None:
            raise NfseError("Nota não encontrada.")
        if situacao == CANCELADA and visto is not None:
            if nota["situacao"] == CANCELADA:
                # Outro clique já cancelou: o segundo só fica no rastro.
                _evento(bd, nota_id, operacao, resultado, mensagem, usuario, quando)
                return nota
            if ((nota["situacao"], nota["chave"], nota["tentativas"])
                    != (visto["situacao"], visto["chave"], visto["tentativas"])):
                raise NfseError(
                    f"A nota mudou enquanto o cancelamento era pedido (agora está "
                    f"«{SITUACOES.get(nota['situacao'], nota['situacao'])}»). Confira a "
                    f"nota e peça o cancelamento de novo.")
        if nota["situacao"] == EMITIDA and emitida is None and situacao != CANCELADA:
            # Outro clique já gravou a nota: a resposta atrasada não a desfaz.
            _evento(bd, nota_id, operacao, resultado, mensagem, usuario, quando)
            return nota
        if (emitida is not None and nota["situacao"] == CANCELADA
                and bd.um("""SELECT id FROM nfse_notas
                              WHERE recibo_id = %s AND ambiente = %s AND id <> %s
                                AND situacao <> 'CANCELADA'
                              ORDER BY id LIMIT 1""",
                          (int(nota["recibo_id"]), nota["ambiente"], int(nota_id)))):
            # A DPS virou nota DEPOIS de cancelada aqui, e o recibo já ganhou
            # outra nota viva: as duas não cabem no índice de uma viva por
            # recibo. A chave fica no rastro da nota, e o balcão é avisado de
            # que há NFS-e válida a cancelar direto no emissor.
            conflito = (f"A DPS {nota['serie']}/{nota['numero_dps']} virou a NFS-e de chave "
                        f"{emitida.chave} depois de cancelada aqui, e o recibo já tem outra "
                        f"nota. Cancele essa chave direto no emissor nacional.")
            _evento(bd, nota_id, operacao, "alerta", conflito, usuario, quando)
        elif emitida is not None:
            bd.escrever(
                """UPDATE nfse_notas SET situacao = 'EMITIDA', chave = %s, numero_nfse = %s,
                          xml_nfse = COALESCE(NULLIF(%s, ''), xml_nfse), mensagem = %s,
                          emitida_em = COALESCE(emitida_em, %s), enviado_em = %s,
                          tentativas = tentativas + 1
                    WHERE id = %s""",
                (emitida.chave, emitida.numero or None, emitida.xml, _curto(mensagem),
                 quando, quando, int(nota_id)))
            # SÓ A NOTA DE PRODUÇÃO VAI AO RECIBO: a da homologação não tem
            # valor fiscal, e número de teste gravado no recibo ficaria lá
            # depois da virada, dizendo que há nota onde não há.
            if nota["ambiente"] == "producao":
                bd.escrever(
                    "UPDATE cx_recibos SET nfse_numero = %s, nfse_chave = %s WHERE id = %s",
                    (emitida.numero or None, emitida.chave, int(nota["recibo_id"])))
        elif situacao == CANCELADA:
            bd.escrever(
                """UPDATE nfse_notas SET situacao = 'CANCELADA', cancelada_em = %s,
                          cancelada_por = %s, motivo_cancelamento = %s
                    WHERE id = %s""", (quando, usuario or "", _curto(mensagem), int(nota_id)))
            bd.escrever("UPDATE cx_recibos SET nfse_numero = NULL, nfse_chave = NULL "
                        "WHERE id = %s AND nfse_chave = %s",
                        (int(nota["recibo_id"]), nota["chave"]))
        else:
            bd.escrever(
                """UPDATE nfse_notas SET situacao = %s, mensagem = %s, enviado_em = %s,
                          tentativas = tentativas + 1
                    WHERE id = %s""",
                (situacao or nota["situacao"], _curto(mensagem), quando, int(nota_id)))
        if not conflito:
            _evento(bd, nota_id, operacao, resultado, mensagem, usuario, quando)
            return bd.um("SELECT * FROM nfse_notas WHERE id = %s", (int(nota_id),))
    raise NfseError(conflito)


def _mesmo_ambiente(nota: Mapping[str, Any], provedor) -> None:
    """DPS da homologação não vai à produção, nem o contrário."""
    if getattr(provedor, "ambiente", nota["ambiente"]) != nota["ambiente"]:
        raise NfseError(f"Esta DPS é do ambiente «{nota['ambiente']}», e o emissor "
                        f"configurado é o de «{provedor.ambiente}». Volte o ambiente no "
                        f"Gestor para tratar dela.")


def _tomador_da_sefin(xml: str) -> tuple[str, str] | None:
    """(documento, nome) do tomador no XML que a Sefin guarda, ou None se não se lê. Só calcula."""
    toma = re.search(r"<toma>(.*?)</toma>", xml or "", re.S)
    if not toma:
        return None
    doc = re.search(r"<(?:CPF|CNPJ)>(\d+)</", toma.group(1))
    nome = re.search(r"<xNome>(.*?)</xNome>", toma.group(1), re.S)
    return (doc.group(1) if doc else "", html.unescape(nome.group(1)).strip() if nome else "")


def _recuperar_pela_chave(db, nota_id: int, provedor, chave: str, frase: str, usuario: str) -> dict:
    """A DPS já virou nota na Sefin: grava a chave. E MOSTRA o tomador que está lá, se difere do da casa. ESCREVE."""
    try:
        emitida = provedor.consultar(chave)
    except PROV.ProvedorError:
        emitida = PROV.Emitida(chave=chave)
    final = _registrar(db, nota_id, operacao="EMITIR", resultado="ok", mensagem=frase,
                       usuario=usuario, emitida=emitida)
    na_sefin = _tomador_da_sefin(emitida.xml)
    if na_sefin and (DPS.digitos(na_sefin[0]), _nome_normal(na_sefin[1])) != (
            DPS.digitos(final["tomador_documento"]), _nome_normal(final["tomador_nome"])):
        aviso = (f"O tomador na Sefin é «{na_sefin[1]}» ({mascarar_documento(na_sefin[0])}) e difere do que a "
                 f"casa tinha («{final['tomador_nome']}»). A nota vale com o da Sefin.")
        with db.transaction() as con:
            bd = banco(con)
            bd.escrever("UPDATE nfse_notas SET tomador_documento = %s, tomador_nome = %s, mensagem = %s "
                        "WHERE id = %s", (na_sefin[0], na_sefin[1], _curto(frase + " " + aviso), int(nota_id)))
            _evento(bd, nota_id, "EMITIR", "alerta", aviso, usuario, _carimbo(_agora()))
        final = nota_por_id(db, nota_id)
    return final


def nota_por_id(db, nota_id: int) -> dict:
    with db.connect() as con:
        return banco(con).um("SELECT * FROM nfse_notas WHERE id = %s", (int(nota_id),))


def enviar(db, nota_id: int, provedor, *, usuario: str) -> dict:
    """Manda a DPS ao emissor e grava a resposta. **Fora de transação.**

    Se a DPS já saiu uma vez (`tentativas > 0`), pergunta antes se ela virou
    nota: é o que torna o reenvio seguro mesmo quando o código de duplicidade
    da Sefin mudar.
    """
    with db.connect() as con:
        nota = banco(con).um("SELECT * FROM nfse_notas WHERE id = %s", (int(nota_id),))
    if not nota:
        raise NfseError("Nota não encontrada.")
    if nota["situacao"] != ENVIANDO:
        return nota
    _mesmo_ambiente(nota, provedor)
    # A INVARIANTE TAMBÉM NO REENVIO: a DPS guardada leva (documento, nome); se eles são de pessoas
    # diferentes, ela não SAI de novo. Mas a Sefin pode ter aceitado a DPS antes da queda: por isso a
    # consulta pela chave vem PRIMEIRO, e só o envio novo é barrado — a nota fica REJEITADA (corrigível,
    # com o mesmo número de DPS), e não presa em ENVIANDO.
    # UM CRITÉRIO SÓ, o da fila (`avaliar`): sem laço entre o que a fila aceita e o que o envio recusa. Conflito
    # no tomador, ou o tomador da DPS guardada que já não é o do recibo (o nome do cadastro foi corrigido, a
    # escolha mudou): barra o envio novo; a nota REJEITADA é refeita (preparar) com o tomador de agora.
    with db.connect() as con:
        item = avaliar_recibo(con, int(nota["recibo_id"]), configuracao(con))
    conflito = ""
    if item and not item["gratuito"]:
        conflito = item["conflito"]
        if not conflito and (DPS.digitos(item["tomador"].documento), _nome_normal(item["tomador"].nome)) != (
                DPS.digitos(nota["tomador_documento"]), _nome_normal(nota["tomador_nome"])):
            conflito = ("o tomador desta DPS («" + str(nota["tomador_nome"]) + "») já não é o do recibo («"
                        + item["tomador"].nome + "»): ela será refeita com o tomador de agora.")

    def _pela_chave(chave: str, frase: str) -> dict:
        return _recuperar_pela_chave(db, nota_id, provedor, chave, frase, usuario)

    try:
        # A SEFIN SE CONSULTA ANTES DE BARRAR (e do reenvio): a queda pode ter vindo DEPOIS do aceite, com
        # `tentativas` ainda 0 — barrar sem perguntar deixaria a nota valendo lá e a casa tentando outra.
        if int(nota["tentativas"] or 0) > 0 or conflito:
            try:
                chave = provedor.consultar_dps(nota["id_dps"])
            except PROV.ProvedorError as erro:
                if not conflito:
                    raise
                # a Sefin não disse se a DPS existe: a nota fica em ENVIANDO (nada novo sai, nada se rejeita)
                return _registrar(db, nota_id, operacao="EMITIR", resultado="indisponivel",
                                  mensagem=f"Conflito no tomador e a Sefin não respondeu se a DPS existe ({erro}): "
                                           "tente de novo.", usuario=usuario, situacao=ENVIANDO)
            if chave:
                return _pela_chave(chave, "A DPS já tinha virado nota: chave recuperada.")
        if conflito:       # a Sefin disse, com certeza (404), que não existe: só aqui a nota é barrada e corrigível
            return _registrar(db, nota_id, operacao="EMITIR", resultado="bloqueada",
                              mensagem="DPS não enviada, conflito no tomador: " + conflito,
                              usuario=usuario, situacao=REJEITADA)
        emitida = provedor.emitir(nota["xml_dps"].encode("utf-8"))
    except PROV.Recusa as recusa:
        if recusa.ja_emitida:
            try:
                chave = provedor.consultar_dps(nota["id_dps"])
            except PROV.ProvedorError:
                chave = None
            if chave:
                return _pela_chave(chave, "A DPS já tinha virado nota: chave recuperada.")
        return _registrar(db, nota_id, operacao="EMITIR", resultado="recusa",
                          mensagem=str(recusa), usuario=usuario, situacao=REJEITADA)
    except PROV.Indisponivel as erro:
        return _registrar(db, nota_id, operacao="EMITIR", resultado="indisponivel",
                          mensagem=str(erro), usuario=usuario, situacao=ENVIANDO)
    frase = "; ".join(emitida.alertas) if emitida.alertas else ""
    return _registrar(db, nota_id, operacao="EMITIR", resultado="ok", mensagem=frase,
                      usuario=usuario, emitida=emitida)


def emitir(db, recibo_id: int, *, provedor, certificado: DPS.CertificadoA1,
           cfg: Mapping[str, str], usuario: str, agora: datetime | None = None) -> dict:
    """Do recibo à nota: prepara (com trava) e envia (sem trava)."""
    with db.transaction() as con:
        nota = preparar(con, recibo_id, cfg=cfg, certificado=certificado,
                        usuario=usuario, agora=agora)
    if nota["situacao"] == EMITIDA:
        return nota
    return enviar(db, int(nota["id"]), provedor, usuario=usuario)


def emitir_lote(db, data: str, *, provedor, certificado: DPS.CertificadoA1,
                cfg: Mapping[str, str], usuario: str) -> dict[str, int]:
    """A emissão do dia, um recibo por vez. Um que falha não para os outros."""
    with db.connect() as con:
        grupos = fila(con, cfg, data=data, limite=1000)              # UMA leitura da fila para o lote todo
    ids = [int(i["recibo"]["id"]) for i in grupos["prontos"] + grupos["enviando"]]
    # o lote PULA o recibo cujo tomador está em conflito (fica pendente, com o motivo) e conta quantos
    contagem = {"emitidas": 0, "recusadas": 0, "na_fila": 0, "pendentes": 0,
                "em_conflito": sum(1 for i in grupos["pendentes"] if i["conflito"])}
    for rid in ids:
        try:
            nota = emitir(db, rid, provedor=provedor, certificado=certificado,
                          cfg=cfg, usuario=usuario)
        except NfseError:
            # A pendência que apareceu entre a lista e a vez dele (alguém
            # mexeu no recibo) espera o balcão; o lote segue com os outros.
            contagem["pendentes"] += 1
            continue
        chave = {EMITIDA: "emitidas", REJEITADA: "recusadas"}.get(nota["situacao"], "na_fila")
        contagem[chave] += 1
    return contagem


def nota(con, nota_id: int) -> dict | None:
    return banco(con).um("SELECT * FROM nfse_notas WHERE id = %s", (int(nota_id),))


def eventos(con, nota_id: int) -> list[dict]:
    return banco(con).ler(
        "SELECT * FROM nfse_eventos WHERE nota_id = %s ORDER BY id", (int(nota_id),))


def notas_do_recibo(con, recibo_id: int) -> list[dict]:
    return banco(con).ler(
        "SELECT * FROM nfse_notas WHERE recibo_id = %s ORDER BY id", (int(recibo_id),))


def cancelar(db, nota_id: int, *, provedor, certificado: DPS.CertificadoA1,
             cfg: Mapping[str, str], motivo: str, justificativa: str,
             usuario: str, agora: datetime | None = None) -> dict:
    """Pede o cancelamento ao emissor e, se aceito, marca a nota. Sem trava na rede.

    Nota REJEITADA ou ENVIANDO sem chave nunca virou NFS-e: cancela-se só
    aqui, sem evento ao emissor — e só depois de perguntar se a DPS virou nota.
    A nota lida aqui vai ao `_registrar` como `visto`: se ela mudou durante a
    rede, o cancelamento não grava.
    """
    with db.connect() as con:
        n = nota(con, nota_id)
    if not n or n["situacao"] == CANCELADA:
        raise NfseError("Nota não encontrada ou já cancelada.")
    _mesmo_ambiente(n, provedor)
    quando = agora or _agora()
    rotulo = DPS.MOTIVOS_DE_CANCELAMENTO.get(motivo, "")
    if motivo not in DPS.MOTIVOS_DE_CANCELAMENTO:
        raise NfseError("Escolha o motivo do cancelamento.")
    if n["situacao"] != EMITIDA:
        try:
            chave = (provedor.consultar_dps(n["id_dps"])
                     if n["situacao"] in (ENVIANDO, REJEITADA) else None)
        except PROV.ProvedorError as erro:
            raise NfseError(f"Não consegui perguntar ao emissor se a DPS virou nota "
                            f"({erro}). Tente de novo.") from erro
        if chave:
            if n["situacao"] == REJEITADA:        # rejeitada aqui, mas a Sefin a aceitou: grava a chave já
                _recuperar_pela_chave(db, nota_id, provedor, chave,
                                      "A DPS já tinha virado nota: chave recuperada.", usuario)
            raise NfseError("Esta DPS virou nota no emissor" + (" (a chave foi recuperada)"
                            if n["situacao"] == REJEITADA else ". Reenvie para gravar a chave") +
                            ", e depois cancele a nota.")
        return _registrar(db, nota_id, operacao="CANCELAR", resultado="ok",
                          mensagem=f"{rotulo}: {justificativa}", usuario=usuario,
                          situacao=CANCELADA, visto=n)
    try:
        evento = DPS.assinar(DPS.montar_cancelamento(
            ambiente=n["ambiente"], quando=quando,
            autor=cfg["nfse_prestador_documento"], chave=n["chave"], motivo=motivo,
            justificativa=justificativa), certificado)
    except DPS.DpsError as erro:
        raise NfseError(str(erro)) from erro
    try:
        provedor.cancelar(n["chave"], evento)
    except PROV.ProvedorError as erro:
        _registrar(db, nota_id, operacao="CANCELAR",
                   resultado="recusa" if isinstance(erro, PROV.Recusa) else "indisponivel",
                   mensagem=str(erro), usuario=usuario)
        raise NfseError(f"O emissor não cancelou: {erro}") from erro
    return _registrar(db, nota_id, operacao="CANCELAR", resultado="ok",
                      mensagem=f"{rotulo}: {justificativa}", usuario=usuario,
                      situacao=CANCELADA, visto=n)


def nomes_de_municipio(con):
    """`codigo IBGE -> (nome, UF)` de `ib_municipios`, para o DANFSe. Só LÊ."""
    bd = banco(con)

    def nome(codigo: str) -> tuple[str, str]:
        if not DPS.digitos(codigo):
            return "", ""
        try:
            r = bd.um("SELECT nome, uf FROM ib_municipios WHERE codigo_ibge = %s",
                      (int(DPS.digitos(codigo)),))
        except Exception:      # instalação sem a tabela do IBGE: o código fica
            return "", ""
        return (r["nome"], r["uf"]) if r else ("", "")
    return nome


def danfse(db, nota_id: int, *, usuario: str, provedor=None,
           formato: str = "pdf") -> bytes | str:
    """O DANFSe v2.0 da nota, montado aqui do XML dela (NT 008/2026). Não guarda o PDF.

    CORREÇÃO DE 24/10/2026: até aqui o PDF vinha do ADN e ficava guardado em
    `nfse_notas.danfse`. A NT SE/CGNFS-e 008/2026 suspendeu aquela API em
    1º/07/2026 e passou o DANFSe ao sistema emissor. Ele sai agora do XML da
    nota, a cada pedido — e por isso a nota cancelada sai com a marca
    «CANCELADA», o que o PDF guardado antes do cancelamento não teria. A
    coluna `danfse` fica (dado já gravado é dado), mas não é mais lida.

    Sem o XML gravado e com o `provedor` à mão, a nota é consultada na Sefin
    pela chave e o XML fica gravado — é a única ida à rede daqui.
    """
    import nfse_danfse as DAN
    with db.connect() as con:
        n = nota(con, nota_id)
    if not n or not n["chave"]:
        raise NfseError("Esta nota ainda não tem chave: não há DANFSe.")
    xml = n.get("xml_nfse") or ""
    if not xml:
        if provedor is None:
            raise NfseError("O XML desta NFS-e não está gravado. Consulte a nota no "
                            "emissor (ADMIN) para gravá-lo e imprimir o DANFSe.")
        _mesmo_ambiente(n, provedor)
        try:
            xml = provedor.consultar(n["chave"]).xml
        except PROV.ProvedorError as erro:
            raise NfseError(f"Não consegui trazer o XML da nota do emissor: {erro}") from erro
        if not xml:
            raise NfseError("O emissor não devolveu o XML desta NFS-e.")
        with db.transaction() as con:
            bd = banco(con)
            bd.escrever("UPDATE nfse_notas SET xml_nfse = %s WHERE id = %s "
                        "AND xml_nfse IS NULL", (xml, int(nota_id)))
            _evento(bd, nota_id, "CONSULTAR", "ok", "XML da nota gravado para o DANFSe",
                    usuario, _carimbo(_agora()))
    with db.connect() as con:
        municipios = nomes_de_municipio(con)
        try:
            if formato == "html":
                return DAN.html_da_nota(xml, cancelada=n["situacao"] == CANCELADA,
                                        nome_do_municipio=municipios)
            return DAN.pdf_da_nota(xml, cancelada=n["situacao"] == CANCELADA,
                                   nome_do_municipio=municipios,
                                   nome=f"danfse-{n.get('numero_nfse') or nota_id}",
                                   get_setting=getattr(db, "get_setting", None))
        except DAN.DanfseError as erro:
            raise NfseError(str(erro)) from erro


def provedor_da_casa(cfg: Mapping[str, str], certificado: DPS.CertificadoA1):
    """O provedor configurado, falando pelo HTTPS com o A1 da casa."""
    try:
        transporte = PROV.transporte_https(certificado)
        return PROV.provedor(cfg["nfse_provedor"], cfg["nfse_ambiente"], transporte)
    except PROV.ProvedorError as erro:
        raise NfseError(str(erro)) from erro
    except (OSError, ValueError) as erro:
        # O nome do erro, e não a mensagem: a do `ssl` traz o caminho da chave.
        raise NfseError(f"Não consegui preparar a conexão segura com o certificado "
                        f"A1 ({type(erro).__name__}).") from erro


# ------------------------------------------- os parâmetros do município no emissor

CHAVE_DOS_PARAMETROS = "nfse_parametros_municipais"


def conferir_no_emissor(provedor, cfg: Mapping[str, str], *,
                        agora: datetime | None = None) -> dict:
    """Pergunta ao emissor o convênio, o serviço e o contribuinte. NÃO GRAVA.

    Devolve o que veio, como veio: a forma do corpo dessas respostas não está
    no manual do contribuinte, e ler nelas um «ativo» por palpite seria a
    máquina decidindo a alíquota da nota. Quem lê e marca o convênio é o
    ADMIN, na tela.
    """
    mun = DPS.digitos(cfg.get("nfse_municipio"))
    if len(mun) != 7:
        raise NfseError("Informe o código IBGE do município antes de consultar.")
    perguntas = {
        "convenio": lambda: provedor.convenio(mun),
        "servico": lambda: provedor.parametros_do_servico(
            mun, cfg.get("nfse_codigo_tributacao") or ""),
        "contribuinte": lambda: provedor.parametros_do_contribuinte(
            mun, cfg.get("nfse_prestador_documento") or ""),
    }
    respostas: dict[str, Any] = {}
    for nome, pergunta in perguntas.items():
        try:
            respostas[nome] = pergunta()
        except PROV.ProvedorError as erro:
            respostas[nome] = {"erro": str(erro)}
    return {"consultado_em": _carimbo(agora or _agora()), "ambiente": cfg.get("nfse_ambiente"),
            "municipio": mun, "respostas": respostas}


def gravar_parametros(con, consulta: Mapping[str, Any]) -> None:
    """Guarda a última consulta, para a tela e o relatório. ESCREVE em `settings`."""
    banco(con).escrever(
        "INSERT INTO settings (key, value) VALUES (%s, %s) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (CHAVE_DOS_PARAMETROS, json.dumps(consulta, ensure_ascii=False)))


def parametros_gravados(con) -> dict | None:
    r = banco(con).um("SELECT value FROM settings WHERE key = %s", (CHAVE_DOS_PARAMETROS,))
    if not r or not r["value"]:
        return None
    try:
        return json.loads(r["value"])
    except ValueError:
        return None


# ------------------------------------------------------- a apuração do mês

def _valor_xml(raiz, caminho: str) -> int | None:
    """Um valor em reais do XML da nota, em centavos; None se não há."""
    el = raiz.find(caminho, {"n": DPS.NS})
    if el is None or not (el.text or "").strip():
        return None
    try:
        return round(float(el.text) * 100)
    except ValueError:
        return None


def _do_xml(n: Mapping[str, Any]) -> dict:
    """Competência, ISS e IBS/CBS lidos do XML da nota (o da Sefin, se houver)."""
    from lxml import etree
    saida = {"competencia": "", "iss": None, "aliquota": "", "ibs": None, "cbs": None}
    for coluna in ("xml_nfse", "xml_dps"):
        texto = n.get(coluna) or ""
        if not texto:
            continue
        try:
            raiz = etree.fromstring(texto.encode("utf-8"))
        except etree.XMLSyntaxError:
            continue
        if not saida["competencia"]:
            el = raiz.find(".//n:dCompet", {"n": DPS.NS})
            saida["competencia"] = (el.text or "").strip() if el is not None else ""
        if coluna == "xml_nfse":
            saida["iss"] = _valor_xml(raiz, "n:infNFSe/n:valores/n:vISSQN")
            el = raiz.find("n:infNFSe/n:valores/n:pAliqAplic", {"n": DPS.NS})
            saida["aliquota"] = (el.text or "").strip() if el is not None else ""
            saida["ibs"] = _valor_xml(raiz, "n:infNFSe/n:IBSCBS/n:totCIBS/n:gIBS/n:vIBSTot")
            saida["cbs"] = _valor_xml(raiz, "n:infNFSe/n:IBSCBS/n:totCIBS/n:gCBS/n:vCBS")
    return saida


def apuracao_do_mes(con, mes: str, *, ambiente: str = "producao") -> dict:
    """O ISS do mês (AAAA-MM), nota por nota, pelo que a Sefin calculou. Só LÊ.

    A competência sai do `dCompet` da DPS, e o ISS do `vISSQN` do XML da NFS-e
    — o valor que a Sefin apurou, e não a estimativa da fila. Nota sem o XML
    da Sefin entra com o ISS estimado e a marca «estimado», para quem confere
    saber de onde veio cada número. Cancelada aparece à parte e não soma.

    Isto NÃO é a guia: a guia do ISS sai de quem cobra o imposto (o Módulo de
    Apuração Nacional, se o município aderiu, ou o sistema da prefeitura).
    O que este quadro faz é dizer quanto ela deve dar, e de quais notas.
    """
    try:
        inicio = datetime.strptime(mes, "%Y-%m")
    except ValueError as erro:
        raise NfseError("O mês é AAAA-MM.") from erro
    # Uma folga de dois dias antes no filtro do banco; quem decide a
    # competência é o `dCompet`, lido em Python logo abaixo.
    de = (inicio.replace(day=1)).isoformat()[:10]
    linhas = banco(con).ler(
        """SELECT id, recibo_id, situacao, serie, numero_dps, numero_nfse, chave,
                  tomador_documento, tomador_nome, valor_servico, valor_iss, aliquota,
                  emitida_em, cancelada_em, xml_dps, xml_nfse
             FROM nfse_notas
            WHERE ambiente = %s AND situacao IN ('EMITIDA', 'CANCELADA')
              AND emitida_em >= %s
            ORDER BY emitida_em, id""",
        # SÓ O PISO — 27/10/2026. A competência é a do recibo, e a nota pode ser
        # emitida (ou reenviada) no mês seguinte: com teto na data da emissão,
        # ela sumia das duas apurações. Nota não sai antes da competência, e o
        # piso continua valendo; quem decide é o `dCompet`, lido abaixo.
        (ambiente, _deslocar(de, -2)))
    notas, canceladas = [], []
    soma = {"base": 0, "iss": 0, "ibs": 0, "cbs": 0, "estimadas": 0}
    for n in linhas:
        x = _do_xml(n)
        if not x["competencia"].startswith(mes):
            continue
        estimado = x["iss"] is None
        iss = x["iss"] if not estimado else (n["valor_iss"] or 0)
        item = {"id": n["id"], "recibo_id": n["recibo_id"], "numero": n["numero_nfse"] or "",
                "dps": f"{n['serie']}/{n['numero_dps']}", "chave": n["chave"] or "",
                "competencia": x["competencia"],
                "tomador": n["tomador_nome"],
                "tomador_documento": mascarar_documento(n["tomador_documento"]),
                "base": int(n["valor_servico"] or 0), "iss": int(iss or 0),
                "aliquota": x["aliquota"] or n["aliquota"] or "", "estimado": estimado,
                "ibs": x["ibs"] or 0, "cbs": x["cbs"] or 0,
                "cancelada_em": n["cancelada_em"] or ""}
        if n["situacao"] == CANCELADA:
            canceladas.append(item)
            continue
        notas.append(item)
        soma["base"] += item["base"]
        soma["iss"] += item["iss"]
        soma["ibs"] += item["ibs"]
        soma["cbs"] += item["cbs"]
        soma["estimadas"] += 1 if estimado else 0
    return {"mes": mes, "ambiente": ambiente, "notas": notas, "canceladas": canceladas,
            "total": soma, "quantidade": len(notas)}


def _deslocar(dia: str, dias: int) -> str:
    from datetime import timedelta
    return (datetime.strptime(dia, "%Y-%m-%d") + timedelta(days=dias)).date().isoformat()


# A FÓRMULA NO CSV (revisão de segurança de 26/10/2026, achado MÉDIO do PR #10).
# Até aqui o CSV se montava à mão, sem aspas, e o nome do tomador — que o
# balcão digita no cadastro do cliente — ia para a célula como veio. Um
# cliente gravado como «=HYPERLINK(...)» ou «=cmd|' /C calc'!A0» virava
# FÓRMULA quando o contador abrisse a apuração no Excel, fora da rede da casa.
# Desde que o helper único da casa entrou (`csv_seguro`, PR #35), a tela entrega
# por ele: tudo entre aspas e o texto que começa como fórmula com o apóstrofo
# na frente; os valores em dinheiro continuam números.
CABECALHO_DA_APURACAO = ("competencia", "numero_nfse", "dps", "chave", "tomador", "documento",
                         "base", "aliquota", "iss", "iss_estimado", "ibs", "cbs")


def linhas_da_apuracao(apuracao: Mapping[str, Any]) -> list[tuple]:
    """As linhas da apuração em CSV (decimal com vírgula), para o contador; a
    última é o TOTAL. A tela as entrega por `csv_seguro`."""
    def r(c: int) -> str:
        return DPS.valor_decimal(c).replace(".", ",") if c is not None else ""
    linhas = [(n["competencia"], n["numero"], n["dps"], n["chave"], n["tomador"],
               n["tomador_documento"], r(n["base"]), str(n["aliquota"]).replace(".", ","),
               r(n["iss"]), "sim" if n["estimado"] else "nao", r(n["ibs"]), r(n["cbs"]))
              for n in apuracao["notas"]]
    t = apuracao["total"]
    linhas.append(("TOTAL", "", "", "", "", "", r(t["base"]), "", r(t["iss"]),
                   str(t["estimadas"]), r(t["ibs"]), r(t["cbs"])))
    return linhas


def para_o_rastro(n: Mapping[str, Any]) -> dict:
    """O que da nota vai a `audit_logs`: sem CPF inteiro, sem XML."""
    return {"recibo_id": n.get("recibo_id"), "situacao": n.get("situacao"),
            "ambiente": n.get("ambiente"), "dps": f"{n.get('serie')}/{n.get('numero_dps')}",
            "numero_nfse": n.get("numero_nfse"), "chave": n.get("chave"),
            "tomador": mascarar_documento(n.get("tomador_documento")),
            "valor_servico": reais(int(n.get("valor_servico") or 0))}

