import 'package:flutter/material.dart';

import '../../services/frota_service.dart';
import '../../utils/frota.dart';
import '../../widgets/content_width.dart';
import '../../widgets/frota_widgets.dart';

/// Base das telas da gestao da Frota: carrega do backend, mostra o erro com
/// "Tentar de novo" e recarrega ao puxar a lista.
abstract class TelaFrotaState<T extends StatefulWidget> extends State<T> {
  FrotaService get service => FrotaService.instance;

  Map<String, dynamic>? dados;
  Object? erro;
  bool carregando = true;

  /// A chamada que traz os dados da tela.
  Future<Map<String, dynamic>> buscar();

  @override
  void initState() {
    super.initState();
    carregar();
  }

  Future<void> carregar() async {
    try {
      final novos = await buscar();
      if (!mounted) return;
      setState(() {
        dados = novos;
        erro = null;
        carregando = false;
      });
    } catch (falha) {
      if (!mounted) return;
      setState(() {
        erro = falha;
        carregando = false;
      });
    }
  }

  /// Roda uma gravacao, avisa o resultado e recarrega a tela.
  Future<bool> gravar(Future<void> Function() acao, {String? sucesso}) async {
    try {
      await acao();
      if (!mounted) return true;
      if (sucesso != null) avisarNaTela(context, sucesso);
      await carregar();
      return true;
    } catch (falha) {
      if (mounted) {
        avisarNaTela(
            context,
            falha is FrotaRecusada
                ? falha.toString()
                : 'Não deu para salvar. Confira a internet e tente de novo.',
            erro: true);
      }
      return false;
    }
  }

  Future<R?> abrir<R>(Widget tela, {bool larga = false}) async {
    final resultado = await Navigator.of(context).push<R>(MaterialPageRoute(
        builder: (_) => ContentWidth(
            maxWidth: larga ? ContentWidth.wide : ContentWidth.narrow,
            child: tela)));
    if (mounted) await carregar();
    return resultado;
  }

  /// Corpo padrao: carregando, erro ou a lista da tela.
  Widget corpo(List<Widget> Function(Map<String, dynamic> dados) itens) {
    final atual = dados;
    if (atual == null) {
      return carregando
          ? const Center(child: CircularProgressIndicator())
          : ErroFrota(erro: erro ?? 'erro', tentar: carregar);
    }
    return RefreshIndicator(
      onRefresh: carregar,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
        children: itens(atual),
      ),
    );
  }
}

List<Map<String, dynamic>> listaDe(dynamic itens) => [
      for (final item in (itens as List? ?? const []))
        Map<String, dynamic>.from(item as Map),
    ];

Map<String, dynamic> mapaDe(dynamic item) =>
    Map<String, dynamic>.from(item as Map? ?? const {});

/// Texto de apoio no topo das telas ("Quanto custa rodar cada veiculo...").
class Explicacao extends StatelessWidget {
  const Explicacao(this.texto, {super.key});

  final String texto;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 14),
        child: Text(texto,
            style: TextStyle(
                fontSize: 15,
                color: Theme.of(context).colorScheme.onSurfaceVariant)),
      );
}

/// Linha de veiculo usada nas listas da gestao.
class LinhaVeiculo extends StatelessWidget {
  const LinhaVeiculo({
    super.key,
    required this.veiculo,
    required this.linhas,
    this.etiqueta,
    this.onTap,
  });

  final Map<String, dynamic> veiculo;
  final List<String> linhas;
  final Etiqueta? etiqueta;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            children: [
              ImagemVeiculo(veiculo['tipo']?.toString(), largura: 92),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(veiculo['nome']?.toString() ?? '',
                              style: const TextStyle(
                                  fontSize: 17, fontWeight: FontWeight.w700)),
                        ),
                        if (etiqueta != null) EtiquetaFrota(etiqueta!),
                      ],
                    ),
                    const SizedBox(height: 6),
                    PlacaFrota(veiculo['placa'].toString(), altura: 28),
                    const SizedBox(height: 6),
                    for (final linha in linhas.where((l) => l.isNotEmpty))
                      Text(linha, style: const TextStyle(fontSize: 14)),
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

