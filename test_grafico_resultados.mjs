// test_grafico_resultados.mjs — la pantalla de resultados, comprobada por lo
// que REALMENTE dibuja: la geometria del anillo y el texto de la tarjeta de
// verificacion. Dos defectos encontrados el 2 y 3 de diciembre de 2026
// mirando la pantalla, no las cifras.
//
// POR QUE EXISTE. El 2 de diciembre de 2026, recorriendo la consulta de
// laboratorio con 26 votos reales de prueba (12 / 7 / 5 / 2) en el simulador
// de iPhone, el anillo aparecia con cada porcentaje escrito ENCIMA DEL SECTOR
// DE OTRA ALTERNATIVA: «46 %» sobre el sector azul marino -que es el 27 %-,
// «27 %» sobre el naranja -que es el 19 %- y «19 %» y «8 %» sobre el azul
// claro -que es el 46 %-. La leyenda de la derecha, que no depende de ningun
// angulo, decia los numeros correctos. Dos lecturas contradictorias de la
// misma votacion, en la misma tarjeta.
//
// La causa estaba en renderDonut: el arco llevaba un cuarto de vuelta de mas
// (`-(offset * circ - circ * 0.25)` sobre un trazo que el `rotate(-90)` ya
// habia girado), mientras la etiqueta se situaba contando desde las 12.
//
// NINGUNA PRUEBA ANTERIOR PODIA VERLO, porque todas comprobaban CIFRAS -que
// eran correctas- y ninguna comprobaba DONDE se dibujan. Por eso esta prueba
// no mira el texto: reconstruye el angulo real de cada sector a partir de su
// stroke-dashoffset, reconstruye el angulo real de cada etiqueta a partir de
// sus coordenadas x/y, y exige que el segundo caiga dentro del primero. Si
// alguien vuelve a desplazar uno sin el otro, esto se pone rojo aunque los
// numeros sigan siendo exactos.
//
// Ejecutar con: node test_grafico_resultados.mjs

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const PORTAL = path.join(AQUI, 'voter_portal.html');

const fallos = [];
let pasadas = 0;
function comprobar(cond, desc) {
  if (cond) pasadas++; else fallos.push(desc);
}

// ── Se extrae la funcion REAL del portal, no una copia ──────────────────────
const fuente = fs.readFileSync(PORTAL, 'utf8');
const inicio = fuente.indexOf('function renderDonut(');
if (inicio < 0) {
  console.log('FALLO: voter_portal.html ya no define renderDonut.');
  process.exit(1);
}
// Se recorta por llaves equilibradas: asi no depende de ningun formato.
let prof = 0, fin = -1;
for (let i = fuente.indexOf('{', inicio); i < fuente.length; i++) {
  if (fuente[i] === '{') prof++;
  else if (fuente[i] === '}') { prof--; if (prof === 0) { fin = i + 1; break; } }
}
const codigo = fuente.slice(inicio, fin);

