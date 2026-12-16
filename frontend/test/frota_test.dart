import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ponto_app/screens/frota/frota_base.dart';
import 'package:ponto_app/screens/frota/frota_gestao_screens.dart';
import 'package:ponto_app/services/frota_fila.dart';
import 'package:ponto_app/services/frota_service.dart';
import 'package:ponto_app/utils/frota.dart';

FrotaService _servico(MockClient cliente, FilaFrota fila) => FrotaService(
      cliente: cliente,
      fila: fila,
      cabecalhos: () async => {'Authorization': 'Bearer teste'},
      usuario: () => 'u1',
      base: 'http://backend',
    );

void main() {
  group('textos e numeros', () {
    test('milhar, reais e custo por km', () {
      expect(milhar(148230), '148.230');
      expect(milhar(950), '950');
      expect(reais(393.62), 'R\$ 393,62');
      expect(reais(18420), 'R\$ 18.420,00');
      expect(custoKm(1.04), 'R\$ 1,04/km');
      expect(custoKm(null), 'sem km');
    });

    test('km digitado', () {
      expect(lerKm('148.230'), 148230);
      expect(lerKm('148230 km'), 148230);
      expect(lerKm(''), isNull);
      expect(lerKm('0'), isNull);
      expect(lerKm('99999999'), isNull);
    });

    test('aviso de km estranho nao trava, so avisa', () {
      expect(avisoKm(148300, 148230), isNull);
      expect(avisoKm(148000, 148230), contains('menor'));
      expect(avisoKm(160000, 148230), contains('acima'));
      expect(avisoKm(5, null), isNull);
    });

    test('placa', () {
      expect(placaLimpa('pre-3b59'), 'PRE3B59');
      expect(placaValida('PRE3B59'), isTrue);
      expect(placaValida('OVN1505'), isTrue);
      expect(placaValida('PRE3B5'), isFalse);
    });

    test('datas, horas e valores digitados', () {
      expect(dataDigitada('16/12/2026'), '2026-12-16');
      expect(dataDigitada('1/2', hoje: DateTime(2027, 5, 5)), '2027-02-01');
      expect(dataDigitada('31/02/2026'), isNull);
      expect(dataDigitada('amanha'), isNull);
      expect(horaDigitada('14:30'), '14:30');
      expect(horaDigitada('8'), '08:00');
      expect(horaDigitada('14h30'), '14:30');
      expect(horaDigitada('25:00'), isNull);
      expect(numeroDigitado('1.234,56'), 1234.56);
      expect(numeroDigitado('393.62'), 393.62);
      expect(numeroDigitado('R\$ 50'), 50);
      expect(numeroDigitado(''), isNull);
    });
  });

  group('checklist da entrada', () {
    String? falta({
      bool? pneus = true,
      bool? dano = true,
      String km = '148230',
      bool painel = true,
      String obs = '',
      bool fotoProblema = false,
    }) =>
        faltaNoChecklist(
          pneusLuzesOk: pneus,
          semDanoBarulho: dano,
          kmDigitado: km,
          temFotoPainel: painel,
          observacao: obs,
          temFotoProblema: fotoProblema,
        );

    test('tudo certo pode enviar', () => expect(falta(), isNull));
    test('precisa das duas respostas',
        () => expect(falta(pneus: null), contains('duas perguntas')));
    test('precisa da foto do painel',
        () => expect(falta(painel: false), contains('foto do painel')));
    test('precisa do km', () => expect(falta(km: ''), contains('km')));
    test('problema pede observacao ou foto', () {
      expect(falta(dano: false), contains('errado'));
      expect(falta(dano: false, obs: 'barulho na roda'), isNull);
      expect(falta(pneus: false, fotoProblema: true), isNull);
    });
  });

  group('quem usa veiculo', () {
    test('todos os ativos, menos Yan, Caua e Rodrigo Rodrigues', () {
      expect(usaVeiculoDaFrota({'name': 'Paulo Silva'}), isTrue);
      expect(usaVeiculoDaFrota({'name': 'Yan Souza'}), isFalse);
      expect(usaVeiculoDaFrota({'name': 'Cauã Lima'}), isFalse);
      expect(usaVeiculoDaFrota({'name': ' RODRIGO  Rodrigues'}), isFalse);
      expect(usaVeiculoDaFrota({'name': 'Rodrigo Rodrigues Alcântara'}), isFalse);
      // Outro Rodrigo dirige.
      expect(usaVeiculoDaFrota({'name': 'Rodrigo Alves'}), isTrue);
      expect(usaVeiculoDaFrota({'name': 'Yanez Paz'}), isTrue);
    });

    test('o cadastro manda', () {
      expect(usaVeiculoDaFrota({'name': 'Yan', 'frota_motorista': true}), isTrue);
      expect(
          usaVeiculoDaFrota({'name': 'Paulo', 'frota_motorista': false}), isFalse);
      expect(usaVeiculoDaFrota({'name': 'Paulo', 'disabled': true}), isFalse);
      expect(usaVeiculoDaFrota(null), isFalse);
    });
  });

  group('fila do aparelho na tela', () {
    final minha = {
      'motorista': true,
      'pendencias': {'entrada': true, 'saida': false, 'quinzenal': true},
      'veiculos': [
        {'placa': 'PRE3B59', 'nome': 'S10', 'km_atual': 148000},
      ],
      'uso': null,
      'veiculo': null,
    };

    test('checklist feito sem internet nao e pedido de novo', () {
      final saida = aplicarFilaDaFrota(minha, const [
        EnvioFrota(
            id: 'a',
            rota: '/frota/entrada',
            campos: {'placa': 'PRE3B59', 'km': '148230', 'dia': '2026-12-15'}),
      ], '2026-12-15');
      expect(saida['pendencias']['entrada'], isFalse);
      expect(saida['pendencias']['saida'], isTrue);
      expect(saida['veiculo']['km_atual'], 148230);
      expect(saida['uso']['aguardando_envio'], isTrue);
      expect(saida['na_fila'], 1);
    });

    test('envio de outro dia nao esconde o pedido de hoje', () {
      final saida = aplicarFilaDaFrota(minha, const [
        EnvioFrota(
            id: 'a',
            rota: '/frota/entrada',
            campos: {'placa': 'PRE3B59', 'km': '1', 'dia': '2026-12-14'}),
      ], '2026-12-15');
      expect(saida['pendencias']['entrada'], isTrue);
    });

    test('as 5 fotos quinzenais na fila fecham a pendencia', () {
      final fila = [
        for (final (tipo, _) in fotosQuinzenais)
          EnvioFrota(
              id: tipo,
              rota: '/frota/fotos',
              campos: {'contexto': 'quinzenal', 'tipo': tipo}),
      ];
      expect(
          aplicarFilaDaFrota(minha, fila.sublist(0, 4), '2026-12-15')['pendencias']
              ['quinzenal'],
          isTrue);
      expect(
          aplicarFilaDaFrota(minha, fila, '2026-12-15')['pendencias']
              ['quinzenal'],
          isFalse);
    });

    test('sem fila, nada muda',
        () => expect(aplicarFilaDaFrota(minha, const [], '2026-12-15'), minha));
  });

  group('envio com fila offline', () {
    final foto = Uint8List.fromList([0xFF, 0xD8, 0xFF, 1, 2, 3]);

    test('com internet vai direto e nada fica na fila', () async {
      final fila = FilaFrotaMemoria();
      final pedidos = <http.BaseRequest>[];
      final servico = _servico(
          MockClient((pedido) async {
            pedidos.add(pedido);
            return http.Response(jsonEncode({'status': 'success'}), 200);
          }),
          fila);
      final resultado = await servico.enviar(
          rota: '/frota/entrada',
          campos: {'client_id': 'abc12345', 'placa': 'PRE3B59'},
          arquivos: {'foto': foto});
      expect(resultado.naFila, isFalse);
      expect(resultado.resposta['status'], 'success');
      expect(await fila.listar(), isEmpty);
      expect(pedidos.single.url.toString(), 'http://backend/frota/entrada');
      expect(pedidos.single.headers['Authorization'], 'Bearer teste');
    });

    test('sem internet guarda e sobe depois com o mesmo id', () async {
      final fila = FilaFrotaMemoria();
      var online = false;
      final corpos = <String>[];
      final servico = _servico(
          MockClient((pedido) async {
            if (!online) throw http.ClientException('sem rede');
            corpos.add(latin1.decode(pedido.bodyBytes));
            return http.Response('{}', 200);
          }),
          fila);
      final resultado = await servico.enviar(
          rota: '/frota/entrada',
          campos: {'client_id': 'abc12345', 'placa': 'PRE3B59'},
          arquivos: {'foto': foto});
      expect(resultado.naFila, isTrue);
      await servico.sincronizar();
      expect((await fila.listar()).single.id, 'abc12345');
      expect(servico.pendentes.value, 1);

      // O km do fim do dia entra atras da entrada, mesmo com rede.
      online = true;
      final saida = await servico.enviar(
          rota: '/frota/saida', campos: {'client_id': 'def67890', 'km': '10'});
      expect(saida.naFila, isTrue);
      await servico.sincronizar();
      expect(await fila.listar(), isEmpty);
      expect(servico.pendentes.value, 0);
      expect(corpos, hasLength(2));
      expect(corpos[0], contains('abc12345'));
      expect(corpos[1], contains('def67890'));
    });

    test('recusa do servidor aparece na hora e nao vai para a fila', () async {
      final fila = FilaFrotaMemoria();
      final servico = _servico(
          MockClient((_) async => http.Response(
              jsonEncode({'detail': 'O km não pode ser menor que o da entrada.'}),
              400,
              headers: {'content-type': 'application/json; charset=utf-8'})),
          fila);
      await expectLater(
          servico.enviar(
              rota: '/frota/saida', campos: {'client_id': 'abc12345', 'km': '1'}),
          throwsA(isA<FrotaRecusada>().having((e) => e.toString(), 'mensagem',
              contains('menor que o da entrada'))));
      expect(await fila.listar(), isEmpty);
    });

    test('envio recusado ao subir a fila sai dela e avisa', () async {
      final fila = FilaFrotaMemoria();
      await fila.guardar(const EnvioFrota(
          id: 'abc12345', rota: '/frota/saida', campos: {}, usuario: 'u1'));
      await fila.guardar(const EnvioFrota(
          id: 'outra', rota: '/frota/saida', campos: {}, usuario: 'u2'));
      final servico = _servico(
          MockClient((_) async =>
              http.Response(jsonEncode({'detail': 'Dia fechado.'}), 409)),
          fila);
      expect(await servico.sincronizar(), 0);
      expect(servico.recusado.value, contains('Dia fechado'));
      // A fila de outra conta no mesmo aparelho fica intacta.
      expect((await fila.listar()).single.usuario, 'u2');
    });

    test('servidor fora (500) mantem na fila', () async {
      final fila = FilaFrotaMemoria();
      final servico =
          _servico(MockClient((_) async => http.Response('erro', 502)), fila);
      final resultado = await servico
          .enviar(rota: '/frota/saida', campos: {'client_id': 'abc12345'});
      expect(resultado.naFila, isTrue);
      await servico.sincronizar();
      expect(await fila.listar(), hasLength(1));
    });
  });
}
