import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import 'app_config.dart';
import 'frota_fila.dart';

export 'frota_fila_tipos.dart' show EnvioFrota;

/// O servidor recusou (dado errado, sem permissao): reenviar igual nao muda.
class FrotaRecusada implements Exception {
  const FrotaRecusada(this.mensagem, this.status);
  final String mensagem;
  final int status;

  @override
  String toString() => mensagem;
}

/// Resultado de um envio do motorista.
class EnvioResultado {
  const EnvioResultado({required this.naFila, this.resposta = const {}});

  /// Sem internet: ficou guardado no aparelho e sobe sozinho depois.
  final bool naFila;
  final Map<String, dynamic> resposta;
}

/// Chamadas da aba Frota ao backend (/api/frota/...) e a fila offline das
/// fotos (15/12/2026).
///
/// Os envios do motorista (entrada com checklist, km do fim do dia, fotos
/// quinzenais) seguem o padrao da batida de ponto: id gerado no aparelho,
/// tentativa direta e, sem rede, fila no aparelho com reenvio sozinho pelo
/// mesmo endpoint (o backend devolve o que ja gravou para o mesmo id).
class FrotaService {
  FrotaService({
    http.Client? cliente,
    FilaFrota? fila,
    Future<Map<String, String>> Function()? cabecalhos,
    String Function()? usuario,
    String? base,
  })  : _cliente = cliente ?? http.Client(),
        _fila = fila ?? criarFilaFrota(),
        _cabecalhos = cabecalhos ?? _cabecalhosDoFirebase,
        _usuario = usuario ?? _usuarioDoFirebase,
        _base = base;

  static final FrotaService instance = FrotaService();

  final http.Client _cliente;
  final FilaFrota _fila;
  final Future<Map<String, String>> Function() _cabecalhos;
  final String Function() _usuario;
  final String? _base;

  String get _url => _base ?? AppConfig.backendUrl;

  /// Envios guardados no aparelho, esperando internet.
  final ValueNotifier<int> pendentes = ValueNotifier(0);

  /// Muda quando a fila sobe: as telas recarregam.
  final ValueNotifier<int> sincronizou = ValueNotifier(0);

  /// Ultimo envio que o servidor recusou ao subir a fila (para a tela avisar).
  final ValueNotifier<String?> recusado = ValueNotifier(null);

  /// Ha envio subindo agora? A atualizacao automatica do app espera.
  static bool enviando = false;

  static Future<Map<String, String>> _cabecalhosDoFirebase() async {
    final user = FirebaseAuth.instance.currentUser;
    if (user == null) throw Exception('Usuario nao autenticado.');
    final token = await user.getIdToken();
    if (token == null || token.isEmpty) {
      throw Exception('Nao foi possivel renovar sua sessao. Entre novamente.');
    }
    return {'Authorization': 'Bearer $token'};
  }

  static String _usuarioDoFirebase() =>
      FirebaseAuth.instance.currentUser?.uid ?? '';

  static const _letras =
      'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';

  /// Id do envio, gerado no aparelho (vira o id do registro no servidor).
  static String novoId() {
    final sorteio = Random.secure();
    return List.generate(20, (_) => _letras[sorteio.nextInt(_letras.length)])
        .join();
  }

  /// Dia do aparelho (AAAA-MM-DD): o registro vale o dia em que foi feito,
  /// mesmo subindo depois.
  static String diaDe(DateTime quando) =>
      '${quando.year.toString().padLeft(4, '0')}-'
      '${quando.month.toString().padLeft(2, '0')}-'
      '${quando.day.toString().padLeft(2, '0')}';

  static String _erro(http.Response resposta) {
    try {
      final corpo = jsonDecode(utf8.decode(resposta.bodyBytes));
      final detalhe = corpo is Map ? corpo['detail'] : null;
      if (detalhe is String && detalhe.isNotEmpty) return detalhe;
    } catch (_) {
      // Corpo que nao e JSON: cai na mensagem geral.
    }
    return 'O servidor respondeu ${resposta.statusCode}.';
  }

