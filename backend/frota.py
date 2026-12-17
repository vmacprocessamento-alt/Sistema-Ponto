"""Aba Frota (15/12/2026): veiculos da empresa dentro do app do ponto.

Tudo passa pelo backend (Admin SDK): o app nao le as colecoes frota_* direto,
entao o firestore.rules nao muda (o fim dele ja nega o que nao esta listado).

- Fotos e documentos ficam no disco do VPS (backend/data/frota/, o mesmo bind
  mount dos backups); no Firestore vai so o registro (frota_fotos).
- Um documento por placa (frota_veiculos) guarda o resumo que as telas usam:
  km atual, quem esta com o veiculo hoje, ultima troca de oleo, fotos
  quinzenais. As telas nao leem o historico inteiro (cota do plano Spark).
- Consultas so com filtros de igualdade: nao pedem indice composto.
- O sistema de notas (abastecimentos e manutencoes) e o robo do SNE (multas)
  entram por /internal/frota/..., com chave propria (FROTA_API_SECRET).

O main.py inclui o `router` no fim do arquivo. Este modulo so importa o main
na hora da chamada (`_core()`), para nao haver importacao circular.
"""
import io
import os
import re
import hmac
import logging
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

logger = logging.getLogger("frota")

router = APIRouter()
_bearer = HTTPBearer(auto_error=True)


def _core():
    """O main.py ja carregado (auth, Firestore, avisos, e-mail)."""
    import main
    return main


# --- CONFIGURACAO ---

# Pasta das fotos e documentos. No container, /app/data e o bind mount de
# backend/data (fora do Git, junto com os backups).
FROTA_DIR = os.getenv("FROTA_DATA_DIR", "/app/data/frota")
# Chave do sistema de notas e do robo do SNE. Vazia = integracao desligada.
FROTA_API_SECRET = os.getenv("FROTA_API_SECRET", "").strip()

OLEO_INTERVALO_PADRAO_KM = 10000
QUINZENAL_DIAS = 15
FOTO_MAX_BYTES = 10 * 1024 * 1024       # o nginx aceita ate 11 MB
FOTO_LADO_MAIOR = 1600
MINIATURA_LADO = 320
DOCUMENTO_MAX_BYTES = 10 * 1024 * 1024
KM_MAXIMO = 2_000_000
KM_LEITURAS_GUARDADAS = 60
# Faixas da troca de oleo (km que faltam).
OLEO_URGENTE_KM = 1000
OLEO_EM_BREVE_KM = 2500
# Hora (Brasilia) dos lembretes do dia e intervalo do job.
LEMBRETE_HORA = 8
JOB_INTERVALO_SEGUNDOS = 1800

TIPOS_QUINZENAL = ("painel", "pneu_de", "pneu_dd", "pneu_te", "pneu_td")
TIPOS_FOTO = set(TIPOS_QUINZENAL) | {"problema", "comprovante", "outro"}
CONTEXTOS_FOTO = {"entrada", "saida", "quinzenal", "avulsa"}
NOMES_FOTO = {
    "painel": "Painel (km)",
    "pneu_de": "Dianteiro esquerdo",
    "pneu_dd": "Dianteiro direito",
    "pneu_te": "Traseiro esquerdo",
    "pneu_td": "Traseiro direito",
    "problema": "Problema apontado",
    "comprovante": "Comprovante",
    "outro": "Outra",
}
TIPOS_MANUTENCAO = {"oleo", "pneus", "revisao", "freios", "correia", "outro"}
NOMES_MANUTENCAO = {
    "oleo": "Troca de óleo",
    "pneus": "Pneus",
    "revisao": "Revisão geral",
    "freios": "Freios",
    "correia": "Correia",
    "outro": "Outro serviço",
}
STATUS_AGENDA = {"aguardando", "confirmado", "nao_pode", "feito", "cancelado"}
STATUS_MULTA = {"nova", "indicada", "paga", "recurso", "cancelada"}

# Decisao de 15/12/2026: motorista e todo colaborador ativo do Ponto, menos
# estes (pelo primeiro nome). O cadastro de cada pessoa pode dizer o contrario
# (users.frota_motorista true/false), pela tela Motoristas da Frota.
# 16/12/2026: pode haver outro Rodrigo; quem nao dirige e o Rodrigo Rodrigues.
# Cada item vale para o nome inteiro ou para o comeco dele.
NAO_MOTORISTAS_PADRAO = ("yan", "caua", "rodrigo rodrigues")

# Os 10 veiculos ativos de frota/lista-veiculos-frota.md (14/12/2026). As 3
# carretinhas ficam fora da aba. Entram sozinhos na primeira abertura da aba,
# so quando a colecao esta vazia; depois vale o que a gestao editar.
# RENAVAM, UF e exercicio: dos CRLV-e da pasta "Frota VMac" do Drive
# (16/12/2026). A Saveiro FHH3G21 ainda so tem a ATPV-e (GO, em transferencia).
VEICULOS_PADRAO = [
    {"placa": "OVN5J98", "nome": "Hilux", "modelo": "Toyota Hilux", "tipo": "hilux",
     "renavam": "00600515249", "uf": "DF", "crlv_exercicio": "2025"},
    {"placa": "OMU7H82", "nome": "Hilux", "modelo": "Toyota Hilux", "tipo": "hilux",
     "renavam": "00496262807", "uf": "DF", "crlv_exercicio": "2024"},
    {"placa": "REP7B39", "nome": "S10", "modelo": "Chevrolet S10", "tipo": "s10",
     "renavam": "01274108702", "uf": "DF", "crlv_exercicio": "2025"},
    {"placa": "PRE3B59", "nome": "S10", "modelo": "Chevrolet S10", "tipo": "s10",
     "renavam": "01194736170", "uf": "DF", "crlv_exercicio": "2025",
     "pendencia": "O documento achado no Drive está em nome de outra pessoa (Janderson Rodrigues da Silva). "
                  "Conferir a transferência para a empresa."},
    {"placa": "OVN1505", "nome": "Etios", "modelo": "Toyota Etios hatch", "tipo": "etios",
     "renavam": "00595565220", "uf": "DF", "crlv_exercicio": "2025"},
    {"placa": "JKM0I96", "nome": "Etios", "modelo": "Toyota Etios hatch", "tipo": "etios",
     "renavam": "00565023764", "uf": "DF", "crlv_exercicio": "2026"},
    {"placa": "RBT2E25", "nome": "Saveiro", "modelo": "VW Saveiro", "tipo": "saveiro",
     "renavam": "01240648399", "uf": "DF", "crlv_exercicio": "2025"},
    {"placa": "FHH3G21", "nome": "Saveiro", "modelo": "VW Saveiro", "tipo": "saveiro",
     "renavam": "01410513286", "uf": "GO",
     "pendencia": "Em transferência para a VMac: só existe a ATPV-e de 15/10/2026 (GO). "
                  "Falta o CRLV no nome da empresa."},
    {"placa": "CQA6B42", "nome": "Caminhão F14K", "modelo": "Ford F-14000 (caçamba)", "tipo": "caminhao",
     "renavam": "00759370613", "uf": "DF", "crlv_exercicio": "2026"},
    {"placa": "SGR4B54", "nome": "Fiat Scudo", "modelo": "Fiat Scudo VDRod", "tipo": "scudo",
     "renavam": "01339505263", "uf": "DF", "crlv_exercicio": "2025"},
]
TIPOS_VEICULO = {"hilux", "s10", "etios", "saveiro", "caminhao", "scudo", "outro"}

# Campos que o Rodrigo ainda vai fornecer (frota/pendencias.md): ficam vazios.
CONFIG_PADRAO = {
    "seguro": {
        "seguradora": "",
        "apolice": "",
        "vigencia": "",
        "assistencia_24h": "",
        "sinistro": "",
        "corretor_nome": "",
        "corretor_telefone": "",
    },
    # Definido pelo Rodrigo em 16/12/2026; muda em Frota > Relatorio mensal.
    "relatorio_emails": ["vmacprocessamento@gmail.com"],
    "oficinas": [],
}

_PLACA_RE = re.compile(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}")
_ID_CLIENTE_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
_DIA_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_MES_RE = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
          "agosto", "setembro", "outubro", "novembro", "dezembro"]


# --- AUTENTICACAO ---

async def usuario_autenticado(token: HTTPAuthorizationCredentials = Depends(_bearer)):
    """A mesma sessao do resto do app (senha propria ja criada)."""
    return await _core().require_authenticated_user(token)


def e_gestor(user: dict) -> bool:
    return user.get("role") in ("admin", "manager")


async def gestor(user=Depends(usuario_autenticado)):
    if not e_gestor(user):
        raise HTTPException(status_code=403, detail="Só a gestão acessa esta parte da Frota.")
    return user


def _exige_chave_interna(request: Request) -> None:
    if not FROTA_API_SECRET:
        raise HTTPException(
            status_code=503,
            detail="Integração da Frota desligada (defina FROTA_API_SECRET no backend).",
        )
    enviada = (request.headers.get("x-frota-secret") or "").strip()
    if not hmac.compare_digest(enviada.encode(), FROTA_API_SECRET.encode()):
        raise HTTPException(status_code=401, detail="Chave da Frota inválida.")


def _sem_acento(texto: str) -> str:
    base = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(ch for ch in base if not unicodedata.combining(ch)).lower().strip()


def e_motorista(user: dict) -> bool:
    """Usa veiculo da frota? O cadastro manda; sem marca, vale a regra geral."""
    if user.get("disabled") is True:
        return False
    marca = user.get("frota_motorista")
    if isinstance(marca, bool):
        return marca
    nome = " ".join(_sem_acento(user.get("name")).split())
    return not any(nome == item or nome.startswith(item + " ") for item in NAO_MOTORISTAS_PADRAO)


def _primeiro_nome(nome) -> str:
    return (str(nome or "").split() or ["?"])[0]


# --- UTILITARIOS ---

def _hoje() -> date:
    return _core()._local_now().date()


def _agora_iso() -> str:
    return _core()._local_now().replace(tzinfo=None).isoformat(timespec="seconds")


def _carimbo():
    return _core().firestore.SERVER_TIMESTAMP


def _placa(valor) -> str:
    placa = re.sub(r"[^A-Za-z0-9]", "", str(valor or "")).upper()
    if not _PLACA_RE.fullmatch(placa):
        raise HTTPException(status_code=400, detail="Placa inválida.")
    return placa


def _id_cliente(valor) -> str:
    texto = str(valor or "").strip()
    if not _ID_CLIENTE_RE.fullmatch(texto):
        raise HTTPException(status_code=400, detail="Identificador do envio inválido.")
    return texto


def _dia(valor, nome: str = "data") -> date:
    texto = str(valor or "").strip()[:10]
    if not _DIA_RE.fullmatch(texto):
        raise HTTPException(status_code=400, detail=f"{nome} inválida (use AAAA-MM-DD).")
    try:
        return date.fromisoformat(texto)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"{nome} inválida.") from exc


def _mes(valor: Optional[str]) -> str:
    texto = str(valor or "").strip() or _hoje().strftime("%Y-%m")
    if not _MES_RE.fullmatch(texto):
        raise HTTPException(status_code=400, detail="Mês inválido (use AAAA-MM).")
    return texto


def _mes_anterior(mes: str) -> str:
    ano, numero = int(mes[:4]), int(mes[5:7])
    return f"{ano - 1}-12" if numero == 1 else f"{ano}-{numero - 1:02d}"


def _nome_mes(mes: str) -> str:
    return f"{_MESES[int(mes[5:7]) - 1]} de {mes[:4]}"


def _km(valor, obrigatorio: bool = True) -> Optional[int]:
    if valor is None or str(valor).strip() == "":
        if obrigatorio:
            raise HTTPException(status_code=400, detail="Informe o km do painel.")
        return None
    try:
        km = int(float(str(valor).replace(".", "").replace(",", ".")))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Km inválido.") from exc
    if km <= 0 or km > KM_MAXIMO:
        raise HTTPException(status_code=400, detail="Km inválido.")
    return km


def _numero(valor, nome: str, obrigatorio: bool = False) -> Optional[float]:
    if valor is None or str(valor).strip() == "":
        if obrigatorio:
            raise HTTPException(status_code=400, detail=f"Informe {nome}.")
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"{nome} inválido.") from exc
    if numero < 0 or numero > 10_000_000:
        raise HTTPException(status_code=400, detail=f"{nome} inválido.")
    return round(numero, 3)


def _texto(valor, limite: int = 200) -> str:
    return " ".join(str(valor or "").split())[:limite]


def _limpo(dados: Optional[dict]) -> dict:
    """Documento do Firestore pronto para virar JSON."""
    saida = {}
    for chave, valor in (dados or {}).items():
        if isinstance(valor, (datetime, date)):
            saida[chave] = valor.isoformat()
        elif isinstance(valor, (str, int, float, bool, list, dict)) or valor is None:
            saida[chave] = valor
        # Marcador SERVER_TIMESTAMP (documento recem-gravado): fica de fora.
    return saida


def _doc(snapshot) -> dict:
    return {"id": snapshot.id, **_limpo(snapshot.to_dict())}


def _reais(valor: float) -> str:
    inteiro, centavos = f"{valor:,.2f}".split(".")
    return f"R$ {inteiro.replace(',', '.')},{centavos}"


def _milhar(valor) -> str:
    return f"{int(valor):,}".replace(",", ".")


def _data_br(dia) -> str:
    texto = str(dia or "")[:10]
    return f"{texto[8:10]}/{texto[5:7]}" if _DIA_RE.fullmatch(texto) else ""


# --- VEICULOS ---

