"""Frota de ponta a ponta: backend real + emulador do Firebase (demo-ponto).

    FROTA_API_SECRET=chave-de-teste FROTA_DATA_DIR=/tmp/frota ... uvicorn (ver README)
    python frota_e2e.py

Cobre o caminho do motorista (entrada com checklist e foto, km do fim do dia,
fotos quinzenais, reenvio sem duplicar), a gestao (visao geral, abastecimento,
manutencao, multa com condutor pelo ponto, agenda de oficina, custo por km,
relatorio em PDF) e a integracao (sistema de notas e robo do SNE).
"""
import io
import os
import sys
from datetime import date, timedelta

import httpx
from PIL import Image

API = os.getenv("API_URL", "http://127.0.0.1:8766")
AUTH = "http://127.0.0.1:9099/identitytoolkit.googleapis.com/v1"
FS = "http://127.0.0.1:8085/v1/projects/demo-ponto/databases/(default)/documents"
KEY = {"key": "fake-api-key"}
OWNER = {"Authorization": "Bearer owner"}
SEGREDO = {"X-Frota-Secret": os.getenv("FROTA_API_SECRET", "chave-de-teste")}
c = httpx.Client(timeout=60, trust_env=False)
results = []


def check(name, cond, extra=""):
    results.append((name, bool(cond)))
    print(f"[{'OK ' if cond else 'FALHOU'}] {name} {extra}")


def pessoa(email, nome, role="employee"):
    r = c.post(f"{AUTH}/accounts:signUp", params=KEY,
               json={"email": email, "password": "senha-forte-1", "returnSecureToken": True})
    r.raise_for_status()
    uid = r.json()["localId"]
    campos = {"name": nome, "role": role, "email": email, "cpf": ""}
    c.patch(f"{FS}/users/{uid}", headers=OWNER,
            json={"fields": {k: {"stringValue": v} for k, v in campos.items()}}).raise_for_status()
    r = c.post(f"{AUTH}/accounts:signInWithPassword", params=KEY,
               json={"email": email, "password": "senha-forte-1", "returnSecureToken": True})
    return uid, {"Authorization": f"Bearer {r.json()['idToken']}"}


