import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { executar, origemSistema, motivoParaNaoCadastrar, diaDaCasa } from '../tools/portal_selo_worker.mjs';
import { navegadorFicticio } from './apoio_portal_selo_worker.mjs';

async function caso(t) {
  const pasta = await fs.mkdtemp(path.join(os.tmpdir(), 'portal-ficticio-'));
  t.after(() => fs.rm(pasta, { recursive: true, force: true }));
  return { sistema: 'http://127.0.0.1:8765', httpRedePrivada: true, pastaDados: pasta, producaoLiberada: true };
}
const linha = () => ({ fundo: 'FERJ' });
const resposta = data => ({ ok: () => true, headers: () => ({ 'content-type': 'application/json' }), json: async () => data });
function apiFicticia({ divergir = false, expirar = false, extra = {} } = {}) {
  return async (_url, { multipart }) => {
    if (expirar) return { ok: () => false, status: () => 302 };
    return resposta(multipart.conferir === '1' ? { fundo: 'FERJ', inicio: '2026-10-01', fim: '2026-10-31',
      vencimento: '2026-11-10', valor_centavos: divergir ? 1 : 12345,
      pix_conferido: true, valor_esperado_centavos: 12345, existente: null, ...extra } :
      { id: 1, novo: true, situacao: 'AUTORIZADA', envio_solicitado: true });
  };
}

test('origem privada é exata e não aceita domínio parecido ou credencial na URL', () => {
  for (const sistema of ['http://localhost.exemplo.test', 'http://127.0.0.1.exemplo.test',
    'http://100.128.0.1', 'http://100.64.0.1.exemplo.test', 'https://usuario:senha@example.test',
    'https://example.test/rota', 'ftp://127.0.0.1'])
    assert.throws(() => origemSistema({ sistema, httpRedePrivada: true }));
  assert.equal(origemSistema({ sistema: 'http://100.65.0.1:8765', httpRedePrivada: true }), 'http://100.65.0.1:8765');
});

test('produção desligada barra inclusive chamada direta do executor', async t => {
  const cfg = await caso(t);
  const r = await executar({ ...cfg, producaoLiberada: false }, '--executar', { abrir: () => assert.fail('não abrir') });
  assert.equal(r.concluido, false);
});

test('portal sem guias ou ainda sem botão retoma em vez de concluir o dia', async t => {
  const cfg = await caso(t);
  for (const linhas of [[], [{ fundo: 'FERJ', disponivel: false }]]) {
    const nav = navegadorFicticio({ linhas, post: () => assert.fail('não cadastrar') });
    assert.equal((await executar(cfg, '--executar', nav)).concluido, false);
    assert.equal(nav.dados.posts, 0);
  }
});

test('emite uma vez, guarda PDF, confere, cadastra e retoma sem duplicar', async t => {
  const cfg = await caso(t), linhas = [linha()];
  const nav = navegadorFicticio({ linhas, post: apiFicticia() });
  const r = await executar(cfg, '--executar', nav);
  assert.equal(r.concluido, true); assert.equal(nav.dados.emissoes, 1); assert.equal(nav.dados.posts, 2);
  const deNovo = navegadorFicticio({ linhas, post: () => assert.fail('já cadastrado') });
  assert.equal((await executar(cfg, '--executar', deNovo)).concluido, true);
  assert.equal(deNovo.dados.emissoes + deNovo.dados.posts, 0);
  assert.equal(await fs.readFile(path.join(cfg.pastaDados, 'FERJ_2026-10-01_2026-10-31.pdf'), 'utf8'), '%PDF-ficticio');
});

test('guia existente usa somente segunda via', async t => {
  const nav = navegadorFicticio({ linhas: [{ ...linha(), existente: true }], post: apiFicticia() });
  assert.equal((await executar(await caso(t), '--executar', nav)).concluido, true);
  assert.equal(nav.dados.emissoes, 0); assert.equal(nav.dados.segundasVias, 1);
});