def _veiculo_novo(base: dict) -> dict:
    return {
        "placa": base["placa"],
        "nome": base.get("nome") or base["placa"],
        "modelo": base.get("modelo") or "",
        "tipo": base.get("tipo") if base.get("tipo") in TIPOS_VEICULO else "outro",
        "ativo": True,
        "km_atual": None,
        "km_atualizado_em": None,
        "km_leituras": [],
        "km_mes": {},
        # Pendencia de documento anotada para resolver depois (vira alerta na
        # aba Frota ate a gestao marcar como resolvida).
        "pendencia": base.get("pendencia") or "",
        "renavam": base.get("renavam") or "",
        "uf": base.get("uf") or "",
        # O arquivo do CRLV e enviado pela gestao, na ficha do veiculo.
        "crlv": {"exercicio": base["crlv_exercicio"]} if base.get("crlv_exercicio") else None,
        "intervalos": {
            "oleo_km": OLEO_INTERVALO_PADRAO_KM,
            "pneus_km": None,
            "revisao_km": None,
            "correia_km": None,
        },
        "ultima": {"oleo_km": None, "pneus_km": None, "revisao_km": None, "correia_km": None},
        "motorista_hoje": None,
        "responsavel": None,
        "ultimos_motoristas": {},
        "quinzenal_ultimo": None,
        "quinzenal_lote": None,
        "ultimo_abastecimento": None,
        "created_at": _carimbo(),
        "updated_at": _carimbo(),
    }


def _veiculos(db, so_ativos: bool = True) -> List[dict]:
    """Todos os veiculos (um documento por placa). Colecao vazia: cria os 10
    do cadastro da empresa."""
    lista = [{"id": item.id, **(item.to_dict() or {})} for item in db.collection("frota_veiculos").stream()]
    if not lista:
        for base in VEICULOS_PADRAO:
            novo = _veiculo_novo(base)
            try:
                db.collection("frota_veiculos").document(base["placa"]).create(novo)
            except _core().AlreadyExists:
                pass
            lista.append({"id": base["placa"], **novo})
    if so_ativos:
        lista = [item for item in lista if item.get("ativo") is not False]
    return sorted(lista, key=lambda item: (str(item.get("nome") or ""), str(item.get("placa") or "")))


def _veiculo(db, placa: str) -> dict:
    snapshot = db.collection("frota_veiculos").document(placa).get()
    if not snapshot.exists:
        # Primeira chamada da frota pode ser uma gravacao (integracao das
        # notas antes de alguem abrir a aba): garante o cadastro inicial.
        for item in _veiculos(db, so_ativos=False):
            if item["placa"] == placa:
                return item
        raise HTTPException(status_code=404, detail="Veículo não encontrado.")
    return {"id": placa, **(snapshot.to_dict() or {})}


def _config(db) -> dict:
    snapshot = db.collection("frota_config").document("geral").get()
    salvo = (snapshot.to_dict() or {}) if snapshot.exists else {}
    return {
        "seguro": {**CONFIG_PADRAO["seguro"], **(salvo.get("seguro") or {})},
        # Lista salva pela gestao vale mesmo vazia; sem nada salvo, o padrao.
        "relatorio_emails": list(salvo["relatorio_emails"] if isinstance(salvo.get("relatorio_emails"), list)
                                 else CONFIG_PADRAO["relatorio_emails"]),
        "oficinas": list(salvo.get("oficinas") or []),
    }


def situacao_oleo(veiculo: dict) -> dict:
    """Quanto falta para a troca de oleo e a faixa (em_dia, em_breve, urgente,
    vencida, sem_dado)."""
    intervalo = (veiculo.get("intervalos") or {}).get("oleo_km") or OLEO_INTERVALO_PADRAO_KM
    ultima = (veiculo.get("ultima") or {}).get("oleo_km")
    # Sem registro da ultima troca (16/12/2026: nao ha nota confiavel por
    # veiculo), a contagem comeca do zero no primeiro km registrado no app.
    do_zero = not ultima and bool(veiculo.get("oleo_base_km"))
    if do_zero:
        ultima = veiculo["oleo_base_km"]
    km = veiculo.get("km_atual")
    if not ultima or not km:
        return {"status": "sem_dado", "faltam_km": None, "intervalo_km": intervalo,
                "ultima_km": ultima, "proxima_km": None, "do_zero": False}
    faltam = int(ultima + intervalo - km)
    if faltam <= 0:
        status = "vencida"
    elif faltam <= OLEO_URGENTE_KM:
        status = "urgente"
    elif faltam <= OLEO_EM_BREVE_KM:
        status = "em_breve"
    else:
        status = "em_dia"
    return {"status": status, "faltam_km": faltam, "intervalo_km": intervalo,
            "ultima_km": None if do_zero else ultima, "proxima_km": int(ultima + intervalo),
            "do_zero": do_zero, "base_km": ultima}


def ritmo_km_dia(veiculo: dict, hoje: date, janela_dias: int = 28) -> Optional[float]:
    """Km por dia nas ultimas semanas, pelas leituras do painel e das notas.
    None sem leituras bastantes (menos de 2, ou com menos de 3 dias entre elas)."""
    inicio = (hoje - timedelta(days=janela_dias)).isoformat()
    leituras = sorted(
        (item for item in (veiculo.get("km_leituras") or [])
         if isinstance(item, dict) and item.get("dia") and item.get("km") and item["dia"] >= inicio),
        key=lambda item: (item["dia"], item["km"]),
    )
    if len(leituras) < 2:
        return None
    primeira, ultima = leituras[0], leituras[-1]
    dias = (date.fromisoformat(ultima["dia"]) - date.fromisoformat(primeira["dia"])).days
    rodado = ultima["km"] - primeira["km"]
    if dias < 3 or rodado <= 0:
        return None
    return rodado / dias


def previsao_oleo(veiculo: dict, hoje: date) -> Optional[dict]:
    """Previsao simples (sem servico pago): km que faltam / ritmo recente."""
    oleo = situacao_oleo(veiculo)
    ritmo = ritmo_km_dia(veiculo, hoje)
    if oleo["faltam_km"] is None or ritmo is None:
        return None
    dias = max(0, round(oleo["faltam_km"] / ritmo))
    return {"dias": dias, "data": (hoje + timedelta(days=dias)).isoformat(), "km_dia": round(ritmo)}


def situacao_quinzenal(veiculo: dict, hoje: date) -> dict:
    """Fotos a cada 15 dias (painel e 4 pneus): em_dia, vence_hoje, atrasada
    ou nunca."""
    ultimo = str(veiculo.get("quinzenal_ultimo") or "")[:10]
    if not _DIA_RE.fullmatch(ultimo):
        return {"status": "nunca", "ultimo": None, "vence_em": None, "dias_atraso": None}
    vence = date.fromisoformat(ultimo) + timedelta(days=QUINZENAL_DIAS)
    atraso = (hoje - vence).days
    status = "em_dia" if atraso < 0 else "vence_hoje" if atraso == 0 else "atrasada"
    return {"status": status, "ultimo": ultimo, "vence_em": vence.isoformat(),
            "dias_atraso": max(0, atraso)}


def _responsavel(veiculo: dict) -> Optional[dict]:
    """Quem esta com o veiculo ate liberar (17/12/2026): a escolha nao cai
    mais a meia-noite, e ninguem mais escolhe o veiculo enquanto isso."""
    atual = veiculo.get("responsavel")
    return atual if isinstance(atual, dict) and atual.get("user_id") else None


def _com_hoje(veiculo: dict, hoje: date) -> Optional[dict]:
    fixo = _responsavel(veiculo)
    if fixo:
        dia = str(fixo.get("dia") or "")
        return {"user_id": fixo["user_id"], "nome": fixo.get("nome"),
                "desde": f"{dia[8:10]}/{dia[5:7]}" if len(dia) >= 10 else "", "fixo": True}
    atual = veiculo.get("motorista_hoje")
    if isinstance(atual, dict) and atual.get("dia") == hoje.isoformat():
        return {"user_id": atual.get("user_id"), "nome": atual.get("nome"), "desde": atual.get("desde")}
    return None


def alertas_do_veiculo(veiculo: dict, hoje: date) -> List[str]:
    """Pendencias de documento do veiculo, para a gestao resolver depois."""
    alertas = []
    if veiculo.get("pendencia"):
        alertas.append(str(veiculo["pendencia"]))
    crlv = veiculo.get("crlv") if isinstance(veiculo.get("crlv"), dict) else {}
    exercicio = str(crlv.get("exercicio") or "")
    if not exercicio.isdigit():
        alertas.append("Sem CRLV registrado.")
    elif int(exercicio) < hoje.year:
        alertas.append(f"O último CRLV é do exercício {exercicio}: conferir o licenciamento de {hoje.year}.")
    if not crlv.get("arquivo"):
        alertas.append("Falta enviar o arquivo do CRLV para o motorista ter no celular.")
    return alertas


def alertas_da_frota(db, veiculos: List[dict], hoje: date) -> List[dict]:
    """Lista "para resolver depois" da aba Frota (16/12/2026): seguro ainda
    nao definido e documentos pendentes de cada veiculo."""
    alertas = []
    if not _config(db)["seguro"].get("seguradora"):
        alertas.append({
            "tipo": "seguro", "placa": None, "titulo": "Seguro a definir",
            "texto": "Falta confirmar qual seguro está valendo e cadastrar os telefones de assistência e sinistro. "
                     "No Drive há documentos da Allianz (2026 a 2027) e da SURA.",
        })
    for veiculo in veiculos:
        itens = alertas_do_veiculo(veiculo, hoje)
        if itens:
            alertas.append({"tipo": "documento", "placa": veiculo["placa"], "titulo": _rotulo(veiculo),
                            "texto": " ".join(itens)})
    return alertas


_ORDEM_URGENCIA = {"vencida": 0, "urgente": 1, "em_breve": 2, "sem_dado": 3, "em_dia": 4}


def _resumo_veiculo(veiculo: dict, hoje: date) -> dict:
    oleo = situacao_oleo(veiculo)
    return {
        "placa": veiculo.get("placa") or veiculo.get("id"),
        "nome": veiculo.get("nome"),
        "modelo": veiculo.get("modelo"),
        "tipo": veiculo.get("tipo"),
        "ativo": veiculo.get("ativo") is not False,
        "km_atual": veiculo.get("km_atual"),
        "km_atualizado_em": veiculo.get("km_atualizado_em"),
        "com": _com_hoje(veiculo, hoje),
        "oleo": oleo,
        "previsao_oleo": previsao_oleo(veiculo, hoje),
        "quinzenal": situacao_quinzenal(veiculo, hoje),
        "ultimo_abastecimento": veiculo.get("ultimo_abastecimento"),
    }


def _registrar_km(veiculo: dict, km: int, dia: date, fonte: str) -> dict:
    """Campos do veiculo que mudam com uma leitura de km. Leitura menor que o
    km atual fica no historico marcada (regrediu) e nao baixa o km atual: quem
    digitou errado nao bagunca a previsao da troca de oleo."""
    atual = veiculo.get("km_atual") or 0
    regrediu = km < atual
    leituras = [item for item in (veiculo.get("km_leituras") or []) if isinstance(item, dict)]
    leituras.append({"dia": dia.isoformat(), "km": km, "fonte": fonte, **({"regrediu": True} if regrediu else {})})
    campos: Dict[str, Any] = {
        "km_leituras": leituras[-KM_LEITURAS_GUARDADAS:],
        "updated_at": _carimbo(),
    }
    if not regrediu:
        campos["km_atual"] = km
        campos["km_atualizado_em"] = dia.isoformat()
        if not veiculo.get("oleo_base_km"):
            campos["oleo_base_km"] = km
        meses = dict(veiculo.get("km_mes") or {})
        mes = dia.strftime("%Y-%m")
        faixa = dict(meses.get(mes) or {})
        faixa["ini"] = min(faixa.get("ini") or km, km)
        faixa["fim"] = max(faixa.get("fim") or km, km)
        meses[mes] = faixa
        # So os ultimos 18 meses: o documento nao cresce para sempre.
        campos["km_mes"] = {chave: meses[chave] for chave in sorted(meses)[-18:]}
    return campos


def _gestores(db) -> List[str]:
    ids = []
    for papel in ("admin", "manager"):
        for item in db.collection("users").where("role", "==", papel).stream():
            if (item.to_dict() or {}).get("disabled") is not True:
                ids.append(item.id)
    return ids


def _avisar(db, user_ids, titulo: str, corpo: str, tipo: str, referencia: str, tela: str = "frota") -> None:
    """Sino do app + push, como os outros avisos do Ponto. Falha no aviso nao
    derruba o que a pessoa acabou de registrar."""
    core = _core()
    for user_id in dict.fromkeys(uid for uid in user_ids if uid):
        try:
            core._create_user_notification(db, user_id, titulo, corpo, tipo, referencia)
            core._send_user_push(user_id, titulo, corpo, {"type": tipo, "url": f"/?tela={tela}"})
        except Exception as exc:  # noqa: BLE001
            logger.warning("Aviso da frota nao enviado a %s: %s", user_id, exc)


def _rotulo(veiculo: dict) -> str:
    return f"{veiculo.get('nome') or ''} {veiculo.get('placa') or veiculo.get('id') or ''}".strip()


# --- ARQUIVOS NO DISCO ---

def _caminho(relativo: str) -> str:
    """Caminho absoluto dentro de FROTA_DIR (recusa qualquer saida da pasta)."""
    base = os.path.realpath(FROTA_DIR)
    destino = os.path.realpath(os.path.join(base, relativo))
    if destino != base and not destino.startswith(base + os.sep):
        raise HTTPException(status_code=400, detail="Caminho inválido.")
    return destino


def ler_km_da_foto(caminho: str) -> Optional[int]:
    """Ponto de encaixe para ler o km da foto do painel (OCR). Hoje o
    motorista digita o km junto com a foto e a gestao confere pela imagem;
    nenhum leitor gratuito e confiavel de painel foi escolhido ainda."""
    return None


