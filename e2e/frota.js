// Aba Frota no app web REAL (build com USE_FIREBASE_EMULATOR), no Chrome:
// o motorista bate a entrada, escolhe o veiculo, faz o checklist com a foto
// do painel e ve a aba Veiculo; a gestao ve a aba Frota e a ficha do veiculo.
// Uso: node frota.js   (emulador, backend :8766 e app :5005 no ar)
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');

const APP = process.env.APP_URL || 'http://127.0.0.1:5005/';
const API = process.env.API_URL || 'http://127.0.0.1:8766';
const AUTH = 'http://127.0.0.1:9099/identitytoolkit.googleapis.com/v1';
const FS = 'http://127.0.0.1:8085/v1/projects/demo-ponto/databases/(default)/documents';
const SHOTS = path.join(__dirname, 'resultados');
fs.mkdirSync(SHOTS, { recursive: true });
const results = [];

function check(name, ok, extra = '') {
  results.push([name, !!ok]);
  console.log(`[${ok ? 'OK ' : 'FALHOU'}] ${name} ${extra}`);
}

async function j(method, url, body, headers = {}) {
  const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json', ...headers },
    body: body ? JSON.stringify(body) : undefined });
  let data = null;
  try { data = await r.json(); } catch (_) {}
  return { status: r.status, data };
}

async function seed() {
  await fetch('http://127.0.0.1:8085/emulator/v1/projects/demo-ponto/databases/(default)/documents', { method: 'DELETE' });
  await fetch('http://127.0.0.1:9099/emulator/v1/projects/demo-ponto/accounts', { method: 'DELETE' });
  const up = await j('POST', `${AUTH}/accounts:signUp?key=k`, { email: 'admin@vmac.test', password: 'admin-forte-1', returnSecureToken: true });
  await j('PATCH', `${FS}/users/${up.data.localId}`, { fields: { name: { stringValue: 'Marta Gestora' }, role: { stringValue: 'admin' },
    email: { stringValue: 'admin@vmac.test' }, cpf: { stringValue: '' } } }, { Authorization: 'Bearer owner' });
  const tok = (await j('POST', `${AUTH}/accounts:signInWithPassword?key=k`, { email: 'admin@vmac.test', password: 'admin-forte-1', returnSecureToken: true })).data.idToken;
  const created = await j('POST', `${API}/admin/users`, { name: 'Joao Campo', cpf: '529.982.247-25', role: 'employee' }, { Authorization: `Bearer ${tok}` });
  return { empId: created.data.id, password: created.data.default_password, adminToken: tok };
}

async function docs(colecao) {
  const r = await j('GET', `${FS}/${colecao}`, null, { Authorization: 'Bearer owner' });
  return (r.data.documents || []).map((d) => d.fields);
}

// JPEG de verdade (o app reduz a foto num canvas antes de enviar).
async function fotoDeTeste(page) {
  const base64 = await page.evaluate(() => {
    const tela = document.createElement('canvas');
    tela.width = 2400; tela.height = 1800;
    const pincel = tela.getContext('2d');
    pincel.fillStyle = '#222'; pincel.fillRect(0, 0, 2400, 1800);
    pincel.fillStyle = '#fff'; pincel.font = '200px sans-serif'; pincel.fillText('148230 km', 600, 900);
    return tela.toDataURL('image/jpeg', 0.92).split(',')[1];
  });
  const arquivo = path.join(SHOTS, 'painel-de-teste.jpg');
  fs.writeFileSync(arquivo, Buffer.from(base64, 'base64'));
  return arquivo;
}

