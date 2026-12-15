# Avaliação: `rodrigolazari/rag-juridico-extrajudicial` para o Cartório Gestão

Data: 10/12/2026. Leitura feita só no clone (commit `9740448`, 19/11/2026, release
normativa `2026.12.07`), sem executar scripts nem instalar dependências do projeto.
A comparação de texto usou o nosso `normativa.py` para ler a `base_normativa/`.

## O que é o projeto

- **Licença:** código e fichas analíticas sob MIT («Copyright (c) 2026 Projeto RAG
  Jurídico — Serventias Extrajudiciais»); textos oficiais em domínio público (Lei
  9.610/1998, art. 8º). O MIT é compatível com a nossa AGPL-3.0, desde que o
  aviso de copyright e a licença acompanhem o que for copiado.
- **Camadas:**
  - `data/01_bronze/`: 103 fontes oficiais, com SHA-256 e URL. Os PDFs não estão no git.
  - `data/02_prata/dispositivos_canonicos.jsonl`: 9.986 artigos, um JSON por linha,
    com URN (`BR:FED:PRES:LEI:6015:1973:ART-216-A`), caminho hierárquico,
    `situacao_vigencia` (VIGENTE / ALTERADO_COMPILADO / REVOGADO), histórico das
    alterações e `content_hash`. O texto federal vem do **Planalto**, o CNN vem do
    CNJ.
  - `data/03_ouro/`: 396 documentos **analíticos** (fichas, «protocolos de
    qualificação», cadernos de notas devolutivas, tabelas). São textos
    interpretativos, no estilo de quem escreveu com LLM.
  - `data/04_indices/`: grafo de remissões (`grafo_remissoes.json`, com 4.166
    arestas) e relatórios. O SQLite FTS5 e o índice vetorial **não estão no
    git**: precisam ser gerados pelos scripts do projeto.
- **Servidor MCP** (`src/mcp/server.py`, stdio, 10 tools): pesquisar, obter
  artigo exato, ler ficha Ouro, explorar o grafo, verificar provimento revogado,
  auditar citação, comparar federal/CNJ com o Ceará, gerar checklist. Depende do
  SQLite gerado e, no modo híbrido, de `onnxruntime` e `tokenizers`.

## Como se compara com o que já temos

| | Cartório Gestão (`base_normativa/` + `normativa.py`) | RAG jurídico |
|---|---|---|
| Normas | 40 normas, 7.003 artigos | 103 normas, 9.986 artigos |
| Estadual | **CN-MA (Prov. COGEX 28/2026)** e Lei MA 9.109/2009 | Ceará e Fortaleza (inútil aqui) |
| Fonte federal | ctresb/leis ← normas.leg.br (Câmara); **ainda não conferida** com a fonte oficial | Planalto |
| Busca | Léxica em memória, sem dependências; `consultar_norma` nos dois transportes | FTS5 + vetor ONNX + sinônimos |
| Vigência | Só detecta «(revogado)» no texto | Campo por artigo, com erros (abaixo) |
| Conferência de citação | Régua literal na qualificação de RI (`ri_qualificacao_ia`) | `verify_literal_quote()`: mesma ideia |

Há 30 normas em comum. Comparei artigo por artigo, sem as notas de alteração
entre parênteses. A maior parte das diferenças é de formatação. Sobraram **491
pontos** de divergência real (191 de palavra, 300 de trecho que só uma das bases
tem). A lista completa ficou na pasta de notas da sessão principal,
`rag-juridico-divergencias-texto.txt`. Os mais importantes:

**Onde a nossa base estava desatualizada.** Os quatro pontos já foram corrigidos pela fonte oficial em 11/12/2026, e na mesma leva entrou também o art. 206, § 6º, do CC (Lei 15.579/2026). O registro está no README da base.

- **CNN, arts. 191-A e 195-A a 195-D: Provimento CN nº 259, de 05/11/2026.** Trata
  da escrituração das despesas no Livro Diário Auxiliar e da fiscalização das
  receitas e despesas pelas Corregedorias. Nosso CNN foi convertido em 05/11 e
  não tem esses artigos. Isso interessa à conciliação e ao Livro Diário.
