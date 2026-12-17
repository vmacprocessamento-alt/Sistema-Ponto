import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../services/frota_camera.dart';
import '../../services/frota_service.dart';
import '../../utils/frota.dart';
import '../../widgets/content_width.dart';
import '../../widgets/frota_widgets.dart';
import '../../widgets/user_notification_bell.dart';
import 'entrada_veiculo_screen.dart';
import 'fotos_quinzenais_screen.dart';

/// Depois da batida de ponto (15/12/2026): na ENTRADA, o motorista escolhe o
/// veiculo e faz o checklist; na SAIDA do fim do dia, so a foto do km. Nada
/// no intervalo. Nunca atrapalha a batida: ela ja foi gravada antes, e
/// qualquer falha aqui (sem internet, servidor fora) so adia o pedido para a
/// aba Veiculo.
Future<void> frotaDepoisDaBatida(BuildContext context, String tipo,
    {FrotaService? service}) async {
  if (tipo != 'check_in' && tipo != 'check_out') return;
  final frota = service ?? FrotaService.instance;
  try {
    final hoje = FrotaService.diaDe(DateTime.now());
    final minha = aplicarFilaDaFrota(
        await frota.minha().timeout(const Duration(seconds: 10)),
        await frota.naFila(),
        hoje);
    if (minha['motorista'] != true || !context.mounted) return;
    final pendencias = Map<String, dynamic>.from(minha['pendencias'] as Map);
    if (tipo == 'check_in' && pendencias['entrada'] == true) {
      await Navigator.of(context).push(MaterialPageRoute(
        builder: (_) => ContentWidth(
          child: EntradaVeiculoScreen(
              veiculos: _lista(minha['veiculos']), service: service),
        ),
      ));
    } else if (tipo == 'check_out' &&
        pendencias['saida'] == true &&
        minha['veiculo'] != null) {
      await Navigator.of(context).push(MaterialPageRoute(
        builder: (_) => ContentWidth(
          child: KmSaidaScreen(
            veiculo: Map<String, dynamic>.from(minha['veiculo'] as Map),
            kmEntrada: ((minha['uso'] as Map?)?['km_inicio'] as num?)?.toInt(),
            service: service,
          ),
        ),
      ));
    }
    frota.sincronizou.value++;
  } catch (erro) {
    debugPrint('Frota depois da batida: $erro');
  }
}

List<Map<String, dynamic>> _lista(dynamic itens) => [
      for (final item in (itens as List? ?? const []))
        Map<String, dynamic>.from(item as Map),
    ];

/// Aba "Veiculo" do motorista: so o necessario, com letra e botoes grandes.
class VeiculoScreen extends StatefulWidget {
  const VeiculoScreen({super.key, this.service, this.comBarra = false});

  final FrotaService? service;

  /// Aberta por cima de outra tela (gestor que tambem dirige): mostra a
  /// barra com o voltar.
  final bool comBarra;

  @override
  State<VeiculoScreen> createState() => _VeiculoScreenState();
}

class _VeiculoScreenState extends State<VeiculoScreen> {
  FrotaService get _service => widget.service ?? FrotaService.instance;
  Map<String, dynamic>? _dados;
  Object? _erro;
  bool _carregando = true;

  @override
  void initState() {
    super.initState();
    _service.sincronizou.addListener(_carregar);
    _service.recusado.addListener(_avisarRecusa);
    _carregar();
  }

  @override
  void dispose() {
    _service.sincronizou.removeListener(_carregar);
    _service.recusado.removeListener(_avisarRecusa);
    super.dispose();
  }

  void _avisarRecusa() {
    final motivo = _service.recusado.value;
    if (motivo == null || !mounted) return;
    _service.recusado.value = null;
    avisarNaTela(context, 'Um envio guardado foi recusado: $motivo', erro: true);
  }

  Future<void> _carregar() async {
    try {
      final hoje = FrotaService.diaDe(DateTime.now());
      final dados = aplicarFilaDaFrota(
          await _service.minha(), await _service.naFila(), hoje);
      if (!mounted) return;
      setState(() {
        _dados = dados;
        _erro = null;
        _carregando = false;
      });
    } catch (erro) {
      if (!mounted) return;
      setState(() {
        _erro = erro;
        _carregando = false;
      });
    }
  }

