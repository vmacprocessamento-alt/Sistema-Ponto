# Exporta o GPS de todas as batidas de UMA pessoa do app de ponto para uma
# planilha (data, hora, batida, latitude, longitude, link do mapa). O jeito
# facil e pelo app: Gestao > Usuarios > "Baixar GPS das batidas". Este e o
# caminho pelo terminal, dentro do container do backend (que tem a credencial
# do Firebase):
#   cd /opt/ponto && docker compose exec -T -e NOME=crys backend python - < deploy/exportar_gps.py
# So le (users e time_records da pessoa); nao grava nada no banco.
import os
import sys

import main

NOME = (os.environ.get("NOME") or "").strip().lower()
SAIDA = os.environ.get("SAIDA") or "/app/data/GPS_pontos.xlsx"

if not NOME:
    sys.exit("Informe o nome: NOME=crys")

db = main.get_firestore_admin()
achados = [
    (doc.id, doc.to_dict() or {})
    for doc in db.collection("users").stream()
    if str((doc.to_dict() or {}).get("name") or "").strip().lower().startswith(NOME)
]
if len(achados) != 1:
    nomes = ", ".join(str(dados.get("name")) for _, dados in achados) or "ninguém"
    sys.exit(f"Preciso de exatamente uma pessoa para '{NOME}'. Achei: {nomes}")
uid, pessoa = achados[0]

batidas = [doc.to_dict() or {} for doc in db.collection("time_records").where("user_id", "==", uid).stream()]
with open(SAIDA, "wb") as arquivo:
    arquivo.write(main.gps_workbook_bytes(batidas))

com_gps = sum(1 for b in batidas if b.get("latitude") is not None and b.get("longitude") is not None)
datas = sorted(str(b.get("timestamp") or "")[:10] for b in batidas)
print(f"{pessoa.get('name')}: {len(batidas)} batidas ({datas[0] if datas else '-'} a {datas[-1] if datas else '-'}), "
      f"{com_gps} com GPS, {len(batidas) - com_gps} sem GPS.")
print(f"Planilha: {SAIDA}")
