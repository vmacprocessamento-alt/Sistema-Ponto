# Equipe de campo do dia: plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O admin marca, para cada pessoa da equipe de campo e cada dia, o projeto, FOLGA ou "Outro"; recebe um lembrete às 09:00 com quem não bateu ponto; o Dash mostra a marcação e as Pendências deixam de cobrar o dia marcado.

**Architecture:** Tudo passa pelo backend (Admin SDK), sem mexer em `firestore.rules`: marcações em `field_days/{uid}_{yyyy-mm-dd}`, nomes de projeto em `field_projects`, o último projeto de cada pessoa em `users.field_last_project`, e o marcador do lembrete em `field_day_reminders/{yyyy-mm-dd}`. Um job novo no `lifespan` manda o lembrete pelo `_create_user_notification` + `_send_user_push` que já existem. No app: uma tela nova (`FieldDayScreen`), métodos novos no `ApiService`, e ajustes no Dash, nas Pendências, no sino e no service worker do push.

**Tech Stack:** FastAPI + firebase-admin (backend/main.py), unittest com Firestore falso (backend/test_work_schedule.py), Flutter web (frontend/), flutter_test.

**Spec:** `docs/superpowers/specs/2026-12-01-equipe-de-campo-do-dia-design.md`

## Global Constraints

- Equipe de campo: usuário com `disabled` diferente de true, que não é estagiário (`_is_intern_profile` no backend, `isInternProfile` no app) e cujo `role` não é `admin` nem `manager`.
- Quem usa `daily_mode` entra na lista em seção própria (`daily`), fora da contagem de "não bateram ponto".
- Lembrete às **09:00 de Brasília** (`_local_now()`), todo dia (sábado, domingo e feriado inclusive), uma vez por dia, só para `role == 'admin'` ativo.
- Texto do lembrete: título `Equipe de campo hoje (02/12)`; corpo `2 não bateram ponto: Almir, Gustavo. Toque para marcar.` (singular: `1 não bateu ponto: Almir. Toque para marcar.`); sem ninguém faltando: `Todos bateram ponto. Toque para marcar os projetos.` Nomes pelo primeiro nome; mais de 6: os 6 primeiros e `e mais N`.
- Status da marcação: `project` (com `project`, texto de 1 a 80 caracteres sem espaços nas pontas), `folga` (sem texto), `other` (com `note`, 1 a 120 caracteres).
- Só `role == 'admin'` grava ou limpa (403 para `manager`); `admin` e `manager` leem a tela; a pessoa lê só as próprias marcações.
- Dia futuro: recusado (400) em todos os endpoints de admin.
- Salvar grava todas as linhas com escolha na tela, sugestões incluídas; linha vazia não grava nem apaga.
- Sem motivo obrigatório; cada gravação e cada limpeza vão para `system_audits` (`field_day_set` / `field_day_clear`, com `before` e `after`).
- Pré-preenchimento: quem bateu ponto (e diárias) sem marcação vem com `users.field_last_project`; quem não bateu em sábado, domingo ou feriado nacional (`is_national_holiday` / `isHoliday`) vem com FOLGA; em dia útil, nada.
- Estagiário: nada muda em lugar nenhum.
- `frontend/lib/services/api_service.dart` usa quebra de linha CRLF: manter.
- Cor das telas: `Color(0xFF8B0000)`; textos em pt-BR.

## Review Focus

- Servidor reiniciado depois das 09:00, ou duas instâncias: o lembrete sai uma vez só (teste em Task 2).
- Mesmo projeto digitado com maiúscula/acento diferente ("obra taguatinga", "Obra Taguatinga"): uma sugestão só, com o nome mais recente (teste em Task 1).
- Quem fez a noite e bateu a saída às 07:00: conta como "bateu ponto" no dia (teste em Task 2).
- Projeto só com espaços, ou Outro sem texto: recusado com 400, nada gravado (teste em Task 1).
- Usuário desativado, estagiário, admin ou gestor nunca aparecem na tela nem no lembrete (teste em Task 1).

---

### Task 1: Backend: marcações do dia (tela, salvar, limpar, ler)

