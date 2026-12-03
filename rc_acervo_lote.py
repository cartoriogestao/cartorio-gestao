"""Inclusão e complementação do acervo transcrito, pela sessão do sistema."""
from __future__ import annotations

import papeis as PAP
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path, PureWindowsPath
import json
import re
from datetime import date
from uuid import uuid4

from bd_nativo import banco
import identidade_do_robo as IDR
import importar_padrao as IMP
import rc_digitalizacao as DIG
import rc_matricula as MAT
from rc_assento import sufixo_do_termo
from pt_schema import normalizar_nome
from storage import hash_file

FORMATO = 'CARTORIO_GESTAO_ACERVO_RCPN_LOTE'
ORIGENS = frozenset({'EOFICIO', 'IMPORTACAO', 'ARQUIVO', 'ACERVO'})
CAMPOS = frozenset({'nome', 'data_ato', 'data_fato', 'matricula', 'dnv',
    'cpf_registrado', 'hora_fato', 'local_fato_nome', 'local_fato_endereco',
    'local_fato_municipio', 'naturalidade_declarada', 'cor_raca', 'teor',
    'teor_formato', 'livro_a_confirmar', 'ibge_local_nascimento', 'ibge_gemeo',
    'registro_tardio', 'gemeo_ordem'})
#: O que um assento avulso aceita além do lote: o regime de bens do casamento
#: antigo, que a certidão imprime e o lote não traz (01/12/2026).
CAMPOS_DO_AVULSO = CAMPOS | {'regime_bens'}
PESSOA = frozenset({'papel', 'nome', 'sexo', 'data_nascimento',
    'documento_tipo', 'documento_numero', 'documento_orgao', 'idade_no_fato',
    'profissao', 'nacionalidade', 'naturalidade_cidade', 'naturalidade_uf',
    'naturalidade_pais', 'estado_civil', 'endereco', 'bairro', 'cidade', 'uf',
    'cep', 'nome_pos'})

# OS ATOS À MARGEM DO PAPEL — 17/11/2026. A certidão transcreve averbação e
# anotação de `rc_atos`, e só de lá: a nota marginal que ficasse no pacote
# JSON sairia como «nada consta» — certidão que esconde averbação. O script de
# 09/11/2026 (ordem do oficial) fez isso por fora para os livros A-6 a A-23;
# aqui o lote faz o mesmo, sem selo e sem lavratura: é transcrição do papel.
MARGEM = frozenset({'tipo', 'teor', 'data_ato', 'natureza'})
TIPOS_DA_MARGEM = frozenset({'AVERBACAO', 'ANOTACAO'})
NATUREZAS_DA_MARGEM = frozenset({'cpf_347', 'alteracao_nome', 'retificacao',
                                 'reconhecimento_filiacao', 'outra'})


class LoteError(ValueError):
    pass


def _json(valor):
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, default=str)


def volume(valor):
    m = re.fullmatch(r'A\s*[- ]?\s*0*(\d+)', str(valor or '').strip(), re.I)
    return f'A-{int(m[1])}' if m else ''


# O papel antigo não é ato desta casa. A letra é a da espécie (Livro A, B ou C);
# o número é o que está escrito na capa. Origem ARQUIVO: não houve lavratura
# nem selo, e a marca de «assina quem selar» não tem o que assinar.
ORIGEM_DO_PAPEL = 'ARQUIVO'
LETRA_DO_PAPEL = {'NASCIMENTO': 'A', 'CASAMENTO': 'B', 'OBITO': 'C'}
ESPECIES_DO_PAPEL = frozenset(LETRA_DO_PAPEL)
_NOME_DA_ESPECIE = {
    'NASCIMENTO': 'nascimento', 'CASAMENTO': 'casamento', 'OBITO': 'óbito'}


def _inteiro_do_papel(texto: str) -> int:
    """O número, sem zero à esquerda. Recusa o que não é só dígitos.

    Não usa expressão com `0*` antes de `\\d`: os dois casam o zero, e uma
    sequência longa de zeros deixa o casamento lento (CodeQL).
    """
    if not texto.isdigit() or len(texto) > 7:
        return 0
    return int(texto)


def folha_do_papel(valor) -> str:
    """«48» na frente e «48v» no verso. Só calcula."""
    bruto = str(valor if valor is not None else '').strip()
    verso = bruto.endswith(('v', 'V'))
    nucleo = bruto[:-1].strip() if verso else bruto
    numero = _inteiro_do_papel(nucleo)
    if numero < 1:
        raise LoteError(
            'A folha do papel precisa ser o número da folha, com «v» no verso '
            '(exemplo: 48 ou 48v).')
    return f'{numero}{"v" if verso else ""}'


def livro_do_papel(valor, especie: str) -> str:
    """O volume do papel: A no nascimento, B no casamento, C no óbito.

    «12», «A-12» e «Livro A 12» são o mesmo livro. A letra de outra espécie
    não entra — óbito não se grava no livro de nascimento.
    """
    letra = LETRA_DO_PAPEL.get(str(especie or '').strip().upper())
    if not letra:
        raise LoteError(
            'O livro de papel desta tela é o de nascimento, casamento ou óbito.')
    texto = str(valor or '').strip()
    if texto.casefold().startswith('livro') and texto[5:6].isspace():
        texto = texto[5:].strip()
    if texto[:1].upper() == letra:
        resto = texto[1:].lstrip(' -')
        if _inteiro_do_papel(resto) >= 1:
            texto = resto
    numero = _inteiro_do_papel(texto)
    if numero < 1:
        raise LoteError(
            f'O livro do papel precisa ser o {letra} desta espécie '
            f'(exemplo: {letra}-12 ou 12).')
    return f'{letra}-{numero}'