- **CC, arts. 757 a 802 (seguros):** revogados pela Lei 15.040/2024. O nosso
  arquivo ainda traz o texto, só com «Vide».
- **LGPD, art. 55-A:** a ANPD virou «Agência Nacional de Proteção de Dados» (Lei
  15.352/2026). O nosso arquivo ainda traz «Autoridade».
- **LRP, art. 53, §§ 3º e 4º:** direito de dar nome ao natimorto (Lei 15.139/2025).
  Não constam no nosso arquivo. Interessa ao RCPN.

**Onde a nossa base parece ter erro de conversão (Lei 9.492, Protesto):**

| Artigo | Nosso arquivo | RAG (Planalto) |
|---|---|---|
| art. 5º | «ordem lógica» | «ordem **cronológica**» |
| art. 17, § 3º | «Tomada definitiva» | «**Tornada** definitiva» |
| art. 21, § 3º | «retirar a letra» | «**retiver** a letra» |
| art. 28 | «harmonia… poder» | «**homonímia**… **puder**» |

Também há casos na LRP (art. 51: «art. 64» × «artigo 65»; art. 58: «definido» ×
«definitivo»; art. 117: «períodos» × «periódicos») e em outras leis. Vários
deles são da própria compilação da Câmara. Nenhuma das duas bases é a fonte
oficial: cada ponto se confere no Planalto/DOU antes de corrigir.

**Onde a base deles erra (motivo para não trocar a nossa pela deles):**

- **Vigência marcada errado:** o art. 8º da Lei 9.514 está como
  ALTERADO_COMPILADO, mas foi todo revogado pela Lei 14.430/2022. O texto revogado
  continua lá.
- **Parser frágil:**
  - «Art. 71-C.O processo…» virou o artigo «71-CO».
  - O título da seção seguinte fica colado ao fim do artigo.
  - O rodapé «Este texto não substitui o publicado no DOU» ficou dentro do último artigo.
- **Erros de OCR do próprio Planalto nas leis antigas:** «il» por «II»,
  «metragern», «deiiberações» (Lei 4.591), «requesitos» (Lei 5.474).
- **CNN:** o nosso tem trechos que o deles não tem (art. 507, § 8º; art. 235, § 3º).

## Aproveitar

| # | O quê | Como | Esforço |
|---|---|---|---|
| 1 | **Segunda fonte para conferir a nossa base**: o JSONL da Prata contra `base_normativa/` | Script de conferência nosso (escrito do zero, sem copiar código), que lista as divergências por artigo. Cada achado se confere no Planalto/DOU e corrige o nosso arquivo. Resolve em parte o «AINDA NÃO conferidas» do README. | 1 dia (script + teste); a conferência dos ~190 pontos de palavra é trabalho humano à parte |
| 2 | **Corrigir já os quatro desatualizados** acima (Prov. CN 259/2026, CC/seguros, LGPD 55-A, LRP 53) | Texto tirado da fonte oficial, não do RAG | meio dia |
| 3 | **Normas federais/CNJ que nos faltam** e que a casa usa: Lei 13.097/2015 (concentração na matrícula), CF (art. 236), CTN, Lei 8.245/1991, Lei 10.257/2001, Lei 12.651/2012 (CAR), Lei 5.709/1971 e Lei 6.634/1979 (estrangeiro e faixa de fronteira), Dec. 4.449/2002 (georreferenciamento), Lei 11.952/2009, DL 9.760/1946 e Lei 9.636/1998 (União/marinha), Lei 9.613/1998 (PLD), Res. CNJ 35/2007, Prov. CNJ 213/2026 (TIC), Res. CNJ 696/2026, ITNs ONR 02/2024, 03/2025 e 04/2026 | Baixar da fonte oficial, no nosso formato (um arquivo por norma, por causa do `update_manager.MAX_FILES`). A lista deles serve de **roteiro** e o texto deles de **conferência** | 1–2 dias para incluir uma leva de ~10 normas; cada uma pede nome e apelidos em `normativa.NOMES` |
| 4 | **Mapa de revogações do art. 556 do CNN** (`remissoes_revogacoes.json`: 42 incisos, 34 redirecionamentos) | Aviso no `consultar_norma` e na qualificação quando o modelo cita um provimento CNJ revogado (ex.: Prov. 65/2017 → CNN). O dado é derivável do art. 556, que já temos. O mapeamento deles é MIT: copiar com aviso, ou refazer | 1 dia |
| 5 | **Vocabulário de sinônimos de balcão** (`config/sinonimos_extrajudicial.yaml`, 44 grupos: «tirar o nome do protesto» → cancelamento, anuência…) | Ideia para a `busca_do_balcao` do WhatsApp. Melhor escrever a nossa lista com o que o balcão daqui pergunta; a deles é ponto de partida (MIT, com aviso) | meio dia |
| 6 | **Formato do registro** (URN estável, `situacao_vigencia`, `content_hash`) | Inspiração, caso um dia o índice passe a ser persistido. Hoje o índice em memória atende e não precisa mudar | só se houver necessidade |

