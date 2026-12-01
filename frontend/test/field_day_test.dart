import 'package:flutter_test/flutter_test.dart';
import 'package:ponto_app/utils/field_day.dart';

/// Equipe de campo do dia (01/12/2026): marcacao e sugestoes de projeto.
void main() {
  test('label da marcacao', () {
    expect(
        FieldDayMark.fromJson({'status': 'project', 'project': 'Obra Taguatinga'})
            .label,
        'Projeto: Obra Taguatinga');
    expect(FieldDayMark.fromJson({'status': 'folga'}).label, 'Folga');
    expect(FieldDayMark.fromJson({'status': 'other', 'note': 'Atestado'}).label,
        'Outro: Atestado');
    expect(FieldDayStatus.fromWire('ferias'), isNull);
    expect(FieldDayMark.fromJson({'status': 'folga'}).toJson(),
        {'status': 'folga'});
  });

  test('sugestoes sem maiuscula nem acento, na ordem de uso', () {
    const known = ['Obra Ceilândia', 'Obra Taguatinga', 'Galpão Sul'];
    expect(projectSuggestions(known, 'ceilan'), ['Obra Ceilândia']);
    expect(projectSuggestions(known, 'OBRA'), ['Obra Ceilândia', 'Obra Taguatinga']);
    expect(projectSuggestions(known, 'galpao'), ['Galpão Sul']);
    expect(projectSuggestions(known, ''), known);
    expect(projectSuggestions(known, '', limit: 1), ['Obra Ceilândia']);
  });

  test('chave do dia', () {
    expect(fieldDayKey(DateTime(2026, 12, 2, 15, 30)), '2026-12-02');
  });
}
