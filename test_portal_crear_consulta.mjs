// test_portal_crear_consulta.mjs — el portal de CREAR CONSULTA, por conducta.
//
// POR QUE EXISTE. El 3 de diciembre de 2026 JC describio esto: con la
// sesion abierta en Preferendum, entrar en CREAR CONSULTA volvia a pedir
// correo y contrasena. La mitad de esa causa estaba en el servidor y la
// otra mitad AQUI, en el navegador:
//
//   · este portal leia su token de 'pref_org_token' y el portal del
//     votante lo guardaba en 'pref_voter_token'. Dos llaves distintas en
//     el MISMO almacen del MISMO origen, asi que una sesion perfectamente
//     valida resultaba invisible;
//   · y la pantalla ataba el boton «+ Nueva Consulta» a tener el perfil
//     APROBADO, de modo que a un ciudadano -que no acredita nada ante
//     nadie- se le escondia la puerta y se le decia que su cuenta no
//     estaba acreditada.
//
// Y de paso aparecio un tercer defecto, vivo y silencioso:
// setCreatorType() pintaba dos botones que ya no existen en el documento,
// asi que lanzaba un TypeError en CADA llamada y todo lo que venia
// despues -mostrar u ocultar el nombre de la empresa, el anonimato por
// omision, el desplazamiento al formulario- no llegaba a ejecutarse.
//
// COMO SE COMPRUEBA. Ejecutando el guion REAL del portal en un contexto
// fingido -sin servidor y sin navegador-, no buscando cadenas de texto.
// Asi se detecta que una funcion lance, que es precisamente lo que
// ninguna prueba veia.
//
// Ejecutar con: node test_portal_crear_consulta.mjs

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const AQUI = path.dirname(fileURLToPath(import.meta.url));
const PORTAL = path.join(AQUI, 'preferendum_organizer.html');
const fuente = fs.readFileSync(PORTAL, 'utf8');

const fallos = [];
let pasadas = 0;
function comprobar(cond, desc) { if (cond) pasadas++; else fallos.push(desc); }

// ── Extraer una funcion REAL del portal, por llaves equilibradas ──────────
function extraer(firma) {
  const i = fuente.indexOf(firma);
  if (i < 0) throw new Error(`el portal ya no define: ${firma}`);
  let p = 0, fin = -1;
  for (let k = fuente.indexOf('{', i); k < fuente.length; k++) {
    if (fuente[k] === '{') p++;
    else if (fuente[k] === '}') { p--; if (p === 0) { fin = k + 1; break; } }
  }
  return fuente.slice(i, fin);
}

// ── 1. La sesion de Preferendum se reconoce ──────────────────────────────
const declaracion = fuente.slice(fuente.indexOf('let token ='),
                                 fuente.indexOf('let userName'));
comprobar(declaracion.includes('pref_voter_token'),
  'el portal mira tambien la sesion del portal del votante (pref_voter_token)');
comprobar(declaracion.includes('pref_org_token'),
  'y sigue respetando su propia sesion (pref_org_token), sin romper a nadie');

// Arranque: con token NO se pide credencial; sin token, si.
comprobar(/arrancar\s*\(\s*\)/.test(fuente) || fuente.includes('async function arrancar'),
  'el arranque valida la sesion antes de dar la pantalla por buena');
const arranque = extraer('(async function arrancar()');
comprobar(arranque.includes('_estadoOrganizador()'),
  'el arranque comprueba la sesion CONTRA EL SERVIDOR, no se la cree');
comprobar(arranque.includes("localStorage.removeItem('pref_org_token')"),
  'un token caducado cae al formulario en vez de dejar la pantalla a medias');

// ── 2. setCreatorType no puede lanzar ────────────────────────────────────
// EL DEFECTO VIVO: getElementById('btn-ciudadano') devuelve null porque ese
// boton ya no existe, y la linea siguiente lanzaba.
comprobar(!/id="btn-ciudadano"/.test(fuente),
  'btn-ciudadano efectivamente ya no existe en el documento (premisa del fallo)');

const nodos = {};
function nodoFalso(id) {
  // Solo existen los ids que el documento declara de verdad.
  if (!new RegExp(`id="${id}"`).test(fuente)) return null;
  if (!nodos[id]) nodos[id] = { id, value: '', style: {}, textContent: '', innerHTML: '' };
  return nodos[id];
}
const documentoFalso = { getElementById: nodoFalso };
const contexto = {
  document: documentoFalso,
  setAnonymous: () => { contexto.anonimoLlamado = true; },
  anonimoLlamado: false,
};

let lanzo = null;
try {
  const fn = new Function('document', 'setAnonymous',
    extraer('function setCreatorType(type)') + '; return setCreatorType;')(
      documentoFalso, contexto.setAnonymous);
  fn('citizen');
  fn('organization');
} catch (e) { lanzo = e; }
comprobar(lanzo === null,
  `setCreatorType no lanza con los botones ausentes (lanzo: ${lanzo && lanzo.message})`);
comprobar(nodos['c-creator-type'] && nodos['c-creator-type'].value === 'organization',
  'setCreatorType deja escrito el tipo elegido');
comprobar(contexto.anonimoLlamado === true,
  'el ciudadano sigue empezando en anonimo — el codigo que venia DESPUES del '
  + 'TypeError vuelve a ejecutarse');