def _salvar_foto(conteudo: bytes, placa: str, dia: date, foto_id: str) -> dict:
    """Confere que e imagem, regrava em JPEG (lado maior 1600 px, sem os dados
    do aparelho) e gera a miniatura."""
    if not conteudo:
        raise HTTPException(status_code=400, detail="A foto chegou vazia.")
    if len(conteudo) > FOTO_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Foto grande demais (máximo de 10 MB).")
    try:
        from PIL import Image, ImageOps
        imagem = Image.open(io.BytesIO(conteudo))
        imagem.load()
        imagem = ImageOps.exif_transpose(imagem).convert("RGB")
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="O arquivo enviado não é uma foto válida.") from exc
    imagem.thumbnail((FOTO_LADO_MAIOR, FOTO_LADO_MAIOR))
    relativo = os.path.join("fotos", placa, dia.strftime("%Y-%m"), f"{foto_id}.jpg")
    mini_relativo = os.path.join("fotos", placa, dia.strftime("%Y-%m"), f"{foto_id}_mini.jpg")
    destino, mini_destino = _caminho(relativo), _caminho(mini_relativo)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    imagem.save(destino, "JPEG", quality=82, optimize=True)
    largura, altura = imagem.size
    miniatura = imagem.copy()
    miniatura.thumbnail((MINIATURA_LADO, MINIATURA_LADO))
    miniatura.save(mini_destino, "JPEG", quality=70)
    return {"caminho": relativo, "miniatura": mini_relativo, "bytes": os.path.getsize(destino),
            "largura": largura, "altura": altura}


def _gravar_foto(db, user: dict, veiculo: dict, conteudo: bytes, foto_id: str, tipo: str,
                 contexto: str, dia: date, km: Optional[int], lote_id: Optional[str] = None) -> dict:
    """Foto no disco + registro em frota_fotos. O mesmo foto_id (reenvio da
    fila offline) devolve o que ja foi gravado."""
    referencia = db.collection("frota_fotos").document(foto_id)
    existente = referencia.get()
    if existente.exists:
        return _doc(existente)
    placa = veiculo["placa"]
    arquivo = _salvar_foto(conteudo, placa, dia, foto_id)
    registro = {
        "placa": placa,
        "user_id": user["id"],
        "user_nome": user.get("name") or "",
        "tipo": tipo,
        "contexto": contexto,
        "dia": dia.isoformat(),
        "mes": dia.strftime("%Y-%m"),
        "km_informado": km,
        "km_lido": ler_km_da_foto(_caminho(arquivo["caminho"])) if tipo == "painel" else None,
        "lote_id": lote_id,
        "status": "recebida",
        **arquivo,
        "created_at": _carimbo(),
    }
    referencia.set(registro)
    return {"id": foto_id, **_limpo(registro)}


def _ler_upload(arquivo: Optional[UploadFile], limite: int) -> bytes:
    if arquivo is None:
        return b""
    conteudo = arquivo.file.read(limite + 1)
    if len(conteudo) > limite:
        raise HTTPException(status_code=413, detail="Arquivo grande demais (máximo de 10 MB).")
    return conteudo


# --- MOTORISTA ---

def _uso_id(user_id: str, dia: date) -> str:
    return f"{user_id}_{dia.isoformat()}"


def _uso_de_hoje(db, user_id: str, dia: date) -> Optional[dict]:
    snapshot = db.collection("frota_usos").document(_uso_id(user_id, dia)).get()
    return _doc(snapshot) if snapshot.exists else None


def _agenda_aberta(db) -> List[dict]:
    itens = [_doc(item) for item in db.collection("frota_agenda").where("aberto", "==", True).stream()]
    return sorted(itens, key=lambda item: str(item.get("quando") or ""))


def _visao_motorista(veiculo: dict, hoje: date) -> dict:
    """O que o motorista ve do veiculo: so o necessario."""
    crlv = veiculo.get("crlv") if isinstance(veiculo.get("crlv"), dict) else None
    oleo = situacao_oleo(veiculo)
    return {
        "placa": veiculo["placa"],
        "nome": veiculo.get("nome"),
        "tipo": veiculo.get("tipo"),
        "km_atual": veiculo.get("km_atual"),
        "oleo": {"status": oleo["status"], "faltam_km": oleo["faltam_km"]},
        "quinzenal": situacao_quinzenal(veiculo, hoje),
        "crlv": {
            "tem": bool(crlv and crlv.get("arquivo")),
            "exercicio": (crlv or {}).get("exercicio") or "",
            "licenciado_ate": (crlv or {}).get("licenciado_ate") or "",
            "renavam": veiculo.get("renavam") or "",
        },
        "ultimo_abastecimento": veiculo.get("ultimo_abastecimento"),
    }


@router.get("/frota/minha")
def minha_frota_endpoint(user=Depends(usuario_autenticado)):
    """Tela do motorista: veiculos para escolher, o veiculo de hoje, o que
    falta fazer (checklist, km do fim do dia, fotos quinzenais), oficina
    agendada e os telefones do seguro."""
    core = _core()
    hoje = _hoje()
    motorista = e_motorista(user)
    resposta = {
        "motorista": motorista,
        "gestor": e_gestor(user),
        "hoje": hoje.isoformat(),
        "veiculos": [],
        "uso": None,
        "veiculo": None,
        "meu_veiculo": None,
        "pendencias": {"entrada": False, "saida": False, "quinzenal": False},
        "atrasadas": [],
        "agenda": [],
        "seguro": CONFIG_PADRAO["seguro"],
    }
    if not motorista:
        return resposta
    db = core.get_firestore_admin()
    veiculos = _veiculos(db)
    uso = _uso_de_hoje(db, user["id"], hoje)
    por_placa = {item["placa"]: item for item in veiculos}
    for item in veiculos:
        ultima = (item.get("ultimos_motoristas") or {}).get(user["id"])
        dono = (_responsavel(item) or {}).get("user_id")
        if dono == user["id"]:
            resposta["meu_veiculo"] = {"placa": item["placa"], "nome": item.get("nome"), "tipo": item.get("tipo")}
        resposta["veiculos"].append({
            "meu": dono == user["id"],
            "ocupado": bool(dono) and dono != user["id"],
            "placa": item["placa"],
            "nome": item.get("nome"),
            "tipo": item.get("tipo"),
            "km_atual": item.get("km_atual"),
            "com": _com_hoje(item, hoje),
            "ultima_vez_comigo": ultima,
        })
    # O ultimo veiculo da pessoa vem primeiro (quase sempre e o mesmo).
    resposta["veiculos"].sort(key=lambda item: (not item["meu"], item["ultima_vez_comigo"] is None, -(
        date.fromisoformat(item["ultima_vez_comigo"]).toordinal() if item["ultima_vez_comigo"] else 0)))
    resposta["uso"] = uso
    resposta["seguro"] = _config(db)["seguro"]
    atual = por_placa.get((uso or {}).get("placa") or "")
    if atual:
        resposta["veiculo"] = _visao_motorista(atual, hoje)
        resposta["pendencias"]["saida"] = uso.get("km_fim") is None
        resposta["pendencias"]["quinzenal"] = resposta["veiculo"]["quinzenal"]["status"] != "em_dia"
    resposta["pendencias"]["entrada"] = uso is None
    # Km do fim do dia esquecido em dias anteriores (17/12/2026): continua
    # aparecendo ate ser informado, pelo prazo em que /frota/saida aceita.
    for atras in range(1, DIAS_PARA_ENVIAR + 1):
        dia = hoje - timedelta(days=atras)
        antigo = _uso_de_hoje(db, user["id"], dia)
        if not antigo or not antigo.get("placa") or antigo.get("km_fim") is not None:
            continue
        do_dia = por_placa.get(antigo["placa"]) or {}
        resposta["atrasadas"].append({
            "dia": dia.isoformat(), "placa": antigo["placa"],
            "nome": do_dia.get("nome") or antigo["placa"], "tipo": do_dia.get("tipo"),
            "km_inicio": antigo.get("km_inicio"),
        })
    resposta["agenda"] = [
        item for item in _agenda_aberta(db)
        if item.get("motorista_user_id") == user["id"]
    ]
    return resposta


# Prazo para mandar o registro de um dia que passou (fila offline, km esquecido).
DIAS_PARA_ENVIAR = 7


def _exige_motorista(user: dict) -> None:
    if not e_motorista(user):
        raise HTTPException(status_code=403, detail="Seu cadastro não usa veículo da frota.")


def _dia_do_envio(valor: Optional[str], hoje: date) -> date:
    """Dia do registro, pelo aparelho. O envio pode chegar depois (fila
    offline): aceita ate 7 dias atras. Dia futuro (relogio do celular
    adiantado) vira hoje, em vez de travar o motorista."""
    if not valor:
        return hoje
    dia = _dia(valor, "Data")
    if dia > hoje:
        return hoje
    if dia < hoje - timedelta(days=DIAS_PARA_ENVIAR):
        raise HTTPException(status_code=400, detail="Data fora do prazo de envio (até 7 dias).")
    return dia


@router.post("/frota/entrada")
def entrada_endpoint(
    client_id: str = Form(...),
    placa: Optional[str] = Form(None),
    sem_veiculo: bool = Form(False),
    pneus_luzes_ok: Optional[bool] = Form(None),
    sem_dano_barulho: Optional[bool] = Form(None),
    observacao: Optional[str] = Form(None),
    km: Optional[str] = Form(None),
    dia: Optional[str] = Form(None),
    foto: Optional[UploadFile] = File(None),
    foto_problema: Optional[UploadFile] = File(None),
    user=Depends(usuario_autenticado),
):
    """Batida de entrada: o veiculo do dia + checklist (pneus e luzes, dano ou
    barulho) + foto do painel com o km. Ou "hoje nao vou usar veiculo"."""
    _exige_motorista(user)
    core = _core()
    envio = _id_cliente(client_id)
    hoje = _hoje()
    quando = _dia_do_envio(dia, hoje)
    db = core.get_firestore_admin()
    uso_ref = db.collection("frota_usos").document(_uso_id(user["id"], quando))
    anterior = uso_ref.get()
    if anterior.exists and (anterior.to_dict() or {}).get("client_id") == envio:
        return {"status": "success", "uso": _doc(anterior), "repetido": True}

    if sem_veiculo:
        uso = {
            "user_id": user["id"], "user_nome": user.get("name") or "", "dia": quando.isoformat(),
            "mes": quando.strftime("%Y-%m"), "placa": None, "sem_veiculo": True,
            "client_id": envio, "inicio": _agora_iso(), "created_at": _carimbo(),
        }
        uso_ref.set(uso)
        return {"status": "success", "uso": {"id": uso_ref.id, **_limpo(uso)}}

    veiculo = _veiculo(db, _placa(placa))
    if veiculo.get("ativo") is False:
        raise HTTPException(status_code=400, detail="Este veículo está desativado.")
    dono = _responsavel(veiculo)
    if dono and dono["user_id"] != user["id"]:
        raise HTTPException(
            status_code=409,
            detail=f"A {_rotulo(veiculo)} está com {dono.get('nome') or 'outra pessoa'}. "
                   "Peça para liberar o veículo antes de escolher.",
        )
    if pneus_luzes_ok is None or sem_dano_barulho is None:
        raise HTTPException(status_code=400, detail="Responda as duas perguntas do checklist.")
    leitura = _km(km)
    conteudo = _ler_upload(foto, FOTO_MAX_BYTES)
    if not conteudo:
        raise HTTPException(status_code=400, detail="Tire a foto do painel com o km.")
    nota = _texto(observacao, 300)
    problema = not pneus_luzes_ok or not sem_dano_barulho
    conteudo_problema = _ler_upload(foto_problema, FOTO_MAX_BYTES)
    if problema and not nota and not conteudo_problema:
        raise HTTPException(status_code=400, detail="Conte o que está errado ou tire uma foto do problema.")

    painel = _gravar_foto(db, user, veiculo, conteudo, f"{envio}-painel", "painel", "entrada", quando, leitura)
    fotos = [painel["id"]]
    if conteudo_problema:
        extra = _gravar_foto(db, user, veiculo, conteudo_problema, f"{envio}-problema",
                             "problema", "entrada", quando, None)
        fotos.append(extra["id"])

    agora = _agora_iso()
    checklist = {
        "user_id": user["id"], "user_nome": user.get("name") or "", "placa": veiculo["placa"],
        "dia": quando.isoformat(), "mes": quando.strftime("%Y-%m"),
        "pneus_luzes_ok": bool(pneus_luzes_ok), "sem_dano_barulho": bool(sem_dano_barulho),
        "observacao": nota, "km": leitura, "fotos": fotos, "problema": problema,
        "created_at": _carimbo(),
    }
    db.collection("frota_checklists").document(envio).set(checklist)
    uso = {
        "user_id": user["id"], "user_nome": user.get("name") or "", "dia": quando.isoformat(),
        "mes": quando.strftime("%Y-%m"), "placa": veiculo["placa"], "sem_veiculo": False,
        "client_id": envio, "inicio": agora, "km_inicio": leitura, "km_fim": None,
        "checklist_id": envio, "problema": problema, "created_at": _carimbo(),
    }
    uso_ref.set(uso)

    campos = _registrar_km(veiculo, leitura, quando, "painel")
    ultimos = dict(veiculo.get("ultimos_motoristas") or {})
    ultimos[user["id"]] = quando.isoformat()
    campos["ultimos_motoristas"] = ultimos
    # O veiculo fica com a pessoa ate ela liberar; trocar de veiculo solta o anterior.
    campos["responsavel"] = dono or {
        "user_id": user["id"], "nome": _primeiro_nome(user.get("name")), "dia": quando.isoformat()}
    _soltar_veiculos(db, user["id"], menos=veiculo["placa"])
    if quando == hoje:
        campos["motorista_hoje"] = {
            "user_id": user["id"], "nome": _primeiro_nome(user.get("name")),
            "dia": hoje.isoformat(), "desde": agora[11:16],
        }
    db.collection("frota_veiculos").document(veiculo["placa"]).update(campos)

    if problema:
        partes = []
        if not pneus_luzes_ok:
            partes.append("pneus ou luzes")
        if not sem_dano_barulho:
            partes.append("dano ou barulho")
        corpo = f"{_primeiro_nome(user.get('name'))} apontou {' e '.join(partes)} na {_rotulo(veiculo)}."
        if nota:
            corpo += f" {nota}"
        _avisar(db, _gestores(db), "Checklist com problema", corpo, "frota_checklist", envio)
    return {"status": "success", "uso": {"id": uso_ref.id, **_limpo(uso)}, "regrediu": leitura < (veiculo.get("km_atual") or 0)}