def nome_de_quem_inclui(conta: dict, informado: str, mandante: str) -> str:
    """O nome da pessoa que incluiu. Não é a marca de selo pendente.

    Este caminho não sela. «PENDENTE — assina quem selar» ficaria para sempre
    na auditoria, porque não há selo que troque a marca pelo nome de quem
    assinou. Conta de robô registra o responsável humano.
    """
    import nome_humano as NOMEHUM
    if conta.get('eh_robo'):
        candidato = str(mandante or '').strip()
    else:
        candidato = (str(conta.get('full_name') or '').strip()
                     or str(informado or '').strip())
    if NOMEHUM.eh_rotulo_de_maquina(candidato):
        raise LoteError(
            'A inclusão do livro de papel precisa do nome de quem incluiu. '
            'Esta conta não tem nome de pessoa, e não há selo que assine depois.')
    return candidato


def _conta_que_inclui(bd, usuario_id, usuario):
    u = bd.um('SELECT * FROM users WHERE id=%s', (int(usuario_id),))
    if not u or not u['active'] or not PAP.equivale_a(u, 'ADMIN', 'MANAGER', 'USER'):  # o TI segue o ADMIN (T015)
        raise LoteError('Usuário sem permissão para importar acervo.')
    mandante = usuario
    if u.get('eh_robo'):
        responsavel = bd.um(
            'SELECT * FROM users WHERE id=%s', (u.get('robo_responsavel_id'),))
        if not responsavel or not responsavel['active'] or responsavel.get('eh_robo'):
            raise LoteError('O robô precisa de um responsável humano ativo.')
        mandante = responsavel['full_name']
    return u, mandante, nome_de_quem_inclui(u, usuario, mandante)


def _naturalidade_da_pessoa(pessoa: dict, declarada, titular) -> dict:
    """A ficha mostra `naturalidade_cidade`. O texto «Cidade/UF» e a
    naturalidade declarada do assento vão para essa coluna quando ela está
    vazia. O que já está escrito na pessoa prevalece."""
    import rc_assento as RC
    p = dict(pessoa)
    texto = p.pop('naturalidade', None)
    if (not str(p.get('naturalidade_cidade') or '').strip()
            and str(texto or '').strip()):
        cidade, uf = RC.municipio_da_naturalidade(texto)
        if cidade:
            p['naturalidade_cidade'] = cidade
        if uf and not str(p.get('naturalidade_uf') or '').strip():
            p['naturalidade_uf'] = uf
    papel = str(p.get('papel') or '').strip().upper()
    if (titular and papel == titular
            and not str(p.get('naturalidade_cidade') or '').strip()
            and str(declarada or '').strip()):
        cidade, uf = RC.municipio_da_naturalidade(declarada)
        if cidade:
            p['naturalidade_cidade'] = cidade
        if uf and not str(p.get('naturalidade_uf') or '').strip():
            p['naturalidade_uf'] = uf
    return p


def _promover_folha_tardio_naturalidade(v: dict, especie: str) -> dict:
    """Folha na ficha, tardio na coluna, naturalidade na pessoa.

    Sem ato de registro, a ficha lê a folha em `dados_json`. O tardio que só
    viaja no JSON deixa a coluna vazia. Campo ausente não entra no dicionário:
    na complementação, o que não veio não apaga o que já estava.
    """
    import rc_assento as RC
    try:
        dados = json.loads(v.get('dados_json') or '{}')
    except (ValueError, TypeError) as erro:
        raise LoteError('Dados da transcrição fora do formato JSON.') from erro
    if not isinstance(dados, dict):
        raise LoteError('Os dados da transcrição precisam ser um objeto.')
    bruto_folha = v.pop('folha', None)
    if bruto_folha not in (None, ''):
        dados['folha'] = folha_do_papel(bruto_folha)
    elif dados.get('folha') not in (None, ''):
        dados['folha'] = folha_do_papel(dados.get('folha'))
    trans = (dados.get('acervo_transcrito')
             if isinstance(dados.get('acervo_transcrito'), dict) else {})
    marca = v.get('registro_tardio')
    if marca in (None, ''):
        for fonte in (dados.get('registro_tardio'), dados.get('bitRegistroTardio'),
                      trans.get('registro_tardio') if isinstance(trans, dict) else None):
            if fonte not in (None, ''):
                marca = fonte
                break
    if marca not in (None, '') and RC.e_tardio(marca):
        v['registro_tardio'] = 1
    declarada = (v.get('naturalidade_declarada')
                 or dados.get('naturalidade_declarada')
                 or (trans.get('naturalidade_declarada') if isinstance(trans, dict) else None))
    titular = RC.TITULAR_DA_NATURALIDADE.get(str(especie or '').strip().upper())
    if v.get('pessoas'):
        v['pessoas'] = [
            _naturalidade_da_pessoa(p, declarada, titular) if isinstance(p, dict) else p
            for p in v['pessoas']]
    v['dados_json'] = _json(dados) if dados else (v.get('dados_json') or '{}')
    return v


