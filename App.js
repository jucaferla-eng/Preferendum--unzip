import { StatusBar } from 'expo-status-bar';
import { StyleSheet, ActivityIndicator, View, Text, AppState, Linking, NativeModules, Platform, BackHandler } from 'react-native';
// PUNTO 2 — EL SOLAPAMIENTO CON LA BARRA DE ESTADO, LA CAUSA REAL.
//
// `SafeAreaView` de 'react-native' SOLO aplica margenes en iOS: en Android
// es un View corriente. Por eso la cabecera del portal se dibujaba bajo el
// reloj y la bateria por mucho CSS que se pusiera — y ademas el WebView de
// Android no suele reportar env(safe-area-inset-*) distinto de cero, asi
// que la correccion en CSS sola tampoco bastaba.
//
// `react-native-safe-area-context` si funciona en Android y YA estaba en
// las dependencias: devuelve los insets REALES del sistema -barra de
// estado, muesca, camara perforada y franja de gestos- y el contenedor los
// aplica. Nada de valores fijos para un modelo concreto.
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { WebView } from 'react-native-webview';
import { useState, useRef, useEffect } from 'react';
import * as SecureStore from 'expo-secure-store';
import * as Notifications from 'expo-notifications';
import Constants from 'expo-constants';

const BG      = '#0a0d14';
const ACCENT  = '#2d6eff';
const APP_URL    = 'https://preferendum-unzip-d2zd.onrender.com/';
const APP_ORIGIN = 'https://preferendum-unzip-d2zd.onrender.com';

// COMPLETE INTERNATIONALIZATION REMEDIATION (Section 10), extended by
// LANGUAGE EXPANSION to 30 — the "brand" and "offline error" text is
// rendered by NATIVE React Native components OUTSIDE the WebView's DOM,
// so none of the web-based mechanisms (lang.js/Google Translate/
// UI_STRINGS) can reach it. This is the smallest safe native-side
// counterpart: a string table (matching lang.js's SUPPORTED_LANGUAGES
// exactly) plus a lightweight device-locale + persisted-preference
// resolver. No new native permissions and no new npm dependency
// (NativeModules is core react-native; expo-secure-store is already an
// existing project dependency, listed in app.json's plugins).
const SUPPORTED_LANGUAGES = [
  'es', 'en', 'pt', 'fr', 'de', 'it', 'ja', 'ko', 'zh', 'ar', 'ru', 'hi',
  'nl', 'pl', 'tr', 'id', 'vi', 'th', 'fil', 'bn', 'ur', 'fa', 'he',
  'sv', 'da', 'fi', 'el', 'cs', 'ro', 'uk',
];
const GLOBAL_FALLBACK_LANGUAGE = 'es';
const BRIDGED_LANG_KEY = 'pref_lang_bridged_from_webview';

