import 'dart:typed_data';

/// Um envio da Frota guardado no aparelho (sem internet na hora): a rota do
/// backend, os campos do formulario e as fotos ja comprimidas.
class EnvioFrota {
  const EnvioFrota({
    required this.id,
    required this.rota,
    required this.campos,
    this.arquivos = const {},
    this.criadoEm = 0,
    this.usuario = '',
  });

  /// O mesmo client_id que vai para o backend: reenviar nao duplica.
  final String id;
  final String rota;
  final Map<String, String> campos;

  /// Campo do formulario -> bytes do JPEG.
  final Map<String, Uint8List> arquivos;

  /// Milissegundos: a fila sai na ordem em que foi feita.
  final int criadoEm;

  /// Quem fez o envio (uid): a fila de uma conta nao sobe por outra.
  final String usuario;
}

/// Onde a fila fica guardada. No navegador, IndexedDB (fotos nao cabem no
/// SharedPreferences da fila de batidas); nos testes, memoria.
abstract class FilaFrota {
  Future<void> guardar(EnvioFrota envio);
  Future<List<EnvioFrota>> listar();
  Future<void> remover(String id);
}

class FilaFrotaMemoria implements FilaFrota {
  final Map<String, EnvioFrota> _itens = {};

  @override
  Future<void> guardar(EnvioFrota envio) async => _itens[envio.id] = envio;

  @override
  Future<List<EnvioFrota>> listar() async => _itens.values.toList()
    ..sort((a, b) => a.criadoEm.compareTo(b.criadoEm));

  @override
  Future<void> remover(String id) async => _itens.remove(id);
}