  Future<void> _abrir(Widget tela) async {
    await Navigator.of(context)
        .push(MaterialPageRoute(builder: (_) => ContentWidth(child: tela)));
    if (mounted) await _carregar();
  }

  Future<void> _liberar(Map<String, dynamic> meu) async {
    final rotulo = '${meu['nome']} · ${meu['placa']}';
    final sim = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Liberar o veículo?'),
        content: Text(
            '$rotulo fica livre para outra pessoa usar. '
            'Para usar de novo, é só escolher o veículo outra vez.',
            style: const TextStyle(fontSize: 17)),
        actions: [
          TextButton(
              onPressed: () => Navigator.of(context).pop(false),
              child: const Text('Não')),
          FilledButton(
              onPressed: () => Navigator.of(context).pop(true),
              child: const Text('Liberar')),
        ],
      ),
    );
    if (sim != true || !mounted) return;
    try {
      await _service.liberarMeuVeiculo();
      if (!mounted) return;
      avisarNaTela(context, 'Veículo liberado.');
      await _carregar();
    } catch (erro) {
      if (mounted) avisarNaTela(context, erro.toString(), erro: true);
    }
  }

  Future<void> _responderAgenda(Map<String, dynamic> item, bool confirmar) async {
    try {
      await _service.responderAgenda(item['id'].toString(), confirmar);
      if (!mounted) return;
      avisarNaTela(
          context,
          confirmar
              ? 'Confirmado. A gestão foi avisada.'
              : 'A gestão foi avisada e vai remarcar.');
      await _carregar();
    } catch (erro) {
      if (mounted) avisarNaTela(context, erro.toString(), erro: true);
    }
  }

  Widget _agenda(Map<String, dynamic> item) {
    final endereco = (item['endereco'] ?? '').toString();
    final oficina = (item['oficina'] ?? '').toString();
    final respondeu = item['status'] != 'aguardando';
    return Card(
      margin: const EdgeInsets.only(bottom: 14),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('MANUTENÇÃO AGENDADA',
                style: TextStyle(
                    color: frotaVinho,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.8)),
            const SizedBox(height: 6),
            Text(dataHoraAgenda(item['quando']),
                style: const TextStyle(
                    fontSize: frotaTituloGrande, fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Text(
                '${item['veiculo_nome'] ?? ''} · ${item['placa']} · ${item['servico'] ?? ''}',
                style: const TextStyle(fontSize: 17)),
            if (oficina.isNotEmpty || endereco.isNotEmpty)
              Text([oficina, endereco].where((t) => t.isNotEmpty).join(' · '),
                  style: const TextStyle(fontSize: 17)),
            const SizedBox(height: 12),
            if (respondeu)
              EtiquetaFrota(
                  item['status'] == 'confirmado'
                      ? const Etiqueta(
                          'Você confirmou', frotaVerde, frotaVerdeFundo)
                      : const Etiqueta('Você avisou que não consegue',
                          frotaLaranja, frotaLaranjaFundo),
                  grande: true)
            else ...[
              BotaoGrande(
                  texto: 'Confirmar',
                  icone: Icons.check,
                  onPressed: () => _responderAgenda(item, true)),
              const SizedBox(height: 10),
              BotaoGrande(
                  texto: 'Não consigo',
                  secundario: true,
                  onPressed: () => _responderAgenda(item, false)),
            ],
            if (endereco.isNotEmpty) ...[
              const SizedBox(height: 10),
              BotaoGrande(
                texto: 'Abrir no mapa',
                icone: Icons.map_outlined,
                secundario: true,
                onPressed: () => launchUrl(
                    Uri.https('www.google.com', '/maps/search/',
                        {'api': '1', 'query': '$oficina $endereco'.trim()}),
                    mode: LaunchMode.externalApplication),
              ),
            ],
          ],
        ),
      ),
    );
  }

  List<Widget> _conteudo(Map<String, dynamic> dados) {
    final pendencias =
        Map<String, dynamic>.from(dados['pendencias'] as Map? ?? const {});
    final veiculo = dados['veiculo'] == null
        ? null
        : Map<String, dynamic>.from(dados['veiculo'] as Map);
    final uso =
        dados['uso'] == null ? null : Map<String, dynamic>.from(dados['uso'] as Map);
    final seguro = Map<String, dynamic>.from(dados['seguro'] as Map? ?? const {});
    final naFila = (dados['na_fila'] as num?)?.toInt() ?? 0;
    final oleo = veiculo == null
        ? null
        : Map<String, dynamic>.from(veiculo['oleo'] as Map? ?? const {});
    final quinzenal = veiculo == null
        ? null
        : Map<String, dynamic>.from(veiculo['quinzenal'] as Map? ?? const {});
    final abastecimento = veiculo?['ultimo_abastecimento'] as Map?;
    return [
      if (dados['offline'] == true || naFila > 0)
        Padding(
          padding: const EdgeInsets.only(bottom: 14),
          child: AvisoFrota(
            icone: Icons.cloud_off,
            titulo: naFila > 0
                ? (naFila == 1
                    ? '1 envio aguardando internet'
                    : '$naFila envios aguardando internet')
                : 'Sem internet',
            texto: naFila > 0
                ? 'Está guardado no aparelho e sobe sozinho quando o sinal voltar.'
                : 'Mostrando o que estava salvo. Dá para fazer o checklist e as fotos: sobem depois.',
          ),
        ),
      for (final item in _lista(dados['agenda'])) _agenda(item),
      for (final atrasada in _lista(dados['atrasadas'])) ...[
        AvisoFrota(
          grande: true,
          icone: Icons.speed,
          cor: frotaLaranja,
          fundo: frotaLaranjaFundo,
          titulo: 'Falta o km do dia ${dataCurta(atrasada['dia'])}',
          texto: '${atrasada['nome']} · ${atrasada['placa']}: você não '
              'informou o km do fim do dia.',
          acao: BotaoGrande(
            texto: 'Informar o km do dia ${dataCurta(atrasada['dia'])}',
            icone: Icons.speed,
            onPressed: () => _abrir(KmSaidaScreen(
              veiculo: atrasada,
              kmEntrada: (atrasada['km_inicio'] as num?)?.toInt(),
              dia: atrasada['dia']?.toString(),
              service: widget.service,
            )),
          ),
        ),
        const SizedBox(height: 14),
      ],
      if (pendencias['entrada'] == true) ...[
        const Text('Qual veículo você vai usar hoje?',
            style: TextStyle(
                fontSize: frotaTituloGrande, fontWeight: FontWeight.w700)),
        const SizedBox(height: 12),
        BotaoGrande(
          texto: 'Escolher veículo',
          icone: Icons.directions_car,
          onPressed: () => _abrir(EntradaVeiculoScreen(
              veiculos: _lista(dados['veiculos']), service: widget.service)),
        ),
      ] else if (veiculo == null) ...[
        const AvisoFrota(
          titulo: 'Hoje você está sem veículo',
          texto: 'Se for dirigir, escolha o veículo e faça o checklist.',
          icone: Icons.directions_walk,
          cor: frotaCinza,
          fundo: frotaCinzaFundo,
          grande: true,
        ),
        const SizedBox(height: 12),
        BotaoGrande(
          texto: 'Vou usar um veículo',
          secundario: true,
          onPressed: () => _abrir(EntradaVeiculoScreen(
              veiculos: _lista(dados['veiculos']), service: widget.service)),
        ),
      ],
      if (dados['meu_veiculo'] != null && veiculo == null) ...[
        const SizedBox(height: 14),
        AvisoFrota(
          grande: true,
          icone: Icons.lock_outline,
          cor: frotaCinza,
          fundo: frotaCinzaFundo,
          titulo: 'Está com você: '
              '${(dados['meu_veiculo'] as Map)['nome']} · '
              '${(dados['meu_veiculo'] as Map)['placa']}',
          texto: 'Ninguém mais consegue escolher este veículo até você liberar.',
        ),
        const SizedBox(height: 12),
      ],
      if (veiculo != null) ...[
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              children: [
                ImagemVeiculo(veiculo['tipo']?.toString(), largura: 230),
                const SizedBox(height: 8),
                Text(veiculo['nome']?.toString() ?? '',
                    style: const TextStyle(
                        fontSize: frotaTituloGrande,
                        fontWeight: FontWeight.w700)),
                const SizedBox(height: 8),
                PlacaFrota(veiculo['placa'].toString(), altura: 46),
                const SizedBox(height: 10),
                Text(kmTexto(veiculo['km_atual']),
                    style: const TextStyle(
                        fontSize: frotaTextoGrande,
                        fontWeight: FontWeight.w700)),
                if (uso?['inicio'] != null)
                  Text(
                      'Com você desde ${uso!['inicio'].toString().substring(11, 16)}',
                      style: const TextStyle(fontSize: 17)),
              ],
            ),
          ),
        ),
        const SizedBox(height: 14),
        if (dados['meu_veiculo'] != null) ...[
          const Text(
              'O veículo fica com você até liberar. Ninguém mais consegue escolher.',
              style: TextStyle(fontSize: 16)),
          const SizedBox(height: 14),
        ],
        if (pendencias['saida'] == true) ...[
          BotaoGrande(
            texto: 'Registrar km do fim do dia',
            icone: Icons.speed,
            secundario: true,
            onPressed: () => _abrir(KmSaidaScreen(
              veiculo: veiculo,
              kmEntrada: (uso?['km_inicio'] as num?)?.toInt(),
              service: widget.service,
            )),
          ),
          const SizedBox(height: 14),
        ],
        if (const {'vencida', 'urgente', 'em_breve'}.contains(oleo?['status'])) ...[
          AvisoFrota(
            grande: true,
            icone: Icons.oil_barrel_outlined,
            cor: oleo?['status'] == 'em_breve' ? frotaLaranja : frotaVermelho,
            fundo: oleo?['status'] == 'em_breve'
                ? frotaLaranjaFundo
                : frotaVermelhoFundo,
            titulo: oleo?['status'] == 'vencida'
                ? 'Troca de óleo vencida'
                : 'Troca de óleo chegando',
            texto: '${textoOleo(oleo).replaceFirst('Óleo: f', 'F').replaceFirst('Óleo: p', 'P')}. '
                'A gestão já foi avisada e vai combinar a troca com você.',
          ),
          const SizedBox(height: 14),
        ],
        if (pendencias['quinzenal'] == true) ...[
          AvisoFrota(
            grande: true,
            icone: Icons.photo_camera_outlined,
            titulo: quinzenal?['status'] == 'vence_hoje'
                ? 'Fotos quinzenais vencem hoje'
                : 'Fotos quinzenais pendentes',
            texto: 'Painel com o km e os 4 pneus. Leva uns 2 minutos.',
            acao: BotaoGrande(
              texto: 'Enviar fotos',
              icone: Icons.photo_camera,
              onPressed: () => _abrir(FotosQuinzenaisScreen(
                  veiculo: veiculo, service: widget.service)),
            ),
          ),
          const SizedBox(height: 14),
        ],
        BotaoGrande(
          texto: 'Documento (CRLV)',
          icone: Icons.description_outlined,
          secundario: true,
          onPressed: () =>
              _abrir(DocumentoVeiculoScreen(veiculo: veiculo, service: widget.service)),
        ),
        const SizedBox(height: 12),
      ],
      if (dados['meu_veiculo'] != null) ...[
        BotaoGrande(
          texto: 'Liberar veículo',
          icone: Icons.lock_open,
          secundario: true,
          onPressed: () => _liberar(
              Map<String, dynamic>.from(dados['meu_veiculo'] as Map)),
        ),
        const SizedBox(height: 12),
      ],
      BotaoGrande(
        texto: 'Assistência 24h',
        icone: Icons.support_agent,
        secundario: true,
        onPressed: () => _abrir(AssistenciaScreen(seguro: seguro)),
      ),
      if (veiculo != null) ...[
        const SizedBox(height: 14),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Abastecimento',
                    style:
                        TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
                const SizedBox(height: 6),
                const Text(
                    'Continue mandando a nota no grupo de despesas. O km e os litros entram aqui sozinhos.',
                    style: TextStyle(fontSize: 16)),
                if (abastecimento != null) ...[
                  const SizedBox(height: 8),
                  Text(
                    'Último: ${dataCurta(abastecimento['data'])} · '
                    '${abastecimento['litros']} L'
                    '${abastecimento['odometro'] != null ? ' · od ${milhar(abastecimento['odometro'] as num)}' : ''}',
                    style: const TextStyle(
                        fontSize: 16, fontWeight: FontWeight.w600),
                  ),
                ],
              ],
            ),
          ),
        ),
      ],
    ];
  }

  @override
  Widget build(BuildContext context) {
    final dados = _dados;
    Widget corpo;
    if (_carregando && dados == null) {
      corpo = const Center(child: CircularProgressIndicator());
    } else if (dados == null) {
      corpo = ErroFrota(erro: _erro ?? 'erro', tentar: _carregar);
    } else if (dados['motorista'] != true) {
      corpo = const Center(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Text('Seu cadastro não usa veículo da frota.',
              textAlign: TextAlign.center, style: TextStyle(fontSize: 18)),
        ),
      );
    } else {
      corpo = RefreshIndicator(
        onRefresh: () async {
          unawaited(_service.sincronizar());
          await _carregar();
        },
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          children: _conteudo(dados),
        ),
      );
    }
    return Scaffold(
      appBar: AppBar(
        title: const Text('Meu veículo'),
        automaticallyImplyLeading: widget.comBarra,
        actions: widget.comBarra ? null : const [UserNotificationBell()],
      ),
      body: SafeArea(child: corpo),
    );
  }
}

