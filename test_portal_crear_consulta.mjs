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

// ── 5. El asistente de EMPRESA, ejecutado de verdad ──────────────────────
// Los seis defectos que JC encontro el 6 de diciembre desde su telefono
// empezaban aqui: un formulario que no recogia lo que la acreditacion
// necesita. Se ejecuta el codigo real del asistente contra un documento
// fingido, igual que arriba.

const PASOS = extraer('function showEmpresaStep(step)');
['emp-cargo', 'emp-pais', 'emp-empresa-rut'].forEach(id => {
  comprobar(PASOS.includes(id), `el formulario pide ${id}`);
});
comprobar(/\.pdf[^"']*,[^"']*\.webp|accept="\.pdf/.test(PASOS),
  'el selector de archivo admite PDF');
comprobar(/10 MB/.test(PASOS),
  'se dice el tamano maximo ANTES de intentar subir 12 MB');

// El paso 2, campo por campo.
function pasarPaso2(valores, extra = {}) {
  const campos = {
    'emp-nombre': '', 'emp-rut': '', 'emp-cargo': '', 'emp-tel': '',
    'emp-empresa': '', 'emp-pais': 'CL', 'emp-empresa-rut': '',
    ...valores,
  };
  const err = { textContent: '', style: {} };
  let pasoMostrado = null;
  const doc = { getElementById: id => {
    if (id === 'emp-err2') return err;
    return { value: campos[id] === undefined ? '' : campos[id] };
  } };
  const datos = { consent: true, docSubido: true, ...extra };
  const fn = new Function('document', '_empresaData', 'showEmpresaStep', 'alert',
    extraer('function empresaNext(fromStep)') + '; return empresaNext;')(
      doc, datos, n => { pasoMostrado = n; }, () => {});
  fn(2);
  return { error: err.style.display === 'block' ? err.textContent : null,
           paso: pasoMostrado, datos };
}

const COMPLETO = {
  'emp-nombre': 'Ana Prueba', 'emp-rut': '12.345.678-5',
  'emp-cargo': 'gerenta general', 'emp-tel': '+56 9 1111 1111',
  'emp-empresa': 'Horizonte SpA', 'emp-pais': 'CL',
  'emp-empresa-rut': '76.123.456-K',
};

const bien = pasarPaso2(COMPLETO);
comprobar(bien.error === null && bien.paso === 3,
  `el formulario completo avanza (error: ${bien.error})`);
comprobar(bien.datos.cargo === 'gerenta general'
  && bien.datos.pais === 'CL'
  && bien.datos.empresaRut === '76.123.456-K',
  'y recoge cargo, pais y numero tributario — sin ellos no se puede aprobar');

// Un mensaje por campo: el anterior era el mismo para cualquier hueco.
const HUECOS = [
  ['emp-cargo',       /cargo/i],
  ['emp-empresa-rut', /tributario/i],
  ['emp-empresa',     /razón social/i],
  ['emp-nombre',      /nombre/i],
];
HUECOS.forEach(([campo, esperado]) => {
  const r = pasarPaso2({ ...COMPLETO, [campo]: '' });
  comprobar(r.paso === null, `sin ${campo} no se avanza`);
  comprobar(esperado.test(r.error || ''),
    `el mensaje nombra lo que falta en ${campo} (dijo: ${r.error})`);
});

// Dos huecos, dos nombres: no se oculta uno tras otro.
const dos = pasarPaso2({ ...COMPLETO, 'emp-cargo': '', 'emp-empresa-rut': '' });
comprobar(/cargo/i.test(dos.error) && /tributario/i.test(dos.error),
  `con dos huecos se nombran los dos (dijo: ${dos.error})`);

// El RUT de la persona NO es el de la empresa. Era el error mas probable
// del formulario viejo, que ademas lo aceptaba y lo guardaba.
const mismo = pasarPaso2({ ...COMPLETO, 'emp-empresa-rut': '12345678-5' });
comprobar(mismo.paso === null && /no el de la persona/i.test(mismo.error || ''),
  `el RUT propio no pasa por el de la empresa (dijo: ${mismo.error})`);

// Y el documento: sin adjuntar no se avanza, y se dice cual sirve.
const sinDoc = pasarPaso2(COMPLETO, { docSubido: false });
comprobar(sinDoc.paso === null && /documento/i.test(sinDoc.error || ''),
  `sin documento adjunto no se avanza (dijo: ${sinDoc.error})`);

// ── 6. La subida del documento va a la ruta que lo ALMACENA ──────────────
// Subia a /upload/image: solo imagenes —asi que el PDF que la propia
// pantalla ofrecia moria— y comprimido a 800 px. Y el enlace resultante
// viajaba en un campo que el servidor no leia, de modo que el documento se
// perdia incluso cuando la subida funcionaba.
async function subir(respuesta) {
  const visto = { url: null, opciones: null };
  const nodos = { 'doc-label': { textContent: '' },
                  'doc-icon': { textContent: '' } };
  const doc = { getElementById: id => nodos[id] };
  const datos = { docSubido: false };
  const entrada = { files: [{ name: 'poder.pdf', size: 1024 }], value: 'x' };
  const fetchFalso = async (url, opciones) => {
    visto.url = url; visto.opciones = opciones;
    if (respuesta instanceof Error) throw respuesta;
    return { ok: respuesta.ok, status: respuesta.status,
             json: async () => respuesta.cuerpo };
  };
  const fn = new Function('document', '_empresaData', 'fetch', 'API', 'token',
    'FormData',
    extraer('async function uploadEmpresaDoc(fileInput)')
    + '; return uploadEmpresaDoc;')(
      doc, datos, fetchFalso, 'https://servidor.invalid', 'TOKEN-DE-SESION',
      class { append() {} });
  await fn(entrada);
  return { visto, nodos, datos, entrada };
}

const ok = await subir({ ok: true, status: 200,
                         cuerpo: { ok: true, tipo: 'PDF', bytes: 204800 } });
comprobar(/\/organizer\/upload-cargo-doc$/.test(ok.visto.url),
  `sube a la ruta que lo almacena (fue a: ${ok.visto.url})`);
comprobar(!/upload\/image/.test(ok.visto.url),
  'ya no sube a la ruta de imagenes, que rechaza los PDF');
comprobar(ok.visto.opciones.headers.Authorization === 'Bearer TOKEN-DE-SESION',
  'va con la sesion: la ruta exige saber de quien es el documento');
comprobar(ok.visto.opciones.headers['Content-Type'] === undefined,
  'no fija Content-Type a mano — eso rompe el limite del multipart');
comprobar(ok.datos.docSubido === true,
  'deja constancia de que el documento quedo adjuntado');
comprobar(/adjuntado/i.test(ok.nodos['doc-label'].textContent)
  && /200 KB/.test(ok.nodos['doc-label'].textContent),
  `y dice que se adjunto y cuanto pesa (dijo: ${ok.nodos['doc-label'].textContent})`);

// El motivo REAL del servidor, no «Error al subir».
const malo = await subir({ ok: false, status: 400,
  cuerpo: { detail: 'El documento pesa 12.4 MB y el máximo son 10 MB.' } });
comprobar(/12\.4 MB/.test(malo.nodos['doc-label'].textContent),
  `se muestra el motivo que da el servidor (dijo: ${malo.nodos['doc-label'].textContent})`);
comprobar(malo.datos.docSubido === false,
  'un fallo no se cuenta como documento adjuntado');

const caido = await subir(new Error('network'));
comprobar(/red/i.test(caido.nodos['doc-label'].textContent),
  `un fallo de red se distingue de uno del documento (dijo: ${caido.nodos['doc-label'].textContent})`);
comprobar(caido.datos.docSubido === false,
  'y tampoco cuenta como adjuntado');

// ── 7. El envio final: el superior es OPCIONAL y el error se ve ──────────
// La pantalla dice «dejalo en blanco si representas legalmente a la
// organizacion» y el boton respondia «Ingresa un correo de jefe valido».
// Y la respuesta no se miraba: un 400 pintaba «Solicitud enviada ✅».
async function enviar(bossEmail, respuesta) {
  const err = { textContent: '', style: {} };
  const nodos = {
    'emp-boss-email': { value: bossEmail },
    'emp-err3': err,
    'btn-enviar-solicitud': { disabled: false, textContent: '' },
    'empresa-step-indicator': { textContent: '' },
    'empresa-back-btn': { style: {} },
    'empresa-step-body': { innerHTML: '' },
  };
  let cuerpoEnviado = null;
  const fetchFalso = async (url, opciones) => {
    cuerpoEnviado = JSON.parse(opciones.body);
    if (respuesta instanceof Error) throw respuesta;
    return { ok: respuesta.ok, status: respuesta.status,
             json: async () => respuesta.cuerpo };
  };
  const fn = new Function('document', '_empresaData', 'fetch', 'API', 'token',
    '_updateStepBars', '_estadoOrganizador', '_mostrarEstadoAcreditacion',
    '_escaparHtml',
    extraer('async function submitEmpresaVerify()')
    + '; return submitEmpresaVerify;')(
      { getElementById: id => nodos[id] },
      { consent: true, docSubido: true, nombre: 'Ana', rut: '1-9',
        cargo: 'gerenta', telefono: '+56', empresa: 'Horizonte SpA',
        pais: 'CL', empresaRut: '76.123.456-K', bossEmail: '' },
      fetchFalso, 'https://servidor.invalid', 'TOKEN', () => {},
      async () => ({}), () => {}, t => String(t || ''));
  await fn();
  return { err, nodos, cuerpoEnviado };
}

const sinJefe = await enviar('', { ok: true, status: 200, cuerpo: {
  ok: true, message: 'Solicitud enviada. Preferendum revisará la acreditación.' } });
comprobar(sinJefe.cuerpoEnviado !== null,
  'sin superior la solicitud SE ENVIA — el representante legal no tiene jefe');
// Si no se envio nada, lo anterior ya lo dijo: aqui se usa un objeto vacio
// para que la suite INFORME del fallo en vez de reventar con un TypeError.
const enviado = sinJefe.cuerpoEnviado || {};
comprobar(enviado.boss_email === '',
  'y se manda el campo vacio, no uno inventado');
['cargo', 'country', 'company_rut'].forEach(c => {
  comprobar(enviado[c] !== undefined && enviado[c] !== '',
    `se envia ${c}, que es lo que la acreditacion necesita`);
});
comprobar(enviado.document_url === undefined,
  'ya no se manda el campo que el servidor no lee');
comprobar(/revisará la acreditación/.test(sinJefe.nodos['empresa-step-body'].innerHTML),
  'y la pantalla final dice lo que dice el servidor, no un correo al jefe que nadie recibira');

const jefeMalo = await enviar('mi jefe', { ok: true, status: 200, cuerpo: { ok: true } });
comprobar(jefeMalo.cuerpoEnviado === null
  && /no parece un correo/i.test(jefeMalo.err.textContent),
  `un correo mal escrito se dice sin enviar nada (dijo: ${jefeMalo.err.textContent})`);
comprobar(/en blanco/i.test(jefeMalo.err.textContent),
  'y se le dice que puede dejarlo en blanco');

const rechazado = await enviar('', { ok: false, status: 400, cuerpo: {
  detail: 'Falta el número tributario de la organización.' } });
comprobar(/número tributario/.test(rechazado.err.textContent),
  `un rechazo del servidor se VE (dijo: ${rechazado.err.textContent})`);
comprobar(!/Solicitud enviada/.test(rechazado.nodos['empresa-step-body'].innerHTML),
  'y NO se pinta «Solicitud enviada» sobre una solicitud que no se envio');
comprobar(rechazado.nodos['btn-enviar-solicitud'].disabled === false,
  'el boton se vuelve a habilitar para corregir e intentarlo otra vez');

const sinRed = await enviar('', new Error('network'));
comprobar(/conexión/i.test(sinRed.err.textContent),
  `un fallo de red se dice (dijo: ${sinRed.err.textContent})`);

// ── 8. Nada de esto escribe HTML sin escapar ─────────────────────────────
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
