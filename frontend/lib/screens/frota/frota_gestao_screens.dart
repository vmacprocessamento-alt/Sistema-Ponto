import 'package:flutter/material.dart';

import '../../services/frota_camera.dart';
import '../../services/frota_service.dart';
import '../../utils/frota.dart';
import '../../widgets/frota_widgets.dart';
import 'frota_base.dart';
import 'veiculo_detalhe_screen.dart';

/// "14:30", "14h30" ou "14" -> "14:30". Null se nao for hora.
String? horaDigitada(String texto) {
  final partes =
      RegExp(r'^(\d{1,2})(?:[:hH](\d{2})?)?$').firstMatch(texto.trim());
  if (partes == null) return null;
  final hora = int.parse(partes.group(1)!);
  final minuto = int.tryParse(partes.group(2) ?? '') ?? 0;
  if (hora > 23 || minuto > 59) return null;
  return '${hora.toString().padLeft(2, '0')}:${minuto.toString().padLeft(2, '0')}';
}

void _falhou(BuildContext context, Object falha) {
  if (!context.mounted) return;
  avisarNaTela(
      context,
      falha is FrotaRecusada
          ? falha.toString()
          : 'Não deu para salvar. Confira a internet e tente de novo.',
      erro: true);
}

/// Pessoas marcadas como motoristas (id -> nome), para os seletores.
Future<Map<String, String>> _motoristas(FrotaService service) async {
  final pessoas = listaDe((await service.motoristas())['pessoas']);
  return {
    for (final pessoa in pessoas.where((p) => p['motorista'] == true))
      pessoa['id'].toString(): pessoa['nome'].toString(),
  };
}

/// Dialogo "Agendar oficina". Devolve true se agendou.
Future<bool> agendarOficina(
  BuildContext context,
  FrotaService service, {
  required String placa,
  required String nome,
}) async {
  Map<String, String> pessoas = const {};
  try {
    pessoas = await _motoristas(service);
  } catch (_) {
    // Sem a lista, vale o motorista de hoje.
  }
  if (!context.mounted) return false;
  final valores = await formularioFrota(
    context,
    titulo: 'Agendar oficina · $nome $placa',
    botao: 'Agendar e avisar',
    campos: [
      const CampoFormulario('tipo', 'Serviço', opcoes: nomesManutencao),
      const CampoFormulario('servico', 'Detalhe (opcional)',
          dica: 'Troca de óleo e filtro'),
      const CampoFormulario('data', 'Dia', dica: 'dd/mm/aaaa'),
      const CampoFormulario('hora', 'Hora', dica: '14:30'),
      const CampoFormulario('oficina', 'Oficina'),
      const CampoFormulario('endereco', 'Endereço (opcional)'),
      CampoFormulario('motorista', 'Quem leva',
          opcoes: {'': 'Motorista de hoje (se houver)', ...pessoas}),
    ],
  );
  if (valores == null || !context.mounted) return false;
  final dia = dataDigitada(valores['data'] ?? '');
  final hora = horaDigitada(valores['hora'] ?? '');
  if (dia == null || hora == null) {
    avisarNaTela(context, 'Informe o dia (dd/mm/aaaa) e a hora (14:30).',
        erro: true);
    return false;
  }
  try {
    await service.agendar({
      'placa': placa,
      'quando': '${dia}T$hora',
      'tipo': valores['tipo'],
      'servico': valores['servico'],
      'oficina': valores['oficina'],
      'endereco': valores['endereco'],
      if ((valores['motorista'] ?? '').isNotEmpty)
        'motorista_user_id': valores['motorista'],
    });
    if (context.mounted) avisarNaTela(context, 'Oficina agendada.');
    return true;
  } catch (falha) {
    if (context.mounted) _falhou(context, falha);
    return false;
  }
}

