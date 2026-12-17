import 'package:flutter/material.dart';

import '../../services/frota_camera.dart';
import '../../services/frota_service.dart';
import '../../utils/frota.dart';
import '../../widgets/frota_widgets.dart';
import 'frota_base.dart';
import 'frota_gestao_screens.dart';

/// Ficha de um veiculo para a gestao: Manutencao, Abastecimento, Documentos,
/// Multas e Fotos.
class VeiculoDetalheScreen extends StatefulWidget {
  const VeiculoDetalheScreen({super.key, required this.placa, this.aba = 0});

  final String placa;

  /// Aba que abre primeiro (2 = Docs, usada pelos alertas da Frota).
  final int aba;

  @override
  State<VeiculoDetalheScreen> createState() => _VeiculoDetalheScreenState();
}

class _VeiculoDetalheScreenState extends TelaFrotaState<VeiculoDetalheScreen> {
  @override
  Future<Map<String, dynamic>> buscar() => service.veiculo(widget.placa);

  String _km(dynamic valor) => valor is num ? '${milhar(valor)} km' : 'a informar';

  Widget _cabecalho(Map<String, dynamic> v) {
    final com = v['com'] == null ? null : mapaDe(v['com']);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Row(
          children: [
            ImagemVeiculo(v['tipo']?.toString(), largura: 130),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(v['nome']?.toString() ?? '',
                      style: const TextStyle(
                          fontSize: 22, fontWeight: FontWeight.w700)),
                  if ((v['modelo'] ?? '').toString().isNotEmpty)
                    Text(v['modelo'].toString(),
                        style: const TextStyle(color: frotaCinza)),
                  const SizedBox(height: 6),
                  PlacaFrota(widget.placa, altura: 34),
                  const SizedBox(height: 6),
                  Text(
                      '${kmTexto(v['km_atual'])}'
                      '${v['km_atualizado_em'] != null ? ' · em ${dataCurta(v['km_atualizado_em'])}' : ''}',
                      style: const TextStyle(fontWeight: FontWeight.w600)),
                  Text(com == null
                      ? 'Livre'
                      : com['fixo'] == true
                          ? 'Com ${com['nome']} desde ${com['desde']}, até liberar'
                          : 'Hoje com ${com['nome']}, desde ${com['desde']}'),
                  if (com?['fixo'] == true)
                    TextButton.icon(
                      onPressed: () => gravar(
                          () => service.liberarVeiculo(widget.placa),
                          sucesso: 'Veículo liberado.'),
                      icon: const Icon(Icons.lock_open),
                      label: Text('Liberar (tirar de ${com!['nome']})'),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _servico(String titulo, String texto, {Etiqueta? etiqueta}) => Card(
        margin: const EdgeInsets.only(bottom: 8),
        child: ListTile(
          title: Text(titulo, style: const TextStyle(fontWeight: FontWeight.w700)),
          subtitle: Text(texto),
          trailing: etiqueta == null ? null : EtiquetaFrota(etiqueta),
        ),
      );

  // --- MANUTENCAO ---

  List<Widget> _manutencao(Map<String, dynamic> v) {
    final oleo = mapaDe(v['oleo']);
    final intervalos = mapaDe(v['intervalos']);
    final ultima = mapaDe(v['ultima']);
    final previsao = (v['previsao_texto'] ?? '').toString();
    String outro(String chave) {
      final intervalo = intervalos['${chave}_km'];
      final feito = ultima['${chave}_km'];
      if (intervalo == null) return 'Intervalo a definir.';
      return 'A cada ${milhar(intervalo as num)} km. '
          '${feito == null ? 'Última: a informar.' : 'Última aos ${milhar(feito as num)} km.'}';
    }

    return [
      if (previsao.isNotEmpty) ...[
        AvisoFrota(
          icone: Icons.insights,
          cor: const Color(0xFF1D4ED8),
          fundo: const Color(0xFFEEF2FF),
          titulo: 'Previsão',
          texto: 'N${previsao.substring(1)}',
        ),
        const SizedBox(height: 10),
      ],
      _servico(
        'Troca de óleo',
        '${oleo['ultima_km'] != null ? 'Última aos ${milhar(oleo['ultima_km'] as num)} km.' : oleo['do_zero'] == true ? 'Sem registro da última troca: contando desde ${milhar(oleo['base_km'] as num)} km, o primeiro km lançado no app.' : 'Última troca: a informar.'} '
            'Próxima com ${milhar((oleo['intervalo_km'] as num?) ?? 10000)} km rodados. '
            '${textoOleo(oleo).replaceFirst('Óleo: ', '').replaceFirst('faltam', 'Faltam').replaceFirst('passou', 'Passou').replaceFirst('informe', 'Informe')}.',
        etiqueta: etiquetaOleo(oleo['status']?.toString()),
      ),
      _servico('Pneus', outro('pneus')),
      _servico('Revisão geral', outro('revisao')),
      _servico('Correia', outro('correia')),
      Wrap(
        spacing: 8,
        runSpacing: 8,
        children: [
          ElevatedButton.icon(
            onPressed: () => agendarOficina(context, service,
                    placa: widget.placa, nome: v['nome']?.toString() ?? '')
                .then((ok) => ok ? carregar() : null),
            icon: const Icon(Icons.event_available),
            label: const Text('Agendar oficina'),
          ),
          OutlinedButton.icon(
            onPressed: _lancarManutencao,
            icon: const Icon(Icons.add),
            label: const Text('Lançar manutenção'),
          ),
          OutlinedButton.icon(
            onPressed: () => _editar(v),
            icon: const Icon(Icons.tune),
            label: const Text('Km e intervalos'),
          ),
        ],
      ),
      const TituloSecao('Histórico'),
      if (listaDe(v['manutencoes']).isEmpty)
        const Text('Nenhuma manutenção lançada ainda. Ela vem do sistema de '
            'notas ou do botão "Lançar manutenção".'),
      for (final item in listaDe(v['manutencoes']))
        Card(
          margin: const EdgeInsets.only(bottom: 8),
          child: ListTile(
            title: Text(item['descricao']?.toString() ?? ''),
            subtitle: Text([
              if (item['km'] != null) '${milhar(item['km'] as num)} km',
              dataCurta(item['data']),
              if ((item['valor'] as num? ?? 0) > 0) reais(item['valor'] as num),
              if (item['origem'] == 'notas') 'sistema de notas',
            ].join(' · ')),
            trailing: IconButton(
              tooltip: 'Apagar',
              icon: const Icon(Icons.delete_outline),
              onPressed: () => _apagar('esta manutenção',
                  () => service.apagarManutencao(item['id'].toString())),
            ),
          ),
        ),
    ];
  }

  Future<void> _apagar(String oQue, Future<void> Function() acao) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('Apagar $oQue?'),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Cancelar')),
          ElevatedButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Apagar')),
        ],
      ),
    );
    if (ok == true) await gravar(acao, sucesso: 'Apagado.');
  }

