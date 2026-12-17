#!/usr/bin/env bash
# Instalador do AMBIENTE DE TESTES no VPS (16/12/2026). Roda uma vez, pelo
# terminal do navegador da Hostinger, depois de clonar o repositorio em
# /opt/ponto-teste:
#
#   git clone -b <branch> https://github.com/vmacprocessamento-alt/Sistema-Ponto.git /opt/ponto-teste
#   bash /opt/ponto-teste/deploy/instalar-teste.sh
#
# Pergunta os dados do Firebase de testes, gera as chaves internas, sobe os
# containers de testes (portas 8100 e 8180, so no 127.0.0.1), publica as
# regras do Firestore e cria o primeiro administrador. Pode ser rodado de
# novo: o que ja foi preenchido e mantido.
#
# NAO toca na producao: recusa a pasta /opt/ponto e o projeto ponto-vmac.
# Explicacao completa em docs/AMBIENTE_TESTE.md.
set -euo pipefail

PRODUCAO_DIR=/opt/ponto
PRODUCAO_FB=ponto-vmac
SITE="${SITE:-https://ponto-teste.vmacengenharia.com}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
passo() { printf '\n==== %s ====\n' "$*"; }
parar() { printf '\nPAROU: %s\n' "$*" >&2; exit 1; }

[ "$DIR" != "$PRODUCAO_DIR" ] || parar "esta e a pasta de producao. O teste fica em outra pasta (ex.: /opt/ponto-teste)."
command -v docker >/dev/null || parar "o Docker nao foi encontrado nesta maquina."
docker compose version >/dev/null 2>&1 || parar "o 'docker compose' nao foi encontrado."
[ -w "$DIR" ] || parar "sem permissao de escrita em $DIR (entre como root ou use sudo)."
cd "$DIR"
BRANCH="${1:-$(git rev-parse --abbrev-ref HEAD)}"
[ "$BRANCH" != "HEAD" ] || parar "a pasta nao esta em uma branch. Informe: bash deploy/instalar-teste.sh <branch>"

echo "Ambiente de testes em $DIR (branch $BRANCH), site $SITE."
echo "A producao ($PRODUCAO_DIR) nao e alterada."

# Le um valor simples do teclado e so aceita os caracteres esperados.
perguntar() { # variavel, texto, padrao
  local resposta
  while true; do
    read -r -p "$2${3:+ [$3]}: " resposta
    resposta="$(printf '%s' "${resposta:-${3:-}}" | tr -d ' \r"'"'"',')"
    if [[ "$resposta" =~ ^[A-Za-z0-9:._-]+$ ]]; then printf -v "$1" '%s' "$resposta"; return; fi
    echo "  Valor vazio ou com caractere estranho. Cole so o que esta entre as aspas."
  done
}
ler() { { grep -E "^$1=" "$2" || true; } | tail -1 | cut -d= -f2- | tr -d '\r'; }

# ---------------------------------------------------------------- 1. app Web
passo "1 de 5: configuracao do app Web do Firebase de testes"
if [ -f frontend.env ] && [ -n "$(ler FIREBASE_API_KEY frontend.env)" ]; then
  echo "frontend.env ja existe: mantido. (Para refazer, apague o arquivo e rode de novo.)"
else
  echo "No Console do Firebase: engrenagem > Configuracoes do projeto > Seus apps > app Web."
  echo "Cole cada valor do bloco firebaseConfig (sem as aspas)."
  perguntar FB_PROJECT "projectId" "ponto-vmac-teste"
  perguntar FB_KEY "apiKey" ""
  perguntar FB_APP "appId" ""
  perguntar FB_SENDER "messagingSenderId" ""
  # Arquivos de configuracao so para o dono (o umask vale so neste parentese:
  # o build do site precisa continuar legivel pelo nginx).
  (umask 077; cat > frontend.env) <<EOF
