import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:ponto_app/screens/month_overview.dart';

/// O mes na Dash: meta e saldo so para o estagiario; quem faz o proprio
/// horario ve so as horas e as extras.
void main() {
  // Quarta, 28/10/2026, ultimo dia do periodo 29/09 a 28/10.
  final hoje = DateTime(2026, 10, 28, 17);

  Map<String, dynamic> dia(String date, double horas,
          {String? entrada, String? saida, double extras = 0}) =>
      {
        'date': date,
        'check_in': entrada,
        'check_out': saida,
        'total_hours': horas,
        'overtime_hours': extras,
        'extra_50': extras,
      };

  final dias = [
    dia('2026-10-13', 11.5, entrada: '08:00', saida: '19:30', extras: 3.5),
    dia('2026-10-14', 6, entrada: '13:30', saida: '19:30'),
    dia('2026-10-27', 4.5, entrada: '08:00', saida: '12:30'),
  ];

  setUpAll(() => initializeDateFormatting('pt_BR'));

  setUp(() {
    MonthOverview.debugNow = () => hoje;
    MonthOverview.debugLoader = (start, end) async => {
          'daily_records': dias,
          'summary': {
            'total_hours': '22.0',
            'total_extras': '0',
            'total_50': '3.5',
            'total_100': '0',
          },
        };
  });

  tearDown(() {
    MonthOverview.debugNow = null;
    MonthOverview.debugLoader = null;
  });

  Future<void> abrir(WidgetTester tester, Map<String, dynamic> user) async {
    tester.view.physicalSize = const Size(900, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: SingleChildScrollView(child: MonthOverview(user: user)),
      ),
    ));
    await tester.pumpAndSettle();
  }

  bool temTexto(String trecho) => find
      .byWidgetPredicate((w) =>
          (w is Text && (w.data ?? w.textSpan?.toPlainText() ?? '').contains(trecho)) ||
          (w is RichText && w.text.toPlainText().contains(trecho)))
      .evaluate()
      .isNotEmpty;

  testWidgets('quem faz o proprio horario nao ve meta nem falta',
      (tester) async {
    await abrir(tester, {'id': 'u1', 'role': 'employee', 'job_title': 'Operador'});

    expect(temTexto('HORAS NO MÊS'), isTrue);
    expect(temTexto('22h 00m'), isTrue);
    expect(temTexto('Horas extras'), isTrue);
    expect(temTexto('50%: 3h 30m'), isTrue);
    for (final proibido in ['meta', 'falta', 'abaixo', 'Faltam', 'SALDO', 'esperad']) {
      expect(temTexto(proibido), isFalse, reason: 'apareceu "$proibido"');
    }
  });

  testWidgets('estagiario ve o saldo e as faltas', (tester) async {
    await abrir(tester, {'id': 'u2', 'role': 'intern', 'daily_hours': 6});

    expect(temTexto('SEU SALDO ATÉ ONTEM'), isTrue);
    expect(temTexto('falta'), isTrue);
    expect(temTexto('HORAS NO MÊS'), isFalse);
  });

  testWidgets('cargo "Estagiario" com papel de funcionario conta como estagiario',
      (tester) async {
    await abrir(tester, {'id': 'u3', 'role': 'employee', 'job_title': 'Estagiário'});
    expect(temTexto('SEU SALDO ATÉ ONTEM'), isTrue);
  });

  testWidgets('tocar no dia mostra os horarios dele', (tester) async {
    await abrir(tester, {'id': 'u1', 'role': 'employee'});

    await tester.tap(find.text('11h30'));
    await tester.pumpAndSettle();

    expect(temTexto('Terça-feira, 13/10'), isTrue);
    expect(temTexto('Trabalhou: 08:00 – 19:30'), isTrue);
    expect(temTexto('Horas extras neste dia: 3h 30m'), isTrue);
  });

  testWidgets('hoje vem atualizado pela Dash', (tester) async {
    tester.view.physicalSize = const Size(900, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: SingleChildScrollView(
          child: MonthOverview(
            user: const {'id': 'u1', 'role': 'employee'},
            todayRecord: dia('2026-10-28', 2, entrada: '08:00'),
          ),
        ),
      ),
    ));
    await tester.pumpAndSettle();

    // Hoje (selecionado ao abrir): turno aberto desde as 08:00.
    expect(temTexto('Trabalhou: 08:00 – agora'), isTrue);
    expect(temTexto('24h 00m'), isTrue); // 22h do mes + 2h de hoje
  });

  testWidgets('operador ve a composicao sem "fora do horario"',
      (tester) async {
    await abrir(tester, {'id': 'u1', 'role': 'employee', 'job_title': 'Operador'});

    expect(temTexto('COMPOSIÇÃO DAS HORAS'), isTrue);
    expect(temTexto('Toda hora trabalhada conta'), isTrue);
    expect(temTexto('Extra 50%'), isTrue);
    expect(temTexto('Fora do horário'), isFalse);
    expect(temTexto('DIAS TRABALHADOS'), isTrue);
    expect(temTexto('DESTAQUES'), isTrue);
    expect(temTexto('13/10 · 11h 30m'), isTrue); // dia mais longo
  });

  testWidgets('estagiario ve o horario e a regra de compensar na composicao',
      (tester) async {
    await abrir(tester, {'id': 'u2', 'role': 'intern', 'daily_hours': 6});

    expect(temTexto('só com liberação do gestor'), isTrue);
    expect(temTexto('compensa o mês'), isTrue);
    expect(temTexto('acima do mês, 50% e 100%'), isTrue);
  });

  testWidgets(
      'estagiario: hora fora do horario compensa o mes antes de virar extra '
      '(01/12/2026)', (tester) async {
    // O caso do Yan em novembro: 06/11 das 12:30 as 18:30 (6h, so 5h dentro
    // das 13:30-19:30) e 19/11 das 13:30 as 21:30 (2h a mais). A Dash dava
    // 119h normais; a hora de 06/11 fecha as 120h e so 1h vira extra.
    MonthOverview.debugNow = () => DateTime(2026, 11, 28, 10);
    final days = [
      '2026-10-29', '2026-10-30', '2026-11-03', '2026-11-04',
      '2026-11-05', '2026-11-09', '2026-11-10', '2026-11-11',
      '2026-11-12', '2026-11-13', '2026-11-16', '2026-11-17',
      '2026-11-18', '2026-11-23', '2026-11-24', '2026-11-25',
      '2026-11-26', '2026-11-27',
    ];
    MonthOverview.debugLoader = (start, end) async => {
          'daily_records': [
            for (final day in days) dia(day, 6, entrada: '13:30', saida: '19:30'),
            {
              'date': '2026-11-06',
              'check_in': '12:30',
              'check_out': '18:30',
              'total_hours': 6.0,
              'regular_hours': 5.0,
              'overtime_hours': 1.0,
            },
            {
              'date': '2026-11-19',
              'check_in': '13:30',
              'check_out': '21:30',
              'total_hours': 8.0,
              'regular_hours': 6.0,
              'overtime_hours': 2.0,
            },
          ],
          'summary': {'total_hours': '122.0'},
        };
    await abrir(tester, {'id': 'e1', 'role': 'intern', 'name': 'Yan'});

    String valorDe(String linha) {
      final row = find.ancestor(
          of: find.text(linha), matching: find.byType(Row));
      final texts = tester.widgetList<Text>(
          find.descendant(of: row.first, matching: find.byType(Text)));
      return texts.last.data ?? '';
    }

    expect(valorDe('Normal'), '120h 00m');
    expect(valorDe('Extra'), '2h 00m');
    expect(temTexto('até fechar as 120h 00m do mês'), isTrue);

    // No dia 06/11 a hora fora do horario aparece, mas nao como extra.
    await tester.tap(find.text('6h00').at(5));
    await tester.pumpAndSettle();
    expect(temTexto('Sexta-feira, 06/11'), isTrue);
    expect(temTexto('Fora do horário: 1h 00m (compensa as horas do mês)'),
        isTrue);
    expect(temTexto('Horas extras neste dia'), isFalse);
  });

  testWidgets('feriado nao conta nas horas esperadas do estagiario (01/12/2026)',
      (tester) async {
    // Fechamento 29/10 a 28/11/2026: 22 dias de segunda a sexta, menos os
    // feriados 02/11 e 20/11 = 20 dias x 6h = 120h esperadas.
    MonthOverview.debugNow = () => DateTime(2026, 11, 28, 10);
    MonthOverview.debugLoader = (start, end) async => {
          'daily_records': [
            for (final day in [
              '2026-10-29', '2026-10-30', '2026-11-03', '2026-11-04',
              '2026-11-05', '2026-11-06', '2026-11-09', '2026-11-10',
              '2026-11-11', '2026-11-12', '2026-11-13', '2026-11-16',
              '2026-11-17', '2026-11-18', '2026-11-19', '2026-11-23',
              '2026-11-24', '2026-11-25', '2026-11-26', '2026-11-27',
            ])
              dia(day, 6, entrada: '13:30', saida: '19:30'),
          ],
          'summary': {'total_hours': '120.0'},
        };
    await abrir(tester, {'id': 'e1', 'role': 'intern', 'name': 'Estagiario'});
    expect(temTexto('20 dias úteis'), isTrue);
    expect(temTexto('sem os feriados'), isTrue);
    expect(temTexto('120h 00m de 120h 00m'), isTrue);
    expect(temTexto('a compensar'), isFalse);
    expect(temTexto('feriado incluído'), isFalse);
  });

  testWidgets(
      'dia de folga mostra FOLGA e o detalhe mostra o projeto (01/12/2026)',
      (tester) async {
    MonthOverview.debugLoader = (start, end) async => {
          'daily_records': dias,
          'summary': {'total_hours': '22.0', 'total_50': '3.5'},
          'field_days': {
            '2026-10-13': {'status': 'project', 'project': 'Obra Taguatinga'},
            '2026-10-20': {'status': 'folga'},
          },
        };
    await abrir(tester, {'id': 'u1', 'role': 'employee', 'job_title': 'Operador'});

    expect(find.text('FOLGA'), findsOneWidget);
    await tester.tap(find.text('11h30'));
    await tester.pumpAndSettle();
    expect(temTexto('Projeto: Obra Taguatinga'), isTrue);
  });
}
