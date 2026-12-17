# Testes de ponta a ponta (app web)

Rodam o **app web de verdade** no Chrome e o **backend de verdade**, contra o
**emulador do Firebase** (projeto `demo-ponto`): nada toca o Firebase real nem
o Google (os scripts desviam o Auth do Google para o emulador).

## O que cobrem
| Script | Cenários |
|---|---|
| `api_e2e.py` | API e regras do Firestore: cadastro, login por CPF, senha padrão 123456, troca no primeiro acesso, conta desativada, estagiário, batidas, ponto retroativo bloqueado, limite de tentativas, tempos de resposta |
| `batidas.js` | Funcionário no navegador: login, troca de senha, entrada/pausa/retorno, **servidor fora do ar** → fila → envio sozinho, abas |
| `cadastro_admin.js` | Admin cadastra pela tela; a mensagem traz a senha do primeiro acesso (123456) e a pessoa entra com ela |
| `web_suite.js` | Celular pequeno e computador, sessão ao recarregar, sair e entrar, exportar Excel, estagiário fora do horário → **gestor libera pela tela**, modo diária, **offline** (abre sem internet, bate e sincroniza), lançamento em lote |
| `frota_e2e.py` | Aba Frota pela API: entrada com checklist e foto, km do fim do dia, fotos quinzenais, reenvio sem duplicar, gestão (óleo, abastecimento, CRLV, multa com condutor pelo ponto, agenda de oficina, custo por km, relatório em PDF), integração (notas e SNE) e regras do Firestore |
| `frota.js` | Aba Frota no navegador: motorista bate a entrada, escolhe o veículo, faz o checklist com foto, manda o km na saída e vê a aba Veículo; gestão abre a aba Frota e a ficha do veículo |

## Como rodar
Precisa de Node, Python 3.12, Flutter, Java (para o emulador), Chrome e
`npm i -g firebase-tools`.

```bash
# 1. emulador, na raiz do repositório (usa o firebase.json e as regras de lá)
firebase emulators:start --only auth,firestore --project demo-ponto

# 2. backend falando com o emulador (outro terminal)
cd backend
FIRESTORE_EMULATOR_HOST=127.0.0.1:8085 FIREBASE_AUTH_EMULATOR_HOST=127.0.0.1:9099 \
FIREBASE_PROJECT_ID=demo-ponto GOOGLE_CLOUD_PROJECT=demo-ponto FIREBASE_WEB_API_KEY=demo-key \
DATABASE_PATH=./data/ponto-emu.db SECRET_KEY=teste-local ALLOWED_ORIGINS=http://127.0.0.1:5005 \
python -m uvicorn main:app --port 8766

# 3. app web no modo emulador, servido na 5005 (outro terminal)
cd frontend
flutter build web --release --dart-define=USE_FIREBASE_EMULATOR=true \
  --dart-define=API_BASE_URL=http://127.0.0.1:8766 -o ../e2e/app
cd ../e2e/app && python -m http.server 5005 --bind 127.0.0.1

# 4. testes
cd e2e && npm install
python api_e2e.py
npm run batidas && npm run cadastro && npm run suite
python frota_e2e.py && npm run frota
```

Para a Frota, suba o backend também com `FROTA_API_SECRET=chave-de-teste`,
`FROTA_DATA_DIR=/tmp/frota-e2e` (as fotos do teste ficam fora do repositório)
e `MAIL_PASSWORD=` vazio, para o relatório de teste não sair por e-mail.

`frota.js` em máquina sem Chrome instalado ou sem acesso ao `www.gstatic.com`:
`CHROME_PATH=/caminho/do/chromium` usa outro navegador, e
`FIREBASEJS_DIR=/pasta/node_modules/firebase` (de `npm i firebase@11.9.1`)
serve o SDK do Firebase e o CanvasKit de arquivos locais.

Um cenário da suíte sozinho: `node web_suite.js offline`. Fotos de cada etapa
(e de qualquer falha) ficam em `e2e/resultados/`.

O limite de tentativas de login é por CPF e fica 15 min na memória do
backend: depois do `api_e2e.py` (que erra senhas de propósito), reinicie o
backend antes do `cadastro_admin.js`, que usa o mesmo CPF.