**Files:**
- Modify: `backend/main.py` (seção nova "EQUIPE DE CAMPO DO DIA" depois dos endpoints de `/admin/daily-entries`; `_GROWING_COLLECTIONS` ganha `"field_days"`)
- Test: `backend/test_work_schedule.py` (classe nova `FieldDayTest`)

**Interfaces:**
- Produces (HTTP, usados pelas Tasks 3-7):
  - `GET /admin/field-days/sheet?date=YYYY-MM-DD` (admin ou manager) → `{"date", "can_edit": bool, "projects": [str], "people": [{"user_id", "name", "section": "missing"|"punched"|"daily", "first_punch": "HH:MM"|null, "mark": {"status","project","note"}|null, "suggestion": {"status","project"}|null}]}`; `people` ordenado por seção (`missing`, `punched`, `daily`) e nome; `projects` pelo `last_used_at` mais recente.
  - `PUT /admin/field-days` (só admin) corpo `{"date": "YYYY-MM-DD", "items": [{"user_id", "status", "project"?, "note"?}]}` → `{"saved": n}`
  - `DELETE /admin/field-days/{user_id}/{date}` (só admin) → `{"status": "deleted"}`; 404 sem marcação.
  - `GET /field-days?user_id=&start=&end=` (autenticado; a própria pessoa, admin ou manager; até 62 dias) → `{"days": {"YYYY-MM-DD": {"status","project","note"}}}`
  - `GET /admin/field-days?start=&end=` (admin ou manager; até 62 dias) → `{"days": [{"user_id","date","status","project","note"}]}`
- Produces (Python, usados pela Task 2): `_is_field_user(user_data: dict) -> bool`, `_field_team(db) -> List[dict]` (cada item `{"id", **dados}`, ordenado por nome), `_punched_user_ids(db, day: date) -> Dict[str, str]` (uid → hora `HH:MM` da primeira batida do dia), `_field_day_id(user_id: str, day: date) -> str`, `_project_key(name: str) -> str`.

- [ ] **Step 1: Escrever os testes que falham** em `FieldDayTest` (setUp como `PunchSecurityTest`: `_FakeDb`, `firestore.SERVER_TIMESTAMP="ts"`, push e notificação silenciados; `_local_now` fixo em `datetime(2026, 12, 2, 10, 0)` via `mock.patch.object(main, "_local_now", ...)`). Usuários no fake: `f1` Guilherme (employee), `f2` Almir (employee), `d1` Vander (employee, `daily_mode`), `i1` Yan (intern), `a1` admin, `g1` manager, `x1` desativado (employee, `disabled: True`). Batida de `f1` às 06:58 do dia 02/12 e a saída 07:00 de `x1`.

