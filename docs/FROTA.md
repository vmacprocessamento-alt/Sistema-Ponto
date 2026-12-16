# Aba Frota

Controle dos veículos da empresa dentro do app do Ponto (15/12/2026). Tudo
gratuito: os registros ficam no Firestore (plano Spark) e as fotos e
documentos no disco do VPS.

## Quem vê o quê

| Quem | O que aparece |
|---|---|
| Motorista | Aba **Veículo**: o veículo do dia, o que falta fazer, oficina agendada, CRLV e telefones da assistência. Letras e botões grandes. |
| Gestão (admin e gestor) | Aba **Frota**: saúde da frota, ficha de cada veículo, manutenção, multas, fotos periódicas, custo por km, agenda de oficina, relatório mensal, seguro e motoristas. |

**Motorista** é todo colaborador ativo, menos Yan, Cauã e Rodrigo Rodrigues
(outro Rodrigo dirige). A tela Frota > Motoristas muda isso pessoa a pessoa
(`users.frota_motorista`). A regra está em `backend/frota.py` (`e_motorista`)
e repetida em `frontend/lib/utils/frota.dart` (`usaVeiculoDaFrota`) só para
decidir se a aba aparece; quem manda é o backend.

## O que o motorista faz

1. **Bate a entrada.** O ponto é gravado primeiro. Depois o app pergunta o
   veículo e abre o checklist: pneus e luzes, dano ou barulho novo, foto do
   painel e o km digitado. Problema apontado avisa a gestão na hora.
2. **Pausas:** nada.
3. **Bate a saída do dia.** Só a foto do painel com o km.
4. **A cada 15 dias:** 5 fotos (painel e os 4 pneus), pela aba Veículo. Quem
   atrasa recebe lembrete às 8h.

A Frota nunca impede a batida de ponto: se o servidor não responder, o pedido
fica para a aba Veículo. Quem trabalha no modo diária faz o checklist pela aba
Veículo (o app não abre a pergunta sozinho depois da diária).

### Sem internet

As fotos são reduzidas no próprio celular (1600 px, JPEG) antes de enviar. Sem
rede, o envio fica guardado no aparelho (IndexedDB, banco `vmac-frota`) e sobe
sozinho a cada 60 s ou quando a internet volta, na ordem em que foi feito. O
`client_id` gerado no aparelho vira o id do registro, então reenviar não
duplica. Se o IndexedDB do navegador travar (acontece no Safari do iPhone), a
fila cai para a memória e vale enquanto o app estiver aberto.

### Km

O motorista digita o km junto com a foto do painel. A leitura automática da
foto (OCR) não foi ligada: não há opção gratuita confiável rodando no VPS. O
ponto de encaixe é `ler_km_da_foto()` em `backend/frota.py`. Km menor que o
último registrado é guardado com a marca `regrediu` e não baixa o km do
veículo.

## Regras

- **Troca de óleo:** a cada 10.000 km (padrão), ajustável por veículo. Faixas:
  vencida, urgente (faltam até 1.000 km), em breve (até 2.500 km), em dia.
  Não há registro confiável da última troca de cada veículo, então a contagem
  **começa do zero no primeiro km lançado no app**. Quando a gestão informa a
  troca de verdade (ficha > Km e intervalos, ou uma manutenção de óleo), ela
  passa a valer. Sem nenhum km, o veículo aparece como "Falta dado".
- **Previsão:** km que faltam dividido pelo ritmo de km por dia das últimas 4
  semanas.
- **Custo por km:** combustível + manutenção + multas do mês, dividido pelos
  km rodados no mês (leituras do painel e odômetro das notas).
- **Multa:** ao entrar, já mostra quem estava com o veículo naquele dia pelo
  registro da batida. A gestão confirma o condutor e a pessoa é avisada.
- **Relatório mensal:** no dia 1º o backend gera o PDF do mês anterior e envia
  aos e-mails cadastrados (o mesmo Gmail dos backups). Sem e-mail cadastrado, o
  PDF fica só no app.

## Pendências para resolver depois

A aba Frota mostra um cartão "pendências para resolver" enquanto houver:
seguro sem seguradora cadastrada; veículo com o último CRLV de exercício
anterior ao ano atual, sem CRLV, ou sem o arquivo enviado; e a anotação livre
de cada veículo (`pendencia`), que a gestão escreve ou apaga na ficha > Docs.
Dois veículos já nascem com anotação: a Saveiro FHH3G21 (em transferência, só
ATPV-e) e a S10 PRE3B59 (documento em nome de terceiro).