def _recusar_duplicado(bd, especie: str, livro: str, numero: int,
                       sufixo: str = '') -> None:
    """Livro + termo (+ sufixo) na mesma espécie é o mesmo assento de papel."""
    sufixo = sufixo_do_termo(sufixo)
    linhas = bd.ler(
        """SELECT id, livro_volume, numero_sufixo, situacao FROM rc_assentos
            WHERE especie=%s AND numero=%s ORDER BY id""",
        (especie, int(numero)))
    for linha in linhas:
        try:
            mesmo = livro_do_papel(linha.get('livro_volume'), especie) == livro
        except LoteError:
            mesmo = False
        if not mesmo:
            continue
        if sufixo_do_termo(linha.get('numero_sufixo')) != sufixo:
            continue
        situacao = str(linha.get('situacao') or '').strip()
        extra = '' if situacao == 'ATIVO' else f' (situação {situacao.lower()})'
        rotulo = f'{numero}-{sufixo}' if sufixo else str(numero)
        raise LoteError(
            f'Já existe um assento de {_NOME_DA_ESPECIE[especie]} no '
            f'Livro {livro}, termo {rotulo}{extra}. Nada foi incluído.')


def carregar(caminho: Path) -> dict:
    caminho = Path(caminho)
    if caminho.stat().st_size > 20 * 1024 * 1024:
        raise LoteError('O manifesto excede 20 MB. Divida o livro em lotes menores.')
    try:
        conteudo = caminho.read_bytes()
        d = json.loads(conteudo.decode('utf-8'))
    except (ValueError, UnicodeError) as e:
        raise LoteError('O manifesto não é um JSON UTF-8 válido.') from e
    if not isinstance(d, dict) or d.get('formato') != FORMATO or d.get('versao') != 1:
        raise LoteError('Formato de lote de acervo RCPN não reconhecido.')
    if not isinstance(d.get('registros'), list) or not 1 <= len(d['registros']) <= 1500:
        raise LoteError('Cada lote precisa ter de 1 a 1.500 registros.')
    return {'dados': d, 'pasta': caminho.parent.resolve(), 'manifesto': str(caminho.resolve()),
            'sha256': sha256(conteudo).hexdigest()}


def _pdf(lote, item):
    nome = str(item.get('pdf') or '')
    win = PureWindowsPath(nome)
    if not nome or win.drive or nome.startswith(('/', '\\')) or '..' in win.parts:
        raise LoteError('O PDF precisa estar dentro da pasta deste lote.')
    p = (lote['pasta'] / nome).resolve()
    if not p.is_relative_to(lote['pasta']) or p.suffix.lower() != '.pdf':
        raise LoteError('Caminho do PDF fora do lote ou formato diferente de PDF.')
    if not p.is_file() or p.stat().st_size != item.get('bytes'):
        raise LoteError('PDF ausente ou com tamanho diferente do manifesto.')
    if not re.fullmatch('[0-9a-f]{64}', str(item.get('sha256') or '')):
        raise LoteError('Falta o SHA-256 do PDF.')
    with p.open('rb') as f:
        if not f.read(1024).lstrip().startswith(b'%PDF-'):
            raise LoteError('O arquivo indicado não contém um PDF.')
    return p


def _margem(item) -> list[dict]:
    """Os atos à margem do registro do lote, conferidos. Só calcula."""
    brutos = (item.get('valores') or {}).get('atos_a_margem')
    if brutos in (None, []):
        return []
    if not isinstance(brutos, list) or len(brutos) > 30:
        raise LoteError('Os atos à margem precisam ser uma lista (até 30).')
    saida = []
    for m in brutos:
        if not isinstance(m, dict) or set(m) - MARGEM:
            raise LoteError('Ato à margem com campo não permitido nesta carga.')
        tipo = str(m.get('tipo') or '').strip().upper()
        teor = str(m.get('teor') or '').strip()
        natureza = str(m.get('natureza') or '').strip() or None
        if tipo not in TIPOS_DA_MARGEM or not teor:
            raise LoteError('Ato à margem precisa de tipo (averbação ou anotação) e teor.')
        if natureza and (tipo != 'AVERBACAO' or natureza not in NATUREZAS_DA_MARGEM):
            raise LoteError(f'Natureza «{natureza}» não cabe neste ato à margem.')
        data = str(m.get('data_ato') or '').strip() or None
        if data:
            try:
                date.fromisoformat(data)
            except ValueError as erro:
                raise LoteError('Data inválida no ato à margem.') from erro
        saida.append({'tipo': tipo, 'teor': teor, 'natureza': natureza, 'data_ato': data})
    return saida


def _letras(texto) -> str:
    return re.sub(r'[^a-z0-9]', '', normalizar_nome(str(texto or '')).lower())


def _gravar_margem(bd, aid: int, margem: list[dict], chave: str, *, quem: str,
                   agora: str, data_do_registro, lote_sha: str) -> int:
    """Grava os atos à margem que o assento ainda não tem. Devolve quantos.

    NÃO DUPLICA: o assento que já recebeu os atos da margem (pelo script de
    09/11/2026 ou por lote anterior) não recebe de novo, e o ato cujo texto
    já está em outro ato do assento — a averbação de CPF lavrada no sistema e
    colada no livro como etiqueta — fica com o que já existe.
    """
    if not margem:
        return 0
    if bd.valor("""SELECT 1 FROM rc_atos WHERE assento_id=%s
                     AND origem_chave LIKE 'ACERVO_TRANSCRITO:MARGEM:%%' LIMIT 1""", (aid,)):
        return 0
    existentes = [_letras(x['teor']) for x in bd.ler(
        'SELECT teor FROM rc_atos WHERE assento_id=%s', (aid,)) if x.get('teor')]
    feitos = 0
    for n, m in enumerate(margem, 1):
        texto = _letras(m['teor'])
        miolo = texto[:120]
        if any(miolo and (miolo in e or e[:120] in texto) for e in existentes if e):
            continue
        origem_chave = f'{chave}:MARGEM:{n}'
        if bd.valor('SELECT 1 FROM rc_atos WHERE origem=%s AND origem_chave=%s',
                    (ORIGEM_DO_PAPEL, origem_chave)):
            continue
        data = m['data_ato'] or str(data_do_registro or '')[:10] or agora[:10]
        fundamento = ('Transcrito do livro de papel (acervo), lote '
                      f'{lote_sha[:12]}.' + ('' if m['data_ato'] else
                      ' A nota não traz data; vale a do registro.'))
        bd.escrever(
            """INSERT INTO rc_atos (assento_id, tipo, natureza, data_ato, teor,
                   teor_formato, fundamento, origem, origem_chave, criado_em, criado_por)
               VALUES (%s,%s,%s,%s,%s,'texto',%s,%s,%s,%s,%s)""",
            (aid, m['tipo'], m['natureza'], data, m['teor'], fundamento,
             ORIGEM_DO_PAPEL, origem_chave, agora, quem))
        existentes.append(texto)
        feitos += 1
    return feitos


