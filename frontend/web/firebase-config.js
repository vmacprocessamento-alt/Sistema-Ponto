/* Configuracao web do Firebase usada pelo service worker do push
 * (firebase-messaging-sw.js). O service worker nao enxerga os --dart-define
 * do build, entao a configuracao dele fica neste arquivo.
 *
 * Aqui esta a de PRODUCAO (ponto-vmac), a mesma de lib/firebase_options.dart.
 * No ambiente de testes, deploy/atualizar.sh regrava este arquivo no build
 * com os valores de frontend.env (docs/AMBIENTE_TESTE.md).
 */
self.FIREBASE_CONFIG = {
  apiKey: 'AIzaSyDtE1kvZ2tnXJxMFT6gugigjkn-GrKS15o',
  authDomain: 'ponto-vmac.firebaseapp.com',
  projectId: 'ponto-vmac',
  storageBucket: 'ponto-vmac.firebasestorage.app',
  messagingSenderId: '702496632234',
  appId: '1:702496632234:web:62af882302344f38734fd3',
};
