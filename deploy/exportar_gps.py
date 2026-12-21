# Exporta o GPS de todas as batidas de UMA pessoa do app de ponto para uma
# planilha (data, hora, batida, latitude, longitude, link do mapa).
# Roda dentro do container do backend, que ja tem a credencial do Firebase:
#   cd /opt/ponto && NOME=crys docker compose exec -T -e NOME backend python - < exportar_gps.py
# So le (users e time_records da pessoa); nao grava nada no banco.
import os
import sys
from datetime import datetime

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

import main

NOME = (os.environ.get("NOME") or "").strip().lower()
SAIDA = os.environ.get("SAIDA") or "/app/data/GPS_pontos.xlsx"
TIPOS = {
    "check_in": "Entrada",
    "check_out": "Saída",
    "break_start": "Pausa 1 (início)",
    "break_end": "Pausa 1 (fim)",
    "entry_3": "Pausa 2 (início)",
    "exit_3": "Pausa 2 (fim)",
}
REFEICAO = {"almoco": "Almoço", "janta": "Janta"}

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
batidas.sort(key=lambda b: str(b.get("timestamp") or ""))

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "GPS"
colunas = ["Data", "Hora", "Batida", "Latitude", "Longitude", "Mapa", "Origem", "Offline", "Observação"]
ws.append(colunas)
for celula in ws[1]:
    celula.font = Font(bold=True)

com_gps = 0
for b in batidas:
    stamp = str(b.get("timestamp") or "")
    try:
        quando = datetime.fromisoformat(stamp[:19])
        data, hora = quando.strftime("%d/%m/%Y"), quando.strftime("%H:%M:%S")
    except ValueError:
        data, hora = stamp, ""
    tipo = TIPOS.get(str(b.get("record_type")), str(b.get("record_type") or ""))
    refeicao = REFEICAO.get(str(b.get("meal") or ""))
    if refeicao:
        tipo = f"{refeicao} ({'início' if 'início' in tipo else 'fim'})"
    lat, lng = b.get("latitude"), b.get("longitude")
    linha = ws.max_row + 1
    ws.append([
        data, hora, tipo,
        lat if lat is not None else "sem GPS",
        lng if lng is not None else "",
        "", str(b.get("location") or ""),
        "sim" if b.get("offline") or b.get("synced_from_offline") else "",
        str(b.get("notes") or ""),
    ])
    if lat is not None and lng is not None:
        com_gps += 1
        mapa = ws.cell(row=linha, column=6)
        mapa.value = "abrir no mapa"
        mapa.hyperlink = f"https://www.google.com/maps?q={lat},{lng}"
        mapa.font = Font(color="0563C1", underline="single")

for i, largura in enumerate([12, 10, 18, 12, 12, 14, 22, 8, 50], start=1):
    ws.column_dimensions[get_column_letter(i)].width = largura
ws.freeze_panes = "A2"
wb.save(SAIDA)

primeira = str(batidas[0].get("timestamp"))[:10] if batidas else "-"
ultima = str(batidas[-1].get("timestamp"))[:10] if batidas else "-"
print(f"{pessoa.get('name')}: {len(batidas)} batidas ({primeira} a {ultima}), "
      f"{com_gps} com GPS, {len(batidas) - com_gps} sem GPS.")
print(f"Planilha: {SAIDA}")