def _ano_da_matricula_contradiz(atual: dict, v: dict, cns: str) -> bool:
    """A matrícula do assento achado é de outro ano que o registro do lote.

    O mesmo rótulo de livro serviu duas séries nesta casa (o Livro 10 de 1971
    e o A-10 de 1995; o Livro 1 dos anos 50 e o A-01 de 1976). Termo igual com
    ano diferente na matrícula é outro assento: complementar seria escrever a
    vida de uma pessoa na ficha de outra.
    """
    if not atual.get('matricula') or not v.get('data_ato'):
        return False
    m = MAT.confere(atual['matricula'])
    p = m.get('partes') or {}
    if not m.get('ok') or (len(cns) == 6 and p.get('cns') != cns):
        return False
    return str(p.get('ano') or '') != str(v['data_ato'])[:4]


def _registro(item):
    if not isinstance(item, dict) or not isinstance(item.get('valores'), dict):
        raise LoteError('Registro fora do formato esperado.')
    v = dict(item['valores'])
    v.pop('atos_a_margem', None)
    if set(v) - CAMPOS - {'livro_volume', 'numero', 'dados_json', 'pessoas', 'folha'}:
        raise LoteError('O registro contém campo não permitido nesta carga.')
    b, n = volume(v.get('livro_volume')), v.get('numero')
    if not b or type(n) is not int or n < 1:
        raise LoteError('Livro A e número de termo precisam estar identificados.')
    if not str(v.get('nome') or '').strip() or not str(v.get('teor') or '').strip():
        raise LoteError('Nome e transcrição integral precisam estar preenchidos.')
    try:
        dados = json.loads(v.get('dados_json') or '{}')
    except (ValueError, TypeError) as e:
        raise LoteError('Dados da transcrição fora do formato JSON.') from e
    if not isinstance(dados, dict):
        raise LoteError('Os dados da transcrição precisam ser um objeto.')
    for campo in ('data_ato', 'data_fato'):
        if v.get(campo):
            try:
                date.fromisoformat(v[campo])
            except (ValueError, TypeError) as erro:
                raise LoteError(f'Data inválida em {campo}.') from erro
    pessoas = []
    for p in v.get('pessoas') or []:
        if isinstance(p, dict) and 'naturalidade' in p:
            p = _naturalidade_da_pessoa(p, '', None)
        pessoas.append(p)
    if v.get('pessoas') is not None:
        v['pessoas'] = pessoas
    for p in v.get('pessoas') or []:
        if not isinstance(p, dict) or set(p) - PESSOA:
            raise LoteError('Pessoa com campo não permitido nesta carga.')
    _promover_folha_tardio_naturalidade(v, 'NASCIMENTO')
    v.update(livro_volume=b, especie='NASCIMENTO', serie='RC_A',
             chave=f'ACERVO_TRANSCRITO:NASCIMENTO:{b}:{n}')
    return v


