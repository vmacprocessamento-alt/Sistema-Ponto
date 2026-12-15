import 'package:firebase_core/firebase_core.dart' show FirebaseOptions;

class DefaultFirebaseOptions {
  /// Build de teste contra o emulador local do Firebase:
  /// flutter build web --dart-define=USE_FIREBASE_EMULATOR=true
  /// Projeto "demo-": o SDK nao consegue falar com nenhum Firebase real.
  static const bool useEmulator = bool.fromEnvironment('USE_FIREBASE_EMULATOR');

  static const FirebaseOptions emulator = FirebaseOptions(
    apiKey: 'demo-key',
    appId: '1:000000000000:web:0000000000000000000000',
    messagingSenderId: '000000000000',
    projectId: 'demo-ponto',
    // Sem bucket o FirebaseStorage.instance do ApiService quebra a abertura.
    storageBucket: 'demo-ponto.appspot.com',
  );

  /// O app e so web (desde 28/10/2026).
  static FirebaseOptions get currentPlatform => useEmulator ? emulator : web;

  /// Projeto do Firebase (15/12/2026): o padrao e o de PRODUCAO (ponto-vmac).
  /// O ambiente de testes troca pelo build, sem mexer no codigo:
  ///   flutter build web --dart-define=FIREBASE_PROJECT_ID=ponto-vmac-teste
  ///     --dart-define=FIREBASE_API_KEY=... --dart-define=FIREBASE_APP_ID=...
  /// (deploy/atualizar.sh le esses valores de frontend.env, ver
  /// docs/AMBIENTE_TESTE.md). Sem nenhum --dart-define o build sai igual ao
  /// de antes. O push usa a mesma configuracao em web/firebase-config.js.
  static const String _projectId = String.fromEnvironment(
      'FIREBASE_PROJECT_ID',
      defaultValue: 'ponto-vmac');
  static const bool _production = _projectId == 'ponto-vmac';

  static const FirebaseOptions web = FirebaseOptions(
    apiKey: String.fromEnvironment('FIREBASE_API_KEY',
        defaultValue: 'AIzaSyDtE1kvZ2tnXJxMFT6gugigjkn-GrKS15o'),
    authDomain: String.fromEnvironment('FIREBASE_AUTH_DOMAIN',
        defaultValue: '$_projectId.firebaseapp.com'),
    projectId: _projectId,
    storageBucket: String.fromEnvironment('FIREBASE_STORAGE_BUCKET',
        defaultValue: '$_projectId.firebasestorage.app'),
    messagingSenderId: String.fromEnvironment('FIREBASE_MESSAGING_SENDER_ID',
        defaultValue: '702496632234'),
    appId: String.fromEnvironment('FIREBASE_APP_ID',
        defaultValue: '1:702496632234:web:62af882302344f38734fd3'),
    // O Analytics e so do projeto de producao.
    measurementId: _production
        ? String.fromEnvironment('FIREBASE_MEASUREMENT_ID',
            defaultValue: 'G-QND51815P3')
        : null,
  );
}