  Future<void> _lancarManutencao() async {
    final valores = await formularioFrota(
      context,
      titulo: 'Lançar manutenção',
      campos: [
        const CampoFormulario('tipo', 'Serviço', opcoes: nomesManutencao),
        const CampoFormulario('descricao', 'Descrição (opcional)'),
        CampoFormulario('data', 'Data',
            inicial: _hojeBr(), dica: 'dd/mm/aaaa'),
        const CampoFormulario('km', 'Km na hora do serviço',
            teclado: TextInputType.number),
        const CampoFormulario('valor', 'Valor (R\$)',
            teclado: TextInputType.numberWithOptions(decimal: true)),
        const CampoFormulario('oficina', 'Oficina (opcional)'),
      ],
    );
    if (valores == null || !mounted) return;
    final data = dataDigitada(valores['data'] ?? '');
    if (data == null) {
      avisarNaTela(context, 'Data inválida (use dd/mm/aaaa).', erro: true);
      return;
    }
    await gravar(
      () => service.lancarManutencao({
        'placa': widget.placa,
        'tipo': valores['tipo'],
        'descricao': valores['descricao'],
        'data': data,
        'km': lerKm(valores['km'] ?? ''),
        'valor': numeroDigitado(valores['valor'] ?? ''),
        'oficina': valores['oficina'],
      }),
      sucesso: 'Manutenção lançada.',
    );
  }

