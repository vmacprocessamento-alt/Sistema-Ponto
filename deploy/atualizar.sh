#!/usr/bin/env bash
# Atualizacao do dia a dia NO VPS (depois da migracao): puxa o codigo do
# GitHub, gera o build do Flutter aqui mesmo e reinicia o que mudou.
#   bash /opt/ponto/deploy/atualizar.sh
#
# Ambiente de testes (15/12/2026): o mesmo script atualiza outra pasta e
# outra branch, sem tocar na producao. Sem nada informado vale o de sempre
# (/opt/ponto, na branch em que a pasta estiver).
#   bash /opt/ponto-teste/deploy/atualizar.sh /opt/ponto-teste feat/frota
#   DIR=/opt/ponto-teste BRANCH=feat/frota bash deploy/atualizar.sh
# Fora de /opt/ponto, o build le a configuracao do Firebase de testes em
# <pasta>/frontend.env (docs/AMBIENTE_TESTE.md) e a versao sai marcada
# como "teste".
#
# O site NAO sai do ar durante o build: o Flutter compila em
# frontend/build/web-new (pasta a parte) enquanto o nginx segue servindo
# frontend/build/web. So no fim as pastas sao trocadas e o container do
# frontend e recriado. Antes, o build apagava a pasta servida logo no
# inicio e o site ficava em branco pelo tempo da compilacao (que num VPS
# pequeno passa de 10 minutos).
set -euo pipefail

DIR="${1:-${DIR:-/opt/ponto}}"
BRANCH="${2:-${BRANCH:-}}"
PRODUCAO=/opt/ponto
FLUTTER_IMAGE="${FLUTTER_IMAGE:-ghcr.io/cirruslabs/flutter:stable}"
WEB=frontend/build/web
WEB_NEW=frontend/build/web-new
WEB_OLD=frontend/build/web-old
log() { echo "[$(date +%H:%M:%S)] $*"; }

# Desfaz a troca de pastas se o nginx nao subir com o build novo. O nginx
# monta frontend/build/web: depois de trocar a pasta e preciso recriar o
# container, senao ele segue na pasta antiga (17/10/2026).
voltar_web() {
  log "Falhou: voltando o build anterior do site"
  if [ -d "$WEB_OLD" ]; then
    rm -rf "$WEB"
    mv "$WEB_OLD" "$WEB"
    docker compose up -d --force-recreate frontend || true
  fi
}

cd "$DIR"
DIR="$(pwd)"
if [ "$DIR" != "$PRODUCAO" ]; then
  # O KVM 1 nao aguenta dois builds do Flutter ao mesmo tempo: o de testes
  # espera a vez em vez de derrubar o de producao.
  if docker ps --format '{{.Image}}' | grep -q "^${FLUTTER_IMAGE}\$"; then
    echo "Ja ha um build do Flutter rodando nesta maquina. Tente de novo quando ele terminar."
    exit 1
  fi
fi
log "Puxando codigo em $DIR${BRANCH:+ (branch $BRANCH)}"
# O "flutter pub get" dentro do container reescreve o pubspec.lock (versao do
# Flutter da imagem difere da do PC) e arquivos gerados de plataforma. Sao
# artefatos, nao mudancas de ninguem; sem descartar, o pull recusa com
# "local changes would be overwritten" (aconteceu em 28/10/2026).
git checkout -- frontend/pubspec.lock 2>/dev/null || true
git checkout -- frontend/linux frontend/macos frontend/windows 2>/dev/null || true
if [ -n "$BRANCH" ]; then
  git fetch origin "$BRANCH"
  git checkout "$BRANCH"
  git pull --ff-only origin "$BRANCH"
else
  git pull --ff-only
fi

# Versao do app: sobe sozinha a cada deploy que da certo (0.1, 0.2, 0.3...).
# A ultima fica em backend/data/versao-app.txt (fora do Git, junto com o
# banco e os backups). Para mudar a numeracao (ex.: passar para 1.0), grave
# a nova base nesse arquivo: o proximo deploy sai 1.1.
VERSION_FILE=backend/data/versao-app.txt
LAST_VERSION=""
if [ -f "$VERSION_FILE" ]; then LAST_VERSION="$(tr -d ' \r\n' < "$VERSION_FILE")"; fi
# Sem arquivo (primeiro deploy) ou conteudo que nao e numero.numero: 0.1.
[[ "$LAST_VERSION" =~ ^[0-9]+\.[0-9]+$ ]] || LAST_VERSION="0.0"
APP_VERSION="${LAST_VERSION%.*}.$(( ${LAST_VERSION##*.} + 1 ))"
# Carimbo unico do deploy (o service worker muda e os celulares atualizam).
BUILD_ID="$APP_VERSION $(git rev-parse --short HEAD) $(date +%Y-%m-%d_%H:%M)"
log "Versao do app neste deploy: $APP_VERSION"

