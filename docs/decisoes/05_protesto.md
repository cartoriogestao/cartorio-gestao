# Tabelionato de Protesto

Decisões do módulo de Protesto que valem para qualquer serventia: modelo do título e dos atos, ciclo apontamento–intimação–protesto–certidão, os arquivos da CRA (layouts medidos) e as APIs da CENPROT e da Resolve, com as armadilhas de contrato que foram medidas.

## Modelo de dados e livros

### O título é uma linha e cada ato é outra linha, com selo e custas próprios
**Regra.** `pt_titulos` guarda o título; `pt_atos` guarda apontamento, intimação, protesto, pagamento, desistência, cancelamento e arquivamento, cada um com o seu selo e as suas custas vindas do núcleo. A certidão tem tabela própria (`pt_certidoes`), porque a negativa não tem título.
**Por quê.** Uma tabela larga com uma coluna de selo e de fundo por etapa (o desenho do sistema anterior) fica com metade das colunas vazias e não se consulta. Duas tabelas e uma consulta respondem «que atos este título teve».
**No código.** `pt_schema.py`, `protesto.py`, `protesto_certidao.py`.

### A geometria do livro se conta por face, e o protocolo do protesto reinicia todo dia
**Regra.** A capacidade do livro se declara em `por_face` (nunca `por_folha`), e a contradição é recusada ao montar a série. O Livro de Protocolo do protesto tem numeração diária (`numeracao_diaria`): o contador zera sozinho e o sistema recusa fixá-lo à mão. O protocolo do título é `AAMMDD` + sequencial do dia e não se renumera.
**Por quê.** Num livro que escritura o verso, folha e face diferem pelo dobro, e foi essa ambiguidade que levou a lugar errado. Numeração contínua num livro diário faria o protocolo de hoje sair com um número de milhares.
**No código.** `livro_nucleo.py`, `escrituracao.py`.

### O encerramento diário se lavra também no dia sem movimento
**Regra.** O termo de encerramento é gravado com a faixa de números do dia, e o dia sem nenhum apontamento também recebe termo.
**Por quê.** O silêncio precisa estar escrito; dia sem termo não se distingue de dia esquecido.
**No código.** `nucleo_schema.py` (`nu_encerramentos_diarios`), `escrituracao.py`.

### Dois livros abertos na mesma série são recusados
**Regra.** O núcleo recusa abrir um segundo livro enquanto houver outro aberto na mesma série.
**Por quê.** Dois livros abertos ao mesmo tempo são a receita para o mesmo número de ordem sair em dois lugares.

### Onde o acervo não traz o número, a série vira pendência declarada
**Regra.** A carga semeia o contador pelo maior número que trouxe (nunca baixando). Para as séries cujo número o acervo não guarda (Registro de Protestos, Registro de Pagamentos), o próximo número é pendência que só o oficial informa, antes do primeiro ato.
**Por quê.** Sem semear, o primeiro ato novo nasce com o número 1 sobre um livro que já passou dele. Teste em banco vazio nunca vê esse defeito.
**No código.** `acervo_carga.semear_numeracao`, `implantacao.py`.

### O cancelamento exige motivo do catálogo mais fundamento escrito, e no Protesto não há gratuidade
**Regra.** O cancelamento exige uma das hipóteses do catálogo (pagamento, ordem judicial, anuência do credor, erro do apresentante) **e** o fundamento do caso. **No Protesto não há gratuidade — só o diferimento.** A única exceção é o cumprimento de mandado judicial de gratuidade da justiça, com o motivo escrito e o mandado anexado no mesmo lançamento; qualquer outra gratuidade se recusa, e a anuência da CENPROT não se responde com custa zero. «Título apresentado em duplicidade» é irregularidade do contrato da CRA, e não isenção, e se registra como tal.
**Por quê.** Decisão da serventia de origem (05/11/2026): o emolumento do Protesto é pago pelo devedor, e o diferimento já cobre quem não paga no protocolo. Um cadastro único («erro material») ou texto livre faz o livro não explicar o que aconteceu; duplicidade e permuta não são isenção legal.
**Fundamento.** Lei 9.492/1997 (hipóteses de cancelamento); CPC art. 98, § 1º, IX, e a tabela de emolumentos para a isenção por mandado (norma estadual — TJMA, Tabela XVII, item 17.8; confira a tabela do seu estado).
**No código.** `protesto.CATALOGO_CANCELAMENTO`; `atribuicoes_web._so_a_gratuidade_do_mandado`; `cenprot_web` (anuência sem custa zero).

## O ciclo do título

