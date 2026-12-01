/// PAUSA DO ALMOCO DE NO MINIMO 1H NA TELA (01/12/2026, decisao do gestor).
///
/// Na equipe de campo todo mundo almoca 1h: o botao de voltar da pausa do
/// almoco so libera 1h depois do inicio. A pausa e o almoco quando comeca
/// entre 10:00 e 15:00 (a do cafe das 9h e a do jantar ficam livres). Quem
/// esquece de voltar segue como antes: a pausa aberta ha 3h fecha sozinha com
/// 1h. A folha tambem desconta no minimo 1h do almoco (lunchMinimum em
/// timesheet.dart), entao uma volta mais cedo que escapar daqui (ponto
/// lancado pelo gestor, app antigo) nao paga o almoco. Estagiario e hora
/// corrida e fica de fora.
const Duration lunchBreakMinimum = Duration(hours: 1);

/// A pausa iniciada em [start] (hora local) e a do almoco.
bool isLunchBreakStart(DateTime start) => start.hour >= 10 && start.hour < 15;

/// Ate quando a volta da pausa iniciada em [start] fica travada em [now];
/// null quando ja pode voltar (ou a pausa nao e o almoco, ou e estagiario).
DateTime? lunchReturnLockedUntil({
  required DateTime start,
  required DateTime now,
  required bool intern,
}) {
  if (intern || !isLunchBreakStart(start)) return null;
  final until = start.add(lunchBreakMinimum);
  return now.isBefore(until) ? until : null;
}
