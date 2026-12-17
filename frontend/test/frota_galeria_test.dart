import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ponto_app/screens/frota/entrada_veiculo_screen.dart';

void main() {
  const veiculo = {'placa': 'PRE3B59', 'nome': 'S10', 'tipo': 's10'};

  Future<List<bool>> abrir(WidgetTester tester, Widget Function(
      Future<Uint8List?> Function({bool camera}) tirar) tela) async {
    tester.view.physicalSize = const Size(400, 1800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final pedidos = <bool>[];
    Future<Uint8List?> tirar({bool camera = true}) async {
      pedidos.add(camera);
      return null;
    }

    await tester.pumpWidget(MaterialApp(home: tela(tirar)));
    await tester.pump();
    return pedidos;
  }

  testWidgets('checklist: foto do painel pela camera ou pela galeria',
      (tester) async {
    final pedidos = await abrir(tester,
        (tirar) => ChecklistEntradaScreen(veiculo: veiculo, tirarFoto: tirar));
    await tester.tap(find.text('Foto do painel (km)'));
    await tester.tap(find.text('Escolher foto do celular'));
    await tester.pump();
    expect(pedidos, [true, false]);
  });

  testWidgets('km do fim do dia: camera ou galeria', (tester) async {
    final pedidos = await abrir(
        tester, (tirar) => KmSaidaScreen(veiculo: veiculo, tirarFoto: tirar));
    await tester.tap(find.text('Foto do painel (km)'));
    await tester.tap(find.text('Escolher foto do celular'));
    await tester.pump();
    expect(pedidos, [true, false]);
  });
}