### O apontamento é o primeiro ato e não se faz junto com o cadastro
**Regra.** Cadastrar o título não lavra nada (fica `RECEBIDO`); o apontamento, com lugar no livro, número de ordem, selo e custas, é o ato seguinte, na ficha.
**Por quê.** Juntar os dois numa tela faria o balcão apontar sem querer, e apontamento não se desfaz.
**Fundamento.** Lei 9.492/1997, art. 3º.
**No código.** `protesto.py`.

### O aviso é o instrumento; a intimação é o ato
**Regra.** O aviso se emite quantas vezes for preciso (vários por título), com o endereço congelado no aviso. A intimação pessoal só se lavra quando a entrega é confirmada; tentativa frustrada não lavra nada. O motivo de não-entrega sai de catálogo com duas marcas que valem regra: «vai direto a edital» e «conta tentativa e pede outra».
**Por quê.** Lavrar na tentativa deixaria o título intimado sem ninguém intimado, e o protesto sairia em cima disso. O endereço congela porque a tentativa de hoje foi para aquele lugar.
**No código.** `protesto_aviso.py`.

### O edital é tratado como rotina, e é registro numerado com teor congelado
**Regra.** O edital recebe número do exercício, teor congelado e hash, e lavra a intimação por edital. A tela põe a fila do edital primeiro.
**Por quê.** Medido no acervo, o caminho comum é a tentativa sem ninguém em casa seguida de edital. Edital que só existe como texto digitado num campo não se confere depois.
**No código.** `protesto_aviso.py`.

### O sistema não calcula o tríduo nem decide se o prazo venceu
**Regra.** As telas mostram a data da intimação e quantos dias correram — contagem, e não juízo. Sem data, a contagem é `None` (traço), nunca zero. Há teste que recusa nomes como `venceu_o_prazo` ou `pode_protestar`.
**Por quê.** Contar o prazo é decisão jurídica do oficial; zero afirmaria «intimado hoje».

### «A protestar» lista os intimados sem ato posterior e lavra só os marcados
**Regra.** A fila é de títulos intimados sem nenhum ato depois da intimação (pela ordem dos atos, e não só pela situação). Lavra apenas os marcados, cada um na sua própria transação; o lote (como o recebimento de remessa) não sela nem cobra, e os atos aparecem em `atos_sem_selo` e `atos_sem_cobranca`.
**Por quê.** Protesto não se desfaz: um clique não pode valer vinte atos. Selar em lote seriam dezenas de chamadas de rede dentro de `BEGIN IMMEDIATE`, travando a casa.

### A sustação bloqueia três atos, e o revogado volta ao alto da fila
**Regra.** Título sustado não pode ser pago, protestado nem retirado; a recusa diz juízo, processo e data. Juízo e processo são obrigatórios ao registrar. Revogada a sustação, o título aparece no alto do «A protestar», porque deve ser protestado até o primeiro dia útil seguinte ao **recebimento** da revogação, sem nova intimação. O sustado tem tela própria.
**Por quê.** Sem a sustação registrada, a lavratura em lote ofereceria um título que o juiz mandou parar. O revogado tem dois atos após a intimação e sumiria da fila comum, justo o que tem um dia de prazo.
**Fundamento.** Lei 9.492/1997, art. 17, §§ 1º e 2º.
**No código.** `protesto.ATOS_QUE_A_SUSTACAO_BLOQUEIA`.

### Sustação e efeito suspensivo são institutos diferentes
**Regra.** Sustação chega antes do protesto e impede o ato; efeito suspensivo chega depois e suspende a publicidade. O protesto suspenso continua na certidão positiva, com a nota de que os efeitos estão suspensos (juízo e processo).
**Por quê.** Tirar o protesto da certidão seria mentir do outro lado: ele existe no livro.

### O termo do protesto se compõe de frases inteiras e congela no ato
**Regra.** O texto que vai ao Livro de Registro de Protestos é modelo editável no catálogo (formato `CHAVES`), com a frase do edital montada dos fatos — uma vez, terminada em ponto — e só quando a intimação foi por edital. O termo congela no ato; corrigir é averbar.
**Por quê.** O livro saía sem o texto do ato. A frase de edital em intimação pessoal afirmaria publicação que não houve. Afirmação jurídica fixa no texto padrão (ex.: a certificação da dívida ativa) é decisão de quem assina, não do código.
**Fundamento.** Lei 9.430/1996, art. 9º-A (protesto de CDA).
**No código.** `protesto_termo.py`.