/// Telefones do seguro, com toque para ligar. Os campos que a empresa ainda
/// nao informou aparecem como "a informar" (nada inventado).
class AssistenciaScreen extends StatelessWidget {
  const AssistenciaScreen({super.key, required this.seguro});

  final Map<String, dynamic> seguro;

  String _campo(String chave) => (seguro[chave] ?? '').toString().trim();

  Widget _telefone(BuildContext context, String titulo, String numero,
      {String? nome}) {
    final tem = numero.isNotEmpty;
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
        leading: Icon(Icons.phone,
            size: 34, color: tem ? frotaVinho : frotaCinza),
        title: Text(titulo,
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
        subtitle: Text(
          tem
              ? '${nome != null && nome.isNotEmpty ? '$nome · ' : ''}$numero · tocar para ligar'
              : 'Telefone a informar pela gestão',
          style: const TextStyle(fontSize: 17),
        ),
        onTap: tem
            ? () => launchUrl(Uri(
                scheme: 'tel',
                path: numero.replaceAll(RegExp(r'[^0-9+]'), '')))
            : null,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final seguradora = _campo('seguradora');
    final apolice = _campo('apolice');
    return Scaffold(
      appBar: AppBar(title: const Text('Assistência 24h')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          children: [
            Card(
              margin: const EdgeInsets.only(bottom: 12),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('SEGURADORA',
                        style: TextStyle(
                            color: frotaVinho,
                            fontWeight: FontWeight.w700,
                            letterSpacing: 0.8)),
                    const SizedBox(height: 4),
                    Text(seguradora.isEmpty ? 'A informar pela gestão' : seguradora,
                        style: const TextStyle(
                            fontSize: frotaTituloGrande,
                            fontWeight: FontWeight.w700)),
                    if (apolice.isNotEmpty)
                      Text('Apólice $apolice · todos os veículos',
                          style: const TextStyle(fontSize: 17)),
                  ],
                ),
              ),
            ),
            _telefone(context, 'Assistência 24h · guincho',
                _campo('assistencia_24h')),
            _telefone(
                context, 'Sinistro (batida ou roubo)', _campo('sinistro')),
            _telefone(context, 'Corretor', _campo('corretor_telefone'),
                nome: _campo('corretor_nome')),
            const SizedBox(height: 8),
            const AvisoFrota(
              grande: true,
              icone: Icons.health_and_safety_outlined,
              cor: frotaVinho,
              fundo: Color(0xFFF3E8E6),
              titulo: 'Em caso de acidente',
              texto: '1. Sinalize e veja se há feridos (SAMU 192).\n'
                  '2. Fotografe os veículos, a placa do outro carro e o local.\n'
                  '3. Ligue para o sinistro e avise a gestão pelo chat.',
            ),
          ],
        ),
      ),
    );
  }
}

