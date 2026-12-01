import 'package:cloud_firestore/cloud_firestore.dart';

/// SENHA PADRAO VALE 48H (01/12/2026): a mesma regra do backend
/// (DEFAULT_PASSWORD_VALID_FOR). Sem a palavra-chave do site, a 123456 so
/// vale 48h depois que o admin cadastra a pessoa ou volta a senha padrao;
/// depois disso o login recusa e o admin volta a senha padrao de novo.
const Duration defaultPasswordValidFor = Duration(hours: 48);

DateTime? _date(Object? value) {
  if (value is Timestamp) return value.toDate();
  if (value is DateTime) return value;
  return DateTime.tryParse(value?.toString() ?? '');
}

/// Ate quando a senha padrao pendente de [user] vale: 48h depois de
/// temporary_password_at (cadastro de antes da regra: do created_at). Null
/// sem senha padrao pendente ou sem nenhuma das datas.
DateTime? defaultPasswordValidUntil(Map<dynamic, dynamic> user) {
  if (user['must_change_password'] != true) return null;
  final since =
      _date(user['temporary_password_at']) ?? _date(user['created_at']);
  return since?.add(defaultPasswordValidFor);
}

/// A senha padrao de [user] esta pendente e ja venceu em [now].
bool defaultPasswordExpired(Map<dynamic, dynamic> user, DateTime now) {
  if (user['must_change_password'] != true) return false;
  final until = defaultPasswordValidUntil(user);
  return until == null || !now.isBefore(until);
}
