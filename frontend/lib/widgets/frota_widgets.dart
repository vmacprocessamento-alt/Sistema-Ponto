import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../services/frota_service.dart';
import '../utils/frota.dart';

/// Pecas visuais da aba Frota (15/12/2026): placa, foto do veiculo, etiqueta
/// de situacao e os botoes grandes das telas do motorista.

class EtiquetaFrota extends StatelessWidget {
  const EtiquetaFrota(this.etiqueta, {super.key, this.grande = false});

  final Etiqueta etiqueta;
  final bool grande;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: EdgeInsets.symmetric(
          horizontal: grande ? 14 : 10, vertical: grande ? 7 : 4),
      decoration: BoxDecoration(
        color: etiqueta.fundo,
        borderRadius: BorderRadius.circular(20),
      ),
      child: Text(
        etiqueta.texto,
        style: TextStyle(
          color: etiqueta.cor,
          fontWeight: FontWeight.w700,
          fontSize: grande ? 16 : 12.5,
        ),
      ),
    );
  }
}

/// Placa no desenho do padrao Mercosul (faixa azul "BRASIL").
class PlacaFrota extends StatelessWidget {
  const PlacaFrota(this.placa, {super.key, this.altura = 34});

  final String placa;
  final double altura;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Placa $placa',
      child: Container(
        height: altura,
        width: altura * 2.7,
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(altura * 0.14),
          border: Border.all(color: const Color(0xFF1F1F1F), width: 1.5),
        ),
        clipBehavior: Clip.antiAlias,
        child: Column(
          children: [
            Container(
              height: altura * 0.26,
              width: double.infinity,
              color: const Color(0xFF1D4ED8),
              alignment: Alignment.center,
              child: Text(
                'BRASIL',
                style: TextStyle(
                  color: Colors.white,
                  fontSize: altura * 0.17,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 1,
                  height: 1,
                ),
              ),
            ),
            Expanded(
              child: FittedBox(
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 6),
                  child: ExcludeSemantics(
                    child: Text(
                      placa,
                      style: const TextStyle(
                        color: Color(0xFF1F1F1F),
                        fontWeight: FontWeight.w700,
                        letterSpacing: 1.5,
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Foto recortada do veiculo (assets/images/frota); icone para tipo sem foto.
class ImagemVeiculo extends StatelessWidget {
  const ImagemVeiculo(this.tipo, {super.key, this.largura = 120});

  final String? tipo;
  final double largura;

  @override
  Widget build(BuildContext context) {
    final asset = imagemDoVeiculo(tipo);
    final altura = largura * 0.62;
    if (asset == null) {
      return SizedBox(
        width: largura,
        height: altura,
        child: Icon(Icons.directions_car,
            size: altura * 0.8, color: frotaCinza),
      );
    }
    return Image.asset(
      asset,
      width: largura,
      height: altura,
      fit: BoxFit.contain,
      excludeFromSemantics: true,
      errorBuilder: (_, __, ___) => SizedBox(
        width: largura,
        height: altura,
        child: Icon(Icons.directions_car,
            size: altura * 0.8, color: frotaCinza),
      ),
    );
  }
}

/// Botao das telas do motorista: alto, letra grande, largura inteira.
class BotaoGrande extends StatelessWidget {
  const BotaoGrande({
    super.key,
    required this.texto,
    required this.onPressed,
    this.icone,
    this.secundario = false,
    this.carregando = false,
    this.cor = frotaVinho,
  });

  final String texto;
  final VoidCallback? onPressed;
  final IconData? icone;
  final bool secundario;
  final bool carregando;
  final Color cor;

  @override
  Widget build(BuildContext context) {
    final conteudo = carregando
        ? const SizedBox(
            width: 28,
            height: 28,
            child: CircularProgressIndicator(strokeWidth: 3, color: Colors.white),
          )
        : Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              if (icone != null) ...[
                Icon(icone, size: 28),
                const SizedBox(width: 12),
              ],
              Flexible(
                child: Text(
                  texto,
                  textAlign: TextAlign.center,
                  style: const TextStyle(
                      fontSize: frotaTextoGrande, fontWeight: FontWeight.w700),
                ),
              ),
            ],
          );
    final forma = RoundedRectangleBorder(borderRadius: BorderRadius.circular(16));
    return SizedBox(
      width: double.infinity,
      child: secundario
          ? OutlinedButton(
              onPressed: carregando ? null : onPressed,
              style: OutlinedButton.styleFrom(
                minimumSize: const Size.fromHeight(frotaBotaoAltura),
                foregroundColor: cor,
                side: BorderSide(color: cor, width: 2),
                shape: forma,
              ),
              child: conteudo,
            )
          : ElevatedButton(
              onPressed: carregando ? null : onPressed,
              style: ElevatedButton.styleFrom(
                minimumSize: const Size.fromHeight(frotaBotaoAltura),
                backgroundColor: cor,
                foregroundColor: Colors.white,
                disabledBackgroundColor: cor.withValues(alpha: 0.4),
                disabledForegroundColor: Colors.white,
                shape: forma,
              ),
              child: conteudo,
            ),
    );
  }
}

/// Cartao de aviso (oleo chegando, fotos vencendo, sem internet).
class AvisoFrota extends StatelessWidget {
  const AvisoFrota({
    super.key,
    required this.titulo,
    this.texto,
    this.icone = Icons.info_outline,
    this.cor = frotaLaranja,
    this.fundo = frotaLaranjaFundo,
    this.grande = false,
    this.acao,
  });

  final String titulo;
  final String? texto;
  final IconData icone;
  final Color cor;
  final Color fundo;
  final bool grande;
  final Widget? acao;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: fundo,
        borderRadius: BorderRadius.circular(16),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(icone, color: cor, size: grande ? 30 : 22),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  titulo,
                  style: TextStyle(
                    color: cor,
                    fontWeight: FontWeight.w700,
                    fontSize: grande ? frotaTextoGrande : 15,
                  ),
                ),
              ),
            ],
          ),
          if (texto != null && texto!.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(
              texto!,
              style: TextStyle(
                  color: const Color(0xFF1F1F1F), fontSize: grande ? 17 : 14),
            ),
          ],
          if (acao != null) ...[const SizedBox(height: 12), acao!],
        ],
      ),
    );
  }
}