def conferir(con, lote):
    bd = banco(con)
    existentes = bd.ler('SELECT * FROM rc_assentos ORDER BY id')
    por_chave, sem_livro, por_numero = defaultdict(list), defaultdict(list), defaultdict(list)
    cns = re.sub(r'[^0-9]', '', str(bd.valor("SELECT value FROM settings WHERE key='ri_cns'") or ''))
    impedidas = set()
    # O lote não traz a letra do termo (1537-A). Termo com letra no cadastro,
    # no mesmo livro e número, ou com o mesmo nome em outro livro, recusa a
    # linha sem letra: incluir faria ficha duplicada da mesma pessoa.
    com_letra, letra_por_numero = defaultdict(list), defaultdict(list)
    for e in existentes:
        if e['especie'] != 'NASCIMENTO':
            continue
        b = volume(e.get('livro_volume'))
        suf = sufixo_do_termo(e.get('numero_sufixo'))
        m = MAT.confere(e.get('matricula')) if e.get('matricula') else {}
        p = m.get('partes') or {}
        # A matrícula identifica também o cartório. Não misturar acervo de
        # outra serventia só porque livro e termo coincidem.
        if len(cns) == 6 and p.get('cns') and p['cns'] != cns:
            continue
        if suf:
            com_letra[(b, e['numero'])].append(e)
            letra_por_numero[e['numero']].append(e)
        if m.get('ok') and len(cns) == 6 and p.get('cns') == cns and p.get('livro_tipo') == '1':
            b_matricula = f"A-{int(p['livro'])}"
            if int(p['termo']) != e['numero']:
                # Matrícula CRC não tem letra: o impedimento é do termo numérico
                # com o mesmo sufixo deste assento.
                impedidas.add((b_matricula, int(p['termo']), suf))
                impedidas.add((b or b_matricula, e['numero'], suf))
                continue
            if not b:
                b = b_matricula
            elif b != b_matricula:
                impedidas.add((b, e['numero'], suf))
                impedidas.add((b_matricula, e['numero'], suf))
                continue
        por_numero[(e['numero'], suf)].append(e)
        if b:
            por_chave[(b, e['numero'], suf)].append(e)
        elif not str(e.get('livro_volume') or '').strip():
            sem_livro[(e['numero'], suf)].append(e)
    entradas, recusados = [], []
    for linha, item in enumerate(lote['dados']['registros'], 1):
        try:
            v = _registro(item)
            margem = _margem(item)
            p = _pdf(lote, item)
            entradas.append({'linha': linha, 'item': item, 'valores': v, 'pdf': p,
                             'margem': margem})
        except (LoteError, OSError) as e:
            recusados.append({'linha': linha, 'porque': str(e)})
    # Lote traz só o inteiro; sufixo vazio. «1537-A» no cadastro não casa com
    # «1537» do lote — chave (livro, numero, sufixo).
    quantas = Counter(
        (e['valores']['livro_volume'], e['valores']['numero'],
         sufixo_do_termo(e['valores'].get('numero_sufixo')))
        for e in entradas)
    aceitos, vistos = [], set()
    estado = []
    for e in entradas:
        v = e['valores']
        suf = sufixo_do_termo(v.get('numero_sufixo'))
        chave = (v['livro_volume'], v['numero'], suf)
        motivo = None
        # O assento de matrícula de outro ano E de outro nome é de outro livro
        # com o mesmo rótulo (`_ano_da_matricula_contradiz`): não é este, e
        # não impede este de entrar. Com o mesmo nome, é este assento com a
        # data errada no cadastro — e a transcrição a corrige.
        candidatos = [x for x in por_chave[chave]
                      if not (_ano_da_matricula_contradiz(x, v, cns)
                              and normalizar_nome(x['nome']) != normalizar_nome(v['nome']))]
        if not candidatos:
            candidatos = [x for x in sem_livro[(v['numero'], suf)]
                          if normalizar_nome(x['nome']) == normalizar_nome(v['nome'])]
        if chave in impedidas:
            motivo = 'Livro ou termo do cadastro contradiz a matrícula. Conferir a identificação antes de complementar.'
        elif quantas[chave] > 1:
            motivo = 'Livro e termo repetidos no lote: conferir os dois originais.'
        elif len(candidatos) > 1:
            motivo = 'Mais de um assento corresponde a este livro e termo.'
        elif candidatos:
            atual = candidatos[0]
            if atual['id'] in vistos:
                motivo = 'Dois registros do lote apontam para o mesmo assento.'
            elif atual['origem'] not in ORIGENS or atual['situacao'] != 'ATIVO':
                motivo = 'Assento lavrado no sistema ou cancelado: use a ficha própria.'
            else:
                e['atual'] = atual
                vistos.add(atual['id'])
                estado.append(atual)
        elif not suf and (com_letra[(v['livro_volume'], v['numero'])] or any(
                normalizar_nome(x['nome']) == normalizar_nome(v['nome'])
                for x in letra_por_numero[v['numero']])):
            rotulos = sorted({f"{x['numero']}-{sufixo_do_termo(x.get('numero_sufixo'))}"
                              for x in (com_letra[(v['livro_volume'], v['numero'])]
                                        or letra_por_numero[v['numero']])})
            motivo = (f"Há termo com letra neste número ({', '.join(rotulos)}), e o lote "
                      f"não traz a letra. Conferir o original antes de incluir.")
        elif sem_livro[(v['numero'], suf)]:
            motivo = 'Há assento com este termo sem volume e com nome diferente. Conferir antes de incluir.'
        elif any(normalizar_nome(x['nome']) == normalizar_nome(v['nome'])
                 for x in por_numero[(v['numero'], suf)]):
            motivo = 'O mesmo termo e nome aparecem em outro livro. Conferir o volume.'
        if motivo:
            recusados.append({'linha': e['linha'], 'livro': chave[0], 'numero': chave[1], 'porque': motivo})
        else:
            e['acao'] = 'COMPLEMENTAR' if e.get('atual') else 'INCLUIR'
            aceitos.append(e)
    # O importador nativo confere também campos, datas e papéis das pessoas.
    if aceitos:
        arquivo = _json({'formato': IMP.FORMATO, 'versao': IMP.VERSAO,
                         'especie': 'RCPN_ASSENTO', 'registros': [e['valores'] for e in aceitos]})
        q = IMP.conferir(con, arquivo)
        ruins = {r['linha']: r['porque'] for r in q['recusados']}
        for n, e in enumerate(aceitos, 1):
            if n in ruins:
                recusados.append({'linha': e['linha'], 'porque': ruins[n]})
        aceitos = [e for n, e in enumerate(aceitos, 1) if n not in ruins]
    ids = [e['atual']['id'] for e in aceitos if e.get('atual')]
    if ids:
        pessoas = bd.ler('SELECT * FROM rc_pessoas WHERE assento_id=ANY(%s) ORDER BY id', (ids,))
        estado.append(pessoas)
        contagem = Counter((p['assento_id'], p['papel']) for p in pessoas)
        com_duplicados = {e['atual']['id'] for e in aceitos if e.get('atual')
                          and any(contagem[(e['atual']['id'], p['papel'])] > 1
                                  for p in e['valores'].get('pessoas', []))}
        for e in aceitos:
            if e.get('atual', {}).get('id') in com_duplicados:
                recusados.append({'linha': e['linha'], 'porque':'Há pessoas repetidas no mesmo papel; conferir a ficha antes de complementar.'})
        aceitos = [e for e in aceitos if e.get('atual', {}).get('id') not in com_duplicados]
    estado.append([{'id': x['id'], 'livro': x.get('livro_volume'), 'numero': x['numero'],
                    'nome': x['nome'], 'origem': x['origem']} for x in existentes])
    assinatura = sha256(_json([lote['sha256'], estado]).encode()).hexdigest()
    return {'aceitos': aceitos, 'recusados': recusados,
            'incluir': sum(e['acao'] == 'INCLUIR' for e in aceitos),
            'complementar': sum(e['acao'] == 'COMPLEMENTAR' for e in aceitos),
            'lidos': len(lote['dados']['registros']), 'assinatura': assinatura}


