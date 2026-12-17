#!/usr/bin/env bash
# Cria (ou troca a senha de) um login no AMBIENTE DE TESTES, sem refazer o
# site (17/12/2026):
#   bash /opt/ponto-teste/deploy/teste-usuario.sh            operador
#   bash /opt/ponto-teste/deploy/teste-usuario.sh admin      administrador
# Pergunta e-mail, senha e nome. Recusa a pasta e o Firebase de producao.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PAPEL="${1:-operador}"
[ "$DIR" != /opt/ponto ] || { echo "PAROU: esta e a pasta de producao."; exit 1; }
[ "$PAPEL" = operador ] || [ "$PAPEL" = admin ] || { echo "Use: operador ou admin."; exit 1; }
cd "$DIR"
grep -q '^COMPOSE_PROJECT_NAME=ponto-teste$' .env 2>/dev/null \
  || { echo "PAROU: $DIR nao e o ambiente de testes (falta o .env do instalador)."; exit 1; }

# Com e-mail, senha e nome na linha de comando nao pergunta nada (so para
# senhas de teste descartaveis: a linha fica no historico do terminal):
#   bash deploy/teste-usuario.sh operador fulano@exemplo.com 123456 "Fulano"
if [ "$#" -ge 4 ]; then
  EMAIL="$2"; SENHA="$3"; NOME="$4"
else
  read -r -p "E-mail do $PAPEL de testes: " EMAIL
  while true; do
    read -r -s -p "Senha (6 caracteres ou mais, nao aparece na tela): " SENHA; echo
    read -r -s -p "Repita a senha: " SENHA2; echo
    if [ "$SENHA" = "$SENHA2" ] && [ "${#SENHA}" -ge 6 ]; then break; fi
    echo "  As senhas nao conferem ou sao curtas demais."
  done
  read -r -p "Nome que aparece no app: " NOME
fi

docker compose cp deploy/teste_firebase.py backend:/tmp/teste_firebase.py >/dev/null
printf '%s\n%s\n%s\n' "$EMAIL" "$SENHA" "$NOME" \
  | docker compose exec -T backend python /tmp/teste_firebase.py "$PAPEL"
unset SENHA SENHA2
docker compose exec -T backend rm -f /tmp/teste_firebase.py </dev/null || true
echo "Entre em https://ponto-teste.vmacengenharia.com pelo botao 'Entrar com e-mail'."
