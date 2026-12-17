"""Aba Frota (15/12/2026): regras puras e as rotas, com o Firestore falso em
memoria e as fotos numa pasta temporaria.

    python -m pytest test_frota.py
"""
import io
import os
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from test_work_schedule import _FakeDb, main, needs_main

if main is not None:
    import frota

HOJE = date(2026, 12, 15)
AGORA = datetime(2026, 12, 15, 7, 58, tzinfo=ZoneInfo("America/Sao_Paulo"))

DIEGO = {"id": "u-diego", "name": "Diego Souza", "role": "user"}
RAFAEL = {"id": "u-rafael", "name": "Rafael Lima", "role": "user"}
GESTORA = {"id": "u-ana", "name": "Ana Gestora", "role": "admin"}
YAN = {"id": "u-yan", "name": "Yan Alves", "role": "user"}


def _jpeg(largura=2400, altura=1800) -> bytes:
    from PIL import Image
    saida = io.BytesIO()
    Image.new("RGB", (largura, altura), (120, 30, 30)).save(saida, "JPEG")
    return saida.getvalue()


@needs_main
class RegrasTest(unittest.TestCase):
    def test_motorista_e_todo_ativo_menos_os_tres(self):
        self.assertTrue(frota.e_motorista(DIEGO))
        for nome in ("Yan Alves", "Cauã Pereira", "CAUA", "Rodrigo Rodrigues", "rodrigo  rodrigues Alcantara"):
            self.assertFalse(frota.e_motorista({"name": nome}), nome)
        # 16/12/2026: outro Rodrigo dirige; so o Rodrigo Rodrigues fica de fora.
        for nome in ("Rodrigo Alves", "Yanez Souza", "Rodrigo"):
            self.assertTrue(frota.e_motorista({"name": nome}), nome)

    def test_sem_ultima_troca_o_oleo_conta_do_primeiro_km_registrado(self):
        veiculo = {"km_atual": None}
        self.assertEqual(frota.situacao_oleo(veiculo)["status"], "sem_dado")
        veiculo.update(frota._registrar_km(veiculo, 148230, date(2026, 12, 15), "painel"))
        veiculo.update(frota._registrar_km(veiculo, 149000, date(2026, 12, 20), "painel"))
        situacao = frota.situacao_oleo(veiculo)
        self.assertEqual((situacao["status"], situacao["faltam_km"], situacao["do_zero"], situacao["base_km"]),
                         ("em_dia", 9230, True, 148230))
        self.assertIsNone(situacao["ultima_km"])
        # Informada a troca de verdade, ela passa a valer.
        veiculo["ultima"] = {"oleo_km": 140000}
        situacao = frota.situacao_oleo(veiculo)
        self.assertEqual((situacao["status"], situacao["faltam_km"], situacao["do_zero"]), ("urgente", 1000, False))
        self.assertFalse(frota.e_motorista({**DIEGO, "disabled": True}))

    def test_cadastro_manda_mais_que_a_regra_geral(self):
        self.assertTrue(frota.e_motorista({"name": "Rodrigo", "frota_motorista": True}))
        self.assertFalse(frota.e_motorista({"name": "Diego", "frota_motorista": False}))

    def test_oleo_padrao_10_mil_km(self):
        base = {"ultima": {"oleo_km": 138400}, "intervalos": {}}
        casos = {140000: "em_dia", 146000: "em_breve", 147600: "urgente", 148400: "vencida", 149000: "vencida"}
        for km, esperado in casos.items():
            situacao = frota.situacao_oleo({**base, "km_atual": km})
            self.assertEqual(situacao["status"], esperado, km)
            self.assertEqual(situacao["faltam_km"], 148400 - km)
        self.assertEqual(frota.situacao_oleo({"km_atual": 1000})["status"], "sem_dado")

    def test_intervalo_proprio_do_veiculo(self):
        situacao = frota.situacao_oleo({"km_atual": 150000, "ultima": {"oleo_km": 140000},
                                        "intervalos": {"oleo_km": 20000}})
        self.assertEqual((situacao["status"], situacao["faltam_km"]), ("em_dia", 10000))

    def test_previsao_pelo_ritmo_recente(self):
        veiculo = {
            "km_atual": 147600, "ultima": {"oleo_km": 138400},
            "km_leituras": [{"dia": "2026-12-05", "km": 143600}, {"dia": "2026-12-15", "km": 147600}],
        }
        previsao = frota.previsao_oleo(veiculo, HOJE)
        self.assertEqual(previsao, {"dias": 2, "data": "2026-12-17", "km_dia": 400})
        # Leituras velhas ou de menos: sem previsao (nada inventado).
        self.assertIsNone(frota.previsao_oleo({**veiculo, "km_leituras": veiculo["km_leituras"][-1:]}, HOJE))

    def test_fotos_a_cada_15_dias(self):
        def status(ultimo):
            return frota.situacao_quinzenal({"quinzenal_ultimo": ultimo}, HOJE)["status"]
        self.assertEqual(status(None), "nunca")
        self.assertEqual(status("2026-12-01"), "em_dia")
        self.assertEqual(status("2026-11-30"), "vence_hoje")
        self.assertEqual(status("2026-11-27"), "atrasada")
        self.assertEqual(frota.situacao_quinzenal({"quinzenal_ultimo": "2026-11-27"}, HOJE)["dias_atraso"], 3)

    def test_km_menor_nao_baixa_o_km_atual(self):
        with mock.patch.object(frota, "_carimbo", lambda: "agora"):
            campos = frota._registrar_km({"km_atual": 148000, "km_leituras": []}, 14800, HOJE, "painel")
            self.assertNotIn("km_atual", campos)
            self.assertTrue(campos["km_leituras"][-1]["regrediu"])
            campos = frota._registrar_km({"km_atual": 148000, "km_mes": {"2026-12": {"ini": 147000, "fim": 148000}}},
                                         148230, HOJE, "painel")
        self.assertEqual(campos["km_atual"], 148230)
        self.assertEqual(campos["km_mes"]["2026-12"], {"ini": 147000, "fim": 148230})

    def test_consumo_medio_e_alerta(self):
        notas = [
            {"data": "2026-11-30", "odometro": 145980, "litros": 63.2},
            {"data": "2026-12-04", "odometro": 146540, "litros": 55.0},
            {"data": "2026-12-08", "odometro": 147120, "litros": 78.0},
        ]
        consumo = frota.consumo_medio(notas)
        self.assertEqual(consumo["km_l"], 8.6)
        self.assertIn("abaixo", consumo["alerta"])
        self.assertIsNone(frota.consumo_medio(notas[:1]))

    def test_caminho_nao_sai_da_pasta(self):
        with self.assertRaises(main.HTTPException):
            frota._caminho("../../etc/passwd")