/// Dialogo "Lancar multa" (enquanto o robo do SNE nao esta ligado).
Future<bool> lancarMulta(
  BuildContext context,
  FrotaService service, {
  String? placa,
  Map<String, String>? veiculos,
}) async {
  final valores = await formularioFrota(
    context,
    titulo: 'Lançar multa',
    campos: [
      if (placa == null)
        CampoFormulario('placa', 'Veículo', opcoes: veiculos ?? const {}),
      const CampoFormulario('descricao', 'Infração',
          dica: 'Excesso de velocidade'),
      const CampoFormulario('data', 'Dia da infração', dica: 'dd/mm/aaaa'),
      const CampoFormulario('hora', 'Hora', dica: '15:42'),
      const CampoFormulario('local', 'Local (opcional)'),
      const CampoFormulario('valor', 'Valor (R\$)',
          teclado: TextInputType.numberWithOptions(decimal: true)),
      const CampoFormulario('prazo', 'Prazo para indicar condutor (opcional)',
          dica: 'dd/mm/aaaa'),
      const CampoFormulario('auto', 'Número do auto (opcional)'),
    ],
  );
  if (valores == null || !context.mounted) return false;
  final dia = dataDigitada(valores['data'] ?? '');
  final hora = horaDigitada(valores['hora'] ?? '') ?? '00:00';
  final prazoTexto = valores['prazo'] ?? '';
  final prazo = prazoTexto.isEmpty ? null : dataDigitada(prazoTexto);
  if (dia == null ||
      (valores['descricao'] ?? '').isEmpty ||
      (prazoTexto.isNotEmpty && prazo == null)) {
    avisarNaTela(context, 'Informe a infração e as datas como dd/mm/aaaa.',
        erro: true);
    return false;
  }
  try {
    await service.lancarMulta({
      'placa': placa ?? valores['placa'],
      'data_hora': '${dia}T$hora',
      'descricao': valores['descricao'],
      'local': valores['local'],
      'valor': numeroDigitado(valores['valor'] ?? ''),
      'prazo_indicacao': prazo,
      'auto': valores['auto'],
    });
    if (context.mounted) avisarNaTela(context, 'Multa lançada.');
    return true;
  } catch (falha) {
    if (context.mounted) _falhou(context, falha);
    return false;
  }
}

/// Multa com o condutor apontado pelo ponto e o botao de indicar.
class CartaoMulta extends StatelessWidget {
  const CartaoMulta({
    super.key,
    required this.multa,
    required this.service,
    required this.aoMudar,
    this.comVeiculo = true,
  });

  final Map<String, dynamic> multa;
  final FrotaService service;
  final Future<void> Function() aoMudar;
  final bool comVeiculo;

  Future<void> _atualizar(
      BuildContext context, Map<String, dynamic> dados, String sucesso) async {
    try {
      await service.atualizarMulta(multa['id'].toString(), dados);
      if (context.mounted) avisarNaTela(context, sucesso);
      await aoMudar();
    } catch (falha) {
      if (context.mounted) _falhou(context, falha);
    }
  }

  Future<void> _indicar(BuildContext context) async {
    final doPonto = {
      for (final condutor in listaDe(multa['condutores_ponto']))
        if (condutor['user_id'] != null)
          condutor['user_id'].toString():
              '${condutor['nome']} (estava com o veículo)',
    };
    Map<String, String> todos = const {};
    try {
      todos = await _motoristas(service);
    } catch (_) {
      // Sem a lista, ficam os nomes do ponto.
    }
    final opcoes = {...doPonto, for (final e in todos.entries) e.key: doPonto[e.key] ?? e.value};
    if (!context.mounted) return;
    if (opcoes.isEmpty) {
      avisarNaTela(context, 'Não achei motoristas para indicar.', erro: true);
      return;
    }
    final valores = await formularioFrota(
      context,
      titulo: 'Indicar condutor',
      botao: 'Indicar e avisar',
      campos: [CampoFormulario('condutor', 'Quem dirigia', opcoes: opcoes)],
    );
    if (valores == null || !context.mounted) return;
    await _atualizar(context, {'condutor_user_id': valores['condutor']},
        'Condutor indicado. A pessoa foi avisada.');
  }