# Configuracao do Firebase do build. Producao: nenhuma (vale o padrao do
# codigo, ponto-vmac). Outra pasta: <pasta>/frontend.env, com as linhas
# FIREBASE_PROJECT_ID=, FIREBASE_API_KEY=, FIREBASE_APP_ID=,
# FIREBASE_MESSAGING_SENDER_ID= (e, se quiser, FIREBASE_AUTH_DOMAIN= e
# FIREBASE_STORAGE_BUCKET=). Sem o arquivo o script para: um site de testes
# apontando para o Firebase de producao e exatamente o que nao pode acontecer.
DEFINES="--dart-define=APP_VERSION=$APP_VERSION"
FIREBASE_CONFIG_JS=""
if [ "$DIR" != "$PRODUCAO" ]; then
  FRONTEND_ENV="${FRONTEND_ENV:-$DIR/frontend.env}"
  if [ ! -f "$FRONTEND_ENV" ]; then
    echo "Falta $FRONTEND_ENV (configuracao do Firebase de testes). Veja docs/AMBIENTE_TESTE.md."
    exit 1
  fi
  # "|| true": linha opcional ausente (FIREBASE_AUTH_DOMAIN) fazia o grep
  # falhar e, com set -e e pipefail, o script saia calado aqui (16/12/2026).
  valor() { { grep -E "^$1=" "$FRONTEND_ENV" || true; } | tail -1 | cut -d= -f2- | tr -d '\r' | sed -e "s/^[\"']//" -e "s/[\"']\$//"; }
  FB_PROJECT="$(valor FIREBASE_PROJECT_ID)"
  FB_KEY="$(valor FIREBASE_API_KEY)"
  FB_APP="$(valor FIREBASE_APP_ID)"
  FB_SENDER="$(valor FIREBASE_MESSAGING_SENDER_ID)"
  FB_AUTH="$(valor FIREBASE_AUTH_DOMAIN)"; FB_AUTH="${FB_AUTH:-$FB_PROJECT.firebaseapp.com}"
  FB_BUCKET="$(valor FIREBASE_STORAGE_BUCKET)"; FB_BUCKET="${FB_BUCKET:-$FB_PROJECT.firebasestorage.app}"
  for item in "$FB_PROJECT" "$FB_KEY" "$FB_APP" "$FB_SENDER"; do
    if [ -z "$item" ] || ! [[ "$item" =~ ^[A-Za-z0-9:._-]+$ ]]; then
      echo "frontend.env incompleto ou com valor estranho (FIREBASE_PROJECT_ID, FIREBASE_API_KEY, FIREBASE_APP_ID, FIREBASE_MESSAGING_SENDER_ID)."
      exit 1
    fi
  done
  if [ "$FB_PROJECT" = "ponto-vmac" ]; then
    echo "frontend.env aponta para o Firebase de PRODUCAO (ponto-vmac). O ambiente de testes precisa de um projeto proprio."
    exit 1
  fi
  DEFINES="--dart-define=APP_VERSION=teste"
  DEFINES="$DEFINES --dart-define=FIREBASE_PROJECT_ID=$FB_PROJECT --dart-define=FIREBASE_API_KEY=$FB_KEY"
  DEFINES="$DEFINES --dart-define=FIREBASE_APP_ID=$FB_APP --dart-define=FIREBASE_MESSAGING_SENDER_ID=$FB_SENDER"
  DEFINES="$DEFINES --dart-define=FIREBASE_AUTH_DOMAIN=$FB_AUTH --dart-define=FIREBASE_STORAGE_BUCKET=$FB_BUCKET"
  FIREBASE_CONFIG_JS="self.FIREBASE_CONFIG = { apiKey: '$FB_KEY', authDomain: '$FB_AUTH', projectId: '$FB_PROJECT', storageBucket: '$FB_BUCKET', messagingSenderId: '$FB_SENDER', appId: '$FB_APP' };"
  log "Build de TESTES: Firebase $FB_PROJECT"
fi

log "Build do Flutter ($FLUTTER_IMAGE) em $WEB_NEW (o site atual continua no ar)"
rm -rf "$WEB_NEW"
if ! docker run --rm -v "$DIR/frontend:/app" -w /app "$FLUTTER_IMAGE" \
    sh -c "git config --global --add safe.directory '*'; flutter pub get && flutter build web --release --no-wasm-dry-run $DEFINES --output build/web-new"; then
  rm -rf "$WEB_NEW"
  echo "Build do site falhou; nada foi trocado, o site anterior segue no ar."
  exit 1
fi
test -f "$WEB_NEW/index.html"
# Push do ambiente de testes: o service worker le a configuracao daqui.
if [ -n "$FIREBASE_CONFIG_JS" ]; then
  printf '// Ambiente de testes (gerado por deploy/atualizar.sh)\n%s\n' "$FIREBASE_CONFIG_JS" > "$WEB_NEW/firebase-config.js"
fi

# Carimba a versao no service worker: arquivo diferente faz o navegador de
# cada celular baixar a versao nova em segundo plano e o app recarregar
# sozinho quando ninguem estiver usando a tela (atualizacao automatica,
# docs/OFFLINE.md). Sem o carimbo os aparelhos so atualizam ao recarregar.
printf '\n// build: %s\n' "$BUILD_ID" >> "$WEB_NEW/pwa_service_worker.js"

log "Reiniciando backend"
if ! docker compose up -d --build backend; then
  # Backend novo nao subiu: o site novo nao fica no ar falando com o backend velho.
  rm -rf "$WEB_NEW"
  echo "Backend nao subiu; o site anterior segue no ar."
  exit 1
fi

log "Trocando o site pelo build novo"
rm -rf "$WEB_OLD"
if [ -d "$WEB" ]; then mv "$WEB" "$WEB_OLD"; fi
mv "$WEB_NEW" "$WEB"
if ! docker compose up -d --force-recreate frontend; then
  voltar_web
  exit 1
fi
docker compose ps
# So agora a versao conta como usada: deploy que falhou nao pula numero.
mkdir -p "$(dirname "$VERSION_FILE")"
echo "$APP_VERSION" > "$VERSION_FILE"
log "ATUALIZADO-OK - Versao $APP_VERSION (aparece no Perfil de cada um; build anterior em $WEB_OLD)"