const NATIVE_STRINGS = {
  es: { brand: 'Preferendum', offline: 'Sin conexión — verifica tu internet' },
  en: { brand: 'Preferendum', offline: 'No connection — check your internet' },
  pt: { brand: 'Preferendum', offline: 'Sem conexão — verifique sua internet' },
  fr: { brand: 'Preferendum', offline: 'Pas de connexion — vérifiez votre internet' },
  de: { brand: 'Preferendum', offline: 'Keine Verbindung — Internet prüfen' },
  it: { brand: 'Preferendum', offline: 'Nessuna connessione — verifica la tua rete' },
  ja: { brand: 'Preferendum', offline: '接続がありません — インターネットを確認してください' },
  ko: { brand: 'Preferendum', offline: '연결 없음 — 인터넷 연결을 확인하세요' },
  zh: { brand: 'Preferendum', offline: '无连接 — 请检查您的网络' },
  ar: { brand: 'Preferendum', offline: 'لا يوجد اتصال — تحقق من الإنترنت' },
  ru: { brand: 'Preferendum', offline: 'Нет соединения — проверьте интернет' },
  hi: { brand: 'Preferendum', offline: 'कोई कनेक्शन नहीं — अपना इंटरनेट जांचें' },
  nl: { brand: 'Preferendum', offline: 'Geen verbinding — controleer je internet' },
  pl: { brand: 'Preferendum', offline: 'Brak połączenia — sprawdź internet' },
  tr: { brand: 'Preferendum', offline: 'Bağlantı yok — internetinizi kontrol edin' },
  id: { brand: 'Preferendum', offline: 'Tidak ada koneksi — periksa internet Anda' },
  vi: { brand: 'Preferendum', offline: 'Không có kết nối — kiểm tra internet của bạn' },
  th: { brand: 'Preferendum', offline: 'ไม่มีการเชื่อมต่อ — โปรดตรวจสอบอินเทอร์เน็ตของคุณ' },
  fil: { brand: 'Preferendum', offline: 'Walang koneksyon — suriin ang iyong internet' },
  bn: { brand: 'Preferendum', offline: 'সংযোগ নেই — আপনার ইন্টারনেট পরীক্ষা করুন' },
  ur: { brand: 'Preferendum', offline: 'کوئی کنکشن نہیں — اپنا انٹرنیٹ چیک کریں' },
  fa: { brand: 'Preferendum', offline: 'اتصالی نیست — اینترنت خود را بررسی کنید' },
  he: { brand: 'Preferendum', offline: 'אין חיבור — בדוק את האינטרנט שלך' },
  sv: { brand: 'Preferendum', offline: 'Ingen anslutning — kontrollera din internetuppkoppling' },
  da: { brand: 'Preferendum', offline: 'Ingen forbindelse — tjek din internetforbindelse' },
  fi: { brand: 'Preferendum', offline: 'Ei yhteyttä — tarkista internet-yhteytesi' },
  el: { brand: 'Preferendum', offline: 'Δεν υπάρχει σύνδεση — έλεγξε το internet σου' },
  cs: { brand: 'Preferendum', offline: 'Žádné připojení — zkontrolujte internet' },
  ro: { brand: 'Preferendum', offline: 'Fără conexiune — verifică internetul' },
  uk: { brand: 'Preferendum', offline: "Немає з'єднання — перевірте інтернет" },
};

function normalizeLangTag(tag) {
  if (!tag) return '';
  // I18N FINAL HARDENING (Section 7) — verified on a real iOS Simulator
  // (`defaults read -g AppleLocale`) that AppleLocale returns underscore
  // form ("es_CL"), while AppleLanguages[0] returns hyphen/BCP-47 form
  // ("es-CL"). getDeviceLanguageTag() prefers AppleLocale, so splitting
  // on '-' alone silently failed to extract "es" from "es_CL" (returned
  // "es_cl" instead, which never matches SUPPORTED_LANGUAGES) — a real
  // bug this simulator check caught before it shipped. Split on either.
  const primary = String(tag).split(/[-_]/)[0].toLowerCase();
  return primary === 'zh' ? 'zh' : primary;
}

// Zero-new-dependency device locale read (iOS). Mirrors the same kind of
// signal navigator.language gives the web side, without expo-localization.
function getDeviceLanguageTag() {
  try {
    if (Platform.OS === 'ios') {
      const settings = NativeModules.SettingsManager && NativeModules.SettingsManager.settings;
      const raw = (settings && (settings.AppleLocale || (settings.AppleLanguages && settings.AppleLanguages[0]))) || '';
      return raw;
    }
    if (Platform.OS === 'android') {
      const raw = (NativeModules.I18nManager && NativeModules.I18nManager.localeIdentifier) || '';
      return raw;
    }
  } catch (e) { /* fall through to empty */ }
  return '';
}

// Same precedence shape as lang.js's resolveLanguage, scoped to what's
// available natively: a bridged explicit choice (persisted from a prior
// WebView session) beats device language, which beats the global
// fallback. There is no native "profile country" signal, so tier 3/4 are
// not applicable here -- the web resolver already covers those once the
// WebView itself has loaded.
function resolveNativeLanguage(bridgedLang, deviceTag) {
  const bridged = normalizeLangTag(bridgedLang);
  if (bridged && SUPPORTED_LANGUAGES.indexOf(bridged) !== -1) return bridged;
  const device = normalizeLangTag(deviceTag);
  if (device && SUPPORTED_LANGUAGES.indexOf(device) !== -1) return device;
  return GLOBAL_FALLBACK_LANGUAGE;
}