def foto(cor=(120, 30, 30), lado=2400):
    saida = io.BytesIO()
    Image.new("RGB", (lado, lado * 3 // 4), cor).save(saida, "JPEG", quality=90)
    return saida.getvalue()


c.delete("http://127.0.0.1:8085/emulator/v1/projects/demo-ponto/databases/(default)/documents")
c.delete("http://127.0.0.1:9099/emulator/v1/projects/demo-ponto/accounts")

admin_uid, admin = pessoa("admin@vmac.test", "Marta Gestora", "admin")
paulo_uid, paulo = pessoa("paulo@vmac.test", "Paulo Campo")
yan_uid, yan = pessoa("yan@vmac.test", "Yan Escritorio")
hoje = date.today()
HOJE = hoje.isoformat()
PLACA = "PRE3B59"

print("\n== QUEM VE O QUE ==")
r = c.get(f"{API}/frota/minha")
check("sem sessao nao entra", r.status_code in (401, 403), f"-> {r.status_code}")
minha = c.get(f"{API}/frota/minha", headers=paulo).json()
check("motorista ve os 10 veiculos para escolher", minha["motorista"] and len(minha["veiculos"]) == 10,
      f"({len(minha['veiculos'])})")
check("checklist da entrada pendente", minha["pendencias"]["entrada"] is True)
r = c.get(f"{API}/frota/minha", headers=yan).json()
check("Yan nao e motorista (regra geral)", r["motorista"] is False and r["veiculos"] == [])
check("motorista nao ve a gestao (403)", c.get(f"{API}/frota/visao-geral", headers=paulo).status_code == 403)
check("motorista nao ve custos (403)", c.get(f"{API}/frota/custos", headers=paulo).status_code == 403)

print("\n== ENTRADA: VEICULO + CHECKLIST + FOTO DO KM ==")
dados = {"client_id": "entrada-e2e-0001", "placa": PLACA, "pneus_luzes_ok": "true",
         "sem_dano_barulho": "false", "observacao": "Barulho na roda dianteira", "km": "148230", "dia": HOJE}
r = c.post(f"{API}/frota/entrada", headers=paulo, data=dados)
check("sem a foto do painel e recusado", r.status_code in (400, 422), f"-> {r.status_code}")
grande = foto()
r = c.post(f"{API}/frota/entrada", headers=paulo, data=dados,
           files={"foto": ("painel.jpg", grande, "image/jpeg"),
                  "foto_problema": ("p.jpg", foto((20, 20, 20), 800), "image/jpeg")})
check("entrada gravada", r.status_code == 200, r.text[:120])
r2 = c.post(f"{API}/frota/entrada", headers=paulo, data=dados,
            files={"foto": ("painel.jpg", grande, "image/jpeg")})
check("reenvio do mesmo id devolve o mesmo registro", r2.status_code == 200
      and r2.json()["uso"]["id"] == r.json()["uso"]["id"], f"-> {r2.status_code}")
minha = c.get(f"{API}/frota/minha", headers=paulo).json()
check("depois da entrada: veiculo do dia e km atualizado",
      (minha["veiculo"] or {}).get("placa") == PLACA and minha["veiculo"]["km_atual"] == 148230)
check("km do fim do dia fica pendente; entrada nao", minha["pendencias"] == {**minha["pendencias"],
                                                                         "entrada": False, "saida": True})
r = c.get(f"{API}/frota/fotos/entrada-e2e-0001-painel", headers=paulo, params={"mini": "false"})
guardada = Image.open(io.BytesIO(r.content)) if r.status_code == 200 else None
check("foto do painel guardada e reduzida para 1600 px",
      guardada is not None and max(guardada.size) == 1600 and len(r.content) < len(grande),
      f"({guardada.size if guardada else r.status_code}, {len(r.content) // 1024} KB de {len(grande) // 1024} KB)")
r = c.get(f"{API}/frota/fotos/entrada-e2e-0001-painel", headers=paulo, params={"mini": "true"})
check("miniatura", r.status_code == 200 and max(Image.open(io.BytesIO(r.content)).size) <= 320)
avisos = c.get(f"{API}/notifications", headers=admin)
check("gestao avisada do problema apontado", avisos.status_code == 200 and "Barulho" in avisos.text,
      avisos.text[:100] if avisos.status_code != 200 else "")

print("\n== FIM DO DIA: SO A FOTO DO KM ==")
r = c.post(f"{API}/frota/saida", headers=paulo, data={"client_id": "saida-e2e-00001", "km": "148000", "dia": HOJE},
           files={"foto": ("painel.jpg", foto(lado=900), "image/jpeg")})
check("km menor que o da entrada e recusado com explicacao", r.status_code == 400, r.text[:90])
r = c.post(f"{API}/frota/saida", headers=paulo, data={"client_id": "saida-e2e-00001", "km": "148410", "dia": HOJE},
           files={"foto": ("painel.jpg", foto(lado=900), "image/jpeg")})
check("km do fim do dia gravado", r.status_code == 200, r.text[:120])
minha = c.get(f"{API}/frota/minha", headers=paulo).json()
check("nada mais pendente da batida", minha["pendencias"]["saida"] is False and minha["uso"]["km_fim"] == 148410)

print("\n== FOTOS QUINZENAIS ==")
check("quinzenal pendente (nunca enviou)", minha["pendencias"]["quinzenal"] is True)
for tipo in ("painel", "pneu_de", "pneu_dd", "pneu_te", "pneu_td"):
    r = c.post(f"{API}/frota/fotos", headers=paulo,
               data={"client_id": f"lote-e2e-1-{tipo}", "placa": PLACA, "tipo": tipo, "contexto": "quinzenal",
                     "lote_id": "lote-e2e-1", "dia": HOJE, **({"km": "148410"} if tipo == "painel" else {})},
               files={"foto": (f"{tipo}.jpg", foto(lado=700), "image/jpeg")})
    if r.status_code != 200:
        check(f"foto {tipo}", False, r.text[:100])
minha = c.get(f"{API}/frota/minha", headers=paulo).json()
check("com as 5 fotos, a quinzenal fica em dia", minha["pendencias"]["quinzenal"] is False)

print("\n== GESTAO ==")
geral = c.get(f"{API}/frota/visao-geral", headers=admin)
check("visao geral", geral.status_code == 200 and len(geral.json()["veiculos"]) == 10, geral.text[:100])
s10 = next(v for v in geral.json()["veiculos"] if v["placa"] == PLACA)
check("mostra com quem esta o veiculo hoje", (s10["com"] or {}).get("nome") == "Paulo")
r = c.put(f"{API}/frota/veiculos/{PLACA}", headers=admin,
          json={"ultima_oleo_km": 139000})
check("gestao informa a ultima troca de oleo", r.status_code == 200, r.text[:100])
ficha = c.get(f"{API}/frota/veiculos/{PLACA}", headers=admin).json()
check("RENAVAM e UF ja vem do cadastro inicial", (ficha["renavam"], ficha["uf"]) == ("01194736170", "DF"))
check("oleo: 10 mil km de padrao, faltam 590 km -> urgente",
      ficha["oleo"]["intervalo_km"] == 10000 and ficha["oleo"]["faltam_km"] == 590
      and ficha["oleo"]["status"] == "urgente", str(ficha["oleo"]))
mes_passado = (hoje.replace(day=1) - timedelta(days=1))
r = c.post(f"{API}/frota/abastecimentos", headers=admin,
           json={"placa": PLACA, "data": HOJE, "litros": 62.4, "valor": 393.62, "odometro": 148300, "posto": "Posto X"})
check("abastecimento lancado pela gestao", r.status_code == 200, r.text[:100])
r = c.post(f"{API}/frota/manutencoes", headers=admin,
           json={"placa": PLACA, "data": HOJE, "tipo": "freios", "descricao": "Pastilhas", "valor": 480, "km": 148300})
check("manutencao lancada", r.status_code == 200, r.text[:100])
crlv = io.BytesIO(b"%PDF-1.4\n% crlv de teste\n%%EOF\n")
r = c.post(f"{API}/frota/veiculos/{PLACA}/crlv", headers=admin, data={"exercicio": "2026"},
           files={"arquivo": ("crlv.pdf", crlv.getvalue(), "application/pdf")})
check("CRLV enviado pela gestao", r.status_code == 200, r.text[:100])
r = c.get(f"{API}/frota/veiculos/{PLACA}/crlv", headers=paulo)
check("motorista do dia abre o CRLV no celular", r.status_code == 200 and r.content.startswith(b"%PDF"))

print("\n== MULTA: CONDUTOR PELO PONTO ==")
r = c.post(f"{API}/frota/multas", headers=admin,
           json={"placa": PLACA, "data_hora": f"{HOJE}T15:42", "descricao": "Excesso de velocidade",
                 "valor": 195.23, "local": "BR-153 km 12"})
multa = r.json().get("multa", {})
check("multa lancada ja aponta quem estava com o veiculo",
      r.status_code == 200 and [p["nome"] for p in multa.get("condutores_ponto", [])] == ["Paulo Campo"], r.text[:140])
r = c.put(f"{API}/frota/multas/{multa.get('id')}", headers=admin, json={"condutor_user_id": paulo_uid})
check("condutor indicado", r.status_code == 200 and r.json()["multa"]["status"] == "indicada", r.text[:100])
check("o condutor e avisado no app", "indicado como condutor" in c.get(f"{API}/notifications", headers=paulo).text)

print("\n== AGENDA DE OFICINA ==")
quando = f"{(hoje + timedelta(days=2)).isoformat()}T08:00"
r = c.post(f"{API}/frota/agenda", headers=admin,
           json={"placa": PLACA, "quando": quando, "tipo": "oleo", "oficina": "Oficina do Ze"})
agenda = r.json().get("agendamento", {})
check("agendado para o motorista de hoje", r.status_code == 200 and agenda.get("motorista_user_id") == paulo_uid
      and agenda.get("status") == "aguardando", r.text[:120])
minha = c.get(f"{API}/frota/minha", headers=paulo).json()
check("motorista ve a oficina agendada", [a["id"] for a in minha["agenda"]] == [agenda.get("id")])
r = c.post(f"{API}/frota/agenda/{agenda.get('id')}/resposta", headers=paulo, json={"confirmar": True})
check("motorista confirma", r.status_code == 200, r.text[:100])
r = c.post(f"{API}/frota/agenda/{agenda.get('id')}/resposta", headers=yan, json={"confirmar": True})
check("outra pessoa nao responde por ele", r.status_code in (403, 404), f"-> {r.status_code}")
r = c.put(f"{API}/frota/agenda/{agenda.get('id')}", headers=admin, json={"status": "feito", "km": 148500, "valor": 350})
check("marcar como feito", r.status_code == 200, r.text[:100])
ficha = c.get(f"{API}/frota/veiculos/{PLACA}", headers=admin).json()
check("troca feita zera a contagem do oleo (proxima em 10 mil km)",
      ficha["oleo"]["ultima_km"] == 148500 and ficha["oleo"]["status"] == "em_dia", str(ficha["oleo"]))

print("\n== INTEGRACAO (NOTAS E SNE) ==")
nota = {"abastecimentos": [{"id": "nota-777", "placa": "OVN5J98", "data": HOJE, "litros": 50, "valor": 300,
                             "odometro": 90500, "posto": "Posto Y"}]}
check("sem a chave, recusa", c.post(f"{API}/internal/frota/abastecimentos", json=nota).status_code == 401)
r = c.post(f"{API}/internal/frota/abastecimentos", headers=SEGREDO, json=nota)
check("nota de combustivel entra pela integracao", r.status_code == 200 and [a["novo"] for a in r.json()["aceitos"]] == [True], r.text[:120])
r = c.post(f"{API}/internal/frota/abastecimentos", headers=SEGREDO, json=nota)
check("a mesma nota de novo nao duplica", r.status_code == 200 and [a["novo"] for a in r.json()["aceitos"]] == [False],
      r.text[:120])
ficha_hilux = c.get(f"{API}/frota/veiculos/OVN5J98", headers=admin).json()
check("   ...e a ficha tem um abastecimento so", len(ficha_hilux["abastecimentos"]) == 1)
r = c.post(f"{API}/internal/frota/multas", headers=SEGREDO, json={"multas": [
    {"placa": "OVN5J98", "data_hora": f"{HOJE}T10:00", "descricao": "Estacionar em local proibido",
     "auto": "E123456789", "valor": 130.16}]})
check("robo do SNE entrega multa", r.status_code == 200 and [a["novo"] for a in r.json()["aceitos"]] == [True],
      r.text[:120])
r = c.post(f"{API}/internal/frota/sne/status", headers=SEGREDO, json={"sessao_ok": False, "detalhe": "sessao expirou"})
multas = c.get(f"{API}/frota/multas", headers=admin).json()
check("sessao do SNE caida aparece para a gestao",
      r.status_code == 200 and multas["sne"]["sessao_ok"] is False and len(multas["multas"]) == 2)

print("\n== CUSTO POR KM E RELATORIO ==")
custos = c.get(f"{API}/frota/custos", headers=admin).json()
linha = next(v for v in custos["veiculos"] if v["placa"] == PLACA)
esperado = round((393.62 + 480 + 350 + 195.23) / linha["km"], 2) if linha["km"] else None
check("custo por km = (combustivel + manutencao + multas) / km do mes",
      linha["km"] > 0 and linha["custo_km"] == esperado, f"({linha['km']} km, {linha['custo_km']} x {esperado})")
MES = hoje.strftime("%Y-%m")
r = c.post(f"{API}/frota/relatorios/{MES}/gerar", headers=admin, params={"enviar": "true"})
rel = r.json().get("relatorio", {})
check("relatorio do mes gerado; sem o e-mail do servidor configurado, fica no app",
      r.status_code == 200 and rel.get("envio") == "e-mail do servidor não configurado", rel.get("envio"))
r = c.get(f"{API}/frota/relatorios/{MES}/pdf", headers=admin)
check("PDF do relatorio", r.status_code == 200 and r.content.startswith(b"%PDF") and len(r.content) > 1500,
      f"({len(r.content)} bytes)")
check("motorista nao baixa o relatorio", c.get(f"{API}/frota/relatorios/{MES}/pdf", headers=paulo).status_code == 403)

print("\n== REGRAS DO FIRESTORE ==")
r = c.get(f"{FS}/frota_veiculos/{PLACA}", headers=paulo)
check("o app nao le frota_* direto do Firestore (so pelo backend)", r.status_code == 403, f"-> {r.status_code}")

falhas = [nome for nome, ok in results if not ok]
print(f"\n{len(results) - len(falhas)}/{len(results)} OK")
if falhas:
    print("FALHARAM:", *falhas, sep="\n  - ")
    sys.exit(1)
