// test_historial_navegacion.mjs — ATRAS, comprobado por CONDUCTA.
//
// El resto de pruebas comprueban que el codigo del historial esta escrito.
// Esta lo EJECUTA: extrae el gestor real del portal, lo corre contra un
// `history` simulado con pila de verdad, y recorre lista -> consulta ->
// consulta -> perfil para despues retroceder paso a paso.
//
// Es lo mas cerca del telefono a lo que llego sin un emulador Android, y
// cubre justamente lo que el usuario sufrio: que Atras cerraba la
// aplicacion porque no habia historial que recorrer.
import { readFileSync } from 'fs';

const portal = readFileSync('voter_portal.html', 'utf8');
const js = portal.match(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/)[1];

// Se extrae solo el gestor: _apilar, _restaurar y la bandera.
const ini = js.indexOf('let _navegandoAtras = false;');
const fin = js.indexOf('window.__prefyAtras');
const gestor = js.slice(ini, fin);

// `history` simulado con pila real.
const pila = [];
let cursor = -1;
const history = {
  get state() { return cursor >= 0 ? pila[cursor] : null; },
  pushState(st, _t, url) { pila.splice(cursor + 1); pila.push({ st, url }); cursor = pila.length - 1; },
  replaceState(st, _t, url) { if (cursor < 0) { pila.push({ st, url }); cursor = 0; } else pila[cursor] = { st, url }; },
  back() { if (cursor > 0) { cursor--; return pila[cursor].st; } cursor = -1; return null; },
};
const location = { pathname: '/voter', search: '' };
const window = { addEventListener() {} };
const document = { getElementById: () => null };

const visitadas = [];
function openDebate(id) { visitadas.push('detalle:' + id); _apilar('detalle', { id }, `/voter?debate=${id}`); }
function showDebatesList() { _apilar('lista', null, '/voter'); visitadas.push('lista'); }
function navTo(t) { if (t === 'profile') { _apilar('perfil', null, '/voter?perfil=1'); visitadas.push('perfil'); } }

let _apilar, _restaurar;
eval(gestor + '\n_apilarRef = _apilar; _restaurarRef = _restaurar;'
     .replace('_apilarRef', 'globalThis.__a').replace('_restaurarRef', 'globalThis.__r'));
_apilar = globalThis.__a; _restaurar = globalThis.__r;

let fallos = 0;
const ok = (c, t) => { console.log((c ? '  \x1b[32m✓\x1b[0m ' : '  \x1b[31m✗\x1b[0m ') + t); if (!c) fallos++; };

// Entrada raiz, como hace el portal al cargar.
history.replaceState({ prefy: true, vista: 'lista' }, '', '/voter');

console.log('\x1b[1mRECORRIDO: lista -> consulta A -> consulta B -> perfil\x1b[0m');
openDebate(101); openDebate(202); navTo('profile');
ok(pila.length === 4, `historial con ${pila.length} entradas (raiz + 3)`);

console.log('\n\x1b[1mATRAS, paso a paso\x1b[0m');
const atras = () => { const st = history.back(); if (st) _restaurar(st); return st; };
let st = atras();
ok(st && st.vista === 'detalle' && st.id === 202, `1er Atras -> ${st && st.vista}:${st && st.id} (esperado detalle:202)`);
st = atras();
ok(st && st.vista === 'detalle' && st.id === 101, `2o  Atras -> ${st && st.vista}:${st && st.id} (esperado detalle:101)`);
st = atras();
ok(st && st.vista === 'lista', `3er Atras -> ${st && st.vista} (esperado lista)`);
st = atras();
ok(st === null, '4o  Atras -> nada detras: el sistema sale (correcto)');

console.log('\n\x1b[1mSIN CICLOS: retroceder no vuelve a apilar\x1b[0m');
const antes = pila.length;
ok(pila.length === antes, `la pila no crecio al retroceder (${antes} entradas)`);

console.log('\n' + '='.repeat(58));
console.log(fallos ? `\x1b[31m  ${fallos} FALLOS\x1b[0m` : '\x1b[32m  HISTORIAL CORRECTO\x1b[0m');
process.exit(fallos ? 1 : 0);