```python
def test_sheet_lists_only_the_field_team_by_section(self):
    sheet = main.field_day_sheet_endpoint("2026-12-02", self.admin)
    self.assertEqual([(p["user_id"], p["section"]) for p in sheet["people"]],
                     [("f2", "missing"), ("f1", "punched"), ("d1", "daily")])
    self.assertEqual(sheet["people"][1]["first_punch"], "06:58")
    self.assertTrue(sheet["can_edit"])
    self.assertFalse(main.field_day_sheet_endpoint("2026-12-02", self.manager)["can_edit"])

def test_suggestions_last_project_and_weekend_folga(self):
    self.db.store["users"]["f1"]["field_last_project"] = "Obra Taguatinga"
    people = {p["user_id"]: p for p in main.field_day_sheet_endpoint("2026-12-02", self.admin)["people"]}
    self.assertEqual(people["f1"]["suggestion"], {"status": "project", "project": "Obra Taguatinga"})
    self.assertIsNone(people["f2"]["suggestion"])  # dia util: nada sugerido
    sunday = {p["user_id"]: p for p in main.field_day_sheet_endpoint("2026-11-29", self.admin)["people"]}
    self.assertEqual(sunday["f2"]["suggestion"], {"status": "folga", "project": None})

def test_save_marks_projects_and_audits(self):
    self.save([{"user_id": "f1", "status": "project", "project": " Obra Taguatinga "},
               {"user_id": "f2", "status": "folga"},
               {"user_id": "d1", "status": "other", "note": "Atestado"}])
    mark = self.db.store["field_days"]["f1_2026-12-02"]
    self.assertEqual((mark["status"], mark["project"], mark["set_by_id"]), ("project", "Obra Taguatinga", "a1"))
    self.assertEqual(self.db.store["users"]["f1"]["field_last_project"], "Obra Taguatinga")
    self.assertEqual(len([a for a in self.db.store["system_audits"].values() if a["action"] == "field_day_set"]), 3)
    self.save([{"user_id": "f2", "status": "project", "project": "obra taguatinga"}])
    self.assertEqual(main.field_day_sheet_endpoint("2026-12-02", self.admin)["projects"], ["obra taguatinga"])

def test_save_refuses_bad_items_without_writing(self):
    for item in ({"user_id": "f1", "status": "project", "project": "   "},
                 {"user_id": "f1", "status": "other"},
                 {"user_id": "f1", "status": "ferias"},
                 {"user_id": "i1", "status": "folga"},
                 {"user_id": "x1", "status": "folga"}):
        self.assertEqual(self.status_of(self.save, [item])[0], 400)
    self.assertNotIn("field_days", self.db.store)
    self.assertEqual(self.status_of(self.save, [{"user_id": "f1", "status": "folga"}], user=self.manager)[0], 403)
    self.assertEqual(self.status_of(self.save, [{"user_id": "f1", "status": "folga"}], day="2026-12-03")[0], 400)

def test_clear_and_read_marks(self):
    self.save([{"user_id": "f1", "status": "folga"}])
    days = main.field_days_endpoint("f1", "2026-11-29", "2026-12-28", {"id": "f1", "role": "employee"})
    self.assertEqual(days["days"]["2026-12-02"]["status"], "folga")
    self.assertEqual(self.status_of(main.field_days_endpoint, "f1", "2026-11-29", "2026-12-28",
                                    {"id": "f2", "role": "employee"})[0], 403)
    main.clear_field_day_endpoint("f1", "2026-12-02", self.admin)
    self.assertNotIn("f1_2026-12-02", self.db.store["field_days"])
    self.assertEqual(self.status_of(main.clear_field_day_endpoint, "f1", "2026-12-02", self.admin)[0], 404)
    listed = main.admin_field_days_endpoint("2026-11-29", "2026-12-28", self.admin)
    self.assertEqual(listed["days"], [])
```