  /// Falha de rede ou do servidor (vale tentar de novo), e nao recusa.
  static bool falhaTemporaria(Object erro) =>
      erro is! FrotaRecusada ||
      erro.status >= 500 ||
      erro.status == 404 ||
      erro.status == 401 ||
      erro.status == 408 ||
      erro.status == 429;

  // --- LEITURA E GESTAO (JSON) ---

  Future<dynamic> _chamar(String metodo, String rota,
      {Map<String, String>? consulta, Object? corpo}) async {
    final uri = Uri.parse('$_url$rota').replace(queryParameters: consulta);
    final cabecalhos = {
      ...await _cabecalhos(),
      if (corpo != null) 'Content-Type': 'application/json',
    };
    const prazo = Duration(seconds: 25);
    final http.Response resposta;
    switch (metodo) {
      case 'POST':
        resposta = await _cliente
            .post(uri, headers: cabecalhos, body: jsonEncode(corpo ?? {}))
            .timeout(prazo);
      case 'PUT':
        resposta = await _cliente
            .put(uri, headers: cabecalhos, body: jsonEncode(corpo ?? {}))
            .timeout(prazo);
      case 'DELETE':
        resposta = await _cliente.delete(uri, headers: cabecalhos).timeout(prazo);
      default:
        resposta = await _cliente.get(uri, headers: cabecalhos).timeout(prazo);
    }
    if (resposta.statusCode < 200 || resposta.statusCode >= 300) {
      throw FrotaRecusada(_erro(resposta), resposta.statusCode);
    }
    return jsonDecode(utf8.decode(resposta.bodyBytes));
  }

  Future<Map<String, dynamic>> _mapa(String metodo, String rota,
          {Map<String, String>? consulta, Object? corpo}) async =>
      Map<String, dynamic>.from(
          await _chamar(metodo, rota, consulta: consulta, corpo: corpo) as Map);

  /// Arquivo protegido (foto, CRLV, PDF do relatorio).
  Future<Uint8List> baixar(String rota, {Map<String, String>? consulta}) async {
    final uri = Uri.parse('$_url$rota').replace(queryParameters: consulta);
    final resposta = await _cliente
        .get(uri, headers: await _cabecalhos())
        .timeout(const Duration(seconds: 40));
    if (resposta.statusCode != 200) {
      throw FrotaRecusada(_erro(resposta), resposta.statusCode);
    }
    return resposta.bodyBytes;
  }

  /// Tipo do arquivo pelos primeiros bytes (o CRLV pode ser PDF ou foto).
  static String tipoDoArquivo(Uint8List bytes) {
    if (bytes.length >= 4 &&
        bytes[0] == 0x25 &&
        bytes[1] == 0x50 &&
        bytes[2] == 0x44 &&
        bytes[3] == 0x46) {
      return 'application/pdf';
    }
    if (bytes.length >= 2 && bytes[0] == 0x89 && bytes[1] == 0x50) {
      return 'image/png';
    }
    return 'image/jpeg';
  }

  static const _copiaMinha = 'frota_minha_';

  /// Tela do motorista. Sem internet devolve a ultima copia guardada (com
  /// `offline: true`), para a pessoa conseguir escolher o veiculo e
  /// fotografar; o envio fica na fila.
  Future<Map<String, dynamic>> minha() async {
    final chave = '$_copiaMinha${_usuario()}';
    try {
      final dados = await _mapa('GET', '/frota/minha');
      try {
        final prefs = await SharedPreferences.getInstance();
        await prefs.setString(chave, jsonEncode(dados));
      } catch (_) {
        // Sem espaco no aparelho: segue sem a copia.
      }
      return dados;
    } catch (erro) {
      if (!falhaTemporaria(erro)) rethrow;
      final prefs = await SharedPreferences.getInstance();
      final guardado = prefs.getString(chave);
      if (guardado == null) rethrow;
      return {
        ...Map<String, dynamic>.from(jsonDecode(guardado) as Map),
        'offline': true,
      };
    }
  }