async function abrir(browser, viewport) {
  const context = await browser.newContext({ viewport, serviceWorkers: 'block', timezoneId: 'America/Sao_Paulo', locale: 'pt-BR', geolocation: { latitude: -15.79, longitude: -47.88 }, permissions: ['geolocation', 'notifications'] });
  // Auth do Google desviado para o emulador: nenhuma chamada sai para o Google.
  await context.route(/^https:\/\/(identitytoolkit|securetoken)\.googleapis\.com\//, async (route) => {
    const u = new URL(route.request().url());
    await route.fulfill({ response: await route.fetch({ url: `http://127.0.0.1:9099/${u.host}${u.pathname}${u.search}` }) });
  });
  // Rede sem acesso ao www.gstatic.com (CI fechado): o CanvasKit sai do
  // proprio build e o SDK do Firebase de FIREBASEJS_DIR (npm i firebase).
  if (process.env.FIREBASEJS_DIR) {
    await context.route(/^https:\/\/www\.gstatic\.com\/(firebasejs|flutter-canvaskit)\//, async (route) => {
      const u = new URL(route.request().url());
      const nome = u.pathname.split('/').slice(3).join('/');
      const arquivo = u.pathname.startsWith('/firebasejs/')
        ? path.join(process.env.FIREBASEJS_DIR, nome)
        : path.join(__dirname, 'app', 'canvaskit', nome);
      if (!fs.existsSync(arquivo)) return route.fulfill({ status: 404, body: '' });
      await route.fulfill({ path: arquivo, headers: { 'Access-Control-Allow-Origin': '*' } });
    });
  }
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.goto(APP);
  await page.addStyleTag({ content: '.firebase-emulator-warning, #vmac-install { display: none !important; }' });
  await page.locator('flt-semantics-placeholder').waitFor({ state: 'attached', timeout: 60000 });
  await page.evaluate(() => document.querySelector('flt-semantics-placeholder').click());
  await page.evaluate(() => document.getElementById('vmac-install')?.remove());
  await page.getByRole('button', { name: 'Entrar', exact: true }).waitFor({ timeout: 60000 });
  const fill = async (label, value) => {
    const input = page.getByRole('textbox', { name: label });
    await input.click();
    await input.fill(value);
  };
  const shot = (name) => page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
  return { context, page, errors, fill, shot };
}