  @override
  Widget build(BuildContext context) {
    final quando = (multa['data_hora'] ?? '').toString();
    final condutores = listaDe(multa['condutores_ponto']);
    final status = (multa['status'] ?? 'nova').toString();
    final indicado = (multa['condutor_nome'] ?? '').toString();
    final pelosPonto = condutores.isEmpty
        ? 'Ninguém registrou este veículo no ponto nesse dia.'
        : 'Pelo ponto, estava com: ${condutores.map((c) => '${primeiroNome(c['nome'])}'
            '${c['inicio'] != null ? ' (${c['inicio']}${c['fim'] != null ? ' às ${c['fim']}' : ''})' : ''}').join(', ')}.';
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: Text(multa['descricao']?.toString() ?? '',
                      style: const TextStyle(
                          fontSize: 17, fontWeight: FontWeight.w700)),
                ),
                const SizedBox(width: 8),
                EtiquetaFrota(etiquetaMulta(multa)),
              ],
            ),
            const SizedBox(height: 4),
            Text([
              if (comVeiculo) '${multa['veiculo_nome'] ?? ''} ${multa['placa']}',
              '${dataCurta(quando)}${quando.length >= 16 ? ' às ${quando.substring(11, 16)}' : ''}',
              if ((multa['local'] ?? '').toString().isNotEmpty) multa['local'],
              if ((multa['valor'] as num? ?? 0) > 0) reais(multa['valor'] as num),
            ].join(' · ')),
            const SizedBox(height: 6),
            Text(indicado.isNotEmpty ? 'Condutor indicado: $indicado.' : pelosPonto,
                style: const TextStyle(fontWeight: FontWeight.w600)),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 4,
              children: [
                if (status == 'nova' || status == 'indicada')
                  ElevatedButton(
                    onPressed: () => _indicar(context),
                    child: Text(indicado.isEmpty
                        ? 'Indicar condutor'
                        : 'Trocar condutor'),
                  ),
                PopupMenuButton<String>(
                  onSelected: (novo) => _atualizar(
                      context, {'status': novo}, 'Situação atualizada.'),
                  itemBuilder: (_) => const [
                    PopupMenuItem(value: 'paga', child: Text('Marcar como paga')),
                    PopupMenuItem(value: 'recurso', child: Text('Em recurso')),
                    PopupMenuItem(value: 'cancelada', child: Text('Cancelada')),
                    PopupMenuItem(value: 'nova', child: Text('Reabrir')),
                  ],
                  child: const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                    child: Text('Mudar situação',
                        style: TextStyle(
                            color: frotaVinho, fontWeight: FontWeight.w600)),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

// --- MANUTENCAO DA FROTA ---

class ManutencaoFrotaScreen extends StatefulWidget {
  const ManutencaoFrotaScreen({super.key});

  @override
  State<ManutencaoFrotaScreen> createState() => _ManutencaoFrotaState();
}

class _ManutencaoFrotaState extends TelaFrotaState<ManutencaoFrotaScreen> {
  @override
  Future<Map<String, dynamic>> buscar() => service.manutencaoDaFrota();

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Manutenção')),
        body: SafeArea(
          child: corpo((dados) {
            final itens = listaDe(dados['itens']);
            return [
              const Explicacao('O que vence nos próximos 30 dias ou 2.500 km. '
                  'A previsão usa o ritmo de km das últimas semanas.'),
              if (itens.isEmpty)
                const AvisoFrota(
                  titulo: 'Nada vencendo',
                  texto: 'Nenhum veículo perto da troca de óleo.',
                  icone: Icons.check_circle_outline,
                  cor: frotaVerde,
                  fundo: frotaVerdeFundo,
                ),
              for (final item in itens)
                LinhaVeiculo(
                  veiculo: item,
                  etiqueta: etiquetaOleo(mapaDe(item['oleo'])['status']?.toString()),
                  linhas: [
                    item['servico']?.toString() ?? '',
                    item['texto']?.toString() ?? '',
                  ],
                  onTap: () => abrir(
                      VeiculoDetalheScreen(placa: item['placa'].toString()),
                      larga: true),
                ),
            ];
          }),
        ),
      );
}

// --- MULTAS ---

class MultasFrotaScreen extends StatefulWidget {
  const MultasFrotaScreen({super.key});

  @override
  State<MultasFrotaScreen> createState() => _MultasFrotaState();
}

class _MultasFrotaState extends TelaFrotaState<MultasFrotaScreen> {
  bool _todas = false;

  @override
  Future<Map<String, dynamic>> buscar() => service.multas(todas: _todas);

  Future<void> _nova() async {
    Map<String, String> veiculos = const {};
    try {
      veiculos = {
        for (final v in listaDe((await service.visaoGeral())['veiculos']))
          v['placa'].toString(): '${v['nome']} ${v['placa']}',
      };
    } catch (falha) {
      if (mounted) _falhou(context, falha);
      return;
    }
    if (!mounted) return;
    if (await lancarMulta(context, service, veiculos: veiculos)) {
      await carregar();
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Multas')),
        floatingActionButton: FloatingActionButton.extended(
          onPressed: _nova,
          icon: const Icon(Icons.add),
          label: const Text('Lançar multa'),
        ),
        body: SafeArea(
          child: corpo((dados) {
            final itens = listaDe(dados['multas']);
            final sne = dados['sne'] == null ? null : mapaDe(dados['sne']);
            return [
              AvisoFrota(
                icone: Icons.smart_toy_outlined,
                cor: sne?['sessao_ok'] == true ? frotaVerde : frotaCinza,
                fundo: sne?['sessao_ok'] == true ? frotaVerdeFundo : frotaCinzaFundo,
                titulo: sne == null
                    ? 'Consulta automática ainda desligada'
                    : sne['sessao_ok'] == true
                        ? 'Consulta automática funcionando'
                        : 'Consulta automática com problema',
                texto: sne == null
                    ? 'O robô que consulta o SNE todo dia entra quando o '
                        'certificado e-CNPJ for configurado. Até lá, lance as '
                        'multas pelo botão abaixo.'
                    : 'Última consulta: '
                        '${dataCurta(sne['ultima_sincronizacao'] ?? sne['verificado_em'])}. '
                        '${sne['detalhe'] ?? ''}',
              ),
              const SizedBox(height: 10),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Mostrar também as encerradas'),
                value: _todas,
                onChanged: (valor) {
                  setState(() => _todas = valor);
                  carregar();
                },
              ),
              if (itens.isEmpty)
                Text(_todas
                    ? 'Nenhuma multa registrada.'
                    : 'Nenhuma multa em aberto.'),
              for (final multa in itens)
                CartaoMulta(multa: multa, service: service, aoMudar: carregar),
              const SizedBox(height: 72),
            ];
          }),
        ),
      );
}

// --- FOTOS PERIODICAS ---

class FotosPeriodicasScreen extends StatefulWidget {
  const FotosPeriodicasScreen({super.key});

  @override
  State<FotosPeriodicasScreen> createState() => _FotosPeriodicasState();
}

class _FotosPeriodicasState extends TelaFrotaState<FotosPeriodicasScreen> {
  @override
  Future<Map<String, dynamic>> buscar() => service.fotosPeriodicas();

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Fotos periódicas')),
        body: SafeArea(
          child: corpo((dados) => [
                const Explicacao('A cada 15 dias o motorista fotografa o '
                    'painel e os 4 pneus. Quem atrasa recebe lembrete no app.'),
                for (final item in listaDe(dados['veiculos']))
                  LinhaVeiculo(
                    veiculo: item,
                    etiqueta: etiquetaQuinzenal(mapaDe(item['quinzenal'])),
                    linhas: [
                      mapaDe(item['quinzenal'])['ultimo'] == null
                          ? 'Ainda não enviou nenhuma vez.'
                          : 'Último envio em ${dataCurta(mapaDe(item['quinzenal'])['ultimo'])}'
                              '${(item['por'] ?? '').toString().isNotEmpty ? ', por ${primeiroNome(item['por'])}' : ''}.',
                      item['com'] == null
                          ? 'Sem motorista hoje.'
                          : 'Hoje com ${primeiroNome(mapaDe(item['com'])['nome'])}.',
                    ],
                    onTap: () => abrir(
                        VeiculoDetalheScreen(placa: item['placa'].toString()),
                        larga: true),
                  ),
              ]),
        ),
      );
}

