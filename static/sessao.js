/* A SESSÃO NA TELA (T028, 29/11/2026): vencer não leva o que se digitou.
 *
 * 1. O QUE CONTA COMO GENTE: tecla, clique, rolagem, texto inserido ou colado, nesta página e
 *    nos quadros da casa (a gaveta da Comunicação). Movimento do mouse não conta, nem evento
 *    que um script dispara. A atividade segue na hora (e depois, no máximo, a cada 30 s): quem
 *    volta no último minuto não cai. Vale para todo papel.
 * 2. QUANDO VENCE: a tela é coberta (o que está nela não se lê) e oferece entrar de novo em
 *    outra aba, pela entrada de sempre, com a senha e as duas etapas. Se volta a MESMA pessoa,
 *    o token dos formulários abertos é trocado e a tela se descobre. Outra pessoa não a vê.
 * 3. ANTES DE ENVIAR (formulário, anexo ou `fetch` que grava), confere a sessão; vencida, não
 *    envia: cobre, e a página fica como estava. O servidor continua recusando token velho.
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
  var VALE_POR = 1000;
  var buscarCru = window.fetch.bind(window);

  /* NO QUADRO (a gaveta): quem vigia e cobre é a janela de cima. */
  var deCima = null;
  try { if (window.parent !== window) { deCima = window.parent.CGSessao || null; } } catch (e) { deCima = null; }
  if (deCima && deCima.usuario !== EU) { deCima = null; }

  /* ------------------------------------------------------------ perguntar */
  var houveGente = false;
  var ultimaPergunta = 0;      // quando a última resposta boa chegou
  var ultimoEstado = null;
  var emVoo = null;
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
  function recente() {
    return !coberta && minha(ultimoEstado) && ultimoEstado.restam > 5 && Date.now() - ultimaPergunta < VALE_POR;
  }
  function conferir() {
    if (deCima) { return deCima.conferir(); }
    if (recente()) { return Promise.resolve(ultimoEstado); }
    // a resposta que já vinha a caminho pode ser de antes: pergunta de novo depois dela
    return (emVoo || Promise.resolve()).then(function (e) {
      if (e === null) { return null; }       // já se esperou o limite: o servidor decide
      if (recente()) { return ultimoEstado; }
      return perguntar();
    });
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
    ev.preventDefault();
    ev.stopImmediatePropagation();
    if (form.cgSessaoConferindo) { return; }
    form.cgSessaoConferindo = true;
    document.documentElement.classList.add("sessao-conferindo");
    conferir().then(function (e) {
      form.cgSessaoConferindo = false;
      document.documentElement.classList.remove("sessao-conferindo");
      if (e && !minha(e)) { return; }       // coberta: a página fica como estava
      reenviar(form, botao);                // sem resposta (rede): o servidor decide
    });
  }, true);

  var submitCru = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () {
    var form = this;
    if (String(form.getAttribute("method") || "get").toLowerCase() !== "post" || !dentroDaCasa(form.getAttribute("action") || window.location.href)
        || abreOutraJanela(form, null)) {
      submitCru.call(form);
      return;
    }
    if (form.cgSessaoConferindo) { return; }
    form.cgSessaoConferindo = true;
    conferir().then(function (e) {
      form.cgSessaoConferindo = false;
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
  var api = { usuario: EU, atividade: atividade, conferir: conferir, perguntar: perguntar };
  window.CGSessao = api;
  if (deCima) { return; }

  document.addEventListener("load", function (e) {
    if (!e.target || e.target.tagName !== "IFRAME") { return; }
    try {
      var d = e.target.contentDocument;
      if (d && !d.cgSessaoOuvida) { d.cgSessaoOuvida = true; ouvir(d); }
    } catch (x) { /* quadro de fora */ }
  }, true);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { perguntar(); } });
  window.addEventListener("focus", function () { if (coberta || Date.now() - ultimaPergunta > 15000) { perguntar(); } });
  window.addEventListener("pageshow", function (e) { if (e.persisted) { perguntar(); } });
  try {
    new BroadcastChannel("cg-sessao").onmessage = function () { perguntar(); };
  } catch (e) { /* confere ao voltar à aba */ }
  agendar();
})();
