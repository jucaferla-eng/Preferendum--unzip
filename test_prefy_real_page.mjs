// test_prefy_real_page.mjs — Prefy, sobre los BYTES REALES que sirve el servidor.
//
// POR QUE EXISTE. Los fallos que encontro el probador humano (boton de voz
// ausente, "explicar otra vez" muerto, Ayuda mostrando el texto de reserva)
// no los detecto ninguna prueba anterior porque todas miraban logica pura o
// un fixture SINTETICO, nunca los bytes que este servidor envia de verdad.
// Esa sigue siendo la tecnica: se pide la pagina por HTTP, se reescriben sus
// etiquetas de Prefy a URLs absolutas (para que carguen aunque la pagina se
// abra via file://), se le anade un guion conductor y se ejecuta en Chrome
// headless real.
//
// REAPUNTADA EL 2 DE DICIEMBRE DE 2026. Antes pedia /voter y esperaba el
// MOTOR ANTIGUO de Prefy (prefy.js, prefy-voice.js, prefy-content.js,
// prefy.css). Las dos cosas habian dejado de ser ciertas:
//
//   · Prefy se retiro del portal del votante por decision de producto. El
//     propio voter_portal.html lo dice en su linea 29: "Prefy ... is
//     INTENTIONALLY absent from this portal ... Prefy exists only on the
//     public Welcome/Landing screen (main.py's root `/` route)".
//   · El motor que se sirve hoy es el de VIDEO (prefy-video.css y
//     prefy-video.js). El antiguo permanece en el repositorio solo como
//     historia, sin que ninguna pagina lo cargue.
//
// Asi que la prueba fallaba 2 de 4 vigilando algo que se elimino a
// proposito. No se ha silenciado con una omision: se la ha reapuntado a lo
// que el producto es hoy, la raiz con el motor de video, conservando intacta
// la unica tecnica que detecta este tipo de fallos.
//
// Requiere el servidor local en http://127.0.0.1:8000.
// Ejecutar con: node test_prefy_real_page.mjs

import fs from 'fs';
import os from 'os';
import path from 'path';
import { execFileSync } from 'child_process';

const SERVER = 'http://127.0.0.1:8000';

// Sin servidor esta prueba no puede afirmar nada: lee la respuesta real.
// Se avisa y se sale sin fallar, porque un rojo aqui no diria nada del codigo.
try {
  const sonda = await fetch(SERVER + '/health', { signal: AbortSignal.timeout(2500) });
  if (!sonda.ok) throw new Error('salud ' + sonda.status);
} catch {
  console.log('OMITIDA: no hay servidor en ' + SERVER + '.');
  console.log('Esta prueba lee los bytes reales de la portada; sin servidor no hay nada que leer.');
  process.exit(0);
}

const fallos = [];
let pasadas = 0;
function comprobar(cond, desc) {
  if (cond) { pasadas++; } else { fallos.push(desc); }
}

// ── 1. Los bytes reales de la portada
const realHtml = await (await fetch(SERVER + '/')).text();
comprobar(realHtml.length > 1000, 'la portada devuelve HTML con contenido');

// ── 2. Las etiquetas de Prefy estan en la respuesta REAL
const reescrito = realHtml
  .replace('<link rel="stylesheet" href="/prefy-video.css">',
           `<link rel="stylesheet" href="${SERVER}/prefy-video.css">`)
  .replace('<script src="/prefy-video.js"></script>',
           `<script src="${SERVER}/prefy-video.js"></script>`);
comprobar(reescrito !== realHtml,
  'la reescritura de URLs cambio algo (prueba que las etiquetas de Prefy estan en la respuesta real)');
comprobar(reescrito.includes(`${SERVER}/prefy-video.js`),
  'el guion de Prefy quedo apuntando al servidor');
comprobar(reescrito.includes(`${SERVER}/prefy-video.css`),
  'los estilos de Prefy quedaron apuntando al servidor');

// ── 3. Los recursos que la pagina pide existen de verdad
for (const recurso of ['/prefy-video.js', '/prefy-video.css']) {
  const r = await fetch(SERVER + recurso);
  comprobar(r.ok, `${recurso} responde 200`);
  const cuerpo = await r.text();
  comprobar(cuerpo.length > 200, `${recurso} no llega vacio`);
}

// ── 4. La pagina real, ejecutada en Chrome headless
const CANDIDATOS = [
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Chromium.app/Contents/MacOS/Chromium',
  '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
];
const chrome = CANDIDATOS.find(p => fs.existsSync(p));
if (!chrome) {
  console.log('AVISO: no hay Chrome headless; se omite solo la parte de navegador.');
} else {
  const GUION = `
<script>
(function () {
  function informar(o) {
    var d = document.createElement('div');
    d.id = 'resultado-prueba';
    d.setAttribute('data-json', JSON.stringify(o));
    document.body.appendChild(d);
  }
  setTimeout(function () {
    try {
      var raiz = document.querySelector('.prefy-video-root');
      var burbuja = document.querySelector('.prefy-video-bubble');
      var panel = document.querySelector('.prefy-video-panel');
      informar({
        montado: !!raiz,
        burbuja: !!burbuja,
        panel: !!panel,
        // El posicionamiento vive en .prefy-video-root (position:fixed) y
        // la forma de la burbuja en .prefy-video-bubble (52px, redonda).
        // Mirar ambas cosas prueba que la hoja se aplico de verdad.
        raiz_fija: !!(raiz && getComputedStyle(raiz).position === 'fixed'),
        burbuja_redonda: !!(burbuja && getComputedStyle(burbuja).borderRadius === '50%'
                            && getComputedStyle(burbuja).width === '52px')
      });
    } catch (e) { informar({ error: String(e) }); }
  }, 1200);
})();
</script>
</body>`;
  const htmlFinal = reescrito.replace('</body>', GUION);
  const tmp = path.join(os.tmpdir(), 'prefy-portada-' + Date.now() + '.html');
  fs.writeFileSync(tmp, htmlFinal);
  let dom = '';
  try {
    dom = execFileSync(chrome, [
      '--headless=new', '--disable-gpu', '--no-sandbox', '--virtual-time-budget=4000',
      '--dump-dom', 'file://' + tmp,
    ], { encoding: 'utf8', timeout: 60000, stdio: ['ignore', 'pipe', 'ignore'] });
  } catch (e) {
    dom = (e.stdout || '').toString();
  } finally {
    try { fs.unlinkSync(tmp); } catch {}
  }

  const m = dom.match(/id="resultado-prueba" data-json="([^"]*)"/);
  comprobar(!!m, 'el guion conductor produjo un resultado (la pagina real cargo y se ejecuto)');
  if (m) {
    const txt = m[1].replace(/&quot;/g, '"').replace(/&#39;/g, "'")
      .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
    let r = {};
    try { r = JSON.parse(txt); } catch {}
    comprobar(r.montado === true, 'Prefy se monta en la portada (.prefy-video-root)');
    comprobar(r.burbuja === true, 'aparece la burbuja de Prefy (.prefy-video-bubble)');
    comprobar(r.panel === true, 'se construye el panel de Prefy (.prefy-video-panel)');
    comprobar(r.raiz_fija === true,
      'prefy-video.css se aplico: la raiz de Prefy esta en position:fixed');
    comprobar(r.burbuja_redonda === true,
      'prefy-video.css se aplico: la burbuja mide 52px y es redonda');
  }
}

console.log(`\n${pasadas} pasadas, ${fallos.length} fallidas`);
if (fallos.length) {
  console.log('\nFALLOS:');
  fallos.forEach(f => console.log('  - ' + f));
  process.exit(1);
}
process.exit(0);