### O instrumento de protesto confere os dez itens da lei e declara os que faltam
**Regra.** O instrumento se monta dos requisitos legais e vai ao catálogo de modelos. `conferir()` diz item a item o que o título preenche; item sem fonte (ex.: endereço do apresentante, que a remessa da CRA não traz) aparece como faltante, e os itens só aplicáveis à letra de câmbio aparecem como «não se aplica». A dispensa do parágrafo único só se afirma se a cópia do título estiver de fato arquivada (pergunta-se ao banco). O teor congela porque vai ser assinado; segunda via é outra linha.
**Por quê.** Papel assinado que omite item da lei só mostra o defeito quando contestado. Teor remontado faz a assinatura deixar de conferir.
**Fundamento.** Lei 9.492/1997, arts. 20 e 22 (e parágrafo único); LUG, arts. 56 a 58.
**No código.** `protesto_instrumento.py`.

### A certidão tira o tipo do que a busca achou, e só protesto lavrado conta
**Regra.** Negativa nunca sai sobre quem tem protesto; o tipo vem do resultado, nunca do pedido. Apontamento não é protesto. A busca roda de novo na emissão, o teor congela, numeração por exercício com sha256. A busca por nome usa coluna normalizada (`nome_norm`) por função Python única.
**Por quê.** Negativa errada faz o banco emprestar e não se desfaz. `UPPER`/`LOWER` do SQLite são ASCII e não acham nome acentuado.
**No código.** `protesto_certidao.py`, `pt_schema.normalizar_nome`.

## Arquivos da CRA (layout de 600 posições)

### O tipo do arquivo se lê do cabeçalho, nunca da pasta
**Regra.** As posições 53–61 do cabeçalho (origem + destino + tipo) dizem se é remessa, retorno, confirmação ou andamento. A desistência tem layout próprio e é recusada pelo leitor de 600 com a mensagem do tamanho achado.
**Por quê.** Medido: há remessa guardada em pasta de retorno e retorno em pasta de desistência; lido com o layout errado, nada bate.
**No código.** `protesto_arquivo.py`.

### O layout foi medido contra o acervo, e campo não identificado fica `reservado_NNN`, lido como texto
**Regra.** No registro de título o primeiro bloco de nomes é o cedente e o segundo o devedor. O documento tem 14 posições com zeros à esquerda e quem diz se é CPF ou CNPJ é o campo de tipo ao lado (001 = CNPJ, 002 = CPF). `99999999` é «sem vencimento»: lê-se como vazio e reescreve-se como `99999999`. Campo cujo sentido não foi medido chama-se `reservado_NNN` e é lido como texto; há teste que impede batizá-lo sem medir.
**Por quê.** Cortar zeros faz CNPJ iniciado por zero perder um dígito. Ler reservado como número destrói a estrutura na reescrita. Nome bonito em campo desconhecido finge conhecimento.

### A prova do layout é o ida e volta byte a byte
**Regra.** Ler um arquivo real e reescrevê-lo tem de sair idêntico, inclusive nos campos reservados. Arquivo com mais de um lote emendado é recusado pelo escritor, que manda separar os lotes. O arquivo sai em ISO-8859-1.
**Por quê.** O ida e volta achou defeitos que nenhuma conferência campo a campo pegou (fronteira do bairro do devedor, rodapé, a marca de sem vencimento). Escrever a partir de multi-lote perderia os lotes de trás em silêncio; acento em dois bytes empurra a linha.

### O rodapé da remessa conta registros; o do retorno conta títulos
**Regra.** Remessa e confirmação: o rodapé conta registros (cabeçalho, títulos e rodapé). Retorno e andamento: conta títulos, em 4 dígitos a partir da posição 54. São dois campos com nomes diferentes.
**Por quê.** Lido com a largura e o sentido errados, o rodapé dava sempre o mesmo número e a conferência acusava «arquivo truncado» em arquivos bons — alarme que soa sempre ninguém ouve.

### Confirmação e andamento são compostos, e não transcritos
**Regra.** Confirmação e andamento são o layout da remessa com o bloco 446–485 do retorno (protocolo, ocorrência, data de entrada, data da ocorrência). A composição recusa faixa que não cubra exatamente o bloco.
**Por quê.** Transcrever criaria outro lugar para a mesma medida divergir; composto, a correção chega sozinha.
**No código.** `protesto_arquivo.TITULO_NA_CONFIRMACAO`, `RODAPE_RETORNO`.

### A remessa se separa em lotes, entra uma vez só e um título ruim não derruba os outros
**Regra.** Um arquivo pode trazer vários lotes de apresentantes diferentes: separa-se por lote antes de tudo, cada lote vira uma remessa com sua confirmação. `UNIQUE(hash_arquivo)` sobre o conteúdo normalizado (CRLF/LF) impede receber duas vezes. Conferir e receber são dois passos, e conferir não grava. A chave de origem é a posição no lote, não o nosso número. A confirmação confirma só o que entrou.
**Por quê.** Ler só o primeiro cabeçalho atribuiria os títulos dos outros lotes ao primeiro apresentante, e o erro só apareceria no retorno. O nosso número se repete entre apresentantes. Receber duas vezes apontaria tudo de novo.
**No código.** `protesto_remessa.py` (`pt_remessas`).