# Gerado por deploy/instalar-teste.sh
FIREBASE_PROJECT_ID=$FB_PROJECT
FIREBASE_API_KEY=$FB_KEY
FIREBASE_APP_ID=$FB_APP
FIREBASE_MESSAGING_SENDER_ID=$FB_SENDER
EOF
fi
FB_PROJECT="$(ler FIREBASE_PROJECT_ID frontend.env)"
FB_KEY="$(ler FIREBASE_API_KEY frontend.env)"
[ "$FB_PROJECT" != "$PRODUCAO_FB" ] || parar "frontend.env aponta para o Firebase de PRODUCAO. Apague o arquivo e use o projeto de testes."

# ------------------------------------------------------ 2. conta de servico
passo "2 de 5: chave da conta de servico do Firebase de testes"
CHAVE=backend/service-account.json
# Se o Docker ja tentou montar o arquivo que nao existia, ele virou pasta.
if [ -d "$CHAVE" ]; then rmdir "$CHAVE" || parar "$CHAVE e uma pasta com conteudo; remova e rode de novo."; fi
conferir_chave() {
  python3 - "$CHAVE" "$FB_PROJECT" <<'PY'
import json, sys
try:
    dados = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception as erro:
    sys.exit(f"  O texto colado nao e um JSON valido ({erro}).")
if dados.get("type") != "service_account" or not dados.get("private_key"):
    sys.exit("  Este JSON nao e uma chave de conta de servico.")
if dados.get("project_id") != sys.argv[2]:
    sys.exit(f"  A chave e do projeto '{dados.get('project_id')}', e nao de '{sys.argv[2]}'.")
PY
}
if [ -s "$CHAVE" ] && conferir_chave; then
  echo "$CHAVE ja existe e e do projeto $FB_PROJECT: mantida."
else
  echo "No Console do Firebase: Configuracoes do projeto > Contas de servico >"
  echo "'Gerar nova chave privada'. Abra o arquivo baixado no Bloco de Notas,"
  echo "copie TUDO e cole aqui. A colagem termina sozinha na ultima linha (a que"
  echo "tem so o } ). Se nao terminar, aperte Enter."
  echo "Esta chave e um segredo: cole somente aqui, nunca em conversa ou e-mail."
  while true; do
    (umask 077; : > "$CHAVE")
    while IFS= read -r linha; do
      linha="${linha%$'\r'}"
      printf '%s\n' "$linha" >> "$CHAVE"
      [ "$linha" != "}" ] || break
    done
    if conferir_chave; then echo "Chave conferida."; break; fi
    [ -s "$CHAVE" ] || { rm -f "$CHAVE"; parar "nada foi colado. Rode o script de novo quando tiver a chave."; }
    echo "  Cole de novo o arquivo inteiro, da primeira chave { ate a ultima }."
  done
fi
chmod 600 "$CHAVE"

# ------------------------------------------------- 3. arquivos de ambiente
passo "3 de 5: configuracao do servidor de testes"
if [ -f backend/.env ]; then
  echo "backend/.env ja existe: mantido."
else
  command -v openssl >/dev/null || parar "o openssl nao foi encontrado (apt install openssl)."
  segredo() { openssl rand -hex 32; }
  (umask 077; : > backend/.env)
  sed -e "s|^FIREBASE_PROJECT_ID=.*|FIREBASE_PROJECT_ID=$FB_PROJECT|" \
      -e "s|^FIREBASE_STORAGE_BUCKET=.*|FIREBASE_STORAGE_BUCKET=$FB_PROJECT.firebasestorage.app|" \
      -e "s|^FIREBASE_WEB_API_KEY=.*|FIREBASE_WEB_API_KEY=$FB_KEY|" \
      -e "s|^SECRET_KEY=.*|SECRET_KEY=$(segredo)|" \
      -e "s|^INTERNAL_API_SECRET=.*|INTERNAL_API_SECRET=$(segredo)|" \
      -e "s|^FROTA_API_SECRET=.*|FROTA_API_SECRET=$(segredo)|" \
      -e "s|^ALLOWED_ORIGINS=.*|ALLOWED_ORIGINS=$SITE|" \
      deploy/teste.backend.env.example > backend/.env
  echo "backend/.env criado, com chaves novas so deste ambiente e sem senha de e-mail."
