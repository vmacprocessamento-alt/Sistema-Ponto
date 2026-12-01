/// REFEICAO DE 1H NA TELA (01/12/2026, decisoes do gestor).
///
/// Na equipe de campo as pausas sao so "Abrir almoco" e "Abrir janta": a
/// batida leva a refeicao (campo meal) e nao ha botao de voltar. A refeicao
/// fecha sozinha com 1h (aqui no app e no job do servidor), para ninguem
/// errar a volta. Estagiario segue com as pausas de sempre.
///
/// Antes disso (e para pausa sem refeicao, de app antigo):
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

/// Refeicoes da equipe de campo (campo meal da batida de inicio da pausa).
const String mealLunch = 'almoco';
const String mealDinner = 'janta';
const Set<String> meals = {mealLunch, mealDinner};

/// Nome da refeicao para a tela.
String mealName(String meal) => meal == mealDinner ? 'Janta' : 'Almoço';

/// Pergunta antes de abrir a refeicao: "Abrir o almoço agora?".
String mealOpenQuestion(String meal) =>
    meal == mealDinner ? 'Abrir a janta agora?' : 'Abrir o almoço agora?';

/// O aviso da pergunta: fecha sozinha com 1h e nao da para voltar antes.
String mealOpenWarning(String meal, DateTime at) {
  final until = at.add(lunchBreakMinimum);
  final hh = until.hour.toString().padLeft(2, '0');
  final mm = until.minute.toString().padLeft(2, '0');
  return meal == mealDinner
      ? 'A janta fecha sozinha às $hh:$mm (1 hora). Não dá para voltar antes '
          'nem cancelar depois de abrir.'
      : 'O almoço fecha sozinho às $hh:$mm (1 hora). Não dá para voltar antes '
          'nem cancelar depois de abrir.';
}

/// "Almoço encerrado" / "Janta encerrada".
String mealClosedTitle(String meal) =>
    meal == mealDinner ? 'Janta encerrada' : 'Almoço encerrado';

/// A refeicao da pausa aberta desde [start]: a declarada na batida ou, sem
/// ela (app antigo), o almoco pelo horario. Null para estagiario e pausa comum.
String? breakMeal({
  required DateTime start,
  required bool intern,
  String? meal,
}) {
  if (intern) return null;
  if (meal != null && meals.contains(meal)) return meal;
  return isLunchBreakStart(start) ? mealLunch : null;
}

/// Depois de quanto tempo a pausa aberta fecha sozinha: refeicao com 1h, as
/// outras (e as do estagiario) com 3h. A mesma regra do backend
/// (_break_close_after).
Duration breakAutoCloseAfter({
  required DateTime start,
  required bool intern,
  String? meal,
}) =>
    breakMeal(start: start, intern: intern, meal: meal) != null
        ? lunchBreakMinimum
        : const Duration(hours: 3);
