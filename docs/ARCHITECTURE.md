# Arquitetura do Sistema de Ponto

Atualizado em 28/10/2026. Para quem vai mexer no código: como as peças se
encaixam, por onde passa cada operação e onde ficam as regras.

## Visão geral

```
 Navegador (celular ou PC), app web/PWA
            │
            │  Flutter: Firebase Auth + Firestore (leitura) + HTTP (backend)
            ▼
 ┌──────────────────────┐        ┌──────────────────────────────┐
 │ Cloudflare (túnel)   │        │ Firebase (projeto ponto-vmac) │
 └──────────┬───────────┘        │  • Authentication             │
            ▼                     │  • Firestore (dados)          │
 ┌──────────────────────┐        │  • Cloud Messaging (push)     │
 │ nginx  (frontend)    │        └──────────────▲───────────────┘
 │  • app web estático  │                       │ Admin SDK
 │  • /api/ → backend   │        ┌──────────────┴───────────────┐
 └──────────┬───────────┘───────▶│ backend FastAPI (Python 3.12)│
            │                     │  • regras de ponto           │
            │                     │  • login por CPF, cadastro   │
            │                     │  • exportação Excel/HTML     │
            │                     │  • jobs: pausas, backup      │
            │                     │  • SQLite: assinaturas       │
            │                     └──────────────────────────────┘
```

Produção: um VPS com `docker compose` (serviços `backend` e `frontend`), sem
porta aberta para a internet; o acesso chega pelo túnel da Cloudflare
(detalhes em [VPS.md](VPS.md)).

## Quem grava o quê

| Dado | Quem grava | Por quê |
|---|---|---|
| Batida de ponto (todos) | **backend** (`/time-records/punch`, `/work-schedule/punch`) | hora do servidor online, até 48 horas de atraso offline (relógio conferido), GPS obrigatório, confere o turno aberto. As regras do Firestore não deixam o app gravar ponto. |
| Lançamento em lote do gestor | app, direto no Firestore | regra: só admin e gestor |
| Edição de ponto | app do admin, direto (transação com auditoria) | regra: só admin |
| Cadastro e edição de usuário, senha | **backend** (Admin SDK) | cria a conta no Auth com senha temporária aleatória |
| Diária (modo diária) | **backend** (`/daily-entries`) | uma por pessoa por dia |
| Pedido de liberação de horário (estagiário) | **backend** | confere a janela de horário e avisa os gestores |
| Token de push (`fcm_tokens`) | app, direto no próprio cadastro | regra permite só esses campos |

O app **lê** o Firestore direto (pontos, perfil, pedidos), sempre pelas regras
de `firestore.rules`.

## Fluxos principais

### Login
1. Pessoa digita CPF e senha → `POST /api/auth/cpf-login`.
2. O backend acha o cadastro pelo campo `cpf_digits` (uma leitura), confere a
   senha no Firebase Auth e devolve o e-mail da conta (o real ou o interno
   `<cpf>@cpf.ponto...`).
3. O app entra no Firebase Auth com esse e-mail. Limite de tentativas: 10 por
   CPF e 30 por IP (o IP real vem do `CF-Connecting-IP`) a cada 15 min.
4. Primeiro acesso (`must_change_password`): o app pede a senha nova
   (`POST /api/me/password`). Enquanto a troca estiver pendente, o backend
   responde 403 em todos os outros endpoints (cabeçalho
   `X-Password-Change-Required: 1`); a senha padrão não dá acesso à API.
   Fora do primeiro acesso, trocar a senha exige a senha atual
   (`current_password`).

### Cálculo das horas (folha e Dash)
`utils/timesheet.dart` (`computeWorkDay`): a partir do período de dezembro
(**29/11/2026**, `realMinuteSince`) cada batida conta **no minuto real**, sem os
segundos (`punchMinute`); antes disso ia para a meia hora mais próxima
(`roundPunchTime`, até 15 min para cada lado), e novembro, já fechado, segue
assim. O dia é a soma dos turnos menos as pausas. A meia hora fazia o efeito
depender do minuto e, contra o empregado CLT, passava da tolerância de 5 min por
batida (art. 58, §1º, e Súmula 366 do TST). Quem não é estagiário tem a
**refeição automática**: almoço 12–13 e jantar 20–21 do dia da entrada são
descontados (1h cada) quando o turno cobre a janela inteira e não há pausa
batida nem intervalo de até 2h entre turnos perto dela. **Estagiário é hora
corrida** (01/12/2026): só a pausa batida desconta.