Auxiliares na classe: `save(items, user=None, day="2026-12-02")` chama `main.save_field_days_endpoint(main.FieldDaySaveRequest(date=day, items=[main.FieldDayItem(**i) for i in items]), user or self.admin)`; `status_of` igual ao de `CpfAccessTest`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd backend && python3 -m unittest test_work_schedule.FieldDayTest -v`
Expected: FAIL/ERROR com `AttributeError: module 'main' has no attribute 'field_day_sheet_endpoint'`

- [ ] **Step 3: Implementar em `backend/main.py`**
  - Modelos: `FieldDayItem(user_id: str, status: str, project: Optional[str] = None, note: Optional[str] = None)`, `FieldDaySaveRequest(date: str, items: List[FieldDayItem])`.
  - `field_day_sheet_endpoint(date: str, admin=Depends(require_admin_user))` em `GET /admin/field-days/sheet`; `save_field_days_endpoint(payload, admin=Depends(require_admin_user))` em `PUT /admin/field-days`; `clear_field_day_endpoint(user_id: str, date: str, admin=Depends(require_admin_user))` em `DELETE /admin/field-days/{user_id}/{date}`; `field_days_endpoint(user_id: str, start: str, end: str, user=Depends(require_authenticated_user))` em `GET /field-days`; `admin_field_days_endpoint(start: str, end: str, admin=Depends(require_admin_user))` em `GET /admin/field-days`. Datas por `_parse_day_param`; "dia futuro" comparado com `_local_now().date()`.
  - `_project_key(name)`: minúsculas, sem acento (`unicodedata.normalize("NFKD")` sem combinantes), espaços internos viram um `-`; `field_projects/{key}` guarda `name` (o último digitado) e `last_used_at` (`_local_now().isoformat()`, texto, para ordenar sem índice).
  - `_punched_user_ids`: `time_records` com `timestamp` entre `"{dia}T00:00:00"` e `"{dia}T23:59:59.999999"` (texto, como `_run_auto_close_breaks`), menor horário por usuário.
  - Leitura por período: `document(_field_day_id(uid, dia)).get()` para cada dia (sem índice composto); `admin_field_days_endpoint` consulta `field_days` por `date >= start` e `date <= end`.
  - Gravação: `set` com `user_id`, `user_name`, `date`, `status`, `project`, `note`, `set_by_id`, `set_by_name`, `updated_at` (`firestore.SERVER_TIMESTAMP`); auditoria `system_audits` com `action`, `target_user_id`, `date`, `before`, `after`, `admin_id`, `admin_name`, `created_at`. Validar todos os itens antes de gravar o primeiro.
  - `_GROWING_COLLECTIONS`: acrescentar `"field_days"` (tem `updated_at`).

- [ ] **Step 4: Rodar e ver passar**

Run: `cd backend && python3 -m unittest test_work_schedule -v 2>&1 | tail -3`
Expected: `OK` (todos os testes, os antigos inclusive)

- [ ] **Step 5: Commit**

```bash
git add backend/main.py backend/test_work_schedule.py
git commit -m "Equipe de campo do dia: marcacoes no backend (tela, salvar, limpar, ler)"
```

### Task 2: Backend: lembrete das 09:00

**Files:**
- Modify: `backend/main.py` (função do lembrete e loop junto do `_auto_close_breaks_loop`; registrar o loop na lista `jobs` do `lifespan`, hoje na linha ~143)
- Test: `backend/test_work_schedule.py` (`FieldDayTest`)

**Interfaces:**
- Consumes: `_field_team`, `_punched_user_ids`, `_is_field_user` (Task 1).
- Produces: `_send_field_day_reminder(now: datetime) -> bool` (True quando enviou); `_field_day_reminder_loop()` (async, a cada 300 s); notificação `type="field_day"` com `request_id` = data ISO; push com `data={"type": "field_day", "date": "<YYYY-MM-DD>", "url": "/?tela=equipe&data=<YYYY-MM-DD>"}` (lido pela Task 5).

- [ ] **Step 1: Escrever os testes que falham** (nesta classe, `_create_user_notification` e `_send_user_push` gravam numa lista em vez de silenciar)

```python
def test_reminder_at_nine_once_a_day(self):
    self.assertFalse(main._send_field_day_reminder(datetime(2026, 12, 2, 8, 59)))
    self.assertTrue(main._send_field_day_reminder(datetime(2026, 12, 2, 9, 0)))
    [(uid, title, body, data)] = self.pushes
    self.assertEqual((uid, title), ("a1", "Equipe de campo hoje (02/12)"))
    self.assertEqual(body, "1 não bateu ponto: Almir. Toque para marcar.")
    self.assertEqual(data, {"type": "field_day", "date": "2026-12-02", "url": "/?tela=equipe&data=2026-12-02"})
    self.assertEqual(self.notes, [("a1", "field_day", "2026-12-02")])
    # Reinicio do servidor as 11:00 do mesmo dia: nao repete.
    self.assertFalse(main._send_field_day_reminder(datetime(2026, 12, 2, 11, 0)))
    self.assertEqual(len(self.pushes), 1)

def test_reminder_counts_the_night_exit_and_all_punched(self):
    self.add_punch("f2", "check_out", "2026-12-02T07:00:00")
    self.assertTrue(main._send_field_day_reminder(datetime(2026, 12, 2, 9, 5)))
    self.assertEqual(self.pushes[0][2], "Todos bateram ponto. Toque para marcar os projetos.")

def test_reminder_lists_at_most_six_names(self):
    for n in range(8):
        self.db.store["users"][f"z{n}"] = {"name": f"Pessoa{n} Silva", "role": "employee"}
    main._send_field_day_reminder(datetime(2026, 12, 2, 9, 0))
    self.assertTrue(self.pushes[0][2].startswith("9 não bateram ponto: Almir, Pessoa0, Pessoa1, Pessoa2, Pessoa3, Pessoa4 e mais 3."))
```

(`add_punch(uid, type, ts)` grava em `time_records`; o desativado `x1` e o manager `g1` não recebem nem entram na conta.)

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd backend && python3 -m unittest test_work_schedule.FieldDayTest -v 2>&1 | tail -5`
Expected: ERROR `has no attribute '_send_field_day_reminder'`