(async () => {
  const { empId, password } = await seed();
  const browser = await chromium.launch(process.env.CHROME_PATH
    ? { executablePath: process.env.CHROME_PATH, headless: true, args: ['--no-sandbox'] }
    : { channel: 'chrome', headless: true });
  let atual = null;
  try {
    // --- MOTORISTA, no celular ---
    const m = await abrir(browser, { width: 400, height: 860 });
    atual = m;
    const page = m.page;
    await m.fill('CPF', '52998224725');
    await m.fill('Senha', password);
    await page.getByRole('button', { name: 'Entrar', exact: true }).click();
    const save = page.getByRole('button', { name: /Salvar senha/ });
    await save.waitFor({ timeout: 30000 });
    const boxes = page.getByRole('textbox');
    for (let i = 0, n = await boxes.count(); i < n; i++) { await boxes.nth(i).click(); await boxes.nth(i).fill('nova-senha-9'); }
    await save.click();
    await page.getByRole('button', { name: /REGISTRAR ENTRADA/ }).waitFor({ timeout: 30000 });
    check('motorista tem a aba Veículo', await page.getByRole('tab', { name: /Veículo/ }).or(page.getByRole('button', { name: /Veículo/ })).count() > 0);

    await page.getByRole('button', { name: /REGISTRAR ENTRADA/ }).click();
    await page.getByRole('button', { name: /Confirmar Entrada/ }).click({ timeout: 15000 });
    await page.getByText('Qual veículo você vai usar hoje?').waitFor({ timeout: 30000 });
    check('depois da entrada, o app pergunta o veículo', true);
    const batida = (await docs('time_records')).some((d) => d.user_id?.stringValue === empId && d.record_type?.stringValue === 'check_in');
    check('o ponto já estava gravado antes da pergunta', batida);
    await m.shot('frota-01-escolher-veiculo');

    await page.getByText(/S10 · PRE3B59/).click();
    await page.getByRole('button', { name: 'Sim, ok' }).waitFor({ timeout: 15000 });
    await page.getByRole('button', { name: 'Sim, ok' }).click();
    await page.getByRole('button', { name: 'Não, nada' }).click();
    const arquivo = await fotoDeTeste(page);
    const [escolha] = await Promise.all([
      page.waitForEvent('filechooser', { timeout: 15000 }),
      page.getByRole('button', { name: /Foto do painel \(km\): tocar para fotografar/ }).click(),
    ]);
    await escolha.setFiles(arquivo);
    await page.getByRole('button', { name: /Foto do painel \(km\): foto tirada/ }).waitFor({ timeout: 20000 });
    check('foto do painel tirada', true);
    await m.fill('Km do painel', '148230');
    await m.shot('frota-02-checklist');
    await page.getByRole('button', { name: /Tudo certo, enviar/ }).click();

    let uso = null;
    for (let i = 0; i < 80 && !uso; i++) {
      await page.waitForTimeout(250);
      uso = (await docs('frota_usos')).find((d) => d.user_id?.stringValue === empId);
    }
    check('checklist gravado com o veículo e o km', uso && uso.placa?.stringValue === 'PRE3B59'
      && Number(uso.km_inicio?.integerValue) === 148230, uso ? '' : '(nada em frota_usos)');
    const fotos = await docs('frota_fotos');
    const painel = fotos.find((d) => d.tipo?.stringValue === 'painel');
    check('foto guardada, reduzida no aparelho antes de subir',
      painel && Number(painel.largura?.integerValue) <= 1600, painel ? `(${painel.largura?.integerValue} px, ${painel.bytes?.integerValue} bytes)` : '');

    const finalizar = page.getByRole('button', { name: /FINALIZAR EXPEDIENTE/ });
    await finalizar.waitFor({ timeout: 20000 });
    check('checklist enviado volta para o ponto', true);

    // Fim do dia: so a foto do km.
    await finalizar.click();
    await page.getByRole('button', { name: /^Confirmar/ }).first().click({ timeout: 15000 });
    await page.getByText(/Antes de ir embora, fotografe o painel/).waitFor({ timeout: 30000 });
    check('na saída do dia, o app pede só a foto do km', true);
    const [painelSaida] = await Promise.all([
      page.waitForEvent('filechooser', { timeout: 15000 }),
      page.getByRole('button', { name: /Foto do painel \(km\): tocar para fotografar/ }).click(),
    ]);
    await painelSaida.setFiles(arquivo);
    await page.getByRole('button', { name: /Foto do painel \(km\): foto tirada/ }).waitFor({ timeout: 20000 });
    await m.fill('Km do painel', '148410');
    await m.shot('frota-02b-km-saida');
    await page.getByRole('button', { name: /Enviar km/ }).click();
    let fim = null;
    for (let i = 0; i < 80 && !fim; i++) {
      await page.waitForTimeout(250);
      fim = (await docs('frota_usos')).find((d) => Number(d.km_fim?.integerValue) === 148410);
    }
    check('km do fim do dia gravado', !!fim);
    await page.getByRole('tab', { name: /Veículo/ }).or(page.getByRole('button', { name: /Veículo/ })).first().click();
    await page.getByText(/PRE3B59|PRE-3B59|PRE 3B59/).first().waitFor({ timeout: 20000 });
    check('aba Veículo mostra o veículo do dia', true);
    await m.shot('frota-03-aba-veiculo');
    check('sem erro de JavaScript (motorista)', m.errors.length === 0, m.errors.slice(0, 2).join(' | '));
    await m.context.close();

    // --- GESTAO, no computador ---
    const g = await abrir(browser, { width: 1280, height: 900 });
    atual = g;
    const tela = g.page;
    await tela.getByRole('button', { name: 'Entrar com e-mail' }).click();
    await g.fill('E-mail', 'admin@vmac.test');
    await g.fill('Senha', 'admin-forte-1');
    await tela.getByRole('button', { name: 'Entrar', exact: true }).click();
    await tela.getByRole('tab', { name: /Frota/ }).or(tela.getByRole('button', { name: /Frota/ })).first().click({ timeout: 30000 });
    // Cartoes do Flutter viram um no so, com o texto no aria-label.
    const texto = (padrao) => tela.getByText(padrao).or(tela.getByLabel(padrao)).first();
    await texto(/de 10 veículos em dia/).waitFor({ timeout: 30000 });
    check('gestão vê a aba Frota com os 10 veículos', true);
    await g.shot('frota-04-visao-geral');
    // A lista monta os cartoes conforme rola.
    await tela.mouse.move(700, 600);
    for (let i = 0; i < 12 && !(await texto(/Joao/).count()); i++) { await tela.mouse.wheel(0, 400); await tela.waitForTimeout(300); }
    check('a visão geral mostra quem está com a S10', await texto(/Joao/).count() > 0);
    await texto(/Joao/).click();
    await texto(/Troca de óleo/).waitFor({ timeout: 20000 });
    check('ficha do veículo abre', true);
    await g.shot('frota-05-ficha');
    check('sem erro de JavaScript (gestão)', g.errors.length === 0, g.errors.slice(0, 2).join(' | '));
    await g.context.close();
  } catch (e) {
    check('roteiro completo', false, String(e).slice(0, 300));
    if (atual) await atual.shot('frota-erro').catch(() => {});
  }
  await browser.close();
  const falhas = results.filter(([, ok]) => !ok).map(([n]) => n);
  console.log(`\n${results.length - falhas.length}/${results.length} OK`);
  if (falhas.length) { console.log('FALHARAM:\n  - ' + falhas.join('\n  - ')); process.exit(1); }
})();
