import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';
import 'dart:js_interop_unsafe';
import 'dart:typed_data';

import 'package:flutter/foundation.dart' show debugPrint;
import 'package:web/web.dart' as web;

import 'frota_fila_tipos.dart';

export 'frota_fila_tipos.dart';

FilaFrota criarFilaFrota() => _FilaIndexedDb();

/// Fila das fotos da Frota no IndexedDB do navegador (15/12/2026).
///
/// A fila de batidas usa SharedPreferences (localStorage), que nao aguenta
/// fotos: 5 MB no total e so texto. Aqui cada envio e um registro com os
/// campos em JSON e as fotos em bytes.
///
/// O IndexedDB do Safari do iPhone ja travou este app uma vez (o cache do
/// Firestore, desligado em main.dart). Por isso toda operacao tem prazo: se
/// o banco nao responder, a fila cai para a memoria e o envio continua
/// valendo enquanto o app estiver aberto, em vez de a tela girar sem fim.
class _FilaIndexedDb implements FilaFrota {
  static const _banco = 'vmac-frota';
  static const _loja = 'envios';
  static const _prazo = Duration(seconds: 6);

  final FilaFrotaMemoria _reserva = FilaFrotaMemoria();
  web.IDBDatabase? _db;
  bool _semBanco = false;

  Future<web.IDBDatabase?> _abrir() async {
    if (_db != null) return _db;
    if (_semBanco) return null;
    try {
      final pronto = Completer<web.IDBDatabase>();
      final pedido = web.window.indexedDB.open(_banco, 1);
      pedido.onupgradeneeded = ((web.Event _) {
        final db = pedido.result as web.IDBDatabase;
        if (!db.objectStoreNames.contains(_loja)) {
          db.createObjectStore(
              _loja, web.IDBObjectStoreParameters(keyPath: 'id'.toJS));
        }
      }).toJS;
      pedido.onsuccess = ((web.Event _) {
        if (!pronto.isCompleted) pronto.complete(pedido.result as web.IDBDatabase);
      }).toJS;
      pedido.onerror = ((web.Event _) {
        if (!pronto.isCompleted) pronto.completeError(StateError('IndexedDB recusou abrir'));
      }).toJS;
      pedido.onblocked = ((web.Event _) {
        if (!pronto.isCompleted) pronto.completeError(StateError('IndexedDB bloqueado'));
      }).toJS;
      _db = await pronto.future.timeout(_prazo);
      return _db;
    } catch (e) {
      debugPrint('Fila da frota sem IndexedDB, usando a memoria: $e');
      _semBanco = true;
      return null;
    }
  }

  Future<T> _pedido<T extends JSAny?>(web.IDBRequest pedido) {
    final pronto = Completer<T>();
    pedido.onsuccess = ((web.Event _) {
      if (!pronto.isCompleted) pronto.complete(pedido.result as T);
    }).toJS;
    pedido.onerror = ((web.Event _) {
      if (!pronto.isCompleted) pronto.completeError(StateError('IndexedDB falhou'));
    }).toJS;
    return pronto.future.timeout(_prazo);
  }

  @override
  Future<void> guardar(EnvioFrota envio) async {
    final db = await _abrir();
    if (db == null) return _reserva.guardar(envio);
    try {
      final registro = JSObject()
        ..setProperty('id'.toJS, envio.id.toJS)
        ..setProperty('rota'.toJS, envio.rota.toJS)
        ..setProperty('usuario'.toJS, envio.usuario.toJS)
        ..setProperty('criadoEm'.toJS, envio.criadoEm.toJS)
        ..setProperty('campos'.toJS, jsonEncode(envio.campos).toJS);
      final arquivos = JSObject();
      envio.arquivos.forEach((campo, bytes) {
        arquivos.setProperty(campo.toJS, bytes.toJS);
      });
      registro.setProperty('arquivos'.toJS, arquivos);
      final loja = db.transaction(_loja.toJS, 'readwrite').objectStore(_loja);
      await _pedido<JSAny?>(loja.put(registro));
    } catch (e) {
      debugPrint('Fila da frota: gravacao falhou, guardando na memoria: $e');
      await _reserva.guardar(envio);
    }
  }

  @override
  Future<List<EnvioFrota>> listar() async {
    final itens = await _reserva.listar();
    final db = await _abrir();
    if (db != null) {
      try {
        final loja = db.transaction(_loja.toJS, 'readonly').objectStore(_loja);
        final todos = await _pedido<JSArray<JSObject>>(loja.getAll());
        for (final registro in todos.toDart) {
          final envio = _ler(registro);
          if (envio != null) itens.add(envio);
        }
      } catch (e) {
        debugPrint('Fila da frota: leitura falhou: $e');
      }
    }
    itens.sort((a, b) => a.criadoEm.compareTo(b.criadoEm));
    return itens;
  }

  EnvioFrota? _ler(JSObject registro) {
    try {
      final arquivos = <String, Uint8List>{};
      final guardados = registro.getProperty<JSObject?>('arquivos'.toJS);
      if (guardados != null) {
        final nomes = (globalContext.getProperty<JSObject>('Object'.toJS))
            .callMethod<JSArray<JSString>>('keys'.toJS, guardados);
        for (final nome in nomes.toDart) {
          final bytes = guardados.getProperty<JSUint8Array?>(nome);
          if (bytes != null) arquivos[nome.toDart] = bytes.toDart;
        }
      }
      return EnvioFrota(
        id: registro.getProperty<JSString>('id'.toJS).toDart,
        rota: registro.getProperty<JSString>('rota'.toJS).toDart,
        usuario: registro.getProperty<JSString?>('usuario'.toJS)?.toDart ?? '',
        criadoEm:
            registro.getProperty<JSNumber?>('criadoEm'.toJS)?.toDartInt ?? 0,
        campos: Map<String, String>.from(jsonDecode(
            registro.getProperty<JSString>('campos'.toJS).toDart) as Map),
        arquivos: arquivos,
      );
    } catch (e) {
      debugPrint('Fila da frota: registro ilegivel ignorado: $e');
      return null;
    }
  }

  @override
  Future<void> remover(String id) async {
    await _reserva.remover(id);
    final db = await _abrir();
    if (db == null) return;
    try {
      final loja = db.transaction(_loja.toJS, 'readwrite').objectStore(_loja);
      await _pedido<JSAny?>(loja.delete(id.toJS));
    } catch (e) {
      debugPrint('Fila da frota: nao deu para remover $id: $e');
    }
  }
}