// --- CUSTO POR KM ---

class CustosScreen extends StatefulWidget {
  const CustosScreen({super.key});

  @override
  State<CustosScreen> createState() => _CustosState();
}

class _CustosState extends TelaFrotaState<CustosScreen> {
  String? _mes;

  @override
  Future<Map<String, dynamic>> buscar() => service.custos(mes: _mes);

  void _mudar(int passo) {
    final atual = (dados?['mes'] ?? FrotaService.diaDe(DateTime.now())).toString();
    final data = DateTime(int.parse(atual.substring(0, 4)),
        int.parse(atual.substring(5, 7)) + passo);
    final agora = DateTime.now();
    if (data.isAfter(DateTime(agora.year, agora.month))) return;
    setState(() =>
        _mes = '${data.year}-${data.month.toString().padLeft(2, '0')}');
    carregar();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Custo por km')),
        body: SafeArea(
          child: corpo((dados) {
            final veiculos = listaDe(dados['veiculos']);
            final pct = mapaDe(dados['percentuais']);
            final partes = mapaDe(dados['partes']);
            final maior = veiculos.fold<double>(
                0,
                (m, v) => ((v['custo_km'] as num?)?.toDouble() ?? 0) > m
                    ? (v['custo_km'] as num).toDouble()
                    : m);
            return [
              const Explicacao('Quanto custa rodar cada veículo: combustível '
                  '(das notas), manutenção e multas, dividido pelos km do mês.'),
              Row(
                children: [
                  IconButton(
                      tooltip: 'Mês anterior',
                      onPressed: () => _mudar(-1),
                      icon: const Icon(Icons.chevron_left)),
                  Expanded(
                    child: Text(dados['nome_mes']?.toString() ?? '',
                        textAlign: TextAlign.center,
                        style: const TextStyle(
                            fontSize: 18, fontWeight: FontWeight.w700)),
                  ),
                  IconButton(
                      tooltip: 'Próximo mês',
                      onPressed: () => _mudar(1),
                      icon: const Icon(Icons.chevron_right)),
                ],
              ),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('CUSTO MÉDIO DA FROTA',
                          style: TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w700,
                              color: frotaCinza)),
                      Text(
                          dados['custo_medio_km'] == null
                              ? 'sem km no mês'
                              : custoKm(dados['custo_medio_km'] as num),
                          style: const TextStyle(
                              fontSize: 30, fontWeight: FontWeight.w800)),
                      Text('${reais(dados['gasto_total'] as num?)} no mês · '
                          '${milhar(dados['km_total'] as num?)} km rodados'),
                      const SizedBox(height: 8),
                      Text(
                          'Combustível ${reais(partes['combustivel'] as num?)} (${pct['combustivel'] ?? 0}%) · '
                          'Manutenção ${reais(partes['manutencao'] as num?)} (${pct['manutencao'] ?? 0}%) · '
                          'Multas ${reais(partes['multas'] as num?)} (${pct['multas'] ?? 0}%)',
                          style: const TextStyle(color: frotaCinza)),
                    ],
                  ),
                ),
              ),
              const TituloSecao('Por veículo, do mais caro ao mais barato'),
              for (final v in veiculos)
                Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: InkWell(
                    onTap: () => abrir(
                        VeiculoDetalheScreen(placa: v['placa'].toString()),
                        larga: true),
                    child: Padding(
                      padding: const EdgeInsets.all(12),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Text('${v['nome']} · ${v['placa']}',
                                    style: const TextStyle(
                                        fontWeight: FontWeight.w700)),
                              ),
                              Text(custoKm(v['custo_km'] as num?),
                                  style: const TextStyle(
                                      fontSize: 17,
                                      fontWeight: FontWeight.w800)),
                            ],
                          ),
                          const SizedBox(height: 6),
                          ClipRRect(
                            borderRadius: BorderRadius.circular(4),
                            child: LinearProgressIndicator(
                              minHeight: 8,
                              value: maior > 0
                                  ? ((v['custo_km'] as num?)?.toDouble() ?? 0) /
                                      maior
                                  : 0,
                              color: frotaVinho,
                              backgroundColor: frotaCinzaFundo,
                            ),
                          ),
                          const SizedBox(height: 6),
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                    '${milhar(v['km'] as num?)} km · ${reais(v['total'] as num?)}',
                                    style: const TextStyle(color: frotaCinza)),
                              ),
                              EtiquetaFrota(
                                  etiquetaCusto(v['faixa']?.toString())),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
            ];
          }),
        ),
      );
}

