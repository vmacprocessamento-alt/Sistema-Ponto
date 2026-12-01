# Equipe de campo do dia: projeto e folga (design)

Data: 01/12/2026. Pedido do gestor (admin do app).

## Por que

O gestor quer, ao tocar num dia no Dash de alguém da equipe de campo, ver **em
qual projeto a pessoa estava** e, se foi folga, ver o dia marcado **FOLGA**. Hoje
o app não guarda nada disso: não existe projeto, e um dia útil sem ponto aparece
em Pendências como "falta, folga, atestado ou esqueceu?" sem como responder.

Para não depender de memória, o app lembra o gestor **todo dia às 09:00**,
destacando **quem ainda não bateu ponto**, para ele dizer se é folga ou não, e
já marcando o projeto de quem bateu.

## Objetivos

- Uma marcação por pessoa da equipe de campo por dia: **projeto** (texto),
  **FOLGA**, ou **Outro** (texto livre: atestado, à disposição...).
- Notificação diária às 09:00 (horário de Brasília), todos os dias, inclusive
  sábado, domingo e feriado, para o(s) administrador(es).
- Tela para marcar o dia, com quem não bateu ponto em destaque.
- O projeto é digitado; o app guarda os nomes e **sugere enquanto digita**, e
  cada pessoa já vem com o **projeto do dia anterior** preenchido.
- O Dash mostra a marcação: FOLGA no quadradinho do dia; "Projeto: X", "Folga"
  ou "Outro: texto" no detalhe do dia.
- Pendências: dia marcado (FOLGA ou Outro) deixa de aparecer como "dia útil sem
  ponto".

## Fora do escopo (agora)

- Somar horas por projeto, relatórios por projeto.
- FOLGA ou projeto na folha (Excel/HTML).
- Cadastro de projetos com tela própria (decisão do gestor: digitar e o app
  sugerir).
- Estagiários (Yan, Cauã): ficam de fora de tudo.

## Não pode acontecer (anti-objetivos)

- Gravar marcação sem o gestor confirmar. As sugestões (projeto de ontem, FOLGA
  sugerida no fim de semana) só valem depois de **Salvar**.
- Notificação repetida no mesmo dia (reinício do servidor, dois aparelhos) ou
  nenhuma notificação porque o servidor estava fora às 09:00 em ponto.
- Funcionário conseguir marcar ou mudar a própria marcação.
- Estourar a cota de leituras do Firestore (plano Spark, 50 mil leituras por
  dia; ver o comentário do backup em `backend/main.py`).

## Quem é "equipe de campo"

Todo usuário ativo (`disabled` diferente de true) que **não é estagiário**
(`isInternProfile` no app; no backend, papel `intern` ou cargo com "estag") e
**não é admin/manager**. É a mesma separação que a folha já usa (departamento
"Campo" para todo não estagiário, `export_dialog.dart`).

Quem está em **modo diária** (`daily_mode`) entra na lista, mas numa seção
própria "Diárias", sem a classificação "bateu/não bateu ponto" (essa gente não
bate ponto; a diária é lançada pelo gestor). Chamada do desenhista, ver
"Decisões de quem desenhou".

## O fluxo

### 1. Notificação (backend)

Uma rotina nova no `lifespan` do backend, no mesmo molde de
`_auto_close_breaks_loop`: acorda periodicamente (ex.: a cada 5 min) e, a
partir das **09:00 de Brasília** (`_local_now()`), se a notificação do dia ainda
não saiu, monta e envia.

- Conteúdo, para cada usuário com papel `admin`:
  - título: `Equipe de campo hoje (02/12)`
  - corpo: `2 não bateram ponto: Almir, Gustavo. Toque para marcar.`; sem
    ninguém faltando: `Todos bateram ponto. Toque para marcar os projetos.`
- Envio pelos mecanismos que já existem: `_create_user_notification` (sino do
  app, tipo novo `field_day`) e `_send_user_push` (push web), com
  `data={"type": "field_day", "date": "2026-12-02"}`.
- **"Bateu ponto hoje"** = tem qualquer batida (`time_records`) com data de hoje
  em Brasília até a hora do envio. A saída 07:00 de quem fez a noite de ontem
  conta como "bateu" (o gestor marca o projeto normalmente).