comprobar(nodos['field-inst-name'] && nodos['field-inst-name'].style.display === '',
  'con empresa se muestra el nombre de la institucion');

// ── 3. El boton de crear ya no depende de estar acreditado ───────────────
const estado = extraer('function _mostrarEstadoAcreditacion(est)');
comprobar(estado.includes('can_create_consultations'),
  'el portal usa el permiso de consulta ciudadana para el boton');
comprobar(estado.includes('can_create_company_consultations'),
  'y el permiso EMPRESARIAL, que es otro, para lo de la empresa');
comprobar(estado.includes('puede_solicitar_cuenta_empresarial'),
  'distingue a quien todavia no ha pedido cuenta empresarial');

function pintar(est) {
  const vistos = {};
  const doc = { getElementById: id => {
    if (!vistos[id]) vistos[id] = { style: {}, innerHTML: '', textContent: '' };
    return vistos[id];
  } };
  const fn = new Function('document', 'estadoOrg', '_escaparHtml',
    extraer('function _mostrarEstadoAcreditacion(est)')
    + '; return _mostrarEstadoAcreditacion;')(doc, null, s => String(s || ''));
  fn(est);
  return vistos;
}

const ciudadano = pintar({
  status: 'approved', org_type: 'person', can_create_consultations: true,
  can_create_company_consultations: false,
  puede_solicitar_cuenta_empresarial: true, verifications: {},
});
comprobar(ciudadano['nueva-consulta-cta'].style.display !== 'none',
  'a un CIUDADANO se le ofrece crear consulta (antes se le escondia)');
comprobar(/ciudadanas ahora mismo/i.test(ciudadano['acred-estado'].innerHTML),
  'y se le dice que puede hacerlo ya');
comprobar(ciudadano['acred-subir-doc'].style.display === 'none',
  'a un ciudadano no se le pide documento de cargo');

const pendiente = pintar({
  status: 'pending', org_type: 'company', can_create_consultations: true,
  can_create_company_consultations: false,
  puede_solicitar_cuenta_empresarial: false,
  estado_solicitud_empresarial: 'pending', verifications: {},
  company_name: 'Horizonte SpA',
});
comprobar(pendiente['nueva-consulta-cta'].style.display !== 'none',
  'una empresa PENDIENTE conserva el boton: puede publicar como ciudadano');
comprobar(/pendiente de revisi/i.test(pendiente['acred-estado'].innerHTML),
  'y se le dice que su acreditacion esta en revision');
comprobar(pendiente['acred-subir-doc'].style.display === 'block',
  'a una organizacion sin acreditar si se le pide el documento de cargo');

const rechazada = pintar({
  status: 'rejected', org_type: 'company', can_create_consultations: true,
  can_create_company_consultations: false,
  puede_solicitar_cuenta_empresarial: false,
  estado_solicitud_empresarial: 'rejected',
  motivo_rechazo: 'El documento no acredita representacion',
  verifications: {},
});
comprobar(/rechazada/i.test(rechazada['acred-estado'].innerHTML),
  'un rechazo se dice, no se esconde');
comprobar(rechazada['acred-estado'].innerHTML.includes('no acredita representacion'),
  'y se dice el motivo, para que se pueda corregir');

const acreditada = pintar({
  status: 'approved', org_type: 'company', can_create_consultations: true,
  can_create_company_consultations: true,
  puede_solicitar_cuenta_empresarial: false,
  estado_solicitud_empresarial: 'approved', verifications: {},
  company_name: 'Horizonte SpA',
});
comprobar(/acreditada/i.test(acreditada['acred-estado'].innerHTML),
  'una empresa acreditada lo sabe');
comprobar(acreditada['acred-subir-doc'].style.display === 'none',
  'y ya no se le pide el documento');

// ── 4. La rama Empresa respeta la acreditacion ───────────────────────────
const elegir = extraer('async function chooseEmpresa()');
comprobar(elegir.includes('can_create_company_consultations'),
  'elegir Empresa consulta la acreditacion antes de abrir nada');
comprobar(elegir.includes('mostrarEstadoSolicitudEmpresarial'),
  'a quien ya la pidio se le muestra el estado, no el formulario otra vez');
comprobar(elegir.includes('_estadoOrganizador()'),
  'y se relee del servidor: el estado pudo cambiar con la pestaña abierta');

// Terminado el asistente ya no se promete una consulta empresarial que el
// servidor va a rechazar.
const seguir = extraer('function continueAsEmpresa()');
comprobar(seguir.includes('chooseCiudadano'),
  'tras solicitar la cuenta se ofrece la consulta CIUDADANA, no la empresarial');
comprobar(!seguir.includes("setCreatorType('organization')"),
  'ya no se abre el formulario empresarial recien enviada la solicitud');

// ── 5. Nada de esto escribe HTML sin escapar ─────────────────────────────
const sinEscapar = [...estado.matchAll(/\+\s*(est\.[a-zA-Z_]+)\s*\+/g)].map(m => m[1]);
comprobar(sinEscapar.length === 0,
  `campos del servidor concatenados al HTML sin escapar: ${sinEscapar.join(', ')}`);

console.log(`\n${pasadas} pasadas, ${fallos.length} fallidas`);
if (fallos.length) {
  console.log('\nFALLOS:');
  fallos.forEach(f => console.log('  - ' + f));
  process.exit(1);
}
process.exit(0);