## Dados

Coleções do Firestore, todas acessadas **só pelo backend** (Admin SDK). As
regras do Firestore não mudaram: elas já negam o que não está listado.

| Coleção | Conteúdo |
|---|---|
| `frota_veiculos/{placa}` | Cadastro, km atual, intervalos, CRLV, motorista de hoje |
| `frota_usos/{uid}_{dia}` | Quem usou qual veículo no dia, km de entrada e de saída |
| `frota_checklists` | Respostas do checklist da entrada |
| `frota_fotos` | Registro de cada foto (o arquivo fica no disco) |
| `frota_abastecimentos`, `frota_manutencoes`, `frota_multas` | Lançamentos |
| `frota_agenda` | Idas à oficina |
| `frota_config/geral` | Seguro, e-mails do relatório, oficinas |
| `frota_config/sne` | Situação do robô de multas |
| `frota_relatorios/{aaaa-mm}`, `frota_lembretes/{dia}` | Relatórios e controle dos lembretes |

Os 10 veículos de `VEICULOS_PADRAO` entram sozinhos na primeira abertura,
quando a coleção está vazia.

Arquivos em `FROTA_DATA_DIR` (padrão `/app/data/frota`, que no VPS é
`backend/data/frota`): `fotos/<placa>/<aaaa-mm>/<id>.jpg` e `_mini.jpg`,
`docs/<placa>/crlv.<ext>` e `relatorios/frota-<mes>.pdf`.

## Integrações (ainda desligadas)

Ficam desligadas enquanto `FROTA_API_SECRET` não estiver no `.env` do backend
(as rotas respondem 503). Com a chave, quem chama manda o cabeçalho
`X-Frota-Secret`.

| Rota | Quem chama | Corpo |
|---|---|---|
| `POST /internal/frota/abastecimentos` | Sistema de notas | `{"abastecimentos": [{"id", "placa", "data", "litros", "valor", "odometro", "posto"}]}` |
| `POST /internal/frota/manutencoes` | Sistema de notas | `{"manutencoes": [{"id", "placa", "data", "tipo", "descricao", "km", "valor", "oficina"}]}` |
| `POST /internal/frota/multas` | Robô do SNE | `{"multas": [{"placa", "data_hora", "descricao", "valor", "local", "auto", "orgao", "prazo_indicacao", "vencimento"}]}` |
| `POST /internal/frota/sne/status` | Robô do SNE | `{"sessao_ok": true, "detalhe": ""}` |

O `id` (da nota) ou o `auto` (da multa) evita duplicar no reenvio. A resposta
traz `aceitos` e `recusados`, item a item.

**Robô do SNE:** só o ponto de entrada está pronto. O robô em si (navegador
sem tela, login com o certificado e-CNPJ A1) depende do certificado e fica para
depois. Até lá, a gestão lança as multas pela tela.

## Backup das fotos

O backup do Firestore que já existe leva os registros `frota_*`. Os arquivos
vão por `deploy/backup-frota-fotos.sh` (rclone para o Google Drive, gratuito),
que **ainda não está ligado**. Para ligar, no VPS:

```bash
sudo apt install rclone
rclone config          # cria o remoto "gdrive" (autorização única do Google)
crontab -e             # 0 3 * * 0  bash /opt/ponto/deploy/backup-frota-fotos.sh >> /var/log/backup-frota.log 2>&1
```

## O que já vem preenchido e o que falta

Já vem no cadastro inicial (16/12/2026): RENAVAM e UF dos 10 veículos e o
exercício do último CRLV, tirados dos CRLV-e da pasta "Frota VMac" do Drive; e
o e-mail do relatório mensal (`vmacprocessamento@gmail.com`).

Falta, pelas telas da gestão: enviar o arquivo do CRLV de cada veículo (ficha >
Docs); seguradora, apólice e telefones (Frota > Seguro); oficinas; e os
intervalos de pneus, revisão e correia, se forem controlados.

## Testes

- `backend/test_frota.py` (pytest): regras, motorista, gestão, integração e
  tarefas automáticas.
- `frontend/test/frota_test.dart`: textos, checklist, regra de motorista e a
  fila offline.
- `e2e/frota_e2e.py` e `e2e/frota.js`: backend e app de verdade contra o
  emulador do Firebase (ver `e2e/README.md`).