// Unica dependencia externa de la funcion.
const esc = s => String(s).replace(/[&<>"']/g, c =>
  ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const renderDonut = new Function('esc', codigo + '; return renderDonut;')(esc);

// ── El caso medido: la consulta de laboratorio, 26 votos ────────────────────
const OPCIONES = ['Manana (8 a 14)', 'Tarde (14 a 20)',
                  'Jornada continua (8 a 20)', 'Fines de semana tambien'];
const RECUENTOS = {'Manana (8 a 14)': 12, 'Tarde (14 a 20)': 7,
                   'Jornada continua (8 a 20)': 5, 'Fines de semana tambien': 2};
const COLORES = ['#8ba7d4', '#1a2f5e', '#c07848', '#b498c8'];

function analizar(opts, counts, total, colors) {
  const html = renderDonut(opts, counts, total, colors);
  const size = 180, cx = size / 2, cy = size / 2;
  const r = size / 2 * 0.72;
  const circ = 2 * Math.PI * r;

  // Sectores: de stroke-dasharray/-dashoffset al angulo real en pantalla.
  // Con el rotate(-90) del propio marcado, el trazo empieza a las 12 y
  // avanza en sentido horario; el desplazamiento negativo lo adelanta.
  const sectores = [];
  const reSector = /stroke="(#[0-9a-f]{6})"[^>]*?stroke-dasharray="([\d.]+) ([\d.]+)"\s+stroke-dashoffset="(-?[\d.e-]+)"/gis;
  let m;
  while ((m = reSector.exec(html)) !== null) {
    const dash = parseFloat(m[2]), off = parseFloat(m[4]);
    sectores.push({
      color: m[1],
      inicio: ((-off / circ * 360) % 360 + 360) % 360,
      ancho: dash / circ * 360,
    });
  }

  // Etiquetas: de x/y al angulo real en pantalla, mismo origen (las 12).
  const etiquetas = [];
  const reEtiqueta = /<text x="([\d.-]+)" y="([\d.-]+)"[^>]*>(\d+) %<\/text>/g;
  while ((m = reEtiqueta.exec(html)) !== null) {
    const dx = parseFloat(m[1]) - cx, dy = parseFloat(m[2]) - cy;
    etiquetas.push({
      pct: parseInt(m[3], 10),
      angulo: ((Math.atan2(dx, -dy) * 180 / Math.PI) % 360 + 360) % 360,
      radio: Math.hypot(dx, dy),
    });
  }
  return { html, sectores, etiquetas, r };
}

const { html, sectores, etiquetas, r } = analizar(OPCIONES, RECUENTOS, 26, COLORES);

// ── 1. El anillo se dibuja entero y en proporcion ───────────────────────────
comprobar(sectores.length === 4, `se dibujan los 4 sectores (vistos ${sectores.length})`);
const suma = sectores.reduce((a, s) => a + s.ancho, 0);
comprobar(Math.abs(suma - 360) < 0.5,
  `los 4 sectores suman la vuelta completa (suman ${suma.toFixed(1)} grados)`);
const esperados = [12, 7, 5, 2].map(n => n / 26 * 360);
sectores.forEach((s, i) => comprobar(Math.abs(s.ancho - esperados[i]) < 0.5,
  `el sector ${i + 1} mide lo que vale su alternativa `
  + `(${s.ancho.toFixed(1)} grados frente a ${esperados[i].toFixed(1)})`));
// Encadenados: cada uno empieza donde acaba el anterior, sin huecos.
for (let i = 1; i < sectores.length; i++) {
  const fin = (sectores[i - 1].inicio + sectores[i - 1].ancho) % 360;
  const desfase = ((sectores[i].inicio - fin) % 360 + 360) % 360;
  comprobar(desfase < 0.5 || desfase > 359.5,
    `el sector ${i + 1} arranca donde termina el ${i} `
    + `(desfase de ${Math.min(desfase, 360 - desfase).toFixed(2)} grados)`);
}
comprobar(Math.abs(sectores[0].inicio) < 0.5 || Math.abs(sectores[0].inicio - 360) < 0.5,
  `el anillo arranca arriba, a las 12 (arranca en ${sectores[0].inicio.toFixed(1)} grados)`);

// ── 2. EL DEFECTO DE DICIEMBRE: cada etiqueta, sobre SU sector ──────────────
comprobar(etiquetas.length === 4,
  `se escriben los 4 porcentajes (vistos ${etiquetas.length})`);
const PORCENTAJES = [46, 27, 19, 8];
etiquetas.forEach((e, i) => {
  const s = sectores[i];
  const rel = ((e.angulo - s.inicio) % 360 + 360) % 360;   // cuanto ha avanzado dentro del sector
  comprobar(e.pct === PORCENTAJES[i],
    `la etiqueta ${i + 1} dice ${PORCENTAJES[i]} % (dice ${e.pct} %)`);
  comprobar(rel >= 0 && rel <= s.ancho,
    `el «${e.pct} %» cae DENTRO de su propio sector `
    + `(esta a ${rel.toFixed(1)} grados de un sector de ${s.ancho.toFixed(1)})`);
  comprobar(Math.abs(rel - s.ancho / 2) < 0.5,
    `el «${e.pct} %» va centrado en su sector `
    + `(a ${rel.toFixed(1)} grados, el centro esta en ${(s.ancho / 2).toFixed(1)})`);
  comprobar(Math.abs(e.radio - r) < 0.5,
    `el «${e.pct} %» se apoya sobre el trazo del anillo, no fuera ni en el hueco`);
});

// ── 3. La leyenda y el anillo cuentan lo mismo ──────────────────────────────
OPCIONES.forEach((opt, i) => comprobar(
  html.includes(`>${PORCENTAJES[i]}%<`),
  `la leyenda da ${PORCENTAJES[i]} % a «${opt}»`));
comprobar(html.includes('Votos registrados: 26'),
  'el pie declara los 26 votos contados');

// ── 4. Casos de borde, para que el arreglo no se rompa por otro lado ────────
const unico = analizar(['A', 'B'], {A: 3, B: 0}, 3, COLORES);
comprobar(Math.abs(unico.sectores[0].ancho - 360) < 0.5,
  'una alternativa con todos los votos ocupa el anillo entero');
comprobar(unico.etiquetas.length === 1 && unico.etiquetas[0].pct === 100,
  'y lleva un unico «100 %»');

// Un sector por debajo del 7 % no se rotula; los que si, siguen cuadrando.
const pequeno = analizar(['A', 'B', 'C'], {A: 95, B: 4, C: 1}, 100, COLORES);
comprobar(pequeno.sectores.length === 3, 'los sectores minusculos se dibujan igual');
comprobar(pequeno.etiquetas.length === 1,
  `solo se rotula lo que cabe (rotuladas ${pequeno.etiquetas.length})`);
const rel0 = ((pequeno.etiquetas[0].angulo - pequeno.sectores[0].inicio) % 360 + 360) % 360;
comprobar(Math.abs(rel0 - pequeno.sectores[0].ancho / 2) < 0.5,
  'la unica etiqueta sigue centrada en su sector');

// Sin votos no se inventa ningun grafico.
comprobar(!renderDonut(['A'], {A: 0}, 0, COLORES).includes('<svg'),
  'sin votos no se dibuja un anillo de ceros');

// ── 5. La otra cifra de la misma pantalla: el indice de legitimidad ────────
//
// VISTO EL MISMO DIA, al verificar un voto con su codigo en la consulta de
// laboratorio: la tarjeta decia «Indice de legitimidad de esta consulta —
// 0 %» en rojo, con la barra vacia, y justo debajo «0 de 0 votantes
// confirmaron...». El indice es confirmaciones_correctas / confirmaciones, y
// el servidor lo deja en 0.0 cuando no hay ninguna; una consulta recien
// cerrada en la que nadie ha pulsado todavia el boton salia con la peor nota
// posible. Aqui se ejecuta la funcion REAL del portal contra un servidor
// fingido, para comprobar que ya no afirma eso.
function extraer(nombre) {
  const i = fuente.indexOf(`async function ${nombre}(`);
  if (i < 0) throw new Error(`voter_portal.html ya no define ${nombre}`);
  let p = 0, f = -1;
  for (let k = fuente.indexOf('{', i); k < fuente.length; k++) {
    if (fuente[k] === '{') p++;
    else if (fuente[k] === '}') { p--; if (p === 0) { f = k + 1; break; } }
  }
  return fuente.slice(i, f);
}

async function verificar(respuesta) {
  const nodos = {
    'verify-code-input': {value: 'VER00001'},
    'verify-code-result': {innerHTML: ''},
  };
  const documento = {getElementById: id => nodos[id] || null};
  const traer = async () => ({ok: true, json: async () => respuesta});
  const fn = new Function('document', 'fetch', 'API', 'esc',
    extraer('verifyVoteCode') + '; return verifyVoteCode;')(documento, traer, '', esc);
  await fn(1);
  return nodos['verify-code-result'].innerHTML;
}

const sinConfirmar = await verificar({
  found: true, already_verified: true, your_vote: 'Manana (8 a 14)',
  legitimacy_score: 0.0, verifications_ok: 0, verifications_total: 0});
comprobar(sinConfirmar.includes('Manana (8 a 14)'),
  'la tarjeta sigue diciendo como se conto el voto');
comprobar(!/>0%</.test(sinConfirmar),
  'sin confirmaciones NO se afirma un indice de legitimidad del 0 %');
comprobar(!sinConfirmar.includes('0 de 0 votantes'),
  'sin confirmaciones no se muestra el «0 de 0 votantes»');
comprobar(/[Tt]odav(í|i)a no disponible/.test(sinConfirmar),
  'sin confirmaciones se dice que el indice aun no esta disponible');

const conConfirmaciones = await verificar({
  found: true, already_verified: true, your_vote: 'Tarde (14 a 20)',
  legitimacy_score: 92.3, verifications_ok: 12, verifications_total: 13});
comprobar(conConfirmaciones.includes('92.3%'),
  'con confirmaciones si se muestra el indice real');
comprobar(conConfirmaciones.includes('12 de 13 votantes'),
  'y se muestra de cuantos votantes sale');
comprobar(conConfirmaciones.includes('#16a34a'),
  'un indice del 92,3 % se pinta en verde, no en rojo');

const malo = await verificar({
  found: true, already_verified: true, your_vote: 'A',
  legitimacy_score: 20.0, verifications_ok: 1, verifications_total: 5});
comprobar(malo.includes('20%') && malo.includes('#dc2626'),
  'un indice realmente bajo (1 de 5) si se pinta en rojo');

console.log(`\n${pasadas} pasadas, ${fallos.length} fallidas`);
if (fallos.length) {
  console.log('\nFALLOS:');
  fallos.forEach(f => console.log('  - ' + f));
  process.exit(1);
}
process.exit(0);
