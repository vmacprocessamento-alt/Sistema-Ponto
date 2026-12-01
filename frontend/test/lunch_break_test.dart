import 'package:flutter_test/flutter_test.dart';
import 'package:ponto_app/utils/lunch_break.dart';

/// Volta do almoco so libera 1h depois do inicio (01/12/2026).
void main() {
  final start = DateTime(2026, 12, 2, 12, 5);

  test('trava ate 1h depois do inicio do almoco', () {
    expect(
        lunchReturnLockedUntil(
            start: start, now: DateTime(2026, 12, 2, 12, 40), intern: false),
        DateTime(2026, 12, 2, 13, 5));
    expect(
        lunchReturnLockedUntil(
            start: start, now: DateTime(2026, 12, 2, 13, 5), intern: false),
        isNull);
  });

  test('so o almoco (inicio entre 10:00 e 15:00) e so a equipe de campo', () {
    DateTime? lockAt(int hour, int minute, {bool intern = false}) =>
        lunchReturnLockedUntil(
            start: DateTime(2026, 12, 2, hour, minute),
            now: DateTime(2026, 12, 2, hour, minute + 15),
            intern: intern);
    expect(lockAt(9, 50), isNull); // cafe
    expect(lockAt(10, 0), isNotNull);
    expect(lockAt(14, 59), isNotNull);
    expect(lockAt(15, 0), isNull);
    expect(lockAt(20, 0), isNull); // jantar
    expect(lockAt(12, 0, intern: true), isNull); // estagiario e hora corrida
  });

  test('refeicao declarada fecha com 1h, de dia ou de noite', () {
    final dinner = DateTime(2026, 12, 2, 19, 40);
    expect(breakMeal(start: dinner, intern: false, meal: mealDinner),
        mealDinner);
    expect(breakAutoCloseAfter(start: dinner, intern: false, meal: mealDinner),
        const Duration(hours: 1));
    // Almoco declarado fora do horario tambem (almoco tardio).
    expect(
        breakAutoCloseAfter(
            start: DateTime(2026, 12, 2, 16), intern: false, meal: mealLunch),
        const Duration(hours: 1));
  });

  test('pausa sem refeicao: almoco pelo horario, o resto com 3h', () {
    expect(breakMeal(start: start, intern: false), mealLunch);
    expect(breakAutoCloseAfter(start: start, intern: false),
        const Duration(hours: 1));
    final coffee = DateTime(2026, 12, 2, 9, 30);
    expect(breakMeal(start: coffee, intern: false), isNull);
    expect(breakAutoCloseAfter(start: coffee, intern: false),
        const Duration(hours: 3));
    // Estagiario: sempre 3h, mesmo com refeicao.
    expect(breakAutoCloseAfter(start: start, intern: true, meal: mealLunch),
        const Duration(hours: 3));
    expect(breakMeal(start: start, intern: false, meal: 'cafe'), mealLunch);
  });

  test('nomes na tela', () {
    expect(mealName(mealLunch), 'Almoço');
    expect(mealName(mealDinner), 'Janta');
    expect(mealClosedTitle(mealDinner), 'Janta encerrada');
    expect(mealClosedTitle(mealLunch), 'Almoço encerrado');
  });

  test('pergunta e aviso antes de abrir a refeicao', () {
    expect(mealOpenQuestion(mealLunch), 'Abrir o almoço agora?');
    expect(mealOpenQuestion(mealDinner), 'Abrir a janta agora?');
    expect(mealOpenWarning(mealLunch, DateTime(2026, 12, 2, 12, 5)),
        startsWith('O almoço fecha sozinho às 13:05 (1 hora).'));
    expect(mealOpenWarning(mealDinner, DateTime(2026, 12, 2, 23, 30)),
        startsWith('A janta fecha sozinha às 00:30 (1 hora).'));
  });
}