/// Foto guardada no servidor (protegida pela sessao): baixa com o token e
/// guarda na memoria enquanto o app estiver aberto.
class FotoFrota extends StatefulWidget {
  const FotoFrota(this.id, {super.key, this.mini = true, this.fit = BoxFit.cover});

  final String id;
  final bool mini;
  final BoxFit fit;

  static final Map<String, Uint8List> _memoria = {};

  @override
  State<FotoFrota> createState() => _FotoFrotaState();
}

class _FotoFrotaState extends State<FotoFrota> {
  late Future<Uint8List> _bytes = _baixar();

  Future<Uint8List> _baixar() async {
    final chave = '${widget.id}:${widget.mini}';
    final guardada = FotoFrota._memoria[chave];
    if (guardada != null) return guardada;
    final bytes = await FrotaService.instance
        .baixar('/frota/fotos/${widget.id}', consulta: {'mini': '${widget.mini}'});
    if (FotoFrota._memoria.length > 120) FotoFrota._memoria.clear();
    return FotoFrota._memoria[chave] = bytes;
  }

  @override
  void didUpdateWidget(FotoFrota oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.id != widget.id || oldWidget.mini != widget.mini) {
      _bytes = _baixar();
    }
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<Uint8List>(
      future: _bytes,
      builder: (context, foto) {
        if (foto.hasData) {
          return Image.memory(foto.data!, fit: widget.fit, gaplessPlayback: true);
        }
        return ColoredBox(
          color: frotaCinzaFundo,
          child: Center(
            child: foto.hasError
                ? const Icon(Icons.broken_image_outlined, color: frotaCinza)
                : const SizedBox(
                    width: 20,
                    height: 20,
                    child: CircularProgressIndicator(strokeWidth: 2)),
          ),
        );
      },
    );
  }
}

/// Foto em tela cheia, com zoom (a gestao confere o km e o pneu).
class FotoTelaCheia extends StatelessWidget {
  const FotoTelaCheia({super.key, required this.id, required this.titulo});

  final String id;
  final String titulo;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black,
      appBar: AppBar(
        title: Text(titulo),
        backgroundColor: Colors.black,
        foregroundColor: Colors.white,
      ),
      body: InteractiveViewer(
        maxScale: 6,
        child: Center(child: FotoFrota(id, mini: false, fit: BoxFit.contain)),
      ),
    );
  }
}

/// Mensagem de erro com "Tentar de novo" (tela que nao carregou).
class ErroFrota extends StatelessWidget {
  const ErroFrota({super.key, required this.erro, required this.tentar});

  final Object erro;
  final VoidCallback tentar;

  @override
  Widget build(BuildContext context) {
    final recusada = erro is FrotaRecusada;
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(recusada ? Icons.error_outline : Icons.wifi_off,
                size: 44, color: frotaCinza),
            const SizedBox(height: 12),
            Text(
              recusada
                  ? erro.toString()
                  : 'Não deu para carregar. Confira a internet e tente de novo.',
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 16),
            ),
            const SizedBox(height: 16),
            OutlinedButton.icon(
              onPressed: tentar,
              icon: const Icon(Icons.refresh),
              label: const Text('Tentar de novo'),
            ),
          ],
        ),
      ),
    );
  }
}

/// Cabecalho de secao ("VEICULOS · POR URGENCIA").
class TituloSecao extends StatelessWidget {
  const TituloSecao(this.texto, {super.key});

  final String texto;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 20, bottom: 8),
      child: Text(
        texto.toUpperCase(),
        style: TextStyle(
          color: Theme.of(context).colorScheme.onSurfaceVariant,
          fontSize: 12.5,
          fontWeight: FontWeight.w700,
          letterSpacing: 0.8,
        ),
      ),
    );
  }
}

void avisarNaTela(BuildContext context, String texto, {bool erro = false}) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(
      content: Text(texto, style: const TextStyle(fontSize: 16)),
      backgroundColor: erro ? frotaVermelho : frotaVerde,
      duration: Duration(seconds: erro ? 6 : 4),
    ));
}
