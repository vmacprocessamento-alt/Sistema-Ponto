import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../services/frota_camera.dart';
import '../../services/frota_service.dart';
import '../../utils/frota.dart';
import '../../widgets/content_width.dart';
import '../../widgets/frota_widgets.dart';

/// Batida de entrada do motorista (15/12/2026): "Qual veiculo voce vai usar
/// hoje?" e, escolhido o veiculo, o checklist (pneus e luzes, dano ou
/// barulho) com a foto do painel e o km. Devolve true quando enviou (ou
/// guardou na fila, sem internet).
///
/// Telas com letra e botoes grandes: uso na rua, no sol e com pressa.
class EntradaVeiculoScreen extends StatefulWidget {
  const EntradaVeiculoScreen({
    super.key,
    required this.veiculos,
    this.service,
    this.tirarFoto = tirarFotoDaFrota,
  });

  /// Lista de `veiculos` de GET /frota/minha.
  final List<Map<String, dynamic>> veiculos;
  final FrotaService? service;

  /// Camera (trocada nos testes).
  final Future<Uint8List?> Function({bool camera}) tirarFoto;

  @override
  State<EntradaVeiculoScreen> createState() => _EntradaVeiculoScreenState();
}

class _EntradaVeiculoScreenState extends State<EntradaVeiculoScreen> {
  FrotaService get _service => widget.service ?? FrotaService.instance;
  bool _enviando = false;

  Future<void> _semVeiculo() async {
    setState(() => _enviando = true);
    try {
      final resultado = await _service.enviar(rota: '/frota/entrada', campos: {
        'client_id': FrotaService.novoId(),
        'sem_veiculo': 'true',
        'dia': FrotaService.diaDe(DateTime.now()),
      });
      if (!mounted) return;
      avisarNaTela(
          context,
          resultado.naFila
              ? 'Sem internet. Guardado no aparelho para enviar depois.'
              : 'Certo: hoje sem veículo.');
      Navigator.of(context).pop(true);
    } catch (erro) {
      if (mounted) avisarNaTela(context, erro.toString(), erro: true);
    } finally {
      if (mounted) setState(() => _enviando = false);
    }
  }

  Future<void> _escolher(Map<String, dynamic> veiculo) async {
    final enviado = await Navigator.of(context).push<bool>(MaterialPageRoute(
      builder: (_) => ContentWidth(
        child: ChecklistEntradaScreen(
          veiculo: veiculo,
          service: widget.service,
          tirarFoto: widget.tirarFoto,
        ),
      ),
    ));
    if (enviado == true && mounted) Navigator.of(context).pop(true);
  }

  String _situacao(Map<String, dynamic> veiculo) {
    final km = kmTexto(veiculo['km_atual']);
    final com = veiculo['com'] as Map?;
    final comigo = dataCurta(veiculo['ultima_vez_comigo']);
    if (veiculo['meu'] == true) return '$km · está com você';
    if (veiculo['ocupado'] == true) {
      return 'Com ${com?['nome'] ?? 'outra pessoa'}. Só depois que liberar.';
    }
    if (com != null) return '$km · com ${com['nome']} hoje';
    if (comigo.isNotEmpty) return '$km · última vez com você em $comigo';
    return '$km · livre hoje';
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Veículo de hoje')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          children: [
            const Text(
              'Qual veículo você vai usar hoje?',
              style: TextStyle(
                  fontSize: frotaTituloGrande, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 16),
            for (final veiculo in widget.veiculos)
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: Material(
                  color: Theme.of(context).cardTheme.color ?? Colors.white,
                  borderRadius: BorderRadius.circular(16),
                  elevation: 1,
                  child: InkWell(
                    borderRadius: BorderRadius.circular(16),
                    onTap: _enviando || veiculo['ocupado'] == true
                        ? null
                        : () => _escolher(veiculo),
                    child: Opacity(
                      opacity: veiculo['ocupado'] == true ? 0.45 : 1,
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Row(
                          children: [
                            ImagemVeiculo(veiculo['tipo']?.toString(),
                                largura: 96),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    '${veiculo['nome']} · ${veiculo['placa']}',
                                    style: const TextStyle(
                                        fontSize: frotaTextoGrande,
                                        fontWeight: FontWeight.w700),
                                  ),
                                  const SizedBox(height: 4),
                                  Text(_situacao(veiculo),
                                      style: const TextStyle(fontSize: 16)),
                                ],
                              ),
                            ),
                            Icon(
                                veiculo['ocupado'] == true
                                    ? Icons.lock_outline
                                    : Icons.chevron_right,
                                size: 32),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            const SizedBox(height: 8),
            BotaoGrande(
              texto: 'Hoje não vou usar veículo',
              secundario: true,
              carregando: _enviando,
              onPressed: _semVeiculo,
            ),
          ],
        ),
      ),
    );
  }
}

