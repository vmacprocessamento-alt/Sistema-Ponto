import 'package:flutter/material.dart';

/// Regras de tela da aba Frota (15/12/2026). As contas (troca de oleo, fotos
/// a cada 15 dias, custo por km) sao do backend (backend/frota.py); aqui fica
/// so como cada situacao aparece: texto, cor e ordem.

const Color frotaVinho = Color(0xFF8B0000);
const Color frotaVerde = Color(0xFF1F6B3A);
const Color frotaVerdeFundo = Color(0xFFE6F4EA);
const Color frotaLaranja = Color(0xFF8A4B00);
const Color frotaLaranjaFundo = Color(0xFFFFF4E5);
const Color frotaVermelho = Color(0xFFB91C1C);
const Color frotaVermelhoFundo = Color(0xFFFDECEC);
const Color frotaCinza = Color(0xFF6B6260);
const Color frotaCinzaFundo = Color(0xFFEEF0F2);

/// Tamanhos das telas do motorista: uso na rua, no sol e com pressa.
const double frotaTextoGrande = 20;
const double frotaTituloGrande = 26;
const double frotaBotaoAltura = 64;

/// As 5 fotos quinzenais, na ordem em que o motorista da a volta no carro.
const List<(String, String)> fotosQuinzenais = [
  ('painel', 'Painel (km)'),
  ('pneu_de', 'Dianteiro esquerdo'),
  ('pneu_dd', 'Dianteiro direito'),
  ('pneu_te', 'Traseiro esquerdo'),
  ('pneu_td', 'Traseiro direito'),
];

const Map<String, String> nomesManutencao = {
  'oleo': 'Troca de óleo',
  'pneus': 'Pneus',
  'revisao': 'Revisão geral',
  'freios': 'Freios',
  'correia': 'Correia',
  'outro': 'Outro serviço',
};

const Map<String, String> nomesTipoVeiculo = {
  'hilux': 'Hilux',
  's10': 'S10',
  'etios': 'Etios',
  'saveiro': 'Saveiro',
  'caminhao': 'Caminhão',
  'scudo': 'Fiat Scudo',
  'outro': 'Outro',
};

/// Imagem do veiculo pelo tipo; null para "outro" (mostra um icone).
String? imagemDoVeiculo(String? tipo) => const {
      'hilux',
      's10',
      'etios',
      'saveiro',
      'caminhao',
      'scudo'
    }.contains(tipo)
        ? 'assets/images/frota/$tipo.webp'
        : null;

class Etiqueta {
  const Etiqueta(this.texto, this.cor, this.fundo);

  final String texto;
  final Color cor;
  final Color fundo;
}

/// Situacao da troca de oleo (campo `oleo.status` do backend).
Etiqueta etiquetaOleo(String? status) {
  switch (status) {
    case 'vencida':
      return const Etiqueta('Vencida', frotaVermelho, frotaVermelhoFundo);
    case 'urgente':
      return const Etiqueta('Urgente', frotaVermelho, frotaVermelhoFundo);
    case 'em_breve':
      return const Etiqueta('Em breve', frotaLaranja, frotaLaranjaFundo);
    case 'em_dia':
      return const Etiqueta('Em dia', frotaVerde, frotaVerdeFundo);
    default:
      return const Etiqueta('Falta dado', frotaCinza, frotaCinzaFundo);
  }
}

/// "Óleo: faltam cerca de 800 km", "Óleo: passou 120 km" ou o que falta
/// informar.
String textoOleo(Map<String, dynamic>? oleo) {
  final faltam = (oleo?['faltam_km'] as num?)?.toInt();
  if (faltam == null) return 'Óleo: informe o km da última troca';
  if (faltam <= 0) return 'Óleo: passou ${milhar(-faltam)} km da troca';
  return 'Óleo: faltam cerca de ${milhar(faltam)} km';
}