class _Base(unittest.TestCase):
    """Cliente HTTP com Firestore falso, pasta de fotos temporaria e o
    relogio parado em 15/12/2026 07:58."""

    def setUp(self):
        from fastapi.testclient import TestClient
        self.db = _FakeDb()
        self.pasta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.pasta, True)
        self.agora = AGORA
        self.usuario = dict(DIEGO)
        for pessoa in (DIEGO, RAFAEL, GESTORA, YAN):
            self.db.collection("users").document(pessoa["id"]).set({k: v for k, v in pessoa.items() if k != "id"})

        async def atual():
            return dict(self.usuario)

        main.app.dependency_overrides[frota.usuario_autenticado] = atual
        self.addCleanup(main.app.dependency_overrides.clear)
        for alvo, nome, valor in (
            (main, "get_firestore_admin", lambda: self.db),
            (main, "_local_now", lambda: self.agora),
            (main, "_send_user_push", lambda *a, **k: None),
            (frota, "FROTA_DIR", self.pasta),
        ):
            patcher = mock.patch.object(alvo, nome, valor)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.http = TestClient(main.app)

    def como(self, pessoa):
        self.usuario = dict(pessoa)

    def entrada(self, placa="PRE3B59", km=148230, envio="envio-entrada-1", **extra):
        dados = {"client_id": envio, "placa": placa, "pneus_luzes_ok": "true",
                 "sem_dano_barulho": "true", "km": str(km), **extra}
        return self.http.post("/frota/entrada", data=dados, files={"foto": ("painel.jpg", _jpeg(), "image/jpeg")})

    def avisos(self, user_id):
        return [dados for dados in self.db.store.get("user_notifications", {}).values()
                if dados["user_id"] == user_id]

    def veiculo(self, placa="PRE3B59"):
        return self.db.store["frota_veiculos"][placa]