/// Pergunta do checklist com dois botoes grandes. O da esquerda (verde) e
/// sempre o "esta tudo certo".
class PerguntaChecklist extends StatelessWidget {
  const PerguntaChecklist({
    super.key,
    required this.pergunta,
    required this.tudoCerto,
    required this.problema,
    required this.valor,
    required this.onChanged,
  });

  final String pergunta;
  final String tudoCerto;
  final String problema;

  /// true = tudo certo; false = problema; null = sem resposta.
  final bool? valor;
  final ValueChanged<bool> onChanged;

  Widget _opcao(String texto, bool ok) {
    final marcado = valor == ok;
    final cor = ok ? frotaVerde : frotaVermelho;
    return Expanded(
      child: Semantics(
        selected: marcado,
        child: OutlinedButton(
          onPressed: () => onChanged(ok),
          style: OutlinedButton.styleFrom(
            minimumSize: const Size.fromHeight(frotaBotaoAltura),
            backgroundColor: marcado ? cor : null,
            foregroundColor: marcado ? Colors.white : cor,
            side: BorderSide(color: cor, width: 2),
            shape:
                RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
          ),
          child: Text(texto,
              textAlign: TextAlign.center,
              style:
                  const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(pergunta,
            style: const TextStyle(
                fontSize: frotaTextoGrande, fontWeight: FontWeight.w700)),
        const SizedBox(height: 10),
        Row(children: [
          _opcao(tudoCerto, true),
          const SizedBox(width: 12),
          _opcao(problema, false),
        ]),
      ],
    );
  }
}

/// Botao de foto: antes "Tocar para fotografar", depois a miniatura com
/// "Foto tirada" (toque de novo para refazer).
/// "Escolher foto do celular": para quem ja tirou a foto e esqueceu de
/// enviar (17/12/2026). Fica logo abaixo do campo que abre a camera.
class BotaoGaleria extends StatelessWidget {
  const BotaoGaleria({super.key, required this.onPressed});

  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return Align(
      alignment: Alignment.centerLeft,
      child: TextButton.icon(
        onPressed: onPressed,
        icon: const Icon(Icons.photo_library_outlined, size: 26),
        label: const Text('Escolher foto do celular',
            style: TextStyle(fontSize: 17, fontWeight: FontWeight.w600)),
        style: TextButton.styleFrom(
          minimumSize: const Size(0, 52),
          padding: const EdgeInsets.symmetric(horizontal: 12),
        ),
      ),
    );
  }
}

class CampoFoto extends StatelessWidget {
  const CampoFoto({
    super.key,
    required this.titulo,
    required this.foto,
    required this.onTap,
    this.altura = 120,
  });

  final String titulo;
  final Uint8List? foto;
  final VoidCallback onTap;
  final double altura;

