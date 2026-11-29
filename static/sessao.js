/* A SESSÃO NA TELA (T028, 29/11/2026): vencer não leva o que se digitou.
 *
 * 1. O QUE CONTA COMO GENTE: tecla, clique, rolagem, texto inserido ou colado, nesta página e
 *    nos quadros da casa (a gaveta da Comunicação). Movimento do mouse não conta, nem evento
 *    que um script dispara. A atividade segue na hora (e depois, no máximo, a cada 30 s): quem
 *    volta no último minuto não cai. Vale para todo papel.
 * 2. QUANDO VENCE: a tela é coberta (o que está nela não se lê) e oferece entrar de novo em
 *    outra aba, pela entrada de sempre, com a senha e as duas etapas. Se volta a MESMA pessoa,
 *    o token dos formulários abertos é trocado e a tela se descobre. Outra pessoa não a vê.
 * 3. AO ENVIAR (formulário, anexo ou `fetch` que grava), SEM ESPERAR REDE no uso normal: pela
 *    última resposta do servidor (a da própria página, ao abrir), ainda há sessão? Se há, vai na
 *    hora, como sempre foi. Só consulta antes se, por essa conta, ela pode ter vencido, se a aba
 *    voltou de oculta ou suspensa, se o relógio pulou ou se alguém entrou ou saiu em outra aba; e,
 *    nesse intervalo, o navegador avisa quem tenta sair da tela. Vencida, não envia: cobre, e a
 *    página fica como estava. O servidor continua recusando token velho.
 *
 * Nada do que se digita é guardado no navegador, em cookie ou no endereço.
 * SEM SCRIPT, o servidor responde com a página `sessao_encerrada.html`.
 */