- **Uma vez por dia, mesmo com reinício:** grava um marcador do dia com
  `create()` atômico (ex.: documento `field_day_reminders/{yyyy-mm-dd}`) antes
  de enviar; se já existe, não envia. Se o servidor subir depois das 09:00 e o
  dia ainda não tiver saído, envia na hora.
- Leituras: os usuários (poucos) e as batidas do dia (consulta por data). Nada
  de varrer histórico.

### 2. Abrir a tela pela notificação

Hoje o clique no push só abre `/` (`frontend/web/firebase-messaging-sw.js`,
`notificationclick`). Precisa abrir a tela do dia: por exemplo, o service worker
abre `/?tela=equipe&data=2026-12-02` e o app, ao iniciar já logado como admin,
lê o parâmetro e abre a tela. No sino de notificações do app
(`widgets/user_notification_bell.dart`), o item do tipo `field_day` também abre
a tela, no dia dele.

A tela também tem que ser alcançável sem a notificação: botão **"Equipe de
campo do dia"** na Gestão (aba Resumo, ou onde o desenhista achar melhor no
`admin_screen.dart`), só para admin.

### 3. A tela "Equipe de campo do dia" (só admin)

```
Equipe de campo · terça, 02/12            [◀ dia ▶]

NÃO BATERAM PONTO
 Almir      ( FOLGA )  ( Outro... )  [projeto ______]
 Gustavo    ( FOLGA )  ( Outro... )  [projeto ______]

BATERAM PONTO
 Guilherme  entrou 06:58   [Obra Taguatinga ▾]   <- projeto de ontem
 Lilian     entrou 07:10   [Obra Ceilândia  ▾]

DIÁRIAS
 Vander                    [projeto ______]

                                   [ SALVAR ]
```

- Uma linha por pessoa: escolhe **projeto** (campo de texto com sugestões),
  **FOLGA** ou **Outro** (abre um texto curto). Uma escolha exclui as outras.
- **Pré-preenchimento (só sugestão, não grava até Salvar):**
  - quem bateu ponto e não tem marcação no dia: o projeto da marcação mais
    recente dessa pessoa nos últimos dias (o "de ontem");
  - quem não bateu, em dia útil: nada escolhido, em destaque, para o gestor
    decidir (é o que ele pediu: ver se é folga ou não);
  - quem não bateu, em sábado, domingo ou feriado nacional (`isHoliday`):
    FOLGA sugerida, em destaque, para o gestor confirmar ou trocar;
  - quem já tem marcação no dia: mostra a marcação gravada.
- **Sugestões do projeto:** os nomes já usados, mais recentes primeiro, filtrando
  pelo que foi digitado (sem diferenciar maiúscula/acento ao filtrar). Gravar um
  projeto novo passa a sugeri-lo.
- **Salvar** grava **todas as linhas que estão com uma escolha na tela**,
  inclusive as sugestões que o gestor não mexeu (é o ponto do pré-preenchimento:
  um toque em Salvar confirma o dia). Linha vazia não grava nada e não apaga o
  que já existia.
- **Limpar** (por linha, numa marcação já gravada) apaga a marcação feita
  errado.
- Sem motivo obrigatório (seria um campo por pessoa todo dia, o contrário do
  que o gestor quer). Cada Salvar e cada Limpar grava auditoria em
  `system_audits` (quem, quando, pessoa, dia, antes e depois), como as outras
  ações de admin; a marcação guarda `set_by_*` e `updated_at`.
- **Setas de dia** para marcar ou corrigir dias anteriores (e o próprio dia
  aberto pela notificação). Dia futuro: chamada do desenhista (bloquear é o
  simples).

### 4. Onde guarda

Coleção nova, uma marcação por pessoa por dia. Sugestão de formato:

`field_days/{user_id}_{yyyy-mm-dd}`:
- `user_id`, `user_name`, `date` (`yyyy-mm-dd`)
- `status`: `project` | `folga` | `other`
- `project` (texto, quando `project`), `note` (texto, quando `other`)
- `set_by_id`, `set_by_name`, `updated_at`

Nomes de projeto para as sugestões: coleção pequena (ex.:
`field_projects/{nome normalizado}` com `name` e `last_used_at`), atualizada a
cada Salvar; ou tirados das marcações recentes. Escolha do desenhista, desde
que não leia o histórico inteiro a cada abertura.