### Título sem vencimento e espécie fora do esquema entram com aviso
**Regra.** Data de vencimento não é obrigatória na conferência (certidão de dívida ativa chega sem ela; o próprio contrato tem irregularidade para o caso). Espécie usada no acervo e ausente do XSD é aceita com aviso; código interno do sistema anterior não entra no vocabulário oficial.
**Por quê.** Recusar faria o balcão digitar à mão títulos que a Central mandou; aceitar em silêncio mandaria dado inválido de volta.
**No código.** `protesto_cra.py` (espécies, irregularidades e ocorrências dos XSDs oficiais).

### O retorno sai do que foi lavrado, sempre em par com o andamento
**Regra.** A ocorrência do retorno vem do ato (protesto, pagamento, desistência, cancelamento); ato informado ganha `retorno_id` e o arquivo inteiro fica gravado. Retorno e andamento saem juntos. Na dúvida sobre um campo, imita-se o que já foi aceito pela Central (ex.: o andamento desta casa sempre levou ocorrência `0`; o campo de valor de evento sai zero). A letra da posição 566 é convenção de cada casa (A, P ou branco são aceitos): o sistema usa a do histórico do apresentante e, sem histórico, recusa e pede a letra.
**Por quê.** Nada sai duas vezes, e quando a Central reclamar é o teor gravado que se lê. Antes de «consertar» uma diferença entre dois arquivos, confirma-se que falam dos mesmos títulos.
**No código.** `protesto_retorno.py` (`MARCA_POR_APRESENTANTE`, `OCORRENCIA_DO_ANDAMENTO`).

### A desistência tem layout próprio de 127 posições e não se aplica sozinha
**Regra.** Cinco tipos de registro (0, 1, 2, 8, 9), sequencial nas últimas 5 posições, soma de valores conferida no rodapé; a contagem do registro 8 (o dobro dos títulos, medido) gera aviso e não recusa. O protocolo do arquivo acha o título; cada título é marcado pelo oficial. Arquivo repetido não é recusado (aplicar duas vezes não faz nada), mas é gravado uma vez. O sistema não escreve este arquivo: ele só chega.
**Por quê.** Desistência não aplicada é protesto contra quem o credor desistiu de protestar; aplicada por engano é protesto que deixa de sair. O layout foi provado em acervo de outro estado: layout é nacional, convenção não.
**No código.** `protesto_desistencia.py`.

### A imagem do título só se prende pela dupla chave
**Regra.** O pacote de imagens se casa ao título por nosso número **e** documento do devedor; a recusa diz qual das duas falhou. Conferir não grava; o mesmo pacote não entra duas vezes (sha256).
**Por quê.** O nosso número se repete entre apresentantes; prender pela metade mostraria ao devedor a dívida de outro.
**No código.** `protesto_imagens.py`.

## CENPROT: chave única e arquivos

### A serventia calcula a chave de 23 dígitos do título da CRA; guarda a que a Central devolve nos outros
**Regra.** A chave é IBGE da comarca (7) + sequencial (7) + verificador (1) + código do cartório (2) + data do apontamento `AAMMDD` (6). Ela não vem por nenhum arquivo da CRA. O título de origem CRA a recebe ao ser apontado, pela regra do layout oficial (`Layout_Cenprot_XML` v1.23 ed2, Anexo I, p. 11 e 12): soma das unidades dos produtos pelos fatores, verificador igual a 10 menos a unidade da soma e, se der 10, 1. O sequencial é o seguinte ao maior já usado; título do mesmo protocolo fica com a chave do outro. A regra é igual para toda serventia, e a casa só informa o IBGE e o código CRA em Configurações; sem eles, o título é apontado sem chave. Chave já gravada nunca muda, e não se recusa chave gravada ou recebida pelo verificador. O título de origem CENPROT fica com a da Central, e o título que ficou sem chave pode recebê-la do XML diário do CENPROT, ao lado do nosso protocolo. O importador grava em `pt_titulos.chave_cenprot` com três guardas: o arquivo é desta serventia (comarca e cartório do cabeçalho), o casamento é por protocolo **e** nosso número (ou valor), e chave já gravada não se sobrescreve. A única exceção é do oficial, título a título (PR006, 25/11/2026): parte do acervo do E-Ofício está na Central com outra chave, porque a que veio na carga foi composta pelo E-Ofício e nunca foi a da Central. `protesto_cenprot.trocar_pela_chave_da_central`, pela ferramenta `tools/trocar_chave_pela_da_central.py`, grava a chave que a Central já usa. Ela recebe a lista conferida (título, chave antiga, chave da Central) e só grava se todos os pares passarem: a chave é desta casa, a gravada hoje é a antiga dita, a nova não é de outro título e nenhum título fora da lista fica com a antiga.
**Por quê.** A regra é a do layout, e ele proíbe mudar a chave. As chaves antigas nem sempre a seguem: o sistema anterior gravava 0 quando a unidade era zero (113 das 1.237 chaves distintas desta casa), e em XML reais de outra serventia o verificador é a própria unidade. Por isso se calcula só a chave nova. Nem protocolo nem nosso número são nacionais: sem as guardas, o arquivo da serventia vizinha escreveria chaves alheias nos nossos títulos.
**No código.** `protesto_cenprot.py`.

