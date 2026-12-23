# HTTPS na rede da serventia

Desligado por padrão. O endereço `http://` continua no ar com o HTTPS ligado.

## Ligar

1. No servidor, uma vez: `installer/LIGAR_HTTPS.cmd` (libera a porta 8443 no Firewall,
   só para a rede local). Instalação nova já sai com a regra.
2. Configurações → Rede → «Endereço seguro (HTTPS)» e reiniciar o servidor.
3. Em cada computador, uma vez: `INSTALAR_HTTPS.cmd` (vem no pacote do cliente, na
   tela Rede). Conferir o código SHA-256 com o da tela de Configurações.

## Como funciona

- O servidor cria a própria autoridade certificadora (`https_certificado.py`), restrita
  por `NameConstraints` à rede local e ao nome da máquina. Fica em `https/` na pasta de
  dados; a chave não sai de lá. O certificado do servidor se renova sozinho ao subir.
- O waitress não fala TLS: `https_frente.py` abre o TLS e repassa a uma porta interna
  de 127.0.0.1, preservando o IP de quem pediu.
- Pelo HTTPS o cookie é `__Host-cg_sessao`, com `Secure`, e sobrevive ao fechar o
  navegador. Os prazos de inatividade e o prazo máximo (Configurações → Alertas e
  sessão) valem do mesmo jeito.

## Se der errado

- Aviso de certificado no navegador: o `INSTALAR_HTTPS.cmd` não rodou naquele
  computador. O endereço `http://` segue funcionando.
- Trocar a autoridade (apagar `https/` e reiniciar) obriga a reinstalar em todos.
- Desligar: desmarcar em Configurações e reiniciar.
