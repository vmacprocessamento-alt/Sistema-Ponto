import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../services/api_service.dart';
import '../utils/field_day.dart';

/// Onde a tela le e grava. Os testes trocam por uma fonte falsa.
class FieldDaySource {
  const FieldDaySource();

  Future<Map<String, dynamic>> sheet(DateTime day) =>
      ApiService().getFieldDaySheet(day);

  Future<int> save(DateTime day, List<Map<String, dynamic>> items) =>
      ApiService().saveFieldDays(day, items);

  Future<void> clear(String userId, DateTime day) =>
      ApiService().clearFieldDay(userId, day);
}

/// O dia que a tela abre pelo link da notificacao ("/?tela=equipe&data=
/// 2026-12-02", backend _send_field_day_reminder): o da data, ou hoje se
/// faltar ou for invalida. Null sem tela=equipe.
DateTime? fieldDayFromUrl(Uri uri) {
  if (uri.queryParameters['tela'] != 'equipe') return null;
  final day = DateTime.tryParse(uri.queryParameters['data'] ?? '') ??
      DateTime.now();
  return DateTime(day.year, day.month, day.day);
}

/// EQUIPE DE CAMPO DO DIA (01/12/2026): o gestor marca, para cada pessoa da
/// equipe de campo, o projeto, FOLGA ou Outro. Quem nao bateu ponto vem
/// primeiro. As sugestoes (projeto de ontem, FOLGA no fim de semana) so valem
/// depois de Salvar. So o admin grava; o gestor (manager) so ve.
class FieldDayScreen extends StatefulWidget {
  const FieldDayScreen({
    super.key,
    required this.day,
    this.source = const FieldDaySource(),
    this.now,
  });

  final DateTime day;
  final FieldDaySource source;

  /// Relogio da tela (para teste).
  final DateTime Function()? now;

  @override
  State<FieldDayScreen> createState() => _FieldDayScreenState();
}

class _Row {
  _Row({
    required this.userId,
    required this.name,
    required this.section,
    required this.firstPunch,
    required this.saved,
    required this.status,
    required String project,
    required String note,
  })  : project = TextEditingController(text: project),
        note = TextEditingController(text: note);

  final String userId;
  final String name;
  final String section;
  final String? firstPunch;
  final FieldDayMark? saved;
  FieldDayStatus? status;
  final TextEditingController project;
  final TextEditingController note;
  final FocusNode focus = FocusNode();

  /// O que esta escolhido na tela agora (null: nada).
  FieldDayMark? get current => status == null
      ? null
      : FieldDayMark(status!,
          project: status == FieldDayStatus.project
              ? project.text.trim()
              : null,
          note: status == FieldDayStatus.other ? note.text.trim() : null);

  /// Ja gravado e sem mudanca na tela.
  bool get isSaved {
    final now = current;
    final mark = saved;
    return mark != null &&
        now != null &&
        now.status == mark.status &&
        (now.project ?? '') == (mark.project ?? '') &&
        (now.note ?? '') == (mark.note ?? '');
  }

  void dispose() {
    project.dispose();
    note.dispose();
    focus.dispose();
  }
}

class _FieldDayScreenState extends State<FieldDayScreen> {
  static const Color _wine = Color(0xFF8B0000);
  static const _sections = [
    ('missing', 'NÃO BATERAM PONTO'),
    ('punched', 'BATERAM PONTO'),
    ('daily', 'DIÁRIAS'),
  ];

  late DateTime _day;
  bool _loading = true;
  bool _saving = false;
  String? _error;
  bool _canEdit = false;
  List<String> _projects = const [];
  List<_Row> _rows = const [];

  DateTime get _today {
    final now = (widget.now ?? DateTime.now)();
    return DateTime(now.year, now.month, now.day);
  }

  @override
  void initState() {
    super.initState();
    _day = DateTime(widget.day.year, widget.day.month, widget.day.day);
    _load();
  }