def aplicar(con, lote, *, assinatura, raiz, usuario_id, usuario, agora):
    bd = banco(con)
    u, mandante, quem = _conta_que_inclui(bd, usuario_id, usuario)
    bd.valor("SELECT pg_advisory_xact_lock(hashtextextended('rc_acervo_lote', 0))")
    q = conferir(con, lote)
    if assinatura != q['assinatura']:
        raise LoteError('O acervo mudou depois da prévia. Confira novamente antes de importar.')
    if not q['aceitos']:
        raise LoteError('Nenhum registro aprovado para este lote.')
    for e in q['aceitos']:
        if hash_file(e['pdf']) != e['item']['sha256']:
            raise LoteError(f"O PDF da linha {e['linha']} mudou depois da preparação.")
    ids = [e['atual']['id'] for e in q['aceitos'] if e.get('atual')]
    if ids:
        bd.ler('SELECT id FROM rc_assentos WHERE id=ANY(%s) ORDER BY id FOR UPDATE', (ids,))
    # Reconfere sob a trava das linhas para não substituir edição concorrente.
    if conferir(con, lote)['assinatura'] != assinatura:
        raise LoteError('Um assento foi alterado durante a conferência. Confira novamente.')
    antes = {'manifesto': lote['manifesto'], 'sha256': lote['sha256'], 'por': quem,
             'em': agora, 'assentos': [e['atual'] for e in q['aceitos'] if e.get('atual')],
             'pessoas': bd.ler('SELECT * FROM rc_pessoas WHERE assento_id=ANY(%s) ORDER BY id', (ids,)) if ids else []}
    pasta = Path(raiz) / 'rc' / 'acervo_lotes' / lote['sha256']
    pasta.mkdir(parents=True, exist_ok=True)
    backup = pasta / f'antes-{re.sub(r"[^0-9]", "", agora)}-{uuid4().hex}.json'
    with backup.open('x', encoding='utf-8') as f:
        f.write(_json(antes))
    novos = [e['valores'] for e in q['aceitos'] if e['acao'] == 'INCLUIR']
    if novos:
        feito = IMP.importar(con, _json({'formato': IMP.FORMATO, 'versao': IMP.VERSAO,
                    'especie': 'RCPN_ASSENTO', 'registros': novos}), agora=agora, por=quem,
                    origem=ORIGEM_DO_PAPEL)
        if feito['entraram'] != len(novos):
            raise LoteError('O acervo mudou: nem todos os novos assentos puderam ser incluídos.')
    resultados = []
    for e in q['aceitos']:
        v = e['valores']; atual = e.get('atual')
        if atual:
            aid = atual['id']
            alterados = {k: v[k] for k in CAMPOS if v.get(k) not in (None, '')}
            alterados['livro_volume'] = v['livro_volume']
            # O lote antigo gravava IMPORTACAO. A transcrição do papel é ARQUIVO:
            # não houve lavratura. EOFICIO e ACERVO continuam com a origem que
            # a carga deles já tinha.
            if atual.get('origem') == 'IMPORTACAO':
                alterados['origem'] = ORIGEM_DO_PAPEL
            try:
                dados = json.loads(atual.get('dados_json') or '{}')
            except ValueError as erro:
                raise LoteError(f'Assento {aid} com dados JSON inválidos; conferir pela ficha.') from erro
            dados.update(json.loads(v.get('dados_json') or '{}'))
            alterados['dados_json'] = _json(dados)
            cols = sorted(alterados)
            bd.escrever('UPDATE rc_assentos SET ' + ', '.join(f'{c}=%s' for c in cols)
                         + ' WHERE id=%s', [alterados[c] for c in cols] + [aid])
            for p in v.get('pessoas') or []:
                antigas = bd.ler('SELECT * FROM rc_pessoas WHERE assento_id=%s AND papel=%s ORDER BY id FOR UPDATE', (aid, p['papel']))
                if len(antigas) > 1:
                    raise LoteError(f"Assento {aid} com mais de uma pessoa no papel {p['papel']}; conferir na ficha.")
                valores = {k: x for k, x in p.items() if x not in (None, '')}
                valores['nome_norm'] = normalizar_nome(p['nome'])
                cols = sorted(valores)
                if antigas:
                    if antigas[0].get('origem') == 'IMPORTACAO':
                        valores['origem'] = ORIGEM_DO_PAPEL
                        cols = sorted(valores)
                    bd.escrever('UPDATE rc_pessoas SET ' + ', '.join(f'{c}=%s' for c in cols) + ' WHERE id=%s',
                                [valores[c] for c in cols] + [antigas[0]['id']])
                else:
                    valores.update(assento_id=aid, ordem=1, criado_em=agora, origem=ORIGEM_DO_PAPEL,
                                   origem_chave=f"{v['chave']}:{p['papel']}:complemento")
                    cols = sorted(valores)
                    bd.escrever('INSERT INTO rc_pessoas (' + ', '.join(cols) + ') VALUES (' + ', '.join(['%s']*len(cols)) + ')', [valores[c] for c in cols])
        else:
            aid = bd.valor(
                "SELECT id FROM rc_assentos WHERE origem=%s AND origem_chave=%s",
                (ORIGEM_DO_PAPEL, v['chave']))
        margem = _gravar_margem(
            bd, aid, e.get('margem') or [], v['chave'], quem=quem, agora=agora,
            data_do_registro=v.get('data_ato') or (atual or {}).get('data_ato'),
            lote_sha=lote['sha256'])
        # A transcrição é a fonte escolhida pelo solicitante; o PDF anterior é preservado.
        digi = DIG.anexar_digitalizacao(con, aid, e['pdf'], quem,
                  raiz_arquivos=raiz, agora=agora, agente='importação de acervo RCPN pela tela',
                  a_mando_de=mandante, preservar_arquivo_atual=True)
        if digi['sha256'] != e['item']['sha256']:
            raise LoteError('O PDF mudou durante a cópia. O lote foi desfeito; confira o arquivo.')
        IDR.registrar(con, ts=agora, user_id=int(usuario_id), username=quem,
            action='RCPN_ACERVO_TRANSCRITO', entity_type='rc_assentos', entity_id=aid,
            details={'acao':e['acao'], 'manifesto_sha256':lote['sha256'], 'linha':e['linha'],
                     'backup':str(backup), 'transcricao_prevalece':True, 'digitalizacao':digi['acao'],
                     'atos_a_margem':margem})
        resultados.append({'id':aid, 'acao':e['acao'], 'livro':v['livro_volume'], 'numero':v['numero'],
                           'atos_a_margem':margem})
    return {'incluir':q['incluir'], 'complementar':q['complementar'], 'recusados':q['recusados'],
            'resultados':resultados, 'backup':str(backup), 'sha256':lote['sha256']}