def _soltar_veiculos(db, user_id: str, menos: Optional[str] = None) -> List[dict]:
    """Libera os veiculos que estao com a pessoa. Devolve os liberados."""
    soltos = []
    for item in _veiculos(db):
        if item["placa"] == menos or (_responsavel(item) or {}).get("user_id") != user_id:
            continue
        db.collection("frota_veiculos").document(item["placa"]).update(
            {"responsavel": None, "motorista_hoje": None, "updated_at": _carimbo()})
        soltos.append(item)
    return soltos


@router.post("/frota/liberar")
def liberar_meu_veiculo_endpoint(user=Depends(usuario_autenticado)):
    """O operador devolve o veiculo: volta a ficar livre para os outros."""
    _exige_motorista(user)
    soltos = _soltar_veiculos(_core().get_firestore_admin(), user["id"])
    return {"status": "success", "liberados": [item["placa"] for item in soltos]}


@router.post("/frota/veiculos/{placa}/liberar")
def liberar_veiculo_endpoint(placa: str, user=Depends(gestor)):
    """A gestao destrava o veiculo (o operador esqueceu de liberar)."""
    db = _core().get_firestore_admin()
    veiculo = _veiculo(db, _placa(placa))
    dono = _responsavel(veiculo)
    db.collection("frota_veiculos").document(veiculo["placa"]).update(
        {"responsavel": None, "motorista_hoje": None, "updated_at": _carimbo()})
    if dono and dono["user_id"] != user["id"]:
        _avisar(db, [dono["user_id"]], "Veículo liberado",
                f"A gestão liberou a {_rotulo(veiculo)}. Ela não está mais com você.",
                "frota_veiculo", veiculo["placa"], tela="veiculo")
    return {"status": "success", "liberado": bool(dono)}


@router.post("/frota/saida")
def saida_endpoint(
    client_id: str = Form(...),
    km: str = Form(...),
    dia: Optional[str] = Form(None),
    foto: UploadFile = File(...),
    user=Depends(usuario_autenticado),
):
    """Fim do dia: so a foto do painel com o km."""
    _exige_motorista(user)
    core = _core()
    envio = _id_cliente(client_id)
    hoje = _hoje()
    quando = _dia_do_envio(dia, hoje)
    db = core.get_firestore_admin()
    uso_ref = db.collection("frota_usos").document(_uso_id(user["id"], quando))
    snapshot = uso_ref.get()
    uso = (snapshot.to_dict() or {}) if snapshot.exists else {}
    if not uso.get("placa"):
        raise HTTPException(status_code=409, detail="Você não escolheu veículo neste dia.")
    if uso.get("saida_client_id") == envio:
        return {"status": "success", "uso": _doc(snapshot), "repetido": True}
    veiculo = _veiculo(db, uso["placa"])
    leitura = _km(km)
    conteudo = _ler_upload(foto, FOTO_MAX_BYTES)
    if not conteudo:
        raise HTTPException(status_code=400, detail="Tire a foto do painel com o km.")
    inicio = uso.get("km_inicio") or 0
    if leitura < inicio:
        raise HTTPException(
            status_code=400,
            detail=f"O km do fim do dia ({_milhar(leitura)}) está menor que o da entrada ({_milhar(inicio)}). Confira o painel.",
        )
    _gravar_foto(db, user, veiculo, conteudo, f"{envio}-painel", "painel", "saida", quando, leitura)
    mudancas = {"km_fim": leitura, "fim": _agora_iso(), "saida_client_id": envio,
                "km_rodado": leitura - inicio if inicio else None, "updated_at": _carimbo()}
    uso_ref.update(mudancas)
    db.collection("frota_veiculos").document(veiculo["placa"]).update(
        _registrar_km(veiculo, leitura, quando, "painel"))
    return {"status": "success", "uso": {"id": uso_ref.id, **_limpo({**uso, **mudancas})}}


@router.post("/frota/fotos")
def enviar_foto_endpoint(
    client_id: str = Form(...),
    placa: str = Form(...),
    tipo: str = Form(...),
    contexto: str = Form("quinzenal"),
    lote_id: Optional[str] = Form(None),
    km: Optional[str] = Form(None),
    dia: Optional[str] = Form(None),
    foto: UploadFile = File(...),
    user=Depends(usuario_autenticado),
):
    """Foto avulsa ou das quinzenais (painel e 4 pneus). Quando as 5 do mesmo
    lote chegam, o veiculo fica em dia por 15 dias e a gestao e avisada."""
    if not (e_motorista(user) or e_gestor(user)):
        raise HTTPException(status_code=403, detail="Seu cadastro não usa veículo da frota.")
    if tipo not in TIPOS_FOTO or contexto not in CONTEXTOS_FOTO:
        raise HTTPException(status_code=400, detail="Tipo de foto inválido.")
    core = _core()
    envio = _id_cliente(client_id)
    lote = _id_cliente(lote_id) if lote_id else None
    hoje = _hoje()
    quando = _dia_do_envio(dia, hoje)
    db = core.get_firestore_admin()
    veiculo = _veiculo(db, _placa(placa))
    leitura = _km(km, obrigatorio=(tipo == "painel"))
    conteudo = _ler_upload(foto, FOTO_MAX_BYTES)
    ja_existia = db.collection("frota_fotos").document(envio).get().exists
    registro = _gravar_foto(db, user, veiculo, conteudo, envio, tipo, contexto, quando, leitura, lote)
    completo = False
    if not ja_existia:
        campos: Dict[str, Any] = {}
        if tipo == "painel" and leitura:
            campos.update(_registrar_km(veiculo, leitura, quando, "painel"))
        if contexto == "quinzenal" and lote and tipo in TIPOS_QUINZENAL:
            andamento = veiculo.get("quinzenal_lote") if isinstance(veiculo.get("quinzenal_lote"), dict) else {}
            tipos = set(andamento.get("tipos") or []) if andamento.get("id") == lote else set()
            tipos.add(tipo)
            completo = tipos >= set(TIPOS_QUINZENAL)
            campos["quinzenal_lote"] = None if completo else {"id": lote, "tipos": sorted(tipos)}
            if completo:
                campos["quinzenal_ultimo"] = quando.isoformat()
                campos["quinzenal_por"] = _primeiro_nome(user.get("name"))
        if campos:
            campos["updated_at"] = _carimbo()
            db.collection("frota_veiculos").document(veiculo["placa"]).update(campos)
        if completo:
            _avisar(db, _gestores(db), "Fotos quinzenais recebidas",
                    f"{_primeiro_nome(user.get('name'))} enviou as 5 fotos da {_rotulo(veiculo)}.",
                    "frota_fotos", lote)
    return {"status": "success", "foto": registro, "quinzenal_completa": completo}