Gravação pelo backend (endpoint de admin, como as diárias em `/daily-entries`)
ou direto no Firestore com regra de admin; leitura pelo dono (o Dash da própria
pessoa) e pelo admin. Atualizar `firestore.rules` e, se a coleção crescer
(cresce: uma por pessoa por dia), incluir no backup incremental
(`_GROWING_COLLECTIONS`).

### 5. Dash (`screens/month_overview.dart`)

- Quadradinho do dia com marcação **FOLGA**: mostra `FOLGA` no lugar das horas
  (se tiver horas também, mostra as horas e uma etiqueta FOLGA).
- Detalhe do dia (ao tocar): uma linha `Projeto: Obra Taguatinga`, `Folga` ou
  `Outro: <texto>`.
- Vale no Dash que o admin abre para a pessoa ("Selecionar Funcionário") e no
  Dash da própria pessoa (só leitura).
- Estagiário: nada muda.

### 6. Pendências (`utils/punch_issues.dart`, `screens/punch_pending_screen.dart`)

O "dia útil sem ponto" (`PunchIssueKind.missingDay`) não aparece quando o dia
tem marcação **FOLGA** ou **Outro**. Marcação de **projeto** num dia sem batida
continua pendente (a pessoa trabalhou e não bateu ponto: é justamente o que a
aba existe para mostrar).

## Abordagens consideradas

1. **Rotina no servidor + push (escolhida).** O servidor manda às 09:00 pelo
   mecanismo de push e de notificações que já existe (o "Pedido de nova senha"
   usa). Funciona com o celular do gestor parado e o app fechado.
2. **Lembrete agendado no próprio celular do gestor.** Descartada: o app é PWA
   (web), e lembrete local agendado no navegador falha com frequência com o
   aparelho parado.
3. **Sem notificação, só uma lista na Gestão.** Descartada: perde o principal
   pedido, que é o app chamar o gestor todo dia.

Projeto: **texto com sugestão** (escolha do gestor) em vez de cadastro de
projetos.

## Decisões do gestor

- Só o pessoal de campo; estagiários fora.
- Notificação às 09:00, todo dia, mostrando quem não bateu ponto, para ele
  dizer se é folga ou não.
- Projeto digitado, com o app sugerindo os já usados e o de ontem.
- FOLGA aparece no dia do Dash; tocar no dia mostra o projeto.

## Decisões de quem desenhou (o gestor pode corrigir)

- A pessoa vê a própria marcação no Dash, só leitura.
- **Só papel `admin` marca e recebe a notificação** (como o "Pedido de nova
  senha"). O papel `manager` ("Gestor" no cadastro) vê a tela e as marcações,
  só leitura, como já acontece com a edição de pontos (`TeamRecordsScreen`
  `canEdit: _isAdmin`). Atenção: `require_admin_user` e a regra `isAdmin()` do
  Firestore deixam `manager` passar; a gravação precisa conferir
  `role == 'admin'` explicitamente, como os endpoints de diárias.
- Salvar grava tudo o que está escolhido na tela, sugestões incluídas.
- FOLGA sugerida (não gravada) para quem não bateu ponto no fim de semana e
  feriado; em dia útil, nada sugerido.
- Sem motivo obrigatório; auditoria em `system_audits`.
- Diárias aparecem numa seção própria, sem "bateu/não bateu".
- Nada é gravado sem Salvar.
- Pendências: FOLGA e Outro tiram o dia da lista; projeto sem batida não tira.
- Quem trabalha à noite aparece em "não bateram" às 09:00 se não tiver batida
  no dia; o gestor marca o projeto normalmente.

## Fica para quem construir

- Intervalo da rotina, formato exato do marcador "já enviado hoje".
- Endpoint no backend ou gravação direta no Firestore (com as regras certas).
- Onde exatamente fica o botão na Gestão e o visual da tela, seguindo o padrão
  das telas atuais (cor vinho `0xFF8B0000`, `content_width.dart`).
- Como guardar os nomes de projeto para as sugestões.
- Testes no padrão do projeto: `backend/test_work_schedule.py` (unittest com
  Firestore falso) e `frontend/test/` (widget e unidade), mais
  `docs/ARCHITECTURE.md`.
