"""Preparo do Firebase do AMBIENTE DE TESTES, rodado dentro do container do
backend de testes por deploy/instalar-teste.sh (16/12/2026):

  python teste_firebase.py regras /tmp/firestore.rules /tmp/firestore.indexes.json
  python teste_firebase.py admin        (le e-mail, senha e nome da entrada padrao)

Usa a chave da conta de servico que o backend ja usa. Recusa o projeto de
producao: aqui so entra projeto de testes.
"""
import json
import os
import sys

PRODUCAO = "ponto-vmac"
CHAVE = os.getenv("FIREBASE_SERVICE_ACCOUNT_PATH", "/app/service-account.json")


def _projeto() -> str:
    with open(CHAVE, encoding="utf-8") as arquivo:
        projeto = json.load(arquivo).get("project_id", "")
    if not projeto or projeto == PRODUCAO:
        sys.exit(f"Projeto '{projeto}' recusado: este script so mexe no Firebase de testes.")
    esperado = os.getenv("FIREBASE_PROJECT_ID", "")
    if esperado and esperado != projeto:
        sys.exit(f"A chave e do projeto '{projeto}', mas o backend/.env diz '{esperado}'.")
    return projeto


def _sessao():
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account

    credencial = service_account.Credentials.from_service_account_file(
        CHAVE, scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    return AuthorizedSession(credencial)


def _erro(resposta) -> str:
    try:
        return resposta.json().get("error", {}).get("message", resposta.text)
    except ValueError:
        return resposta.text


def regras(caminho_regras: str, caminho_indices: str) -> None:
    projeto = _projeto()
    sessao = _sessao()
    base = f"https://firebaserules.googleapis.com/v1/projects/{projeto}"
    with open(caminho_regras, encoding="utf-8") as arquivo:
        conteudo = arquivo.read()
    criado = sessao.post(
        f"{base}/rulesets",
        json={"source": {"files": [{"name": "firestore.rules", "content": conteudo}]}},
        timeout=60,
    )
    if criado.status_code != 200:
        sys.exit(f"Regras NAO publicadas ({criado.status_code}): {_erro(criado)}")
    conjunto = criado.json()["name"]
    nome = f"projects/{projeto}/releases/cloud.firestore"
    publicado = sessao.patch(
        f"{base}/releases/cloud.firestore",
        json={"release": {"name": nome, "rulesetName": conjunto}},
        timeout=60,
    )
    if publicado.status_code == 404:
        publicado = sessao.post(
            f"{base}/releases", json={"name": nome, "rulesetName": conjunto}, timeout=60,
        )
    if publicado.status_code != 200:
        sys.exit(f"Regras NAO publicadas ({publicado.status_code}): {_erro(publicado)}")
    print(f"Regras do Firestore publicadas em {projeto}.")

    # Indices: falha aqui nao derruba a instalacao (da para criar pelo link
    # que o proprio Firestore mostra no erro da consulta).
    try:
        with open(caminho_indices, encoding="utf-8") as arquivo:
            indices = json.load(arquivo).get("indexes", [])
    except (OSError, ValueError):
        indices = []
    for indice in indices:
        grupo = indice["collectionGroup"]
        resposta = sessao.post(
            f"https://firestore.googleapis.com/v1/projects/{projeto}/databases/(default)"
            f"/collectionGroups/{grupo}/indexes",
            json={"queryScope": indice.get("queryScope", "COLLECTION"), "fields": indice["fields"]},
            timeout=60,
        )
        if resposta.status_code == 200:
            print(f"Indice de {grupo} pedido (fica pronto em alguns minutos).")
        elif resposta.status_code == 409:
            print(f"Indice de {grupo} ja existe.")
        else:
            print(f"AVISO: indice de {grupo} nao criado ({resposta.status_code}): {_erro(resposta)}")


def admin() -> None:
    email = sys.stdin.readline().strip().lower()
    senha = sys.stdin.readline().rstrip("\n")
    nome = sys.stdin.readline().strip() or "Administrador de testes"
    if "@" not in email or len(senha) < 6:
        sys.exit("E-mail invalido ou senha com menos de 6 caracteres.")

    import firebase_admin
    from firebase_admin import auth, credentials, firestore

    projeto = _projeto()
    firebase_admin.initialize_app(credentials.Certificate(CHAVE), {"projectId": projeto})

    try:
        conta = auth.get_user_by_email(email)
        auth.update_user(conta.uid, password=senha, display_name=nome)
        print("A conta ja existia: a senha foi trocada.")
    except auth.UserNotFoundError:
        conta = auth.create_user(email=email, password=senha, display_name=nome)
    firestore.client().collection("users").document(conta.uid).set({
        "uid": conta.uid,
        "email": email,
        "name": nome,
        "role": "admin",
        "job_title": "Administrador",
        "disabled": False,
        "must_change_password": False,
        "created_at": firestore.SERVER_TIMESTAMP,
        "created_by_name": "instalar-teste.sh",
    }, merge=True)
    print(f"Administrador de testes pronto em {projeto}: {email}")


if __name__ == "__main__":
    comando = sys.argv[1] if len(sys.argv) > 1 else ""
    if comando == "regras" and len(sys.argv) == 4:
        regras(sys.argv[2], sys.argv[3])
    elif comando == "admin":
        admin()
    else:
        sys.exit(__doc__)