@needs_main
class MotoristaTest(_Base):
    def test_lista_os_10_veiculos_e_pede_a_entrada(self):
        resposta = self.http.get("/frota/minha").json()
        self.assertTrue(resposta["motorista"])
        self.assertEqual(len(resposta["veiculos"]), 10)
        self.assertNotIn("FRW1A55", [item["placa"] for item in resposta["veiculos"]])  # carretinha fica fora
        self.assertEqual(resposta["pendencias"], {"entrada": True, "saida": False, "quinzenal": False})
        # Campos que o Rodrigo ainda vai fornecer: vazios, nunca inventados.
        self.assertEqual(set(resposta["seguro"].values()), {""})
        # RENAVAM e UF vieram dos CRLV-e do Drive (16/12/2026); o arquivo, nao.
        veiculo = self.veiculo()
        self.assertEqual((veiculo["renavam"], veiculo["uf"]), ("01194736170", "DF"))
        self.assertEqual(veiculo["crlv"], {"exercicio": "2025"})
        self.assertEqual(self.veiculo()["intervalos"]["oleo_km"], 10000)

    def test_quem_nao_e_motorista_nao_ve_nem_envia(self):
        self.como(YAN)
        resposta = self.http.get("/frota/minha").json()
        self.assertFalse(resposta["motorista"])
        self.assertEqual(resposta["veiculos"], [])
        self.assertEqual(self.entrada().status_code, 403)

    def test_entrada_grava_veiculo_checklist_km_e_foto_comprimida(self):
        resposta = self.entrada()
        self.assertEqual(resposta.status_code, 200, resposta.text)
        uso = self.db.store["frota_usos"]["u-diego_2026-12-15"]
        self.assertEqual((uso["placa"], uso["km_inicio"], uso["km_fim"]), ("PRE3B59", 148230, None))
        veiculo = self.veiculo()
        self.assertEqual(veiculo["km_atual"], 148230)
        self.assertEqual(veiculo["motorista_hoje"]["nome"], "Diego")
        foto = self.db.store["frota_fotos"]["envio-entrada-1-painel"]
        self.assertEqual((foto["tipo"], foto["contexto"], foto["km_informado"]), ("painel", "entrada", 148230))
        self.assertEqual(max(foto["largura"], foto["altura"]), 1600)
        self.assertTrue(os.path.isfile(os.path.join(self.pasta, foto["caminho"])))
        self.assertTrue(os.path.isfile(os.path.join(self.pasta, foto["miniatura"])))
        self.assertTrue(foto["caminho"].startswith(os.path.join("fotos", "PRE3B59", "2026-12")))

        minha = self.http.get("/frota/minha").json()
        self.assertEqual(minha["veiculo"]["placa"], "PRE3B59")
        self.assertEqual(minha["pendencias"]["entrada"], False)
        self.assertEqual(minha["pendencias"]["saida"], True)
        self.assertEqual(minha["veiculos"][0]["placa"], "PRE3B59")  # o ultimo usado vem primeiro

    def test_reenvio_da_fila_offline_nao_duplica(self):
        self.assertEqual(self.entrada().status_code, 200)
        de_novo = self.entrada()
        self.assertEqual(de_novo.status_code, 200)
        self.assertTrue(de_novo.json()["repetido"])
        self.assertEqual(len(self.db.store["frota_fotos"]), 1)
        self.assertEqual(len(self.veiculo()["km_leituras"]), 1)

    def test_checklist_exige_respostas_km_e_foto(self):
        sem_foto = self.http.post("/frota/entrada", data={
            "client_id": "envio-sem-foto", "placa": "PRE3B59", "pneus_luzes_ok": "true",
            "sem_dano_barulho": "true", "km": "148230"})
        self.assertEqual(sem_foto.status_code, 400)
        self.assertEqual(self.entrada(km="").status_code, 400)
        sem_resposta = self.http.post("/frota/entrada", data={"client_id": "envio-sem-resp", "placa": "PRE3B59",
                                                               "km": "148230"},
                                      files={"foto": ("p.jpg", _jpeg(), "image/jpeg")})
        self.assertEqual(sem_resposta.status_code, 400)
        nao_e_foto = self.http.post("/frota/entrada", data={
            "client_id": "envio-texto-1", "placa": "PRE3B59", "pneus_luzes_ok": "true",
            "sem_dano_barulho": "true", "km": "148230"}, files={"foto": ("p.jpg", b"nao sou foto", "image/jpeg")})
        self.assertEqual(nao_e_foto.status_code, 400)
        self.assertFalse(self.db.store.get("frota_usos"))

    def test_problema_no_checklist_avisa_a_gestao(self):
        sem_explicar = self.entrada(sem_dano_barulho="false")
        self.assertEqual(sem_explicar.status_code, 400)
        resposta = self.entrada(sem_dano_barulho="false", observacao="Barulho na roda dianteira")
        self.assertEqual(resposta.status_code, 200, resposta.text)
        avisos = self.avisos("u-ana")
        self.assertEqual(len(avisos), 1)
        self.assertIn("Barulho na roda dianteira", avisos[0]["body"])
        self.assertEqual(self.avisos("u-rafael"), [])

    def test_hoje_nao_vou_usar_veiculo(self):
        resposta = self.http.post("/frota/entrada", data={"client_id": "envio-sem-veic", "sem_veiculo": "true"})
        self.assertEqual(resposta.status_code, 200, resposta.text)
        minha = self.http.get("/frota/minha").json()
        self.assertEqual(minha["pendencias"], {"entrada": False, "saida": False, "quinzenal": False})
        self.assertIsNone(minha["veiculo"])

    def test_saida_so_a_foto_do_km(self):
        sem_entrada = self.http.post("/frota/saida", data={"client_id": "envio-saida-1", "km": "148400"},
                                     files={"foto": ("p.jpg", _jpeg(), "image/jpeg")})
        self.assertEqual(sem_entrada.status_code, 409)
        self.entrada()
        menor = self.http.post("/frota/saida", data={"client_id": "envio-saida-1", "km": "14840"},
                               files={"foto": ("p.jpg", _jpeg(), "image/jpeg")})
        self.assertEqual(menor.status_code, 400)
        resposta = self.http.post("/frota/saida", data={"client_id": "envio-saida-1", "km": "148410"},
                                  files={"foto": ("p.jpg", _jpeg(), "image/jpeg")})
        self.assertEqual(resposta.status_code, 200, resposta.text)
        uso = self.db.store["frota_usos"]["u-diego_2026-12-15"]
        self.assertEqual((uso["km_fim"], uso["km_rodado"]), (148410, 180))
        self.assertEqual(self.veiculo()["km_atual"], 148410)
        self.assertEqual(self.veiculo()["km_mes"]["2026-12"], {"ini": 148230, "fim": 148410})
        self.assertFalse(self.http.get("/frota/minha").json()["pendencias"]["saida"])

    def test_veiculo_fica_com_o_operador_ate_liberar(self):
        self.entrada()
        self.agora = self.agora + timedelta(days=3)      # nao cai a meia-noite
        self.como(RAFAEL)
        lista = {item["placa"]: item for item in self.http.get("/frota/minha").json()["veiculos"]}
        self.assertTrue(lista["PRE3B59"]["ocupado"])
        self.assertEqual(lista["PRE3B59"]["com"]["nome"], "Diego")
        recusa = self.entrada(envio="envio-rafael-1", km=148300)
        self.assertEqual(recusa.status_code, 409)
        self.assertIn("Diego", recusa.json()["detail"])
        self.como(DIEGO)
        minha = self.http.get("/frota/minha").json()
        self.assertEqual(minha["meu_veiculo"]["placa"], "PRE3B59")
        self.assertTrue(minha["veiculos"][0]["meu"])
        self.assertEqual(self.entrada(envio="envio-diego-2", km=148300).status_code, 200)
        self.assertEqual(self.veiculo()["responsavel"]["dia"], "2026-12-15")
        self.assertEqual(self.http.post("/frota/liberar").json()["liberados"], ["PRE3B59"])
        self.assertIsNone(self.veiculo()["responsavel"])
        self.como(RAFAEL)
        self.assertEqual(self.entrada(envio="envio-rafael-2", km=148310).status_code, 200)
        # Trocar de veiculo solta o anterior; a gestao tambem destrava.
        self.assertEqual(self.entrada(placa="REP7B39", envio="envio-rafael-3", km=50000).status_code, 200)
        self.assertIsNone(self.veiculo()["responsavel"])
        self.assertEqual(self.http.post("/frota/veiculos/REP7B39/liberar").status_code, 403)
        self.como(GESTORA)
        self.assertTrue(self.http.post("/frota/veiculos/REP7B39/liberar").json()["liberado"])
        self.assertEqual(len(self.avisos("u-rafael")), 1)
        self.assertIsNone(self.db.store["frota_veiculos"]["REP7B39"]["responsavel"])

    def test_km_esquecido_continua_pendente_nos_dias_seguintes(self):
        self.entrada()
        self.assertEqual(self.http.get("/frota/minha").json()["atrasadas"], [])
        self.agora = self.agora + timedelta(days=2)
        minha = self.http.get("/frota/minha").json()
        self.assertTrue(minha["pendencias"]["entrada"])
        self.assertEqual(minha["atrasadas"], [{
            "dia": "2026-12-15", "placa": "PRE3B59", "nome": "S10", "tipo": "s10", "km_inicio": 148230}])
        resposta = self.http.post(
            "/frota/saida", data={"client_id": "envio-saida-atrasada", "km": "148300", "dia": "2026-12-15"},
            files={"foto": ("p.jpg", _jpeg(), "image/jpeg")})
        self.assertEqual(resposta.status_code, 200, resposta.text)
        self.assertEqual(self.db.store["frota_usos"]["u-diego_2026-12-15"]["km_fim"], 148300)
        self.assertEqual(self.http.get("/frota/minha").json()["atrasadas"], [])
        # Dia sem veiculo nao vira pendencia; depois do prazo some sozinha.
        self.http.post("/frota/entrada", data={"client_id": "envio-sem-veic-2", "sem_veiculo": "true"})
        self.agora = self.agora + timedelta(days=1)
        self.assertEqual(self.http.get("/frota/minha").json()["atrasadas"], [])

    def test_cinco_fotos_quinzenais_deixam_o_veiculo_em_dia(self):
        self.entrada()
        for posicao, tipo in enumerate(frota.TIPOS_QUINZENAL):
            self.assertEqual(self.http.get("/frota/minha").json()["pendencias"]["quinzenal"], True)
            dados = {"client_id": f"quinzenal-foto-{posicao}", "placa": "PRE3B59", "tipo": tipo,
                     "contexto": "quinzenal", "lote_id": "lote-dezembro-1"}
            if tipo == "painel":
                dados["km"] = "148236"
            resposta = self.http.post("/frota/fotos", data=dados, files={"foto": ("f.jpg", _jpeg(), "image/jpeg")})
            self.assertEqual(resposta.status_code, 200, resposta.text)
        self.assertTrue(resposta.json()["quinzenal_completa"])
        veiculo = self.veiculo()
        self.assertEqual((veiculo["quinzenal_ultimo"], veiculo["km_atual"]), ("2026-12-15", 148236))
        self.assertFalse(self.http.get("/frota/minha").json()["pendencias"]["quinzenal"])
        self.assertEqual(self.avisos("u-ana")[-1]["title"], "Fotos quinzenais recebidas")

    def test_foto_so_para_a_gestao_e_para_quem_enviou(self):
        self.entrada()
        rota = "/frota/fotos/envio-entrada-1-painel"
        self.assertEqual(self.http.get(rota).status_code, 200)
        self.assertEqual(self.http.get(rota + "?mini=true").headers["content-type"], "image/jpeg")
        self.como(RAFAEL)
        self.assertEqual(self.http.get(rota).status_code, 404)
        self.como(GESTORA)
        self.assertEqual(self.http.get(rota).status_code, 200)

    def test_motorista_nao_entra_nas_rotas_da_gestao(self):
        for rota in ("/frota/visao-geral", "/frota/veiculos/PRE3B59", "/frota/custos", "/frota/multas",
                     "/frota/agenda", "/frota/config", "/frota/motoristas", "/frota/relatorios",
                     "/frota/fotos-periodicas", "/frota/manutencao", "/frota/fotos?placa=PRE3B59"):
            self.assertEqual(self.http.get(rota).status_code, 403, rota)


