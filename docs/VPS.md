# Produção no VPS

O ponto roda num VPS Ubuntu 24.04 (Hostinger KVM 1), em `/opt/ponto`, com o
mesmo `docker-compose.yml` do projeto. O site chega pela internet pelo túnel
da Cloudflare (`Ponto-VMac`), rodando no próprio VPS (`systemctl status
cloudflared`). Nenhuma porta fica aberta: o firewall (`ufw`) só deixa entrar
SSH, e o `deploy/docker-compose.vps.yml` prende as portas 8000/8080 ao
`127.0.0.1` (o Docker passaria por cima do ufw).

## Arquivos que não estão no Git

Ficam só no VPS (vieram do PC na migração):

- `backend/.env` (chaves, senha de e-mail)
- `backend/service-account.json`
- `backend/data/` (SQLite das assinaturas, backups diários e `versao-app.txt`,
  a última versão do app publicada: 0.1, 0.2...)
- `/opt/ponto/.env` com `COMPOSE_FILE=docker-compose.yml:deploy/docker-compose.vps.yml`

## Exportar o GPS das batidas de uma pessoa

O jeito fácil é pelo app: Gestão → Usuários → ícone de localização ("Baixar GPS
das batidas") no cartão da pessoa (só admin; fica na auditoria). Pelo terminal:

```bash
cd /opt/ponto && git pull
docker compose exec -T -e NOME=crys backend python - < deploy/exportar_gps.py
```

Gera `backend/data/GPS_pontos.xlsx` (data, hora, batida, latitude, longitude,
link do mapa, origem, offline, observação) com todas as batidas da pessoa cujo
nome começa com `NOME`. Só lê. Copie para o PC com
`scp root@<ip>:/opt/ponto/backend/data/GPS_pontos.xlsx .` e apague do servidor
depois (é localização de pessoa).

## Atualizar

```bash
bash /opt/ponto/deploy/atualizar.sh
```

Puxa a `main`, gera o build do Flutter num container (`ghcr.io/cirruslabs/flutter`),
recria backend e frontend. Carimba a versao no service worker: os celulares
baixam a versao nova sozinhos e recarregam quando ninguem estiver usando a
tela (docs/OFFLINE.md, "Atualizacoes do app"). O build sai em `frontend/build/web-new`, com o site
atual no ar o tempo todo; so no fim a pasta e trocada (a anterior fica em
`frontend/build/web-old`). Se o build ou o backend falhar, nada e trocado.

## Migração (feita uma vez, a partir do PC antigo)

`deploy/vps-instalar.sh` prepara o VPS (Docker, cloudflared, firewall, código).
`deploy/vps-ativar.sh` recebe o pacote do PC (`.env`, service-account,
`backend/data`, `frontend/build/web`), sobe a stack e liga o túnel com o token
do `Ponto-VMac`. Os atalhos do lado do Windows ficaram fora do repositório
(`Downloads\migracao-vps` no PC antigo).

## Diagnóstico rápido

```bash
cd /opt/ponto && docker compose ps
docker compose logs --tail 50 backend
journalctl -u cloudflared --since "-10min"
curl -s http://127.0.0.1:8000/health
```