## Não aproveitar

- **Camada Ouro (fichas, protocolos, cadernos de notas devolutivas, tabelas).**
  É interpretação jurídica de terceiro, escrita em estilo de LLM e sem revisão
  conhecida. Já contraria decisões da casa: a `OURO_NC_11` apresenta o teto de
  emolumentos do crédito rural (Lei 10.169, art. 2º, § 2º) como regra, e no MA a
  Corregedoria o afastou. As notas devolutivas daqui seguem o modelo do titular
  (fato + «Como cumprir» + fundamento). Pôr isso no contexto dos agentes
  misturaria doutrina alheia com norma.
- **Todo o recorte do Ceará:**
  - 12 diplomas estaduais e municipais (CNNR/CE, Portaria TJCE, leis do CE, ITBI de
    Fortaleza);
  - 46 dos 397 arquivos Ouro mencionam o CE;
  - a `TAB_04` de emolumentos do CE;
  - os `PROTO_12` a `PROTO_15`;
  - a tool `comparar_federal_cnj_vs_ceara`.
- **O servidor MCP e a busca híbrida.** Exigem gerar o SQLite e o índice com os
  scripts deles, e mais `onnxruntime`, `tokenizers`, `numpy` e um modelo da
  Hugging Face. Já temos `consultar_norma` integrado aos dois transportes, à
  qualificação e à base da ajuda. Um segundo servidor de normas duplicaria a fonte
  e não conheceria o CN-MA.
- **Os textos deles como substitutos dos nossos.** Os erros de vigência e de
  parser acima impedem isso. Servem para conferir, não para trocar.
- **Monitor de atualizações** (`monitoring_sources.yaml`). A parte do CNJ e do
  Planalto é ideia boa, mas a fonte que mais muda para nós é o TJMA, que bloqueia
  acesso automatizado (403, ver o README da base). Não resolve o nosso problema.

## Recomendação

**Não incorporar o projeto nem o código dele.** Usar o projeto como **fonte de
conferência e de roteiro**, nesta ordem:

1. **(Feito em 11/12/2026.)** Corrigir na `base_normativa/` os quatro pontos desatualizados, com o texto
   tirado da fonte oficial. O Prov. CN 259/2026 vem primeiro, porque toca o Livro
   Diário.
2. Conferir no Planalto os erros de palavra da Lei 9.492 e da LRP apontados acima.
3. Escrever um script nosso de conferência cruzada (base × JSONL da Prata), para
   rodar quando houver nova release deles, e registrar a conferência no README da
   base.
4. Depois, se o titular quiser, ampliar a base com a leva de normas federais e
   CNJ do item 3 e acrescentar o aviso de provimento revogado do item 4.

Esforço total dos itens 1 a 3: uns **2 dias** de desenvolvimento, mais a
conferência humana dos pontos de palavra. Se algum arquivo deles for copiado (por
exemplo, o mapa do art. 556 ou os sinônimos), manter o aviso de copyright e o
texto da licença MIT junto do arquivo.