// --- AGENDA DE OFICINA ---

class AgendaOficinaScreen extends StatefulWidget {
  const AgendaOficinaScreen({super.key});

  @override
  State<AgendaOficinaScreen> createState() => _AgendaOficinaState();
}

class _AgendaOficinaState extends TelaFrotaState<AgendaOficinaScreen> {
  @override
  Future<Map<String, dynamic>> buscar() => service.agenda();

  Future<void> _novo() async {
    Map<String, String> veiculos;
    try {
      veiculos = {
        for (final v in listaDe((await service.visaoGeral())['veiculos']))
          v['placa'].toString(): '${v['nome']} ${v['placa']}',
      };
    } catch (falha) {
      if (mounted) _falhou(context, falha);
      return;
    }
    if (!mounted) return;
    final escolha = await formularioFrota(context,
        titulo: 'Qual veículo?',
        botao: 'Continuar',
        campos: [CampoFormulario('placa', 'Veículo', opcoes: veiculos)]);
    if (escolha == null || !mounted) return;
    final placa = escolha['placa']!;
    final nome = (veiculos[placa] ?? '').replaceAll(placa, '').trim();
    if (await agendarOficina(context, service, placa: placa, nome: nome)) {
      await carregar();
    }
  }

  Future<void> _remarcar(Map<String, dynamic> item) async {
    final valores = await formularioFrota(context,
        titulo: 'Remarcar',
        campos: const [
          CampoFormulario('data', 'Novo dia', dica: 'dd/mm/aaaa'),
          CampoFormulario('hora', 'Nova hora', dica: '14:30'),
        ]);
    if (valores == null || !mounted) return;
    final dia = dataDigitada(valores['data'] ?? '');
    final hora = horaDigitada(valores['hora'] ?? '');
    if (dia == null || hora == null) {
      avisarNaTela(context, 'Informe o dia e a hora.', erro: true);
      return;
    }
    await gravar(
        () => service
            .atualizarAgenda(item['id'].toString(), {'quando': '${dia}T$hora'}),
        sucesso: 'Remarcado. O motorista foi avisado.');
  }

