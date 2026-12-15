import 'dart:async';
import 'dart:js_interop';
import 'dart:typed_data';

import 'package:flutter/foundation.dart' show debugPrint;
import 'package:web/web.dart' as web;

/// Lado maior e qualidade da foto que sai do celular (frota/arquitetura.md):
/// uns 300 KB por foto em vez dos 3 a 8 MB da camera. O servidor confere e
/// regrava do mesmo jeito.
const int _ladoMaior = 1600;
const double _qualidade = 0.8;

/// Abre a camera do celular (ou o seletor de imagem, no computador) e devolve
/// a foto ja comprimida em JPEG. Null se a pessoa desistiu.
///
/// Precisa ser chamada direto no toque do botao: o navegador so abre a
/// camera dentro de um gesto da pessoa.
Future<Uint8List?> tirarFotoDaFrota({bool camera = true}) {
  final input = web.HTMLInputElement()
    ..type = 'file'
    ..accept = 'image/*'
    ..multiple = false
    ..style.display = 'none';
  if (camera) input.setAttribute('capture', 'environment');
  web.document.body?.append(input);

  final pronto = Completer<Uint8List?>();
  void terminar(Uint8List? bytes) {
    input.remove();
    if (!pronto.isCompleted) pronto.complete(bytes);
  }

  input.onChange.first.then((_) async {
    final arquivo = input.files?.item(0);
    if (arquivo == null) return terminar(null);
    try {
      terminar(await _comprimir(arquivo));
    } catch (e) {
      debugPrint('Foto da frota: compressao falhou, indo a original: $e');
      try {
        final original = await arquivo.arrayBuffer().toDart;
        terminar(original.toDart.asUint8List());
      } catch (_) {
        terminar(null);
      }
    }
  });
  // Fechou a camera sem tirar foto (navegadores novos avisam).
  input.addEventListener('cancel', ((web.Event _) => terminar(null)).toJS);
  input.click();
  return pronto.future;
}

Future<Uint8List> _comprimir(web.File arquivo) async {
  final endereco = web.URL.createObjectURL(arquivo);
  try {
    final imagem = web.HTMLImageElement();
    final carregou = Completer<void>();
    imagem.onLoad.first.then((_) => carregou.complete());
    imagem.onError.first
        .then((_) => carregou.completeError(StateError('imagem ilegivel')));
    imagem.src = endereco;
    await carregou.future.timeout(const Duration(seconds: 20));

    var largura = imagem.naturalWidth;
    var altura = imagem.naturalHeight;
    if (largura <= 0 || altura <= 0) throw StateError('imagem vazia');
    final maior = largura > altura ? largura : altura;
    if (maior > _ladoMaior) {
      largura = (largura * _ladoMaior / maior).round();
      altura = (altura * _ladoMaior / maior).round();
    }
    final tela = web.HTMLCanvasElement()
      ..width = largura
      ..height = altura;
    final pincel = tela.getContext('2d') as web.CanvasRenderingContext2D;
    pincel.drawImage(imagem, 0, 0, largura, altura);

    final saiu = Completer<web.Blob>();
    tela.toBlob(
      ((web.Blob? blob) {
        if (blob == null) {
          saiu.completeError(StateError('o navegador nao gerou o JPEG'));
        } else {
          saiu.complete(blob);
        }
      }).toJS,
      'image/jpeg',
      _qualidade.toJS,
    );
    final blob = await saiu.future.timeout(const Duration(seconds: 20));
    final bytes = await blob.arrayBuffer().toDart;
    return bytes.toDart.asUint8List();
  } finally {
    web.URL.revokeObjectURL(endereco);
  }
}

/// Abre um arquivo (PDF do relatorio, CRLV) em outra aba do navegador.
void abrirArquivoNoNavegador(Uint8List bytes, String mime) {
  final blob = web.Blob([bytes.toJS].toJS, web.BlobPropertyBag(type: mime));
  final endereco = web.URL.createObjectURL(blob);
  web.window.open(endereco, '_blank');
  // O endereco precisa viver ate a outra aba carregar.
  Timer(const Duration(minutes: 2), () => web.URL.revokeObjectURL(endereco));
}

class ArquivoEscolhido {
  const ArquivoEscolhido(this.nome, this.bytes);
  final String nome;
  final Uint8List bytes;
}

/// Seletor de arquivo do navegador (CRLV em PDF ou foto).
Future<ArquivoEscolhido?> escolherDocumento() {
  final input = web.HTMLInputElement()
    ..type = 'file'
    ..accept = '.pdf,application/pdf,image/jpeg,image/png'
    ..multiple = false
    ..style.display = 'none';
  web.document.body?.append(input);
  final pronto = Completer<ArquivoEscolhido?>();
  void terminar(ArquivoEscolhido? arquivo) {
    input.remove();
    if (!pronto.isCompleted) pronto.complete(arquivo);
  }

  input.onChange.first.then((_) async {
    final arquivo = input.files?.item(0);
    if (arquivo == null) return terminar(null);
    try {
      final bytes = await arquivo.arrayBuffer().toDart;
      terminar(ArquivoEscolhido(arquivo.name, bytes.toDart.asUint8List()));
    } catch (_) {
      terminar(null);
    }
  });
  input.addEventListener('cancel', ((web.Event _) => terminar(null)).toJS);
  input.click();
  return pronto.future;
}
