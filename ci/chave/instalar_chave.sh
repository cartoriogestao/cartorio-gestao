#!/bin/bash
# INSTALA A CHAVE DA SUÍTE no servidor reserva (macOS) — roda uma vez, com sudo.
#
#   sudo bash ci/chave/instalar_chave.sh
#   bash ci/chave/montar_app.sh          # o app da barra de menus (sem sudo)
#
# O que faz (e só isto):
#   1. copia o controlador e o religar.sh para uma pasta do root (o root não roda código
#      de pasta que o usuário pode trocar). O religar.sh é o que o app roda, com a senha
#      do Mac, para religar a chave que alguém desativou (07/12/2026);
#   2. cria a pasta do pedido, do usuário que chamou o sudo (é nela que o app grava);
#   3. confere o teto da VM da suíte e o do contêiner. Mantém o que já vale (a «força
#      total» de 04/12/2026 pôs 24/22 GB) e só sobe o que estiver abaixo de 18/16 GB — ou
#      põe o que vier em CG_CI_MEMORIA_GB / CG_SUITE_MEMORIA. NÃO BAIXE O TETO: com 12/10 GB
#      (27/11/2026) o PostgreSQL do contêiner morreu no meio de três suítes seguidas («in
#      recovery mode», milhares de erros). Quem cede memória à IA é a chave, desligando a VM;
#   4. instala o controlador como LaunchDaemon (br.cartoriogestao.ci-chave), com o dono da
#      pasta do pedido (--dono): se a pasta sumir, o controlador a refaz;
#   5. se o teto mudou e não há suíte rodando, reinicia a VM e o executor para valer já.
#
# Desfazer: ver docs/CI_EXECUTOR.md, «A chave da suíte».
set -euo pipefail
trap 'echo "PAROU na linha $LINENO: $BASH_COMMAND" >&2' ERR

[ "$(id -u)" -eq 0 ] || { echo "Rode com sudo."; exit 1; }
QUEM="${SUDO_USER:?rode com sudo a partir do seu usuário}"
AQUI="$(cd "$(dirname "$0")" && pwd)"
cd /

ROTULO="br.cartoriogestao.ci-chave"
PROGRAMA="/Library/Application Support/CartorioGestao/chave-da-suite"
PEDIDOS="/Users/Shared/CartorioGestao/chave-da-suite"
LOGS="/Library/Logs/CartorioGestao"
VM_PLIST="/Library/LaunchDaemons/br.cartoriogestao.ci-colima.plist"
EXEC_PLIST="/Library/LaunchDaemons/br.cartoriogestao.ci-executor.plist"
MINIMO_VM=18   # GB; o contêiner fica com 2 GB a menos

[ -f "$VM_PLIST" ] && [ -f "$EXEC_PLIST" ] || { echo "O executor da suíte não está instalado (ci/suite/instalar_executor.sh)."; exit 1; }

echo "== 1. o controlador e o religar.sh, numa pasta do root"
install -d -o root -g wheel -m 755 "$PROGRAMA" "$LOGS"
install -o root -g wheel -m 755 "$AQUI/controlador.py" "$PROGRAMA/controlador.py"
install -o root -g wheel -m 755 "$AQUI/religar.sh" "$PROGRAMA/religar.sh"

echo "== 2. a pasta do pedido, de $QUEM"
install -d -o root -g wheel -m 755 /Users/Shared/CartorioGestao
install -d -o "$QUEM" -g staff -m 755 "$PEDIDOS"
if [ ! -f "$PEDIDOS/pedido.json" ]; then
  # Sem pedido: a última escolha que o controlador registrou (o estado), ou o automático.
  /usr/bin/python3 -I - "$PROGRAMA" <<'EOF' | sudo -u "$QUEM" /bin/sh -c "umask 022; cat > '$PEDIDOS/pedido.json'"
import json, sys, time
pedido = {"modo": "auto", "agenda": [{"dias": [0, 1, 2, 3, 4], "inicio": "08:00", "fim": "18:00"}]}
for nome in ("ultimo-pedido.json", "estado.json"):
    try:
        e = json.load(open(sys.argv[1] + "/" + nome, encoding="utf-8"))
    except (OSError, ValueError):
        continue
    if e.get("modo") in ("auto", "suite", "ia") and isinstance(e.get("agenda"), list):
        pedido = {"modo": e["modo"], "agenda": e["agenda"], "prioridade_ia": e.get("prioridade_ia") is True}
        if isinstance(e.get("ate"), (int, float)):   # «por X horas»: vencido, volta ao automático
            if e["ate"] > time.time():
                pedido["ate"] = e["ate"]
            else:
                pedido["modo"] = "auto"
        break
