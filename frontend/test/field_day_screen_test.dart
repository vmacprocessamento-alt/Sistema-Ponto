import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:ponto_app/screens/field_day_screen.dart';

/// Tela "Equipe de campo do dia" (01/12/2026).
class _FakeSource extends FieldDaySource {
  _FakeSource(this.data);

  Map<String, dynamic> data;
  final saved = <Map<String, dynamic>>[];
  final cleared = <(String, DateTime)>[];

  @override
  Future<Map<String, dynamic>> sheet(DateTime day) async => data;

  @override
  Future<int> save(DateTime day, List<Map<String, dynamic>> items) async {
    saved.addAll(items);
    // Como o backend: a marcacao gravada volta na proxima leitura da tela.
    for (final item in items) {
      for (final person in data['people'] as List) {
        if (person['user_id'] == item['user_id']) {
          person['mark'] = {
            'status': item['status'],
            'project': item['project'],
            'note': item['note'],
          };
        }
      }
    }
    return items.length;
  }

  @override
  Future<void> clear(String userId, DateTime day) async =>
      cleared.add((userId, day));
}

Map<String, dynamic> _sheet({bool canEdit = true, Map<String, dynamic>? almirMark}) => {
      'date': '2026-12-02',
      'can_edit': canEdit,
      'projects': ['Obra Taguatinga', 'Obra Ceilândia'],
      'people': [
        {
          'user_id': 'f2',
          'name': 'Almir',
          'section': 'missing',
          'first_punch': null,
          'mark': almirMark,
          'suggestion': null,
        },
        {
          'user_id': 'f1',
          'name': 'Guilherme',
          'section': 'punched',
          'first_punch': '06:58',
          'mark': null,
          'suggestion': {'status': 'project', 'project': 'Obra Taguatinga'},
        },
      ],
    };

void main() {
  setUpAll(() => initializeDateFormatting('pt_BR'));

  Future<void> open(WidgetTester tester, _FakeSource source) async {
    tester.view.physicalSize = const Size(900, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      home: FieldDayScreen(
        day: DateTime(2026, 12, 2),
        source: source,
        now: () => DateTime(2026, 12, 2, 9),
      ),
    ));
    await tester.pumpAndSettle();
  }

  testWidgets('quem nao bateu em destaque; Salvar grava sugestao e escolhas',
      (tester) async {
    final source = _FakeSource(_sheet());
    await open(tester, source);

    expect(find.text('NÃO BATERAM PONTO'), findsOneWidget);
    expect(find.text('BATERAM PONTO'), findsOneWidget);
    expect(find.text('entrou 06:58'), findsOneWidget);

    await tester.tap(find.byKey(const Key('folga-f2')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('salvar')));
    await tester.pumpAndSettle();

    expect(source.saved, [
      {'user_id': 'f2', 'status': 'folga'},
      {'user_id': 'f1', 'status': 'project', 'project': 'Obra Taguatinga'},
    ]);
    expect(find.text('Dia salvo.'), findsOneWidget);
  });

  testWidgets('gestor so ve; dia de hoje nao avanca', (tester) async {
    await open(tester, _FakeSource(_sheet(canEdit: false)));

    expect(find.byKey(const Key('salvar')), findsNothing);
    final next =
        tester.widget<IconButton>(find.byKey(const Key('dia-proximo')));
    expect(next.onPressed, isNull);
  });

  testWidgets('Outro pede texto; Limpar apaga a marcacao gravada',
      (tester) async {
    final source = _FakeSource(_sheet(almirMark: {'status': 'folga'}));
    await open(tester, source);

    await tester.tap(find.byKey(const Key('limpar-f2')));
    await tester.pumpAndSettle();
    expect(source.cleared, [('f2', DateTime(2026, 12, 2))]);

    await tester.tap(find.byKey(const Key('outro-f1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('salvar')));
    await tester.pumpAndSettle();
    expect(find.text('Escreva o motivo em Outro.'), findsOneWidget);
    expect(source.saved, isEmpty);
  });

  test('abre a tela pelo link da notificacao', () {
    expect(fieldDayFromUrl(Uri.parse('https://x/?tela=equipe&data=2026-12-02')),
        DateTime(2026, 12, 2));
    expect(fieldDayFromUrl(Uri.parse('https://x/')), isNull);
    final today = DateTime.now();
    expect(fieldDayFromUrl(Uri.parse('https://x/?tela=equipe&data=xx')),
        DateTime(today.year, today.month, today.day));
  });

  testWidgets('depois de salvar mostra Salvo e continua editavel (01/12/2026)',
      (tester) async {
    final source = _FakeSource(_sheet());
    await open(tester, source);
    expect(find.text('Salvos: 0 de 2'), findsOneWidget);
    // A sugestao do projeto ainda nao foi gravada.
    expect(find.text('Falta salvar'), findsOneWidget);

    await tester.tap(find.byKey(const Key('folga-f2')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('salvar')));
    await tester.pumpAndSettle();

    expect(find.text('Salvos: 2 de 2'), findsOneWidget);
    expect(find.text('Salvo'), findsNWidgets(2));
    expect(find.text('Falta salvar'), findsNothing);

    // Mudar o que ja foi salvo: avisa e grava so essa linha.
    source.saved.clear();
    await tester.tap(find.byKey(const Key('outro-f2')));
    await tester.pumpAndSettle();
    expect(find.text('Alterado, falta salvar'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('outro-texto-f2')), 'Atestado');
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('salvar')));
    await tester.pumpAndSettle();
    expect(source.saved, [
      {'user_id': 'f2', 'status': 'other', 'note': 'Atestado'},
    ]);
  });

  testWidgets('cabe num celular de 360 px', (tester) async {
    tester.view.physicalSize = const Size(360, 740);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      home: FieldDayScreen(
        day: DateTime(2026, 12, 2),
        source: _FakeSource(_sheet(almirMark: {'status': 'folga'})),
        now: () => DateTime(2026, 12, 2, 9),
      ),
    ));
    await tester.pumpAndSettle();
    // Muda a linha salva: o selo mais longo ("Alterado, falta salvar").
    await tester.tap(find.byKey(const Key('outro-f2')));
    await tester.pumpAndSettle();
    expect(find.text('Alterado, falta salvar'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
