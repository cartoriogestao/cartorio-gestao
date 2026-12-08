-- O APLICATIVO «Servidor reserva»: ligar e desligar este Mac como servidor principal.
-- O instalar_aplicativo.sh compila este arquivo em /Applications/Servidor reserva.app.
-- Ele só pergunta e confirma; quem faz é o principal.sh, numa janela do Terminal, para se ver
-- cada passo (e o registro fica em logs/principal-*.log).

set pasta to (POSIX path of (path to home folder)) & "Library/Application Support/CartorioGestao/"
set roteiro to pasta & "sistema/installer/macos/principal.sh"
set titulo to "Servidor reserva"

try
	set estado to do shell script "/bin/bash " & quoted form of roteiro & " estado"
on error mensagem
	display dialog "Não consegui ler a situação deste Mac:" & return & return & mensagem buttons {"Fechar"} default button 1 with title titulo with icon stop
	return
end try

set linhas to paragraphs of estado
set modo to item 1 of linhas
set detalhes to ""
repeat with i from 2 to count of linhas
	set detalhes to detalhes & item i of linhas & return
end repeat

if modo is "PRINCIPAL" then
	set escolha to button returned of (display dialog "ESTE MAC ESTÁ COMO SERVIDOR PRINCIPAL" & return & return & detalhes buttons {"Fechar", "Desligar…"} default button "Fechar" cancel button "Fechar" with title titulo with icon caution)
	if escolha is "Desligar…" then
		set aviso to "Desligar devolve tudo ao servidor Windows:" & return & ¬
			"1. o Windows e este Mac ficam só lendo;" & return & ¬
			"2. o que o Mac gravou é transmitido ao Windows e conferido tabela por tabela;" & return & ¬
			"3. a cópia Windows → Mac é religada, e o Windows volta a lançar." & return & return & ¬
			"Antes: o Windows ligado, com o banco no ar, e os balcões sem lançar." & return & ¬
			"Se o Windows tiver gravado algo depois da queda, para sem transmitir nada." & return & return & ¬
			"Para confirmar, digite DESLIGAR:"
		set resposta to text returned of (display dialog aviso default answer "" buttons {"Cancelar", "Desligar"} default button "Desligar" cancel button "Cancelar" with title titulo with icon caution)
		if resposta is "DESLIGAR" then
			tell application "Terminal"
				activate
				do script "/bin/bash " & quoted form of roteiro & " desligar DESLIGAR"
			end tell
		else
			display dialog "Não confirmado: nada foi feito." buttons {"OK"} default button 1 with title titulo
		end if
	end if
else
	set escolha to button returned of (display dialog "ESTE MAC ESTÁ COMO RESERVA" & return & return & detalhes buttons {"Fechar", "Ligar como principal…"} default button "Fechar" cancel button "Fechar" with title titulo with icon note)
	if escolha is "Ligar como principal…" then
		set aviso to "Ligar faz este Mac assumir como servidor principal:" & return & ¬
			"1. se o Windows ainda responder, ele fica só lendo;" & return & ¬
			"2. a cópia Windows → Mac para, e o banco do Mac é guardado (o marco da volta);" & return & ¬
			"3. o servidor do Mac reinicia gravando, na porta 8765." & return & return & ¬
			"Use quando o servidor Windows caiu. Não ligue o serviço do Windows depois disso:" & return & ¬
			"a volta é pelo Desligar, deste aplicativo." & return & return & ¬
			"Para confirmar, digite LIGAR:"
		set resposta to text returned of (display dialog aviso default answer "" buttons {"Cancelar", "Ligar"} default button "Ligar" cancel button "Cancelar" with title titulo with icon caution)
		if resposta is "LIGAR" then
			tell application "Terminal"
				activate
				do script "/bin/bash " & quoted form of roteiro & " ligar LIGAR"
			end tell
		else
			display dialog "Não confirmado: nada foi feito." buttons {"OK"} default button 1 with title titulo
		end if
	end if
end if