  Future<void> _feito(Map<String, dynamic> item) async {
    final valores = await formularioFrota(context,
        titulo: 'Serviço feito',
        botao: 'Marcar como feito',
        campos: const [
          CampoFormulario('km', 'Km na hora do serviço',
              teclado: TextInputType.number,
              ajuda: 'Na troca de óleo, é daqui que conta a próxima.'),
          CampoFormulario('valor', 'Valor pago (R\$)',
              teclado: TextInputType.numberWithOptions(decimal: true)),
        ]);
    if (valores == null) return;
    await gravar(
        () => service.atualizarAgenda(item['id'].toString(), {
              'status': 'feito',
              'km': lerKm(valores['km'] ?? ''),
              'valor': numeroDigitado(valores['valor'] ?? ''),
            }),
        sucesso: 'Feito. A manutenção entrou no histórico.');
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Agenda de oficina')),
        floatingActionButton: FloatingActionButton.extended(
          onPressed: _novo,
          icon: const Icon(Icons.add),
          label: const Text('Agendar'),
        ),
        body: SafeArea(
          child: corpo((dados) {
            final itens = listaDe(dados['agenda']);
            return [
              const Explicacao('A gestão marca a manutenção e o motorista '
                  'recebe o aviso com dia, hora e oficina para confirmar.'),
              if (itens.isEmpty) const Text('Nenhuma ida à oficina marcada.'),
              for (final item in itens)
                Card(
                  margin: const EdgeInsets.only(bottom: 10),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text(dataHoraAgenda(item['quando']),
                                  style: const TextStyle(
                                      fontSize: 17,
                                      fontWeight: FontWeight.w700)),
                            ),
                            EtiquetaFrota(etiquetaAgenda(item)),
                          ],
                        ),
                        const SizedBox(height: 4),
                        Text('${item['veiculo_nome'] ?? ''} ${item['placa']} · '
                            '${item['servico'] ?? ''}'),
                        Text([
                          (item['oficina'] ?? '').toString().isEmpty
                              ? 'Oficina a definir'
                              : item['oficina'],
                          if ((item['endereco'] ?? '').toString().isNotEmpty)
                            item['endereco'],
                          (item['motorista_nome'] ?? '').toString().isEmpty
                              ? 'Sem motorista definido'
                              : 'Leva: ${primeiroNome(item['motorista_nome'])}',
                        ].join(' · ')),
                        Wrap(
                          spacing: 4,
                          children: [
                            TextButton(
                                onPressed: () => _feito(item),
                                child: const Text('Feito')),
                            TextButton(
                                onPressed: () => _remarcar(item),
                                child: const Text('Remarcar')),
                            TextButton(
                                onPressed: () => gravar(
                                    () => service.atualizarAgenda(
                                        item['id'].toString(),
                                        {'status': 'cancelado'}),
                                    sucesso: 'Cancelado.'),
                                child: const Text('Cancelar')),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
              const SizedBox(height: 72),
            ];
          }),
        ),
      );
}

// --- RELATORIO MENSAL ---

class RelatorioMensalScreen extends StatefulWidget {
  const RelatorioMensalScreen({super.key});

  @override
  State<RelatorioMensalScreen> createState() => _RelatorioMensalState();
}

class _RelatorioMensalState extends TelaFrotaState<RelatorioMensalScreen> {
  bool _gerando = false;

  @override
  Future<Map<String, dynamic>> buscar() => service.relatorios();

  Future<void> _gerar(String mes, {required bool enviar}) async {
    setState(() => _gerando = true);
    try {
      final resposta = await service.gerarRelatorio(mes, enviar: enviar);
      final envio = mapaDe(resposta['relatorio'])['envio']?.toString() ?? '';
      if (mounted) {
        avisarNaTela(
            context,
            !enviar
                ? 'Relatório gerado.'
                : envio == 'ok'
                    ? 'Relatório gerado e enviado.'
                    : 'Relatório gerado, mas não enviado: $envio.',
            erro: enviar && envio != 'ok');
      }
      await carregar();
    } catch (falha) {
      if (mounted) _falhou(context, falha);
    } finally {
      if (mounted) setState(() => _gerando = false);
    }
  }

  Future<void> _abrirPdf(String mes) async {
    try {
      final bytes = await service.baixar('/frota/relatorios/$mes/pdf');
      abrirArquivoNoNavegador(bytes, 'application/pdf');
    } catch (falha) {
      if (mounted) _falhou(context, falha);
    }
  }

