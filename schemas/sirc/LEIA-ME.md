# Os XSD do SIRC

`MovimentoNascimentoTO.xsd`, `MovimentoObitoTO.xsd` e `MovimentoCasamentoTO.xsd`,
layout 5.0, copiados do texto do manual público «SIRC – Recomendações Técnicas»,
versão 7.4 (seções 8.1 a 8.3). Só se tiraram o rodapé de página e as linhas em
branco, e se juntou o atributo que o PDF partiu em duas linhas. Não são o arquivo
baixado do portal: se a Dataprev publicar versão nova, trocar aqui.

O XSD diz o que cabe, e não o que a Central cobra: quase todo
campo é `minOccurs="0"`, e o SIRC-Web recusa a falta de vários deles.