- [ ] **Step 3: Implementar `_send_field_day_reminder(now)` e `_field_day_reminder_loop()`**
  - Antes das 09:00 → False. Marcador `field_day_reminders/{dia}` com `create()` (com `missing` e `sent_at`); `AlreadyExists` → False. Só depois envia.
  - "Não bateram": `section == "missing"` da mesma regra da tela (equipe de campo sem `daily_mode` e sem batida no dia).
  - Destinatários: `users` com `role == "admin"` e não desativados.
  - O loop chama `_send_field_day_reminder(_local_now())` em `asyncio.to_thread`, captura exceções (como `_auto_close_breaks_loop`) e dorme 300 s. Registrar em `jobs = [...]` do `lifespan`.

- [ ] **Step 4: Rodar e ver passar**

Run: `cd backend && python3 -m unittest test_work_schedule -v 2>&1 | tail -3`
Expected: `OK`

- [ ] **Step 5: Commit**

```bash
git add backend/main.py backend/test_work_schedule.py
git commit -m "Equipe de campo do dia: lembrete das 09:00 para o admin"
```

### Task 3: App: chamadas ao backend e regras da marcação

**Files:**
- Create: `frontend/lib/utils/field_day.dart`
- Modify: `frontend/lib/services/api_service.dart` (CRLF; métodos novos perto de `adminAddDailyEntry`)
- Test: `frontend/test/field_day_test.dart`

**Interfaces:**
- Consumes: endpoints da Task 1.
- Produces:
  - `enum FieldDayStatus { project, folga, other }` com `String get wire` (`'project'|'folga'|'other'`) e `static FieldDayStatus? fromWire(String?)`.
  - `class FieldDayMark { final FieldDayStatus status; final String? project; final String? note; FieldDayMark.fromJson(Map); Map<String, dynamic> toJson(); String get label; }`. `label`: `Projeto: <project>` / `Folga` / `Outro: <note>`.
  - `List<String> projectSuggestions(List<String> known, String typed, {int limit = 8})`: mantém a ordem de `known`; filtra por "contém", sem diferenciar maiúscula e acento; `typed` vazio devolve os primeiros `limit`.
  - `String fieldDayKey(DateTime day)` → `yyyy-MM-dd`.
  - Em `ApiService`: `Future<Map<String, dynamic>> getFieldDaySheet(DateTime day)`, `Future<int> saveFieldDays(DateTime day, List<Map<String, dynamic>> items)`, `Future<void> clearFieldDay(String userId, DateTime day)`, `Future<Map<String, FieldDayMark>> getFieldDays({required String userId, required DateTime start, required DateTime end})` (chave `yyyy-MM-dd`), `Future<List<Map<String, dynamic>>> getFieldDaysRange(DateTime start, DateTime end)`.

- [ ] **Step 1: Escrever o teste que falha**

```dart
test('label da marcacao', () {
  expect(FieldDayMark.fromJson({'status': 'project', 'project': 'Obra Taguatinga'}).label, 'Projeto: Obra Taguatinga');
  expect(FieldDayMark.fromJson({'status': 'folga'}).label, 'Folga');
  expect(FieldDayMark.fromJson({'status': 'other', 'note': 'Atestado'}).label, 'Outro: Atestado');
  expect(FieldDayStatus.fromWire('ferias'), isNull);
});

test('sugestoes sem maiuscula nem acento, na ordem de uso', () {
  const known = ['Obra Ceilândia', 'Obra Taguatinga', 'Galpão Sul'];
  expect(projectSuggestions(known, 'ceilan'), ['Obra Ceilândia']);
  expect(projectSuggestions(known, 'OBRA'), ['Obra Ceilândia', 'Obra Taguatinga']);
  expect(projectSuggestions(known, ''), known);
  expect(projectSuggestions(known, '', limit: 1), ['Obra Ceilândia']);
});
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd frontend && flutter test test/field_day_test.dart`
Expected: erro de compilação (`field_day.dart` não existe)

- [ ] **Step 3: Implementar `field_day.dart` e os métodos do `ApiService`** (mesmo formato de `adminAddDailyEntry`: `_authorizedHeaders`, timeout de 20 s, `_apiError` no erro; a remoção de acento é uma tabela simples de `áàâãéêíóôõúç` → letra base).