  /// O operador devolve o veiculo que esta com ele.
  Future<void> liberarMeuVeiculo() => _chamar('POST', '/frota/liberar');

  /// A gestao destrava o veiculo de quem esqueceu de liberar.
  Future<void> liberarVeiculo(String placa) =>
      _chamar('POST', '/frota/veiculos/$placa/liberar');

  Future<Map<String, dynamic>> visaoGeral() => _mapa('GET', '/frota/visao-geral');
  Future<Map<String, dynamic>> veiculo(String placa) =>
      _mapa('GET', '/frota/veiculos/$placa');
  Future<Map<String, dynamic>> salvarVeiculo(
          String placa, Map<String, dynamic> campos) =>
      _mapa('PUT', '/frota/veiculos/$placa', corpo: campos);
  Future<Map<String, dynamic>> criarVeiculo(Map<String, dynamic> campos) =>
      _mapa('POST', '/frota/veiculos', corpo: campos);
  Future<Map<String, dynamic>> manutencaoDaFrota() =>
      _mapa('GET', '/frota/manutencao');
  Future<Map<String, dynamic>> lancarManutencao(Map<String, dynamic> dados) =>
      _mapa('POST', '/frota/manutencoes', corpo: dados);
  Future<void> apagarManutencao(String id) =>
      _mapa('DELETE', '/frota/manutencoes/$id');
  Future<Map<String, dynamic>> lancarAbastecimento(Map<String, dynamic> dados) =>
      _mapa('POST', '/frota/abastecimentos', corpo: dados);
  Future<void> apagarAbastecimento(String id) =>
      _mapa('DELETE', '/frota/abastecimentos/$id');
  Future<Map<String, dynamic>> multas({bool todas = false}) =>
      _mapa('GET', '/frota/multas', consulta: {'todas': '$todas'});
  Future<Map<String, dynamic>> lancarMulta(Map<String, dynamic> dados) =>
      _mapa('POST', '/frota/multas', corpo: dados);
  Future<Map<String, dynamic>> atualizarMulta(
          String id, Map<String, dynamic> dados) =>
      _mapa('PUT', '/frota/multas/$id', corpo: dados);
  Future<Map<String, dynamic>> agenda() => _mapa('GET', '/frota/agenda');
  Future<Map<String, dynamic>> agendar(Map<String, dynamic> dados) =>
      _mapa('POST', '/frota/agenda', corpo: dados);
  Future<Map<String, dynamic>> atualizarAgenda(
          String id, Map<String, dynamic> dados) =>
      _mapa('PUT', '/frota/agenda/$id', corpo: dados);
  Future<Map<String, dynamic>> responderAgenda(String id, bool confirmar) =>
      _mapa('POST', '/frota/agenda/$id/resposta',
          corpo: {'confirmar': confirmar});
  Future<Map<String, dynamic>> fotosPeriodicas() =>
      _mapa('GET', '/frota/fotos-periodicas');
  Future<Map<String, dynamic>> fotos(String placa, {String? mes}) => _mapa(
      'GET', '/frota/fotos',
      consulta: {'placa': placa, if (mes != null) 'mes': mes});
  Future<Map<String, dynamic>> custos({String? mes}) =>
      _mapa('GET', '/frota/custos', consulta: {if (mes != null) 'mes': mes});
  Future<Map<String, dynamic>> config() => _mapa('GET', '/frota/config');
  Future<Map<String, dynamic>> salvarConfig(Map<String, dynamic> dados) =>
      _mapa('PUT', '/frota/config', corpo: dados);
  Future<Map<String, dynamic>> motoristas() => _mapa('GET', '/frota/motoristas');
  Future<void> marcarMotorista(String userId, bool motorista) =>
      _mapa('PUT', '/frota/motoristas/$userId',
          corpo: {'motorista': motorista});
  Future<Map<String, dynamic>> relatorios() => _mapa('GET', '/frota/relatorios');
  Future<Map<String, dynamic>> gerarRelatorio(String mes,
          {bool enviar = false}) =>
      _mapa('POST', '/frota/relatorios/$mes/gerar',
          consulta: {'enviar': '$enviar'}, corpo: const {});