  @override
  Widget build(BuildContext context) {
    final tirada = foto != null;
    return Semantics(
      button: true,
      label: tirada ? '$titulo: foto tirada' : '$titulo: tocar para fotografar',
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Container(
          height: altura,
          decoration: BoxDecoration(
            color: tirada ? frotaVerdeFundo : frotaCinzaFundo,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(
                color: tirada ? frotaVerde : const Color(0xFFC9B9B4), width: 2),
          ),
          clipBehavior: Clip.antiAlias,
          child: Row(
            children: [
              SizedBox(
                width: altura,
                height: altura,
                child: tirada
                    ? Image.memory(foto!, fit: BoxFit.cover)
                    : const Icon(Icons.photo_camera,
                        size: 44, color: frotaCinza),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: ExcludeSemantics(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(titulo,
                          style: const TextStyle(
                              color: Color(0xFF1F1F1F),
                              fontSize: 18,
                              fontWeight: FontWeight.w700)),
                      const SizedBox(height: 4),
                      Text(
                        tirada
                            ? 'Foto tirada · toque para refazer'
                            : 'Tocar para fotografar',
                        style: TextStyle(
                            fontSize: 15,
                            color:
                                tirada ? frotaVerde : const Color(0xFF4A4341),
                            fontWeight: FontWeight.w600),
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(width: 8),
            ],
          ),
        ),
      ),
    );
  }
}

/// Campo grande do km do painel.
class CampoKm extends StatelessWidget {
  const CampoKm({super.key, required this.controller, this.onChanged});

  final TextEditingController controller;
  final ValueChanged<String>? onChanged;

  @override
  Widget build(BuildContext context) {
    return TextField(
      controller: controller,
      onChanged: onChanged,
      keyboardType: TextInputType.number,
      inputFormatters: [
        FilteringTextInputFormatter.digitsOnly,
        LengthLimitingTextInputFormatter(7),
      ],
      style: const TextStyle(fontSize: 30, fontWeight: FontWeight.w700),
      decoration: InputDecoration(
        labelText: 'Km do painel',
        labelStyle: const TextStyle(fontSize: 18),
        hintText: 'Ex.: 148230',
        suffixText: 'km',
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(16)),
        contentPadding:
            const EdgeInsets.symmetric(horizontal: 18, vertical: 20),
      ),
    );
  }
}

class ChecklistEntradaScreen extends StatefulWidget {
  const ChecklistEntradaScreen({
    super.key,
    required this.veiculo,
    this.service,
    this.tirarFoto = tirarFotoDaFrota,
  });

  final Map<String, dynamic> veiculo;
  final FrotaService? service;
  final Future<Uint8List?> Function({bool camera}) tirarFoto;

  @override
  State<ChecklistEntradaScreen> createState() => _ChecklistEntradaScreenState();
}

class _ChecklistEntradaScreenState extends State<ChecklistEntradaScreen> {
  FrotaService get _service => widget.service ?? FrotaService.instance;
  final _km = TextEditingController();
  final _observacao = TextEditingController();
  // Id do envio fixo desta tela: tocar em "Enviar" duas vezes nao duplica.
  final _envio = FrotaService.novoId();
  bool? _pneusLuzes;
  bool? _semDano;
  Uint8List? _fotoPainel;
  Uint8List? _fotoProblema;
  bool _enviando = false;

  @override
  void dispose() {
    _km.dispose();
    _observacao.dispose();
    super.dispose();
  }

  bool get _problema => _pneusLuzes == false || _semDano == false;

  String? get _falta => faltaNoChecklist(
        pneusLuzesOk: _pneusLuzes,
        semDanoBarulho: _semDano,
        kmDigitado: _km.text,
        temFotoPainel: _fotoPainel != null,
        observacao: _observacao.text,
        temFotoProblema: _fotoProblema != null,
      );

  Future<void> _fotografar(bool painel, {bool camera = true}) async {
    final foto = await widget.tirarFoto(camera: camera);
    if (foto == null || !mounted) return;
    setState(() => painel ? _fotoPainel = foto : _fotoProblema = foto);
  }