**Almoço de no mínimo 1h na equipe de campo** (01/12/2026, decisão do gestor:
todo mundo almoça 1h). Quando o turno cobre 12–13 inteiro, a pausa marcada que
é o almoço (a refeição mais próxima dela é essa janela), ou o intervalo entre
dois turnos nela, desconta no mínimo 1h: a volta conta mais tarde, sem passar
do fim do turno (`_fillLunchHour`). A pausa 13:00–13:30 do Guilherme em 14/11
descontava só 30 min. O jantar segue igual (só o automático 20–21 quando o
turno cobre a janela). Estagiário fica de fora.

**Almoço e janta de 1h, fechando sozinhos** (01/12/2026, decisão do gestor:
"para não ter mais erro"). Na tela de bater ponto da equipe de campo as pausas
são só **ABRIR ALMOÇO** e **ABRIR JANTA** (uma de cada por turno, nas duas
pausas da folha); a batida leva `meal` (`almoco`/`janta`). Não há botão de
voltar: durante a refeição o botão mostra "ALMOÇO ATÉ 13:05 · FECHA SOZINHO" e,
com 1h, o app grava o retorno automático (`auto_break_close`, 1h depois do
início, com o mesmo `meal`). Com o app fechado, o job do servidor fecha igual
(`_break_close_after`: refeição 1h; outras pausas e estagiário 3h). Na folha, a
pausa com `meal` vai para a janela daquela refeição (12–13 ou 20–21), e o
retorno automático de refeição não vira pendência. Pausa sem `meal` (app
antigo) que começa entre 10:00 e 15:00 conta como almoço: volta travada até 1h
(`lunchReturnLockedUntil`) e fecha sozinha com 1h. Estagiário segue com as
pausas de sempre.

No Dash do estagiário (`screens/month_overview.dart`), as horas esperadas são
6h por dia de segunda a sexta, **sem os feriados nacionais** (01/12/2026): pelo
contrato de estágio, feriado não é dia de estágio e não se compensa.

**Estagiário: a hora fora do horário compensa o mês** (01/12/2026). A hora de
dia útil feita fora das 13:30–19:30 (ou além das 6h do dia) entra como normal
até fechar as horas esperadas do período inteiro (dias úteis × 6h, sem
feriado); só o que passar disso é extra. Sábado (50%), domingo, feriado e
22h–5h (100%) não mudam. Vale no Dash (`_composition`), na folha Excel e no
relatório HTML (`estag_expected_minutes` e `compensate_estag_day` em
`backend/main.py`, dias em ordem). Antes, o Dash só contava como normal a faixa
13:30–19:30 (o Yan fez 12:30–18:30 em 06/11 e ficou com 119h normais) e a folha
limitava a 6h por dia (quem faltava e repunha em outro dia ficava com menos
normais).

### Login perdido e senha esquecida (19/11/2026)
Guilherme e Lilian (Android) caíram no login sem tocar em Sair e não lembravam
a senha criada no primeiro acesso (o log mostrou 6-7 senhas erradas seguidas).
- **Dados protegidos:** na abertura o app pede `navigator.storage.persist()`
  (`services/storage_persistence*.dart`). Sem isso o Chrome do Android apaga os
  dados do site com pouco espaço no celular: a sessão e a fila offline.
- **Por que o login apareceu:** lido antes do login (`utils/login_reason.dart`):
  `manual_logout` (Sair), `session_lost` (perfil guardado, sessão sumiu) ou
  `new_browser` (nenhum dado do app). Depois do login vai para
  `POST /api/me/login-context` com o aparelho e se os dados estão protegidos;
  fica no cadastro (`last_login_reason`...) e em `login_events`.
- **Login no cadastro:** o `/auth/cpf-login` anota `last_login_at` e as senhas
  erradas (`login_failed_count`, `login_failed_at`, `login_failed_reason`). A
  aba Usuários mostra.