- [ ] **Step 4: Rodar e ver passar**

Run: `cd frontend && flutter test test/field_day_test.dart && flutter analyze`
Expected: `All tests passed!` e `No issues found!`

- [ ] **Step 5: Commit**

```bash
git add frontend/lib/utils/field_day.dart frontend/lib/services/api_service.dart frontend/test/field_day_test.dart
git commit -m "Equipe de campo do dia: modelo, sugestoes e chamadas ao backend no app"
```

### Task 4: App: tela "Equipe de campo do dia"

**Files:**
- Create: `frontend/lib/screens/field_day_screen.dart`
- Test: `frontend/test/field_day_screen_test.dart`

**Interfaces:**
- Consumes: Task 3.
- Produces: `class FieldDaySource { const FieldDaySource(); Future<Map<String, dynamic>> sheet(DateTime day); Future<int> save(DateTime day, List<Map<String, dynamic>> items); Future<void> clear(String userId, DateTime day); }` (padrão de `PunchPendingSource`, chamando o `ApiService`); `class FieldDayScreen extends StatefulWidget { const FieldDayScreen({super.key, required this.day, this.source = const FieldDaySource(), this.now}); }` (`now` só para teste; padrão `DateTime.now`). `can_edit` vem da resposta do sheet. Chaves dos widgets (usadas nos testes): `Key('folga-<uid>')`, `Key('outro-<uid>')`, `Key('outro-texto-<uid>')`, `Key('projeto-<uid>')`, `Key('limpar-<uid>')`, `Key('salvar')`, `Key('dia-anterior')`, `Key('dia-proximo')`.

- [ ] **Step 1: Escrever o teste que falha** (fonte falsa devolvendo o sheet abaixo e guardando o que foi salvo)

```dart
final sheet = {
  'date': '2026-12-02', 'can_edit': true, 'projects': ['Obra Taguatinga', 'Obra Ceilândia'],
  'people': [
    {'user_id': 'f2', 'name': 'Almir', 'section': 'missing', 'first_punch': null, 'mark': null, 'suggestion': null},
    {'user_id': 'f1', 'name': 'Guilherme', 'section': 'punched', 'first_punch': '06:58', 'mark': null,
     'suggestion': {'status': 'project', 'project': 'Obra Taguatinga'}},
  ],
};

testWidgets('quem nao bateu em destaque; Salvar grava sugestao e escolhas', (tester) async {
  // abre FieldDayScreen(day: 02/12, source: fake, now: () => DateTime(2026, 12, 2, 9))
  expect(find.text('NÃO BATERAM PONTO'), findsOneWidget);
  expect(find.text('entrou 06:58'), findsOneWidget);
  // toca FOLGA na linha do Almir e em SALVAR
  expect(fake.saved, [
    {'user_id': 'f2', 'status': 'folga'},
    {'user_id': 'f1', 'status': 'project', 'project': 'Obra Taguatinga'},
  ]);
});

testWidgets('gestor so ve; dia de hoje nao avanca', (tester) async {
  // sheet com 'can_edit': false
  expect(find.text('SALVAR'), findsNothing);
  // a seta de proximo dia fica desativada em 02/12 com now = 02/12
});

testWidgets('Outro pede texto; Limpar apaga a marcacao gravada', (tester) async {
  // linha com 'mark': {'status': 'folga'}: botao Limpar chama fake.clear('f2', 02/12)
  // escolher Outro sem texto e SALVAR: aviso "Escreva o motivo em Outro." e nada salvo
});
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd frontend && flutter test test/field_day_screen_test.dart`
Expected: erro de compilação

- [ ] **Step 3: Implementar a tela** conforme o desenho da spec (seção 3): seções `NÃO BATERAM PONTO`, `BATERAM PONTO`, `DIÁRIAS`; por linha `ChoiceChip` FOLGA e Outro e um campo de projeto com `RawAutocomplete<String>` usando `projectSuggestions`; escolher uma opção limpa as outras; título `Equipe de campo · terça, 02/12` com setas (`◀`/`▶`, a do próximo dia desativada quando o dia é hoje); botão `SALVAR` (só com `can_edit`) e `Limpar` por linha com marcação gravada; sucesso mostra `Dia salvo.` e recarrega.