  Future<bool> _confirmarKm(int km) async {
    final aviso = avisoKm(km, (widget.veiculo['km_atual'] as num?)?.toInt());
    if (aviso == null) return true;
    final segue = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Confira o km'),
        content: Text(aviso, style: const TextStyle(fontSize: 17)),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Corrigir')),
          ElevatedButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Está certo, enviar')),
        ],
      ),
    );
    return segue == true;
  }

  Future<void> _enviar() async {
    final falta = _falta;
    if (falta != null) {
      avisarNaTela(context, falta, erro: true);
      return;
    }
    final km = lerKm(_km.text)!;
    if (!await _confirmarKm(km) || !mounted) return;
    setState(() => _enviando = true);
    try {
      final resultado = await _service.enviar(
        rota: '/frota/entrada',
        campos: {
          'client_id': _envio,
          'placa': widget.veiculo['placa'].toString(),
          'pneus_luzes_ok': '${_pneusLuzes == true}',
          'sem_dano_barulho': '${_semDano == true}',
          'observacao': _observacao.text.trim(),
          'km': '$km',
          'dia': FrotaService.diaDe(DateTime.now()),
        },
        arquivos: {
          'foto': _fotoPainel!,
          if (_fotoProblema != null) 'foto_problema': _fotoProblema!,
        },
      );
      if (!mounted) return;
      avisarNaTela(
          context,
          resultado.naFila
              ? 'Sem internet. Checklist guardado no aparelho: sobe sozinho quando o sinal voltar.'
              : _problema
                  ? 'Checklist enviado. A gestão foi avisada do problema.'
                  : 'Checklist enviado. Bom trabalho!');
      Navigator.of(context).pop(true);
    } catch (erro) {
      if (mounted) avisarNaTela(context, erro.toString(), erro: true);
    } finally {
      if (mounted) setState(() => _enviando = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final veiculo = widget.veiculo;
    return Scaffold(
      appBar: AppBar(title: const Text('Checklist do veículo')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          children: [
            Row(
              children: [
                ImagemVeiculo(veiculo['tipo']?.toString(), largura: 84),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    '${veiculo['nome']} · ${veiculo['placa']}',
                    style: const TextStyle(
                        fontSize: frotaTituloGrande - 2,
                        fontWeight: FontWeight.w700),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 18),
            PerguntaChecklist(
              pergunta: 'Pneus e luzes estão ok?',
              tudoCerto: 'Sim, ok',
              problema: 'Não',
              valor: _pneusLuzes,
              onChanged: (valor) => setState(() => _pneusLuzes = valor),
            ),
            const SizedBox(height: 22),
            PerguntaChecklist(
              pergunta: 'Viu dano ou ouviu barulho novo?',
              tudoCerto: 'Não, nada',
              problema: 'Sim, tem',
              valor: _semDano,
              onChanged: (valor) => setState(() => _semDano = valor),
            ),
            if (_problema) ...[
              const SizedBox(height: 18),
              TextField(
                controller: _observacao,
                maxLength: 300,
                minLines: 2,
                maxLines: 4,
                style: const TextStyle(fontSize: 18),
                onChanged: (_) => setState(() {}),
                decoration: InputDecoration(
                  labelText: 'O que está errado?',
                  labelStyle: const TextStyle(fontSize: 17),
                  border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(16)),
                ),
              ),
              CampoFoto(
                titulo: 'Foto do problema',
                foto: _fotoProblema,
                altura: 96,
                onTap: () => _fotografar(false),
              ),
              BotaoGaleria(onPressed: () => _fotografar(false, camera: false)),
            ],
            const SizedBox(height: 22),
            CampoFoto(
              titulo: 'Foto do painel (km)',
              foto: _fotoPainel,
              onTap: () => _fotografar(true),
            ),
            BotaoGaleria(onPressed: () => _fotografar(true, camera: false)),
            const SizedBox(height: 14),
            CampoKm(controller: _km, onChanged: (_) => setState(() {})),
            const SizedBox(height: 22),
            BotaoGrande(
              texto:
                  _problema ? 'Enviar e avisar a gestão' : 'Tudo certo, enviar',
              icone: Icons.check_circle_outline,
              carregando: _enviando,
              onPressed: _enviar,
            ),
          ],
        ),
      ),
    );
  }
}