- **Pedir nova senha ao gestor:** depois de 2 senhas erradas (ou no "Esqueci a
  senha"), `POST /api/auth/password-help` com o CPF avisa os admins
  (notificação e push) e marca `password_help_requested_at`. Resposta igual com
  ou sem cadastro; até 3 pedidos por hora por CPF.
- **Voltar senha padrão com um toque:** em Usuários,
  `POST /api/admin/users/{id}/reset-password` (só admin).


**Senha padrão vale 48h (01/12/2026).** Sem a palavra-chave do site, quem
soubesse o CPF de alguém com a 123456 pendente (conta nova ou "Voltar senha
padrão") entrava, criava a senha e ficava com a conta. Agora a padrão só vale
48h depois de `temporary_password_at` (gravado ao cadastrar, ao voltar a senha
padrão e ao mudar a senha pela edição do cadastro; cadastro antigo conta do
`created_at`). Vencida, `/auth/cpf-login` e `/me/password` respondem 403 com
`DEFAULT_PASSWORD_EXPIRED_DETAIL`, e a aba Usuários mostra "Senha padrão
vencida" com o botão "Voltar senha padrão" (`utils/default_password.dart`).
### Bater ponto
1. Toque no botão: o GPS começa na hora, junto com a conferência dos pontos.
2. Estagiário, entrada/saída: `POST /api/work-schedule/punch` (horário
   controlado; fora da janela devolve `approval_required` e o app oferece o
   pedido de liberação). Demais batidas: `POST /api/time-records/punch`.
3. Sem internet ou backend fora do ar (404/5xx): a batida vai para a **fila
   do aparelho** (`SharedPreferences`), com id gerado no aparelho. A cada 60 s
   e quando a rede volta, a fila reenvia pelo mesmo endpoint com
   `offline: true`; o mesmo id devolve o ponto já gravado em vez de duplicar.
4. Casos calculados no servidor: saída esquecida (`kind: forgotten_exit`,
   saída 1 s depois da entrada) e pausa vencida (`kind: auto_break_close`,
   pausa aberta há 3 h fecha com 1 h). O job do backend também fecha pausas
   vencidas a cada 15 min, com o mesmo id (`autoclose_<pausa>`).
5. **Fuso do celular** (03/11/2026): toda batida, pedido de liberação e
   diária manda `utc_offset_minutes` (minutos a leste de UTC: Mato Grosso =
   -240) e `time_zone` (`America/Cuiaba`); a fila offline guarda os dois e os
   reenvia iguais. O servidor compara o momento real com o relógio dele (antes
   a hora de MT parecia uma hora atrasada e era recusada) e grava a **hora
   local de onde a pessoa bateu**, com o fuso no próprio ponto. O estagiário
   segue o fuso do horário dele. Só fusos do Brasil, de UTC-5 a UTC-2. Sem os
   campos (app antigo), vale Brasília. O fechamento automático de pausa mede a
   pausa no fuso dela, e a Gestão mostra o fuso das batidas feitas fora de
   Brasília.
6. **Segurança da batida** (03/11/2026, versão 0.7):
   - **Fuso preso ao turno.** A entrada define o fuso; pausas e saída do mesmo
     turno gravam no fuso dela, qualquer que seja o do celular (trocar o fuso no
     meio do turno rendia uma hora). O fuso do celular, se diferente, fica em
     `device_utc_offset_minutes`.
   - **Relógio da batida offline.** Toda resposta do backend leva
     `X-Server-Time` (UTC). O app (`services/server_clock.dart`) guarda a do
     último contato e a hora do celular no mesmo momento, e a batida offline
     leva as duas (`server_anchor`, `device_anchor`) e, se o app não foi
     fechado, o cronômetro desde o contato (`anchor_elapsed_ms`). O servidor
     (`_offline_punch_moment`) corrige a hora pelo erro do relógio
     (`clock_skew_seconds`) e recusa a batida que ficar antes do contato (ou
     antes de contato + cronômetro), no futuro ou com mais de **48 horas**.
     Fila de app antigo, sem as âncoras: só a janela, e o ponto fica com
     `offline_without_anchor`.
   - **GPS obrigatório**, dentro do Brasil. Sem ele o app não bate (explica como
     ligar) e o servidor recusa. Ficam de fora a saída esquecida, o retorno
     automático da pausa, o fechar no horário programado e a fila de app antigo.
     A diária não pede GPS.
   - **Tentativas recusadas** suspeitas (relógio mexido, offline velha, GPS fora
     do Brasil, hora longe do servidor) vão para `punch_rejections`.
   - **Aba Conferência** na Gestão (`screens/punch_review_screen.dart`): lista as
     batidas para olhar (regras em `utils/punch_review.dart`: offline enviada 30
     min+ depois, relógio 5 min+ diferente, entrada fora de Brasília, fuso
     trocado no turno) com link do mapa, e as tentativas recusadas. Sem GPS não
     entra: o servidor já recusa, e as que ficam sem ele são antigas ou do
     "Fechar ponto" do estagiário. Conferir é opcional: a batida conta na folha
     de qualquer jeito.
     "Conferido" (`POST /admin/time-records/review`) grava `reviewed_at` e
     `reviewed_by` no ponto e uma linha em `time_record_audits`.
   - **Confirmação da batida** (04/11/2026, `widgets/punch_confirm_dialog.dart`):
     toda batida pede um segundo toque mostrando o tipo e a hora (toque sem
     querer abria turno). A saída do turno de outro dia já é confirmada no aviso
     "Finalizar turno aberto".
   - **Retorno real substitui o automático** (04/11/2026): o retorno da pausa que
     chega da fila offline depois de o sistema fechar a pausa sozinho apaga o
     retorno automático (`autoclose_<pausa>`, cópia em `time_record_audits`).
   - **Jornada sem limite** (09/11/2026): o servidor grava em toda batida feita
     com turno aberto o `shift_entry_id` (a entrada do turno); a saída do
     "Esqueci" e o retorno automático da pausa também, e o lote do gestor liga os
     pontos à entrada do lote. Ponto ligado é do turno na folha
     (`groupRecordsByWorkDay`), no Dash e no Resumo, mesmo passando de 16h
     (deslocamento). O aviso de turno aberto sempre oferece "Registrar saída
     agora". A saída com mais de 16h leva `long_shift_minutes` e aparece na
     Conferência. Ponto antigo, sem a ligação, segue a regra das 16h
     (`maxShiftSpan`): a folha de meses passados não muda. No lote, mais de 16h
     pede confirmação em vez de recusar.
   - **Aba Pendências** (15/11/2026, `screens/punch_pending_screen.dart`, regras
     em `utils/punch_issues.dart`): por pessoa, nos últimos 7, 15 ou 30 dias,
     turno sem saída (inclusive de um dia para o outro), "Esqueci" sem o horário
     real, pausa sem retorno, batida solta, jornada de mais de 16h e dia útil sem
     nenhuma batida. Segue o agrupamento da folha; dia com o lote antigo do gestor
     fica de fora; modo diária e gestor que não bate ponto não entram.
     Correção ali mesmo: "Fechar turno" (saída ligada à entrada), "Lançar
     retorno" e "Lançar ponto" do dia sem batida (admin e gestor, como o lote);
     "Lançar saída real" do Esqueci, "Ajustar retorno", "Editar"/"Apagar" batida
     solta e "Editar saída/entrada" da jornada longa (só admin, com motivo e
     auditoria); "Está certo" na pausa sem retorno e na jornada longa marca o
     ponto como conferido.
   - **Fila que não trava** (15/11/2026): o retorno automático da pausa que o
     app guardou sem internet, e a saída do "Esqueci" da fila, quando chegam com
     a pausa ou o turno já fechados (pelo job, pela pessoa ou pelo gestor),
     voltam `status: skipped` em vez de recusa: antes a recusa segurava na fila
     as batidas de verdade que vinham depois.
   - **Ponto do gestor fecha o turno aberto** (15/11/2026): o que o gestor lançou
     (lote novo, Pendências) ou corrigiu com o turno aberto é do turno mesmo
     passando de 16h (`belongsToShift`). Na aba Pendências, jornada de mais de
     24h aparece mesmo corrigida pelo gestor (data trocada?).
   - Limite que fica: sem internet não há relógio confiável. Adiantar a hora do
     celular, bater a saída offline e só sincronizar depois que a hora real
     passar não é provado pelo servidor; essa batida aparece na Conferência
     (offline enviada muito depois).

### Autenticação no backend
Toda rota autenticada recebe o token do Firebase (`Authorization: Bearer`).
O backend confere o token (guardado 5 min em memória) e lê o perfil em
`users/<uid>` com o próprio token do usuário. Um cliente HTTP só é
reaproveitado para as chamadas ao Google.

Rotas que só fazem trabalho bloqueante (Firestore, planilhas) são `def`: o
FastAPI as roda no thread pool e o servidor não para enquanto o Firestore
responde.

### Equipe de campo do dia (01/12/2026)
O admin marca, para cada pessoa da equipe de campo (não estagiário, não
admin/gestor, ativo) e cada dia, o **projeto**, **FOLGA** ou **Outro**. Tela
`screens/field_day_screen.dart`, aberta pela notificação das 09:00, pelo sino
ou pelo botão "Equipe de campo do dia" na aba Resumo da Gestão: quem não bateu
ponto vem primeiro; quem bateu (e as diárias) vem com o último projeto
(`users.field_last_project`); quem não bateu em fim de semana ou feriado vem
com FOLGA sugerida. Nada grava sem **Salvar**; só `role == 'admin'` grava ou
limpa (o gestor só vê), com auditoria (`field_day_set`/`field_day_clear`). O
projeto é digitado e o app sugere os já usados (`utils/field_day.dart`). Tudo
pelo backend (`/admin/field-days/sheet`, `PUT /admin/field-days`,
`DELETE /admin/field-days/{uid}/{dia}`, `GET /field-days`,
`GET /admin/field-days`), sem regra nova no Firestore. O Dash mostra FOLGA no
calendário e "Projeto: ..." no detalhe do dia; nas Pendências, dia marcado
FOLGA ou Outro deixa de ser "dia útil sem ponto" (projeto sem batida segue
pendente).

## Coleções do Firestore

| Coleção | Conteúdo |
|---|---|
| `users` | cadastro (nome, `cpf`, `cpf_digits`, cargo, jornada, `daily_mode`, `fcm_tokens`...) |
| `time_records` | batidas: `user_id`, `record_type` (`check_in`, `check_out`, `break_start`, `break_end`, `entry_3`, `exit_3`), `timestamp` (hora local sem fuso), `created_at` (hora do servidor) |
| `time_record_audits` | edições de ponto pelo admin |
| `daily_entries` | diárias (`<uid>_<aaaa-mm-dd>`) |
| `work_schedule_settings` | horário padrão do estagiário |
| `work_schedule_approval_requests` | pedidos de liberação de horário |
| `user_notifications` | avisos do sino |
| `adjustment_requests`, `adjustment_conversations` | chat de ajustes com o RH |
| `signature_documents` | documentos para assinatura (ZapSign) |
| `system_audits`, `user_audits` | auditoria de ações do admin |
| `field_days` | equipe de campo do dia (`<uid>_<aaaa-mm-dd>`): `status` (`project`, `folga`, `other`), `project`, `note`, quem marcou |
| `field_projects` | nomes de projeto já usados (sugestão): `name`, `last_used_at` |
| `field_day_reminders` | marcador do lembrete das 09:00 (`<aaaa-mm-dd>`), um por dia |

Plano gratuito (Spark: 50 mil leituras/dia). Por isso: consultas com filtro de
data/tipo, recargas periódicas só com a tela à vista, backup incremental.

## Jobs do backend (lifespan)
- **Fecha pausas vencidas** a cada 15 min: almoço e janta da equipe de campo
  com 1h, as outras pausas (e as do estagiário) depois de 3h; o retorno fica
  1h depois do início.
- **Lembrete da equipe de campo** às 09:00 de Brasília, todo dia: o admin
  recebe quem da equipe de campo ainda não bateu ponto (sino e push, com o
  link `/?tela=equipe&data=...`). O marcador `field_day_reminders/<dia>`,
  criado antes do envio, segura a repetição depois de reinício.
- **Backup**: completo uma vez por semana, incremental nos outros dias (só o
  que mudou nas coleções que crescem), em `backend/data/backups/`, cópia no
  Storage quando disponível e o completo por e-mail cifrado uma vez por
  semana. Restaurar: `backend/restore_backup.py` (decifrar e `juntar`).

## App (Flutter)
- `lib/services/api_service.dart`: todo acesso a dados (backend, Firestore,
  fila offline, cópia local dos pontos).
- `lib/screens/main_screen.dart`: abas montadas no primeiro toque.
- `lib/utils/`: cálculo da folha (`timesheet.dart`), turnos
  (`shift_records.dart`), CPF, regras de horário.
- Web: `pwa_service_worker.js` (abre offline; rede primeiro com 3 s de
  espera) e `firebase-messaging-sw.js` (push).

## Testes
- Backend: `cd backend && python -m pytest` (Firestore simulado em memória).
- App: `cd frontend && flutter test`.
- Ponta a ponta contra o **emulador do Firebase** (nada toca o Firebase real),
  app web no Chrome: pasta `e2e/` (ver `e2e/README.md`). Em resumo:
  `firebase emulators:start --only auth,firestore --project demo-ponto` e o
  app compilado com `--dart-define=USE_FIREBASE_EMULATOR=true
  --dart-define=API_BASE_URL=http://127.0.0.1:8000`.