  @override
  void dispose() {
    for (final row in _rows) {
      row.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final day = _day;
    try {
      final data = await widget.source.sheet(day);
      if (!mounted || day != _day) return;
      final rows = <_Row>[
        for (final raw in (data['people'] as List? ?? const []))
          _rowFrom(Map<String, dynamic>.from(raw as Map)),
      ];
      setState(() {
        for (final row in _rows) {
          row.dispose();
        }
        _rows = rows;
        _canEdit = data['can_edit'] == true;
        _projects = [
          for (final name in (data['projects'] as List? ?? const []))
            name.toString(),
        ];
        _loading = false;
      });
    } catch (e) {
      if (!mounted || day != _day) return;
      setState(() {
        _error = e.toString().replaceFirst('Exception: ', '');
        _loading = false;
      });
    }
  }

  _Row _rowFrom(Map<String, dynamic> person) {
    final saved = person['mark'] is Map
        ? FieldDayMark.fromJson(person['mark'] as Map)
        : null;
    final suggestion = person['suggestion'] is Map
        ? FieldDayMark.fromJson(person['suggestion'] as Map)
        : null;
    final start = saved ?? suggestion;
    return _Row(
      userId: person['user_id'].toString(),
      name: person['name']?.toString() ?? '',
      section: person['section']?.toString() ?? 'missing',
      firstPunch: person['first_punch']?.toString(),
      saved: saved,
      status: start?.status,
      project: start?.status == FieldDayStatus.project
          ? (start?.project ?? '')
          : '',
      note: start?.status == FieldDayStatus.other ? (start?.note ?? '') : '',
    );
  }

  void _shiftDay(int delta) {
    setState(() => _day = DateTime(_day.year, _day.month, _day.day + delta));
    _load();
  }

  void _choose(_Row row, FieldDayStatus status) {
    setState(() {
      row.status = row.status == status ? null : status;
      if (row.status != FieldDayStatus.project) row.project.clear();
    });
  }

  void _typedProject(_Row row, String text) {
    setState(() {
      if (text.trim().isNotEmpty) {
        row.status = FieldDayStatus.project;
      } else if (row.status == FieldDayStatus.project) {
        row.status = null;
      }
    });
  }

  void _message(String text) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(text)));
  }

  Future<void> _save() async {
    if (_rows.any((row) =>
        row.status == FieldDayStatus.other && row.note.text.trim().isEmpty)) {
      _message('Escreva o motivo em Outro.');
      return;
    }
    // So o que e novo ou mudou: quem ja esta salvo e igual nao e regravado.
    final items = <Map<String, dynamic>>[
      for (final row in _rows)
        if (row.status != null && !row.isSaved)
          {
            'user_id': row.userId,
            'status': row.status!.wire,
            if (row.status == FieldDayStatus.project)
              'project': row.project.text.trim(),
            if (row.status == FieldDayStatus.other)
              'note': row.note.text.trim(),
          },
    ];
    if (items.isEmpty) {
      _message('Nada novo para salvar.');
      return;
    }
    setState(() => _saving = true);
    try {
      await widget.source.save(_day, items);
      if (!mounted) return;
      _message('Dia salvo.');
      await _load();
    } catch (e) {
      if (mounted) _message(e.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _clear(_Row row) async {
    try {
      await widget.source.clear(row.userId, _day);
      if (!mounted) return;
      _message('Marcação de ${row.name} apagada.');
      await _load();
    } catch (e) {
      if (mounted) _message(e.toString().replaceFirst('Exception: ', ''));
    }
  }

  String _dayTitle() {
    try {
      return DateFormat("EEEE, dd/MM", 'pt_BR').format(_day);
    } catch (_) {
      return DateFormat('dd/MM/yyyy').format(_day);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Equipe de campo do dia'),
        backgroundColor: _wine,
        foregroundColor: Colors.white,
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(8, 8, 8, 0),
            child: Row(
              children: [
                IconButton(
                  key: const Key('dia-anterior'),
                  tooltip: 'Dia anterior',
                  icon: const Icon(Icons.chevron_left),
                  onPressed: _loading ? null : () => _shiftDay(-1),
                ),
                Expanded(
                  child: Text('Equipe de campo · ${_dayTitle()}',
                      textAlign: TextAlign.center,
                      style: const TextStyle(
                          fontSize: 16, fontWeight: FontWeight.bold)),
                ),
                IconButton(
                  key: const Key('dia-proximo'),
                  tooltip: 'Próximo dia',
                  icon: const Icon(Icons.chevron_right),
                  onPressed: _loading || !_day.isBefore(_today)
                      ? null
                      : () => _shiftDay(1),
                ),
              ],
            ),
          ),
          if (!_loading && _error == null && _rows.isNotEmpty)
            Text(
                'Salvos: ${_rows.where((row) => row.isSaved).length} '
                'de ${_rows.length}',
                style: const TextStyle(fontSize: 12, color: Colors.grey)),
          Expanded(child: _body()),
        ],
      ),
      // Na barra de baixo: o aviso (SnackBar) aparece acima do botao, sem
      // cobri-lo.
      bottomNavigationBar:
          _canEdit && !_loading && _error == null && _rows.isNotEmpty
              ? SafeArea(
                  top: false,
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: SizedBox(
                      width: double.infinity,
                      height: 48,
                      child: ElevatedButton(
                        key: const Key('salvar'),
                        onPressed: _saving ? null : _save,
                        style: ElevatedButton.styleFrom(
                            backgroundColor: _wine,
                            foregroundColor: Colors.white),
                        child: const Text('SALVAR',
                            style: TextStyle(fontWeight: FontWeight.bold)),
                      ),
                    ),
                  ),
                )
              : null,
    );
  }

  Widget _body() {
    if (_loading) {
      return const Center(child: CircularProgressIndicator(color: _wine));
    }
    if (_error != null) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(_error!, textAlign: TextAlign.center),
            TextButton(onPressed: _load, child: const Text('Tentar de novo')),
          ],
        ),
      );
    }
    if (_rows.isEmpty) {
      return const Center(child: Text('Ninguém da equipe de campo.'));
    }
    return ListView(
      padding: const EdgeInsets.fromLTRB(12, 4, 12, 12),
      children: [
        for (final (section, label) in _sections)
          if (_rows.any((row) => row.section == section)) ...[
            Padding(
              padding: const EdgeInsets.fromLTRB(4, 14, 4, 6),
              child: Text(label,
                  style: TextStyle(
                      fontSize: 12,
                      letterSpacing: 1,
                      fontWeight: FontWeight.bold,
                      color: section == 'missing' ? _wine : Colors.grey)),
            ),
            for (final row in _rows.where((row) => row.section == section))
              _rowCard(row),
          ],
      ],
    );
  }

  Widget _rowCard(_Row row) {
    final info = switch (row.section) {
      'punched' => 'entrou ${row.firstPunch ?? ''}',
      'daily' => 'diária',
      _ => 'sem ponto',
    };
    // Estado da linha: salvo (verde), alterado ou so escolhido/sugerido e
    // ainda nao gravado (laranja), ou nada (sem selo).
    final (badge, badgeColor) = row.isSaved
        ? ('Salvo', Colors.green.shade700)
        : row.saved != null
            ? ('Alterado, falta salvar', Colors.orange.shade800)
            : row.status != null
                ? ('Falta salvar', Colors.orange.shade800)
                : (null, null);
    final surface = Theme.of(context).cardColor;
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      // Tom vinho claro e opaco: o translucido ficava cinza escuro.
      color: row.section == 'missing'
          ? Color.alphaBlend(_wine.withValues(alpha: 0.07), surface)
          : surface,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(
            color: row.isSaved
                ? Colors.green.shade400
                : Colors.grey.withValues(alpha: 0.25)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(row.name,
                      style: const TextStyle(fontWeight: FontWeight.bold)),
                ),
                if (_canEdit && row.saved != null)
                  TextButton(
                    key: Key('limpar-${row.userId}'),
                    onPressed: () => _clear(row),
                    child: const Text('Limpar'),
                  ),
              ],
            ),
            // Selo e horario numa linha propria: no celular nao cabiam ao
            // lado do nome.
            Wrap(
              spacing: 12,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                if (badge != null)
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      if (row.isSaved)
                        Icon(Icons.check_circle, size: 16, color: badgeColor),
                      if (row.isSaved) const SizedBox(width: 4),
                      Text(badge,
                          style: TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.bold,
                              color: badgeColor)),
                    ],
                  ),
                Text(info,
                    style:
                        TextStyle(fontSize: 12, color: Colors.grey.shade700)),
              ],
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                ChoiceChip(
                  key: Key('folga-${row.userId}'),
                  label: const Text('FOLGA'),
                  selected: row.status == FieldDayStatus.folga,
                  onSelected: _canEdit
                      ? (_) => _choose(row, FieldDayStatus.folga)
                      : null,
                ),
                ChoiceChip(
                  key: Key('outro-${row.userId}'),
                  label: const Text('Outro'),
                  selected: row.status == FieldDayStatus.other,
                  onSelected: _canEdit
                      ? (_) => _choose(row, FieldDayStatus.other)
                      : null,
                ),
                // Largo o bastante para o nome inteiro do projeto, sem passar
                // da largura do celular.
                LayoutBuilder(
                  builder: (context, constraints) => SizedBox(
                    width: constraints.maxWidth < 420
                        ? constraints.maxWidth
                        : 420,
                    child: _projectField(row),
                  ),
                ),
              ],
            ),
            if (row.status == FieldDayStatus.other)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: TextField(
                  key: Key('outro-texto-${row.userId}'),
                  controller: row.note,
                  enabled: _canEdit,
                  onChanged: (_) => setState(() {}),
                  maxLength: 120,
                  decoration: const InputDecoration(
                      isDense: true,
                      labelText: 'Motivo (atestado, à disposição...)'),
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _projectField(_Row row) {
    return RawAutocomplete<String>(
      textEditingController: row.project,
      focusNode: row.focus,
      optionsBuilder: (value) => projectSuggestions(_projects, value.text),
      onSelected: (name) => _typedProject(row, name),
      fieldViewBuilder: (context, controller, focus, onSubmitted) => TextField(
        key: Key('projeto-${row.userId}'),
        controller: controller,
        focusNode: focus,
        enabled: _canEdit,
        maxLength: 80,
        onChanged: (text) => _typedProject(row, text),
        decoration: const InputDecoration(
            isDense: true, counterText: '', labelText: 'Projeto'),
      ),
      optionsViewBuilder: (context, onSelected, options) => Align(
        alignment: Alignment.topLeft,
        child: Material(
          elevation: 4,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 420, maxHeight: 240),
            child: ListView(
              padding: EdgeInsets.zero,
              shrinkWrap: true,
              children: [
                for (final name in options)
                  ListTile(
                    dense: true,
                    title: Text(name),
                    onTap: () => onSelected(name),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
