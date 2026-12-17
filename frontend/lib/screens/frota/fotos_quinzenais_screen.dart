import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../../services/frota_camera.dart';
import '../../services/frota_service.dart';
import '../../utils/frota.dart';
import '../../widgets/frota_widgets.dart';
import 'entrada_veiculo_screen.dart' show CampoFoto, CampoKm;

/// Fotos a cada 15 dias: painel (km) e os 4 pneus. As 5 sobem uma a uma, com
/// o mesmo lote; sem internet ficam na fila do aparelho.
class FotosQuinzenaisScreen extends StatefulWidget {
  const FotosQuinzenaisScreen({
    super.key,
    required this.veiculo,
    this.service,
    this.tirarFoto = tirarFotoDaFrota,
  });

  final Map<String, dynamic> veiculo;
  final FrotaService? service;
  final Future<Uint8List?> Function({bool camera}) tirarFoto;

  @override
  State<FotosQuinzenaisScreen> createState() => _FotosQuinzenaisScreenState();
}

class _FotosQuinzenaisScreenState extends State<FotosQuinzenaisScreen> {
  FrotaService get _service => widget.service ?? FrotaService.instance;
  final _km = TextEditingController();
  final _lote = FrotaService.novoId();
  final Map<String, Uint8List> _fotos = {};
  int? _enviando; // quantas ja foram, enquanto envia
  bool _terminou = false;
  bool _naFila = false;

  @override
  void dispose() {
    _km.dispose();
    super.dispose();
  }

  Future<void> _enviar() async {
    final km = lerKm(_km.text);
    if (_fotos.length < fotosQuinzenais.length) {
      avisarNaTela(context, 'Faltam fotos: são 5 (painel e 4 pneus).',
          erro: true);
      return;
    }
    if (km == null) {
      avisarNaTela(context, 'Digite o km que aparece no painel.', erro: true);
      return;
    }
    setState(() => _enviando = 0);
    try {
      final dia = FrotaService.diaDe(DateTime.now());
      for (final (tipo, _) in fotosQuinzenais) {
        final resultado = await _service.enviar(
          rota: '/frota/fotos',
          campos: {
            // Id fixo por lote e tipo: tentar de novo nao duplica a foto.
            'client_id': '$_lote-$tipo',
            'placa': widget.veiculo['placa'].toString(),
            'tipo': tipo,
            'contexto': 'quinzenal',
            'lote_id': _lote,
            'dia': dia,
            if (tipo == 'painel') 'km': '$km',
          },
          arquivos: {'foto': _fotos[tipo]!},
        );
        _naFila = _naFila || resultado.naFila;
        if (!mounted) return;
        setState(() => _enviando = (_enviando ?? 0) + 1);
      }
      setState(() => _terminou = true);
    } catch (erro) {
      if (mounted) avisarNaTela(context, erro.toString(), erro: true);
    } finally {
      if (mounted) setState(() => _enviando = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    final enviando = _enviando;
    return Scaffold(
      appBar: AppBar(title: const Text('Fotos quinzenais')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          children: [
            Text(
              '${widget.veiculo['nome']} · ${widget.veiculo['placa']}',
              style: const TextStyle(
                  fontSize: frotaTituloGrande - 2, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 6),
            const Text(
              'Tire as 5 fotos com o carro parado e com boa luz.',
              style: TextStyle(fontSize: 18),
            ),
            const SizedBox(height: 16),
            for (final (tipo, nome) in fotosQuinzenais)
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: CampoFoto(
                  titulo: nome,
                  foto: _fotos[tipo],
                  altura: 96,
                  onTap: () async {
                    if (_terminou || enviando != null) return;
                    final foto = await widget.tirarFoto();
                    if (foto != null && mounted) {
                      setState(() => _fotos[tipo] = foto);
                    }
                  },
                ),
              ),
            const SizedBox(height: 4),
            if (!_terminou) CampoKm(controller: _km),
            const SizedBox(height: 18),
            if (_terminou) ...[
              AvisoFrota(
                titulo: _naFila
                    ? 'Fotos guardadas no aparelho.'
                    : 'Fotos enviadas.',
                texto: _naFila
                    ? 'Sem internet agora: elas sobem sozinhas quando o sinal voltar.'
                    : 'Km do painel: ${milhar(lerKm(_km.text))}. A gestão foi avisada.',
                icone: Icons.check_circle,
                cor: frotaVerde,
                fundo: frotaVerdeFundo,
                grande: true,
              ),
              const SizedBox(height: 14),
              BotaoGrande(
                texto: 'Voltar ao veículo',
                onPressed: () => Navigator.of(context).pop(true),
              ),
            ] else
              BotaoGrande(
                texto: enviando == null
                    ? 'Enviar 5 fotos'
                    : 'Enviando $enviando de 5...',
                icone: Icons.cloud_upload_outlined,
                onPressed: enviando == null ? _enviar : null,
              ),
          ],
        ),
      ),
    );
  }
}
