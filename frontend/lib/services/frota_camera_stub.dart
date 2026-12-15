import 'dart:typed_data';

/// Fora do navegador (testes) nao ha camera.
Future<Uint8List?> tirarFotoDaFrota({bool camera = true}) async => null;

/// Abre um arquivo (PDF do relatorio, CRLV) em outra aba do navegador.
void abrirArquivoNoNavegador(Uint8List bytes, String mime) {}

class ArquivoEscolhido {
  const ArquivoEscolhido(this.nome, this.bytes);
  final String nome;
  final Uint8List bytes;
}

/// Seletor de arquivo do navegador (CRLV em PDF ou foto).
Future<ArquivoEscolhido?> escolherDocumento() async => null;