def pessoa_que_pediu(bd, login: str) -> dict:
    """A pessoa que deu a ordem ao agente, conferida no cadastro. Só lê.

    O agente não manda por si: o pedido é de gente, com cadastro ativo, que
    não é robô nem AUDITOR (quem confere não manda). O login é o que o agente
    declara; esta conferência impede nome inventado e número solto no lugar do
    nome (D15 do compliance, 01/12/2026), e não prova quem digitou o pedido.
    """
    chave = str(login or '').strip()
    u = bd.um('SELECT * FROM users WHERE username=%s', (chave,)) if chave else None
    if not u:
        raise LoteError(
            f'Não há usuário com o login «{chave}»: diga quem pediu a inclusão.')
    if not u['active'] or u.get('eh_robo') or u['role'] == 'AUDITOR':
        raise LoteError(
            f'O login «{chave}» não pode pedir inclusão: precisa ser de pessoa '
            'ativa, que não seja robô nem auditor.')
    nome = str(u.get('full_name') or '').strip()
    import nome_humano as NOMEHUM
    if not nome or nome.isdigit() or NOMEHUM.eh_rotulo_de_maquina(nome):
        raise LoteError(f'O login «{chave}» está sem nome de pessoa no cadastro.')
    return u


DECLARADO = '(declarado pelo agente)'


def autoria_declarada(con, assento_id: int) -> dict | None:
    """{"agente", "login"} do assento do papel incluído por agente, ou None.

    Para a ficha dizer que a autoria é declarada, e não provada, com o login de
    quem pediu ao lado do nome. O login vem da auditoria e fica só na ficha: o
    `criado_por`, que a certidão pode imprimir, leva só o nome. Só lê.
    """
    linha = banco(con).um(
        """SELECT agente, a_mando_de, details FROM audit_logs
            WHERE entity_type='rc_assentos' AND entity_id=%s
              AND action='RCPN_ACERVO_PAPEL' ORDER BY id DESC LIMIT 1""",
        (int(assento_id),))
    if not linha or DECLARADO not in str(linha['a_mando_de'] or ''):
        return None
    try:
        login = str(json.loads(linha['details'] or '{}').get('pedido_por') or '')
    except (ValueError, AttributeError):
        login = ''
    return {'agente': str(linha['agente'] or ''), 'login': login}