test('intenção anterior a clique interrompido impede nova emissão incerta', async t => {
  const cfg = await caso(t), linhas = [linha()];
  const nav = navegadorFicticio({ linhas, falharClique: true, post: () => assert.fail('sem PDF') });
  await assert.rejects(executar(cfg, '--executar', nav), /CLIQUE_INTERROMPIDO/);
  const outra = navegadorFicticio({ linhas, post: () => assert.fail('sem PDF') });
  const r = await executar(cfg, '--executar', outra);
  assert.equal(r.concluido, false); assert.equal(outra.dados.emissoes, 0);
});

test('PDF diferente da linha não cadastra; sessão vencida retoma do PDF salvo', async t => {
  const cfg = await caso(t), linhas = [linha()];
  const ruim = navegadorFicticio({ linhas, post: apiFicticia({ divergir: true }) });
  await assert.rejects(executar(cfg, '--executar', ruim), /PDF difere/);
  assert.equal(ruim.dados.posts, 1);
  const vencida = navegadorFicticio({ linhas, post: apiFicticia({ expirar: true }) });
  await assert.rejects(executar(cfg, '--executar', vencida), /HTTP 302/);
  assert.equal(vencida.dados.emissoes + vencida.dados.segundasVias, 0);
  const renovada = navegadorFicticio({ linhas, post: apiFicticia() });
  assert.equal((await executar(cfg, '--executar', renovada)).concluido, true);
  assert.equal(renovada.dados.emissoes, 0);
});

test('diário cadastrado que diverge da linha exige conferência', async t => {
  const cfg = await caso(t), linhas = [linha()];
  await executar(cfg, '--executar', navegadorFicticio({ linhas, post: apiFicticia() }));
  linhas[0].valor = 'R$ 123,46';
  await assert.rejects(executar(cfg, '--executar', navegadorFicticio({ linhas, post: apiFicticia() })), /DIARIO_DIVERGE/);
});

test('origem de sessão diferente e login pendente não emitem nem enviam PDF', async t => {
  const cfg = await caso(t);
  for (const opcoes of [{ autenticado: false }, { origem: 'https://exemplo.test' }]) {
    const nav = navegadorFicticio({ ...opcoes, linhas: [linha()], post: () => assert.fail('sem sessão') });
    const r = await executar(cfg, '--executar', nav);
    assert.equal(r.estado, 'AGUARDANDO_AUTORIZACAO');
    assert.equal(nav.dados.emissoes + nav.dados.posts, 0);
  }
});

test('consulta nunca envia o login salvo; os outros modos só com a ordem na configuração', async t => {
  const cfg = await caso(t);
  for (const [modo, loginSalvo, enviado] of [['--consultar', true, 0], ['--executar', false, 0], ['--executar', true, 1]]) {
    const nav = navegadorFicticio({ linhas: [linha()], post: () => assert.fail('sem sessão') });
    let pedidos = 0;
    const r = await executar({ ...cfg, loginSalvo }, modo, { ...nav, examinarPortal: async (_p, pedir) => {
      if (pedir) pedidos++;
      return { autenticado: false, formulario_login: true, login_enviado: false };
    } });
    assert.equal(r.estado, 'AGUARDANDO_AUTORIZACAO'); assert.equal(pedidos, enviado);
    assert.equal(nav.dados.emissoes, 0);
  }
});

test('PDF que o Chrome baixa sozinho vale como a aba blob', async t => {
  const cfg = await caso(t), arquivo = path.join(cfg.pastaDados, 'baixado.tmp');
  await fs.writeFile(arquivo, '%PDF-baixado');
  const nav = navegadorFicticio({ linhas: [linha()], post: apiFicticia(), porDownload: arquivo });
  assert.equal((await executar(cfg, '--executar', nav)).concluido, true);
  assert.equal(await fs.readFile(path.join(cfg.pastaDados, 'FERJ_2026-10-01_2026-10-31.pdf'), 'utf8'), '%PDF-baixado');
});

