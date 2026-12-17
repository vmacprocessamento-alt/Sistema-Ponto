#!/usr/bin/env bash
# Copia semanal das fotos e documentos da Frota para fora do VPS (Google
# Drive, pelo rclone, que e gratuito). O backup do Firestore (que ja existe)
# leva os registros frota_*; os arquivos em si ficam em backend/data/frota e
# vao por aqui.
#
# AINDA NAO ESTA LIGADO: precisa de uma autorizacao unica do Google Drive
# (rclone config, criando o remoto "gdrive") e de uma linha no cron:
#   0 3 * * 0  bash /opt/ponto/deploy/backup-frota-fotos.sh >> /var/log/backup-frota.log 2>&1
# Passo a passo em docs/FROTA.md.
#
#   bash deploy/backup-frota-fotos.sh [pasta do ponto] [remoto:pasta]
set -euo pipefail

DIR="${1:-${DIR:-/opt/ponto}}"
DESTINO="${2:-${FROTA_BACKUP_REMOTE:-gdrive:Backup-Ponto-Frota}}"
ORIGEM="$DIR/backend/data/frota"

if ! command -v rclone >/dev/null 2>&1; then
  echo "rclone nao instalado (sudo apt install rclone). Nada foi copiado."
  exit 1
fi
if [ ! -d "$ORIGEM" ]; then
  echo "Ainda nao ha fotos da frota em $ORIGEM."
  exit 0
fi
# copy (e nao sync): foto apagada do VPS por engano continua na copia.
rclone copy "$ORIGEM" "$DESTINO" --transfers 2 --checkers 4
echo "[$(date '+%Y-%m-%d %H:%M')] Fotos da frota copiadas para $DESTINO"