  String _hojeBr() {
    final hoje = DateTime.now();
    return '${hoje.day.toString().padLeft(2, '0')}/${hoje.month.toString().padLeft(2, '0')}/${hoje.year}';
  }

  Future<void> _editar(Map<String, dynamic> v) async {
    final intervalos = mapaDe(v['intervalos']);
    final ultima = mapaDe(v['ultima']);
    String n(dynamic valor) => valor == null ? '' : '$valor';
    final valores = await formularioFrota(
      context,
      titulo: 'Km e intervalos',
      campos: [
        CampoFormulario('km_atual', 'Km atual (correção)',
            teclado: TextInputType.number,
            ajuda: 'Deixe vazio para não mexer. Hoje: ${_km(v['km_atual'])}'),
        CampoFormulario('ultima_oleo_km', 'Km da última troca de óleo',
            inicial: n(ultima['oleo_km']), teclado: TextInputType.number),
        CampoFormulario('oleo_intervalo_km', 'Troca de óleo a cada (km)',
            inicial: n(intervalos['oleo_km']),
            teclado: TextInputType.number,
            ajuda: 'Padrão da empresa: 10.000 km'),
        CampoFormulario('pneus_intervalo_km', 'Pneus (rodízio) a cada (km)',
            inicial: n(intervalos['pneus_km']), teclado: TextInputType.number),
        CampoFormulario('revisao_intervalo_km', 'Revisão a cada (km)',
            inicial: n(intervalos['revisao_km']), teclado: TextInputType.number),
        CampoFormulario('correia_intervalo_km', 'Correia a cada (km)',
            inicial: n(intervalos['correia_km']), teclado: TextInputType.number),
      ],
    );
    if (valores == null) return;
    final campos = <String, dynamic>{};
    valores.forEach((chave, texto) {
      final numero = int.tryParse(texto.replaceAll(RegExp(r'[^0-9]'), ''));
      if (chave == 'km_atual') {
        if (numero != null && numero > 0) campos[chave] = numero;
      } else if (texto.isEmpty) {
        campos[chave] = 0; // limpa (o do oleo volta ao padrao)
      } else if (numero != null) {
        campos[chave] = numero;
      }
    });
    await gravar(() => service.salvarVeiculo(widget.placa, campos),
        sucesso: 'Salvo.');
  }

  // --- ABASTECIMENTO ---