// CONSULTATION NOTIFICATIONS DESIGN — only ever called in response to the
// web page's OWN request_push_permission message, which it only sends
// right after the user has explicitly turned the setting on in their
// profile. Never requested on app open, never requested proactively —
// the OS permission prompt and the app's own consent are the same
// moment, not two separate asks.
async function _requestExpoPushTokenAndBridgeBack(webRef) {
  try {
    const { status: existing } = await Notifications.getPermissionsAsync();
    let finalStatus = existing;
    if (existing !== 'granted') {
      const { status } = await Notifications.requestPermissionsAsync();
      finalStatus = status;
    }
    if (finalStatus !== 'granted') return;  // user declined — email channel still works regardless
    const projectId = Constants.expoConfig?.extra?.eas?.projectId;
    const tokenResponse = await Notifications.getExpoPushTokenAsync(
      projectId ? { projectId } : undefined
    );
    const token = tokenResponse?.data;
    if (!token || !webRef.current) return;
    // Platform.OS is a NATIVE value — resolved here, before building the
    // string that gets injected INTO the WebView's own JS engine (which
    // has no react-native module access at all).
    const payload = JSON.stringify({ type: 'expo_push_token', token, platform: Platform.OS });
    webRef.current.injectJavaScript(`
      window.postMessage(${JSON.stringify(payload)}, '*');
      true;
    `);
  } catch (e) {
    // Best-effort — the email channel is the primary, always-working path;
    // a push-token failure here must never surface as an app error.
  }
}

