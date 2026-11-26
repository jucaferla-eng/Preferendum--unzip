// Impide la regresion que cerraba Preferendum en Android al abrirla.
//
// El fallo real (traza capturada en emulador Android 14, vc17):
//   com.facebook.react.common.JavascriptException: Error: Invalid hook call.
//   at App (index.android.bundle)  ...  throwInvalidHookError / commitHookEffectListMount
//
// Causa: un useEffect anidado DENTRO del callback de otro useEffect. React
// cambia el despachador de hooks durante la fase de commit, asi que llamar a
// un hook desde un callback de efecto lanza una excepcion fatal y el proceso
// muere en el primer render. No es detectable leyendo texto: hay que mirar el
// arbol sintactico y comprobar de que funcion cuelga cada llamada a hook.
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname, extname } from 'node:path';
import { parse } from '@babel/parser';
import _traverse from '@babel/traverse';
const traverse = _traverse.default || _traverse;

const RAIZ = dirname(new URL(import.meta.url).pathname);
const OMITIR = new Set(['node_modules', '.git', 'ios', 'android', '.expo', 'dist', 'build']);

// Sin argumentos, revisa TODO archivo del proyecto que importe React: asi la
// proteccion cubre cualquier componente nuevo, no solo App.js.
function archivosDeComponentes(dir, acc = []) {
  for (const nombre of readdirSync(dir)) {
    if (OMITIR.has(nombre)) continue;
    const p = join(dir, nombre);
    let st;
    try { st = statSync(p); } catch { continue; }
    if (st.isDirectory()) { archivosDeComponentes(p, acc); continue; }
    if (!['.js', '.jsx', '.ts', '.tsx', '.mjs'].includes(extname(nombre))) continue;
    if (p.endsWith('test_hooks_app.mjs')) continue;
    let texto;
    try { texto = readFileSync(p, 'utf8'); } catch { continue; }
    if (/\bfrom\s+['"]react['"]/.test(texto) || /\brequire\(['"]react['"]\)/.test(texto)) acc.push(p);
  }
  return acc;
}

const rutas = process.argv.length > 2 ? process.argv.slice(2) : archivosDeComponentes(RAIZ);

if (rutas.length === 0) {
  console.error('FALLO: no se encontro ningun archivo que importe React.');
  console.error('La prueba no esta mirando lo que cree; revisa el recorrido de archivos.');
  process.exit(2);
}

const esNombreDeHook = (n) => /^use[A-Z]/.test(n);

const fallos = [];
let hooksVistos = 0;

for (const ruta of rutas) analizar(ruta);

function analizar(ruta) {
const fuente = readFileSync(ruta, 'utf8');

const arbol = parse(fuente, {
  sourceType: 'unambiguous',
  errorRecovery: true,
  plugins: ['jsx', ...(/\.tsx?$/.test(ruta) ? ['typescript'] : [])],
});

traverse(arbol, {
  CallExpression(camino) {
    const callee = camino.node.callee;
    const nombre = callee.type === 'Identifier' ? callee.name
                 : callee.type === 'MemberExpression' && callee.property.type === 'Identifier'
                   ? callee.property.name : null;
    if (!nombre || !esNombreDeHook(nombre)) return;

    // Recorrer hacia arriba las funciones que envuelven esta llamada hasta
    // llegar a la funcion-componente. Si hay alguna funcion intermedia, el
    // hook no esta en el cuerpo del componente.
    let f = camino.getFunctionParent();
    const intermedias = [];
    while (f) {
      const id = f.node.id && f.node.id.name;
      if (id && /^[A-Z]/.test(id)) break;          // es el componente
      intermedias.push(f);
      f = f.getFunctionParent();
    }
    if (!f) return;                                 // hook fuera de componente: otro asunto
    hooksVistos++;
    if (intermedias.length > 0) {
      fallos.push({
        archivo: ruta.replace(RAIZ + '/', ''),
        hook: nombre,
        linea: camino.node.loc.start.line,
        componente: f.node.id.name,
        profundidad: intermedias.length,
        envoltorio: intermedias[intermedias.length - 1].node.loc.start.line,
      });
    }
  },
});
}

if (hooksVistos === 0) {
  console.error(`FALLO: no se encontro ninguna llamada a hook en ${rutas.length} archivo(s).`);
  console.error('La prueba no esta mirando lo que cree; revisa el analisis.');
  process.exit(2);
}

if (fallos.length > 0) {
  console.error(`FALLO: ${fallos.length} hook(s) llamados fuera del cuerpo del componente.`);
  console.error('La aplicacion se cierra en el primer render con "Invalid hook call".');
  console.error('Afecta a Android y a iOS por igual: la excepcion la lanza el nucleo de');
  console.error('React, no el renderizador de una plataforma. NO publicar esta compilacion.');
  for (const f of fallos) {
    console.error(`  ${f.archivo}:${f.linea}: ${f.hook}() esta a ${f.profundidad} funcion(es) de ` +
                  `profundidad dentro de ${f.componente}, ` +
                  `envuelto por la funcion que empieza en la linea ${f.envoltorio}`);
  }
  process.exit(1);
}

console.log(`OK: los ${hooksVistos} hooks de ${rutas.length} archivo(s) se llaman ` +
            'directamente en el cuerpo de su componente ' +
            `(${rutas.map(r => r.replace(RAIZ + '/', '')).join(', ')}).`);