  List<Widget> _abastecimento(Map<String, dynamic> v) {
    final consumo = v['consumo'] == null ? null : mapaDe(v['consumo']);
    final itens = listaDe(v['abastecimentos']);
    Widget numero(String rotulo, String valor) => Expanded(
          child: Card(
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(rotulo,
                      style: const TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: frotaCinza)),
                  Text(valor,
                      style: const TextStyle(
                          fontSize: 22, fontWeight: FontWeight.w700)),
                ],
              ),
            ),
          ),
        );
    return [
      Row(children: [
        numero(
            'CONSUMO MÉDIO',
            consumo == null
                ? 'sem dado'
                : '${consumo['km_l'].toString().replaceAll('.', ',')} km/L'),
        numero('GASTO NO MÊS', reais(v['gasto_combustivel_mes'] as num?)),
      ]),
      if ((consumo?['alerta'] ?? '').toString().isNotEmpty) ...[
        const SizedBox(height: 8),
        AvisoFrota(
            titulo: 'Atenção',
            texto: consumo!['alerta'].toString(),
            icone: Icons.warning_amber_rounded),
      ],
      const SizedBox(height: 8),
      Align(
        alignment: Alignment.centerLeft,
        child: OutlinedButton.icon(
          onPressed: _lancarAbastecimento,
          icon: const Icon(Icons.add),
          label: const Text('Lançar abastecimento'),
        ),
      ),
      const TituloSecao('Últimos 3 meses'),
      if (itens.isEmpty)
        const Text('Nenhum abastecimento ainda. As notas entram sozinhas '
            'quando o sistema de notas for ligado à Frota.'),
      for (final item in itens)
        Card(
          margin: const EdgeInsets.only(bottom: 8),
          child: ListTile(
            title: Text(
                '${dataCurta(item['data'])} · ${item['litros'].toString().replaceAll('.', ',')} L'),
            subtitle: Text([
              if ((item['posto'] ?? '').toString().isNotEmpty) item['posto'],
              if (item['odometro'] != null) 'od ${milhar(item['odometro'] as num)}',
              item['origem'] == 'notas'
                  ? 'Nota lida pelo sistema de despesas'
                  : 'Lançado pela gestão',
            ].join(' · ')),
            trailing: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(reais(item['valor'] as num?),
                    style: const TextStyle(fontWeight: FontWeight.w700)),
                IconButton(
                  tooltip: 'Apagar',
                  icon: const Icon(Icons.delete_outline),
                  onPressed: () => _apagar('este abastecimento',
                      () => service.apagarAbastecimento(item['id'].toString())),
                ),
              ],
            ),
          ),
        ),
    ];
  }

  Future<void> _lancarAbastecimento() async {
    final valores = await formularioFrota(
      context,
      titulo: 'Lançar abastecimento',
      campos: [
        CampoFormulario('data', 'Data', inicial: _hojeBr(), dica: 'dd/mm/aaaa'),
        const CampoFormulario('litros', 'Litros',
            teclado: TextInputType.numberWithOptions(decimal: true)),
        const CampoFormulario('valor', 'Valor (R\$)',
            teclado: TextInputType.numberWithOptions(decimal: true)),
        const CampoFormulario('odometro', 'Odômetro (km)',
            teclado: TextInputType.number),
        const CampoFormulario('posto', 'Posto (opcional)'),
      ],
    );
    if (valores == null || !mounted) return;
    final data = dataDigitada(valores['data'] ?? '');
    final litros = numeroDigitado(valores['litros'] ?? '');
    final valor = numeroDigitado(valores['valor'] ?? '');
    if (data == null || litros == null || valor == null) {
      avisarNaTela(context, 'Preencha data, litros e valor.', erro: true);
      return;
    }
    await gravar(
      () => service.lancarAbastecimento({
        'placa': widget.placa,
        'data': data,
        'litros': litros,
        'valor': valor,
        'odometro': lerKm(valores['odometro'] ?? ''),
        'posto': valores['posto'],
      }),
      sucesso: 'Abastecimento lançado.',
    );
  }

  // --- DOCUMENTOS ---

  List<Widget> _documentos(Map<String, dynamic> v) {
    final crlv = mapaDe(v['crlv']);
    final tem = crlv['tem'] == true;
    String ou(dynamic valor) =>
        (valor ?? '').toString().isEmpty ? 'a informar' : valor.toString();
    final alertas = [for (final a in (v['alertas'] as List? ?? const [])) '$a'];
    final pendencia = (v['pendencia'] ?? '').toString();
    return [
      if (alertas.isNotEmpty) ...[
        AvisoFrota(
          titulo: 'Para resolver',
          texto: alertas.map((a) => '• $a').join('\n'),
          icone: Icons.assignment_late_outlined,
          acao: pendencia.isEmpty
              ? null
              : TextButton(
                  onPressed: () => gravar(
                      () => service
                          .salvarVeiculo(widget.placa, {'pendencia': ''}),
                      sucesso: 'Pendência marcada como resolvida.'),
                  child: const Text('Marcar a pendência como resolvida'),
                ),
        ),
        const SizedBox(height: 10),
      ],
      Card(
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Expanded(
                    child: Text('CRLV-e',
                        style: TextStyle(
                            fontSize: 17, fontWeight: FontWeight.w700)),
                  ),
                  EtiquetaFrota(tem
                      ? const Etiqueta('No app', frotaVerde, frotaVerdeFundo)
                      : const Etiqueta(
                          'Falta enviar', frotaLaranja, frotaLaranjaFundo)),
                ],
              ),
              const SizedBox(height: 6),
              Text('RENAVAM ${ou(v['renavam'])} · UF ${ou(v['uf'])}'),
              Text('Exercício ${ou(crlv['exercicio'])} · '
                  'licenciado até ${ou(crlv['licenciado_ate'])}'),
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  if (tem)
                    OutlinedButton.icon(
                      onPressed: _abrirCrlv,
                      icon: const Icon(Icons.open_in_new),
                      label: const Text('Abrir'),
                    ),
                  ElevatedButton.icon(
                    onPressed: _enviarCrlv,
                    icon: const Icon(Icons.upload_file),
                    label: Text(tem ? 'Atualizar arquivo' : 'Enviar CRLV'),
                  ),
                  OutlinedButton.icon(
                    onPressed: () => _editarDocumento(v),
                    icon: const Icon(Icons.edit_outlined),
                    label: const Text('RENAVAM e datas'),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
      const SizedBox(height: 8),
      Card(
        child: ListTile(
          leading: const Icon(Icons.shield_outlined, color: frotaVinho),
          title: const Text('Seguro e assistência',
              style: TextStyle(fontWeight: FontWeight.w700)),
          subtitle: const Text('A apólice vale para todos os veículos.'),
          trailing: const Icon(Icons.chevron_right),
          onTap: () => abrir(const SeguroScreen()),
        ),
      ),
    ];
  }

  Future<void> _abrirCrlv() async {
    try {
      final bytes = await service.baixar('/frota/veiculos/${widget.placa}/crlv');
      abrirArquivoNoNavegador(bytes, FrotaService.tipoDoArquivo(bytes));
    } catch (falha) {
      if (mounted) avisarNaTela(context, falha.toString(), erro: true);
    }
  }

  Future<void> _enviarCrlv() async {
    final arquivo = await escolherDocumento();
    if (arquivo == null || !mounted) return;
    await gravar(
        () => service.enviarCrlv(widget.placa, arquivo.nome, arquivo.bytes),
        sucesso: 'CRLV enviado.');
  }

  Future<void> _editarDocumento(Map<String, dynamic> v) async {
    final crlv = mapaDe(v['crlv']);
    final valores = await formularioFrota(
      context,
      titulo: 'Documento do veículo',
      campos: [
        CampoFormulario('renavam', 'RENAVAM',
            inicial: (v['renavam'] ?? '').toString(),
            teclado: TextInputType.number),
        CampoFormulario('uf', 'UF',
            inicial: (v['uf'] ?? '').toString(), dica: 'GO'),
        CampoFormulario('crlv_exercicio', 'Exercício do CRLV',
            inicial: (crlv['exercicio'] ?? '').toString(), dica: '2026'),
        CampoFormulario('crlv_licenciado_ate', 'Licenciado até',
            inicial: (crlv['licenciado_ate'] ?? '').toString(),
            dica: '10/2027'),
        CampoFormulario('pendencia', 'Pendência para resolver (opcional)',
            inicial: (v['pendencia'] ?? '').toString(),
            linhas: 3,
            ajuda: 'Aparece como alerta na aba Frota até ser apagada.'),
      ],
    );
    if (valores == null) return;
    await gravar(() => service.salvarVeiculo(widget.placa, valores),
        sucesso: 'Salvo.');
  }

  // --- MULTAS E FOTOS ---

  List<Widget> _multas(Map<String, dynamic> v) {
    final itens = listaDe(v['multas']);
    return [
      Align(
        alignment: Alignment.centerLeft,
        child: OutlinedButton.icon(
          onPressed: () => lancarMulta(context, service, placa: widget.placa)
              .then((ok) => ok ? carregar() : null),
          icon: const Icon(Icons.add),
          label: const Text('Lançar multa'),
        ),
      ),
      const SizedBox(height: 8),
      if (itens.isEmpty) const Text('Nenhuma multa registrada neste veículo.'),
      for (final multa in itens)
        CartaoMulta(
            multa: multa, service: service, aoMudar: carregar, comVeiculo: false),
    ];
  }

  List<Widget> _fotos(Map<String, dynamic> v) {
    final itens = listaDe(v['fotos']);
    final quinzenal = mapaDe(v['quinzenal']);
    const nomes = {
      'painel': 'Painel',
      'pneu_de': 'Diant. esq.',
      'pneu_dd': 'Diant. dir.',
      'pneu_te': 'Tras. esq.',
      'pneu_td': 'Tras. dir.',
      'problema': 'Problema',
    };
    return [
      Row(
        children: [
          const Expanded(child: Text('Fotos quinzenais (painel e 4 pneus)')),
          EtiquetaFrota(etiquetaQuinzenal(quinzenal)),
        ],
      ),
      const SizedBox(height: 10),
      if (itens.isEmpty)
        const Text('Nenhuma foto nos últimos 2 meses.')
      else
        GridView.count(
          crossAxisCount: MediaQuery.sizeOf(context).width > 700 ? 5 : 3,
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          mainAxisSpacing: 8,
          crossAxisSpacing: 8,
          childAspectRatio: 0.78,
          children: [
            for (final foto in itens)
              InkWell(
                onTap: () => Navigator.of(context).push(MaterialPageRoute(
                  builder: (_) => FotoTelaCheia(
                    id: foto['id'].toString(),
                    titulo: '${nomes[foto['tipo']] ?? 'Foto'} · '
                        '${dataCurta(foto['dia'])} · ${primeiroNome(foto['user_nome'])}'
                        '${foto['km_informado'] != null ? ' · ${milhar(foto['km_informado'] as num)} km' : ''}',
                  ),
                )),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Expanded(
                      child: ClipRRect(
                        borderRadius: BorderRadius.circular(8),
                        child: FotoFrota(foto['id'].toString()),
                      ),
                    ),
                    Text(
                      '${nomes[foto['tipo']] ?? 'Foto'} · ${dataCurta(foto['dia'])}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 12),
                    ),
                  ],
                ),
              ),
          ],
        ),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final v = dados;
    return DefaultTabController(
      length: 5,
      initialIndex: widget.aba,
      child: Scaffold(
        appBar: AppBar(
          title: Text(v == null
              ? widget.placa
              : '${v['nome']} · ${widget.placa}'),
          bottom: const TabBar(
            isScrollable: true,
            tabAlignment: TabAlignment.start,
            tabs: [
              Tab(text: 'Manutenção'),
              Tab(text: 'Abastec.'),
              Tab(text: 'Docs'),
              Tab(text: 'Multas'),
              Tab(text: 'Fotos'),
            ],
          ),
        ),
        body: SafeArea(
          child: v == null
              ? corpo((_) => const [])
              : TabBarView(
                  children: [
                    for (final aba in [
                      _manutencao,
                      _abastecimento,
                      _documentos,
                      _multas,
                      _fotos
                    ])
                      RefreshIndicator(
                        onRefresh: carregar,
                        child: ListView(
                          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
                          children: [
                            _cabecalho(v),
                            const SizedBox(height: 12),
                            ...aba(v),
                          ],
                        ),
                      ),
                  ],
                ),
        ),
      ),
    );
  }
}