fi
[ "$(ler FIREBASE_PROJECT_ID backend/.env)" != "$PRODUCAO_FB" ] || parar "backend/.env aponta para o Firebase de PRODUCAO."
[ -z "$(ler MAIL_PASSWORD backend/.env)" ] || parar "backend/.env de testes tem MAIL_PASSWORD preenchida: o teste mandaria e-mail de verdade. Deixe vazia."
printf 'COMPOSE_PROJECT_NAME=ponto-teste\nCOMPOSE_FILE=docker-compose.yml:deploy/docker-compose.teste.yml\n' > .env
mkdir -p backend/data

# --------------------------------------------------------------- 4. subir
passo "4 de 5: gerando o site e subindo os containers de testes (10 a 20 minutos)"
bash "$DIR/deploy/atualizar.sh" "$DIR" "$BRANCH"

# ------------------------------------------- 5. regras e primeiro acesso
passo "5 de 5: regras do Firestore e primeiro administrador"
docker compose cp deploy/teste_firebase.py backend:/tmp/teste_firebase.py >/dev/null
docker compose cp firestore.rules backend:/tmp/firestore.rules >/dev/null
docker compose cp firestore.indexes.json backend:/tmp/firestore.indexes.json >/dev/null
REGRAS_OK=sim
docker compose exec -T backend python /tmp/teste_firebase.py regras /tmp/firestore.rules /tmp/firestore.indexes.json </dev/null || REGRAS_OK=nao

ADMIN_OK=nao
read -r -p "Criar agora o administrador de testes? [S/n]: " criar
if [[ ! "${criar:-s}" =~ ^[nN] ]]; then
  read -r -p "E-mail do administrador de testes: " ADMIN_EMAIL
  while true; do
    read -r -s -p "Senha (6 caracteres ou mais, nao aparece na tela): " ADMIN_SENHA; echo
    read -r -s -p "Repita a senha: " ADMIN_SENHA2; echo
    if [ "$ADMIN_SENHA" = "$ADMIN_SENHA2" ] && [ "${#ADMIN_SENHA}" -ge 6 ]; then break; fi
    echo "  As senhas nao conferem ou sao curtas demais."
  done
  read -r -p "Nome que aparece no app [Administrador de testes]: " ADMIN_NOME
  if printf '%s\n%s\n%s\n' "$ADMIN_EMAIL" "$ADMIN_SENHA" "$ADMIN_NOME" \
      | docker compose exec -T backend python /tmp/teste_firebase.py admin; then
    ADMIN_OK=sim
  fi
  unset ADMIN_SENHA ADMIN_SENHA2
fi
docker compose exec -T backend rm -f /tmp/teste_firebase.py /tmp/firestore.rules /tmp/firestore.indexes.json </dev/null || true

passo "Resultado"
docker compose ps
echo
echo "Site de testes: $SITE"
if [ "$REGRAS_OK" = sim ]; then
  echo "Regras do Firestore: publicadas."
else
  echo "Regras do Firestore: NAO publicadas. No Console do Firebase, abra Firestore >"
  echo "  Regras, cole o conteudo de $DIR/firestore.rules e clique em Publicar."
fi
if [ "$ADMIN_OK" = sim ]; then
  echo "Entre pelo botao 'Entrar com e-mail' usando o e-mail e a senha que voce acabou de criar."
else
  echo "Administrador: nao criado agora. Rode este script de novo para criar."
fi
echo "Para atualizar depois: bash $DIR/deploy/atualizar.sh $DIR $BRANCH"
