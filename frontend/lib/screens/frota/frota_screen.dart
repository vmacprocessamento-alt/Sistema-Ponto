import 'package:flutter/material.dart';

import '../../utils/frota.dart';
import '../../widgets/frota_widgets.dart';
import '../../widgets/user_notification_bell.dart';
import 'frota_base.dart';
import 'frota_gestao_screens.dart';
import 'veiculo_detalhe_screen.dart';
import 'veiculo_screen.dart';

/// Aba "Frota" da gestao: saude da frota, veiculos por urgencia e os atalhos
/// (custo por km, agenda de oficina, relatorio, fotos, seguro, multas).
class FrotaScreen extends StatefulWidget {
  const FrotaScreen({super.key});

  @override
  State<FrotaScreen> createState() => _FrotaScreenState();
}

class _FrotaScreenState extends TelaFrotaState<FrotaScreen> {
  @override
  Future<Map<String, dynamic>> buscar() => service.visaoGeral();

  Widget _contagem(String rotulo, int valor, Color cor, VoidCallback onTap) {
    return Expanded(
      child: InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 6),
          child: Column(
            children: [
              Text('$valor',
                  style: TextStyle(
                      fontSize: 26,
                      fontWeight: FontWeight.w700,
                      color: valor > 0 ? cor : frotaVerde)),
              Text(rotulo,
                  textAlign: TextAlign.center,
                  style: const TextStyle(fontSize: 13)),
            ],
          ),
        ),
      ),
    );
  }

  Widget _atalho(IconData icone, String texto, Widget tela, {bool larga = false}) {
    return SizedBox(
      width: 158,
      child: OutlinedButton.icon(
        onPressed: () => abrir(tela, larga: larga),
        icon: Icon(icone, size: 20),
        label: Text(texto, textAlign: TextAlign.center),
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(0, 52),
          foregroundColor: frotaVinho,
        ),
      ),
    );
  }

  /// "Para resolver depois": seguro a definir e documentos pendentes.
  Widget _pendencias(List<Map<String, dynamic>> alertas) {
    return Card(
      margin: const EdgeInsets.only(top: 12),
      color: frotaLaranjaFundo,
      clipBehavior: Clip.antiAlias,
      child: ExpansionTile(
        shape: const Border(),
        leading: const Icon(Icons.assignment_late_outlined, color: frotaLaranja),
        title: Text(
            alertas.length == 1
                ? '1 pendência para resolver'
                : '${alertas.length} pendências para resolver',
            style: const TextStyle(
                fontWeight: FontWeight.w700, color: frotaLaranja)),
        subtitle: const Text('Seguro e documentos dos veículos'),
        children: [
          for (final alerta in alertas)
            ListTile(
              dense: true,
              title: Text(alerta['titulo']?.toString() ?? '',
                  style: const TextStyle(fontWeight: FontWeight.w700)),
              subtitle: Text(alerta['texto']?.toString() ?? ''),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => alerta['placa'] == null
                  ? abrir(const SeguroScreen())
                  : abrir(
                      VeiculoDetalheScreen(
                          placa: alerta['placa'].toString(), aba: 2),
                      larga: true),
            ),
        ],
      ),
    );
  }

  List<Widget> _itens(Map<String, dynamic> dados) {
    final contagens = mapaDe(dados['contagens']);
    final total = (dados['total'] as num?)?.toInt() ?? 0;
    final emDia = (dados['em_dia'] as num?)?.toInt() ?? 0;
    final atencao = (dados['atencao'] as num?)?.toInt() ?? 0;
    final semDado = (dados['sem_dado'] as num?)?.toInt() ?? 0;
    final previsao = (dados['previsao'] ?? '').toString();
    return [
      Card(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('SAÚDE DA FROTA',
                  style: TextStyle(
                      color: frotaVinho,
                      fontWeight: FontWeight.w700,
                      letterSpacing: 0.8)),
              const SizedBox(height: 6),
              Text('$emDia de $total veículos em dia',
                  style: const TextStyle(
                      fontSize: 22, fontWeight: FontWeight.w700)),
              Text(
                  [
                    atencao == 0
                        ? 'Nenhum precisa de atenção agora'
                        : atencao == 1
                            ? '1 precisa de atenção'
                            : '$atencao precisam de atenção',
                    if (semDado > 0)
                      '$semDado sem o km ou a última troca de óleo',
                  ].join(' · '),
                  style: const TextStyle(fontSize: 15)),
              const SizedBox(height: 10),
              Row(
                children: [
                  _contagem(
                      'Manutenção',
                      (contagens['manutencao'] as num?)?.toInt() ?? 0,
                      frotaVermelho,
                      () => abrir(const ManutencaoFrotaScreen())),
                  _contagem(
                      'Multas',
                      (contagens['multas'] as num?)?.toInt() ?? 0,
                      frotaVermelho,
                      () => abrir(const MultasFrotaScreen())),
                  _contagem(
                      'Fotos pend.',
                      (contagens['fotos'] as num?)?.toInt() ?? 0,
                      frotaLaranja,
                      () => abrir(const FotosPeriodicasScreen())),
                ],
              ),
            ],
          ),
        ),
      ),
      if (previsao.isNotEmpty) ...[
        const SizedBox(height: 12),
        AvisoFrota(
          icone: Icons.insights,
          cor: const Color(0xFF1D4ED8),
          fundo: const Color(0xFFEEF2FF),
          titulo: 'Previsão para os próximos dias',
          texto: previsao,
        ),
      ],
      if (dados['motorista'] == true) ...[
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: () => abrir(const VeiculoScreen(comBarra: true)),
          icon: const Icon(Icons.directions_car),
          label: const Text('Meu veículo de hoje (checklist e fotos)'),
          style: OutlinedButton.styleFrom(
              minimumSize: const Size.fromHeight(50),
              foregroundColor: frotaVinho),
        ),
      ],
      if (listaDe(dados['alertas']).isNotEmpty) _pendencias(listaDe(dados['alertas'])),
      const TituloSecao('Veículos · por urgência'),
      for (final veiculo in listaDe(dados['veiculos']))
        LinhaVeiculo(
          veiculo: veiculo,
          etiqueta: etiquetaOleo(mapaDe(veiculo['oleo'])['status']?.toString()),
          linhas: [
            '${kmTexto(veiculo['km_atual'])} · '
                '${veiculo['com'] != null ? mapaDe(veiculo['com'])['nome'] : 'sem motorista hoje'}',
            textoOleo(mapaDe(veiculo['oleo'])),
          ],
          onTap: () => abrir(
              VeiculoDetalheScreen(placa: veiculo['placa'].toString()),
              larga: true),
        ),
      const TituloSecao('Atalhos'),
      Wrap(
        spacing: 10,
        runSpacing: 10,
        children: [
          _atalho(Icons.payments_outlined, 'Custo por km', const CustosScreen()),
          _atalho(Icons.build_outlined, 'Agenda oficina',
              const AgendaOficinaScreen()),
          _atalho(Icons.summarize_outlined, 'Relatório mensal',
              const RelatorioMensalScreen()),
          _atalho(Icons.photo_library_outlined, 'Fotos',
              const FotosPeriodicasScreen()),
          _atalho(Icons.shield_outlined, 'Seguro', const SeguroScreen()),
          _atalho(Icons.receipt_long_outlined, 'Multas',
              const MultasFrotaScreen()),
          _atalho(Icons.groups_outlined, 'Motoristas',
              const MotoristasScreen()),
          _atalho(Icons.oil_barrel_outlined, 'Manutenção',
              const ManutencaoFrotaScreen()),
        ],
      ),
    ];
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Frota'),
        automaticallyImplyLeading: false,
        actions: [
          IconButton(
            tooltip: 'Novo veículo',
            icon: const Icon(Icons.add),
            onPressed: _novoVeiculo,
          ),
          const UserNotificationBell(),
        ],
      ),
      body: SafeArea(child: corpo(_itens)),
    );
  }

  Future<void> _novoVeiculo() async {
    final valores = await formularioFrota(
      context,
      titulo: 'Novo veículo',
      botao: 'Cadastrar',
      campos: [
        const CampoFormulario('placa', 'Placa', dica: 'ABC1D23'),
        const CampoFormulario('nome', 'Nome curto', dica: 'S10'),
        const CampoFormulario('modelo', 'Modelo', dica: 'Chevrolet S10'),
        const CampoFormulario('tipo', 'Imagem', opcoes: nomesTipoVeiculo),
        const CampoFormulario('km', 'Km atual (opcional)',
            teclado: TextInputType.number),
      ],
    );
    if (valores == null || !mounted) return;
    if (!placaValida(valores['placa'] ?? '')) {
      avisarNaTela(context, 'Placa inválida.', erro: true);
      return;
    }
    await gravar(
      () => service.criarVeiculo({
        'placa': placaLimpa(valores['placa']),
        'nome': valores['nome'],
        'modelo': valores['modelo'],
        'tipo': valores['tipo'],
        if (lerKm(valores['km'] ?? '') != null) 'km_atual': lerKm(valores['km']!),
      }),
      sucesso: 'Veículo cadastrado.',
    );
  }
}