### O protesto do E-Ofício só vai ao XML P pela lista conferida do oficial
**Regra.** O arquivo diário continua sem os atos de origem EOFICIO. O protesto do acervo que a Central só tem como apontado sai pela tela «P do acervo», só do administrador: ele cola o protocolo e a chave que a Central mostra, com a data da conferência (até 7 dias) e a afirmação expressa. Entra o protesto vivo cujo protocolo **e** chave são os nossos, do título PROTESTADO, sem outro ato vivo, sem ordem judicial em vigor e ainda sem arquivo; título irmão da mesma chave que não possa ir junto segura os dois. Vale tudo o que o arquivo diário exige, inclusive o instrumento assinado. São até 20 por arquivo, e uma linha que não passa impede o arquivo inteiro. O título que a Central não tem fica de fora.
**Por quê.** A listagem da Central mostrou protestos do acervo sem o P (PR006). Mandar o acervo inteiro repetiria protesto que já está lá; e P com chave que não é a da Central cria um segundo título. A chave igual nos dois lados é a prova de que se fala do mesmo título, e por isso o ausente não entra.
**No código.** `protesto_cenprot_acervo.py`; `atribuicoes_web.protesto_cenprot_acervo`.

### Dois devedores pela CRA são um título: um protocolo, uma chave e um lugar no livro
**Regra.** A posição 297 da linha da remessa é o número de controle do devedor. «1» é título novo; outro valor é o devedor seguinte do título da linha anterior, como no sistema anterior. O devedor seguinte continua sendo um título aqui, com o protocolo, a chave e o lugar no Livro de Apontamento do primeiro, e o motivo do protesto vem da linha do primeiro. A liga só se faz se a linha anterior entrou, se o número não se repete no título e se nosso número, número, espécie, emissão, vencimento, valor e saldo batem. Sem isso, a linha fica como título separado e a conferência avisa.
**Por quê.** Medido no acervo: 34 pares, todos na mesma forma. Pôr duas pessoas sem relação no mesmo protocolo é pior que deixar dois protocolos. O protocolo novo é o maior do dia mais um, sob trava, e `pt_protocolos_emitidos` impede repetir o número.
**No código.** `protesto_remessa._ligar_devedores`, `protesto.lancar_apontamento`.
**Substituída em parte em 04/12/2026** pela decisão seguinte: a ligação e o apontamento ficam como aqui; o resto da vida do título, não.