@router.get("/frota/fotos/{foto_id}")
def ver_foto_endpoint(foto_id: str, mini: bool = False, user=Depends(usuario_autenticado)):
    """A gestao ve todas; o motorista, so as que ele mesmo enviou."""
    if not _ID_CLIENTE_RE.fullmatch(foto_id):
        raise HTTPException(status_code=404, detail="Foto não encontrada.")
    db = _core().get_firestore_admin()
    snapshot = db.collection("frota_fotos").document(foto_id).get()
    dados = (snapshot.to_dict() or {}) if snapshot.exists else None
    if dados is None or not (e_gestor(user) or dados.get("user_id") == user["id"]):
        raise HTTPException(status_code=404, detail="Foto não encontrada.")
    caminho = _caminho(dados.get("miniatura") if mini else dados.get("caminho"))
    if not os.path.isfile(caminho):
        raise HTTPException(status_code=404, detail="Arquivo da foto não está mais no servidor.")
    return FileResponse(caminho, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


class RespostaAgenda(BaseModel):
    confirmar: bool


@router.post("/frota/agenda/{agenda_id}/resposta")
def responder_agenda_endpoint(agenda_id: str, payload: RespostaAgenda, user=Depends(usuario_autenticado)):
    """Motorista confirma a oficina ou avisa que nao consegue ir."""
    db = _core().get_firestore_admin()
    referencia = db.collection("frota_agenda").document(agenda_id)
    snapshot = referencia.get()
    dados = (snapshot.to_dict() or {}) if snapshot.exists else None
    if dados is None or dados.get("motorista_user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")
    if not dados.get("aberto"):
        raise HTTPException(status_code=409, detail="Este agendamento já foi encerrado.")
    status = "confirmado" if payload.confirmar else "nao_pode"
    referencia.update({"status": status, "respondido_em": _agora_iso(), "updated_at": _carimbo()})
    nome = _primeiro_nome(user.get("name"))
    quando = str(dados.get("quando") or "")
    texto = (f"{nome} confirmou a oficina de {_data_br(quando)} às {quando[11:16]}."
             if payload.confirmar else
             f"{nome} não consegue ir à oficina de {_data_br(quando)} às {quando[11:16]}. Remarque.")
    _avisar(db, _gestores(db), "Oficina: " + ("confirmada" if payload.confirmar else "motorista não pode"),
            f"{dados.get('veiculo_nome') or ''} {dados.get('placa') or ''}: {texto}".strip(),
            "frota_agenda", agenda_id)
    return {"status": "success", "agendamento": {"id": agenda_id, **_limpo({**dados, "status": status})}}


@router.get("/frota/veiculos/{placa}/crlv")
def ver_crlv_endpoint(placa: str, user=Depends(usuario_autenticado)):
    """Documento do veiculo: gestao, ou o motorista que esta com ele hoje."""
    db = _core().get_firestore_admin()
    veiculo = _veiculo(db, _placa(placa))
    if not e_gestor(user):
        uso = _uso_de_hoje(db, user["id"], _hoje())
        if not uso or uso.get("placa") != veiculo["placa"]:
            raise HTTPException(status_code=403, detail="O documento aparece para quem está com o veículo hoje.")
    crlv = veiculo.get("crlv") if isinstance(veiculo.get("crlv"), dict) else {}
    if not crlv.get("arquivo"):
        raise HTTPException(status_code=404, detail="O CRLV deste veículo ainda não foi enviado.")
    caminho = _caminho(crlv["arquivo"])
    if not os.path.isfile(caminho):
        raise HTTPException(status_code=404, detail="Arquivo do CRLV não está mais no servidor.")
    return FileResponse(caminho, media_type=crlv.get("mime") or "application/octet-stream",
                        headers={"Cache-Control": "private, no-store"})


# --- GESTAO ---

@router.get("/frota/visao-geral")
def visao_geral_endpoint(admin=Depends(gestor)):
    """Saude da frota: veiculos por urgencia, contagens e a previsao da
    semana."""
    db = _core().get_firestore_admin()
    hoje = _hoje()
    cadastro = _veiculos(db)
    veiculos = [_resumo_veiculo(item, hoje) for item in cadastro]
    veiculos.sort(key=lambda item: (
        _ORDEM_URGENCIA.get(item["oleo"]["status"], 9),
        item["oleo"]["faltam_km"] if item["oleo"]["faltam_km"] is not None else 10**9,
        str(item["nome"]),
    ))
    multas = [_doc(item) for item in db.collection("frota_multas").where("aberta", "==", True).stream()]
    manutencao = sum(1 for item in veiculos if item["oleo"]["status"] in ("vencida", "urgente", "em_breve"))
    fotos = sum(1 for item in veiculos if item["quinzenal"]["status"] in ("atrasada", "nunca", "vence_hoje"))
    com_multa = {item.get("placa") for item in multas}
    atencao = sum(
        1 for item in veiculos
        if item["oleo"]["status"] in ("vencida", "urgente", "em_breve")
        or item["quinzenal"]["status"] == "atrasada"
        or item["placa"] in com_multa
    )
    # Sem km ou sem a ultima troca nao da para dizer que esta em dia.
    sem_dado = sum(
        1 for item in veiculos
        if item["oleo"]["status"] == "sem_dado" and item["quinzenal"]["status"] != "atrasada"
        and item["placa"] not in com_multa
    )
    previsoes = []
    for item in veiculos:
        previsao = item["previsao_oleo"]
        if previsao and previsao["dias"] <= 14 and item["oleo"]["status"] != "vencida":
            previsoes.append(
                f"{item['nome']} {item['placa']} deve chegar na troca de óleo por volta de {_data_br(previsao['data'])}.")
    return {
        "hoje": hoje.isoformat(),
        "total": len(veiculos),
        "em_dia": len(veiculos) - atencao - sem_dado,
        "atencao": atencao,
        "sem_dado": sem_dado,
        "contagens": {"manutencao": manutencao, "multas": len(multas), "fotos": fotos},
        "previsao": " ".join(previsoes),
        "veiculos": veiculos,
        "alertas": alertas_da_frota(db, cadastro, hoje),
        "motorista": e_motorista(admin),
    }


def _do_mes(db, colecao: str, placa: Optional[str], meses: List[str]) -> List[dict]:
    """Registros de uma colecao por mes (e placa). So igualdade: sem indice
    composto e sem ler o historico inteiro."""
    itens = []
    for mes in meses:
        consulta = db.collection(colecao).where("mes", "==", mes)
        if placa:
            consulta = consulta.where("placa", "==", placa)
        itens.extend(_doc(item) for item in consulta.stream())
    return itens


def _ultimos_meses(quantos: int, ate: Optional[str] = None) -> List[str]:
    meses = [ate or _hoje().strftime("%Y-%m")]
    while len(meses) < quantos:
        meses.append(_mes_anterior(meses[-1]))
    return meses


def consumo_medio(abastecimentos: List[dict]) -> Optional[dict]:
    """Km por litro pelos odometros das notas: km entre a primeira e a ultima
    nota / litros das notas depois da primeira. Avisa quando o ultimo trecho
    ficou mais de 12% abaixo da media."""
    notas = sorted(
        (item for item in abastecimentos if item.get("odometro") and item.get("litros")),
        key=lambda item: item["odometro"],
    )
    if len(notas) < 2:
        return None
    km = notas[-1]["odometro"] - notas[0]["odometro"]
    litros = sum(item["litros"] for item in notas[1:])
    if km <= 0 or litros <= 0:
        return None
    media = km / litros
    alerta = None
    if len(notas) >= 3:
        trecho = notas[-1]["odometro"] - notas[-2]["odometro"]
        ultimo = trecho / notas[-1]["litros"] if notas[-1]["litros"] else 0
        if ultimo and ultimo < media * 0.88:
            queda = round((1 - ultimo / media) * 100)
            alerta = (f"em {_data_br(notas[-1].get('data'))} o consumo ficou {queda}% abaixo "
                      "da média deste veículo. Vale conferir.")
    return {"km_l": round(media, 1), "alerta": alerta}


@router.get("/frota/veiculos/{placa}")
def detalhe_veiculo_endpoint(placa: str, admin=Depends(gestor)):
    """Ficha do veiculo: manutencao, abastecimento, documentos e multas."""
    db = _core().get_firestore_admin()
    hoje = _hoje()
    veiculo = _veiculo(db, _placa(placa))
    meses = _ultimos_meses(3)
    abastecimentos = sorted(_do_mes(db, "frota_abastecimentos", veiculo["placa"], meses),
                            key=lambda item: str(item.get("data") or ""), reverse=True)
    manutencoes = sorted(
        (_doc(item) for item in db.collection("frota_manutencoes").where("placa", "==", veiculo["placa"]).stream()),
        key=lambda item: str(item.get("data") or ""), reverse=True)
    multas = sorted(
        (_doc(item) for item in db.collection("frota_multas").where("placa", "==", veiculo["placa"]).stream()),
        key=lambda item: str(item.get("data_hora") or ""), reverse=True)
    fotos = sorted(_do_mes(db, "frota_fotos", veiculo["placa"], meses[:2]),
                   key=lambda item: (str(item.get("dia") or ""), str(item.get("id"))), reverse=True)
    mes_atual = meses[0]
    resumo = _resumo_veiculo(veiculo, hoje)
    previsao = resumo["previsao_oleo"]
    texto_previsao = ""
    if previsao:
        texto_previsao = (f"no ritmo das últimas semanas (cerca de {previsao['km_dia']} km por dia), "
                          f"a troca de óleo vence em uns {previsao['dias']} dias ({_data_br(previsao['data'])}).")
    crlv = veiculo.get("crlv") if isinstance(veiculo.get("crlv"), dict) else {}
    return {
        **resumo,
        "renavam": veiculo.get("renavam") or "",
        "uf": veiculo.get("uf") or "",
        "pendencia": veiculo.get("pendencia") or "",
        "alertas": alertas_do_veiculo(veiculo, hoje),
        "intervalos": veiculo.get("intervalos") or {},
        "ultima": veiculo.get("ultima") or {},
        "previsao_texto": texto_previsao,
        "crlv": {"tem": bool(crlv.get("arquivo")), "exercicio": crlv.get("exercicio") or "",
                 "licenciado_ate": crlv.get("licenciado_ate") or "", "enviado_em": crlv.get("enviado_em") or ""},
        "abastecimentos": abastecimentos,
        "consumo": consumo_medio(abastecimentos),
        "gasto_combustivel_mes": round(sum(item.get("valor") or 0 for item in abastecimentos
                                           if item.get("mes") == mes_atual), 2),
        "manutencoes": manutencoes[:30],
        "multas": multas[:30],
        "fotos": fotos[:40],
        "km_leituras": (veiculo.get("km_leituras") or [])[-10:],
    }


class VeiculoRequest(BaseModel):
    placa: Optional[str] = None
    nome: Optional[str] = None
    modelo: Optional[str] = None
    tipo: Optional[str] = None
    ativo: Optional[bool] = None
    km_atual: Optional[int] = None
    renavam: Optional[str] = None
    uf: Optional[str] = None
    oleo_intervalo_km: Optional[int] = None
    pneus_intervalo_km: Optional[int] = None
    revisao_intervalo_km: Optional[int] = None
    correia_intervalo_km: Optional[int] = None
    ultima_oleo_km: Optional[int] = None
    ultima_pneus_km: Optional[int] = None
    ultima_revisao_km: Optional[int] = None
    ultima_correia_km: Optional[int] = None
    crlv_exercicio: Optional[str] = None
    crlv_licenciado_ate: Optional[str] = None
    pendencia: Optional[str] = None


def _campos_veiculo(payload: VeiculoRequest, veiculo: dict) -> dict:
    campos: Dict[str, Any] = {}
    for nome, limite in (("nome", 40), ("modelo", 60)):
        valor = getattr(payload, nome)
        if valor is not None:
            campos[nome] = _texto(valor, limite)
    if payload.tipo is not None:
        if payload.tipo not in TIPOS_VEICULO:
            raise HTTPException(status_code=400, detail="Tipo de veículo inválido.")
        campos["tipo"] = payload.tipo
    if payload.ativo is not None:
        campos["ativo"] = payload.ativo
    if payload.pendencia is not None:
        campos["pendencia"] = _texto(payload.pendencia, 300)
    if payload.renavam is not None:
        renavam = re.sub(r"\D", "", payload.renavam)
        if renavam and not 9 <= len(renavam) <= 11:
            raise HTTPException(status_code=400, detail="RENAVAM inválido (9 a 11 números).")
        campos["renavam"] = renavam
    if payload.uf is not None:
        uf = payload.uf.strip().upper()
        if uf and not re.fullmatch(r"[A-Z]{2}", uf):
            raise HTTPException(status_code=400, detail="UF inválida.")
        campos["uf"] = uf
    intervalos = dict(veiculo.get("intervalos") or {})
    ultima = dict(veiculo.get("ultima") or {})
    for item in ("oleo", "pneus", "revisao", "correia"):
        intervalo = getattr(payload, f"{item}_intervalo_km")
        if intervalo is not None:
            if intervalo < 0 or intervalo > 500_000:
                raise HTTPException(status_code=400, detail="Intervalo inválido.")
            # 0 limpa o intervalo; o do oleo volta para o padrao.
            intervalos[f"{item}_km"] = intervalo or (OLEO_INTERVALO_PADRAO_KM if item == "oleo" else None)
        feito = getattr(payload, f"ultima_{item}_km")
        if feito is not None:
            ultima[f"{item}_km"] = _km(feito) if feito else None
    campos["intervalos"] = intervalos
    campos["ultima"] = ultima
    crlv = dict(veiculo.get("crlv") or {}) if isinstance(veiculo.get("crlv"), dict) else {}
    if payload.crlv_exercicio is not None:
        crlv["exercicio"] = _texto(payload.crlv_exercicio, 10)
    if payload.crlv_licenciado_ate is not None:
        crlv["licenciado_ate"] = _texto(payload.crlv_licenciado_ate, 10)
    if crlv:
        campos["crlv"] = crlv
    return campos


@router.post("/frota/veiculos")
def criar_veiculo_endpoint(payload: VeiculoRequest, admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    placa = _placa(payload.placa)
    _veiculos(db, so_ativos=False)  # garante o cadastro inicial antes do primeiro veiculo novo
    referencia = db.collection("frota_veiculos").document(placa)
    if referencia.get().exists:
        raise HTTPException(status_code=409, detail="Já existe veículo com esta placa.")
    novo = _veiculo_novo({"placa": placa, "nome": _texto(payload.nome, 40), "modelo": _texto(payload.modelo, 60),
                          "tipo": payload.tipo})
    novo.update(_campos_veiculo(payload, novo))
    if payload.km_atual:
        novo.update(_registrar_km(novo, _km(payload.km_atual), _hoje(), "gestao"))
    referencia.set(novo)
    return {"status": "success", "veiculo": _resumo_veiculo(novo, _hoje())}


@router.put("/frota/veiculos/{placa}")
def editar_veiculo_endpoint(placa: str, payload: VeiculoRequest, admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    veiculo = _veiculo(db, _placa(placa))
    campos = _campos_veiculo(payload, veiculo)
    if payload.km_atual:
        # Correcao da gestao vale mesmo para baixo (km digitado errado).
        km = _km(payload.km_atual)
        leitura = _registrar_km({**veiculo, "km_atual": 0}, km, _hoje(), "gestao")
        campos.update(leitura)
    campos["updated_at"] = _carimbo()
    db.collection("frota_veiculos").document(veiculo["placa"]).update(campos)
    return {"status": "success", "veiculo": _resumo_veiculo({**veiculo, **campos}, _hoje())}


@router.post("/frota/veiculos/{placa}/crlv")
def enviar_crlv_endpoint(
    placa: str,
    arquivo: UploadFile = File(...),
    exercicio: Optional[str] = Form(None),
    licenciado_ate: Optional[str] = Form(None),
    admin=Depends(gestor),
):
    """CRLV em PDF ou foto. Fica no disco do servidor, fora do Git."""
    db = _core().get_firestore_admin()
    veiculo = _veiculo(db, _placa(placa))
    conteudo = _ler_upload(arquivo, DOCUMENTO_MAX_BYTES)
    if conteudo.startswith(b"%PDF"):
        extensao, mime = "pdf", "application/pdf"
    elif conteudo.startswith(b"\xff\xd8"):
        extensao, mime = "jpg", "image/jpeg"
    elif conteudo.startswith(b"\x89PNG"):
        extensao, mime = "png", "image/png"
    else:
        raise HTTPException(status_code=400, detail="Envie o CRLV em PDF, JPG ou PNG.")
    relativo = os.path.join("docs", veiculo["placa"], f"crlv.{extensao}")
    destino = _caminho(relativo)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    with open(destino, "wb") as saida:
        saida.write(conteudo)
    anterior = veiculo.get("crlv") if isinstance(veiculo.get("crlv"), dict) else {}
    crlv = {
        "arquivo": relativo, "mime": mime, "enviado_em": _hoje().isoformat(),
        "exercicio": _texto(exercicio, 10) or anterior.get("exercicio") or "",
        "licenciado_ate": _texto(licenciado_ate, 10) or anterior.get("licenciado_ate") or "",
    }
    db.collection("frota_veiculos").document(veiculo["placa"]).update({"crlv": crlv, "updated_at": _carimbo()})
    com = _com_hoje(veiculo, _hoje())
    if com:
        _avisar(db, [com["user_id"]], "Documento atualizado",
                f"O CRLV da {_rotulo(veiculo)} já está no app.", "frota_documento", veiculo["placa"], tela="veiculo")
    return {"status": "success", "crlv": {"tem": True, **{k: crlv[k] for k in ("exercicio", "licenciado_ate", "enviado_em")}}}


# Abastecimentos e manutencoes: vem do sistema de notas (rota interna) ou do
# lancamento manual da gestao. O mesmo id externo nao duplica.

class AbastecimentoItem(BaseModel):
    id: Optional[str] = None
    placa: str
    data: str
    litros: float
    valor: float
    odometro: Optional[int] = None
    posto: Optional[str] = None


class ManutencaoItem(BaseModel):
    id: Optional[str] = None
    placa: str
    data: str
    tipo: str = "outro"
    descricao: Optional[str] = None
    km: Optional[int] = None
    valor: Optional[float] = None
    oficina: Optional[str] = None


def _id_registro(prefixo: str, externo: Optional[str], *partes) -> str:
    """Id estavel: o do sistema de notas, ou um resumo dos proprios dados
    (reenviar a mesma nota nao cria outra)."""
    import hashlib
    if externo and _ID_CLIENTE_RE.fullmatch(str(externo)):
        return f"{prefixo}-{externo}"
    base = "|".join(str(parte) for parte in ((externo,) + partes))
    return f"{prefixo}-{hashlib.sha1(base.encode()).hexdigest()[:20]}"


def _lancar_abastecimento(db, item: AbastecimentoItem, origem: str, autor: str) -> dict:
    veiculo = _veiculo(db, _placa(item.placa))
    dia = _dia(item.data)
    litros = _numero(item.litros, "os litros", True)
    valor = _numero(item.valor, "o valor", True)
    odometro = _km(item.odometro, obrigatorio=False)
    doc_id = _id_registro("ab", item.id, veiculo["placa"], dia, litros, valor, odometro)
    referencia = db.collection("frota_abastecimentos").document(doc_id)
    novo = not referencia.get().exists
    registro = {
        "placa": veiculo["placa"], "data": dia.isoformat(), "mes": dia.strftime("%Y-%m"),
        "litros": litros, "valor": valor, "odometro": odometro, "posto": _texto(item.posto, 80),
        "origem": origem, "lancado_por": autor, "updated_at": _carimbo(),
    }
    if novo:
        registro["created_at"] = _carimbo()
        referencia.set(registro)
    else:
        referencia.update(registro)
    campos: Dict[str, Any] = {}
    if odometro:
        campos.update(_registrar_km(veiculo, odometro, dia, "nota"))
    ultimo = veiculo.get("ultimo_abastecimento") or {}
    if dia.isoformat() >= str(ultimo.get("data") or ""):
        campos["ultimo_abastecimento"] = {"data": dia.isoformat(), "litros": litros, "odometro": odometro, "valor": valor}
        campos["updated_at"] = _carimbo()
    if campos:
        db.collection("frota_veiculos").document(veiculo["placa"]).update(campos)
    return {"id": doc_id, "novo": novo, **_limpo(registro)}


def _lancar_manutencao(db, item: ManutencaoItem, origem: str, autor: str) -> dict:
    veiculo = _veiculo(db, _placa(item.placa))
    dia = _dia(item.data)
    tipo = item.tipo if item.tipo in TIPOS_MANUTENCAO else "outro"
    km = _km(item.km, obrigatorio=False)
    valor = _numero(item.valor, "o valor") or 0
    descricao = _texto(item.descricao, 200) or NOMES_MANUTENCAO[tipo]
    doc_id = _id_registro("mn", item.id, veiculo["placa"], dia, tipo, km, valor, descricao)
    referencia = db.collection("frota_manutencoes").document(doc_id)
    novo = not referencia.get().exists
    registro = {
        "placa": veiculo["placa"], "data": dia.isoformat(), "mes": dia.strftime("%Y-%m"), "tipo": tipo,
        "descricao": descricao, "km": km, "valor": valor, "oficina": _texto(item.oficina, 80),
        "origem": origem, "lancado_por": autor, "updated_at": _carimbo(),
    }
    if novo:
        registro["created_at"] = _carimbo()
        referencia.set(registro)
    else:
        referencia.update(registro)
    # A ultima troca (oleo, pneus...) anda para a frente com o lancamento.
    if km and tipo != "outro" and tipo != "freios":
        ultima = dict(veiculo.get("ultima") or {})
        if km > (ultima.get(f"{tipo}_km") or 0):
            ultima[f"{tipo}_km"] = km
            db.collection("frota_veiculos").document(veiculo["placa"]).update(
                {"ultima": ultima, "updated_at": _carimbo()})
    return {"id": doc_id, "novo": novo, **_limpo(registro)}


@router.post("/frota/abastecimentos")
def lancar_abastecimento_endpoint(payload: AbastecimentoItem, admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    return {"status": "success", "abastecimento": _lancar_abastecimento(db, payload, "manual", admin.get("name") or "")}


@router.post("/frota/manutencoes")
def lancar_manutencao_endpoint(payload: ManutencaoItem, admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    return {"status": "success", "manutencao": _lancar_manutencao(db, payload, "manual", admin.get("name") or "")}


def _apagar(db, colecao: str, doc_id: str) -> dict:
    referencia = db.collection(colecao).document(doc_id)
    if not referencia.get().exists:
        raise HTTPException(status_code=404, detail="Registro não encontrado.")
    referencia.delete()
    return {"status": "success"}


@router.delete("/frota/abastecimentos/{doc_id}")
def apagar_abastecimento_endpoint(doc_id: str, admin=Depends(gestor)):
    return _apagar(_core().get_firestore_admin(), "frota_abastecimentos", doc_id)


@router.delete("/frota/manutencoes/{doc_id}")
def apagar_manutencao_endpoint(doc_id: str, admin=Depends(gestor)):
    return _apagar(_core().get_firestore_admin(), "frota_manutencoes", doc_id)


@router.get("/frota/manutencao")
def manutencao_da_frota_endpoint(admin=Depends(gestor)):
    """O que vence nos proximos 30 dias ou 2.500 km, com a previsao."""
    db = _core().get_firestore_admin()
    hoje = _hoje()
    itens = []
    for veiculo in _veiculos(db):
        resumo = _resumo_veiculo(veiculo, hoje)
        oleo, previsao = resumo["oleo"], resumo["previsao_oleo"]
        if oleo["status"] == "sem_dado":
            itens.append({**resumo, "servico": "Troca de óleo", "ordem": 10**8,
                          "texto": "Falta informar o km da última troca de óleo ou o km atual."})
            continue
        perto = oleo["status"] in ("vencida", "urgente", "em_breve") or (previsao and previsao["dias"] <= 30)
        if not perto:
            continue
        if oleo["status"] == "vencida":
            texto = f"Passou {_milhar(-oleo['faltam_km'])} km da troca."
        else:
            texto = f"Faltam cerca de {_milhar(oleo['faltam_km'])} km."
            if previsao:
                texto += f" Deve vencer por volta de {_data_br(previsao['data'])}."
        if resumo["com"]:
            texto += f" Motorista de hoje: {resumo['com']['nome']}."
        itens.append({**resumo, "servico": "Troca de óleo", "ordem": oleo["faltam_km"], "texto": texto})
    itens.sort(key=lambda item: item["ordem"])
    return {"hoje": hoje.isoformat(), "itens": itens}


# --- MULTAS ---

class MultaItem(BaseModel):
    id: Optional[str] = None
    placa: str
    data_hora: str            # AAAA-MM-DDTHH:MM
    descricao: str
    valor: Optional[float] = None
    local: Optional[str] = None
    auto: Optional[str] = None       # numero do auto de infracao
    orgao: Optional[str] = None
    prazo_indicacao: Optional[str] = None
    vencimento: Optional[str] = None


def _condutores_do_dia(db, placa: str, dia: date) -> List[dict]:
    """Quem estava com o veiculo no dia, pelo registro da batida de entrada."""
    usos = db.collection("frota_usos").where("placa", "==", placa).where("dia", "==", dia.isoformat()).stream()
    return sorted(
        ({"user_id": dados.get("user_id"), "nome": dados.get("user_nome"), "inicio": dados.get("inicio"),
          "fim": dados.get("fim")} for dados in (item.to_dict() or {} for item in usos)),
        key=lambda item: str(item.get("inicio") or ""),
    )


def _lancar_multa(db, item: MultaItem, origem: str, autor: str) -> dict:
    veiculo = _veiculo(db, _placa(item.placa))
    texto = str(item.data_hora or "").strip()
    dia = _dia(texto)
    hora = texto[11:16] if re.fullmatch(r"\d{2}:\d{2}", texto[11:16]) else "00:00"
    descricao = _texto(item.descricao, 200)
    if not descricao:
        raise HTTPException(status_code=400, detail="Descreva a infração.")
    auto = _texto(item.auto, 40)
    doc_id = _id_registro("mu", item.id or (re.sub(r"[^A-Za-z0-9_-]", "", auto) if len(auto) >= 8 else None),
                          veiculo["placa"], texto, descricao)
    referencia = db.collection("frota_multas").document(doc_id)
    anterior = referencia.get()
    registro = {
        "placa": veiculo["placa"], "veiculo_nome": veiculo.get("nome"),
        "data_hora": f"{dia.isoformat()}T{hora}", "mes": dia.strftime("%Y-%m"),
        "descricao": descricao, "valor": _numero(item.valor, "o valor") or 0,
        "local": _texto(item.local, 120), "auto": auto, "orgao": _texto(item.orgao, 40),
        "prazo_indicacao": _dia(item.prazo_indicacao).isoformat() if item.prazo_indicacao else None,
        "vencimento": _dia(item.vencimento).isoformat() if item.vencimento else None,
        "origem": origem, "lancado_por": autor, "updated_at": _carimbo(),
    }
    if anterior.exists:
        referencia.update(registro)
        return {"id": doc_id, "novo": False, **_limpo({**(anterior.to_dict() or {}), **registro})}
    condutores = _condutores_do_dia(db, veiculo["placa"], dia)
    registro.update({
        "status": "nova", "aberta": True,
        "condutores_ponto": condutores,
        "condutor_user_id": None, "condutor_nome": None,
        "created_at": _carimbo(),
    })
    referencia.set(registro)
    quem = ", ".join(_primeiro_nome(c.get("nome")) for c in condutores) or "ninguém registrado no dia"
    _avisar(db, _gestores(db), "Multa nova na frota",
            f"{_rotulo(veiculo)} em {_data_br(dia.isoformat())} às {hora}: {descricao}. Condutor pelo ponto: {quem}.",
            "frota_multa", doc_id)
    return {"id": doc_id, "novo": True, **_limpo(registro)}


@router.get("/frota/multas")
def listar_multas_endpoint(todas: bool = False, admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    consulta = db.collection("frota_multas")
    itens = [_doc(item) for item in (consulta.stream() if todas else consulta.where("aberta", "==", True).stream())]
    itens.sort(key=lambda item: str(item.get("data_hora") or ""), reverse=True)
    sne = db.collection("frota_config").document("sne").get()
    return {"multas": itens[:200], "sne": _limpo(sne.to_dict()) if sne.exists else None}


@router.post("/frota/multas")
def lancar_multa_endpoint(payload: MultaItem, admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    return {"status": "success", "multa": _lancar_multa(db, payload, "manual", admin.get("name") or "")}


class MultaUpdate(BaseModel):
    status: Optional[str] = None
    condutor_user_id: Optional[str] = None


@router.put("/frota/multas/{multa_id}")
def atualizar_multa_endpoint(multa_id: str, payload: MultaUpdate, admin=Depends(gestor)):
    """Indicar o condutor (avisa a pessoa) ou mudar a situacao da multa."""
    db = _core().get_firestore_admin()
    referencia = db.collection("frota_multas").document(multa_id)
    snapshot = referencia.get()
    if not snapshot.exists:
        raise HTTPException(status_code=404, detail="Multa não encontrada.")
    multa = snapshot.to_dict() or {}
    campos: Dict[str, Any] = {"updated_at": _carimbo()}
    if payload.condutor_user_id:
        pessoa = db.collection("users").document(payload.condutor_user_id).get()
        if not pessoa.exists:
            raise HTTPException(status_code=404, detail="Condutor não encontrado.")
        nome = (pessoa.to_dict() or {}).get("name") or ""
        campos.update({"condutor_user_id": pessoa.id, "condutor_nome": nome, "status": "indicada",
                       "indicado_em": _hoje().isoformat(), "indicado_por": admin.get("name") or ""})
    if payload.status:
        if payload.status not in STATUS_MULTA:
            raise HTTPException(status_code=400, detail="Situação inválida.")
        campos["status"] = payload.status
    campos["aberta"] = campos.get("status", multa.get("status")) in ("nova", "indicada", "recurso")
    referencia.update(campos)
    if payload.condutor_user_id and multa.get("condutor_user_id") != payload.condutor_user_id:
        quando = str(multa.get("data_hora") or "")
        _avisar(db, [payload.condutor_user_id], "Multa: você foi indicado como condutor",
                f"{multa.get('descricao')} em {_data_br(quando)}"
                f"{', ' + multa['local'] if multa.get('local') else ''}. A gestão vai falar com você.",
                "frota_multa", multa_id, tela="veiculo")
    return {"status": "success", "multa": {"id": multa_id, **_limpo({**multa, **campos})}}


# --- AGENDA DE OFICINA ---

class AgendaRequest(BaseModel):
    placa: Optional[str] = None
    quando: Optional[str] = None          # AAAA-MM-DDTHH:MM
    tipo: Optional[str] = None
    servico: Optional[str] = None
    oficina: Optional[str] = None
    endereco: Optional[str] = None
    motorista_user_id: Optional[str] = None
    status: Optional[str] = None
    km: Optional[int] = None              # ao marcar como feito
    valor: Optional[float] = None


def _quando(valor) -> str:
    texto = str(valor or "").strip()[:16]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", texto):
        raise HTTPException(status_code=400, detail="Informe o dia e a hora da oficina.")
    try:
        datetime.fromisoformat(texto)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Dia ou hora inválidos.") from exc
    return texto


def _texto_agenda(item: dict) -> str:
    quando = str(item.get("quando") or "")
    return (f"{item.get('servico') or 'Manutenção'} da {item.get('veiculo_nome') or ''} {item.get('placa') or ''} "
            f"em {_data_br(quando)} às {quando[11:16]}"
            f"{' · ' + item['oficina'] if item.get('oficina') else ''}. Toque para confirmar.").replace("  ", " ")


@router.get("/frota/agenda")
def listar_agenda_endpoint(admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    return {"agenda": _agenda_aberta(db), "oficinas": _config(db)["oficinas"]}


@router.post("/frota/agenda")
def criar_agenda_endpoint(payload: AgendaRequest, admin=Depends(gestor)):
    """A gestao marca a manutencao; o motorista recebe dia, hora e oficina."""
    db = _core().get_firestore_admin()
    hoje = _hoje()
    veiculo = _veiculo(db, _placa(payload.placa))
    quando = _quando(payload.quando)
    tipo = payload.tipo if payload.tipo in TIPOS_MANUTENCAO else "outro"
    motorista_id, motorista_nome = payload.motorista_user_id, ""
    if motorista_id:
        pessoa = db.collection("users").document(motorista_id).get()
        if not pessoa.exists:
            raise HTTPException(status_code=404, detail="Motorista não encontrado.")
        motorista_nome = (pessoa.to_dict() or {}).get("name") or ""
    else:
        com = _com_hoje(veiculo, hoje)
        if com:
            motorista_id, motorista_nome = com["user_id"], com["nome"] or ""
    registro = {
        "placa": veiculo["placa"], "veiculo_nome": veiculo.get("nome"), "quando": quando,
        "tipo": tipo, "servico": _texto(payload.servico, 120) or NOMES_MANUTENCAO[tipo],
        # Oficinas e enderecos ainda nao foram cadastrados: campos livres.
        "oficina": _texto(payload.oficina, 80), "endereco": _texto(payload.endereco, 160),
        "motorista_user_id": motorista_id, "motorista_nome": motorista_nome,
        "status": "aguardando" if motorista_id else "confirmado", "aberto": True,
        "criado_por": admin.get("name") or "", "created_at": _carimbo(), "updated_at": _carimbo(),
    }
    referencia = db.collection("frota_agenda").document()
    referencia.set(registro)
    if motorista_id:
        _avisar(db, [motorista_id], "Oficina agendada", _texto_agenda(registro),
                "frota_agenda", referencia.id, tela="veiculo")
    return {"status": "success", "agendamento": {"id": referencia.id, **_limpo(registro)}}


@router.put("/frota/agenda/{agenda_id}")
def atualizar_agenda_endpoint(agenda_id: str, payload: AgendaRequest, admin=Depends(gestor)):
    """Remarcar, cancelar ou marcar como feito (que lanca a manutencao)."""
    db = _core().get_firestore_admin()
    referencia = db.collection("frota_agenda").document(agenda_id)
    snapshot = referencia.get()
    if not snapshot.exists:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")
    atual = snapshot.to_dict() or {}
    campos: Dict[str, Any] = {"updated_at": _carimbo()}
    remarcado = False
    if payload.quando and _quando(payload.quando) != atual.get("quando"):
        campos["quando"] = _quando(payload.quando)
        remarcado = True
    for nome, limite in (("servico", 120), ("oficina", 80), ("endereco", 160)):
        valor = getattr(payload, nome)
        if valor is not None:
            campos[nome] = _texto(valor, limite)
    if payload.status:
        if payload.status not in STATUS_AGENDA:
            raise HTTPException(status_code=400, detail="Situação inválida.")
        campos["status"] = payload.status
        campos["aberto"] = payload.status not in ("feito", "cancelado")
    elif remarcado and atual.get("motorista_user_id"):
        campos["status"] = "aguardando"
        campos["aberto"] = True
    referencia.update(campos)
    novo = {**atual, **campos}
    motorista_id = atual.get("motorista_user_id")
    if motorista_id and remarcado and novo.get("aberto"):
        _avisar(db, [motorista_id], "Oficina remarcada", _texto_agenda(novo), "frota_agenda", agenda_id, tela="veiculo")
    if motorista_id and campos.get("status") == "cancelado":
        _avisar(db, [motorista_id], "Oficina cancelada",
                f"A ida à oficina de {_data_br(atual.get('quando'))} foi cancelada.", "frota_agenda", agenda_id,
                tela="veiculo")
    if campos.get("status") == "feito" and atual.get("status") != "feito":
        _lancar_manutencao(db, ManutencaoItem(
            id=f"agenda-{agenda_id}", placa=atual["placa"], data=str(novo.get("quando"))[:10],
            tipo=atual.get("tipo") or "outro", descricao=novo.get("servico"), km=payload.km,
            valor=payload.valor, oficina=novo.get("oficina"),
        ), "agenda", admin.get("name") or "")
    return {"status": "success", "agendamento": {"id": agenda_id, **_limpo(novo)}}


# --- FOTOS PERIODICAS, CUSTOS, CONFIGURACAO, MOTORISTAS ---

@router.get("/frota/fotos-periodicas")
def fotos_periodicas_endpoint(admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    hoje = _hoje()
    ordem = {"atrasada": 0, "nunca": 1, "vence_hoje": 2, "em_dia": 3}
    itens = [{
        "placa": item["placa"], "nome": item.get("nome"), "tipo": item.get("tipo"),
        "quinzenal": situacao_quinzenal(item, hoje), "por": item.get("quinzenal_por"),
        "com": _com_hoje(item, hoje), "km_atual": item.get("km_atual"),
    } for item in _veiculos(db)]
    itens.sort(key=lambda item: (ordem.get(item["quinzenal"]["status"], 9),
                                 -(item["quinzenal"]["dias_atraso"] or 0), str(item["nome"])))
    return {"hoje": hoje.isoformat(), "veiculos": itens}


@router.get("/frota/fotos")
def listar_fotos_endpoint(placa: str, mes: Optional[str] = None, admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    fotos = _do_mes(db, "frota_fotos", _placa(placa), [_mes(mes)])
    fotos.sort(key=lambda item: (str(item.get("dia") or ""), str(item.get("id"))), reverse=True)
    return {"fotos": fotos}


def custos_do_mes(db, mes: str) -> dict:
    """Custo por km: combustivel, manutencao e multas do mes / km rodado no
    mes (leituras do painel e odometro das notas)."""
    veiculos = _veiculos(db, so_ativos=False)
    somas: Dict[str, Dict[str, float]] = {}
    for colecao, chave in (("frota_abastecimentos", "combustivel"), ("frota_manutencoes", "manutencao"),
                           ("frota_multas", "multas")):
        for item in _do_mes(db, colecao, None, [mes]):
            if colecao == "frota_multas" and item.get("status") == "cancelada":
                continue
            placa = item.get("placa") or ""
            somas.setdefault(placa, {"combustivel": 0.0, "manutencao": 0.0, "multas": 0.0})
            somas[placa][chave] += float(item.get("valor") or 0)
    linhas = []
    for veiculo in veiculos:
        gasto = somas.get(veiculo["placa"], {"combustivel": 0.0, "manutencao": 0.0, "multas": 0.0})
        faixa = (veiculo.get("km_mes") or {}).get(mes) or {}
        km = max(0, int((faixa.get("fim") or 0) - (faixa.get("ini") or 0)))
        total = round(sum(gasto.values()), 2)
        if veiculo.get("ativo") is False and not total and not km:
            continue
        linhas.append({
            "placa": veiculo["placa"], "nome": veiculo.get("nome"), "tipo": veiculo.get("tipo"),
            "km": km, "total": total, **{chave: round(valor, 2) for chave, valor in gasto.items()},
            "custo_km": round(total / km, 2) if km and total else None,
        })
    km_total = sum(item["km"] for item in linhas if item["custo_km"] is not None)
    gasto_com_km = sum(item["total"] for item in linhas if item["custo_km"] is not None)
    media = round(gasto_com_km / km_total, 2) if km_total else None
    com_custo = [item for item in linhas if item["custo_km"] is not None]
    mais_caro = max((item["custo_km"] for item in com_custo), default=None)
    for item in linhas:
        custo = item["custo_km"]
        if custo is None or media is None:
            item["faixa"] = "sem_dado"
        elif len(com_custo) > 1 and custo == mais_caro and custo > media * 1.15:
            item["faixa"] = "mais_caro"
        elif custo > media * 1.15:
            item["faixa"] = "acima"
        elif custo < media * 0.75:
            item["faixa"] = "economico"
        else:
            item["faixa"] = "na_media"
    linhas.sort(key=lambda item: (item["custo_km"] is None, -(item["custo_km"] or 0), -item["total"]))
    total = round(sum(item["total"] for item in linhas), 2)
    partes = {chave: round(sum(item[chave] for item in linhas), 2) for chave in ("combustivel", "manutencao", "multas")}
    return {
        "mes": mes, "nome_mes": _nome_mes(mes), "custo_medio_km": media, "gasto_total": total,
        "km_total": sum(item["km"] for item in linhas), "partes": partes,
        "percentuais": {chave: round(valor * 100 / total) if total else 0 for chave, valor in partes.items()},
        "veiculos": linhas,
    }


@router.get("/frota/custos")
def custos_endpoint(mes: Optional[str] = None, admin=Depends(gestor)):
    return custos_do_mes(_core().get_firestore_admin(), _mes(mes))


class ConfigRequest(BaseModel):
    seguro: Optional[Dict[str, str]] = None
    relatorio_emails: Optional[List[str]] = None
    oficinas: Optional[List[Dict[str, str]]] = None


@router.get("/frota/config")
def ler_config_endpoint(admin=Depends(gestor)):
    return _config(_core().get_firestore_admin())


@router.put("/frota/config")
def salvar_config_endpoint(payload: ConfigRequest, admin=Depends(gestor)):
    """Seguradora e telefones, quem recebe o relatorio e as oficinas."""
    db = _core().get_firestore_admin()
    atual = _config(db)
    if payload.seguro is not None:
        atual["seguro"] = {chave: _texto(payload.seguro.get(chave), 80) for chave in CONFIG_PADRAO["seguro"]}
    if payload.relatorio_emails is not None:
        emails = [str(item).strip().lower() for item in payload.relatorio_emails if str(item).strip()]
        ruins = [item for item in emails if not _EMAIL_RE.fullmatch(item)]
        if ruins:
            raise HTTPException(status_code=400, detail=f"E-mail inválido: {ruins[0]}")
        atual["relatorio_emails"] = list(dict.fromkeys(emails))[:10]
    if payload.oficinas is not None:
        atual["oficinas"] = [
            {"nome": _texto(item.get("nome"), 80), "endereco": _texto(item.get("endereco"), 160),
             "telefone": _texto(item.get("telefone"), 30)}
            for item in payload.oficinas[:30] if _texto(item.get("nome"), 80)
        ]
    db.collection("frota_config").document("geral").set({**atual, "updated_at": _carimbo(),
                                                         "updated_by": admin.get("name") or ""})
    return atual


@router.get("/frota/motoristas")
def listar_motoristas_endpoint(admin=Depends(gestor)):
    """Quem usa veiculo da frota (todos os ativos, menos os desmarcados)."""
    db = _core().get_firestore_admin()
    pessoas = []
    for item in db.collection("users").stream():
        dados = item.to_dict() or {}
        if dados.get("disabled") is True:
            continue
        pessoas.append({"id": item.id, "nome": dados.get("name") or "", "motorista": e_motorista(dados),
                        "definido": isinstance(dados.get("frota_motorista"), bool)})
    pessoas.sort(key=lambda item: _sem_acento(item["nome"]))
    return {"pessoas": pessoas}


class MotoristaRequest(BaseModel):
    motorista: bool


@router.put("/frota/motoristas/{user_id}")
def marcar_motorista_endpoint(user_id: str, payload: MotoristaRequest, admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    referencia = db.collection("users").document(user_id)
    if not referencia.get().exists:
        raise HTTPException(status_code=404, detail="Pessoa não encontrada.")
    referencia.update({"frota_motorista": payload.motorista})
    return {"status": "success", "motorista": payload.motorista}


# --- RELATORIO MENSAL ---

def resumo_do_mes(db, mes: str) -> dict:
    custos = custos_do_mes(db, mes)
    manutencoes = _do_mes(db, "frota_manutencoes", None, [mes])
    multas = [item for item in _do_mes(db, "frota_multas", None, [mes]) if item.get("status") != "cancelada"]
    hoje = _hoje()
    veiculos = _veiculos(db)
    em_dia = sum(1 for item in veiculos if situacao_quinzenal(item, hoje)["status"] in ("em_dia", "vence_hoje"))
    return {
        "mes": mes, "nome_mes": custos["nome_mes"],
        "gasto_total": custos["gasto_total"], "km_total": custos["km_total"],
        "custo_medio_km": custos["custo_medio_km"], "partes": custos["partes"],
        "percentuais": custos["percentuais"],
        "manutencoes": len(manutencoes),
        "multas": len(multas),
        "multas_indicadas": sum(1 for item in multas if item.get("status") == "indicada"),
        "fotos_em_dia_pct": round(em_dia * 100 / len(veiculos)) if veiculos else 0,
        "veiculos": custos["veiculos"],
        "lista_manutencoes": sorted(manutencoes, key=lambda item: str(item.get("data") or "")),
    }


def _latin(texto) -> str:
    """As fontes embutidas do PDF so tem Latin-1 (cobre o portugues)."""
    return str(texto if texto is not None else "").replace("·", "-").encode("latin-1", "replace").decode("latin-1")


def gerar_pdf_relatorio(resumo: dict, destino: str) -> None:
    """PDF do relatorio da diretoria (fpdf2: livre, sem servico externo)."""
    from fpdf import FPDF
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()
    vinho = (139, 0, 0)
    pdf.set_text_color(*vinho)
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, _latin(f"Relatório da frota - {resumo['nome_mes']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(90, 82, 80)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, _latin("VMac Engenharia - gerado pelo app do Ponto"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    def linha(rotulo: str, valor: str) -> None:
        pdf.set_text_color(31, 31, 31)
        pdf.set_font("Helvetica", "", 11)
        pdf.cell(70, 7, _latin(rotulo))
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, _latin(valor), new_x="LMARGIN", new_y="NEXT")

    media = resumo.get("custo_medio_km")
    linha("Gasto total", _reais(resumo["gasto_total"]))
    linha("Km rodados", _milhar(resumo["km_total"]))
    linha("Custo médio", f"{_reais(media)}/km" if media is not None else "sem km registrado no mês")
    linha("Manutenções feitas", str(resumo["manutencoes"]))
    linha("Multas", f"{resumo['multas']} ({resumo['multas_indicadas']} com condutor indicado)")
    linha("Fotos quinzenais em dia", f"{resumo['fotos_em_dia_pct']}% dos veículos")
    partes, pct = resumo["partes"], resumo["percentuais"]
    linha("Combustível", f"{_reais(partes['combustivel'])} ({pct['combustivel']}%)")
    linha("Manutenção", f"{_reais(partes['manutencao'])} ({pct['manutencao']}%)")
    linha("Multas (valor)", f"{_reais(partes['multas'])} ({pct['multas']}%)")
    pdf.ln(5)

    pdf.set_text_color(*vinho)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, _latin("Custo por veículo"), new_x="LMARGIN", new_y="NEXT")
    colunas = [("Veículo", 52), ("Placa", 24), ("Km", 20), ("Combust.", 26), ("Manut.", 24), ("Multas", 22), ("R$/km", 20)]
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(238, 228, 224)
    pdf.set_text_color(31, 31, 31)
    for titulo, largura in colunas:
        pdf.cell(largura, 7, _latin(titulo), border=1, fill=True)
    pdf.ln()
    pdf.set_font("Helvetica", "", 9)
    maior = max((item["custo_km"] or 0 for item in resumo["veiculos"]), default=0)
    for item in resumo["veiculos"]:
        valores = [
            item.get("nome") or "", item["placa"], _milhar(item["km"]), _reais(item["combustivel"]),
            _reais(item["manutencao"]), _reais(item["multas"]),
            f"{item['custo_km']:.2f}".replace(".", ",") if item["custo_km"] is not None else "-",
        ]
        for (_, largura), valor in zip(colunas, valores):
            pdf.cell(largura, 6.5, _latin(valor), border=1)
        pdf.ln()
    if maior:
        # Barras do custo por km: a comparacao que a diretoria olha primeiro.
        pdf.ln(5)
        pdf.set_text_color(*vinho)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 8, _latin("Custo por km (R$)"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)
        pdf.set_text_color(31, 31, 31)
        for item in resumo["veiculos"]:
            if item["custo_km"] is None:
                continue
            y = pdf.get_y()
            pdf.cell(52, 6, _latin(f"{item.get('nome') or ''} {item['placa']}"))
            pdf.set_fill_color(*vinho)
            pdf.rect(64, y + 1.2, max(1.0, 100 * item["custo_km"] / maior), 3.6, style="F")
            pdf.set_x(168)
            pdf.cell(0, 6, _latin(f"{item['custo_km']:.2f}".replace(".", ",")), new_x="LMARGIN", new_y="NEXT")
    if resumo["lista_manutencoes"]:
        pdf.ln(5)
        pdf.set_text_color(*vinho)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 8, _latin("Manutenções do mês"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)
        pdf.set_text_color(31, 31, 31)
        for item in resumo["lista_manutencoes"]:
            pdf.cell(0, 6, _latin(
                f"{_data_br(item.get('data'))}  {item.get('placa')}  {item.get('descricao')}  "
                f"{_reais(item.get('valor') or 0)}"), new_x="LMARGIN", new_y="NEXT")
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    pdf.output(destino)


def _pdf_relatorio(mes: str) -> str:
    return _caminho(os.path.join("relatorios", f"frota-{mes}.pdf"))


def enviar_relatorio_por_email(mes: str, resumo: dict, destinatarios: List[str]) -> str:
    """Manda o PDF pelo mesmo Gmail dos backups. Devolve "ok" ou o motivo de
    nao ter enviado (sem destinatario, SMTP desligado)."""
    core = _core()
    if not destinatarios:
        return "sem destinatários cadastrados"
    if not core.MAIL_PASSWORD or core.MAIL_PASSWORD == "mude-me":
        return "e-mail do servidor não configurado"
    import smtplib
    from email.message import EmailMessage
    try:
        mensagem = EmailMessage()
        mensagem["Subject"] = f"Relatório da frota - {resumo['nome_mes']}"
        mensagem["From"] = core.MAIL_FROM
        mensagem["To"] = ", ".join(destinatarios)
        media = resumo.get("custo_medio_km")
        mensagem.set_content(
            f"Relatório da frota de {resumo['nome_mes']} em anexo.\n\n"
            f"Gasto total: {_reais(resumo['gasto_total'])}\n"
            f"Km rodados: {_milhar(resumo['km_total'])}\n"
            f"Custo médio: {(_reais(media) + '/km') if media is not None else 'sem km registrado'}\n"
            f"Manutenções feitas: {resumo['manutencoes']}\n"
            f"Multas: {resumo['multas']} ({resumo['multas_indicadas']} indicadas)\n"
            f"Fotos em dia: {resumo['fotos_em_dia_pct']}%\n\n"
            "Enviado automaticamente pelo app do Ponto (aba Frota)."
        )
        with open(_pdf_relatorio(mes), "rb") as arquivo:
            mensagem.add_attachment(arquivo.read(), maintype="application", subtype="pdf",
                                    filename=f"frota-{mes}.pdf")
        with smtplib.SMTP(core.MAIL_SERVER, core.MAIL_PORT, timeout=60) as servidor:
            servidor.starttls()
            servidor.login(core.MAIL_USERNAME, core.MAIL_PASSWORD)
            servidor.send_message(mensagem)
        return "ok"
    except Exception as exc:  # noqa: BLE001
        return f"falha no envio: {exc}"


def gerar_relatorio(db, mes: str, enviar: bool = True) -> dict:
    resumo = resumo_do_mes(db, mes)
    gerar_pdf_relatorio(resumo, _pdf_relatorio(mes))
    destinatarios = _config(db)["relatorio_emails"]
    envio = enviar_relatorio_por_email(mes, resumo, destinatarios) if enviar else "não solicitado"
    registro = {
        "mes": mes, "nome_mes": resumo["nome_mes"],
        "resumo": {chave: resumo[chave] for chave in (
            "gasto_total", "km_total", "custo_medio_km", "manutencoes", "multas", "multas_indicadas",
            "fotos_em_dia_pct", "partes", "percentuais")},
        "gerado_em": _agora_iso(), "envio": envio,
        "enviado_em": _agora_iso() if envio == "ok" else None,
        "enviado_para": destinatarios if envio == "ok" else [],
        "updated_at": _carimbo(),
    }
    db.collection("frota_relatorios").document(mes).set(registro)
    return _limpo(registro)


@router.get("/frota/relatorios")
def listar_relatorios_endpoint(admin=Depends(gestor)):
    db = _core().get_firestore_admin()
    itens = sorted((_doc(item) for item in db.collection("frota_relatorios").stream()),
                   key=lambda item: item["id"], reverse=True)
    return {"relatorios": itens[:24], "emails": _config(db)["relatorio_emails"],
            "mes_anterior": _mes_anterior(_hoje().strftime("%Y-%m"))}


@router.post("/frota/relatorios/{mes}/gerar")
def gerar_relatorio_endpoint(mes: str, enviar: bool = False, admin=Depends(gestor)):
    """Gera (ou refaz) o relatorio do mes; com enviar=true, manda por e-mail."""
    mes = _mes(mes)
    if mes > _hoje().strftime("%Y-%m"):
        raise HTTPException(status_code=400, detail="Este mês ainda não começou.")
    return {"status": "success", "relatorio": gerar_relatorio(_core().get_firestore_admin(), mes, enviar=enviar)}


@router.get("/frota/relatorios/{mes}/pdf")
def baixar_relatorio_endpoint(mes: str, admin=Depends(gestor)):
    caminho = _pdf_relatorio(_mes(mes))
    if not os.path.isfile(caminho):
        raise HTTPException(status_code=404, detail="Relatório ainda não gerado.")
    return FileResponse(caminho, media_type="application/pdf", filename=f"frota-{mes}.pdf")


# --- INTEGRACAO (sistema de notas e robo do SNE) ---

class LoteAbastecimentos(BaseModel):
    abastecimentos: List[AbastecimentoItem]


class LoteManutencoes(BaseModel):
    manutencoes: List[ManutencaoItem]


class LoteMultas(BaseModel):
    multas: List[MultaItem]


def _em_lote(itens, lancar) -> dict:
    """Cada item por si: um com erro nao derruba o resto do lote."""
    aceitos, recusados = [], []
    for posicao, item in enumerate(itens[:500]):
        try:
            resultado = lancar(item)
            aceitos.append({"id": resultado["id"], "novo": resultado["novo"]})
        except HTTPException as exc:
            recusados.append({"posicao": posicao, "placa": getattr(item, "placa", None), "motivo": exc.detail})
    return {"status": "success", "aceitos": aceitos, "recusados": recusados}


@router.post("/internal/frota/abastecimentos")
def interno_abastecimentos_endpoint(payload: LoteAbastecimentos, request: Request):
    """Sistema de notas -> Frota: abastecimentos lidos das notas."""
    _exige_chave_interna(request)
    db = _core().get_firestore_admin()
    return _em_lote(payload.abastecimentos, lambda item: _lancar_abastecimento(db, item, "notas", "Sistema de notas"))


@router.post("/internal/frota/manutencoes")
def interno_manutencoes_endpoint(payload: LoteManutencoes, request: Request):
    """Sistema de notas -> Frota: historico de manutencao."""
    _exige_chave_interna(request)
    db = _core().get_firestore_admin()
    return _em_lote(payload.manutencoes, lambda item: _lancar_manutencao(db, item, "notas", "Sistema de notas"))


@router.post("/internal/frota/multas")
def interno_multas_endpoint(payload: LoteMultas, request: Request):
    """Ponto de entrada do robo do SNE (ainda nao construido): ele lanca aqui
    as multas novas. O login por e-CNPJ A1 vem depois."""
    _exige_chave_interna(request)
    db = _core().get_firestore_admin()
    resultado = _em_lote(payload.multas, lambda item: _lancar_multa(db, item, "sne", "Robô do SNE"))
    db.collection("frota_config").document("sne").set({
        "sessao_ok": True, "ultima_sincronizacao": _agora_iso(), "detalhe": "", "updated_at": _carimbo()})
    return resultado


class StatusSne(BaseModel):
    sessao_ok: bool
    detalhe: Optional[str] = None


@router.post("/internal/frota/sne/status")
def interno_status_sne_endpoint(payload: StatusSne, request: Request):
    """O robo avisa como esta a sessao no SNE. Quando ela cai, a gestao e
    avisada uma vez (na mudanca de ok para caida)."""
    _exige_chave_interna(request)
    db = _core().get_firestore_admin()
    referencia = db.collection("frota_config").document("sne")
    anterior = referencia.get()
    estava_ok = (anterior.to_dict() or {}).get("sessao_ok") is not False if anterior.exists else True
    referencia.set({
        **((anterior.to_dict() or {}) if anterior.exists else {}),
        "sessao_ok": payload.sessao_ok, "detalhe": _texto(payload.detalhe, 200),
        "verificado_em": _agora_iso(), "updated_at": _carimbo(),
    })
    if estava_ok and not payload.sessao_ok:
        _avisar(db, _gestores(db), "Multas: a consulta ao SNE parou",
                "A sessão do robô no SNE caiu. As multas novas não entram até alguém entrar de novo.",
                "frota_sne", "sne")
    return {"status": "success"}


# --- JOBS (sobem no lifespan do main.py) ---

def enviar_lembretes_do_dia(db, hoje: date) -> dict:
    """Uma vez por dia: fotos quinzenais vencidas (para quem esta ou esteve
    por ultimo com o veiculo) e troca de oleo chegando (para a gestao)."""
    marcador = db.collection("frota_lembretes").document(hoje.isoformat())
    try:
        marcador.create({"created_at": _carimbo(), "dia": hoje.isoformat()})
    except _core().AlreadyExists:
        return {"enviado": False}
    fotos, oleo = [], []
    for veiculo in _veiculos(db):
        quinzenal = situacao_quinzenal(veiculo, hoje)
        if quinzenal["status"] in ("vence_hoje", "atrasada", "nunca"):
            com = _com_hoje(veiculo, hoje)
            ultimos = veiculo.get("ultimos_motoristas") or {}
            alvo = (com or {}).get("user_id") or (max(ultimos, key=lambda uid: ultimos[uid]) if ultimos else None)
            if alvo:
                titulo = ("Fotos quinzenais vencem hoje" if quinzenal["status"] == "vence_hoje"
                          else "Fotos quinzenais pendentes")
                _avisar(db, [alvo], titulo,
                        f"Envie a foto do painel e dos 4 pneus da {_rotulo(veiculo)}.",
                        "frota_fotos", veiculo["placa"], tela="veiculo")
            if quinzenal["status"] == "atrasada":
                fotos.append(_rotulo(veiculo))
        situacao = situacao_oleo(veiculo)
        if situacao["status"] in ("urgente", "vencida"):
            oleo.append(f"{_rotulo(veiculo)} ({'vencida' if situacao['status'] == 'vencida' else 'faltam ' + _milhar(situacao['faltam_km']) + ' km'})")
    if oleo or fotos:
        partes = []
        if oleo:
            partes.append("Troca de óleo: " + ", ".join(oleo) + ".")
        if fotos:
            partes.append("Fotos atrasadas: " + ", ".join(fotos) + ".")
        _avisar(db, _gestores(db), "Frota: atenção hoje", " ".join(partes), "frota_resumo", hoje.isoformat())
    return {"enviado": True, "oleo": oleo, "fotos": fotos}


def gerar_relatorio_pendente(db, hoje: date) -> Optional[dict]:
    """Todo dia 1 (ou no primeiro dia em que o servidor estiver no ar): o
    relatorio do mes anterior, uma vez."""
    mes = _mes_anterior(hoje.strftime("%Y-%m"))
    if db.collection("frota_relatorios").document(mes).get().exists:
        return None
    # So depois que a frota existe: servidor novo nao gera relatorio vazio.
    if not any(True for _ in db.collection("frota_veiculos").stream()):
        return None
    return gerar_relatorio(db, mes, enviar=True)


_feito_hoje: Dict[str, str] = {}


def rodar_jobs(agora: datetime) -> None:
    """Chamado pelo loop a cada 30 min. A memoria do processo evita reler os
    marcadores do Firestore a cada rodada (cota de leituras)."""
    hoje = agora.date()
    db = _core().get_firestore_admin()
    if _feito_hoje.get("relatorio") != hoje.isoformat():
        gerar_relatorio_pendente(db, hoje)
        _feito_hoje["relatorio"] = hoje.isoformat()
    if agora.hour >= LEMBRETE_HORA and _feito_hoje.get("lembretes") != hoje.isoformat():
        # Sem frota cadastrada nao ha o que lembrar (e nada e criado sozinho).
        if any(True for _ in db.collection("frota_veiculos").stream()):
            enviar_lembretes_do_dia(db, hoje)
        _feito_hoje["lembretes"] = hoje.isoformat()


async def frota_loop() -> None:
    import asyncio
    while True:
        try:
            await asyncio.to_thread(rodar_jobs, _core()._local_now())
        except Exception as exc:  # noqa: BLE001
            print(f"[frota] job: {exc}")
        await asyncio.sleep(JOB_INTERVALO_SEGUNDOS)