- [ ] **Step 4: Rodar e ver passar**

Run: `cd frontend && flutter test test/field_day_screen_test.dart && flutter analyze`
Expected: `All tests passed!` e `No issues found!`

- [ ] **Step 5: Commit**

```bash
git add frontend/lib/screens/field_day_screen.dart frontend/test/field_day_screen_test.dart
git commit -m "Equipe de campo do dia: tela para marcar projeto, folga ou outro"
```

### Task 5: App: caminhos até a tela (Gestão, sino, notificação)

**Files:**
- Modify: `frontend/lib/screens/admin_screen.dart` (`_TeamStatusTabState.build`, aba Resumo: botão no topo da lista)
- Modify: `frontend/lib/widgets/user_notification_bell.dart` (o `ListTile` de `unreadUserNotifications`)
- Modify: `frontend/lib/screens/main_screen.dart` (depois de `_profileReady`)
- Modify: `frontend/web/firebase-messaging-sw.js` (`notificationclick`)
- Test: `frontend/test/field_day_screen_test.dart` (função pura de leitura da URL)

**Interfaces:**
- Consumes: `FieldDayScreen` (Task 4); `data.url` do push (Task 2).
- Produces: `DateTime? fieldDayFromUrl(Uri uri)` em `field_day_screen.dart`: devolve o dia quando `tela=equipe` (com `data=yyyy-MM-dd`, ou hoje quando faltar ou for inválida); null sem `tela=equipe`.

- [ ] **Step 1: Escrever o teste que falha**

```dart
test('abre a tela pelo link da notificacao', () {
  expect(fieldDayFromUrl(Uri.parse('https://x/?tela=equipe&data=2026-12-02')), DateTime(2026, 12, 2));
  expect(fieldDayFromUrl(Uri.parse('https://x/')), isNull);
  final today = DateTime.now();
  expect(fieldDayFromUrl(Uri.parse('https://x/?tela=equipe&data=xx')), DateTime(today.year, today.month, today.day));
});
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd frontend && flutter test test/field_day_screen_test.dart`
Expected: erro de compilação (`fieldDayFromUrl` não existe)

- [ ] **Step 3: Implementar os quatro caminhos**
  - Resumo (admin e manager): `OutlinedButton.icon` "Equipe de campo do dia" (`Icons.groups`) abrindo `FieldDayScreen(day: hoje)`.
  - Sino: item com `type == 'field_day'` ganha `onTap` que fecha a folha e abre `FieldDayScreen(day: DateTime.parse(request_id))`.
  - `main_screen.dart`: com o perfil pronto e `role` admin ou manager, se `fieldDayFromUrl(Uri.base)` não for null, abre a tela uma vez por sessão (flag estática) num `addPostFrameCallback`.
  - Service worker: `const url = event.notification.data?.FCM_MSG?.data?.url;` com `url` presente, `self.clients.openWindow(url)`; sem ela, o comportamento de hoje.

- [ ] **Step 4: Rodar e ver passar**

Run: `cd frontend && flutter test && flutter analyze`
Expected: `All tests passed!` e `No issues found!`

- [ ] **Step 5: Commit**

```bash
git add frontend/lib frontend/web/firebase-messaging-sw.js frontend/test/field_day_screen_test.dart
git commit -m "Equipe de campo do dia: abrir pela Gestao, pelo sino e pela notificacao"
```

### Task 6: App: Dash mostra FOLGA e o projeto

**Files:**
- Modify: `frontend/lib/screens/month_overview.dart` (`_load`, quadradinho do dia, detalhe do dia)
- Test: `frontend/test/month_overview_test.dart`

**Interfaces:**
- Consumes: `ApiService.getFieldDays` e `FieldDayMark` (Task 3).
- Produces: com `MonthOverview.debugLoader`, as marcações vêm na chave `'field_days'` do mapa devolvido (`{'yyyy-MM-dd': {'status', 'project', 'note'}}`); sem ele, `_load` chama `getFieldDays(userId: widget.user['id'], start, end)` só para quem não é estagiário. Erro ao ler as marcações não derruba o Dash (fica sem marcações).

- [ ] **Step 1: Escrever o teste que falha**

