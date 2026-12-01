import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ponto_app/utils/default_password.dart';

/// Senha padrao vale 48h (01/12/2026), a mesma regra do backend.
void main() {
  final reset = DateTime(2026, 12, 1, 9);

  test('vale ate 48h depois de voltar a senha padrao', () {
    final user = {
      'must_change_password': true,
      'temporary_password_at': Timestamp.fromDate(reset),
      'created_at': Timestamp.fromDate(DateTime(2026, 1, 5)),
    };
    expect(defaultPasswordValidUntil(user), DateTime(2026, 12, 3, 9));
    expect(defaultPasswordExpired(user, DateTime(2026, 12, 3, 8, 59)), isFalse);
    expect(defaultPasswordExpired(user, DateTime(2026, 12, 3, 9)), isTrue);
  });

  test('cadastro de antes da regra conta do created_at; sem data, venceu', () {
    final old = {'must_change_password': true, 'created_at': reset};
    expect(defaultPasswordValidUntil(old), DateTime(2026, 12, 3, 9));
    expect(defaultPasswordExpired({'must_change_password': true}, reset),
        isTrue);
  });

  test('com a senha propria criada nao ha prazo', () {
    final done = {
      'must_change_password': false,
      'temporary_password_at': Timestamp.fromDate(DateTime(2026, 1, 1)),
    };
    expect(defaultPasswordValidUntil(done), isNull);
    expect(defaultPasswordExpired(done, reset), isFalse);
  });
}