/// Fotos quinzenais (campo `quinzenal` do backend).
Etiqueta etiquetaQuinzenal(Map<String, dynamic>? quinzenal) {
  switch (quinzenal?['status']) {
    case 'em_dia':
      return const Etiqueta('Em dia', frotaVerde, frotaVerdeFundo);
    case 'vence_hoje':
      return const Etiqueta('Vence hoje', frotaLaranja, frotaLaranjaFundo);
    case 'atrasada':
      final dias = (quinzenal?['dias_atraso'] as num?)?.toInt() ?? 0;
      return Etiqueta(dias == 1 ? '1 dia de atraso' : '$dias dias de atraso',
          frotaVermelho, frotaVermelhoFundo);
    default:
      return const Etiqueta(
          'Nunca enviadas', frotaVermelho, frotaVermelhoFundo);
  }
}

Etiqueta etiquetaCusto(String? faixa) {
  switch (faixa) {
    case 'mais_caro':
      return const Etiqueta('Mais caro', frotaVermelho, frotaVermelhoFundo);
    case 'acima':
      return const Etiqueta(
          'Acima da média', frotaLaranja, frotaLaranjaFundo);
    case 'economico':
      return const Etiqueta('Econômico', frotaVerde, frotaVerdeFundo);
    case 'na_media':
      return const Etiqueta('Na média', frotaCinza, frotaCinzaFundo);
    default:
      return const Etiqueta('Sem km no mês', frotaCinza, frotaCinzaFundo);
  }
}

Etiqueta etiquetaAgenda(Map<String, dynamic> item) {
  final nome = primeiroNome(item['motorista_nome']);
  switch (item['status']) {
    case 'confirmado':
      return Etiqueta(nome.isEmpty ? 'Agendado' : 'Confirmado pelo $nome',
          frotaVerde, frotaVerdeFundo);
    case 'nao_pode':
      return Etiqueta(
          nome.isEmpty ? 'Motorista não pode' : '$nome não consegue ir',
          frotaVermelho,
          frotaVermelhoFundo);
    case 'feito':
      return const Etiqueta('Feito', frotaVerde, frotaVerdeFundo);
    case 'cancelado':
      return const Etiqueta('Cancelado', frotaCinza, frotaCinzaFundo);
    default:
      return const Etiqueta(
          'Aguardando motorista', frotaLaranja, frotaLaranjaFundo);
  }
}

Etiqueta etiquetaMulta(Map<String, dynamic> multa) {
  switch (multa['status']) {
    case 'indicada':
      return const Etiqueta('Condutor indicado', frotaVerde, frotaVerdeFundo);
    case 'paga':
      return const Etiqueta('Paga', frotaVerde, frotaVerdeFundo);
    case 'recurso':
      return const Etiqueta('Em recurso', frotaLaranja, frotaLaranjaFundo);
    case 'cancelada':
      return const Etiqueta('Cancelada', frotaCinza, frotaCinzaFundo);
    default:
      final prazo = dataCurta(multa['prazo_indicacao']);
      return Etiqueta(prazo.isEmpty ? 'Indicar condutor' : 'Indicar até $prazo',
          frotaVermelho, frotaVermelhoFundo);
  }
}

String primeiroNome(dynamic nome) {
  final partes = (nome ?? '').toString().trim().split(RegExp(r'\s+'));
  return partes.isEmpty ? '' : partes.first;
}

/// 148230 -> "148.230".
String milhar(num? valor) {
  if (valor == null) return '';
  final texto = valor.abs().round().toString();
  final saida = StringBuffer(valor < 0 ? '-' : '');
  for (var i = 0; i < texto.length; i++) {
    if (i > 0 && (texto.length - i) % 3 == 0) saida.write('.');
    saida.write(texto[i]);
  }
  return saida.toString();
}

String kmTexto(dynamic km) =>
    km is num ? '${milhar(km)} km' : 'km não informado';

/// 393.62 -> "R$ 393,62".
String reais(num? valor) {
  final centavos = ((valor ?? 0) * 100).round();
  final resto = (centavos.abs() % 100).toString().padLeft(2, '0');
  return '${centavos < 0 ? '-' : ''}R\$ ${milhar(centavos.abs() ~/ 100)},$resto';
}

/// 1.04 -> "R$ 1,04/km".
String custoKm(num? valor) => valor == null ? 'sem km' : '${reais(valor)}/km';

/// "2026-12-16" ou "2026-12-16T08:00" -> "16/12".
String dataCurta(dynamic valor) {
  final texto = (valor ?? '').toString();
  if (texto.length < 10) return '';
  return '${texto.substring(8, 10)}/${texto.substring(5, 7)}';
}

