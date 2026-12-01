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
}