### O título com mais de um devedor é um título só em todos os atos (04/12/2026, substitui o desenho de 30/10)
**Ordem do titular (04/12/2026):** «corrige agora, cria pr e manda hotfix», pelo «caminho B». Desde 30/10, cada devedor seguinte seguia como título próprio depois do apontamento, e os atos saíam em dobro: dois registros no Livro de Protesto, dois selos 17.1 e 17.2, dois instrumentos e dois devidos por par.
**Regra.** O devedor seguinte continua em `pt_titulos`, mas é acessório do principal.
- Cada devedor tem o seu aviso, a sua intimação e a sua certidão de intimação. O 17.2 e o selo saem uma vez por protocolo, no primeiro ato de intimação do grupo; as outras intimações apontam para ele (`pt_atos.ato_principal_id`) e não cobram, não diferem nem selam, nem por selo digitado à mão.
- O protesto, o pagamento, a desistência (inclusive a da CRA), o cancelamento, a sustação, o efeito suspensivo e as revogações se lançam no principal e valem para o grupo: um lugar no livro, um selo, um devido e um instrumento com todos os devedores. O acessório recebe a cópia do ato, no mesmo lugar e sem selo, item nem devido. Lançado direto no acessório, o ato é recusado com a frase que leva ao principal; a ficha do acessório mostra o link do principal.
- PIX e boleto também são do principal: registrar PIX ou emitir boleto na ficha do acessório é recusado, e a baixa de boleto do acessório vira pendência.
- O protesto do grupo exige cada devedor intimado, com prova e fora do prazo dele. O titular decidiu em 04/12/2026 intimar cada devedor («Cada devedor»), em vez de protestar com a intimação de um só na obrigação solidária, que a Lei 9.492/1997, art. 14, § 2º, e o CN-MA, art. 919, § 5º, permitiriam.
- Quem conta atos (filas do selo, do instrumento, repasse, livros, PLD, roteiro) conta o grupo uma vez. A correção de ofício que torna sem efeito o ato do principal exige a cópia na mesma proposta.
- O par do acervo do E-Ofício sem ligação (`tbAvisoProtesto:*`) se reconhece pelo protocolo, número e nosso número; depois do SQL de ligação do titular, segue pela ligação, sem mudar de grupo.
- O devido anulado pela correção do titular fica CANCELADO em `pt_emolumentos_diferidos` e não se cobra.
- Não mudaram: retorno e confirmação à CRA, CENPROT e o arquivo de custas (que leva o protocolo uma vez por devedor; fica para medir).
**Por quê.** A unidade do protocolo é o documento, e não a pessoa (Lei 9.492/1997, art. 5º; CN-MA, art. 894); todos os devedores figuram no termo do protesto do título (Lei 9.492, art. 21, § 4º); o 17.1 é sobre o valor do título e o 17.2 é «por título» (Tabela XVII, tabela 2026, Res. GP 143/2025). Medido na réplica: 36 pares.
**No código.** `protesto_grupo.py`; `protesto.lancar_*`; `protesto_posteriori.diferir`; `protesto_pix.registrar`; `protesto_boleto._porque_nao`; `correcoes_de_oficio.AtoSemEfeito`; `tests/test_protesto_titulo_varios_devedores.py`.

### O arquivo de emolumentos tem formato medido e valores somados da tabela
**Regra.** Texto separado por `|`, com cabeçalho `nm_chave|vl_retirada|vl_cancelamento|cd_ibge|nr_cartorio|dt_movimento`, data `AAAAMMDD`, CRLF e sem BOM. Retirada = parte fixa + faixa do item de liquidação/desistência pelo valor do título; cancelamento = parte fixa + faixa do item de protesto pelo valor. A parte fixa é somada da tabela vigente (não é número escrito), e um teste amarra a soma ao valor medido em arquivo real (norma estadual — TJMA; os itens e faixas são da tabela do seu estado).
**Por quê.** Número inventado em arquivo que vai à Central é pior que arquivo nenhum. Somar itens até «fechar» um número sempre fecha: a composição só valeu quando um arquivo real nomeou os itens.

### O edital eletrônico tem convenções próprias dentro do mesmo arquivo
**Regra.** O documento do devedor vai **com máscara**; o valor aparece em duas formas no mesmo registro (vírgula e ponto); o nome leva data `DDMMAAAA` (o de emolumentos usa `AAAAMMDD`); `finalidade` é o motivo da não-entrega e fica vazio sem motivo; `numerotitulo` é o número do título, não o nosso número. A fonte são os editais já publicados; gerar o arquivo não publica edital.
**Por quê.** Cada convenção foi medida em exemplar real; usar a regra de um arquivo no outro quebra sem aviso. Motivo inventado afirma sobre a pessoa o que ninguém apurou.

## APIs das Centrais

### Credencial fora do banco e chamada de rede fora da transação
**Regra.** Senha, token e chave de cada Central ficam em arquivo próprio na pasta de dados (fora do backup), com o ambiente fazendo parte da chave. Nenhuma chamada de rede acontece dentro de `db.transaction()`. Falta de credencial é recusa com frase para o balcão, não HTTP 500.
**Por quê.** O banco viaja no backup. Trinta segundos de rede segurando `BEGIN IMMEDIATE` põem a casa no `busy_timeout`.
**No código.** `centrais_cred.py`.

### As APIs não lavram ato: trazem, levam e informam
**Regra.** Cancelamento, protesto, intimação e certidão continuam sendo lavrados no módulo de domínio, com suas recusas. A tela da Central só informa o que já foi lavrado; decidir e enviar são dois botões, e enviar não é do balcão. A decisão judicial da CENPROT só se baixa; quem registra a ordem (com a data do recebimento) é o oficial.
**Por quê.** Avisar e preparar; quem assina decide. Um clique que decidisse e mandasse faria respostas saírem sem ninguém olhar.