```dart
testWidgets('dia de folga mostra FOLGA e o detalhe mostra o projeto (01/12/2026)', (tester) async {
  // debugLoader com o dia 13/10 (11h30, ja usado nos testes) e
  // 'field_days': {'2026-10-13': {'status': 'project', 'project': 'Obra Taguatinga'},
  //                '2026-10-20': {'status': 'folga'}}
  await abrir(tester, {'id': 'u1', 'role': 'employee', 'job_title': 'Operador'});
  expect(find.text('FOLGA'), findsOneWidget);
  await tester.tap(find.text('11h30'));
  await tester.pumpAndSettle();
  expect(temTexto('Projeto: Obra Taguatinga'), isTrue);
});
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd frontend && flutter test test/month_overview_test.dart`
Expected: FAIL (`FOLGA` não encontrado)

- [ ] **Step 3: Implementar**: guardar as marcações em `Map<String, FieldDayMark> _marks`; o quadradinho com marcação FOLGA mostra `FOLGA` no lugar das horas quando o dia não tem horas (com horas, mostra as horas e `FOLGA` embaixo, em fonte menor); o detalhe do dia ganha uma linha com `mark.label`.

- [ ] **Step 4: Rodar e ver passar**

Run: `cd frontend && flutter test && flutter analyze`
Expected: `All tests passed!` e `No issues found!`

- [ ] **Step 5: Commit**

```bash
git add frontend/lib/screens/month_overview.dart frontend/test/month_overview_test.dart
git commit -m "Equipe de campo do dia: Dash mostra FOLGA e o projeto do dia"
```

### Task 7: App: Pendências não cobram o dia marcado; documentação

**Files:**
- Modify: `frontend/lib/utils/punch_issues.dart` (`findPunchIssues`)
- Modify: `frontend/lib/screens/punch_pending_screen.dart` (`PunchPendingSource` e o carregamento)
- Modify: `docs/ARCHITECTURE.md` (seção nova, coleções `field_days`, `field_projects`, `field_day_reminders`, job do lembrete)
- Test: `frontend/test/punch_issues_test.dart`, `frontend/test/punch_pending_screen_test.dart`

**Interfaces:**
- Consumes: `ApiService.getFieldDaysRange` (Task 3).
- Produces: `findPunchIssues(..., Set<DateTime> excusedDays = const {})`: dia útil sem batida em `excusedDays` não vira `missingDay`; `PunchPendingSource.fieldDays(DateTime start, DateTime end) -> Future<List<Map<String, dynamic>>>`; a tela monta, por pessoa, as datas com status `folga` ou `other` (projeto não desculpa).

- [ ] **Step 1: Escrever os testes que falham**

```dart
test('dia marcado FOLGA ou Outro nao e pendencia; projeto sem batida e', () {
  final found = findPunchIssues([
    _p('a', 'check_in', '2026-11-16T08:00:00'),
    _p('b', 'check_out', '2026-11-16T17:00:00'),
  ], from: DateTime(2026, 11, 14), now: DateTime(2026, 11, 23, 9),
     excusedDays: {DateTime(2026, 11, 17), DateTime(2026, 11, 18)});
  expect([for (final issue in found) issue.at.day], [19]);
});
```

E em `punch_pending_screen_test.dart`, a fonte falsa ganha `fieldDays` devolvendo `[{'user_id': <id>, 'date': '<dia>', 'status': 'folga'}]` e o teste confere que esse dia some da lista da pessoa.

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd frontend && flutter test test/punch_issues_test.dart test/punch_pending_screen_test.dart`
Expected: erro de compilação (`excusedDays` não existe)

- [ ] **Step 3: Implementar** o parâmetro em `findPunchIssues`, `fieldDays` na fonte (chamando `getFieldDaysRange`) e o uso no carregamento; atualizar `docs/ARCHITECTURE.md`.

- [ ] **Step 4: Rodar tudo**

Run: `cd frontend && flutter test && flutter analyze && cd ../backend && python3 -m unittest test_work_schedule 2>&1 | tail -3`
Expected: `All tests passed!`, `No issues found!` e `OK`

- [ ] **Step 5: Commit**

```bash
git add frontend/lib frontend/test docs/ARCHITECTURE.md
git commit -m "Equipe de campo do dia: Pendencias respeitam folga e outro; documentacao"
```