/// "2026-12-16T08:00" -> "qua, 16/12 · 08:00".
String dataHoraAgenda(dynamic valor) {
  final texto = (valor ?? '').toString();
  final quando = DateTime.tryParse(texto);
  if (quando == null) return texto;
  const dias = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom'];
  final hora = texto.length >= 16 ? ' · ${texto.substring(11, 16)}' : '';
  return '${dias[quando.weekday - 1]}, ${dataCurta(texto)}$hora';
}

/// O que o motorista digitou no campo do km: "148.230", "148230 km".
/// Null quando nao e um km possivel.
int? lerKm(String texto) {
  final numeros = texto.replaceAll(RegExp(r'[^0-9]'), '');
  if (numeros.isEmpty || numeros.length > 7) return null;
  final km = int.parse(numeros);
  return km > 0 && km <= 2000000 ? km : null;
}

/// Aviso antes de enviar um km estranho. O servidor guarda do mesmo jeito
/// (a pessoa nao fica travada na rua), mas quase sempre e erro de digitacao.
String? avisoKm(int km, int? kmAtual) {
  if (kmAtual == null || kmAtual <= 0) return null;
  if (km < kmAtual) {
    return 'O km digitado (${milhar(km)}) é menor que o último registrado '
        '(${milhar(kmAtual)}). Confira o painel.';
  }
  if (km - kmAtual > 2000) {
    return 'O km digitado (${milhar(km)}) está ${milhar(km - kmAtual)} km '
        'acima do último registrado (${milhar(kmAtual)}). Confira o painel.';
  }
  return null;
}

/// Placa no padrao Mercosul para leitura: "PRE3B59".
String placaLimpa(dynamic placa) =>
    (placa ?? '').toString().replaceAll(RegExp(r'[^A-Za-z0-9]'), '').toUpperCase();

bool placaValida(String placa) =>
    RegExp(r'^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$').hasMatch(placaLimpa(placa));

/// O checklist da entrada pode ser enviado? Devolve o que falta, ou null.
String? faltaNoChecklist({
  required bool? pneusLuzesOk,
  required bool? semDanoBarulho,
  required String kmDigitado,
  required bool temFotoPainel,
  required String observacao,
  required bool temFotoProblema,
}) {
  if (pneusLuzesOk == null || semDanoBarulho == null) {
    return 'Responda as duas perguntas.';
  }
  if (!temFotoPainel) return 'Tire a foto do painel.';
  if (lerKm(kmDigitado) == null) return 'Digite o km que aparece no painel.';
  final problema = pneusLuzesOk == false || semDanoBarulho == false;
  if (problema && observacao.trim().isEmpty && !temFotoProblema) {
    return 'Conte o que está errado ou tire uma foto do problema.';
  }
  return null;
}

/// Quem nao usa veiculo da frota pela regra geral (nome sem acento: o nome
/// inteiro ou o comeco dele). Igual a NAO_MOTORISTAS_PADRAO do backend.
/// Pode haver outro Rodrigo: quem nao dirige e o Rodrigo Rodrigues.
const naoMotoristasPadrao = ['yan', 'caua', 'rodrigo rodrigues'];

String _semAcento(String texto) {
  const de = 'áàâãäéèêëíìîïóòôõöúùûüç';
  const para = 'aaaaaeeeeiiiiooooouuuuc';
  final saida = StringBuffer();
  for (final letra in texto.toLowerCase().trim().split('')) {
    final posicao = de.indexOf(letra);
    saida.write(posicao < 0 ? letra : para[posicao]);
  }
  return saida.toString();
}

/// Usa veiculo da frota? O cadastro manda (users.frota_motorista); sem marca,
/// todo colaborador ativo menos os da lista acima. O backend confere de novo.
bool usaVeiculoDaFrota(Map<String, dynamic>? user) {
  if (user == null || user['disabled'] == true) return false;
  final marca = user['frota_motorista'];
  if (marca is bool) return marca;
  final nome = _semAcento((user['name'] ?? '').toString());
  if (nome.isEmpty) return false;
  final limpo = nome.split(RegExp(r'\s+')).join(' ');
  return !naoMotoristasPadrao
      .any((item) => limpo == item || limpo.startsWith('$item '));
}