### CRA21 (SOAP): HTTPS forçado, namespace por ambiente, parâmetros posicionais
**Regra.** O endereço é forçado para HTTPS e não lido do WSDL (o de homologação declara `http://` e a autenticação é HTTP Basic); há teste que avisa se o WSDL for corrigido. O namespace muda entre produção e homologação. Em `rpc/encoded` a ordem dos parâmetros é posicional e é conferida contra o WSDL. `userArq` é o nome do arquivo FEBRABAN, não o conteúdo. O teste de ligação usa `BuscarApresentante` (única operação sem parâmetro), porque pedir remessa a marcaria como baixada. `ConsultaAutorizacao` vai com `marcarBaixado` desligado por padrão. As operações que dependem de `userDados` (inclusive Confirmação e Retorno) não têm botão enquanto o conteúdo não for medido em homologação. A remessa devolvida pela API vem em XML com atributos FEBRABAN e precisa de adaptador; não se passa o XML cru ao leitor de 600 posições.
**Por quê.** Senha não viaja em texto puro. Namespace ou ordem errados fazem a Central responder sobre outra coisa, sem erro. Apontar o que se leu errado aponta títulos que ninguém apresentou.
**No código.** `cra21_api.py`, `cra21_web.py`.

### API da CENPROT: cada caminho tem a sua convenção, e o teste lê o contrato
**Regra.** Os testes abrem o `swagger.yaml` e comparam. A mesma API tem três convenções de data/paginação (`data_inicio`/`pagina`; `dt_inicio`/`dt_fim` obrigatórios; `dt_ocorrencia_de`/`page`/`per_page`); anuências exigem `data_inicio` e `data_fim` embora o contrato diga opcional. O corpo vai cru (array) nos `processar` e embrulhado (`{"pedidos": [...]}`) no `protocolar`; tetos de lote 1.000 e 50. Os obrigatórios se conferem antes da rede (a Central responde 500 sem dizer qual faltou), com o gêmeo legado como fonte quando o schema novo cala. O token vem em `token` (não `access_token`) e nunca se ecoa em mensagem. Nas listas, 404 significa «nenhum». O teor da anuência pode vir aninhado e é procurado em qualquer nível. O ambiente entra na chave única das pendências (homologação e produção usam o mesmo intervalo de códigos). Em caso de nome divergente no contrato (`cd_pedido` × `nr_pedido`; nome de campo com aspas e espaços na lista `required`; chave declarada com 23 e exemplificada com 25), vale a restrição e o exemplo que separa, marcado A CONFERIR em homologação.
**Por quê.** Parâmetro desconhecido a Central ignora: a tela pediria um mês e receberia tudo. Sem o ambiente na chave, a pendência real não entraria, sem erro.
**No código.** `cenprot_api.py`, `cn_schema.py`, `cenprot_pendencias.py`, `cenprot_web.py`.

### Anuência e cancelamento seguem o caminho do contrato
**Regra.** Quem anui é o credor; quem pede o cancelamento é o interessado, e é quem paga. Responder à anuência diz «aprovo» e «quanto custa cancelar», e não baixa o protesto. A cotação vem sugerida pela custa de cancelamento da tabela, com a origem dita na tela. O sistema recusa informar o cancelamento à Central antes de o título estar CANCELADO no livro. Código de situação não documentado no contrato fica A CONFERIR.
**Fundamento.** Lei 9.492/1997, art. 26.

### Renegociação responde a custa de cancelamento, não a de retirada
**Regra.** A casa não aceita nem recusa a proposta do devedor: responde `vl_custa` = custa de cancelamento. Um teste exige que a função da renegociação use o cancelamento e a do pedido de protesto use a retirada. Sugestão sem cálculo devolve `None` com motivo, nunca zero. Como a Central recusa item a item dentro de uma resposta 200, a conferência (lote vazio, acima do teto, item sem código ou sem custa) é antes da rede e diz qual item.
**Por quê.** Trocar os dois valores mandaria ao devedor um preço errado que só apareceria no balcão. Zero em campo de dinheiro afirma «não custa nada».

### A Intimação Digital (Resolve) é outra API e não lavra a intimação
**Regra.** Contrato próprio, chave `x-api-key`, três ambientes (testes, homologação, produção), com testes como padrão da tela. Uma linha por intimação, não por título. O `INTIMADO` da plataforma é ciência do devedor; a intimação que permite o protesto continua sendo o ato lavrado na ficha. Não vão títulos sustados, pagos, retirados, protestados, cancelados ou desistidos. Valor em centavos é convertido para reais com duas casas. `nrChave` (23 dígitos) é obrigatório. `tipoDocumento` só existe no devedor; o apresentante vai com nome e documento ou não vai. O sistema não manda contato que a casa não tem. A casa avisa à Central pagamento, intimação feita por outro meio e cancelamento. Histórico (com assinatura HMAC) e PDF do comprovante são a prova da tentativa antes do edital; o PDF não se guarda no banco. Cancelamento de lote inteiro não tem botão.
**Por quê.** Mensageria sobre título sustado cobraria quem o juiz mandou parar. Mandar o inteiro cobraria cem vezes o valor na casa do devedor.
**Fundamento.** Lei 14.711 (intimação eletrônica).
**No código.** `resolve_api.py`, `rs_schema.py`, `resolve_intimacao.py`, `resolve_web.py`.

