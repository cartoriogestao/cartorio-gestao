/* A CHAMADA AO ESCREVENTE (22/12/2026) — `_whatsapp_atalho.html`.
 *
 * «Ele deve entrar em contato com os esccreventes com chamadas bem chamativas
 *  para receber a informacao que falta» — o titular.
 *
 * Há cliente esperando resposta de pessoa: a tela inteira chama, com som que
 * repete, título da aba piscando e aviso do Windows onde o navegador liberar.
 * A resposta se escreve ali mesmo e vai ao cliente pela rota de envio de sempre
 * (`/whatsapp/<id>/enviar`), com a mesma régua das 24 h da Meta.
 * «Adiar» tira por 2 minutos, e só isso: a chamada só acaba quando alguém
 * responde (`wa_chamada.pendentes`, no servidor).
 *
 * Tudo o que vem do servidor entra por `textContent`. A pergunta não renova a
 * sessão; vencida ela, este arquivo para de perguntar.
 */
(function () {
  "use strict";

  if (window.top !== window) {
    return;                       // dentro da gaveta não se chama de novo
  }
  var origem = document.querySelector("[data-wa-chamada]");
  if (!origem) {
    return;
  }
  var url = origem.getAttribute("data-url");
  var csrf = origem.getAttribute("data-csrf");
  var PERGUNTAR_MS = 10000;
  var TOCAR_MS = 12000;
  var ADIAR_MS = 2 * 60 * 1000;
  var CHAVE = "cg.chamada.adiada.";
  var relogio = null;
  var caixa = null;
  var assinatura = "";
  var toque = null;
  var pisca = null;
  var tituloAntes = "";
  var audio = null;
  var avisadas = {};
  var vivas = [];

  function ligarSom() {
    try {
      var Contexto = window.AudioContext || window.webkitAudioContext;
      if (!audio && Contexto) {
        audio = new Contexto();
      }
      if (audio && audio.state === "suspended") {
        audio.resume();
      }
      if ("Notification" in window && window.isSecureContext &&
          Notification.permission === "default") {
        Notification.requestPermission();
      }
    } catch (e) { /* sem som, a tela continua chamando */ }
  }
  document.addEventListener("pointerdown", ligarSom);
  document.addEventListener("keydown", ligarSom);

  function tocar() {
    if (!audio || audio.state !== "running") {
      return;
    }
    [0, 0.25, 0.5, 0.9, 1.15, 1.4].forEach(function (atraso, i) {
      var osc = audio.createOscillator();
      var vol = audio.createGain();
      osc.type = "square";
      osc.frequency.value = i % 2 ? 660 : 990;
      vol.gain.value = 0.18;
      osc.connect(vol);
      vol.connect(audio.destination);
      osc.start(audio.currentTime + atraso);
      osc.stop(audio.currentTime + atraso + 0.18);
    });
  }

  function adiadaAte(chamada) {
    try {
      var v = (window.localStorage.getItem(CHAVE + chamada.conversa_id) || "").split("|");
      return v[1] === chamada.marca ? Number(v[0]) : 0;
    } catch (e) {
      return 0;
    }
  }

  /* Adiar libera a tela: vale para todas as que estão na fila agora. A que
     chegar depois, ou com mensagem nova, chama na hora. */
  function adiar() {
    try {
      vivas.forEach(function (c) {
        window.localStorage.setItem(CHAVE + c.conversa_id,
                                    (Date.now() + ADIAR_MS) + "|" + c.marca);
      });
    } catch (e) { /* sem armazenamento, volta na próxima pergunta */ }
    fechar();
  }

  function fechar() {
    if (caixa) {
      caixa.remove();
      caixa = null;
    }
    assinatura = "";
    window.clearInterval(toque);
    window.clearInterval(pisca);
    if (tituloAntes) {
      document.title = tituloAntes;
      tituloAntes = "";
    }
  }

  function novo(tag, classe, texto) {
    var e = document.createElement(tag);
    if (classe) {
      e.className = classe;
    }
    if (texto) {
      e.textContent = texto;
    }
    return e;
  }

  function espera(minutos) {
    if (minutos < 60) {
      return minutos + " min";
    }
    if (minutos < 1440) {
      return Math.floor(minutos / 60) + " h " + (minutos % 60) + " min";
    }
    return Math.floor(minutos / 1440) + " dia(s)";
  }

  function codigo() {
    return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
  }

  function enviar(chamada, campo, botao, situacao) {
    var texto = campo.value.trim();
    if (!texto) {
      situacao.textContent = "Escreva a resposta antes de enviar.";
      campo.focus();
      return;
    }
    var dados = new FormData();
    dados.append("csrf_token", csrf);
    dados.append("rascunho", texto);
    dados.append("envio_token", codigo());
    botao.disabled = true;
    situacao.textContent = "Enviando…";
    fetch("/whatsapp/" + chamada.conversa_id + "/enviar", {
      method: "POST", body: dados, credentials: "same-origin",
      headers: {"Accept": "application/json", "X-CSRF-Token": csrf}
    }).then(function (r) { return r.json(); }).then(function (j) {
      if (j.ok) {
        fechar();
        perguntar();
        return;
      }
      botao.disabled = false;
      situacao.textContent = "NÃO FOI: " + (j.motivo || j.erro || "a mensagem não saiu.") +
        " Abra a conversa para resolver.";
    }).catch(function () {
      botao.disabled = false;
      situacao.textContent = "NÃO FOI: confira a conexão e abra a conversa.";
    });
  }

  function desenhar(chamada, total) {
    fechar();
    caixa = novo("div", "wa-chamada");
    var cartao = novo("section", "wa-chamada-cartao");
    cartao.setAttribute("role", "alertdialog");
    cartao.setAttribute("aria-label", "Cliente esperando resposta no WhatsApp");
    var topo = novo("header", "wa-chamada-topo");
    topo.appendChild(novo("strong", "", "CLIENTE ESPERANDO RESPOSTA NO WHATSAPP"));
    topo.appendChild(novo("span", "", "há " + espera(chamada.minutos) +
                          (total > 1 ? " · 1 de " + total : "")));
    cartao.appendChild(topo);
    cartao.appendChild(novo("h2", "", chamada.nome + " — " + chamada.setor_nome));
    if (chamada.mensagens.length) {
      cartao.appendChild(novo("p", "wa-chamada-rotulo", "O cliente escreveu:"));
      chamada.mensagens.forEach(function (m) {
        cartao.appendChild(novo("blockquote", "", m));
      });
    }
    if (chamada.falta.length) {
      cartao.appendChild(novo("p", "wa-chamada-rotulo",
                              "O que falta (" + chamada.numeros.join(", ") + "):"));
      chamada.falta.forEach(function (f) {
        cartao.appendChild(novo("p", "wa-chamada-falta", f));
      });
    }
    var campo = novo("textarea");
    campo.rows = 4;
    campo.maxLength = 4000;
    campo.placeholder = "Escreva a resposta. Ela vai direto para o cliente.";
    campo.setAttribute("aria-label", "Resposta ao cliente");
    cartao.appendChild(campo);
    var situacao = novo("p", "wa-chamada-situacao");
    situacao.setAttribute("aria-live", "polite");
    var acoes = novo("div", "wa-chamada-acoes");
    var mandar = novo("button", "wa-chamada-enviar", "Enviar ao cliente");
    mandar.type = "button";
    mandar.addEventListener("click", function () { enviar(chamada, campo, mandar, situacao); });
    var abrir = novo("a", "", "Abrir a conversa");
    abrir.href = "/whatsapp/" + chamada.conversa_id;
    abrir.addEventListener("click", adiar);
    var depois = novo("button", "", "Adiar 2 min");
    depois.type = "button";
    depois.addEventListener("click", adiar);
    acoes.appendChild(mandar);
    acoes.appendChild(abrir);
    acoes.appendChild(depois);
    cartao.appendChild(acoes);
    cartao.appendChild(situacao);
    if (!audio || audio.state !== "running") {
      cartao.appendChild(novo("p", "wa-chamada-som", "Clique na tela para ligar o som."));
    }
    caixa.appendChild(cartao);
    document.body.appendChild(caixa);

    tituloAntes = document.title;
    var ligado = false;
    pisca = window.setInterval(function () {
      ligado = !ligado;
      document.title = ligado ? "🔴 CLIENTE ESPERANDO" : tituloAntes;
    }, 800);
    tocar();
    toque = window.setInterval(tocar, TOCAR_MS);
    if (!avisadas[chamada.conversa_id + chamada.marca] &&
        "Notification" in window && Notification.permission === "granted") {
      avisadas[chamada.conversa_id + chamada.marca] = true;
      try {
        var n = new Notification("CLIENTE ESPERANDO no WhatsApp", {
          body: chamada.nome + ": " + (chamada.mensagens.slice(-1)[0] || ""),
          tag: "cg-chamada-" + chamada.conversa_id, requireInteraction: true
        });
        n.onclick = function () { window.focus(); n.close(); };
      } catch (e) { /* a tela e o som já chamam */ }
    }
  }

  function receber(lista) {
    var naConversa = window.location.pathname.match(/^\/whatsapp\/(\d+)$/);
    vivas = lista.filter(function (c) {
      c.marca = c.numeros.join(",") + "#" + c.mensagens.join("|");
      return adiadaAte(c) <= Date.now() &&
        !(naConversa && Number(naConversa[1]) === c.conversa_id);
    });
    if (!vivas.length) {
      fechar();
      return;
    }
    var atual = vivas[0];
    var nova = atual.conversa_id + atual.marca;
    var escrevendo = caixa && caixa.querySelector("textarea").value.trim();
    var aindaHa = vivas.some(function (c) {
      return assinatura.indexOf(c.conversa_id + "@") === 0;
    });
    if (escrevendo && aindaHa) {
      return;                     // não se troca o cartão de quem está escrevendo
    }
    if (assinatura !== atual.conversa_id + "@" + nova) {
      desenhar(atual, vivas.length);
      assinatura = atual.conversa_id + "@" + nova;
    }
  }

  function perguntar() {
    fetch(url, {credentials: "same-origin", headers: {"Accept": "application/json"}})
      .then(function (r) {
        var tipo = r.headers.get("Content-Type") || "";
        if (r.redirected || (r.ok && tipo.indexOf("application/json") !== 0)) {
          window.clearInterval(relogio);
          fechar();
          return null;
        }
        return r.ok ? r.json() : null;
      })
      .then(function (j) {
        if (j && j.chamadas) {
          receber(j.chamadas);
        }
      })
      .catch(function () { /* a próxima pergunta tenta de novo */ });
  }

  relogio = window.setInterval(perguntar, PERGUNTAR_MS);
  perguntar();
})();
