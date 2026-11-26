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
import { readFileSync } from 'node:fs';
import { parse } from '@babel/parser';
import _traverse from '@babel/traverse';
const traverse = _traverse.default || _traverse;

const ruta = process.argv[2] || new URL('./App.js', import.meta.url).pathname;
const fuente = readFileSync(ruta, 'utf8');

const arbol = parse(fuente, {
  sourceType: 'module',
  plugins: ['jsx'],
});

const esNombreDeHook = (n) => /^use[A-Z]/.test(n);

// Nombre de la funcion-componente que contiene un nodo, o null.
function componenteContenedor(camino) {
  const f = camino.getFunctionParent();
  if (!f) return null;
  const id = f.node.id && f.node.id.name;
  if (id && /^[A-Z]/.test(id)) return { camino: f, nombre: id };
  return null;
}

const fallos = [];
let hooksVistos = 0;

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
        hook: nombre,
        linea: camino.node.loc.start.line,
        componente: f.node.id.name,
        profundidad: intermedias.length,
        envoltorio: intermedias[intermedias.length - 1].node.loc.start.line,
      });
    }
  },
});

if (hooksVistos === 0) {
  console.error(`FALLO: no se encontro ninguna llamada a hook en ${ruta}.`);
  console.error('La prueba no esta mirando lo que cree; revisa el analisis.');
  process.exit(2);
}

if (fallos.length > 0) {
  console.error(`FALLO: ${fallos.length} hook(s) llamados fuera del cuerpo del componente.`);
  console.error('Android cierra la aplicacion en el primer render con "Invalid hook call".');
  for (const f of fallos) {
    console.error(`  linea ${f.linea}: ${f.hook}() esta a ${f.profundidad} funcion(es) de ` +
                  `profundidad dentro de ${f.componente}, ` +
                  `envuelto por la funcion que empieza en la linea ${f.envoltorio}`);
  }
  process.exit(1);
}

console.log(`OK: los ${hooksVistos} hooks de ${ruta.split('/').pop()} se llaman ` +
            'directamente en el cuerpo de su componente.');
