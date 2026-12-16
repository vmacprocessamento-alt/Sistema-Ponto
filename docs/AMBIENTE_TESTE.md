# Ambiente de testes separado

Um segundo Ponto no mesmo VPS, com outro projeto Firebase, outra pasta e
outras portas, para testar uma branch (por exemplo a da Frota) com pessoas de
verdade **sem tocar na produção**. Nada disto está montado ainda: os arquivos
estão prontos e os passos abaixo dependem de acessos que só o dono tem.

## O que já está no repositório

| Arquivo | Para quê |
|---|---|
| `frontend/lib/firebase_options.dart` | Lê a configuração do Firebase por `--dart-define`. Sem nada informado, vale a produção (`ponto-vmac`), como sempre. |
| `frontend/web/firebase-config.js` | A mesma configuração para o service worker das notificações. O `atualizar.sh` grava a de testes no build de testes. |
| `deploy/atualizar.sh` | Aceita pasta e branch: `bash deploy/atualizar.sh /opt/ponto-teste <branch>`. Sem argumentos, faz exatamente o de antes em `/opt/ponto`. |
| `deploy/docker-compose.teste.yml` | Portas próprias, presas ao `127.0.0.1`: backend 8100 e site 8180 (produção usa 8000 e 8080). |
| `deploy/teste.backend.env.example`, `deploy/teste.frontend.env.example` | Modelos dos dois arquivos de configuração do teste. |

Travas do `atualizar.sh` fora de `/opt/ponto`: exige `<pasta>/frontend.env`,
recusa o projeto `ponto-vmac` e não começa se outro build do Flutter estiver
rodando (o VPS não aguenta dois ao mesmo tempo).

## Jeito curto: o instalador

No terminal do VPS (hPanel da Hostinger > VPS > Terminal do navegador), depois
de criar o projeto Firebase de testes (Authentication com e-mail e senha,
Firestore e um app Web):

```bash
git clone -b <branch> https://github.com/vmacprocessamento-alt/Sistema-Ponto.git /opt/ponto-teste
bash /opt/ponto-teste/deploy/instalar-teste.sh
```

O `deploy/instalar-teste.sh` pergunta os valores do app Web, recebe a chave da
conta de serviço colada no terminal, gera as chaves internas, grava os três
arquivos de configuração, chama o `atualizar.sh`, publica as regras e o índice
do Firestore e cria o primeiro administrador (`deploy/teste_firebase.py`,
dentro do container de testes). Recusa a pasta `/opt/ponto` e o projeto
`ponto-vmac`, e pode ser rodado de novo sem perder o que já foi preenchido.
Os passos abaixo são o mesmo caminho, feito à mão.

## Como montar (no VPS)

1. **Firebase:** criar o projeto `ponto-vmac-teste` (plano Spark), ligar
   Authentication (e-mail e senha) e Firestore, registrar um app web e baixar a
   chave da conta de serviço.
2. **Pasta:**
   ```bash
   sudo git clone https://github.com/vmacprocessamento-alt/Sistema-Ponto.git /opt/ponto-teste
   cd /opt/ponto-teste
   cp deploy/teste.backend.env.example backend/.env       # preencher
   cp deploy/teste.frontend.env.example frontend.env      # preencher
   # chave da conta de serviço de TESTES em backend/service-account.json
   printf 'COMPOSE_PROJECT_NAME=ponto-teste\nCOMPOSE_FILE=docker-compose.yml:deploy/docker-compose.teste.yml\n' > .env
   ```
3. **Regras do Firestore** no projeto de testes:
   `firebase deploy --only firestore:rules --project ponto-vmac-teste`.
4. **Subir:** `bash /opt/ponto-teste/deploy/atualizar.sh /opt/ponto-teste <branch>`.
5. **Endereço:** no túnel da Cloudflare, apontar um nome novo (por exemplo
   `ponto-teste.vmacengenharia.com`) para `http://localhost:8180`, e colocar o
   mesmo endereço em `ALLOWED_ORIGINS` do `backend/.env` de testes.
6. **Primeiro admin:** criar o usuário no Authentication do projeto de testes e
   o documento em `users/{uid}` com `role: admin`.

No `backend/.env` de testes, `MAIL_PASSWORD` fica vazio de propósito: com a
senha, o teste mandaria e-mails pelo Gmail real.

## Testar sem VPS

No computador, com o emulador do Firebase (projeto `demo-ponto`, nada sai para
o Google): ver `e2e/README.md`.