export default function App() {
  const [ready, setReady] = useState(false);
  const [error, setError] = useState(false);
  const [nativeLang, setNativeLang] = useState(resolveNativeLanguage(null, getDeviceLanguageTag()));
  const webRef = useRef(null);
  // PUNTO 4 — el boton y el gesto Atras CERRABAN la aplicacion.
  //
  // La causa: no habia ningun manejador. Sin BackHandler, Android aplica
  // su comportamiento por omision -salir de la actividad-, aunque el
  // WebView tenga diez pantallas de historial detras. El portal navega
  // dentro de la misma pagina, asi que todo ese historial vive en el
  // WebView y Android no lo sabia.
  //
  // Aqui se le pregunta al WebView si puede retroceder y, si puede, se
  // retrocede y se consume el evento. Solo cuando ya no hay nada detras
  // se deja salir, que es el comportamiento normal del sistema en la
  // pantalla principal. No se pierde la sesion: el WebView no se recarga,
  // solo cambia de entrada del historial.
  const puedeRetroceder = useRef(false);

  useEffect(() => {
    // Pick up a language the user explicitly chose on a PRIOR WebView
    // session (bridged via onMessage below) -- coordinates with the
    // persisted web preference without requiring the WebView to be
    // loaded/online right now.
    SecureStore.getItemAsync(BRIDGED_LANG_KEY)
      .then(stored => {
        if (stored) setNativeLang(resolveNativeLanguage(stored, getDeviceLanguageTag()));
      })
      .catch(() => { /* SecureStore unavailable — device-locale resolution already applied */ });
  }, []);

  useEffect(() => {
    const sub = AppState.addEventListener('change', state => {
      if (state === 'active' && webRef.current) {
        // Only ping to keep the server awake — do NOT reload the page,
        // as that would reset the user's position in the voting flow.
        webRef.current.injectJavaScript(`
          fetch('${APP_URL}health').catch(()=>{});
          true;
        `);
      }
    });
    useEffect(() => {
    if (Platform.OS !== 'android') return;
    const atras = () => {
      // PUNTO 5 — el portal navega DENTRO de la misma pagina. Desde que
      // apila entradas con pushState, `canGoBack` se vuelve cierto y
      // goBack() retrocede de seccion sin recargar: la sesion no se toca.
      //
      // Antes se le pregunta al portal, por si hay una pantalla modal
      // abierta: cerrarla es lo que Atras debe hacer primero.
      if (webRef.current) {
        webRef.current.injectJavaScript(
          'window.__prefyAtras && window.__prefyAtras(); true;');
      }
      if (puedeRetroceder.current && webRef.current) {
        webRef.current.goBack();
        return true;      // consumido: NO se cierra la aplicacion
      }
      return false;       // nada detras: comportamiento normal del sistema
    };
    const sub = BackHandler.addEventListener('hardwareBackPress', atras);
    return () => sub.remove();
  }, []);

  return () => sub.remove();
  }, []);

  const strings = NATIVE_STRINGS[nativeLang] || NATIVE_STRINGS[GLOBAL_FALLBACK_LANGUAGE];

  return (
    <SafeAreaProvider>
    {/* Sin prop `edges`: los cuatro bordes son el comportamiento por
        omision. Se omite a proposito porque node_modules tiene la 4.8.2 y
        package.json declara la ~5.6.2 -que es la que instalara EAS-, y no
        puedo verificar aqui si el formato de `edges` cambio entre ambas.
        El valor por omision es identico a lo que se quiere y no depende de
        una API que no he podido comprobar. */}
    <SafeAreaView style={styles.container}>
      <StatusBar style="light" backgroundColor={BG} />

      {(!ready || error) && (
        <View style={styles.overlay}>
          <Text style={styles.brand}>{strings.brand}</Text>
          {!error
            ? <ActivityIndicator size="large" color={ACCENT} style={{ marginTop: 24 }} />
            : <Text style={styles.errorText}>{strings.offline}</Text>
          }
        </View>
      )}

      <WebView
        ref={webRef}
        style={[styles.webview, !ready && styles.hidden]}
        source={{ uri: APP_URL }}
        originWhitelist={['*']}
        javaScriptEnabled={true}
        domStorageEnabled={true}
        allowsInlineMediaPlayback={true}
        mediaPlaybackRequiresUserAction={false}
        mediaCapturePermissionGrantType="grant"
        allowsProtectedMedia={true}
        onShouldStartLoadWithRequest={(req) => {
          // External links (ads, blockchain explorer, etc.) open in Safari
          if (!req.url.includes(APP_ORIGIN)) {
            Linking.openURL(req.url).catch(() => {});
            return false;
          }
          return true;
        }}
        onPermissionRequest={(e) => e.nativeEvent.request.grant(e.nativeEvent.request.resources)}
        onNavigationStateChange={(nav) => { puedeRetroceder.current = !!nav.canGoBack; }}
        onLoadEnd={() => { setReady(true); setError(false); }}
        onError={() => setError(true)}
        onHttpError={(e) => {
          if (e.nativeEvent.statusCode >= 500) setError(true);
        }}
        onMessage={(e) => {
          // lang.js (web side) posts {type:'preferendum:langchange', lang}
          // whenever the user explicitly picks a language — persisted here
          // so the native shell's own chrome (this overlay) can match it
          // on the NEXT cold start, before the WebView has loaded.
          try {
            const msg = JSON.parse(e.nativeEvent.data);
            if (msg && msg.type === 'preferendum:langchange' && msg.lang) {
              setNativeLang(resolveNativeLanguage(msg.lang, getDeviceLanguageTag()));
              SecureStore.setItemAsync(BRIDGED_LANG_KEY, msg.lang).catch(() => {});
            }
            // CONSULTATION NOTIFICATIONS DESIGN — sent by voter_portal.html
            // immediately after the user turns the setting ON in their
            // profile (never before, never on app open).
            if (msg && msg.type === 'request_push_permission') {
              _requestExpoPushTokenAndBridgeBack(webRef);
            }
          } catch (err) { /* not our message shape — ignore */ }
        }}
      />
    </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: BG },
  webview:   { flex: 1, backgroundColor: BG },
  hidden:    { opacity: 0 },
  overlay: {
    ...StyleSheet.absoluteFillObject,
    backgroundColor: BG,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 10,
  },
  brand: {
    color: '#ffffff',
    fontSize: 32,
    fontWeight: '700',
    letterSpacing: 2,
  },
  errorText: {
    color: '#ff4444',
    fontSize: 14,
    marginTop: 20,
    textAlign: 'center',
  },
});