test('comunicado sem ordem para tudo; com ordem guarda o teor antes da ciência', async t => {
  const cfg = await caso(t), comunicado = 'Comunicado fictício. Li e estou ciente do comunicado';
  for (const [modo, cienciaAutomatica] of [['--executar', false], ['--consultar', true]]) {
    const nav = navegadorFicticio({ linhas: [linha()], comunicado, post: () => assert.fail('não cadastrar') });
    const r = await executar({ ...cfg, cienciaAutomatica }, modo, nav);
    assert.equal(r.estado, 'COMUNICADO_PENDENTE'); assert.equal(nav.dados.ciencias + nav.dados.emissoes, 0);
  }
  const nav = navegadorFicticio({ linhas: [linha()], comunicado, post: apiFicticia() });
  assert.equal((await executar({ ...cfg, cienciaAutomatica: true }, '--executar', nav)).concluido, true);
  assert.equal(nav.dados.ciencias, 1);
  const [texto] = (await fs.readdir(cfg.pastaDados)).filter(n => n.startsWith('comunicado-'));
  assert.match(await fs.readFile(path.join(cfg.pastaDados, texto), 'utf8'), /Comunicado fictício/);
});

test('Pix não conferido ou sem cálculo não cadastra; fundos do BB seguem sem Pix', async t => {
  for (const extra of [{ pix_conferido: false }, { valor_esperado_centavos: null }]) {
    const nav = navegadorFicticio({ linhas: [linha()], post: apiFicticia({ extra }) });
    const r = await executar(await caso(t), '--executar', nav);
    assert.equal(r.estado, 'CONFERENCIA_NECESSARIA'); assert.equal(r.concluido, false); assert.equal(nav.dados.posts, 1);
  }
  assert.equal(motivoParaNaoCadastrar({ fundo: 'FADEP', pix_conferido: false }), '');
});

test('guia já cadastrada no sistema só é anotada', async t => {
  const nav = navegadorFicticio({ linhas: [linha()], post: apiFicticia({ extra: { existente: { id: 9, situacao: 'PAGA' } } }) });
  const r = await executar(await caso(t), '--executar', nav);
  assert.equal(r.concluido, true); assert.equal(nav.dados.posts, 1); assert.equal(r.resultados[0].id, 9);
});

test('multa ou atraso para antes de emitir', async t => {
  for (const campo of [{ multa: 'R$ 1,00' }, { atraso: '3' }]) {
    const nav = navegadorFicticio({ linhas: [{ ...linha(), ...campo }], post: () => assert.fail('não cadastrar') });
    assert.equal((await executar(await caso(t), '--executar', nav)).concluido, false);
    assert.equal(nav.dados.emissoes, 0);
  }
});

test('a agenda só encerra com FERJ e FERC da data; a semana em curso não segura', async t => {
  const cfg = await caso(t), agora = new Date('2026-11-10T12:00:00Z');
  const post = async (_u, { multipart }) => resposta(multipart.conferir === '1' ? { fundo: /FERC/.test(multipart.documento.name) ?
    'FERC' : 'FERJ', inicio: '2026-10-01', fim: '2026-10-31', vencimento: '2026-11-10', valor_centavos: 12345,
    pix_conferido: true, valor_esperado_centavos: 12345, existente: null } : { id: 1, situacao: 'AUTORIZADA' });
  const futura = { fundo: 'FERJ', periodo: '02/11 a 08/11 (Novembro/2026)', vencimento: '17/11/2026', disponivel: false };
  const so = navegadorFicticio({ linhas: [linha(), futura], post });
  assert.equal((await executar(cfg, '--agendado', { ...so, agora })).estado, 'AGUARDANDO_GUIAS');
  const soFutura = navegadorFicticio({ linhas: [futura], post });
  assert.equal((await executar(await caso(t), '--agendado', { ...soFutura, agora })).concluido, false);
  const ambas = navegadorFicticio({ linhas: [linha(), { fundo: 'FERC' }, futura], post });
  assert.equal((await executar(cfg, '--agendado', { ...ambas, agora })).estado, 'CONCLUIDO');
});

test('o dia é o da serventia', () => assert.equal(diaDaCasa(new Date('2026-12-01T01:00:00Z')), '2026-11-30'));