(function () {
  "use strict";

  var marca = document.querySelector('meta[name="cg-sessao"]');
  if (!marca || window.CGSessao) { return; }
  var EU = parseInt(marca.getAttribute("content"), 10);
  var ESTADO = "/sessao/estado";
  var INTERVALO = 60000;
  var MINIMO_ENTRE_AVISOS = 30000;
  var MARGEM = 30000;          // perto do fim, consulta
  var SALTO = 5000;            // relógios que se afastam mais que isto: a máquina dormiu
  var buscarCru = window.fetch.bind(window);

  /* NO QUADRO (a gaveta): quem vigia e cobre é a janela de cima. */
  var deCima = null;
  try { if (window.parent !== window) { deCima = window.parent.CGSessao || null; } } catch (e) { deCima = null; }
  if (deCima && deCima.usuario !== EU) { deCima = null; }

  /* ------------------------------------------------------------ perguntar */
  var houveGente = false;
  var ultimaPergunta = 0;      // quando a última resposta boa chegou
  var ultimoEstado = null;
  var estadoData = 0;          // o instante a que o estado se refere, nos dois relógios
  var estadoPerf = 0;
  var incerta = true;
  var ordem = 0;
  var ordemDaDuvida = 0;
  var tokenMudou = false;

  /* A PRÓPRIA PÁGINA É A PRIMEIRA RESPOSTA: o servidor acabou de renovar a sessão para desenhá-la.
     Não vale a que veio da memória do navegador (Voltar, aba restaurada). */
  (function () {
    var nav = window.performance && performance.getEntriesByType && performance.getEntriesByType("navigation")[0];
    var restam = parseInt(marca.getAttribute("data-restam"), 10);
    if (!nav || nav.type === "back_forward" || !nav.transferSize || !(restam > 0)) { return; }
    var campo = document.querySelector('input[name="csrf_token"]');
    ultimoEstado = { viva: true, usuario: EU, csrf: campo ? campo.value : "", restam: restam };
    estadoPerf = nav.requestStart || 0;     // de quando se pediu: nunca a mais
    estadoData = performance.timeOrigin + estadoPerf;
    incerta = false;
  })();

  function duvidar() { incerta = true; ordemDaDuvida = ordem; }

  /* Pela última resposta, ainda há sessão? Não pergunta nada. */
  function aindaHaSessao() {
    if (deCima) { return deCima.aindaHaSessao(); }
    if (coberta || incerta || !minha(ultimoEstado)) { return false; }
    var peloRelogio = Date.now() - estadoData;
    var corrido = performance.now() - estadoPerf;
    if (Math.abs(peloRelogio - corrido) > SALTO) { return false; }
    return Math.max(peloRelogio, corrido) < ultimoEstado.restam * 1000 - MARGEM;
  }
  var emVoo = null;
  var canal = null;
  var relogio = null;
  var coberta = false;

  function agendar(restam) {
    window.clearTimeout(relogio);
    var espera = INTERVALO;
    if (typeof restam === "number") { espera = Math.min(INTERVALO, (restam + 1) * 1000); }
    relogio = window.setTimeout(function () { perguntar(); }, Math.max(1000, espera));
  }

  function perguntar() {
    if (emVoo) { return emVoo; }
    var ativo = houveGente;
    houveGente = false;
    var vez = ++ordem;
    var pedidoData = Date.now();
    var pedidoPerf = performance.now();
    var limite = window.AbortController ? new window.AbortController() : null;
    var fim = limite && window.setTimeout(function () { limite.abort(); }, 8000);
    emVoo = buscarCru(ESTADO + (ativo ? "?ativo=1" : ""), {
      credentials: "same-origin", cache: "no-store", headers: { "Accept": "application/json" },
      signal: limite ? limite.signal : undefined
    }).then(function (r) {
      if (!r.ok) { throw new Error(String(r.status)); }
      return r.json();
    }).then(function (e) {
      ultimaPergunta = Date.now();
      ultimoEstado = e;
      estadoData = pedidoData;             // conta de quando se perguntou: nunca a mais
      estadoPerf = pedidoPerf;
      if (vez > ordemDaDuvida) { incerta = false; }
      aplicar(e);
      agendar(e.viva ? e.restam : 10);
      return e;
    }).catch(function () {
      if (ativo) { houveGente = true; }
      agendar();
      return null;               // sem rede: quem chamou decide
    }).then(function (e) {
      if (fim) { window.clearTimeout(fim); }
      emVoo = null;
      return e;
    });
    return emVoo;
  }

  function minha(e) { return !!e && e.viva && e.usuario === EU; }

  function aplicar(e) {
    if (minha(e)) { trocarToken(e.csrf); descobrir(); return; }
    cobrir(e);
  }

  /* ------------------------------------------------------------ o token */
  function trocarNo(doc, token) {
    doc.querySelectorAll('input[name="csrf_token"]').forEach(function (i) {
      if (i.value !== token) { i.value = token; i.defaultValue = token; }
    });
    doc.querySelectorAll("[data-csrf]").forEach(function (el) {
      if (el.getAttribute("data-csrf") !== token) { el.setAttribute("data-csrf", token); }
    });
  }
  function quadros() {
    var docs = [];
    Array.prototype.forEach.call(document.querySelectorAll("iframe"), function (q) {
      try {
        var d = q.contentDocument;
        var m = d && d.querySelector('meta[name="cg-sessao"]');
        if (m && parseInt(m.getAttribute("content"), 10) === EU) { docs.push(d); }
      } catch (e) { /* quadro de fora */ }
    });
    return docs;
  }
  function trocarToken(token) {
    if (!token) { return; }
    var campo = document.querySelector('input[name="csrf_token"]');
    if (campo && campo.value !== token) { tokenMudou = true; }
    trocarNo(document, token);
    quadros().forEach(function (d) { trocarNo(d, token); });
  }

  /* ------------------------------------------------------------ cobrir */
  var janela = null;
  var tituloAntes = "";

  function montar() {
    janela = document.createElement("dialog");
    janela.className = "sessao-coberta";
    janela.setAttribute("aria-labelledby", "sessao-t");
    var caixa = document.createElement("div");
    caixa.className = "sessao-caixa";
    var t = document.createElement("h2");
    t.id = "sessao-t";
    t.textContent = "Sessão encerrada";
    var p = document.createElement("p");
    p.setAttribute("data-sessao-motivo", "");
    p.setAttribute("role", "alert");
    var acoes = document.createElement("div");
    acoes.className = "sessao-acoes";
    var entrar = document.createElement("a");
    entrar.className = "button primary";
    entrar.setAttribute("data-sessao-entrar", "");
    entrar.href = "/login?next=/sessao/entrei";
    entrar.target = "_blank";
    entrar.textContent = "Entrar de novo, em outra aba";
    entrar.addEventListener("click", function (ev) {
      var aba = window.open(entrar.href, "_blank");
      if (aba) { ev.preventDefault(); }
    });
    var sair = document.createElement("button");
    sair.type = "button";
    sair.className = "button";
    sair.textContent = "Descartar esta tela";
    sair.addEventListener("click", function () {
      if (window.confirm("O que foi digitado nesta tela será perdido. Descartar?")) {
        window.location.href = "/";
      }
    });
    acoes.appendChild(entrar);
    acoes.appendChild(sair);
    caixa.appendChild(t);
    caixa.appendChild(p);
    caixa.appendChild(acoes);
    janela.appendChild(caixa);
    janela.addEventListener("cancel", function (ev) { ev.preventDefault(); });
    document.body.appendChild(janela);
  }

  function cobrir(e) {
    if (!janela) { montar(); }
    var outra = e && e.viva;
    janela.querySelector("[data-sessao-motivo]").textContent = outra
      ? "Outra pessoa entrou neste navegador. Esta tela é de quem a abriu e continua coberta. Para " +
        "voltar a ela, quem entrou sai do sistema e você entra com o seu usuário."
      : ((e && e.motivo) || "Sua sessão foi encerrada.") + " O que você digitou continua nesta tela. " +
        "Entre de novo com o mesmo usuário e volte para esta aba.";
    janela.querySelector("[data-sessao-entrar]").hidden = !!outra;
    if (coberta) { return; }
    coberta = true;
    tituloAntes = document.title;
    document.title = "Sessão encerrada";
    document.documentElement.classList.add("sessao-encerrada");
    if (janela.showModal) { try { janela.showModal(); } catch (x) { janela.setAttribute("open", ""); } }
    else { janela.setAttribute("open", ""); }
  }

  function descobrir() {
    if (!coberta) { return; }
    coberta = false;
    document.title = tituloAntes;
    document.documentElement.classList.remove("sessao-encerrada");
    if (janela.close && janela.open) { janela.close(); } else { janela.removeAttribute("open"); }
  }

  /* com a tela coberta, atalho de teclado nenhum mexe no que está embaixo */
  window.addEventListener("keydown", function (e) {
    if (!coberta) { return; }
    if (e.key === "Escape") { e.preventDefault(); }
    e.stopImmediatePropagation();
  }, true);

  /* ------------------------------------------------------------ atividade */
  var avisoMarcado = null;
  var ultimoAviso = 0;
  function atividade() {
    if (coberta) { return; }
    if (deCima) { deCima.atividade(); return; }
    houveGente = true;
    var falta = MINIMO_ENTRE_AVISOS - (Date.now() - ultimoAviso);
    if (falta <= 0) {
      ultimoAviso = Date.now();
      perguntar();
    } else if (!avisoMarcado) {
      avisoMarcado = window.setTimeout(function () {
        avisoMarcado = null;
        if (houveGente) { ultimoAviso = Date.now(); perguntar(); }
      }, falta);
    }
  }
  function ouvir(doc) {
    ["keydown", "pointerdown", "wheel", "touchmove", "beforeinput", "input", "paste", "drop"].forEach(function (ev) {
      doc.addEventListener(ev, function (e) { if (e.isTrusted) { atividade(); } },
        { capture: true, passive: true });
    });
  }
  ouvir(document);

  /* ------------------------------------------------------------ antes de enviar */
  function contar(o_que) {
    // pelo mesmo canal que ouve: a própria aba não se avisa
    try { (canal || new BroadcastChannel("cg-sessao")).postMessage(o_que); } catch (e) { /* sem canal */ }
  }
  function conferir() {
    if (deCima) { return deCima.conferir(); }
    if (aindaHaSessao()) { return Promise.resolve(ultimoEstado); }
    // a resposta que já vinha a caminho pode ser de antes: pergunta de novo depois dela
    return (emVoo || Promise.resolve()).then(function (e) {
      if (e === null) { return null; }       // já se esperou o limite: o servidor decide
      if (aindaHaSessao()) { return ultimoEstado; }
      return perguntar();
    });
  }

  /* Enquanto se confere, quem tenta sair da tela é avisado: o envio ainda não foi. */
  var conferindo = 0;
  function avisarSaida(e) { e.preventDefault(); e.returnValue = ""; }
  function comecarEspera() {
    if (conferindo++ === 0) { window.addEventListener("beforeunload", avisarSaida); }
    document.documentElement.classList.add("sessao-conferindo");
  }
  function acabarEspera() {
    if (--conferindo > 0) { return; }
    window.removeEventListener("beforeunload", avisarSaida);
    document.documentElement.classList.remove("sessao-conferindo");
  }

  function dentroDaCasa(url) {
    try { return new URL(url, window.location.href).origin === window.location.origin; } catch (e) { return false; }
  }
  var LIBERADO = "cgSessaoConferida";

  /* QUEM ABRE OUTRA JANELA VAI DIRETO: o formulário continua nesta aba, com tudo o que tem, e a
     recusa (se houver) abre na outra. Esperar a consulta faria o bloqueador de pop-up calar o envio
     num servidor lento: o clique só vale por uns 5 segundos (visto no Chrome). */
  function abreOutraJanela(form, botao) {
    var alvo = (botao && botao.getAttribute("formtarget")) || form.getAttribute("target") || "";
    return !!alvo && !/^_(self|top|parent)$/i.test(alvo);
  }

  function reenviar(form, botao) {
    form[LIBERADO] = true;
    var travado = botao && botao.disabled;
    try {
      if (travado) { botao.disabled = false; }
      if (botao && botao.form === form && botao.type === "submit") { form.requestSubmit(botao); }
      else { form.requestSubmit(); }
    } finally {
      if (travado) { botao.disabled = true; }
      form[LIBERADO] = false;
    }
  }

  window.addEventListener("submit", function (ev) {
    var form = ev.target;
    var botao = ev.submitter || null;
    // pelo atributo: um campo chamado «method» tomaria o lugar de `form.method`
    var metodo = (botao && botao.getAttribute("formmethod")) || form.getAttribute("method") || "get";
    var alvo = (botao && botao.hasAttribute("formaction") && botao.formAction) || form.getAttribute("action") || window.location.href;
    if (form[LIBERADO] || String(metodo).toLowerCase() !== "post" || !dentroDaCasa(alvo)
        || abreOutraJanela(form, botao)) { return; }
    if (new URL(alvo, window.location.href).pathname === "/logout") { contar("saiu"); return; }
    if (aindaHaSessao()) { return; }          // o uso normal: vai na hora
    ev.preventDefault();
    ev.stopImmediatePropagation();
    if (form.cgSessaoConferindo) { return; }
    form.cgSessaoConferindo = true;
    comecarEspera();
    conferir().then(function (e) {
      form.cgSessaoConferindo = false;
      acabarEspera();
      if (e && !minha(e)) { return; }       // coberta: a página fica como estava
      // fora do evento: dentro dele o navegador ignora calado o `requestSubmit`, e a promessa já
      // resolvida roda ainda dentro (o «Salvar» logo depois de uma consulta se perdia)
      window.setTimeout(function () { reenviar(form, botao); }, 0);   // sem rede: o servidor decide
    });
  }, true);

  var submitCru = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () {
    var form = this;
    if (String(form.getAttribute("method") || "get").toLowerCase() !== "post" || !dentroDaCasa(form.getAttribute("action") || window.location.href)
        || abreOutraJanela(form, null) || aindaHaSessao()) {
      submitCru.call(form);
      return;
    }
    if (form.cgSessaoConferindo) { return; }
    form.cgSessaoConferindo = true;
    comecarEspera();
    conferir().then(function (e) {
      form.cgSessaoConferindo = false;
      acabarEspera();
      if (!e || minha(e)) { submitCru.call(form); }
    });
  };

  function comToken(init, token) {
    if (!token) { return init; }
    var novo = Object.assign({}, init);
    if (novo.body instanceof FormData || novo.body instanceof URLSearchParams) {
      if (novo.body.has("csrf_token")) { novo.body.set("csrf_token", token); }
    } else if (typeof novo.body === "string" && /(^|&)csrf_token=/.test(novo.body)) {
      novo.body = novo.body.replace(/(^|&)csrf_token=[^&]*/, "$1csrf_token=" + encodeURIComponent(token));
    }
    if (novo.headers) {
      var h = new Headers(novo.headers);
      if (h.has("X-CSRF-Token")) { h.set("X-CSRF-Token", token); }
      novo.headers = h;
    }
    return novo;
  }
  function respostaVencida(e) {
    return new Response(JSON.stringify({
      ok: false, sessao: "vencida",
      erro: ((e && e.motivo) || "Sua sessão foi encerrada.") + " Nada foi gravado: entre de novo e repita."
    }), { status: 401, headers: { "Content-Type": "application/json", "X-CG-Sessao": "vencida" } });
  }

  window.fetch = function (entrada, init) {
    var url = typeof entrada === "string" ? entrada : (entrada && (entrada.url || String(entrada)));
    var metodo = String((init && init.method) || (entrada instanceof Request && entrada.method) || "GET").toUpperCase();
    if (!dentroDaCasa(url)) { return buscarCru(entrada, init); }
    if (metodo === "GET" || metodo === "HEAD" || (init && init.keepalive) || entrada instanceof Request) {
      return buscarCru(entrada, init).then(olhar);
    }
    if (aindaHaSessao()) {                    // o uso normal: vai na hora, e igual ao que veio
      var agora = (deCima || api).token();
      return buscarCru(entrada, agora ? comToken(init || {}, agora) : init).then(olhar);
    }
    return conferir().then(function (e) {
      if (e && !minha(e)) { return respostaVencida(e); }
      return buscarCru(entrada, comToken(init || {}, e && e.csrf)).then(olhar);
    });
  };
  function olhar(r) {
    if (r && r.headers && r.headers.get("X-CG-Sessao")) { (deCima || api).perguntar(); }
    return r;
  }

  /* ------------------------------------------------------------ a vez de perguntar */
  var api = {
    usuario: EU, atividade: atividade, conferir: conferir, perguntar: perguntar, aindaHaSessao: aindaHaSessao,
    token: function () { return tokenMudou && ultimoEstado ? ultimoEstado.csrf : ""; }   // só o que mudou
  };
  window.CGSessao = api;
  if (deCima) { return; }

  document.addEventListener("load", function (e) {
    if (!e.target || e.target.tagName !== "IFRAME") { return; }
    try {
      var d = e.target.contentDocument;
      if (d && !d.cgSessaoOuvida) { d.cgSessaoOuvida = true; ouvir(d); }
    } catch (x) { /* quadro de fora */ }
  }, true);
  function duvidarEPerguntar() {
    duvidar();
    (emVoo || Promise.resolve()).then(function () { perguntar(); });
  }
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) { duvidar(); } else { duvidarEPerguntar(); }
  });
  document.addEventListener("resume", duvidarEPerguntar);
  window.addEventListener("focus", function () { if (coberta || Date.now() - ultimaPergunta > 15000) { perguntar(); } });
  window.addEventListener("pageshow", function (e) { if (e.persisted) { duvidarEPerguntar(); } });

  /* ALGUÉM ENTROU OU SAIU em outra aba deste navegador: o token e a pessoa podem ter mudado. */
  try {
    canal = new BroadcastChannel("cg-sessao");
    canal.onmessage = function (m) {
      duvidarEPerguntar();
      if (m.data === "saiu") { window.setTimeout(duvidarEPerguntar, 3000); }
    };
  } catch (e) { /* confere ao voltar à aba */ }
  try {
    if (/^\/login(\/|$)/.test(new URL(document.referrer).pathname)
        && new URL(document.referrer).origin === window.location.origin) { contar("entrei"); }
  } catch (e) { /* sem origem */ }
  if (incerta) { perguntar(); }
  agendar();
})();