  /// CRLV (PDF ou foto) enviado pela gestao.
  Future<void> enviarCrlv(String placa, String nome, Uint8List bytes,
      {String? exercicio, String? licenciadoAte}) async {
    final pedido =
        http.MultipartRequest('POST', Uri.parse('$_url/frota/veiculos/$placa/crlv'))
          ..headers.addAll(await _cabecalhos())
          ..fields.addAll({
            if (exercicio != null) 'exercicio': exercicio,
            if (licenciadoAte != null) 'licenciado_ate': licenciadoAte,
          })
          ..files.add(http.MultipartFile.fromBytes('arquivo', bytes,
              filename: nome));
    final resposta = await http.Response.fromStream(
        await _cliente.send(pedido).timeout(const Duration(seconds: 90)));
    if (resposta.statusCode != 200) {
      throw FrotaRecusada(_erro(resposta), resposta.statusCode);
    }
  }

  // --- ENVIOS DO MOTORISTA (com fila offline) ---

  Future<Map<String, dynamic>> _postar(EnvioFrota envio) async {
    final pedido = http.MultipartRequest('POST', Uri.parse('$_url${envio.rota}'))
      ..headers.addAll(await _cabecalhos())
      ..fields.addAll(envio.campos);
    envio.arquivos.forEach((campo, bytes) {
      pedido.files
          .add(http.MultipartFile.fromBytes(campo, bytes, filename: '$campo.jpg'));
    });
    final resposta = await http.Response.fromStream(
        await _cliente.send(pedido).timeout(const Duration(seconds: 90)));
    if (resposta.statusCode < 200 || resposta.statusCode >= 300) {
      throw FrotaRecusada(_erro(resposta), resposta.statusCode);
    }
    return Map<String, dynamic>.from(
        jsonDecode(utf8.decode(resposta.bodyBytes)) as Map);
  }

  /// Envia agora; sem rede (ou servidor fora), guarda no aparelho. Recusa do
  /// servidor (ex.: km menor que o da entrada) volta como [FrotaRecusada]
  /// para a tela mostrar, e nada fica na fila.
  Future<EnvioResultado> enviar({
    required String rota,
    required Map<String, String> campos,
    Map<String, Uint8List> arquivos = const {},
  }) async {
    final envio = EnvioFrota(
      id: campos['client_id'] ?? novoId(),
      rota: rota,
      campos: {...campos},
      arquivos: arquivos,
      criadoEm: DateTime.now().millisecondsSinceEpoch,
      usuario: _usuario(),
    );
    // Envios anteriores ainda na fila: este vai atras deles, na ordem (o km
    // do fim do dia nao pode chegar antes da entrada).
    final naFrente = await _meus();
    if (naFrente.isEmpty) {
      try {
        enviando = true;
        return EnvioResultado(naFila: false, resposta: await _postar(envio));
      } catch (erro) {
        if (!falhaTemporaria(erro)) rethrow;
        debugPrint('Frota: sem rede, envio guardado no aparelho: $erro');
      } finally {
        enviando = false;
      }
    }
    await _fila.guardar(envio);
    await _contar();
    unawaited(sincronizar());
    return const EnvioResultado(naFila: true);
  }

  Future<List<EnvioFrota>> _meus() async {
    final eu = _usuario();
    return (await _fila.listar()).where((item) => item.usuario == eu).toList();
  }

  /// O que esta na fila deste usuario (as telas mostram "aguardando envio").
  Future<List<EnvioFrota>> naFila() => _meus();

  Future<void> _contar() async => pendentes.value = (await _meus()).length;

  Future<int>? _rodada;

  /// Sobe a fila, na ordem. Para na primeira falha de rede; envio recusado
  /// pelo servidor sai da fila (reenviar igual nao muda) e fica o aviso.
  Future<int> sincronizar() => _rodada ??= _sincronizar().whenComplete(() {
        _rodada = null;
      });