/// CRLV do veiculo de hoje, para mostrar na blitz.
class DocumentoVeiculoScreen extends StatefulWidget {
  const DocumentoVeiculoScreen({super.key, required this.veiculo, this.service});

  final Map<String, dynamic> veiculo;
  final FrotaService? service;

  @override
  State<DocumentoVeiculoScreen> createState() => _DocumentoVeiculoScreenState();
}

class _DocumentoVeiculoScreenState extends State<DocumentoVeiculoScreen> {
  FrotaService get _service => widget.service ?? FrotaService.instance;
  Future<Uint8List>? _arquivo;

  Map<String, dynamic> get _crlv =>
      Map<String, dynamic>.from(widget.veiculo['crlv'] as Map? ?? const {});

  @override
  void initState() {
    super.initState();
    if (_crlv['tem'] == true) {
      _arquivo = _service.baixar('/frota/veiculos/${widget.veiculo['placa']}/crlv');
    }
  }

  Widget _linha(String rotulo, String valor) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Row(
          children: [
            Expanded(
                child: Text(rotulo,
                    style: const TextStyle(fontSize: 17, color: frotaCinza))),
            Text(valor.isEmpty ? 'a informar' : valor,
                style:
                    const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
          ],
        ),
      );

  @override
  Widget build(BuildContext context) {
    final crlv = _crlv;
    return Scaffold(
      appBar: AppBar(title: const Text('Documento do veículo')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          children: [
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  children: [
                    _linha('Placa', widget.veiculo['placa'].toString()),
                    _linha('RENAVAM', (crlv['renavam'] ?? '').toString()),
                    _linha('Exercício', (crlv['exercicio'] ?? '').toString()),
                    _linha('Licenciado até',
                        (crlv['licenciado_ate'] ?? '').toString()),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 14),
            if (_arquivo == null)
              const AvisoFrota(
                grande: true,
                titulo: 'O CRLV deste veículo ainda não está no app',
                texto:
                    'A gestão vai enviar. Enquanto isso, use o documento que fica no veículo ou a Carteira Digital de Trânsito.',
              )
            else
              FutureBuilder<Uint8List>(
                future: _arquivo,
                builder: (context, arquivo) {
                  if (arquivo.hasError) {
                    return AvisoFrota(
                      grande: true,
                      icone: Icons.wifi_off,
                      titulo: 'Não deu para abrir o documento',
                      texto: arquivo.error is FrotaRecusada
                          ? arquivo.error.toString()
                          : 'Confira a internet e tente de novo.',
                    );
                  }
                  if (!arquivo.hasData) {
                    return const Padding(
                      padding: EdgeInsets.all(32),
                      child: Center(child: CircularProgressIndicator()),
                    );
                  }
                  final bytes = arquivo.data!;
                  final tipo = FrotaService.tipoDoArquivo(bytes);
                  if (tipo == 'application/pdf') {
                    return BotaoGrande(
                      texto: 'Abrir o CRLV (PDF)',
                      icone: Icons.picture_as_pdf_outlined,
                      onPressed: () => abrirArquivoNoNavegador(bytes, tipo),
                    );
                  }
                  return Column(
                    children: [
                      ClipRRect(
                        borderRadius: BorderRadius.circular(12),
                        child: Image.memory(bytes, fit: BoxFit.contain),
                      ),
                      const SizedBox(height: 12),
                      BotaoGrande(
                        texto: 'Mostrar na blitz (tela cheia)',
                        icone: Icons.fullscreen,
                        onPressed: () => Navigator.of(context).push(
                          MaterialPageRoute(
                            builder: (_) => Scaffold(
                              backgroundColor: Colors.black,
                              appBar: AppBar(
                                  backgroundColor: Colors.black,
                                  foregroundColor: Colors.white,
                                  title: const Text('CRLV')),
                              body: InteractiveViewer(
                                maxScale: 6,
                                child: Center(child: Image.memory(bytes)),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ],
                  );
                },
              ),
          ],
        ),
      ),
    );
  }
}
