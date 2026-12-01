/// EQUIPE DE CAMPO DO DIA (01/12/2026): o gestor marca, por pessoa e por dia,
/// o projeto, FOLGA ou Outro (docs/superpowers/specs/
/// 2026-12-01-equipe-de-campo-do-dia-design.md). Aqui ficam a marcacao e a
/// sugestao de projeto; a tela e screens/field_day_screen.dart.
library;

enum FieldDayStatus {
  project('project'),
  folga('folga'),
  other('other');

  const FieldDayStatus(this.wire);

  /// Como vai e volta do backend.
  final String wire;

  static FieldDayStatus? fromWire(String? value) {
    for (final status in values) {
      if (status.wire == value) return status;
    }
    return null;
  }
}

class FieldDayMark {
  const FieldDayMark(this.status, {this.project, this.note});

  /// Marcacao do backend ({status, project, note}); status desconhecido vira
  /// Outro sem texto.
  factory FieldDayMark.fromJson(Map<dynamic, dynamic> json) => FieldDayMark(
        FieldDayStatus.fromWire(json['status']?.toString()) ??
            FieldDayStatus.other,
        project: json['project']?.toString(),
        note: json['note']?.toString(),
      );

  final FieldDayStatus status;
  final String? project;
  final String? note;

  Map<String, dynamic> toJson() => {
        'status': status.wire,
        if (status == FieldDayStatus.project && project != null)
          'project': project,
        if (status == FieldDayStatus.other && note != null) 'note': note,
      };

  /// O que aparece no detalhe do dia no Dash.
  String get label => switch (status) {
        FieldDayStatus.project => 'Projeto: ${project ?? ''}',
        FieldDayStatus.folga => 'Folga',
        FieldDayStatus.other => 'Outro: ${note ?? ''}',
      };
}

const Map<String, String> _accents = {
  'á': 'a', 'à': 'a', 'â': 'a', 'ã': 'a', 'ä': 'a',
  'é': 'e', 'è': 'e', 'ê': 'e', 'ë': 'e',
  'í': 'i', 'ì': 'i', 'î': 'i', 'ï': 'i',
  'ó': 'o', 'ò': 'o', 'ô': 'o', 'õ': 'o', 'ö': 'o',
  'ú': 'u', 'ù': 'u', 'û': 'u', 'ü': 'u',
  'ç': 'c',
};

String _plain(String text) => [
      for (final ch in text.toLowerCase().split('')) _accents[ch] ?? ch,
    ].join();

/// Projetos ja usados ([known], o mais recente primeiro) que contem o que foi
/// digitado, sem diferenciar maiuscula e acento. Vazio: os primeiros.
List<String> projectSuggestions(List<String> known, String typed,
    {int limit = 8}) {
  final wanted = _plain(typed.trim());
  return [
    for (final name in known)
      if (wanted.isEmpty || _plain(name).contains(wanted)) name,
  ].take(limit).toList();
}

/// yyyy-MM-dd do dia (a chave das marcacoes).
String fieldDayKey(DateTime day) =>
    '${day.year.toString().padLeft(4, '0')}-'
    '${day.month.toString().padLeft(2, '0')}-'
    '${day.day.toString().padLeft(2, '0')}';