  Future<int> _sincronizar() async {
    var enviados = 0;
    try {
      final itens = await _meus();
      if (itens.isEmpty) return 0;
      enviando = true;
      for (final envio in itens) {
        try {
          await _postar(envio);
          enviados++;
        } catch (erro) {
          if (falhaTemporaria(erro)) break;
          recusado.value = erro.toString();
          debugPrint('Frota: envio ${envio.rota} recusado e descartado: $erro');
        }
        await _fila.remover(envio.id);
      }
    } catch (erro) {
      debugPrint('Frota: fila nao sincronizada: $erro');
    } finally {
      enviando = false;
      await _contar().catchError((_) {});
      if (enviados > 0) sincronizou.value++;
    }
    return enviados;
  }

  Timer? _relogio;
  StreamSubscription<dynamic>? _rede;

  /// Liga o reenvio sozinho: a cada 60 s e quando a internet volta (o mesmo
  /// ritmo da fila de batidas).
  void ligarReenvio() {
    if (_relogio != null) return;
    _relogio = Timer.periodic(const Duration(seconds: 60), (_) => sincronizar());
    try {
      _rede = Connectivity().onConnectivityChanged.listen((_) => sincronizar());
    } catch (_) {
      // Sem o aviso de rede, o relogio de 60 s cobre.
    }
    unawaited(sincronizar());
  }

  void desligarReenvio() {
    _relogio?.cancel();
    _relogio = null;
    _rede?.cancel();
    _rede = null;
  }
}

/// Junta a resposta do servidor com o que ainda esta na fila do aparelho: o
/// motorista que ja fez o checklist sem internet nao ve o pedido de novo.
Map<String, dynamic> aplicarFilaDaFrota(
    Map<String, dynamic> minha, List<EnvioFrota> fila, String hoje) {
  if (fila.isEmpty) return minha;
  final saida = Map<String, dynamic>.from(minha);
  final pendencias =
      Map<String, dynamic>.from(saida['pendencias'] as Map? ?? const {});
  final tiposQuinzenais = <String>{};
  // Km de dia anterior ja guardado no aparelho nao aparece mais como pendente.
  final saidasNaFila = {
    for (final envio in fila)
      if (envio.rota == '/frota/saida') envio.campos['dia'] ?? hoje
  };
  saida['atrasadas'] = [
    for (final item in (saida['atrasadas'] as List? ?? const []))
      if (!saidasNaFila.contains((item as Map)['dia'])) item
  ];
  for (final envio in fila) {
    final dia = envio.campos['dia'] ?? hoje;
    if (envio.rota == '/frota/entrada' && dia == hoje) {
      pendencias['entrada'] = false;
      final placa = envio.campos['placa'];
      if (placa != null && saida['uso'] == null) {
        final veiculos = (saida['veiculos'] as List? ?? const [])
            .map((item) => Map<String, dynamic>.from(item as Map));
        final escolhido = veiculos.where((item) => item['placa'] == placa);
        saida['uso'] = {
          'placa': placa,
          'km_inicio': int.tryParse(envio.campos['km'] ?? ''),
          'km_fim': null,
          'aguardando_envio': true,
        };
        if (escolhido.isNotEmpty && saida['veiculo'] == null) {
          saida['veiculo'] = {
            ...escolhido.first,
            'km_atual': int.tryParse(envio.campos['km'] ?? '') ??
                escolhido.first['km_atual'],
            'aguardando_envio': true,
          };
          pendencias['saida'] = true;
        }
      }
    } else if (envio.rota == '/frota/saida' && dia == hoje) {
      pendencias['saida'] = false;
    } else if (envio.rota == '/frota/fotos' &&
        envio.campos['contexto'] == 'quinzenal') {
      tiposQuinzenais.add(envio.campos['tipo'] ?? '');
    }
  }
  if (tiposQuinzenais.length >= 5) pendencias['quinzenal'] = false;
  saida['pendencias'] = pendencias;
  saida['na_fila'] = fila.length;
  return saida;
}
