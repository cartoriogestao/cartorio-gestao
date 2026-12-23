# Novidades por versão

O que cada versão publicada trouxe, do mais novo para o mais velho. O detalhe
técnico de cada mudança — o que foi medido, o que se decidiu e por quê — está em
[`tecnico/`](tecnico/README.md).

Uma instalação em uso recebe as versões como pacote `.cgu` (tela
**Atualizações**). Cada pacote leva tudo o que as versões anteriores trouxeram:
não é preciso aplicar uma por uma.

## Próxima versão

- **Cobrança por voz dos avisos pendentes (desligada).** Programa novo, para o servidor Windows, que chama em voz alta, pelo primeiro nome, o escrevente com pendência nos avisos: aviso da gerência, tarefa crítica ou vencida, caixa aberto, gratuidade sem comprovante fora do prazo, pedido do ONR parado e selo sem pagamento. Diz só o tipo e a quantidade, nunca nome de parte, protocolo ou título de aviso. Usa a voz do próprio Windows, só lê o banco e nasce em ensaio, sem som; quem instala é o oficial, à parte da atualização ([`COBRANCA_POR_VOZ.md`](COBRANCA_POR_VOZ.md)).

## 3.7.24 — Desistência e automação do Protesto com travas, inteiro teor com requerimento e Livros de Protocolo encerrados sozinhos

Inclui todas as mudanças posteriores à 3.7.23. O pacote parte da 3.7.23 (`--desde v3.7.23`).