print(json.dumps(pedido, ensure_ascii=False, indent=2))
EOF
  echo "pedido refeito: $(tr -d ' \n' < "$PEDIDOS/pedido.json")"
fi

echo "== 3. o teto da VM e o do contêiner"
TETO="$(/usr/bin/python3 - "$VM_PLIST" "$EXEC_PLIST" "$MINIMO_VM" "${CG_CI_MEMORIA_GB:-}" "${CG_SUITE_MEMORIA:-}" <<'EOF'
import plistlib, sys
vm, exe, minimo, pedido_vm, pedido_cont = sys.argv[1:]
minimo = int(minimo)
with open(vm, "rb") as f:
    pv = plistlib.load(f)
args = pv["ProgramArguments"]
i = args.index("--memory") + 1
atual = int(args[i]) if args[i].isdigit() else 0
novo = int(pedido_vm) if pedido_vm else max(atual, minimo)
with open(exe, "rb") as f:
    pe = plistlib.load(f)
amb = pe.setdefault("EnvironmentVariables", {})
cont_atual = amb.get("CG_SUITE_MEMORIA", "")
n = cont_atual[:-1]
cont_num = int(n) if cont_atual.endswith("g") and n.isdigit() else 0
if pedido_cont:
    cont = pedido_cont
elif minimo - 2 <= cont_num <= novo - 2:
    cont = cont_atual   # o que já vale, se cabe na VM e não está abaixo do mínimo
else:
    cont = "{}g".format(novo - 2)
mudou = str(novo) != args[i] or cont != cont_atual or pv.get("ExitTimeOut") != 180
if mudou:
    args[i] = str(novo)
    pv["ExitTimeOut"] = 180   # o colima precisa de tempo para parar a VM com calma
    amb["CG_SUITE_MEMORIA"] = cont
    with open(vm, "wb") as f:
        plistlib.dump(pv, f)
    with open(exe, "wb") as f:
        plistlib.dump(pe, f)
print("sim" if mudou else "nao", novo, cont)
EOF
)"
chmod 644 "$VM_PLIST" "$EXEC_PLIST"
read -r TETO_MUDOU TETO_VM TETO_CONTEINER <<<"$TETO"
echo "VM: $TETO_VM GB; contêiner: $TETO_CONTEINER ($([ "$TETO_MUDOU" = sim ] && echo mudou || echo 'já estava assim'))"

echo "== 4. o serviço da chave"
cat > "/Library/LaunchDaemons/$ROTULO.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$ROTULO</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/python3</string><string>-I</string><string>$PROGRAMA/controlador.py</string>
    <string>--dono</string><string>$QUEM</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LOGS/chave-da-suite.log</string>
  <key>StandardErrorPath</key><string>$LOGS/chave-da-suite.log</string>
</dict></plist>
EOF
chmod 644 "/Library/LaunchDaemons/$ROTULO.plist"
launchctl bootout "system/$ROTULO" 2>/dev/null || true
launchctl enable "system/$ROTULO"
launchctl bootstrap system "/Library/LaunchDaemons/$ROTULO.plist"

echo "== 5. o teto vale já?"
# O launchd só relê o plist quando o serviço sobe de novo. Sem suíte rodando, tira os dois do
# ar (sem desativá-los): a chave os religa em seguida, já com o teto novo, se a posição for
# «suíte»; se for «IA», ficam fora, e o teto vale quando a suíte voltar.
if [ "$TETO_MUDOU" != sim ]; then
  echo "O teto não mudou: a VM e o executor seguem como estão."
elif pgrep -U ci-runner -f Runner.Worker >/dev/null; then
  echo "Há uma suíte rodando: ela termina com o teto antigo; o novo vale quando a VM religar."
else
  launchctl bootout system/br.cartoriogestao.ci-executor 2>/dev/null || true
  launchctl bootout system/br.cartoriogestao.ci-colima 2>/dev/null || true
  echo "A VM e o executor saíram do ar; a chave os religa com o teto novo (1–2 min)."
fi

echo
echo "Pronto. A chave já vale; o app tem «Religar a chave…» se alguém a desativar."
echo "O app, sem sudo (se ainda não estiver montado):  bash ci/chave/montar_app.sh"