/// Fim do dia: so a foto do painel com o km.
class KmSaidaScreen extends StatefulWidget {
  const KmSaidaScreen({
    super.key,
    required this.veiculo,
    this.kmEntrada,
    this.dia,
    this.service,
    this.tirarFoto = tirarFotoDaFrota,
  });

  /// Dia do uso ("2026-12-15") quando o km ficou para depois; null = hoje.
  final String? dia;
  final Map<String, dynamic> veiculo;
  final int? kmEntrada;
  final FrotaService? service;
  final Future<Uint8List?> Function({bool camera}) tirarFoto;

  @override
  State<KmSaidaScreen> createState() => _KmSaidaScreenState();
}

class _KmSaidaScreenState extends State<KmSaidaScreen> {
  FrotaService get _service => widget.service ?? FrotaService.instance;
  final _km = TextEditingController();
  final _envio = FrotaService.novoId();
  Uint8List? _foto;
  bool _enviando = false;

  @override
  void dispose() {
    _km.dispose();
    super.dispose();
  }

  Future<void> _enviar() async {
    final km = lerKm(_km.text);
    if (_foto == null) {
      avisarNaTela(context, 'Tire a foto do painel.', erro: true);
      return;
    }
    if (km == null) {
      avisarNaTela(context, 'Digite o km que aparece no painel.', erro: true);
      return;
    }
    final entrada = widget.kmEntrada;
    if (entrada != null && km < entrada) {
      avisarNaTela(
          context,
          'O km do fim do dia (${milhar(km)}) está menor que o da entrada '
          '(${milhar(entrada)}). Confira o painel.',
          erro: true);
      return;
    }
    setState(() => _enviando = true);
    try {
      final resultado = await _service.enviar(
        rota: '/frota/saida',
        campos: {
          'client_id': _envio,
          'km': '$km',
          'dia': widget.dia ?? FrotaService.diaDe(DateTime.now()),
        },
        arquivos: {'foto': _foto!},
      );
      if (!mounted) return;
      avisarNaTela(
          context,
          resultado.naFila
              ? 'Sem internet. Km guardado no aparelho: sobe sozinho quando o sinal voltar.'
              : 'Km do fim do dia registrado.');
      Navigator.of(context).pop(true);
    } catch (erro) {
      if (mounted) avisarNaTela(context, erro.toString(), erro: true);
    } finally {
      if (mounted) setState(() => _enviando = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final veiculo = widget.veiculo;
    return Scaffold(
      appBar: AppBar(title: const Text('Km do fim do dia')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          children: [
            Text(
              '${veiculo['nome']} · ${veiculo['placa']}',
              style: const TextStyle(
                  fontSize: frotaTituloGrande, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 6),
            Text(
                widget.dia == null
                    ? 'Antes de ir embora, fotografe o painel com o km.'
                    : 'Ficou faltando o km do fim do dia ${dataCurta(widget.dia)}. '
                        'Envie a foto do painel (pode ser uma que já está no '
                        'celular) e digite o km com que você deixou o veículo.',
                style: const TextStyle(fontSize: 18)),
            const SizedBox(height: 18),
            CampoFoto(
              titulo: 'Foto do painel (km)',
              foto: _foto,
              onTap: () async {
                final foto = await widget.tirarFoto();
                if (foto != null && mounted) setState(() => _foto = foto);
              },
            ),
            BotaoGaleria(onPressed: () async {
              final foto = await widget.tirarFoto(camera: false);
              if (foto != null && mounted) setState(() => _foto = foto);
            }),
            const SizedBox(height: 14),
            CampoKm(controller: _km),
            const SizedBox(height: 22),
            BotaoGrande(
              texto: 'Enviar km',
              icone: Icons.check_circle_outline,
              carregando: _enviando,
              onPressed: _enviar,
            ),
          ],
        ),
      ),
    );
  }
}