### Entre a Resolve e o edital: 3 dias úteis, segunda ida e confirmação
**Regra.** (1) A Intimação Digital se espera só até o fim dos 3 dias úteis do envio; no dia útil seguinte o edital fica liberado, desde que a Resolve tenha sido consultada depois do prazo. (2) Quando o aviso voltou por «Ausente» ou «Fechado», o edital pede também uma segunda ida ao endereço, em outro dia. (3) Mensagem ENTREGUE sem a confirmação do devedor não vale como intimação e segue para o edital. Fora disso, o edital só sai com o motivo escrito, que fica no ato. A intimação digital já lavrada pela entrega, antes de 22/12/2026, continua valendo como prova.
**Por quê.** Decisão do oficial em 22/12/2026: não atrasar o protesto além do que a norma pede e chegar ao edital com a prova de que os meios se esgotaram.
**Fundamento.** Lei 9.492/1997, art. 14, §§ 3º e 4º; CNN, art. 368, § 1º; CN-MA, arts. 919, § 2º, 921, § 6º, II, e 922.
**No código.** `protesto_aviso.depois_da_nao_entrega`.

### A IA lê a carta de anuência em sombra; a regra compara e a pessoa avalia (23/12/2026)
**Regra.** A leitura de documento do protesto por IA passa por um caminho só (`protesto_ia`): máscara antes de subir, documento como dado e nunca como instrução, chamada sem ferramenta, resposta em molde fechado, e cada valor com o trecho escrito na carta letra por letra. A nota que o modelo dá a si mesmo não se usa. Quem conclui é a regra, comparando número, credor, devedor e valor com o título; dúvida nunca vira «confere». A leitura não cancela, não fecha pedido, não cobra, não sela e não fala com a Central. Ela fica ao lado do pedido, e a pessoa abre a carta e diz se estava certa. A rotina nasce desligada; sem «pode agir», não abre anexo e nada sobe. Só título PROTESTADO com pedido em aberto. Teto do dia em cartas (10) e em dólares (1,00).
**O ZIP da CRA.** A carta chega num ZIP. O sistema o abre só em memória, só o que veio da CRA, com teto de tamanho e de arquivos; ZIP com senha, fora do teto ou com mais de um PDF não se abre. **Vale quando o titular ligar o «pode agir»**: a regra dos agentes de não abrir ZIP continua para os agentes.
**Por quê.** A carta é texto de terceiro: pode errar o título, trazer ressalva ou trazer ordem ao leitor. O erro grave é dizer «confere» para a carta errada, e é ele que o placar conta. Assinatura e poder de quem assina são conferidos por pessoa.
**Para sair da sombra.** Cinquenta cartas avaliadas, nenhum erro grave e 98% certas, ou trinta dias; e decisão do titular.
**LGPD.** Titulares: credor, devedor e quem assina. Base legal: LGPD, art. 7º, II. Operador: Anthropic, com transferência internacional e retenção padrão de 30 dias. Sai o texto da carta com nomes, documentos, endereço e telefone trocados por marcas; em `ia_uso` ficam só os números da chamada, e o conteúdo fica em `pt_ia_leituras`, na casa. Não há decisão automatizada.
**Fundamento.** Lei 9.492, art. 26, § 1º; Código de Normas do MA, arts. 170 a 173 (IA supervisionada, uso listado, dado minimizado).
**No código.** `protesto_ia.py`, `protesto_ia_anuencia.py`, `pt_ia_leituras`, `ia_catalogo.py`.

## O que o sistema deliberadamente não faz

### Não gera o boleto do aviso
**Regra.** O registro do aviso existe; o código de barras não, porque o dígito verificador do campo livre e o fator de vencimento não se reproduziram em busca exaustiva.
**Por quê.** Código de barras errado é boleto que o leitor aceita com o dinheiro indo para o lugar errado.

### Não constrói função do sistema anterior sem dado que mostre uso
**Regra.** Antes de reproduzir um item de menu do sistema legado, procura-se o dado no banco; tabela ausente ou coluna zerada indica que a casa nunca usou (ex.: monitoramento de devedor, exportação a birôs de crédito, arquivo bancário, repasse ao apresentante, autorização de cancelamento quase sem uso). Relatórios de prestação de contas ao tribunal exigem a norma lida antes de construir.
**Por quê.** Três telas não são medida de frequência; fluxo de outro estado (pagamento no banco) não se aplica onde o pagamento é na serventia.