  Future<void> _emails(List<String> atuais) async {
    final valores = await formularioFrota(context,
        titulo: 'Quem recebe o relatório',
        campos: [
          CampoFormulario('emails', 'E-mails',
              inicial: atuais.join('\n'),
              linhas: 4,
              teclado: TextInputType.multiline,
              ajuda: 'Um por linha (ou separados por vírgula).'),
        ]);
    if (valores == null) return;
    await gravar(
        () => service.salvarConfig({
              'relatorio_emails': (valores['emails'] ?? '')
                  .split(RegExp(r'[\s,;]+'))
                  .where((e) => e.isNotEmpty)
                  .toList(),
            }),
        sucesso: 'Salvo.');
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Relatório mensal')),
        body: SafeArea(
          child: corpo((dados) {
            final emails = [
              for (final e in (dados['emails'] as List? ?? const [])) '$e'
            ];
            final anterior = dados['mes_anterior'].toString();
            final relatorios = listaDe(dados['relatorios']);
            final temAnterior = relatorios.any((r) => r['id'] == anterior);
            return [
              const Explicacao('No dia 1º o app monta o PDF do mês anterior e '
                  'envia por e-mail para a diretoria, sem ninguém pedir.'),
              Card(
                child: ListTile(
                  leading: const Icon(Icons.mail_outline, color: frotaVinho),
                  title: Text(emails.isEmpty
                      ? 'Ninguém cadastrado para receber'
                      : 'Vai para: ${emails.join(', ')}'),
                  subtitle: emails.isEmpty
                      ? const Text(
                          'Sem e-mail, o PDF é gerado e fica só aqui no app.')
                      : null,
                  trailing: const Icon(Icons.edit_outlined),
                  onTap: () => _emails(emails),
                ),
              ),
              const SizedBox(height: 8),
              if (_gerando)
                const Padding(
                  padding: EdgeInsets.all(12),
                  child: Center(child: CircularProgressIndicator()),
                )
              else
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    if (!temAnterior)
                      ElevatedButton.icon(
                        onPressed: () => _gerar(anterior, enviar: false),
                        icon: const Icon(Icons.picture_as_pdf_outlined),
                        label: const Text('Gerar o do mês passado'),
                      ),
                    OutlinedButton.icon(
                      onPressed: () => _gerar(
                          FrotaService.diaDe(DateTime.now()).substring(0, 7),
                          enviar: false),
                      icon: const Icon(Icons.preview_outlined),
                      label: const Text('Prévia deste mês'),
                    ),
                  ],
                ),
              const TituloSecao('Relatórios'),
              if (relatorios.isEmpty)
                const Text('Nenhum relatório gerado ainda.'),
              for (final r in relatorios) _cartao(r),
            ];
          }),
        ),
      );

  Widget _cartao(Map<String, dynamic> r) {
    final resumo = mapaDe(r['resumo']);
    final mes = r['id'].toString();
    final enviado = r['envio'] == 'ok';
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(r['nome_mes']?.toString() ?? mes,
                      style: const TextStyle(
                          fontSize: 17, fontWeight: FontWeight.w700)),
                ),
                EtiquetaFrota(enviado
                    ? Etiqueta('Enviado em ${dataCurta(r['enviado_em'])}',
                        frotaVerde, frotaVerdeFundo)
                    : const Etiqueta('Não enviado', frotaCinza, frotaCinzaFundo)),
              ],
            ),
            const SizedBox(height: 6),
            Text('Gasto total ${reais(resumo['gasto_total'] as num?)} · '
                '${milhar(resumo['km_total'] as num?)} km · '
                '${resumo['custo_medio_km'] == null ? 'sem custo por km' : custoKm(resumo['custo_medio_km'] as num)}'),
            Text('${resumo['manutencoes'] ?? 0} manutenções · '
                '${resumo['multas'] ?? 0} multas (${resumo['multas_indicadas'] ?? 0} indicadas) · '
                'fotos em dia ${resumo['fotos_em_dia_pct'] ?? 0}%'),
            if (!enviado && (r['envio'] ?? '').toString().isNotEmpty)
              Text('Envio: ${r['envio']}.',
                  style: const TextStyle(color: frotaCinza)),
            Wrap(
              spacing: 4,
              children: [
                TextButton.icon(
                    onPressed: () => _abrirPdf(mes),
                    icon: const Icon(Icons.picture_as_pdf_outlined),
                    label: const Text('Abrir PDF')),
                TextButton.icon(
                    onPressed: _gerando ? null : () => _gerar(mes, enviar: true),
                    icon: const Icon(Icons.send_outlined),
                    label: Text(enviado ? 'Reenviar' : 'Enviar por e-mail')),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

// --- SEGURO E OFICINAS ---

class SeguroScreen extends StatefulWidget {
  const SeguroScreen({super.key});

  @override
  State<SeguroScreen> createState() => _SeguroState();
}

class _SeguroState extends TelaFrotaState<SeguroScreen> {
  static const _campos = [
    ('seguradora', 'Seguradora'),
    ('apolice', 'Apólice'),
    ('vigencia', 'Vigência'),
    ('assistencia_24h', 'Assistência 24h (guincho)'),
    ('sinistro', 'Sinistro'),
    ('corretor_nome', 'Corretor'),
    ('corretor_telefone', 'Telefone do corretor'),
  ];

  @override
  Future<Map<String, dynamic>> buscar() => service.config();

  Future<void> _editarSeguro(Map<String, dynamic> seguro) async {
    final valores = await formularioFrota(context,
        titulo: 'Seguro e assistência',
        campos: [
          for (final (chave, rotulo) in _campos)
            CampoFormulario(chave, rotulo,
                inicial: (seguro[chave] ?? '').toString(),
                teclado: chave.contains('telefone') ||
                        chave == 'assistencia_24h' ||
                        chave == 'sinistro'
                    ? TextInputType.phone
                    : null),
        ]);
    if (valores == null) return;
    await gravar(() => service.salvarConfig({'seguro': valores}),
        sucesso: 'Salvo. Os motoristas já veem os telefones.');
  }

  Future<void> _oficina(List<Map<String, dynamic>> oficinas, [int? indice]) async {
    final atual = indice == null ? const <String, dynamic>{} : oficinas[indice];
    final valores = await formularioFrota(context,
        titulo: indice == null ? 'Nova oficina' : 'Oficina',
        campos: [
          CampoFormulario('nome', 'Nome', inicial: '${atual['nome'] ?? ''}'),
          CampoFormulario('endereco', 'Endereço',
              inicial: '${atual['endereco'] ?? ''}'),
          CampoFormulario('telefone', 'Telefone',
              inicial: '${atual['telefone'] ?? ''}',
              teclado: TextInputType.phone,
              ajuda: indice == null ? null : 'Apague o nome para remover.'),
        ]);
    if (valores == null) return;
    final novas = [
      for (final o in oficinas)
        {for (final e in o.entries) e.key: '${e.value ?? ''}'}
    ];
    if (indice == null) {
      novas.add(valores);
    } else {
      novas[indice] = valores;
    }
    await gravar(() => service.salvarConfig({'oficinas': novas}),
        sucesso: 'Salvo.');
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Seguro e oficinas')),
        body: SafeArea(
          child: corpo((dados) {
            final seguro = mapaDe(dados['seguro']);
            final oficinas = listaDe(dados['oficinas']);
            final vazio =
                seguro.values.every((v) => (v ?? '').toString().isEmpty);
            return [
              const Explicacao('A apólice vale para todos os veículos. Os '
                  'telefones aparecem para o motorista no botão "Assistência".'),
              if (vazio)
                const Padding(
                  padding: EdgeInsets.only(bottom: 10),
                  child: AvisoFrota(
                    titulo: 'Seguro ainda não cadastrado',
                    texto: 'Preencha a seguradora e os telefones para o '
                        'motorista conseguir chamar o guincho pelo app.',
                  ),
                ),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      for (final (chave, rotulo) in _campos)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: Text.rich(TextSpan(children: [
                            TextSpan(
                                text: '$rotulo: ',
                                style:
                                    const TextStyle(fontWeight: FontWeight.w700)),
                            TextSpan(
                                text: (seguro[chave] ?? '').toString().isEmpty
                                    ? 'a informar'
                                    : seguro[chave].toString()),
                          ])),
                        ),
                      ElevatedButton.icon(
                        onPressed: () => _editarSeguro(seguro),
                        icon: const Icon(Icons.edit_outlined),
                        label: const Text('Editar'),
                      ),
                    ],
                  ),
                ),
              ),
              const TituloSecao('Oficinas'),
              if (oficinas.isEmpty)
                const Text('Nenhuma oficina cadastrada. Ao agendar, dá para '
                    'digitar o nome na hora.'),
              for (final (indice, oficina) in oficinas.indexed)
                Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: ListTile(
                    title: Text('${oficina['nome']}'),
                    subtitle: Text([
                      oficina['endereco'],
                      oficina['telefone']
                    ].where((t) => (t ?? '').toString().isNotEmpty).join(' · ')),
                    trailing: const Icon(Icons.edit_outlined),
                    onTap: () => _oficina(oficinas, indice),
                  ),
                ),
              Align(
                alignment: Alignment.centerLeft,
                child: OutlinedButton.icon(
                  onPressed: () => _oficina(oficinas),
                  icon: const Icon(Icons.add),
                  label: const Text('Nova oficina'),
                ),
              ),
            ];
          }),
        ),
      );
}

// --- MOTORISTAS ---

class MotoristasScreen extends StatefulWidget {
  const MotoristasScreen({super.key});

  @override
  State<MotoristasScreen> createState() => _MotoristasState();
}

class _MotoristasState extends TelaFrotaState<MotoristasScreen> {
  @override
  Future<Map<String, dynamic>> buscar() => service.motoristas();

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Motoristas')),
        body: SafeArea(
          child: corpo((dados) => [
                const Explicacao('Quem está marcado responde ao checklist do '
                    'veículo depois de bater o ponto de entrada e vê a aba '
                    '"Veículo". A mudança vale no próximo acesso da pessoa.'),
                for (final pessoa in listaDe(dados['pessoas']))
                  Card(
                    margin: const EdgeInsets.only(bottom: 6),
                    child: SwitchListTile(
                      title: Text('${pessoa['nome']}'),
                      subtitle: Text(pessoa['motorista'] == true
                          ? 'Usa veículo da frota'
                          : 'Não usa veículo'),
                      value: pessoa['motorista'] == true,
                      onChanged: (valor) => gravar(() => service
                          .marcarMotorista(pessoa['id'].toString(), valor)),
                    ),
                  ),
              ]),
        ),
      );
}