- **Caixa.** O protocolo aberto na tela do Caixa já nasce com a chave do acompanhamento (antes ela só nascia na primeira impressão), e a ficha oferece «Trocar o código»; é ela que o cliente usa para se identificar no WhatsApp. A faixa 17.4 passa a se chamar «liquidação ou desistência», e não «cancelamento», que levava o balcão a escolhê-la para cancelar um protesto (o cancelamento cobra a do 17.1). O caixa fechado que confere não gera mais achado nem item na Checklist do dia; o que tem problema vira tarefa da Gestão, e a verificação que não consegue medir avisa em vez de dar o caso por resolvido.
- **Selo — o protocolo misto paga pelo item.** Na casa um só protocolo reúne atos e certidões de qualquer atribuição, e a lista do selo recusava, por «atribuição incompatível», o protocolo de outra atribuição que tinha o item pago e saldo (por exemplo, a certidão do RI paga num protocolo de Notas). Agora decide o item pago (código exato ou família) com saldo: continuam fora só o protocolo encerrado, o que não tem item do grupo pedido e o que não tem saldo. A atribuição do protocolo aparece só como informação («protocolo de NOTAS»); havendo um único protocolo que serve, ele já vem marcado e a escrevente confirma. O selo do 16.42 deixa de exigir protocolo do RI. Decisão do titular de 03/12/2026; já aplicado na produção por hotfix no mesmo dia.
- **Selo — retificador do Registro de Imóveis e trava da base de cálculo.** O selo que saiu com a base errada pode ganhar o selo retificador antes do cancelamento no Portal do Selo, que pede o número do retificador já emitido; antes, uma ordem travava a outra. A lavratura confere a previsão do Total com o item pago e trava quando a base digitada leva a um valor fora da faixa (como o ponto no lugar da vírgula), e os selos em retificação ficam fora do crítico da conferência enquanto aguardam o Portal. Já aplicado na produção por hotfix em 03/12/2026.
- **Cobrança — maquininha.** A venda achada só pelo dia e pelo valor passa a valer apenas se foi feita depois da cobrança (com folga de 2 minutos) e com hora conhecida. A venda que já está em outra cobrança é recusada, e também a achada só por dia e valor quando há outra cobrança aberta igual, de outro protocolo: a cobrança fica aberta, com aviso na ficha. Uma segunda cobrança do mesmo protocolo e do mesmo valor, com a primeira ainda por emitir ou aberta, só sai com motivo escrito e ciência.
- **Cobrança — um boleto da Parcela, uma receita só.** O mesmo pagamento do boleto da Parcela não entra mais duas vezes, como na baixa à mão «Boleto» seguida do cadastro de um depósito prévio do mesmo boleto, inclusive com a cobrança já baixada e o link vencido. A baixa informada fica ligada à cobrança certa, o depósito que repete uma cobrança é avisado, e o uso de depósito em protocolo já quitado é recusado. As cobranças antigas presas aparecem numa lista recolhível da conferência, sem virar tarefa.
- **Cobrança — encerrar sem lançar.** A cobrança paga que a trava não deixa lançar, porque o dinheiro já entrou no caixa por outra cobrança ou por um lançamento à mão de outro dia ou forma, ganha na ficha «Encerrar sem lançar» (ADMIN e MANAGER), com motivo, ciência e a indicação de onde o dinheiro está: outra cobrança lançada do mesmo protocolo e valor, ou lançamentos de recebimento do mesmo protocolo que somem o valor. Nada se associa por palpite. A situação nova é «Encerrada sem lançamento» (#675).
- **Despesas — cotas do FIC.** Tela nova «Cotas do FIC» (Finanças → Despesas, do titular), para o FIC/SREI, o FIC-RCPN e o FIC-RTDPJ: a base é o faturamento da especialidade no Portal do Selo (emolumento menos FERJ), e sem o relatório do mês importado não há cota estimada. A tela guarda as planilhas, o ressarcimento recebido, a cota declarada com zero e o boleto do operador; o boleto conferido vira despesa **aguardando a autorização do oficial**, pelo Pix do operador ou pela linha digitável. O processo `DESPESAS_FIC` avisa antes do prazo (último dia útil) e enquanto a cota não for paga; só lê. A importação do faturamento recusa a planilha filtrada.
- **Despesas — extrato do banco.** O débito do extrato do Inter que não tem despesa (o Pix feito no aplicativo do banco, por exemplo) deixa de ser avisado toda rodada sem registro: ele fica anotado, e o titular diz na tela nova «Débitos do extrato» (Finanças → Despesas) o que foi: transferência para conta do titular (fica fora do Livro Diário), despesa paga (liga à despesa cadastrada do mesmo valor; a aberta vira paga fora do banco e vai ao livro como sempre) ou outra, com motivo. O reconhecido sai do aviso e vai à auditoria. A conferência do extrato também passa a achar o pagamento liberado dias depois (como o FGTS) e o DARF que chega sem código de barras, que não iam ao Livro Diário.
- **Despesas — demonstrativo do Pix.** O PDF «Baixar o demonstrativo» da despesa paga segue os blocos do comprovante do aplicativo do banco (valor, data, horário tirado do E2E, tipo, ID da transação, quem recebeu, quem pagou e a que se refere), sem marca do banco e com o aviso de que não substitui o comprovante dele (#695).
- **Despesas — guia do Portal do Selo com o recebedor já aceito.** A guia do Portal do Selo não trava mais por nome diferente quando o CNPJ do banco é idêntico ao da despesa e o oficial já aceitou aquele mesmo nome para aquele CNPJ em outra despesa (#705).
- **Carnê-leão — receita pelos selos (desligada).** Opção nova nas configurações do carnê-leão: a partir do mês escolhido, e só com a fonte escrita (o contador ou a norma), a receita do mês passa a ser o emolumento dos selos do Livro Diário, no dia do ato, no lugar do caixa e do depósito. Os meses anteriores não mudam. Sem a opção, nada muda; o depósito convertido sem ato que pode repetir dinheiro continua só como aviso.
- **Livro de Depósito Prévio.** O livro ganha impressão em papel e PDF por ano, mês ou intervalo, com as seis indicações da norma, totais, movimento do período e folhas numeradas pelo sistema (termos, rubrica e assinatura são opção); um relatório por período, situação e protocolo, com planilha; e a lista de pendências «a conferir» (sem protocolo, conversão sem ato, diferença e possível repetição no mesmo protocolo). A coluna do título passa a mostrar o número real (o título do RI, o livro e a folha das Notas) e a conversão diz o ato por extenso (matrícula e R/AV, certidão ou selo), em vez do número interno. Tudo é só leitura.
- **Livros de Protocolo — encerramento automático (desligado).** Ordem do oficial de 01/12/2026, que revoga a de só encerrar à mão. O processo `LIVROS_ENCERRAMENTO_DO_DIA` escreve às 23:40 o termo do dia no RCPJ, no RTD e no Protesto, com ou sem movimento; às 07:30 recupera o dia que faltou, com a ressalva da data em que foi elaborado; e junta o mês terminado, agora também o do Protesto, para a assinatura. O movimento do termo vem do protocolo real, e o fecho do mês não diz mais «lavrados nos dias» quando não foram. O mês de início («Vale desde o mês», só o administrador) aceita no máximo o mês anterior, porque termo não se desfaz. O botão novo **«Assinar todos»** pede o PIN na tela e assina pelo serviço A3 do servidor, de qualquer computador em que o administrador esteja logado, com o token plugado no servidor. Assina só com o certificado do titular, só o mês cujo PDF foi aberto e não mudou depois, e para na primeira falha do token. O PIN não é guardado. O processo não assina nada.
- **Avisos — PDF assinado na barra fixa.** O «Pago» da barra fixa (como a pendência mensal dos encerramentos do RCPJ/RTD) aceita o PDF assinado na mesma baixa; a lista de Avisos do administrador mostra o PDF e deixa guardá-lo num mês já baixado. O PDF sem assinatura embutida entra, com aviso, e o aviso com PDF guardado não se remove.
- **Comunicação — o aviso só sai da tela com o feito conferido.** «Estou fazendo» não tira mais o aviso: ele fica na faixa e o cartão volta perguntando se já fez (60, 30 ou 15 minutos, pela urgência). «Já fiz» pede uma frase do que foi feito, e quem mandou confere ou devolve, com motivo; o devolvido volta na hora ao cartão da pessoa. Quem mandou vê quantos feitos esperam conferência, e depois de uma hora isso vira faixa na tela dele; se ele saiu da casa ou deixou passar um dia, a cobrança sobe aos administradores. Ninguém confere o próprio feito, e conta de robô não confere. Aviso novo «Só ciência», que se encerra com «Ciente». O mais urgente aparece primeiro.
- **Registro Civil — inteiro teor só com requerimento.** A certidão de inteiro teor (inclusive a reprográfica) só sai com requerimento escrito e assinado registrado na ficha, digitalizado ou em papel. A ficha monta o formulário do requerimento já preenchido com os dados do assento, e o requerimento usado fica amarrado à certidão. A **requisição judicial** se registra no mesmo painel, com o juízo e o número do processo, e substitui o requerimento. Na matéria reservada ao juiz (filiação reconhecida, legitimação, adoção, gênero, proteção a testemunha), a ficha avisa com o fundamento e não emite sem a ordem judicial, salvo o pedido da própria pessoa registrada onde a norma permite. **O óbito é exceção** (CNN, art. 118): sai sem requerimento. Decisões do titular de 02/12/2026.
- **Registro Civil — fundamento da paternidade no nascimento.** Quando o pai tem nome e quem declara não é ele, a lavratura pede em que se apoia o nome do pai (LRP, art. 54, § 2º): o pai declara, procuração ou declaração por instrumento, presunção do CC, art. 1.597 (pais casados entre si) ou outro, descrito. Sem o fundamento, a lavratura trava. Na presunção, o balcão informa a certidão de casamento apresentada (matrícula ou cartório, livro, folha, termo, data do casamento, expedição posterior ao nascimento, a pergunta da separação de fato) e a digitaliza. Nada disso vai ao termo, à certidão nem à CRC: a prova fica guardada à parte. O estado civil dos pais vira só conferência, com o aviso de que não sai no papel. Assento antigo não precisa de fundamento.
- **Registro Civil — estado civil dos pais é elemento restrito.** O termo de nascimento antigo que escreveu o estado civil da mãe ou do pai (vedado pela Lei 8.560/1992, art. 5º) não se averba: o inteiro teor dele passa a ser elemento restrito e só sai com requerimento ou requisição judicial, em qualquer espécie. A ficha e a emissão avisam «o termo traz o estado civil dos pais, dado restrito». A detecção é pelo teor; o breve relato não muda. Decisão do titular de 03/12/2026.
- **Registro Civil — pesquisa por qualquer nome que a pessoa já teve.** A pesquisa do RCPN acha o assento também pelo nome de casada, pelo texto das averbações, anotações e retificações, pelo nome que uma correção sobrescreveu e, no campo «nome», pelo nome que vem depois de «passará a assinar-se» no teor. A coluna «Achado em» diz por onde achou, com data e trecho. A tela de correção da ficha passa a guardar na auditoria o nome de antes.
- **Registro Civil — correções de ofício do acervo.** Tipos novos na fila de correções de ofício, só para o assento ativo do acervo e com aprovação do oficial. Sem ato, selo, certidão nem outro vínculo no assento: **termo cancelado no livro** (o termo riscado no papel que entrou como ativo passa a cancelado, sem ato, selo nem aviso a central), **assento repetido** (a cópia que a carga trouxe em dobro fica cancelada) e **matrícula do acervo** (troca por outra da mesma serventia, livro e ano, que confere e está livre; o aviso manda cancelar na CRC o número velho); os três se desfazem pelo tipo inverso. E **dados do assento**, com a afirmação expressa do oficial, numa lista fechada de campos: teor, matrícula, data do registro, selo e documento de pessoa ficam fora; livro, termo e folha só mudam para o que a matrícula já diz, e o nome escrito no termo vai para a tela de correção.
- **Registro Civil — SIRC.** O envio só dá baixa no registro que o relatório do SIRC diz que foi aceito (antes, a recusa vinha dentro de uma resposta de sucesso e o lote inteiro era marcado como enviado). Em Gestor → Envios, «SIRC: conferir pelo Recibo de Entrega»: cola-se o recibo do SIRC-Web e dá-se baixa só nos marcados que ele prova. A ficha do óbito e do casamento civil já enviados ganha «SIRC — alteração sem ato», que monta o registro inteiro, campo a campo, com o que o SIRC mostra hoje, e recusa quando algum campo seria apagado; não envia nem grava. A DNV com hífen sai com os dígitos, só o CPF declarado e válido sai como CPF, a ausência declarada não vira nome na filiação, e o óbito com natureza ou estado civil em branco fica retido.
- **Registro Civil — envio automático ao SIRC (desligado).** O processo novo `RCPN_SIRC_ENVIO` manda sozinho só as **inclusões**, um registro por vez, só da ficha completa que não foi à carga da CRC, com uma tentativa por registro. Nasce desligado, sem «pode agir» e no modo **piloto**, que só manda os assentos escritos na lista do piloto; o modo geral é decisão do titular. Senha recusada ou resposta que não se lê param as rodadas seguintes até alguém mexer no processo. Averbação, anotação, retificação e cancelamento seguem à mão.
- **Registro Civil — CRC, lavratura e selo.** O CPF do falecido e dos cônjuges, quando a ficha tem RG ou CNH, passa a sair do que a casa já tem (o CPF do assento, a habilitação ligada), só com dígito válido. Na CRC, os pais dos cônjuges deixam de subir vazios e a criança com menos de um ano sobe com a idade em meses ou dias. O óbito lavrado no balcão não se lavra sem o lugar do sepultamento ou da cremação («IGNORADO» vale), e o termo do modelo que fica com lacuna («apresentando ____») é recusado. A tela de editar ganha a natureza, o tipo do local e a DO do óbito. O selo da retificação e da anotação com teor longo leva o texto cortado em 500 caracteres (o teor inteiro continua no assento e na certidão), e o selo da materialização passa a mandar a UF no formato que o Tribunal pede, que recusava a sigla.
- **Registro Civil — assento incluído pelo agente.** O assento do papel incluído pela conta de robô grava quem deu a ordem (só o responsável cadastrado do robô) e a ficha diz «declarado pelo agente». Nada muda na tela de quem lavra.
- **Registro de Imóveis.** A nota devolutiva impressa volta a sair com uma exigência por parágrafo e o número em negrito. A ficha da matrícula ativa com encerramento lavrado como texto livre avisa, e o administrador e o gerente encerram pelo ato sugerido. A leitura da e-Intimação do ONR passa a pedir os pedidos de até um ano (eram 90 dias), e a lista incompleta vira erro em vez de «nada pendente». O complemento do Indicador Pessoal leva também a parte acrescida depois a um ato antigo.
- **Registro de Imóveis — matrícula do Word divergente.** A matrícula digitada em Word que diverge da ficha pode ser trazida uma a uma, só por ADMIN ou MANAGER, na comparação lado a lado, com motivo, declaração de responsabilidade, cópia do teor anterior e auditoria; a ficha volta a «não conferida». O lote continua recusando o divergente, e os atos e a cadeia de hash não mudam (#694).
- **Notas — data de quinzena da CENSEC fechada.** A lavratura recusa o rascunho cuja data cai numa quinzena já fechada na CENSEC, com a data, a quinzena e o que fazer; o botão «Trazer a data para hoje» acerta a data antes de lavrar, com registro na auditoria (#701).
- **DOI — controle por declaração.** A tela «DOI da serventia» mostra no alto as declarações em aberto de todos os meses, da mais atrasada para a mais folgada, com competência, prazo, ato, matrícula e situação: gerada, gravada, entregue ou pendente (#703).
- **Notas — escritura com imóvel só lavra com a DOI completa.** A lavratura, a régua da ficha e a tela da DOI passam a usar a mesma conferência da declaração inteira: a escritura com imóvel não se lavra enquanto faltar algo, com a falta e onde corrigir, e a DOI só aparece como «feita» quando nada falta (#715).
- **DOI — escritura aceita pelo DOI-Web.** A escritura deixa de levar a matrícula (CNM), que o DOI-Web só aceita do Registro de Imóveis, e o tipo do imóvel vai como texto. A conferência da casa passa a seguir as regras de «só quando» do manual da Receita e acusa o campo que não cabe naquele serviço, para a DOI não voltar inapta (#719).
- **Registro de Imóveis — o robô guarda rascunho e minuta.** A conta de robô pode guardar rascunho e minuta do RI, ver a lista e abrir matrícula nova **sem selo** (o selo de abertura fica com o escrevente). Jogar fora, descartar minuta e selar continuam só com gente (#704).
- **Registro de Imóveis — teor da matrícula não selada.** ADMIN e MANAGER corrigem o teor da ficha pelo botão «Editar teor», só enquanto a matrícula não tem selo de abertura nem ato e não está encerrada, com motivo e o teor de antes e o de depois na auditoria; o robô não entra. Número, livro, CNM, atos e selos não mudam (#716).
- **Registro de Imóveis — ONR só com matrícula selada.** A matrícula aberta no sistema sem o selo da abertura fica em «Precisa de pessoa» no lote do Indicador Real, até ser selada; o acervo antigo segue como antes. Ordem do titular de 04/12/2026 (#712).
- **Registro de Imóveis — documento errado no Indicador Pessoal.** O CPF ou CNPJ com dígito errado vai ao ONR zerado, como o vínculo sem documento, em vez de ser recusado e sumir da pesquisa; o número continua na ficha para o saneamento pelo RI022, e as contagens de «sem documento» passam a contá-lo (#714).
- **Registro de Imóveis — selo cancelado no Portal em certidão já cancelada.** A certidão cancelada pela própria emissão cujo selo saiu no Tribunal ganha «selo cancelado no Portal» (ADMIN e MANAGER, com declaração e motivo): os selos dela passam a cancelados no razão e saem da receita do Livro Diário. Não mexe no motivo do cancelamento nem na folha de segurança (#718).
- **Protesto — desistência pendente trava.** O título com desistência pendente (DP da CRA em aberto, ou pedido registrado na ficha) não se intima nem se protesta: a trava vale para a intimação, o aviso, o edital, a Intimação Digital, o AR e o protesto, e o título sai das filas. A ficha ganha o registro do pedido de desistência recebido fora da CRA (balcão, e-mail, CENPROT), com anexo, aplicado pelo ato de desistência de sempre. A AD (autorização de desistência) **não** trava: fica pendente até o devedor pagar e o gestor só a aponta. O gestor cobra o pedido da ficha não resolvido até o dia útil seguinte. O lote de avisos mostra o título impedido, sem caixa e com o motivo, e não emite o título sustado, com pedido da CRA em aberto ou pago na CENPROT.
- **Protesto — título com mais de um devedor é um título só.** O devedor seguinte que vem da CRA fica ligado ao principal: cada devedor tem o seu aviso e a sua intimação, mas o grupo sai com 1 registro, 1 selo 17.1, 1 selo 17.2, 1 instrumento com todos os devedores e 1 devido. Pagamento, desistência, cancelamento e sustação se lançam no principal; lançados no devedor seguinte, são recusados (#696).
- **Protesto — «a receber pela CRA».** Forma nova para a desistência pedida pelo banco pela CRA, que se lavra sem pagamento prévio: o lançamento cumpre a trava do caixa e cobre o selo, mas **não é dinheiro na gaveta**, e só é aceito na desistência de título vindo da CRA com DP. O valor lançado é a custa do retorno, item por item, a mesma do arquivo de retorno. A receita fica no dia do ato; os fundos do selo saem do repasse do mês do uso e entram no do recebimento (Livro Diário, gestor financeiro e conferência da guia do Portal do Selo), com nota na linha do livro. Tela nova «A receber pela CRA» (Protesto → Dia da CRA): o oficial ou o gerente dão a baixa com a data, a forma real e o comprovante; valor diferente só com observação, e baixa em mês de Livro Diário já gerado é recusada. O gestor avisa o recebível aberto há mais de 30 dias.
- **Protesto — prova da intimação sem afirmação.** Ordem do oficial de 02/12/2026: sem a prova completa da intimação, o protesto não se lavra, e nenhuma afirmação expressa vence essa trava. A ficha e o lote «A protestar» não mostram mais a caixa «Afirmo» da prova. As afirmações já gravadas não se tocam.
- **Protesto — edital suspenso sem o canhoto.** Regra do oficial de 30/11/2026: o edital cujo aviso não tem o comprovante da tentativa de entrega fica suspenso: não sobe à CENPROT, não sai na folha do dia e não recebe o comprovante do envio. A tela diz quais ficaram de fora e por quê; o dia só com suspensos é recusado.
- **Protesto — avisos de intimação em lote.** Tela nova (Protesto → Dia da CRA) que lista os apontados sem aviso, com devedor e endereço, emite os marcados, um título por vez, e imprime todos num arquivo só. O segundo aviso igual a um em aberto pede confirmação com motivo. O aviso já impresso fica num quadro recolhido.
- **Protesto — CENPROT.** Tela nova «P do acervo» (só o administrador), que gera o arquivo P com os títulos do E-Ofício que ele conferiu na Central, com afirmação expressa; nada é enviado. O arquivo de emolumentos aceito pela Central deixa de aparecer como erro. A pendência só vira «enviada» quando a Central aceitou aquele item, e a tela diz quais foram recusados. A CDA sem vencimento vai ao XML com o vencimento igual à emissão (só no arquivo; o título fica como está).
- **Protesto — CRA.** O envio das custas à CRA leva no máximo 100 títulos por rodada (os com DP/AC em aberto primeiro), aceita o filtro «Só estes títulos» e pede confirmação da quantidade antes de enviar; a conta dos valores não mudou. A verificação da CRA passa a acusar a remessa baixada e ainda não recebida. O robô do boleto de repasse lê a tela e o PDF da CRA como eles vêm, e diz quando há mensagem do IEPTB por ler; ele não gera o boleto, avisa para gerar à mão. A resposta «Custas atualizadas.» (código 2318), que a CRA deu na primeira rodada real e não está no manual, passa a valer como aceite, como o 2291: o título fica dado por informado e não se reenvia. Já aplicado na produção por hotfix em 03/12/2026.
- **Protesto — custas da CRA lidas por título.** A resposta da CRA ao envio das custas passa a ser lida título a título: a recusa de um título (como o código 2324) não derruba mais o arquivo inteiro. O título recusado fica retido numa lista própria, com o motivo, e a tela da CRA mostra quais ficaram de fora; os aceitos seguem normalmente.
- **Protesto — instrumento assinado com o PIN na tela.** O administrador pode assinar o instrumento de outro computador digitando o PIN do certificado do titular. O campo aparece em qualquer computador em que o administrador esteja logado, pelo endereço de sempre, e dois PINs errados seguidos param a tela para não bloquear o token. Sem PIN, o botão de sempre continua.
- **Protesto — rotinas novas (desligadas).** `PROTESTO_ROTEIRO` cobra o roteiro do dia nos dias úteis (08:00, 10:30, 13:30 e 17:00) e só lê. `PROTESTO_DESISTENCIAS_CRA` busca as desistências do dia na CRA (09:00, 11:00, 13:30 e 16:00), sem chamar a CRA sem «pode agir», e não chama ao mesmo tempo que o clique da tela. `PROTESTO_RECEBER_REMESSA` recebe a remessa da CRA já baixada e ainda não recebida, como o botão «Receber», uma vez por cópia e até 3 por dia; não baixa, não sela e não cobra. As três nascem desligadas e sem «pode agir».
- **Protesto — retorno, avisos e pedidos da CRA sozinhos (desligados).** `PROTESTO_GERAR_RETORNO` gera o retorno à CRA dos atos **selados** antes das 11h30 e não envia (o arquivo fica em «Arquivos gerados»). `PROTESTO_EMITIR_AVISOS` emite os avisos dos apontados limpos para imprimir; o que pede decisão fica na ficha e imprimir e entregar continuam com gente. `PROTESTO_CANCELAMENTOS_CRA` traz os cancelamentos (CP) e as autorizações (AC) pelo mesmo caminho do clique, sem cancelar, selar nem cobrar; o «nada» da autorização (0008) deixa de ser aviso (#688, #689, #691).
- **Protesto — guia de repasse em Despesas.** Com «pode agir», a `PROTESTO_REPASSE_GUIA` cadastra em Despesas a guia de repasse da CENPROT aberta, esperando a autorização do oficial e nunca paga sozinha (a da CRA já tem a despesa do robô do boleto). Quando a despesa é paga, a guia se dá por paga na rodada seguinte; valor diferente vai a erro, e o caminho de volta só se avisa (#690, #692).
- **Protesto — boleto de repasse da CRA pela data do retorno.** O robô `PROTESTO_REPASSE_BOLETO_CRA` gera o boleto pelo «Retorno» do portal e só quando a soma dos pagamentos da casa confere com o repasse mostrado; valor diferente, retorno aguardando remessa, boleto já gerado ou tela diferente da vista, não gera. Sem «pode agir», só relata a conferência (#697).
- **Despesas — a guia de repasse da CENPROT recebe o boleto depois.** A despesa da guia, que nasce «pago fora do banco» porque o boleto só sai na liquidação do portal, aceita «Corrigir dados do pagamento» (só o oficial, com motivo): vira boleto ou Pix, volta a pedir autorização e segue pelo banco. A despesa manual de outra origem continua como estava (#698).
- **Automação — trava geral e «Rodar agora».** Quadro novo «Trava geral» na lista da Automação: parar um setor (o oficial ou o gerente, com motivo) impede qualquer rodada nova dele, da agenda ou à mão, até o oficial retomar; a rodada que já começou termina. O «Rodar agora» de um processo desligado só mede, e o processo com «pode agir» que termina em erro não roda de novo sozinho.
- **Automação — a rotina da CRA não morre calada.** A rotina «CRA — a remessa do dia foi baixada?» passou a medir a baixa no banco antes de falar com a CRA, e o teste de ligação ganhou teto de relógio (metade da rodada, no máximo 45 s). Com a Central lenta, o aviso da remessa sai mesmo assim, com a frase do que faltou.
- **Automação — o log do despachante.** Toda linha do despachante passa a começar com data e hora, e a trava de gravação que não vem em 15 s vira «tique adiado», sem erro. O compliance deixa de acusar todo dia, como crítico, o erro antigo de 29/10: no log contínuo, só o erro das últimas 24 horas é crítico.
- **Automação — quem agiu nos scripts de suporte.** O script que grava direto no banco passa a declarar na sessão quem agiu e a mando de quem, e a auditoria leva isso na linha, antes do encadeamento. A conferência «Robôs e rotinas que não dizem quem são» diz com que nome a linha se gravou.
- **Automação — guias FERJ/FERC no Mac.** O executor do Mac das guias do Portal do Selo não envia o login na consulta (nos outros modos, só com o login salvo ligado na configuração local), para diante de comunicado do portal, só cadastra a guia com Pix conferido e valor calculado, e para antes de emitir guia com multa ou atraso. A agenda avisa no Mac quando faltar guia do dia. Ainda precisa de uma rodada acompanhada no portal real.
- **WhatsApp — janela de 24 horas.** Fora da janela de 24 horas, o texto e o arquivo não vão mais à Meta (que aceitava e depois devolvia «não entregue»): ficam no rascunho e a tela aponta «Reabrir com o modelo». Cada modelo pode ser marcado como aprovado um a um: marcar só «Retomar o atendimento» deixa o balcão reabrir a conversa sem soltar o aviso automático de andamento e a pesquisa.
- **WhatsApp — pedidos, andamento e urgência.** O pedido aberto pela IA vira aviso da Comunicação para o responsável, que fica na tela até alguém agir e se encerra quando o pedido é atendido, e ganha número próprio (`WA-AAAA-NNNNN`), dito uma vez ao cliente. A IA mostra o andamento quando o telefone da conversa é o do protocolo, ou com o número e a chave do protocolo; sem isso, só orienta. Protesto e firmas ficam de fora. O pedido de urgência de um protocolo identificado vira aviso urgente para quem o assumiu, um por dia, sem prazo prometido.
- **WhatsApp — valores, canais e leitura do documento.** O valor estimado de cada ato é montado com a mesma regra que o sistema usa ao lançar o ato, pela tabela do dia. A IA oferece os canais oficiais (CRC, ONR, ON-RTDPJ, e-Notariado e CENPROT) com o passo a passo, e a resposta só pode citar os sites dessa lista: link colado pelo cliente não volta. Interruptor novo «Ler o documento que o cliente manda», que **nasce desligado**: lê até duas páginas da foto ou do PDF, guarda só os identificadores (selo, matrícula, livro, folha, protocolo) e diz se o ato está no sistema, sem nome; protesto e documento de outro cartório não se procuram. A página vai sem máscara ao provedor de IA, por isso ligar é do oficial.
- **Malote.** A comunicação de óbito de outra serventia é procurada no acervo do RCPN (nome, mãe e livro/termo citados): achada, abre tarefa do RCPN; não achada, fica em Recebido com a nota do que se pesquisou e aparece no despacho do oficial, **sem ser arquivada sozinha**, porque a busca não prova que a pessoa não está no acervo. O PDF só de imagem é lido pelo Claude Sonnet; sem leitura confiável, o anexo vira item do oficial na Gestão. O código de dois fatores do portal do malote passa a ir com login e senha, e o relato diz o que o portal respondeu. Os atalhos antigos `MALOTE_*.cmd` foram aposentados: avisam e não gravam nada; o cadastro segue pela tela «Processos e malote» e pela de fraudes.
- **Gestão — conformidade e backup.** A conformidade passa a medir a central de automação (processo ligado que não rodou no horário, despachante parado, alerta ou tarefa da central esquecidos há mais de 3 dias), a réplica do banco para a reserva e a IA parada por falta de chave do provedor. O selo da habilitação espelhado no edital e no casamento deixa de ser acusado como selo em dois atos, e erro antigo no log do serviço passa a atenção. O processo de backup da casa julga pelo recibo que o Mac deixa no servidor, e o estado do backup do servidor vira só informação.
- **Tarefas — aviso fica no painel.** A automação só abre tarefa quando o processo ligado parou ou há serviço esperando alguém; configuração (cofre, credencial) e relato ficam no painel, e a tarefa que era só aviso é cancelada com nota. O Gestor só abre tarefa para o que pede ato (crítico, vencido, prazo), e o resto fica na Checklist do dia (#699, #700).
- **Tarefas — compliance e ciência sem tarefa.** O compliance diário fica só no relatório e no painel. O expediente que a IA lê como «Só ciência — confira» nunca vira tarefa: fica no quadro «Chegou pelo malote», em Processos, até alguém dar a ciência, e vai ao oficial como aviso de ciência, que fica na tela até ele marcar «Ciente» (#702, #710).
- **Malote — uma tarefa por assunto.** O documento do mesmo remetente e do mesmo assunto com número, ou do mesmo processo, entra na tarefa já aberta, com o prazo mais curto e a maior prioridade, em vez de abrir outra. O prazo só é contado em dias úteis quando o texto diz «dias úteis» junto do número (#710).
- **Malote — espera do código de dois fatores.** Enquanto o robô do Malote espera o código, o administrador vê uma faixa vermelha no alto da tela, e a espera não abre tarefa (#711).
- **Gestão — regras que mediam errado.** A conferência diária deixa de acusar protesto sem intimação quando a intimação foi importada depois (compara pela data do ato), de acusar folha repetida entre a frente e o verso da mesma folha nas Notas e de cobrar como parado o título com desistência da CRA pendente, já cobrado por outra regra (#709). O processo de backup da casa só fica verde com um ensaio de restauração aprovado nos últimos 8 dias no recibo do Mac (#713).
- **Administrativo — Auditus (COGEX).** Tela nova «Auditus (COGEX)», em Processos e Malote, com os 8 cadastros periódicos, o que foi lançado em cada competência (com o PDF guardado) e o que falta, conferida com a tabela copiada do Auditus. Não entra no Auditus nem inventa prazo (#693).
- **Correções de ofício — aprovar em lote.** O oficial aprova de uma vez as propostas abertas de um tipo (até 300), vendo o antes e o depois de cada uma e desmarcando o que não aprova, com uma afirmação só. Cada proposta continua aprovada, executada e conferida uma a uma, com a sua auditoria; a que falha não desfaz as outras. O robô não entra (#720).
- **Registro Civil — averiguação oficiosa de paternidade até o fim.** No nascimento com o pai ignorado, a ficha recebe a via assinada do termo (com a data e a marca «conferi a via»), monta o ofício ao juiz e o documento de remessa, e avisa no painel o termo que ficou sem a via. Nada é remetido, emitido ou selado sozinho (#721).
- **Protesto — tela «A protestar» com a letra grande.** As tabelas passam a rolar para o lado em vez de empurrar a página, e a coluna «Valor» não some mais com a letra a 150% (#722).
- **Tela — só o menu novo.** O menu lateral antigo e a escolha de layout saíram do sistema: todos passam a ver a tela nova, com a busca e as seções de sempre (#717).
- **Auditus — cobrança só quando a rotina falha.** A conferência diária do gestor ganha a regra `AUDITUS`, que só cobra a obrigação do Auditus quando o lançamento não foi feito e a automação não deu conta; nenhuma tarefa recorrente foi criada (#706).
- **Manutenção.** A reserva não trava mais quando falta a release de uma versão intermediária: monta pelo commit declarado no pacote assinado, conferido arquivo a arquivo, e o empacotador passa a gravar esse commit no pacote. A conferência de vazamento de dados passa a olhar cada commit do intervalo, e a suíte mede memória e tamanho do banco. A suíte de testes ficou mais rápida sem mudar o que prova, e a rodada cancelada não deixa mais suíte viva dividindo a máquina (#707, #708).

### Depois de instalar

1. **Livros de Protocolo:** conferir em «Encerramento diário» o mês de «Vale desde» (de fábrica, dezembro de 2026; aceita no máximo o mês anterior) e, quando o oficial decidir, ligar na **Automação** `LIVROS_ENCERRAMENTO_DO_DIA` com «pode agir». Para assinar os meses com «Assinar todos», o token do titular precisa estar plugado no servidor.
2. **Registro Civil — inteiro teor:** a partir desta versão, a certidão de inteiro teor (salvo a de óbito) só sai com o requerimento ou a requisição judicial registrados na ficha. Avisar o balcão e ter à mão o formulário que a ficha monta.
3. **SIRC:** conferir a fila pelo «Recibo de Entrega» (Gestor → Envios) para dar baixa no que a CRC já repassou. O envio automático `RCPN_SIRC_ENVIO` vem desligado e no piloto: para testar, escrever na lista do piloto os assentos escolhidos, ligar e dar o «pode agir»; o modo geral é decisão do titular.
4. **Protesto — rotinas:** `PROTESTO_ROTEIRO`, `PROTESTO_DESISTENCIAS_CRA` e `PROTESTO_RECEBER_REMESSA` vêm desligadas e sem «pode agir»; ligar cada uma quando o oficial decidir. Na `PROTESTO_RECEBER_REMESSA`, a entrega da confirmação à CRA só acontece se o envio automático da CRA estiver ligado.
5. **Protesto — editais:** juntar ao aviso o canhoto da tentativa de entrega dos editais que ficaram suspensos; sem ele o edital não sobe à CENPROT nem sai na folha.
6. **Protesto — a receber pela CRA:** acompanhar a lista «A receber pela CRA» e dar a baixa quando o dinheiro chegar. Confirmar com o contador o tratamento da receita no mês do ato e dos fundos no mês do recebimento.
7. **Protesto — PIN na tela:** para assinar o instrumento de outro computador, entrar como administrador e digitar o PIN do certificado do titular, com o token plugado no servidor. Se a tela parar depois de dois PINs errados, assinar um instrumento pela janela do token no servidor para soltá-la.
8. **Despesas — FIC:** importar o relatório de faturamento do mês do Portal do Selo (sem filtro) para a tela «Cotas do FIC» estimar a cota; ligar `DESPESAS_FIC` na Automação se o oficial quiser o aviso antes do prazo.
9. **Despesas — extrato:** o titular reconhece, em «Débitos do extrato», os débitos que já vinham sendo avisados sem despesa.
10. **Carnê-leão:** a receita pelos selos só vale se o oficial escolher o mês de início e escrever a fonte (o contador ou a norma); até lá, nada muda.
11. **WhatsApp:** marcar como aprovado o modelo «Retomar o atendimento», se ele já está aprovado na Meta, para o balcão reabrir as conversas fora da janela. A leitura do documento do cliente vem desligada; ligar é decisão do oficial.
12. **Malote:** quem usava os atalhos `MALOTE_*.cmd` passa a usar a tela «Processos e malote». As comunicações de óbito não localizadas aparecem no despacho do oficial para conferir e arquivar à mão.
13. **Registro Civil — nascimento:** avisar o balcão que, quando o declarante não é o pai, a lavratura pede o fundamento do nome do pai; na presunção de casamento, ter à mão a certidão de casamento para digitalizar.
14. **Protesto — rotinas da fase 2:** `PROTESTO_GERAR_RETORNO`, `PROTESTO_EMITIR_AVISOS` e `PROTESTO_CANCELAMENTOS_CRA` vêm desligadas e sem «pode agir». A `PROTESTO_REPASSE_GUIA` com «pode agir» passa a cadastrar a guia da CENPROT em Despesas e a dar a guia por paga quando a despesa for paga: conferir na primeira rodada as guias que já estavam abertas.
15. **Tarefas:** depois de instalar, a primeira rodada da automação e do Gestor cancela, com nota, as tarefas abertas que eram só aviso. Conferir a lista de tarefas e o painel no dia seguinte.
16. **Protesto — vários devedores:** os títulos que já estão ligados ao principal passam a seguir o grupo; conferir na fila do protesto os que têm devedor seguinte antes de lavrar.

## 3.7.23 — Item em linhas por ato, ONR na automação e Checklist do dia só da gestão

Inclui todas as mudanças posteriores à 3.7.22. O pacote parte da 3.7.22 (`--desde v3.7.22`).

- **Caixa — item com quantidade em linhas, uma por ato.** Ao acrescentar ao protocolo um item com quantidade maior que 1, o balcão escolhe entre «uma linha com N», que vem marcada e é como sempre foi (as folhas de um ato só, ou várias unidades no RI), e «N linhas de 1, uma para cada ato», para cada ato lavrado levar a sua. A escolha aparece no formulário da faixa e em cada linha da busca, só quando a quantidade passa de 1. As N linhas somam o mesmo total e os mesmos fundos da linha única e, ao lavrar sem marcar nada, vai uma de cada vez: as fichas do RTD/RCPJ, do Protesto e da matrícula pré-marcam só a primeira. A divisão é recusada, com o motivo e sem gravar nada, acima de 50 linhas e quando a quantidade não é um ato por linha ou a conta mudaria: autenticação de cópia (13.18), certidões do RI (16.24.4), folha acrescida, 16.31 com mais de um imóvel, faixas do tribunal (16.45, 17.1 e 17.4), itens com teto (16.5) e qualquer item em que N vezes o valor de 1 não dá o valor de N. Com «uma linha com N», nada muda.
- **Caixa — materialização pedida pela CRC.** Na materialização de certidão pedida pela CRC, o balcão recebe, junto com o item 14.5.1, o valor da certidão que o outro cartório emite como **valor de terceiro**: ele fica fora da receita do titular, da base do ISS e da NFS-e e do Livro Diário, e sai num bloco próprio do mesmo recibo. Tela nova «Saldo de repasse da CRC» (Registro Civil → «Materializar de outra serventia» e o caixa do protocolo), com o que entrou, de onde veio e o destino do saldo: enviar à CRC por uma despesa paga da categoria nova «Repasse a outra serventia — CRC», com comprovante (administrador ou gerente), ou transformar em caixa quando o saldo da CRC se paga com as certidões que a casa emite (só o administrador; nada é lançado no caixa). O pedido negado devolve o valor ao cliente e sai do saldo. A taxa da CRC fica com a casa e não é cobrada do cliente.
- **Registro Civil.** A checklist do Registro Civil deixa de cobrar como ato novo o assento lançado direto do livro (origem acervo), que aparecia no SIRC, na CRC e no dado obrigatório do RCPN com a data da digitação; o acervo continua indo pelo lote do acervo. O termo sem número sai da cobrança do SIRC e da CRC e continua cobrado como ato inacabado. «Marcar como enviado» da CRC não marca mais o assento que ficou fora do arquivo, e avisa quantos ficaram. A carga da CRC retém o óbito com tipo da morte ou estado civil em branco, que a Central recusa, e a tela de editar avisa; a lavratura não é barrada. O pai «IGNORADO» não sobe mais como nome do pai.
- **Protesto.** O selo do cancelamento e de todo caminho passa a levar o item (17.1, 17.4), e não a faixa (17.1.7, 17.4.5), que o aparelho recusava; o item fora da receita do caminho continua pedindo a afirmação expressa. O valor de retirada e de custas enviado à CENPROT saía 100 vezes maior quando a sugestão da tela (com ponto decimal) era aceita sem mexer; agora a vírgula e o ponto valem como decimal, o ponto com grupos de três vale como milhar, e o valor ambíguo é recusado em vez de inventado.
- **Protesto — intimação com boleto registrado e Pix (desligada).** O aviso de intimação passa a sair com um **boleto registrado** no CPF/CNPJ do devedor, que aparece no DDA do banco dele, com o **Pix no mesmo boleto**, no lugar do link de pagamento da 3.7.22. O provedor se escolhe em Gestor → Integrações do Protesto: **Parcela Express** (boleto híbrido), **Banco Inter** ou **Unicred**, por cima da cobrança que o caixa já usa. Na Parcela, o valor é conferido na linha digitável (o boleto errado é baixado na hora) e a taxa que ela soma vai no papel como «taxa do boleto», paga pelo devedor; no Inter e na Unicred, a linha digitável é buscada antes de imprimir o aviso. A **cobrança de teste** do Gestor emite, lê e baixa um boleto de R$ 10,00 no sandbox, com a própria serventia como pagadora, sem criar título nem aviso, e o Gestor mostra o custo conhecido de cada provedor. **Vem desligado de fábrica:** o oficial escolhe o provedor e liga, primeiro em homologação.
- **Registro de Imóveis — abertura de matrícula e certidão de ônus.** A «Nova matrícula» aceita **vários proprietários**: um bloco por dono, com nome, CPF ou CNPJ, fração (opcional, «50%», «1/4») e qualificação, e «+ Acrescentar proprietário». A fração ilegível, o bloco sem nome e o mesmo documento em dois blocos são recusados antes de gravar, com a tela de volta; a soma diferente de 100% e o mesmo nome sem documento que distinga só avisam. Na ficha, enquanto a abertura não tem selo, dá para acrescentar outro proprietário; o rascunho volta com todos os donos. A matrícula nova (fora do acervo) **não abre sem o que o Indicador Real exige**: a tela pede o tipo do imóvel e o tipo de via, o município vem de uma lista e a UF sai dele, e o que falta aparece campo por campo; o selo automático da abertura também trava. A ficha de acervo, o selo digitado à mão e o imóvel rural sem CCIR só avisam. A lavratura recusa o teor com claro por preencher («[NOVA MATRÍCULA]», «[INSERIR…]»). Na certidão de ônus, escolher «Negativa» não envia mais as caixas escondidas, que faziam a emissão ser recusada.
- **Registro de Imóveis — retificação de área e georreferenciamento.** O procedimento segue o art. 600 do Código de Normas: rejeição de plano da impugnação infundada, que é decisão do oficial com fundamento escrito; recurso em 10 dias úteis, contrarrazões em 10 dias úteis (decisão do titular) e remessa ao Juiz corregedor; conciliação de 15 dias úteis, prorrogável uma vez; e remessa da impugnação fundada com ato fundamentado. O quadro «O que fazer agora» mostra cada prazo com a data e o artigo, contados com os feriados de Configurações. A remessa ao Juiz suspende o prazo da prenotação ligada; a retomada na volta continua à mão, com aviso no andamento.
- **Registro de Imóveis — Indicador Real e Indicador Pessoal.** A ficha sem logradouro deixa de entrar como «completa pelo teor» com o tipo de via posto pela casa: a via tirada do teor precisa estar escrita inteira, com o tipo. Na tela «Indicador Real: lotes para o portal», o administrador registra o arquivo **já importado no portal e gerado fora da tela**: o sistema o guarda como veio, confere cada registro e, a partir daí, as matrículas dele contam como lote vivo. O incremental do Indicador Pessoal (Livro 5), que já sai sozinho para a pasta do IPS, passa a levar o ato de acervo lançado depois da carga completa e a parte acrescida sem ato em matrícula antiga; o atraso desde a carga só sai num complemento gerado uma vez, que fica na pasta da carga inicial até o oficial movê-lo. «Levados» conta só o que o IPS processou.
- **Registro de Imóveis — Mapa do ONR pelo memorial.** No «Mapa do ONR — polígonos», a entrada nova «Extrair do memorial da matrícula» lê do teor os vértices no formato do SIGEF (graus, minutos e segundos) e grava o polígono como **pendente**, com a área medida ao lado da registrada; mais de uma gleba vira um polígono por gleba para conferir, e o texto em SAD 69 ou Córrego Alegre é recusado. Adotar é da pessoa, um a um ou em lote só para o memorial sem nenhum aviso. Nada vai ao ONR.
- **ONR — e-Protocolo: prenotar com um clique.** Na fila e na ficha do e-Protocolo, «Prenotar este título» abre a prenotação de sempre já preenchida com o apresentante, a natureza, a matrícula, as partes, o valor pago na Central e os anexos. Só o título mais antigo fica liberado (ordem da remessa); pular a ordem pede motivo escrito, que vai à auditoria. O selo da prenotação ainda é cobrado como no balcão: a escrevente confere o valor pago na Central, mostrado ao lado, para não cobrar duas vezes. **Nada é enviado ao ONR.**
- **ONR — Constrijud e pedidos parados com a escrevente.** O processo novo `RI_CONSTRIJUD` confere, nos horários que a norma pede, que a leitura do e-Protocolo está ligada e em dia (é por ela que chegam as ordens do Constrijud) e abre tarefa do RI enquanto houver ordem de constrição esperando prenotação. O processo novo `RI_ONR_PEDIDOS_AVISOS` cobra da responsável pelos pedidos do ONR (Configurações, só o administrador muda) a certidão, o título do e-Protocolo, o pedido do SAEC e a e-Intimação sem andamento: aviso simples no 1º dia útil e faixa vermelha em toda tela a partir do 2º, até o pedido andar, com a tela «ONR — pedidos parados». Tela nova «ONR: e-Intimação (pedidos)» e processo `RI_ONR_INTIMACOES`, de hora em hora: o sistema passa a ler a e-Intimação do ONR, e o administrador marca na tela quais status contam como parados (até lá, vale uma sugestão pelo nome). Os três **nascem desligados**, só leem e não respondem nada ao ONR; o cliente do WSOfício já monta as escritas do e-Protocolo e da e-Intimação, mas todas ficam presas até o «pode» do titular.
- **ONR — Acompanhamento Registral automático (desligado).** O processo `RI_ONR_ACOMPANHAMENTO` envia os andamentos ao ONR nos dias úteis (08:30, 12:30 e 17:30), e cada andamento enviado faz o ONR avisar o apresentante. Ele **nasce desligado e sem «pode agir»** e só envia com o acompanhamento ligado **e** o «pode agir»; sem um deles, só mede e avisa. Travas por evento: na primeira rodada que pode enviar, todo o pendente fica atrasado até o administrador liberar; a exigência só sobe depois de marcada como revisada, e a nota com frase de rascunho ou sem exigência fica bloqueada; o registro não se repete; o cadastro errado (e-mail no nome, prazo anterior à nota, sem e-mail e sem telefone) espera correção; e o título sem «prenotado» no ONR precisa de decisão. Cada prenotação ganha a **senha de consulta do título** («Código Verificador»), que o ONR exige: 8 caracteres sorteados, guardados cifrados no cofre da casa, mostrados na ficha do protocolo e no comprovante de prenotação só com o envio ligado. A tela do acompanhamento mostra a trava de cada pendente e tem a **chamada de prova de 1 título**, só do administrador.
- **RTD/PJ.** Duas correções de ofício novas: «Registro de acervo repetido» cancela a cópia que a carga trouxe em dobro (mesmo livro, número, folha e data), sem lavrar ato, gastar selo nem apagar nada, e o tipo inverso a devolve; o oficial aprova e escolhe qual ficha fica. A cópia sai dos livros, dos índices e da busca da certidão. O alerta de registro repetido conta só o ativo e separa por volume, e a carga do acervo passa a perceber a linha repetida. O protocolo encerrado como ENTREGUE com a cobrança dispensada pelo oficial (ou a mando dele) deixa de ser achado; o encerrado no balcão sem cobrar continua.
- **Gestão — Checklist do dia só da gestão.** A Checklist do dia mostra só o que a TI e a administração resolvem (centrais, backup, robôs, conciliação do selo, decisão do oficial). O trabalho do escrevente e o débito passado vão para o quadro «Fora da checklist», com o link da tarefa do gestor: **toda regra do escrevente passa a abrir tarefa**, inclusive digitalização, caixa do balcão, PDF e rascunho das Notas e livros do RTD/PJ. O administrador e o gerente podem **retirar** um achado ou um projeto que não cabe à gestão, com motivo, e devolver depois; nada se apaga, e a cor oficial do semáforo continua contando tudo. CNIB e CENSEC saem da checklist: uma **faixa** para administrador, gerente e TI acende só quando um elo da cadeia automática do CNIB, da CENSEC ou do Constrijud para (laranja no dia, vermelha a partir do dia seguinte) e some quando ele volta. O alerta de backup passa a contar o recibo que o Mac deixa na pasta do servidor.
- **Gestão — Rotina da serventia, Projetos e quem está resolvendo.** Cadastro novo «Rotina da serventia» (Gestão), com o passo a passo, a periodicidade, o horário, o responsável e o suplente de cada item da manutenção da casa; a Checklist do dia ganha o bloco «Rotina do dia» e cada pessoa tem «Minha rotina», com «Feito» e prova anexa. A rotina conta a partir do cadastro e não cobra o que venceu antes. O campo «Onde aparece» põe o item do escrevente só em «Minha rotina» do responsável e do suplente; ele volta à checklist se os dois estão inativos. Os **Projetos** ganham fases com critério de pronta, comprovantes, linha do tempo e o quadro «O que falta para o resultado pleno». Na rotina, nos achados e nas fases, a marca «está resolvendo desde…» evita duas pessoas no mesmo problema e se fecha sozinha com o «Feito», a fase concluída ou o achado resolvido.
- **Automação — quem agiu.** A cobrança automática no banco e na maquininha passa a gravar na auditoria o nome do processo e a mando de quem agiu.
- **Comunicação — conversas e avisos da gerência.** O botão «Comunicação», na coluna da direita, abre as conversas entre as pessoas da casa, diretas ou em grupo, com anexo, resposta e busca. Administrador, gerente e TI mandam avisos que insistem na tela em três graus (sinal, faixa e cartão) até a pessoa marcar «Estou fazendo», sem travar nem cobrir a tela de trabalho.
- **RTD/PJ — a capa da certidão com a imagem.** A 1ª folha do documento volta a sair na capa da certidão por reprografia, no maior tamanho que cabe entre o texto e o selo; ela pode sair menor que as folhas internas. É o ajuste que já estava na produção desde 18/11.
- **Manutenção.** A publicação da versão pede a instalação das dependências quando o `requirements.txt` muda; e a suíte de testes não perde mais a sessão quando o relógio da máquina volta.

### Depois de instalar

1. **Rotina da serventia:** se ainda estiverem ativas, desativar, com motivo, a ROT-RI-01 (pedidos do ONR), que passa a ser cobrada pelos avisos da responsável, e a ROT-RI-04 (Constrijud), cuja leitura do e-Protocolo já esteja ligada. Os itens que continuam manuais e são da escrevente ficam com «Onde aparece = Escrevente».
2. **e-Intimação (vem desligada; ligar só quando o oficial decidir):** na **Automação**, ligar `RI_ONR_INTIMACOES`. Depois da primeira leitura, abrir «ONR: e-Intimação (pedidos)» e marcar os status em que a vez é da casa. Até lá, a conferência das intimações continua manual (ROT-RI-02, da escrevente).
3. **Acompanhamento Registral:** em «ONR: acompanhamento de títulos», liberar os atrasados, marcar como revisadas as exigências que podem subir e corrigir o cadastro dos que esperam dado. A chamada de prova de 1 título, agora com o Código Verificador, só roda com um novo «pode» do titular. Só depois de a prova passar, ligar o «pode agir» de `RI_ONR_ACOMPANHAMENTO`.
4. **Indicador Real:** se há arquivo importado no portal gerado fora da tela, registrá-lo no painel «Arquivo já importado, gerado fora desta tela» antes de gerar o próximo lote, para as mesmas matrículas não irem de novo.
5. **Indicador Pessoal:** para levar ao IPS o que ficou para trás desde a carga completa, o superusuário gera o complemento uma vez (`python gestor_cargas_ri.py --banco … --complemento-pessoal`), e o oficial move o arquivo para a pasta do IPS no dia do «pode».
6. **Protesto — selos e CENPROT:** pedir de novo, pela ação «Emitir o selo que faltou», os selos de cancelamento que o aparelho recusou pela faixa, e conferir no portal da CENPROT o valor de retirada dos pedidos enviados com a sugestão da tela antes desta versão.
7. **Protesto — boleto:** para usar o boleto com Pix, cadastrar a credencial de sandbox de cada provedor, rodar a «Cobrança de teste» em Gestor → Integrações do Protesto, escolher o provedor de produção e só então ligar o aviso com cobrança. Na Unicred, a cooperativa precisa habilitar a API e o Pix no boleto; no Inter, cadastrar a chave Pix da conta.
8. **RTD/PJ:** para o registro repetido do acervo, propor em Correções de ofício → «Registro de acervo repetido» a cópia a cancelar; qual ficha fica é decisão do oficial, à vista do livro. Se a cópia tiver título no Livro de Protocolo, a prévia recusa, e o oficial decide antes o que fazer com ele.
9. **Materialização da CRC:** confirmar com o contador que o saldo transformado em caixa não é receita nova (ela já entrou no «PG feito pela CRC»).
10. **Backup:** se o serviço de backup do Mac ainda não grava o recibo `mac/RECIBO_DO_BACKUP.json` na pasta de backup do servidor, configurá-lo; até lá, o alerta de backup se comporta como antes.
11. Na primeira rodada do gestor, as regras do escrevente abrem uma tarefa por regra e setor, e uma ou outra pode cair no setor Gestão; os óbitos do acervo com tipo da morte ou estado civil em branco passam a ficar retidos na carga do acervo da CRC até serem completados. É o esperado.

## 3.7.22 — Item pago em duas formas, papel TI, Pillow 13 e novidades do RI

Inclui todas as mudanças posteriores à 3.7.21. O pacote parte da 3.7.21
(`--desde v3.7.21`).

- **Caixa — um item pago em duas formas.** O cliente pode pagar o mesmo item parte em dinheiro ou Pix e parte no cartão parcelado pelo link da Parcela Express: os depósitos do protocolo se somam, o item só fica quitado (e o selo liberado) quando a soma fecha ao centavo, e o recibo mostra cada forma com o seu valor; o oficial e o gerente podem estornar só uma das partes. Nova forma de pagamento «PG feito pela CRC», para o pedido feito e pago pela CRC, no mesmo molde da «PG feito pela ONR».
- **Selo — sinal verde ou vermelho antes de lavrar.** Na lista «Protocolo que paga o selo», o ato mostra se o selo vai sair: verde quando o protocolo marcado tem pago o item do mesmo código, na quantidade que o ato usa; amarelo quando só há item pago do grupo («confira se é o item deste ato»); e vermelho quando falta o item ou o pagamento, com o botão do que resolve (registrar o pagamento ou abrir o protocolo). O sinal não trava: com vermelho, o botão de lavrar avisa «O selo não vai sair assim» e deixa resolver primeiro ou seguir assim mesmo. No Registro de Imóveis, o sinal aparece antes do «Lavrar ato». A coluna «Cobre?» da lista de protocolos pede para conferir o código quando o item pago é só do grupo.
- **Notas — travas da lavratura.** O inventário, a partilha e a sobrepartilha só se lavram com o autor da herança (nome e CPF) e um advogado com OAB; o divórcio pede a data do casamento, o regime de bens e o responsável pelos menores; e a qualidade de parte que a CESDI não aceita é recusada com uma sugestão, enquanto o rascunho continua salvando. O cartão de autógrafo com nome igual ao de outro reabre o formulário com os dados e abre o segundo cartão depois do «Já conferi»; o selo adicional da escritura pergunta se é outro imóvel ou outro ato; e o rascunho de quinzena da CENSEC já fechada e o ato sem PDF assinado há 30 dias viram tarefa de quem lavrou. A marca interna que separa o teor das assinaturas não aparece mais na prévia «Como vai sair» nem na ficha impressa, e o gestor deixa de cobrá-la como modelo não preenchido.
- **Fraudes — alerta por ato.** A lista de atenção para fraudes aceita, além da pessoa, o ato suspenso ou fraudado: a serventia (ou o CNS, ou a cidade), o livro e a folha ou a ordem. A procuração citada nas Notas (na representação e no ato anterior) e na prenotação do RI (campo novo «Procuração citada», além do documento, do objeto e da anotação) é conferida com essa lista, e o alerta aparece na ficha, sem travar. A tela de fraudes ganha o quadro para incluir o ato e a consulta do ato apresentado no balcão; e a circular do malote que suspende um ato identificado, mesmo sem o nome das partes, vira alerta de ato em vez de expediente.
- **Registro Civil.** O selo da anotação e da retificação sai pelo sistema e leva só o item delas, e a folha de verso («137v») vai ao Tribunal só com o número, sem precisar apagar o «v» à mão. Na correção do assento dá para retirar uma pessoa que não é titular (pai, avós, declarante, testemunha); o CPF averbado sai na certidão; a ficha avisa quando o livro do assento não bate com o da matrícula; os nascimentos dos livros A-1 a A-5 sem local recebem a naturalidade do registrado ou, na dúvida, o município da serventia, com a marca de que não vieram do livro; e o painel da FUNAI volta a mostrar os atos novos a comunicar, com o acervo à parte.
- **Gratuidades do selo.** O nascimento e o óbito de gratuidade presumida saem da fila do Portal do Selo e do falso alarme de isenção divergente. A tela de comprovantes pede a certidão do ato num campo próprio e marca o que ainda falta, e o selo isento digitado sem texto volta a ser tratado como isento, e não como pago.
- **Protesto.** Com o título em aberto e a CENPROT dizendo PAGO, o protesto só sai pela ficha, com a afirmação de que o pedido foi conferido no portal e não há comprovante de liquidação; o lote e o robô recusam, e a afirmação feita para outra trava não serve. O gestor passa a cobrar os prazos da CRA (retorno, confirmação e desistência sem baixa) e aponta o ato de protesto sem selo, que vira tarefa do Protesto. Os títulos do E-Ofício que já estão na CENPROT com outra chave passam a usar a chave da Central, por uma ferramenta do superusuário que primeiro simula e só grava com auditoria título a título.
- **Protesto — intimação com boleto e Pix (desligada).** O aviso de intimação pode sair com um link da Parcela Express para pagar por Pix, boleto ou cartão: no papel vão o valor, o vencimento (o prazo do próprio aviso), o link, o QR de pagar e, quando o banco devolve, a linha digitável e o Pix copia-e-cola. Aviso reemitido com o mesmo prazo e valor usa a mesma cobrança; com outro, a antiga é cancelada. O pagamento pelo link é baixado sozinho quando o valor bate, e o que não bate fica para conferir. Na desistência, sustação, protesto ou pagamento no balcão, a lista «Cobranças vivas que não valem mais» cancela os links. **Vem desligado de fábrica:** para usar, o oficial liga a integração do boleto pela Parcela Express e o aviso com cobrança em Gestor → Integrações do Protesto, primeiro no ambiente de teste da Parcela.
- **Registro de Imóveis e ONR.** Tela nova «ONR: painel de conformidade», com o que foi declarado ao ONR, o que existe no sistema e o que foi entregue com prova lado a lado, as pendências e um quadro para imprimir; e a tela «ONR: e-Protocolo» mostra, só para consulta, os títulos remetidos pelo e-Protocolo na ordem da remessa, com aviso de contraditório. A certidão de ônus leva dois selos; a abertura de matrícula e os atos que mudam o perímetro perguntam se o georreferenciamento foi conferido no SIG-RI; e o cancelamento lavrado na ficha de acervo marca os atos que cancela.
- **Registro de Imóveis — fichas e Indicador Real.** Tela nova «Fichas: fila de conferência» (Registro de Imóveis → Centrais e obrigações), que prepara as fichas para os Livros 4 e 5: cada valor sugerido vem com o trecho do teor que o sustenta, e o escrevente aceita, corrige ou pula. Trocar um valor que a ficha já tem pede motivo, tudo fica registrado e dá para desfazer; o aceite em lote só vale no Livro 4, em campo vazio e depois de uma amostra conferida sem nenhuma correção; o CPF e o CNPJ têm fila própria, sem lote. A tela nova «Indicador Real: lotes para o portal», só do administrador, gera o arquivo do Indicador Real (Livro 4) no formato do manual do ONR, em lotes de até 500 matrículas, com a lista das recusadas e o motivo, para importar no Ofício Eletrônico; o resultado do portal é anotado na tela, e só «Importado» conta como entregue. O botão antigo da Exportação ONR, que gerava arquivo recusado pelo portal, passa a levar à tela nova. Nenhuma das duas telas envia nada ao ONR nem muda a ficha sem alguém confirmar. Os valores da «regra da casa» (como número «0», bairro padrão e CEP geral) e as fichas de acervo vêm desligados.
- **Registro de Imóveis — Mapa do ONR.** Tela nova «Mapa do ONR — polígonos»: importa o desenho do imóvel (GeoPackage, Shapefile, GeoJSON ou a parcela do SIGEF), liga à matrícula guardando de onde veio, mede a área e a mostra ao lado da registrada, confere fechamento, cruzamento e sobreposição com os vizinhos, e gera o arquivo do Mapa do ONR, que só o administrador baixa. O sistema nunca liga o desenho à matrícula sozinho, trocar não apaga o anterior, e nada é enviado ao ONR; arquivo em SAD 69 ou Córrego Alegre é recusado. O arquivo só se gera depois que o oficial escolhe, na tela, qual área vai nele. Entra a dependência `geographiclib`, que a atualização instala.
- **Registro de Imóveis — certidões do ONR no prazo.** A rodada que busca os pedidos de certidão do ONR passa a correr de hora em hora, das 08:00 às 14:00, de segunda a sexta (antes, de 3 em 3 horas), e avisa quando a agenda gravada deixa buraco maior que 60 minutos ou perde a abertura ou o encerramento; o intervalo continua ajustável na tela do processo. Cada pedido ganha a coluna «Prazo»: 2 horas de expediente para o inteiro teor da matrícula, 1 dia útil para a situação jurídica atualizada e 5 dias úteis para os demais; e o painel geral mostra as certidões com menos de 1 hora de prazo ou já vencidas. Com o «pode agir» do processo ligado, aprovar a certidão ou as custas já pede a rodada na hora; **ele vem desligado**, e sem ele o envio continua à mão.
- **Registro de Imóveis — intimação fiduciária.** Novo procedimento em Registro de Imóveis → Processos longos → Intimação fiduciária, ligado à prenotação e à matrícula: o requerimento do credor, uma linha por intimando com os endereços, as diligências (pessoal, RTD ou SEDEX com AR), a hora certa, o edital com as três publicações, o prazo de 15 dias para purgar e os prazos seguintes no painel, e o encerramento com a certidão de purgação ou de não purgação. Enquanto o procedimento está aberto, a prenotação fica suspensa e continua aparecendo nas certidões da matrícula. Nesta primeira fase tudo corre dentro do sistema: nada vai à Central de Intimações do ONR nem aos Correios, o selo da intimação ainda não sai, e as peças levam a tarja «SEM SELO — NÃO ENTREGAR».
- **Registro de Imóveis — CNIB.** A ocorrência do CNIB que bate pelo documento com quem é dono hoje, em matrícula aberta, é averbação devida e ganha a minuta para revisar; o resto vira aviso na ficha da matrícula («verifique se corresponde»), com o motivo: só o nome, dono antigo ou matrícula encerrada. A tarefa da automação passa a cobrar só as averbações devidas ainda não lavradas. O sistema não lavra, não numera nem sela, e a minuta descartada não volta sozinha (há botão para prepará-la de novo). Fica pronta também a leitura das ordens novas pela fila do CNIB, **desligada de fábrica**: só o administrador liga, na tela do CNIB, marcando que está ciente de que a leitura tira as ordens da fila e não se desfaz. A leitura que volta vazia não dá mais a base como em dia, e a ficha mostra a data real da cópia local.
- **Gestão.** Tela nova «Checklist do dia» (Gestão → Conformidade), e cada cartão do semáforo leva à lista da sua área; o Projetos passa para a área Trabalho e abre também para o gerente; a Checklist do dia ganha um atalho na área Trabalho, e continua no painel e em Gestão; e o botão do Superusuário fica no alto da coluna da direita, acima do WhatsApp, também para o oficial. O gestor não reabre expediente cuja tarefa já fechou, só trata como cópia o expediente com os mesmos anexos, marca o setor que a IA errou e não abre tarefa para a comunicação de óbito de outra serventia; a ficha provisória encerrada sem ato deixa de cobrar o modelo, e a base do CNIB parada deixa de aparecer como atualizada. Na Checklist do dia, cada área mostra primeiro a rotina (o que o gestor achou nos últimos 5 dias úteis) e, recolhido logo abaixo, o débito passado, com o selo «só a rotina» ao lado da cor; a cor oficial continua contando os dois.
- **Produtividade.** No cronômetro, «Trocar de tarefa» fecha a atual e abre a próxima na mesma hora, sem parar; se a troca é no mesmo minuto, só corrige o nome.
- **Acesso e usuários — papel TI.** Novo papel de usuário TI, para o suporte: abre tudo o que o administrador abre, menos selar, e o ato que ele lavra fica pendente de selo para o escrevente. O TI não dá o papel de administrador a ninguém, nem a si, e não mexe na conta de um administrador.
- **Servidor reserva.** A troca automática da versão na reserva só instala pacote assinado e mantém a chave de confiança no lugar; pacote recusado não troca nada. A situação só diz «EM DIA» quando há ligação de fato com o principal, e a sincronia acusa atraso quando ela cai.
- **NFS-e.** O recibo nasce sabendo se dá nota: sem CPF ou CNPJ válido, nome ou endereço do tomador, ele ganha uma marca em Caixa → Recibos, sem travar o balcão. O ato lançado sem separar emolumento e fundos mostra aviso, a alíquota vazia e o convênio não conferido aparecem como pendência para o administrador, e uma rotina nova (nasce desligada e só lê) conta os recibos sem nota e as notas paradas ou rejeitadas.
- **Segurança e manutenção.** A biblioteca de imagens Pillow sobe para a versão 13, que corrige dois alertas de segurança na leitura e na gravação de imagens TIFF e dos dados EXIF. A atualização instala a versão nova sozinha; para isso, o servidor precisa de internet na hora de aplicar e do Python 3.11 ou mais novo.

### Antes de instalar

1. Conferir que o servidor tem internet e Python 3.11 ou mais novo: a atualização instala o Pillow 13 e a `geographiclib`.

### Depois de instalar

1. Em **Usuários**, cadastrar o papel TI para quem é do TI.
2. No **ONR: painel de conformidade**, lançar os números declarados ao ONR: sem eles, o painel não acusa nada.
3. No **ONR: e-Protocolo**, fazer a primeira leitura e, depois dela, ligar a rodada na **Automação**.
4. Para contar as pendências da NFS-e todo dia, ligar a rotina nova na **Automação**.
5. Na tela **Fichas: fila de conferência**, decidir se liga a regra da casa (vem desligada). Se a circunscrição tem outros municípios além da sede, cadastrar o código IBGE deles (`ri_municipios_ibge`) antes de gerar o lote do Indicador Real. Depois de importar o lote no Ofício Eletrônico, anotar o resultado do portal na tela.
6. No **Mapa do ONR — polígonos**, escolher qual área vai no arquivo (a registrada, a medida ou a registrada com a medida só quando falta) e conferir as tolerâncias, que são valores da casa.
7. Na **Automação**, conferir a agenda das certidões do ONR (de hora em hora, das 08:00 às 14:00) e, para o envio sair na hora da aprovação, ligar o «pode agir» do processo. Sem o selo pago no ONR ligado, o pedido pago continua indo para «fazer à mão».
8. **CNIB:** para a rotina já preparar as minutas devidas, ligar o «pode agir» dela na **Automação**; ou o administrador ou o gerente usa o botão «Preparar as minutas que faltam» na tela de pendências. A leitura pela fila só deve ser ligada depois de o ONR confirmar o efeito dela, e quem liga é o administrador, na tela do CNIB.
9. **Protesto:** para a intimação sair com boleto e Pix, ligar em Gestor → Integrações do Protesto a integração do boleto pela Parcela Express (primeiro no ambiente de teste da Parcela) e o aviso com cobrança.
10. Na **Intimação fiduciária**, conferir a configuração do titular (o meio padrão, a conta e a contagem do prazo da purga) e a tabela de selo e emolumentos antes do primeiro procedimento.
11. Para pôr na lista de fraudes o ato de uma circular que já chegou, incluí-lo pelo quadro novo em **Fraudes** ou ler de novo o PDF do malote.
12. Na primeira rodada do gestor, os achados da FUNAI reabrem com os ofícios dos atos novos na pasta de cargas, e a tarefa da base do CNIB parada pode voltar para o TI; a tarefa do CNIB na automação passa a contar só as averbações devidas, e a ficha do CNIB pode mostrar uma data mais antiga da base, que é a da cópia local: é o esperado.
13. **Protesto — chave da Central:** no servidor principal, o superusuário roda `tools/trocar_chave_pela_da_central.py` com a lista da casa, primeiro só simulando e, se todos os pares passarem, com `--gravar --a-mando-de <login>`. A reserva não grava.

## 3.7.21 — O botão de atualizar volta a funcionar no servidor Windows

Traz tudo o que a 3.7.20 trouxe, e o pacote parte da 3.7.19
(`--desde v3.7.19`): a 3.7.20 foi publicada, mas não chegou a ser
aplicada na produção.

- **Atualizações — o botão «Baixar e atualizar».** O Agendador do Windows 11 recusava a tarefa que aplica a atualização. O caminho alternativo chegava a parar o servidor e, sem conseguir copiar os arquivos nem religá-lo, deixava o sistema fora do ar até alguém subir o serviço à mão. A tarefa agora é criada no mesmo formato da tarefa do servidor, que o Windows aceita. Se ainda assim ela for recusada, a atualização não começa: o servidor não é parado, e a tela avisa que nada foi alterado.
- **Servidor reserva.** O roteiro pede que o banco principal escute em todos os endereços (`listen_addresses = '*'`), porque, depois de um reinício do Windows, ele deixava de receber a reserva. A situação da reserva deixa de dizer «EM DIA» quando não chega notícia do principal.

## 3.7.20 — Livros de nascimento transcritos, maquininha que confirma em segundos e DOI por imóvel

Inclui todas as mudanças posteriores à 3.7.19. O pacote parte da 3.7.19
(`--desde v3.7.19`): é a versão que roda na produção.

- **Registro Civil — livros de papel transcritos.** O lote do acervo transcrito grava as averbações e anotações à margem como atos do assento, sem selo e sem repetir as que já existem; a certidão passa a transcrevê-las. O assento de outro livro com o mesmo rótulo e número (os livros antigos e os novos usam A-1, A-10…) não é complementado por engano. A ferramenta `tools/acervo_transcrito_lotes.py` prepara os lotes a partir das planilhas de transcrição, com a planilha de conferência do que precisa de decisão.
- **Certidão de nascimento: «NÃO CONSTA».** O campo que o livro não informa sai como «NÃO CONSTA», e não mais «ND» ou em branco.
- **SIRC.** A carga do acervo inclui os assentos transcritos do livro de papel. O tipo do local de nascimento que o livro não diz continua retido, porque o SIRC não aceita local ignorado.
- **Escritura com vários imóveis.** Cada imóvel tem o seu quadro (rural ou urbano, CIB, INCRA, área, preço e avaliação do ITBI), e a DOI e a CTP saem com uma declaração por imóvel.
- **DOI.** Os meses em aberto contam a partir da implantação; o mês sem ato informa que o DOI-Web não tem declaração negativa; gerar de novo pede confirmação e guarda o arquivo anterior; rascunho não conta como ato parado.
- **Maquininha (Parcela).** O Pix e o cartão confirmam em segundos, inclusive o Pix que volta sem identificador e o que só aparece na lista de vendas do estabelecimento. O crédito à vista leva a taxa por cima, como os outros meios, em vez de tirá-la dos emolumentos.
- **Registro de Imóveis.** O tipo de ato lavrado errado (registro × averbação) se retifica pela tela, refazendo o encadeamento. A certidão digital pedida pela ONR não cobra folha acrescida em nenhum tipo de certidão. A matrícula se encerra por uma averbação já lavrada («Marcar ato lavrado como encerramento», só administrador e gerente): não lavra ato nem gera selo, toma a data do ato e fica na auditoria com o motivo.
- **Notas — uma representante para várias partes.** A procuradora, a representante ou a assistente representa várias partes do mesmo ato, cada vínculo com o seu instrumento. No teor, ela aparece uma vez, os representados pelo mesmo instrumento se agrupam, e a OAB da procuradora entra na qualificação. O ato antigo, de um vínculo só, continua igual.
- **Caixa.** Nova forma de pagamento «PG feito pela ONR» (PG_ONR), para o ato pago pela ONR.
- **Protesto.** O cancelamento diferido usa os itens já pagos do protocolo (selo e valor devido). A CRA passa a receber as custas de retirada e de cancelamento de cada título (`CustasTitulo`), pela tela Protesto → CRA pela API, com prévia do arquivo; vai só o que mudou, e o título sem dado fica de fora com o motivo, nunca com zero. A rotina automática nasce desligada.
- **Painel — semáforo de conformidade.** Uma cor por área da casa (RI, Notas, Protesto, Registro Civil, RTD/PJ, Financeiro e selo, Administração), no painel geral e no celular, a partir dos achados abertos do gestor. Quando a última rodada do gestor falhou ou está velha, nenhuma área aparece verde.
- **Backup na rede.** O backup completo para pasta da rede é montado e conferido no próprio servidor e só então transferido; o pacote definitivo aparece no destino depois de conferido o SHA-256 lá. A transferência que falha preserva a cópia local e o pacote anterior. Só se aceita destino dentro da pasta de cópias configurada.
- **WSOfício.** O certificado usado no login automático se escolhe pela tela de administração, ou se informa pela parte pública (PEM), sem ler nem guardar a chave privada. Ele precisa ser RSA, estar na validade e ser do CPF cadastrado.
- **Login.** O navegador volta a lembrar o usuário depois do código de dois fatores, também em `http://`.

## 3.7.19 — Atualização com os consertos da produção preservados

Reúne as mudanças preparadas para a 3.7.18 e os consertos encontrados na
produção antes da aplicação. A 3.7.18 foi retida; o pacote continua cumulativo
desde a 3.7.10.

- Uma trava compartilhada protege o PDFium na impressão, nas miniaturas, nas revisões e nos teores. A imagem é copiada antes de fechar o bitmap, para não depender de memória já liberada.
- Rascunho com número reaproveitado não redireciona para o ato de outro atendimento. Ao converter o novo rascunho em ato, a marca antiga é substituída.
- Assento do acervo sem selo do registro segue a regra de segunda via da certidão.
- A revisão do Registro Civil reconhece o formulário que leu. O botão de prosseguir leva ao passo correto e aciona «Conferir», sem clicar em «Lavrar».
- A transcrição dos áudios pode usar o serviço da reserva já configurado na instalação, mantendo um áudio por rodada e o registro de uso.
- A certidão reprográfica conserva até 300 dpi nas folhas internas, conforme a resolução da origem, e mantém o texto completo dos modelos no cabeçalho. **A primeira imagem só divide a capa se couber sem encolher**, conforme a regra escolhida pelo oficial; senão, vai para uma folha própria. O teor conserva a folha de encerramento separada quando necessária.

As orientações de configuração do WhatsApp e da automação de caixa, descritas
na 3.7.18 abaixo, também se aplicam a esta versão.

## 3.7.18 — WhatsApp com ferramentas, fechamento dos caixas e documentos legíveis

Inclui todas as mudanças posteriores à 3.7.17. O pacote é cumulativo desde a
3.7.10 (`--desde v3.7.10`).

**WhatsApp**
- O atendimento do escrevente conversa com o histórico e o estado do pedido, consulta valores pela tabela e normas pela base da casa, abre ou completa pedidos e informa o encaminhamento ao responsável.
- O manual do atendimento só vale depois de aprovado pelo oficial. A tela permite definir o responsável pelo balcão geral e a lista de valores.
- Pedidos parados são cobrados uma vez na tarefa, conforme o prazo e o horário de atendimento. O escrevente pode vincular o pedido ao protocolo do Caixa e copiar os anexos da conversa para a tarefa ou para esse protocolo.
- Dados pessoais continuam mascarados antes do envio ao provedor. O código de acompanhamento do protocolo não é enviado ao modelo.

**Caixa**
- Nova rotina para fechar caixas compartilhados de datas anteriores, preservando valores, lançamentos e conferência pendente. Dinheiro físico e movimentos que exigem contagem ficam para conferência humana.
- A rotina nasce desligada; o oficial a habilita na tela da Automação. Não declara contagem nem atribui o fechamento a uma pessoa.

**RCPJ e RTD**
- A primeira página da certidão reprográfica só divide a capa quando cabe sem encolher. No teor, o encerramento passa para uma folha própria quando necessário para preservar o tamanho da última página do documento.

**Registro Civil e Notas**
- Revisão com IA antes de lavrar novo assento do Registro Civil; inclusão de assento de papel pelo livro, folha e termo, sem lavrar nem selar.
- Ajustes na leitura de óbito, filiação, casamento religioso, margem do livro e prévia no revisor.
- Escrituras com vários imóveis recebem os itens de selo correspondentes por imóvel; correção do item 13.1 na comunicação com o aparelho.
- A leitura de PDFs pela IA renderiza cada página uma vez e usa o PDFium em uma thread por vez.

**Protesto, despesas e gestão**
- Caminhos das integrações do Protesto, curso manual do retorno e comprovante do aceite pela CRA; correção da contagem de títulos em confirmação parcial com codevedor e do vínculo da remessa ao pedido da CENPROT.
- Correções na baixa de cobranças Parcela e na autorização de despesas com favorecido já cadastrado.
- Posto do superusuário com acesso pelo oficial e atualização da organização da tela. A sincronia de problemas abre o banco existente sem migrar o esquema; a reserva acompanha a versão do principal depois do esquema.

### Depois de instalar

1. Em **WhatsApp → Atendente**, revisar e aprovar o manual, conferir o texto-base e a lista de valores, escolher o responsável pelo balcão e gravar o horário de atendimento.
2. Para usar o fechamento automático, habilitar a nova rotina na **Automação**. A conferência dos caixas continua humana.
3. Conferir a impressão do teor e da certidão reprográfica: o teor pode ganhar uma folha de encerramento.

## 3.7.17 — Guias FERJ/FERC pagas pelo Pix da guia, WhatsApp do escrevente, acervo do RCPJ/RTD e a contingência da reserva

Desde a 3.7.16. Para a instalação ainda na 3.7.10, o pacote continua cumulativo:
`--desde v3.7.10`.

**Despesas e guias do Portal do Selo**
- As guias do Portal do Selo entram sozinhas em Despesas, com o PDF original e sem duplicar a que já foi lançada à mão. Só o FERJ e o FERC são autorizados automaticamente, com o valor conferido pelos selos do período e o teto da instalação. FADEP, FEMP e FERRFIS ficam cadastrados para pagar fora do Inter, e o executor recusa esses fundos mesmo em registro antigo já autorizado.
- O FERJ e o FERC se pagam pelo Pix do QR da guia. O QR dinâmico, além do domínio do banco, precisa trazer o nome do fundo e a cidade configurados. Sem a cidade configurada, o QR dinâmico não paga sozinho.
- A guia pode vir até 10% acima do calculado pelos selos (a margem cobre selo emitido fora do sistema e se ajusta de 0 a 50%). A margem só vale para cima, é conferida no cadastro e de novo antes de mandar ao banco, e o histórico diz quanto passou.

**WhatsApp**
- Com **Atendimento do escrevente** ligado em `/whatsapp/atendente`, a IA responde com o ofício da casa, a base da ajuda e os artigos da base normativa que cabem na pergunta. Quando a pessoa quer o serviço feito, abre um pedido para o escrevente do setor. Horário, endereço e telefone continuam saindo só do texto-base aprovado, e valor só do cálculo de emolumentos, como estimativa. Desligado, nada muda.

**RCPJ e RTD**
- **Lançar registro de acervo** (menu RCPJ e RTD, ou `/rcpj-rtd/acervo`): o registro que já está no livro físico e já foi selado entra com livro, volume, número de ordem, folhas, data, protocolo original e a digitalização. Não gasta número nem folha, não emite selo e não cobra. O mesmo livro com o mesmo número não entra duas vezes. A certidão de inteiro teor diz a faixa de folhas original.

**Registro Civil**
- A carga da CRC sai em arquivos de no máximo 2500 registros (um zip quando passa disso). O nome registrado sobe sem a anotação entre parênteses, sem pontuação que a Central recusa e com a correção de «X digo Y» já aplicada; quando o nome que sobe muda, a tela mostra os dois para conferir no livro. Matrícula com CNS de outra serventia fica retida, e tipo de morte ou estado civil fora da lista sobem como ignorado, com aviso.
- Na certidão, os avós cadastrados como pessoas não são mais trocados pelo texto da transcrição, e a UF isolada vai para o campo próprio. A ficha avisa «Confira no livro antes de certificar» quando há dúvida de leitura anotada.

**Protesto**
- A remessa com um título e dois devedores não é mais recusada: os totais do cabeçalho contam títulos, não linhas.

**Automação**
- O e-mail do dia agrupa por robô e separa o que parou, o que pede gente hoje e o cofre trancado (um aviso só). Credencial ou caminho ainda não cadastrado continua no painel e na tarefa, mas sai do e-mail.
- O robô identificado lista e cria tarefas em `/tarefas`, com CSRF e auditoria.

**Telas que estouravam**
- Sem `pg_dump`, a aprovação da atualização mostra o motivo em vez de erro 500. Despesa com arquivo acima de 15 MB volta ao formulário sem gravar nada. O cronômetro não cai quando o PostgreSQL está sem memória. No protocolo, a descrição do ato sai inteira.

**Contingência da reserva**
- O botão de emergência e a volta da reserva (`tools/reserva.py emergencia` e `voltar`), com o passo a passo em `docs/CONTINGENCIA_RESERVA.md` e um ensaio mensal que não abre banco.
- Testes e ferramentas recusam apagar ou esvaziar o schema `producao`. O arquivo `installer/sql/travas_da_producao.sql` leva a mesma trava para o PostgreSQL da casa, mas não se aplica sozinho.

### Depois de instalar

1. **Despesas → Configuração:** recebedor do FERJ e do FERC (o domínio do QR dinâmico do banco), cidade no QR dos fundos, nomes FERJ e FERC conferidos contra um QR real de cada fundo, e margem (10%, o padrão).
2. **WhatsApp:** ligar o **Atendimento do escrevente** em `/whatsapp/atendente`, se a casa quiser.
3. **Travas do PostgreSQL** (oficial, com superusuário, no Windows): primeiro conferir que `producao.nu_ferj_ferc_aviso_dispensa` não existe, depois rodar `installer/sql/travas_da_producao.sql`. O passo a passo está em `docs/CONTINGENCIA_RESERVA.md`.

## 3.7.16 — Malote com anexos na lista de atenção e integração com o agente local

Desde a 3.7.15. Para a instalação ainda na 3.7.10, gerar pacote cumulativo com
`--desde v3.7.10` e conferir as alterações locais antes de aplicar.

- A lista de atenção para fraudes permite juntar a circular e seus anexos aos alertas já cadastrados. Os PDFs originais ficam disponíveis para ver e baixar, sem criar expediente ou tarefa apenas para arquivar o aviso.
- O robô pode fazer a triagem depois do cadastro e retomar o que ficou pendente. A distribuição separa trabalho técnico, conferência/impressão, digitalização, RCPN e Protesto/Livro E, com responsáveis escolhidos na tela.
- O agente local pode consultar, solicitar e acompanhar a rotina por ferramentas fixas, sem receber senha ou escolher arquivos e pessoas. Pedidos repetidos e rodadas em andamento são reconhecidos.
- PDF sem texto legível ou com leitura incompleta continua pendente de OCR/conferência. A rotina não responde ao remetente e não pratica atos.

## 3.7.15 — Parcela no caixa bancário, avisos falsos do Protesto, dispositivo lembrado e a suíte verde

Desde a 3.7.14.

> **Para a instalação que está na 3.7.10:** a 3.7.14 não chegou a ser publicada como pacote, e
> esta versão leva tudo o que veio desde a 3.7.10 (as novidades da 3.7.11 à 3.7.14, abaixo). O
> pacote para ela se gera com `--desde v3.7.10`:
> `python tools/publicar_versao.py --versao 3.7.15 --desde v3.7.10 --chave <chave do oficial>`.

**Protesto**
- A verificação da CRA não cobra mais a remessa em feriado (nacional ou da lista de feriados locais): em 02/11 ela avisou duas vezes que «ninguém baixou a remessa».
- A lista vazia da CENPROT (o 404 de «nada pendente») fica no log das Centrais como informação, e não como aviso. Os 32 avisos de 27/10 a 09/11 eram todos isso.
- Na ficha do título, o botão «Lançar …» fica no fim do formulário, depois do quadro de cobrança (protocolo, itens a selar, pagador).
- A escolha da faixa do item da tabela de emolumentos (17.1, 17.4) ocupa a largura da tabela, e a descrição do item sai inteira.
- O apontamento feito pela ficha do título da CRA já gera o arquivo de andamento do apresentante, sem enviar: quem sobe na Central continua sendo o envio, até as 11:30.
- O andamento que a CRA recusa só com o código 2336 («registro em duplicidade») fica como já informado, e não como recusado: a Central já tinha o apontamento, e reenviar repetiria a recusa. Recusa com outro código continua recusa, e o XML do andamento leva cada protocolo uma vez só, mesmo com dois devedores.

**Caixa e Parcela**
- A conciliação da Parcela usa a listagem autenticada do estabelecimento: o link pago ou expirado não fica mais aberto. O recebimento confirmado entra sozinho, uma vez só, no caixa bancário da serventia (separado das gavetas), com a data do pagamento.
- Recebimento manual já lançado na mesma data, forma e protocolo bloqueia a entrada automática; conciliar com o que já existe pede a confirmação do oficial ou do gerente, com justificativa.
- Pix e débito na maquininha deixam de ser recusados («instalments must not be less than 1»), e a recusa da maquininha aparece na tela com o motivo.
- Antes de enviar uma despesa ao Inter, o ordenador confere o destinatário um a um.

**Acesso**
- «Lembrar este dispositivo por 30 dias» depois da senha e do código de duas etapas. A senha continua obrigatória. Funciona só com o sistema em HTTPS; no acesso por HTTP da rede local a opção não se aplica. Orientações em `docs/DISPOSITIVOS_LEMBRADOS.md`.

**Servidor reserva**
- O código da verificação em duas etapas entra no servidor reserva, que é só de leitura.
- Fora do Windows, o perfil do LibreOffice fica na pasta de dados, e não numa pasta chamada «C:\ProgramData» dentro da pasta atual.

**Testes**
- A suíte inteira passa numa máquina com LibreOffice, Chrome e PostgreSQL instalados, como o servidor: 18.617 testes, nenhuma falha.

## 3.7.14 — protesto só depois do caixa, Parcela Express na maquininha e revisão no registro civil

Desde a 3.7.13.

**Protesto**
- Desistência e cancelamento só se efetivam depois que o emolumento entra no caixa. O clique da CRA guarda o pedido e não lavra; o item quitado no protocolo geral vale como pagamento.
- No título diferido, a desistência depois do apontamento deixa o emolumento 17.4 devido, sem cobrar sozinha e sem selar.
- A intimação lavrada sem selo aparece no alto de Avisos e na ficha: o clique sela e deixa o emolumento devido. Os lavrados sem selo se selam até 10 por clique.
- Página nova com os desistidos e cancelados sem selo, separando o que a casa lavrou do que veio do E-Ofício.
- O título emitido no Brasil em moeda estrangeira tem a marca «Emitido no Brasil — sem tradução (art. 10, § 3º)» e não exige tradução; a tela avisa para conferir a estipulação pelo art. 13 da Lei 14.286/2021.
- Gerar o XML P ou D da CENPROT já baixa o arquivo; a credencial da CENPROT vem da pasta das credenciais.

**Caixa**
- Parcela Express: Pix e cartão vão para a maquininha (código da maquininha na configuração); o boleto continua no link. O pagamento confirmado entra sozinho no caixa geral, e quitar por fora pede confirmação. O menu passa a se chamar «Pix, boleto e cartão».

**Registro civil**
- Revisão com IA antes de lavrar, no mesmo lugar do RI e das Notas, aproveitando a primeira leitura sem reler a imagem.
- O lugar do nascimento escrito (hospital, posto, domicílio, aldeia, fazenda) vira o código do SIRC.
- Os assentos importados do E-Ofício ganham as colunas que estavam vazias (hora, local, causa, CPF e outras), e a certidão e a CRC saem completas. O nascimento cujo município já está escrito sai da quarentena da CRC.

**Registro de Imóveis**
- A qualificação cita as fontes normativas e prepara o rascunho da nota devolutiva no modelo da casa.

**Atendimento e treinamento**
- Atendimentos reorganizados e treinamento do escrevente, da recepção até a entrega.

**Servidor e sistema**
- Servidor reserva no macOS, só de leitura, com cópia do banco e dos arquivos do principal; assume se o principal cair. Roteiro em `docs/SERVIDOR_RESERVA_MACOS.md`.
- A IA gasta menos: reaproveita o OCR já feito e não reenvia pedido incerto.
- Sai a faixa que mandava migrar o banco: a casa já está no PostgreSQL.
- O reinício recusa deixar um servidor antigo vivo na mesma porta.

## 3.7.13 — a atualização grava só o backup do banco

Desde a 3.7.12.

**Atualização**
- Antes de aplicar a versão nova, a cópia é a do banco, a mesma do backup do dia. As digitalizações não são copiadas de novo: ficam na pasta de dados e no backup completo da semana. A cópia do programa anterior, para voltar se a versão nova não responder, continua.

## 3.7.12 — o boleto sem a janela do expediente por cima, e a Parcela Express no protocolo

Desde a 3.7.11.

**Caixa**
- Depois do fim do expediente a faixa vermelha continua pedindo para fechar o caixa, mas a janela não cobre mais as telas do boleto. O «Emitir no banco» e a resposta do banco ficam visíveis. O caixa de um dia anterior ainda aberto continua trancando as telas.
- A Parcela Express emite Pix, boleto e cartão no protocolo. O login de produção usa o host do portal.

**RTD**
- O registro com valor declarado pode selar pelo caminho com valor. A chave nasce desligada.

**Protesto**
- O título em moeda estrangeira exige a tradução por tradutor público, e o registro a cita.
- O termo e o instrumento do cheque dizem o banco sacado, o motivo e a data da devolução.
- Não há gratuidade, só o diferimento. A exceção é o mandado de gratuidade da justiça, com o mandado anexado.

**Robô**
- A conta de robô abre a retificação cadastral da matrícula e a ficha da tarefa.

**Base normativa**
- A minuta, a revisão prévia e o ônus do RI recebem os artigos do ato. O texto da lei chega inteiro ao modelo.

## 3.7.11 — o ensaio de atos nas Notas, no RI, no Protesto e no RTD/RCPJ, a receita no selo, a Ajuda que volta a ler o sistema e a base normativa

São 91 mudanças juntadas desde a 3.7.10 (#251 a #344). A suíte inteira rodou em partes no layout novo, na
máquina da integração: 18.333 verdes, nenhuma falha. O ensaio de atos pedido pelo oficial em
01/11/2026 — praticar pelas telas os atos que a lei prevê e conferir o que sai — passou pelas Notas, pelo
Registro de Imóveis, pelo Protesto e pelo RTD/RCPJ, e cada defeito que ele achou foi consertado com a
decisão do oficial. Os relatórios estão em `docs/ensaio_de_atos/`.

**Atenção ao instalar**
- **O carnê-leão reconhece a receita no SELO do ato, e não mais no pagamento** (decisão do oficial de
  03/11/2026). O item pago antes conta no dia do selo; o selado antes e pago depois conta no pagamento; o
  pago e nunca selado entra em 31/12. A diligência, o arquivamento por folha e a publicação, quando não
  vão marcados em ato nenhum, contam no primeiro selo do mesmo protocolo depois do pagamento. A tela do
  carnê-leão mostra, mês a mês, a diferença em relação ao critério de antes.
- **Colunas novas** nas partes das Notas, no caixa, no RCPJ, na retificação e na usucapião nascem
  sozinhas na primeira abertura.
- **O termo do protesto** só diz «pagamento a posteriori» no título de emolumentos diferidos; no pago no
  balcão a frase não sai. A frase virou peça própria, que se edita na tela de Modelos.
- **A qualificação assistida do RI está suspensa** até a base normativa ser validada (#310).
- **A Ajuda responde pela documentação que vem com o sistema** (`docs/`) e pelas **regras da casa**
  (`docs/REGRAS_DA_CASA.md`). A pasta `DOCUMENTACAO\` e o `CLAUDE.md` que ficaram no servidor, da
  instalação antiga, **deixam de ser lidos**. Ajuda → Configurar avisa se os documentos não chegaram.
- **A pasta nova `base_normativa/`** traz o Código de Normas do TJMA, o Código Nacional de Normas do CNJ e
  as leis da atividade (4,8 MB, um arquivo por norma). Viaja com a atualização.
- **Mais colunas novas**, que também nascem sozinhas: a fração de cada titular (RI), a moeda estrangeira
  e os dados do cheque (Protesto), e o domicílio das partes (RTD).

**Notas — o que o ensaio de atos achou e já está certo**
- Quem comparece por outro (procurador, representante da empresa, pai ou mãe do menor) sai qualificado e
  fora dos dois lados do negócio, com o instrumento; a linha das assinaturas diz quem assina por quem.
- O lado de cada parte vem da qualidade da CEP, no masculino e no feminino (doadora, donatária,
  cessionária); o anuente consente e não vende, e o casal em comunhão vende junto.
- A emancipação confere os dezesseis anos; o estado civil do testador vem da parte; «sabe | pode» é
  escolha no testamento; «nome de solteiro(a)» e «Estado do Maranhão» por extenso nas minutas.
- O advogado no inventário e no divórcio, a CENSEC, a DOI, a revogação e a certidão do testamento
  conferidos na segunda leva. Sem teor, o ato não vai ao livro.

**Registro de Imóveis**
- A indisponibilidade averbada na matrícula **barra** a venda, a doação, a hipoteca e os demais atos
  voluntários, e **avisa** na arrematação, na adjudicação e na partilha. A régua reconhece esses atos
  pelo nome do modelo da casa e pelo da tabela de naturezas.
- A prenotação **anterior** aberta sobre a matrícula se cita na lavratura, e o título posterior só se
  lavra confirmando, com o motivo (fica na auditoria).
- Os modelos de cancelamento de hipoteca, de extinção de usufruto e de cancelamento de ato perguntam
  **qual ato se cancela** e o marcam, como o botão «Cancelar este ato»: o ato cancelado sai da certidão
  de ônus. A lista `ri_cancelamentos_sem_marca.py` acha os cancelamentos antigos sem a marca.
- A matrícula aberta de imóvel gravado avisa o ônus da origem até a averbação do transporte, e a casa
  ganhou o modelo **Transporte de ônus da matrícula de origem** (LRP art. 230).
- A nota com erro se exclui pela tela; a retificação de área acha a matrícula pelo número.
- A certidão de propriedade traz a **qualificação atual** de cada titular, estado civil inclusive (a da
  AV de casamento, depois dela), e a dona que a averbação traz de novo sai uma vez só.
- O quadro de titulares guarda a **fração** de cada um («50%», «1/4»), informada em Partes → Corrigir; a
  certidão de propriedade a diz, e a ficha avisa quando falta a de alguém ou a soma não fecha 100%.

**Protesto**
- O mesmo título não se protesta duas vezes: com o outro protestado, barra; só apontado, aponta-se
  afirmando.
- Depois do vencimento, a falta de aceite ou de devolução se lavra **por falta de pagamento**, e a tela
  avisa a troca (Lei 9.492/1997, art. 21).
- O protesto para fins falimentares intimado por edital só se lavra com a afirmação de que a procura se
  esgotou.
- O título da CRA e da CENPROT (diferido) lança sem caixa; todo título apontado recebe a chave da CENPROT;
  o XML termina com CRLF; o clique da remessa baixa as pendências da Central; a tela avisa o instrumento
  que falta emitir ou assinar antes do XML; o comprovante do edital aceita o PDF da CENPROT e mostra a
  recusa dentro do quadro.
- O recado da sustação concorda com o ato; dois títulos irmãos, um pago e um protestado com o mesmo
  valor, não são mais acusados de incoerência.
- O título em **moeda estrangeira** (Lei 9.492/1997, art. 10): a ficha guarda a moeda e o valor de
  origem, e o valor em reais, convertido, é obrigatório — é o que se cobra e se intima.
- O **cheque** do balcão pede o banco sacado, o motivo da devolução e a data da apresentação ao banco,
  salvo o protesto para instruir medida contra o próprio banco (CN-MA art. 910). Os motivos 20, 25, 28,
  30 e 35 (furto, roubo, extravio, fraude) não se apontam; o cheque de mais de um ano pede o endereço do
  emitente.

**RTD e RCPJ**
- A mesma denominação não se inscreve no Livro A; a parecida, só com a fundamentação.
- O Livro A pergunta a **forma** da pessoa jurídica e avisa quando a natureza diz «empresária» (é da
  Junta Comercial).
- A releitura da ficha pergunta a denominação, e o breve relato certifica a lida e confere a leitura
  pela ordem dos atos.
- O registro cancelado não abre notificação.
- Cada parte do registro tem o **domicílio** (cidade e UF), e a ficha do RTD avisa quando ele não aponta
  para esta circunscrição (LRP art. 130).
- O título do RTD com **valor declarado** mostra o item da tabela pela faixa do valor (15.2.N).

**Registro Civil**
- O termo de óbito longo cabe na frente; a folha do livro em ODT com as três colunas e a pauta.
- O número da D.O. na certidão de óbito; a pesquisa ampla de assentos (livro e folha, pais, declarante);
  o acervo transcrito se inclui e se completa em lote pela tela, e a carga longa se retoma pelo servidor.

**A Ajuda e os agentes de IA**
- A consulta da Ajuda estava lenta e respondia pela regra geral: a base de conhecimento procurava os
  documentos numa pasta que a atualização não leva, e subia vazia. Agora lê `docs/` e as regras da casa,
  a busca entende a pergunta do balcão, e a resposta diz quando foi cortada ou não terminou.
- A Ajuda e o agente do sistema **leem a norma e citam o artigo** (o CN-MA, o CNN, a LRP, a Lei do
  Protesto, o Código Civil, o CPC e as demais), só o trecho pertinente a cada pergunta.
- O manual (`docs/MANUAL.md`) acompanha o que entrou desde a 3.7.10.

**Caixa, despesas e financeiro**
- Quitar o item com o pagamento feito em data anterior, com a aprovação de outra pessoa.
- O item revogado da tabela aparece «REVOGADO – sem valor» e não entra no protocolo.
- Os anexos de Pix e de boleto se leem, e o faturamento do Portal do Selo se confere; o fechamento por
  selo e a apuração fiscal incompleta se identificam.
- Os documentos retirados voltam à ficha do protocolo; a correção de pagamento de despesa pede nova
  autorização.

**Segurança e testes**
- Alertas do CodeQL fechados nas despesas (as recusas respondem frase fixa).
- Testes que dependiam da data e do SQLite da máquina deixaram de depender.

## 3.7.10 — o Registro Civil conferido com a lei, atualizar pelo GitHub e a tela ajustável

São 17 mudanças juntadas desde a 3.7.9 (#233 a #249). A suíte inteira rodou no layout novo, na máquina
da integração: 17.651 verdes, nenhuma falha.

**Atenção ao instalar**
- **Esta é a última atualização pelo caminho de sempre.** A 3.7.9 e as anteriores recusam o pacote
  completo (o sistema passou de 2.000 arquivos): esta versão vai como **pacote parcial**, só com o que
  mudou desde a versão instalada. Da 3.7.10 em diante, a tela **Atualizações** avisa a versão nova do
  GitHub e atualiza com a **senha do oficial**, sem escolher arquivo nem colar SHA-256.
- **Colunas novas** no Registro Civil (testamento do óbito, os sinais do óbito de pessoa não identificada,
  a natureza do ato) nascem sozinhas na primeira abertura.
- **O termo de nascimento não fala mais do casamento dos pais** (Lei 8.560/1992, art. 5º), e o de
  casamento passa a dizer **quem presidiu o ato** (decisões do oficial de 02/11/2026).

**Registro Civil — o que o ensaio de atos achou e já está certo**
- Nascimento: «sendo filha de» para a registrada; a ordem do gêmeo se pergunta na lavratura e vai ao
  termo; a lavratura avisa quando a naturalidade declarada não chega à pessoa.
- Casamento: o CPF dos cônjuges no breve relato; o termo diz quem presidiu o ato.
- Óbito: o testamento é pergunta SIM/NÃO; o óbito de pessoa não identificada não afirma o que ninguém
  sabe e traz os sinais do art. 81, também na tela de corrigir; o natimorto se lavra sem nome, com breve
  relato próprio, causa e sepultamento.
- Reconhecimento de paternidade e mudança de prenome: a certidão sai atualizada e não transcreve a
  averbação (Lei 8.560/1992, art. 6º).
- O «(a)» do termo concorda com a pessoa, e o CPF do breve relato sai com pontos.

**Atualizar pelo GitHub**
- O sino avisa a versão nova, e a tela Atualizações mostra o que ela traz e o botão **Baixar e
  atualizar**: o sistema baixa o pacote, confere o SHA-256 e a assinatura da chave da casa, faz o backup,
  aplica, reinicia e volta sozinho se falhar.
- Falha ao preparar uma atualização vira aviso na tela, e não mais erro 500.

**A tela**
- **Letra maior por pessoa** (100% a 150%), no menu de cada um.
- **As colunas da esquerda recolhem**, e a escolha fica guardada por pessoa.
- **A coluna da direita em destaque**: o cronômetro mostra que está correndo, e o WhatsApp avisa quando
  há gente chamando.
- **Gravar não volta ao topo**: depois de um botão, a tela abre com ele embaixo do mouse.

**Segurança**
- Alerta do CodeQL fechado: o pacote enviado vai ao disco com nome dado pelo servidor.

## 3.7.9 — o layout novo como padrão, despesas do titular e o ensaio de atos

São 104 mudanças juntadas desde a 3.7.8 (#128 a #231). A suíte inteira rodou no layout novo, na máquina
da integração.

**Atenção ao instalar**
- **O layout novo é o padrão da casa** (decisão do oficial de 30/10/2026). Quem ainda não escolheu
  abre nele, com o aviso para ficar ou voltar. O layout antigo continua lá, mas os testes dele não
  rodam mais (ficam no código, marcados como antigos).
- **Livro-caixa, Livro Diário, balanço do mês e backup são só do oficial titular.** Quem não é o
  titular não vê esses livros nem muda as configurações de backup. A **senha do oficial** é opcional
  (Administrativo → Senha do oficial): fecha essas telas por cima do login. Senha esquecida só se limpa
  direto no banco.
- **Chave do titular para o backup** (Despesas → Configuração): com ela, as despesas e o livro-caixa
  saem do pacote de backup fechados, e só abrem com a senha do titular. Sem a chave, o backup segue
  como antes.
- **As barras vermelhas** (FERJ/FERC e as outras que não se fecham) ficam inteiras no alto da tela,
  acima da busca, e a **janela de pendências** abre sozinha ao entrar também no layout novo.
- **Colunas e tabelas novas** (protocolo que virou serviço, despesas, RTD fiduciário, pendências do
  e-Protocolo) nascem sozinhas na primeira abertura.
- **A transcrição dos áudios do WhatsApp** ganhou a escolha de onde transcrever, desligada: até alguém
  mudar, o áudio segue para a OpenAI, como hoje.

**Layout novo**
- As fichas do RI, de Notas, do Protesto, do RCPN, do Livro 3, do RCPJ e do RTD em abas ou fases;
  formulários em passos; quadros recolhidos nas telas longas (configurações, protesto, modelos, CTP).
- Testes de todas as telas e de todos os formulários nas duas molduras, e no Chrome de verdade.

**Registro Civil — o ensaio de atos**
- Cada ato praticado pela tela e o documento conferido com a lei e com o padrão da casa
  (`docs/ensaio_de_atos/`). Já corrigidos: o casamento que o Código Civil não admite não se lavra sem
  aviso; o declarante e a testemunha podem ter nascido depois do fato; o estrangeiro sai com
  passaporte e país; a certidão de natimorto traz o sexo do termo. Os demais estão no relatório.
- A matrícula de 32 dígitos se gera desde 03/09/2026 na ficha do assento.

**Despesas e livros do titular**
- Pix por chave só sai se o favorecido confere; demonstrativo de pagamento em PDF, por e-mail e
  WhatsApp; folha como recorrente; contato e comprovante na despesa; autorizar na lista.
- Livro-caixa do mês até agora, previsão de gastos, ISS preliminar no balanço e DARF do carnê-leão
  preenchido.

**Protesto**
- Confirmação com todos os títulos e confirmação parcial com as contagens; custa na retirada; edital
  sem efeito; a chave da CENPROT pela regra do layout oficial; valor que não é número é recusado; o
  lote de instrumentos vai ao token de uma vez.

**RTD e RCPJ**
- Abas dos livros obrigatórios, partes, bens e o que conferir; processo fiduciário, sobrestamento, DOI,
  nome parecido e Livro Auxiliar; o termo de um dia passado fala daquele dia; lista de presença ou
  certidão de não apresentação exigida.

**Centrais e protocolo**
- CNIB por CPF, atendimentos do SAEC e cobranças do ONR; Serviço de Pendências do e-Protocolo
  (Unidade Interligada e e-Óbito); o cálculo que vira serviço, com a correção dos já quitados.

**Outros**
- Data digitada errada volta com aviso; listas com o mais recente em cima; ordenar pela coluna não
  volta ao topo; relatórios de produtividade por período; certidão reprográfica na largura cheia; o
  login com página desatualizada não responde mais «Bad Request».

**Segurança**
- Seis alertas do CodeQL fechados (redirecionamento, expressões regulares lentas, exceção na resposta
  do WhatsApp, a volta da senha do oficial e a leitura do HTML no ensaio).

## 3.7.8 — o Protesto que não deixa errar, sem janela do Python

São 30 mudanças juntadas desde a 3.7.7 (#97 a #126). A suíte roda na máquina
da integração, e não na do desenvolvimento.

**Atenção ao instalar**
- **As configurações que cobram a equipe** (fim do expediente do caixa,
  avisos do cronômetro e as demais da lista) passam a ser alteradas **só pelo
  oficial, na tela, com afirmação escrita**. O próprio banco recusa a mudança
  feita por script, inclusive a que o suporte rode por ordem sua. O fim do
  expediente do caixa está hoje em **19:00**; voltar a 14:00 é pela tela.
- **Doze tabelas novas e colunas novas no Protesto** nascem sozinhas na
  primeira abertura. O ensaio do esquema foi feito em banco vazio, e não numa
  cópia da produção.
- **Os robôs novos nascem desligados**: conferência CENPROT das 8h15, relação
  da guia de repasse, PIX conferido no banco, boleto de repasse no portal da
  CRA e ciência diária do malote às 8h. Cada um se liga na Automação, e os que
  entram em site pedem a senha no cofre.
- **As janelas do Python que abriam a cada 15 minutos param.**

**Protesto — o que passa a travar**
- O protesto só se lavra com a **prova da intimação** (pessoal, digital ou
  por edital); a entrega do aviso só se registra com o **comprovante** e o nome
  de quem recebeu, e o comprovante de outro título é recusado.
- O **selo se confere antes de lavrar**; falha que se sabe antes recusa
  antes, e a do aparelho vira pendência com saída.
- **Títulos irmãos** (mesmo protocolo) aparecem lado a lado; o protesto trava
  quando o irmão de vencimento posterior está pago com o mesmo valor.
- **Conferência CENPROT × sistema** antes de protestar título da Central,
  separando o pago por liquidação no portal do que veio do nosso XML.
- **PIX só conta como pago** com comprovante e crédito localizado no banco;
  dinheiro sem pagamento lançado vira pendência.
- Quem insiste numa trava **afirma por escrito**, e a afirmação fica no log.

**Protesto — o que passa a fazer**
- O clique da remessa traz também **desistências, cancelamentos e
  autorizações** da CRA; desistência alcança todos os títulos do protocolo.
- **Retorno à CRA**: ocorrência já aceita, protocolo já informado ou arquivo
  ainda sem resposta não voltam à fila.
- **Roteiro das Centrais** com condutas cobradas e **encerramento do dia**;
  só o oficial reabre o dia.
- **Guia de repasse** nasce sozinha no dia do pagamento, e o pagamento só sai
  da pendência com a guia paga; o robô pode emitir o boleto no portal da CRA,
  que vai às despesas esperando a sua autorização.
- **Instrumentos em lote**: emitir e assinar vários de uma vez.
- **Averbação de retificação de erro material**, de ofício (art. 25).
- **Selo que faltou** se emite depois, pelo item já pago no protocolo.
- O nome de **quem recebeu o aviso** no canhoto, completado depois, com
  tarefa à escrevente.
- O cedente do acervo vem do cadastro do E-Ofício, com o nome da CRA.

**Correções de ofício**
- Uma fila: o agente ou a escrevente propõe, o oficial aprova com afirmação
  expressa, e o servidor executa.

**WhatsApp**
- O script da conversa voltou a carregar.
- Erro passageiro volta à fila, e a entrega aparece ao vivo com o motivo.
- Quem é a pessoa: cartão de firma e protocolos pelo telefone.

**Malote**
- O robô pode dar a ciência diária às 8h com a senha do cofre, pedindo o
  código de dois fatores quando o malote exigir.

**Segurança**
- Os dois alertas novos do CodeQL (código da comunicação da CRC e extensão do
  documento da despesa) e a leitura do XML de desistência sem expansão de
  entidade.

## 3.7.7 — WhatsApp em tempo real, selo gratuito e cancelado, segurança

São 8 mudanças juntadas desde a 3.7.6. A suíte roda na máquina da
integração, e não na do desenvolvimento.

**Atenção ao instalar**
- **O WhatsApp passa a buscar mensagens de 20 em 20 segundos, 24 horas por
  dia**, dentro do servidor, sempre que a caixa-postal estiver configurada. O
  atendente com IA e o aviso de fora do horário continuam dependendo de cada
  um estar ligado na tela; nada disso nasce ligado.
- **Colunas novas no WhatsApp** (arquivos do cliente e entrega da mensagem),
  todas acrescentadas sem mexer no que existe.
- **Selo cancelado no Portal**: na AV-9 da matrícula 2, o botão «O selo … foi
  cancelado no Portal do Selo?» termina o que o script de 28/10 deixou, e em
  seguida «Selar este ato» marcado **isento**, com o motivo.

**WhatsApp**
- A mensagem do cliente chega à tela em segundos, com a hora em que ele a
  mandou (e não a hora em que o sistema a buscou).
- Aviso do Windows, som, título piscando e cartão no canto quando chega
  mensagem nova. Nos balcões que abrem o sistema por `http://<ip>:8765` o
  aviso do Windows depende de política do Chrome ou de `https`; o som, o
  título e o cartão funcionam.
- Foto, PDF, documento, áudio e vídeo do cliente ficam guardados e abrem na
  conversa; a casa também manda arquivo com legenda.
- A entrega aparece em cada mensagem: enviada, entregue, lida ou não chegou.
- A IA passa a conversa para uma pessoa quando o cliente manda arquivo ou
  insiste depois de quatro respostas automáticas; o aviso de passagem não
  conta mais como resposta.
- Horário de atendimento, aviso de fora do horário, respostas prontas e
  conversa parada resolvida depois de alguns dias, na tela do atendente.

**Selo**
- **Item gratuito não paga selo pago**, e ato isento não sela com item
  cobrado ligado a ele. A tela diz qual item é e o que fazer.
- **O selo cancelado no Portal não volta**: a nova tentativa pede outro selo,
  e não o mesmo. Botão na ficha do RI para registrar o cancelamento feito no
  Portal.

**Despesas e cobrança**
- **Todos os usuários cadastram despesa**; o escrevente vê só as que
  cadastrou. Toda despesa continua esperando a autorização do oficial.
- **Unicred**: autenticação confirmada com o modelo da própria Unicred, e o
  token vale 8 horas.

**Segurança**
- A prévia do teor das Notas não roda script vindo do texto gravado.
- Expressões que travavam com textos grandes (a barreira de privacidade da
  ajuda, o editor de modelos, o título da comunicação da CRC) passam a
  responder em milissegundos.
- O «volte para» das telas continua aceitando só caminho do próprio sistema.

## 3.7.6 — protesto em dia com a CRA e a CENPROT, cobrança por boleto, WhatsApp

São 38 mudanças juntadas desde a 3.7.5. A suíte roda na máquina da
integração, e não na do desenvolvimento.

**Atenção ao instalar**
- **Seis retornos à CRA passam de «enviado» para «recusado»** sozinhos, quando
  o esquema abre: são os de 28/10/2026 que a CRA recusou (código 2161) e a tela
  mostrava como enviados. Os atos deles não contam como informados, e não voltam
  à fila sem alguém mandar.
- **O protesto passa a ser no dia útil seguinte ao prazo-limite do devedor**
  (por edital ou pessoal). Antes desta versão o sistema aceitava protestar no
  próprio prazo-limite.
- **Títulos da CENPROT (código TAB)** ganham o apresentante próprio. Um botão
  na tela do XML traz nome, documento e tipo do cadastro do E-Ofício, e o
  clique troca o nome gravado onde ele não era o que foi à Central.

**Protesto**
- **Tríduo**: o protesto se lavra no dia útil seguinte ao prazo-limite (CN-MA
  art. 922, § 1º, e art. 925, § 4º).
- **Retorno à CRA**: o arquivo que a CRA recusa fica **recusado**, com o
  código e o motivo na tela, e com botão para devolver os atos à fila. Ato
  desfeito (selo que não saiu, protesto tornado sem efeito) não entra no
  retorno, e o que já tinha ido aparece num aviso. Ato do mesmo protocolo com
  outra ocorrência fica para o próximo arquivo.
- **XML da CENPROT**: o apresentante TAB vem do próprio título, um bloco por
  solicitante, como o E-Ofício mandava; o aviso, o instrumento e o termo deixam
  de mostrar o documento de outra pessoa.
- **Pedido de protesto da CENPROT** não cria título repetido nem grava
  protocolo fora da forma da casa.

**Dinheiro**
- **Cobrança por boleto** pelo Banco Inter e pela Unicred, do protocolo ao
  depósito prévio.
- **Despesas recorrentes**: o Pix do mês se carrega esperando a autorização do
  oficial; o resto avisa.
- **FERJ** vazio vale 12% no Livro Diário e na NFS-e; a **NFS-e** usa a data do
  recibo como competência.

**Registro de Imóveis**
- **Qualificação assistida** no protocolo, com os dois resultados (positiva ou
  negativa).
- **Selo da conferência de documento eletrônico** (16.42) a partir do
  protocolo, com etiqueta e comprovante em PDF; o subitem de faixa do caixa
  (16.45.33) vai ao TJ como o item (16.45).
- **Certidões do ONR**: a emissão que caiu depois de gravar é amarrada, sem
  gastar outro selo.

**Registro Civil**
- Terceira saída do **pai não declarado**: a mãe não compareceu, averiguação
  não iniciada.
- O que foi cancelado sai das listas de pendência; a remessa do **IBGE** sai
  com o nome certo do CARTINF.ZIP, os seis arquivos e o RC-10.

**Balcão, WhatsApp e avisos**
- **WhatsApp**: tela de conversa como num aplicativo, atalho flutuante com as
  não respondidas e envio por modelo da Meta (desligado de fábrica).
- **Automação**: um e-mail por dia em vez de um por aviso; as rotinas rodam no
  horário e sem abrir janela; o cofre trancado aparece sempre no painel.
- **Portal e avisos**: exigência de qualquer atribuição e «pronto» pela marca
  do balcão. O protocolo do caixa não abre mais com a atribuição RI marcada.
- **Problemas relatados**: exportação mascarada, retorno do desenvolvimento e
  a tarefa agendada que sincroniza a lista.

**Segurança**
- Telas que davam HTTP 500 passam a avisar; robôs se identificam.
- Pastas digitadas no RI e nas Notas só dentro da casa; XML do CENPROT sem
  entidade externa; TLS 1.2 no selador; alertas do CodeQL corrigidos.

## 3.7.5 — automação, despesas, NFS-e, WhatsApp, painéis e as travas novas do balcão

São 45 mudanças juntadas desde a 3.7.4, e a suíte de testes sai inteira
verde no PostgreSQL. As principais, por assunto:

**Rotinas, avisos e segurança**
- **Central de automação**: um despachante único roda as rotinas da casa, com
  avisos em mais de um canal (painel, tarefa, e-mail) e o cofre aberto pela
  senha-mestra. A senha do e-mail dos avisos fica num arquivo próprio, fora do
  cofre, para o aviso «cofre trancado» conseguir sair.
- **Backup no horário** pela automação, com teste de restauração e alerta de
  falha.
- **Robôs** em lista fechada e sempre identificados («a mando de quem agem»);
  exportação em CSV sem fórmula; cota de IA reservada antes de ir à rede.
- O agente de IA lê o banco com papel de leitura, sem superusuário.

**Dinheiro**
- **Despesas**: cadastro, autorização do oficial, pagamento pelo Banco Inter
  (nasce desligado) e conferência no extrato. **Carnê-leão e livro-caixa** do
  titular.
- **NFS-e** no leiaute 1.01: cancelamento aceito pelo XSD, grupo IBS/CBS,
  DANFSe montado pela casa e apuração mensal do ISS.
- **Livro Diário**: o FERJ passa a ser 12% do emolumento.

**Registro de Imóveis**
- **Selar a prenotação pendente** usa o apresentante já gravado — antes o
  selador recusava por «nomes das partes» (problema #145).
- **Qualificação assistida**: a IA rascunha as exigências da nota devolutiva;
  a nota tem lugar claro no protocolo.
- **Busca em texto livre** no teor do acervo, com resumo da situação jurídica.
- **ONR**: certidões no automático (o robô prepara, o escrevente aprova) e
  andamento das prenotações no Acompanhamento de Títulos.

**Registro Civil**
- **Nascimento sem o pai declarado** só se lavra com o termo de alegação de
  paternidade (a mãe indica o suposto pai) ou o termo negativo (Lei nº
  8.560/1992, art. 2º). O termo nasce com o assento, sai para imprimir na
  ficha, e a alegação não remetida ao juiz aparece no painel.
- **Selo da materialização** de certidão de outra serventia (item 14.5.1).
- **Carga da CRC**: a idade da filiação vai só com o número.

**Protesto**
- **Controle do tríduo**: antes do prazo o protesto é recusado; depois dele,
  exige o motivo do atraso, que sai no instrumento.
- **Intimação digital**: comprovante, envio do edital à CENPROT, e a entregue
  sem leitura segue para o edital. O pedido de protesto da CENPROT vira título
  pela tela de pendências.
- **Retorno à CRA** com uma linha por protocolo (título com dois devedores).

**RCPJ e RTD**
- Os **termos de encerramento diário** do mês se juntam num PDF único,
  assinado com o certificado A3 do delegatário. O encerramento continua
  manual, todo dia.

**Balcão e atendimento**
- **WhatsApp** com atendente de IA, etiquetas, setor, transferência e painel do
  prazo; **avisos de andamento** ao cliente por e-mail.
- **Ouvidoria e pesquisa de satisfação**; **portal do cliente** com código de
  acompanhamento no recibo.
- **Painel de senhas** para a TV da recepção e o papel de 80 mm.
- **Leitor de digital** ligado ao cartão de autógrafo; **leitura por IA** de
  documentos de identidade e de veículo nas Notas.
- **Caixa-postal**: autenticar, ler o envelope e confirmar os itens.
- **Nota de exigência** em todas as atribuições, e **tarefa a partir do
  protocolo**.
- **Painel do gestor no celular**, só com números agregados.

**Código público**
- A organização de pastas da serventia saiu do código e da documentação
  técnica: a pasta do malote e a dos comprovantes de gratuidade passam a vir
  só da configuração.

## 3.7.4 — o agente de minutas do RI e das Notas

- **Um quadro «Agente de minutas (IA)»** na ficha da matrícula (Registro de
  Imóveis) e no ato em lavratura (Notas: escritura, procuração, procuração
  previdenciária, substabelecimento, revogação, ata notarial e ata para
  usucapião). Ele lê os documentos que a pessoa marca — os da prenotação e do
  protocolo geral, ou os que ela junta na hora — e prepara o **primeiro texto**
  do ato.
- **Instruções iniciais e de revisão.** A revisão parte do texto como ele está,
  inclusive com o que já foi corrigido à mão, e toda versão fica guardada.
- **Ele não inventa:** o que falta ou está ilegível sai como
  `[COMPLETAR: …]` e na lista de pendências, e a versão mostra de que documento
  e página saiu cada dado importante.
- **Ele não lavra, não numera, não sela e não cobra.** No RI a minuta vai para a
  fila «Minutas a revisar e lavrar»; nas Notas, para o teor do ato em lavratura.
  Quem pratica o ato é a pessoa.
- Usa o provedor de IA configurado pela serventia, com teto diário de pedidos.
  Ver [`tecnico/O_AGENTE_DE_MINUTAS.md`](tecnico/O_AGENTE_DE_MINUTAS.md).

## 3.7.3 — máquina não assina ato, e ninguém assina por ela

- Quando quem está na tela é um **robô** (conta marcada como robô) ou **não há
  ninguém logado**, o campo de quem praticou o ato fica
  **«PENDENTE — assina quem selar»**. Antes saía o nome da substituta ou do
  oficial cadastrado, que não praticaram o ato.
- **Quem sela assina:** ao selar, o nome de quem obteve o selo entra no lugar da
  marca. O selo continua recusando sair em nome de máquina.
- O texto já lavrado não se reescreve: só troca o campo que contém exatamente a
  marca.

## 3.7.2 — revisão de segurança e correções da publicação

- A assinatura do pacote de atualização é conferida de novo na hora de aplicar.
- Estorno de caixa já fechado exige quem aprove.
- O robô não sela; os atos isentos do dia têm controle próprio.
- Os modelos editáveis não aceitam HTML com script.
- A trilha de auditoria passou a ser encadeada.
- Correções de impressão (folha do casamento, testemunhas), do selo da certidão
  eletrônica da CRC, da intimação digital sem PDF e do código de validação do
  selo.
- O repositório público passou a levar os arquivos de dados que o código lê e a
  documentação técnica sanitizada (`docs/tecnico/`).

## 3.7.0 — PostgreSQL

- O banco de dados passou a ser o **PostgreSQL** (antes, SQLite). Ver
  [`REQUISITOS.md`](REQUISITOS.md#o-banco-de-dados-postgresql).