@needs_main
class GestaoTest(_Base):
    def setUp(self):
        super().setUp()
        self.entrada()          # Diego com a S10 PRE3B59, km 148.230
        self.como(GESTORA)

    def test_visao_geral_ordena_por_urgencia(self):
        self.http.put("/frota/veiculos/PRE3B59", json={"ultima_oleo_km": 139000})
        self.http.put("/frota/veiculos/SGR4B54", json={"km_atual": 63880, "ultima_oleo_km": 55500})
        visao = self.http.get("/frota/visao-geral").json()
        self.assertEqual(visao["total"], 10)
        primeiros = [(item["placa"], item["oleo"]["status"]) for item in visao["veiculos"][:2]]
        self.assertEqual(primeiros, [("PRE3B59", "urgente"), ("SGR4B54", "em_breve")])
        self.assertEqual(visao["veiculos"][0]["oleo"]["faltam_km"], 770)
        self.assertEqual(visao["veiculos"][0]["com"]["nome"], "Diego")
        self.assertEqual(visao["contagens"]["manutencao"], 2)
        self.assertEqual(visao["atencao"], 2)
        # Os outros 8 nao tem km nem ultima troca: nao contam como "em dia".
        self.assertEqual((visao["sem_dado"], visao["em_dia"]), (8, 0))

    def test_alertas_para_resolver_depois(self):
        alertas = self.http.get("/frota/visao-geral").json()["alertas"]
        self.assertEqual(alertas[0]["tipo"], "seguro")
        por_placa = {item["placa"]: item["texto"] for item in alertas[1:]}
        self.assertEqual(len(por_placa), 10)   # nenhum CRLV foi enviado ainda
        self.assertIn("em nome de outra pessoa", por_placa["PRE3B59"])
        self.assertIn("exercício 2025", por_placa["PRE3B59"])
        self.assertIn("Em transferência", por_placa["FHH3G21"])
        self.assertIn("Sem CRLV registrado", por_placa["FHH3G21"])
        self.assertNotIn("exercício", por_placa["JKM0I96"])   # CRLV de 2026: em dia
        # Resolvido: a gestao limpa a pendencia e cadastra o seguro.
        self.http.put("/frota/veiculos/PRE3B59", json={"pendencia": "", "crlv_exercicio": "2026"})
        self.http.put("/frota/config", json={"seguro": {"seguradora": "Allianz"}})
        alertas = self.http.get("/frota/visao-geral").json()["alertas"]
        self.assertNotIn("seguro", [item["tipo"] for item in alertas])
        texto = next(item["texto"] for item in alertas if item["placa"] == "PRE3B59")
        self.assertEqual(texto, "Falta enviar o arquivo do CRLV para o motorista ter no celular.")

    def test_editar_veiculo_valida_renavam_e_uf(self):
        self.assertEqual(self.http.put("/frota/veiculos/PRE3B59", json={"renavam": "123"}).status_code, 400)
        self.assertEqual(self.http.put("/frota/veiculos/PRE3B59", json={"uf": "Goias"}).status_code, 400)
        ok = self.http.put("/frota/veiculos/PRE3B59", json={"renavam": "01234567890", "uf": "go",
                                                              "oleo_intervalo_km": 15000})
        self.assertEqual(ok.status_code, 200, ok.text)
        veiculo = self.veiculo()
        self.assertEqual((veiculo["renavam"], veiculo["uf"], veiculo["intervalos"]["oleo_km"]),
                         ("01234567890", "GO", 15000))
        self.assertEqual(self.http.put("/frota/veiculos/XXX0000", json={}).status_code, 404)

    def test_crlv_fica_para_a_gestao_e_para_quem_esta_com_o_veiculo(self):
        self.assertEqual(self.http.get("/frota/veiculos/PRE3B59/crlv").status_code, 404)
        ruim = self.http.post("/frota/veiculos/PRE3B59/crlv", files={"arquivo": ("a.exe", b"MZ...", "x/y")})
        self.assertEqual(ruim.status_code, 400)
        envio = self.http.post("/frota/veiculos/PRE3B59/crlv", data={"exercicio": "2026"},
                               files={"arquivo": ("crlv.pdf", b"%PDF-1.4 teste", "application/pdf")})
        self.assertEqual(envio.status_code, 200, envio.text)
        self.assertEqual(self.avisos("u-diego")[-1]["title"], "Documento atualizado")
        self.como(DIEGO)
        resposta = self.http.get("/frota/veiculos/PRE3B59/crlv")
        self.assertEqual((resposta.status_code, resposta.headers["content-type"]), (200, "application/pdf"))
        self.assertTrue(self.http.get("/frota/minha").json()["veiculo"]["crlv"]["tem"])
        self.como(RAFAEL)
        self.assertEqual(self.http.get("/frota/veiculos/PRE3B59/crlv").status_code, 403)

    def test_manutencao_de_oleo_anda_a_ultima_troca(self):
        resposta = self.http.post("/frota/manutencoes", json={
            "placa": "PRE3B59", "data": "2026-12-10", "tipo": "oleo", "km": 147900, "valor": 420})
        self.assertEqual(resposta.status_code, 200, resposta.text)
        self.assertEqual(self.veiculo()["ultima"]["oleo_km"], 147900)
        detalhe = self.http.get("/frota/veiculos/PRE3B59").json()
        self.assertEqual(detalhe["oleo"]["status"], "em_dia")
        self.assertEqual(detalhe["manutencoes"][0]["descricao"], "Troca de óleo")

    def test_multa_acha_o_condutor_pelo_ponto_e_avisa_o_indicado(self):
        resposta = self.http.post("/frota/multas", json={
            "placa": "PRE3B59", "data_hora": "2026-12-15T14:22", "descricao": "Velocidade até 20% acima",
            "valor": 130.16, "local": "BR-153, km 412"})
        self.assertEqual(resposta.status_code, 200, resposta.text)
        multa = resposta.json()["multa"]
        self.assertEqual([c["user_id"] for c in multa["condutores_ponto"]], ["u-diego"])
        self.assertEqual(multa["status"], "nova")
        self.assertEqual(self.http.get("/frota/visao-geral").json()["contagens"]["multas"], 1)
        indicar = self.http.put(f"/frota/multas/{multa['id']}", json={"condutor_user_id": "u-diego"})
        self.assertEqual(indicar.json()["multa"]["status"], "indicada")
        self.assertEqual(self.avisos("u-diego")[-1]["title"], "Multa: você foi indicado como condutor")
        self.http.put(f"/frota/multas/{multa['id']}", json={"status": "paga"})
        self.assertEqual(self.http.get("/frota/multas").json()["multas"], [])

    def test_agenda_avisa_o_motorista_e_ele_confirma(self):
        criar = self.http.post("/frota/agenda", json={
            "placa": "PRE3B59", "quando": "2026-12-16T08:00", "tipo": "oleo", "oficina": ""})
        self.assertEqual(criar.status_code, 200, criar.text)
        agendamento = criar.json()["agendamento"]
        self.assertEqual((agendamento["motorista_user_id"], agendamento["status"]), ("u-diego", "aguardando"))
        self.assertEqual(self.avisos("u-diego")[-1]["title"], "Oficina agendada")
        self.como(RAFAEL)
        self.assertEqual(self.http.post(f"/frota/agenda/{agendamento['id']}/resposta",
                                        json={"confirmar": True}).status_code, 404)
        self.como(DIEGO)
        self.assertEqual(len(self.http.get("/frota/minha").json()["agenda"]), 1)
        self.assertEqual(self.http.post(f"/frota/agenda/{agendamento['id']}/resposta",
                                        json={"confirmar": True}).status_code, 200)
        self.assertIn("confirmou", self.avisos("u-ana")[-1]["body"])
        self.como(GESTORA)
        feito = self.http.put(f"/frota/agenda/{agendamento['id']}", json={"status": "feito", "km": 148300,
                                                                          "valor": 380})
        self.assertEqual(feito.status_code, 200, feito.text)
        self.assertEqual(self.http.get("/frota/agenda").json()["agenda"], [])
        self.assertEqual(self.veiculo()["ultima"]["oleo_km"], 148300)

    def test_custo_por_km_e_relatorio_do_mes(self):
        self.como(DIEGO)
        self.http.post("/frota/saida", data={"client_id": "envio-saida-9", "km": "149230"},
                       files={"foto": ("p.jpg", _jpeg(), "image/jpeg")})
        self.como(GESTORA)
        self.http.post("/frota/abastecimentos", json={"placa": "PRE3B59", "data": "2026-12-12", "litros": 61.6,
                                                       "valor": 800, "odometro": 148230})
        self.http.post("/frota/manutencoes", json={"placa": "PRE3B59", "data": "2026-12-03", "tipo": "freios",
                                                    "valor": 200})
        custos = self.http.get("/frota/custos?mes=2026-12").json()
        linha = custos["veiculos"][0]
        self.assertEqual((linha["placa"], linha["km"], linha["total"], linha["custo_km"]),
                         ("PRE3B59", 1000, 1000.0, 1.0))
        self.assertEqual(custos["custo_medio_km"], 1.0)
        self.assertEqual(custos["percentuais"], {"combustivel": 80, "manutencao": 20, "multas": 0})

        gerar = self.http.post("/frota/relatorios/2026-12/gerar")
        self.assertEqual(gerar.status_code, 200, gerar.text)
        relatorio = gerar.json()["relatorio"]
        self.assertEqual(relatorio["resumo"]["gasto_total"], 1000.0)
        self.assertEqual(relatorio["envio"], "não solicitado")
        pdf = self.http.get("/frota/relatorios/2026-12/pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertEqual(self.http.post("/frota/relatorios/2027-01/gerar").status_code, 400)

    def test_relatorio_sem_destinatario_nao_envia(self):
        resumo = frota.resumo_do_mes(self.db, "2026-12")
        self.assertEqual(frota.enviar_relatorio_por_email("2026-12", resumo, []), "sem destinatários cadastrados")
        with mock.patch.object(main, "MAIL_PASSWORD", ""):
            self.assertEqual(frota.enviar_relatorio_por_email("2026-12", resumo, ["a@b.com"]),
                             "e-mail do servidor não configurado")

    def test_config_guarda_seguro_emails_e_oficinas(self):
        self.assertEqual(self.http.put("/frota/config", json={"relatorio_emails": ["sem-arroba"]}).status_code, 400)
        salvo = self.http.put("/frota/config", json={
            "seguro": {"seguradora": "Seguradora X", "assistencia_24h": "0800 000 0000", "campo_estranho": "x"},
            "relatorio_emails": ["Diretoria@Exemplo.com ", "diretoria@exemplo.com"],
            "oficinas": [{"nome": "Oficina Y", "endereco": "Rua 1"}, {"nome": ""}],
        })
        self.assertEqual(salvo.status_code, 200, salvo.text)
        config = self.http.get("/frota/config").json()
        self.assertEqual(config["relatorio_emails"], ["diretoria@exemplo.com"])
        self.assertEqual(config["seguro"]["seguradora"], "Seguradora X")
        self.assertNotIn("campo_estranho", config["seguro"])
        self.assertEqual([item["nome"] for item in config["oficinas"]], ["Oficina Y"])
        self.como(DIEGO)
        self.assertEqual(self.http.get("/frota/minha").json()["seguro"]["assistencia_24h"], "0800 000 0000")

    def test_motoristas_marcar_e_desmarcar(self):
        pessoas = {item["nome"]: item["motorista"] for item in self.http.get("/frota/motoristas").json()["pessoas"]}
        self.assertEqual(pessoas, {"Ana Gestora": True, "Diego Souza": True, "Rafael Lima": True, "Yan Alves": False})
        self.assertEqual(self.http.put("/frota/motoristas/u-yan", json={"motorista": True}).status_code, 200)
        self.assertTrue(self.db.store["users"]["u-yan"]["frota_motorista"])


@needs_main
class IntegracaoTest(_Base):
    CHAVE = {"X-Frota-Secret": "chave-de-teste"}

    def test_sem_chave_configurada_fica_desligada(self):
        with mock.patch.object(frota, "FROTA_API_SECRET", ""):
            resposta = self.http.post("/internal/frota/abastecimentos", json={"abastecimentos": []})
        self.assertEqual(resposta.status_code, 503)

    def test_chave_errada_recusa(self):
        with mock.patch.object(frota, "FROTA_API_SECRET", "chave-de-teste"):
            resposta = self.http.post("/internal/frota/multas", json={"multas": []},
                                      headers={"X-Frota-Secret": "outra"})
        self.assertEqual(resposta.status_code, 401)

    def test_notas_entram_sem_duplicar_e_atualizam_o_resumo(self):
        self.http.get("/frota/minha")  # cria o cadastro dos veiculos
        lote = {"abastecimentos": [
            {"id": "nota-000123", "placa": "PRE-3B59", "data": "2026-12-12", "litros": 61.6, "valor": 393.62,
             "odometro": 148230, "posto": "Posto Rota do Pequi"},
            {"placa": "ZZZ9Z99", "data": "2026-12-12", "litros": 10, "valor": 50},
        ]}
        with mock.patch.object(frota, "FROTA_API_SECRET", "chave-de-teste"):
            primeira = self.http.post("/internal/frota/abastecimentos", json=lote, headers=self.CHAVE).json()
            segunda = self.http.post("/internal/frota/abastecimentos", json=lote, headers=self.CHAVE).json()
        self.assertEqual(primeira["aceitos"], [{"id": "ab-nota-000123", "novo": True}])
        self.assertEqual(primeira["recusados"][0]["posicao"], 1)
        self.assertEqual(segunda["aceitos"], [{"id": "ab-nota-000123", "novo": False}])
        self.assertEqual(len(self.db.store["frota_abastecimentos"]), 1)
        veiculo = self.veiculo()
        self.assertEqual(veiculo["km_atual"], 148230)
        self.assertEqual(veiculo["ultimo_abastecimento"]["litros"], 61.6)

    def test_sne_lanca_multa_e_avisa_quando_a_sessao_cai(self):
        self.entrada()
        with mock.patch.object(frota, "FROTA_API_SECRET", "chave-de-teste"):
            resposta = self.http.post("/internal/frota/multas", headers=self.CHAVE, json={"multas": [{
                "placa": "PRE3B59", "data_hora": "2026-12-15T09:41", "descricao": "Avançar o sinal vermelho",
                "valor": 293.47, "auto": "E012345678"}]})
            self.assertEqual(resposta.status_code, 200, resposta.text)
            self.assertEqual(self.db.store["frota_multas"]["mu-E012345678"]["origem"], "sne")
            self.assertTrue(self.db.store["frota_config"]["sne"]["sessao_ok"])
            antes = len(self.avisos("u-ana"))
            for _ in range(2):
                self.http.post("/internal/frota/sne/status", headers=self.CHAVE,
                               json={"sessao_ok": False, "detalhe": "certificado recusado"})
        caiu = [aviso for aviso in self.avisos("u-ana")[antes:] if aviso["type"] == "frota_sne"]
        self.assertEqual(len(caiu), 1)  # avisa na queda, nao a cada verificacao


@needs_main
class JobsTest(_Base):
    def test_lembrete_do_dia_sai_uma_vez(self):
        self.entrada()
        self.db.store["frota_veiculos"]["PRE3B59"].update({"quinzenal_ultimo": "2026-11-20",
                                                           "ultima": {"oleo_km": 138400}})
        primeiro = frota.enviar_lembretes_do_dia(self.db, HOJE)
        self.assertTrue(primeiro["enviado"])
        self.assertEqual(self.avisos("u-diego")[-1]["title"], "Fotos quinzenais pendentes")
        resumo = self.avisos("u-ana")[-1]
        self.assertIn("Troca de óleo: S10 PRE3B59", resumo["body"])
        self.assertIn("Fotos atrasadas: S10 PRE3B59", resumo["body"])
        quantos = len(self.db.store["user_notifications"])
        self.assertFalse(frota.enviar_lembretes_do_dia(self.db, HOJE)["enviado"])
        self.assertEqual(len(self.db.store["user_notifications"]), quantos)

    def test_relatorio_do_mes_anterior_sai_uma_vez(self):
        self.assertIsNone(frota.gerar_relatorio_pendente(self.db, HOJE))  # sem frota cadastrada: nada
        self.http.get("/frota/minha")
        # Sem nada salvo vale o e-mail padrao; a gestao pode esvaziar a lista.
        self.assertEqual(frota._config(self.db)["relatorio_emails"], ["vmacprocessamento@gmail.com"])
        self.db.collection("frota_config").document("geral").set({"relatorio_emails": []})
        relatorio = frota.gerar_relatorio_pendente(self.db, HOJE)
        self.assertEqual(relatorio["mes"], "2026-11")
        self.assertEqual(relatorio["envio"], "sem destinatários cadastrados")
        self.assertTrue(os.path.isfile(os.path.join(self.pasta, "relatorios", "frota-2026-11.pdf")))
        self.assertIsNone(frota.gerar_relatorio_pendente(self.db, HOJE))

    def test_backup_incremental_leva_as_colecoes_da_frota(self):
        for colecao in ("frota_usos", "frota_checklists", "frota_fotos", "frota_abastecimentos",
                        "frota_manutencoes", "frota_multas", "frota_agenda"):
            self.assertIn(colecao, main._GROWING_COLLECTIONS)


if __name__ == "__main__":
    unittest.main()