/// Formulario simples em dialogo: campos de texto, devolve os valores.
Future<Map<String, String>?> formularioFrota(
  BuildContext context, {
  required String titulo,
  required List<CampoFormulario> campos,
  String botao = 'Salvar',
}) {
  final controles = {
    for (final campo in campos)
      campo.chave: TextEditingController(text: campo.inicial)
  };
  final escolhas = {
    for (final campo in campos.where((c) => c.opcoes != null))
      campo.chave: campo.inicial.isEmpty ? campo.opcoes!.keys.first : campo.inicial
  };
  return showDialog<Map<String, String>>(
    context: context,
    builder: (context) => StatefulBuilder(
      builder: (context, setState) => AlertDialog(
        title: Text(titulo),
        content: SizedBox(
          width: 420,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                for (final campo in campos)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: campo.opcoes != null
                        ? DropdownButtonFormField<String>(
                            initialValue: escolhas[campo.chave],
                            isExpanded: true,
                            decoration: InputDecoration(
                                labelText: campo.rotulo,
                                border: const OutlineInputBorder()),
                            items: [
                              for (final opcao in campo.opcoes!.entries)
                                DropdownMenuItem(
                                    value: opcao.key, child: Text(opcao.value)),
                            ],
                            onChanged: (valor) => setState(
                                () => escolhas[campo.chave] = valor ?? ''),
                          )
                        : TextField(
                            controller: controles[campo.chave],
                            keyboardType: campo.teclado,
                            maxLines: campo.linhas,
                            decoration: InputDecoration(
                              labelText: campo.rotulo,
                              hintText: campo.dica,
                              helperText: campo.ajuda,
                              helperMaxLines: 3,
                              border: const OutlineInputBorder(),
                            ),
                          ),
                  ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Cancelar')),
          ElevatedButton(
            onPressed: () => Navigator.pop(context, {
              for (final campo in campos)
                campo.chave: campo.opcoes != null
                    ? escolhas[campo.chave] ?? ''
                    : controles[campo.chave]!.text.trim(),
            }),
            child: Text(botao),
          ),
        ],
      ),
    ),
  );
}

class CampoFormulario {
  const CampoFormulario(
    this.chave,
    this.rotulo, {
    this.inicial = '',
    this.dica,
    this.ajuda,
    this.teclado,
    this.linhas = 1,
    this.opcoes,
  });

  final String chave;
  final String rotulo;
  final String inicial;
  final String? dica;
  final String? ajuda;
  final TextInputType? teclado;
  final int linhas;

  /// Lista fechada (valor -> texto): vira um seletor.
  final Map<String, String>? opcoes;
}

/// "16/12/2026" ou "16/12" (ano corrente) -> "2026-12-16". Null se invalida.
String? dataDigitada(String texto, {DateTime? hoje}) {
  final partes = RegExp(r'^(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?$')
      .firstMatch(texto.trim());
  if (partes == null) return null;
  final agora = hoje ?? DateTime.now();
  var ano = int.tryParse(partes.group(3) ?? '') ?? agora.year;
  if (ano < 100) ano += 2000;
  final mes = int.parse(partes.group(2)!);
  final dia = int.parse(partes.group(1)!);
  final data = DateTime(ano, mes, dia);
  if (data.month != mes || data.day != dia) return null;
  return FrotaService.diaDe(data);
}

/// "2,5", "1.234,56" ou "393.62" -> numero. Null se nao for numero.
double? numeroDigitado(String texto) {
  var limpo = texto.trim().replaceAll(RegExp(r'[R$\s]'), '');
  if (limpo.isEmpty) return null;
  if (limpo.contains(',')) {
    limpo = limpo.replaceAll('.', '').replaceAll(',', '.');
  }
  return double.tryParse(limpo);
}