def incluir_avulso(con, *, especie: str, livro, folha, termo, nome: str,
                   usuario_id, agora: str, extras: dict | None = None,
                   pessoas: list | None = None, usuario: str = '',
                   atos_a_margem: list | None = None, pedido_por: str = '',
                   agente: str = '') -> dict:
    """Grava um assento de livro de papel, sem lavrar e sem selo.

    É a mesma inclusão do lote (origem ARQUIVO, livro e termo do papel, sem
    avançar `nu_numeracao`), para um registro digitado na tela. Não cria ato
    de REGISTRO: sem ato não há selo nem numeração da casa.

    `atos_a_margem` são as averbações e anotações que o papel já traz, com as
    mesmas regras do lote. `pedido_por` é o login de quem deu a ordem a um
    agente, e `agente` o nome dele: a autoria gravada é a da pessoa, e a
    auditoria diz o agente e a mando de quem. O agente sem `pedido_por` não
    inclui, e `pedido_por` só vale com agente E conta de robô: pessoa nenhuma
    grava em nome de outra por aqui.
    """
    import rc_assento as RC
    bd = banco(con)
    conta, mandante, quem = _conta_que_inclui(bd, usuario_id, usuario)
    agente = str(agente or '').strip()
    pedido_por = str(pedido_por or '').strip()
    if agente and not pedido_por:
        raise LoteError('O agente precisa dizer o login de quem pediu (pedido_por).')
    if pedido_por and not (agente and conta.get('eh_robo')):
        raise LoteError('Só o agente, com a conta de robô dele, inclui a mando de '
                        'outra pessoa.')
    pedinte = pessoa_que_pediu(bd, pedido_por) if pedido_por else None
    # Só o responsável cadastrado do robô (decisão do titular, 01/12/2026).
    if pedinte and int(pedinte['id']) != int(conta.get('robo_responsavel_id') or 0):
        raise LoteError('Só o responsável cadastrado desta conta de robô pode ser '
                        'declarado como quem pediu.')
    if pedinte:
        quem = str(pedinte['full_name']).strip()
    margem = _margem({'valores': {'atos_a_margem': atos_a_margem}})
    if any(not m['data_ato'] for m in margem) and not (extras or {}).get('data_ato'):
        raise LoteError('O ato à margem sem data precisa da data do registro '
                        '(extras.data_ato): a data de hoje não se inventa.')
    especie = str(especie or '').strip().upper()
    livro_n = livro_do_papel(livro, especie)
    folha_n = folha_do_papel(folha)
    try:
        numero, sufixo = RC.parse_termo(termo)
    except RC.RcError as erro:
        raise LoteError(str(erro)) from erro
    if not numero or numero < 1:
        raise LoteError(
            'O termo do papel precisa ser o número escrito no livro '
            '(ex.: 1537 ou 1537-A).')
    nome_limpo = str(nome or '').strip()
    if not nome_limpo:
        raise LoteError(
            'Informe o nome de quem é o assento, como está no papel.')
    # A TRAVA SÓ VALE DENTRO DE UMA TRANSAÇÃO DE ESCRITA: quem chama sem
    # `db.transaction()` (a ferramenta) está em autocommit, e ela se soltaria
    # na hora. `escrever` abre a transação antes.
    bd.escrever("SELECT pg_advisory_xact_lock(hashtextextended('rc_acervo_lote', 0))")
    _recusar_duplicado(bd, especie, livro_n, numero, sufixo)
    rotulo = f'{numero}-{sufixo}' if sufixo else str(numero)
    valores = {
        'especie': especie,
        'serie': RC.SERIE_DA_ESPECIE[especie],
        'livro_volume': livro_n,
        'numero': numero,
        'numero_sufixo': sufixo or None,
        'nome': nome_limpo,
        'chave': f'PAPEL:{especie}:{livro_n}:{rotulo}',
        'dados_json': '{}',
        'pessoas': [dict(p) for p in (pessoas or [])],
    }
    for chave, valor in (extras or {}).items():
        if chave in CAMPOS_DO_AVULSO and valor not in (None, ''):
            valores[chave] = valor
    valores['folha'] = folha_n
    _promover_folha_tardio_naturalidade(valores, especie)
    try:
        feito = IMP.importar(
            con, _json({'formato': IMP.FORMATO, 'versao': IMP.VERSAO,
                        'especie': 'RCPN_ASSENTO', 'registros': [valores]}),
            agora=agora, por=quem, origem=ORIGEM_DO_PAPEL)
    except IMP.ImportacaoError as erro:
        raise LoteError(str(erro)) from erro
    if feito.get('entraram') != 1:
        recusa = (feito.get('recusados') or [None])[0]
        if recusa and recusa.get('porque'):
            raise LoteError(recusa['porque'])
        raise LoteError(
            f'Já existe um assento de {_NOME_DA_ESPECIE[especie]} no '
            f'Livro {livro_n}, termo {rotulo}. Nada foi incluído.')
    aid = bd.valor(
        "SELECT id FROM rc_assentos WHERE origem=%s AND origem_chave=%s",
        (ORIGEM_DO_PAPEL, valores['chave']))
    feitos = _gravar_margem(
        bd, aid, margem, valores['chave'], quem=quem, agora=agora,
        data_do_registro=valores.get('data_ato'),
        lote_sha=sha256(_json([valores, margem]).encode('utf-8')).hexdigest())
    if feitos != len(margem):
        raise LoteError(
            f'Atos à margem: pedidos {len(margem)}, gravaria {feitos}. O texto de um '
            'ato está contido em outro: junte-os ou reescreva. Nada foi incluído.')
    detalhes = {'especie': especie, 'livro': livro_n, 'folha': folha_n,
                'termo': numero, 'sem_selo': True, 'sem_lavratura': True}
    if margem:
        detalhes['atos_a_margem'] = feitos
    if pedinte:
        detalhes.update(pedido_por=pedinte['username'], agente_declarado=agente,
                        responsavel_do_robo=mandante,
                        autoria='declarada pelo agente; não prova quem pediu')
    IDR.registrar(
        con, ts=agora, user_id=int(usuario_id), username=quem,
        action='RCPN_ACERVO_PAPEL', entity_type='rc_assentos', entity_id=aid,
        details=detalhes, agente=agente or None,
        a_mando_de=f'{quem} {DECLARADO}' if pedinte else None)
    return {'id': aid, 'livro': livro_n, 'folha': folha_n, 'numero': numero,
            'quem': quem, 'atos_a_margem': feitos}
