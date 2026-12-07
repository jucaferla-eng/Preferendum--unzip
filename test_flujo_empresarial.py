"""test_flujo_empresarial.py — el recorrido de CREAR CONSULTA → Empresa, completo.

POR QUE EXISTE. El 6 de diciembre de 2026 JC recorrió el flujo empresarial
desde su propio teléfono, con el despliegue de diciembre ya en producción, y
encontró seis cosas. No eran seis fallos independientes: eran un formulario
que no recogía lo que la acreditación necesita, y todo lo que se rompe
después río abajo.

  1. el formulario pedía nombre, RUT, empresa y documento —y faltaba lo
     único con lo que una empresa se identifica: su país y su número
     tributario, además del cargo real de quien solicita—;
  2. adjuntar el documento daba error. Iba a /upload/image, que rechaza todo
     lo que no sea imagen y comprime a 800 px; y el enlace resultante
     viajaba en un campo que el servidor NO LEÍA, así que incluso cuando la
     subida funcionaba el documento se perdía;
  3. el correo al superior le pedía autorizar a «12.345.678-9» como cargo:
     se mandaba el RUT del solicitante en el hueco del puesto de trabajo;
  4. pulsar «Autorizar» en el correo devolvía un JSON con el token dentro,
     en vez de una pantalla;
  5. y en la administración la solicitud figuraba SIN EMPRESA IDENTIFICADA,
     de modo que no se podía aprobar. Ésta es la consecuencia del 1: sin
     país ni número tributario el perfil nunca se vincula a una empresa;
  6. los mensajes de error eran telegramas.

Lo que NO cambia, y aquí se fija: las siete guardas de la autorización del
superior y, sobre todo, que un solicitante no pueda aprobar su propia
acreditación —ni por la vía del superior, ni por el panel—.

Ejecutar con: python test_flujo_empresarial.py
"""
import base64
import io
import os
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta

_TMP = tempfile.mkdtemp(prefix='prefy_flujo_emp_')
os.environ['DATABASE_URL'] = f'sqlite:///{os.path.join(_TMP, "flujo.db")}'
os.environ.setdefault('ADMIN_SECRET', 'solo-pruebas-flujo')
os.environ.setdefault('JWT_SECRET', 'solo-pruebas-flujo')
os.environ.setdefault('SCHEDULER_DISABLED', '1')
os.environ.pop('ADMIN_SECRET_CANARY', None)

import main                                      # noqa: E402
from fastapi.testclient import TestClient        # noqa: E402

ADMIN = os.environ['ADMIN_SECRET']
PORTAL = open('preferendum_organizer.html', encoding='utf-8').read()


def _uniq(p=''):
    return f'{p}{uuid.uuid4().hex[:10]}'


def _sin_comentarios(js):
    """El guion del portal, sin sus comentarios.

    Importa porque varias de estas comprobaciones dicen «esto YA NO debe
    aparecer», y los comentarios explican precisamente lo que fallaba
    —nombran la ruta equivocada y el mensaje viejo—. Comprobar sobre el
    texto en bruto daba por roto lo que estaba arreglado y documentado.
    """
    return '\n'.join(l.split('//')[0] if l.strip().startswith('//') else l
                     for l in js.split('\n'))


def _trozo(desde, hasta):
    i = PORTAL.index(desde)
    return _sin_comentarios(PORTAL[i:PORTAL.index(hasta, i)])


def _ip():
    # Cada petición desde una IP distinta: el escudo de seguridad responde a
    # una IP bloqueada con 200 y datos inventados, así que reutilizar la IP
    # falsifica los resultados en vez de hacerlos fallar.
    _ip.n = getattr(_ip, 'n', 0) + 1
    return {'X-Forwarded-For': f'198.51.100.{_ip.n % 250 + 1}'}


def _rut():
    import random
    n = random.randint(5_000_000, 24_999_999)
    s, m = 0, 2
    for d in reversed(str(n)):
        s += int(d) * m
        m = 3 if m == 7 else m + 1
    r = 11 - (s % 11)
    return f"{n}-{ {11: '0', 10: 'K'}.get(r, str(r)) }".replace(' ', '')


def _rut_empresa():
    """RUT de persona jurídica: el mismo dígito verificador, otro rango."""
    import random
    n = random.randint(76_000_000, 77_999_999)
    s, m = 0, 2
    for d in reversed(str(n)):
        s += int(d) * m
        m = 3 if m == 7 else m + 1
    r = 11 - (s % 11)
    return f"{n}-{ {11: '0', 10: 'K'}.get(r, str(r)) }".replace(' ', '')


# Un PNG de verdad, de un píxel. Hace falta un archivo real para que la
# comprobación de tipo no sea una formalidad.
_PNG = base64.b64decode(
    b'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAF'
    b'/gL+AQAAAABJRU5ErkJggg==')
_PDF = (b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n'
        b'trailer<</Root 1 0 R>>\n%%EOF\n')


class Base(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        main.Base.metadata.create_all(bind=main.engine)
        cls.client = TestClient(main.app)

    def setUp(self):
        self.db = main.SessionLocal()
        self._lista_previa = os.environ.get('PREFY_ADMIN_ACCOUNTS')

    def tearDown(self):
        if self._lista_previa is None:
            os.environ.pop('PREFY_ADMIN_ACCOUNTS', None)
        else:
            os.environ['PREFY_ADMIN_ACCOUNTS'] = self._lista_previa
        self.db.close()

    # ── gente ────────────────────────────────────────────────────────
    def ciudadano(self, selfie=False):
        """Una cuenta como la de JC: registrada por el portal del votante.

        Es el punto de partida real del flujo —nadie llega a CREAR CONSULTA
        sin haberse registrado antes como votante—.
        """
        correo = f'{_uniq("p.")}@example.invalid'
        r = self.client.post('/voter/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'country': 'CL',
            'phone': '+56933337777', 'national_id': _rut(), 'gender': 'otro',
            'dob': '1988-01-01', 'commune': 'Santiago',
            'profession': 'ingeniero', 'cargo': 'otro', 'lang': 'es'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        d = r.json()
        if selfie:
            u = self.db.query(main.User).filter(
                main.User.id == d['user']['id']).first()
            u.selfie_verified = True
            self.db.commit()
        return correo, d['token'], d['user']['id']

    def cab(self, token=None, extra=None):
        c = _ip()
        if token:
            c['Authorization'] = f'Bearer {token}'
        if extra:
            c.update(extra)
        return c

    def admin_cab(self):
        return self.cab(None, {'X-Admin-Secret': ADMIN})

    # ── el formulario del asistente, bien rellenado ──────────────────
    def solicitud(self, **cambios):
        cuerpo = {
            'full_name':    'Persona Prueba',
            'rut':          _rut(),
            'cargo':        'gerente general',
            'phone':        '+56933337777',
            'company_name': 'Horizonte ' + _uniq(),
            'country':      'CL',
            'company_rut':  _rut_empresa(),
            'company_web':  'https://horizonte.example',
            'boss_email':   '',
            'consent':      True,
        }
        cuerpo.update(cambios)
        return cuerpo

    def consulta(self, **cambios):
        """Un cuerpo de consulta COMPLETO.

        FastAPI valida el cuerpo antes de llegar a la autorización, así que
        un cuerpo incompleto responde 422 y una prueba que acepte 422 pasa
        sin haber comprobado el permiso. Mandarlo completo es la diferencia
        entre comprobar la guarda y creer que se comprobó.
        """
        cuerpo = {
            'title':        'Consulta de prueba',
            'context':      'Prueba de laboratorio',
            'options':      ['Sí', 'No'],
            'creator_type': 'company',
            'inst_name':    'Horizonte SpA',
            'closes_at':    (datetime.utcnow() + timedelta(days=30)
                             ).strftime('%Y-%m-%dT23:59:59'),
        }
        cuerpo.update(cambios)
        return cuerpo

    def perfil(self, uid):
        self.db.expire_all()
        return self.db.query(main.OrganizerProfile).filter(
            main.OrganizerProfile.user_id == uid).first()


# ══════════════════════════════════════════════════════════════════════
# A. EL FORMULARIO PIDE LO QUE LA ACREDITACIÓN NECESITA  (defecto 1)
# ══════════════════════════════════════════════════════════════════════

class TestA_LoQueSePide(Base):
    """«El formulario solicita nombre, RUT, empresa y documento, pero parece
    faltar información necesaria para la acreditación.»

    Faltaba, y no era un detalle: una empresa se identifica por (país,
    número tributario). Sin esos dos datos el perfil no se vincula a
    ninguna empresa y la acreditación es IMPOSIBLE de aprobar.
    """

    def test_A1_el_pais_es_obligatorio(self):
        _, tok, uid = self.ciudadano()
        # country vacío y además un usuario sin país heredable
        u = self.db.query(main.User).filter(main.User.id == uid).first()
        u.country = ''
        self.db.commit()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(country=''))
        self.assertEqual(r.status_code, 400, r.text[:300])
        self.assertIn('país', r.json()['detail'].lower())

    def test_A2_el_pais_se_hereda_de_la_cuenta_si_no_se_manda(self):
        """No se castiga a quien ya lo declaró al registrarse."""
        _, tok, uid = self.ciudadano()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(country=''))
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertTrue(r.json()['empresa_identificada'])

    def test_A3_el_numero_tributario_de_la_empresa_es_obligatorio(self):
        _, tok, _ = self.ciudadano()
        for basura in ('', '   ', '-', '...'):
            r = self.client.post('/organizer/empresa-verify',
                                 headers=self.cab(tok),
                                 json=self.solicitud(company_rut=basura))
            self.assertEqual(r.status_code, 400, f'{basura!r}: {r.text[:200]}')
            self.assertIn('tributario', r.json()['detail'].lower())

    def test_A4_el_cargo_es_obligatorio(self):
        _, tok, _ = self.ciudadano()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(cargo='  '))
        self.assertEqual(r.status_code, 400, r.text[:300])
        self.assertIn('cargo', r.json()['detail'].lower())

    def test_A5_la_razon_social_es_obligatoria(self):
        _, tok, _ = self.ciudadano()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(company_name=''))
        self.assertEqual(r.status_code, 400, r.text[:300])
        self.assertIn('razón social', r.json()['detail'].lower())

    def test_A6_el_consentimiento_sigue_siendo_obligatorio(self):
        _, tok, _ = self.ciudadano()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(consent=False))
        self.assertEqual(r.status_code, 400, r.text[:300])
        self.assertIn('términos', r.json()['detail'].lower())

    def test_A7_el_RUT_de_la_persona_ya_NO_se_usa_como_el_de_la_empresa(self):
        """EL FALLO DE FONDO. Antes, si faltaba el RUT de la empresa, se
        caía al de la persona: guardaba la identidad de un ciudadano como
        si fuera la de una sociedad, y quien revisaba aprobaba una empresa
        identificada con la cédula de su representante."""
        import inspect
        fuente = inspect.getsource(main.organizer_empresa_verify)
        self.assertNotIn('company_rut=data.rut', fuente.replace(' ', ''))
        self.assertNotIn('data.company_rut or data.rut',
                         fuente.replace('  ', ' '))
        # Y por conducta: sin RUT de empresa no se inventa ninguno.
        _, tok, uid = self.ciudadano()
        mi_rut = _rut()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(rut=mi_rut, company_rut=''))
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(self.perfil(uid) and self.perfil(uid).company_id)

    def test_A8_el_formulario_publicado_recoge_los_campos_nuevos(self):
        """Las pruebas de servidor no sirven de nada si la pantalla no
        manda los datos. Era el caso exacto del defecto 1."""
        paso2 = _trozo('function showEmpresaStep', 'function empresaNext')
        for campo in ('emp-cargo', 'emp-pais', 'emp-empresa-rut'):
            self.assertIn(campo, paso2, f'el formulario no pide {campo}')
        # Y lo LEE: pintar el campo sin recogerlo es el mismo defecto.
        lectura = _trozo('function empresaNext', 'async function uploadEmpresaDoc')
        for campo in ('emp-cargo', 'emp-pais', 'emp-empresa-rut'):
            self.assertIn(f"getElementById('{campo}')", lectura,
                          f'{campo} se pinta pero no se recoge')
        envio = _trozo('async function submitEmpresaVerify', '\n      }')
        for clave in ('cargo:', 'country:', 'company_rut:'):
            self.assertIn(clave, envio, f'no se envía {clave}')


# ══════════════════════════════════════════════════════════════════════
# B. EL DOCUMENTO SE ADJUNTA DE VERDAD  (defecto 2)
# ══════════════════════════════════════════════════════════════════════

class TestB_ElDocumento(Base):
    """«La carga del documento muestra un error. Revisar formatos, tamaño
    máximo y almacenamiento.»

    Las tres cosas estaban mal, y la tercera era la grave: el documento no
    se almacenaba en ninguna parte.
    """

    def subir(self, tok, nombre, datos, tipo):
        return self.client.post(
            '/organizer/upload-cargo-doc', headers=self.cab(tok),
            files={'file': (nombre, io.BytesIO(datos), tipo)})

    def test_B1_un_PDF_se_acepta(self):
        """Era el caso roto: la pantalla prometía «PDF, JPG, PNG» y la ruta
        a la que subía solo acepta imágenes."""
        _, tok, _ = self.ciudadano()
        r = self.subir(tok, 'poder.pdf', _PDF, 'application/pdf')
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.json()['tipo'], 'PDF')

    def test_B2_las_imagenes_tambien(self):
        _, tok, _ = self.ciudadano()
        for nombre, tipo, esperado in (('c.png', 'image/png', 'PNG'),
                                       ('c.jpg', 'image/jpeg', 'JPG'),
                                       ('c.webp', 'image/webp', 'WEBP')):
            r = self.subir(tok, nombre, _PNG, tipo)
            self.assertEqual(r.status_code, 200, f'{tipo}: {r.text[:200]}')
            self.assertEqual(r.json()['tipo'], esperado)

    def test_B3_un_tipo_que_no_sirve_se_explica(self):
        _, tok, _ = self.ciudadano()
        r = self.subir(tok, 'contrato.docx', b'PK\x03\x04algo',
                       'application/vnd.openxmlformats-officedocument'
                       '.wordprocessingml.document')
        self.assertEqual(r.status_code, 400)
        detalle = r.json()['detail']
        self.assertIn('PDF', detalle)
        self.assertIn('JPG', detalle)

    def test_B4_el_maximo_son_diez_megas_y_se_dice(self):
        _, tok, _ = self.ciudadano()
        r = self.subir(tok, 'enorme.pdf', b'%PDF-' + b'0' * (10 * 1024 * 1024),
                       'application/pdf')
        self.assertEqual(r.status_code, 400)
        detalle = r.json()['detail']
        self.assertIn('10 MB', detalle)
        self.assertIn('MB', detalle)

    def test_B5_un_archivo_vacio_no_pasa_por_bueno(self):
        _, tok, _ = self.ciudadano()
        r = self.subir(tok, 'vacio.pdf', b'', 'application/pdf')
        self.assertEqual(r.status_code, 400)
        self.assertIn('vacío', r.json()['detail'].lower())

    def test_B6_SE_ALMACENA(self):
        """LO QUE NO PASABA. El enlace de /upload/image viajaba en
        `document_url`, un campo que el servidor no leía en ninguna parte:
        quien revisaba veía «sin documento» por mucho que el solicitante lo
        hubiera subido."""
        _, tok, uid = self.ciudadano()
        r = self.subir(tok, 'poder.pdf', _PDF, 'application/pdf')
        self.assertEqual(r.status_code, 200, r.text[:200])
        p = self.perfil(uid)
        self.assertTrue(p.cargo_doc_hash, 'no quedó huella del documento')
        self.assertEqual(base64.b64decode(p.cargo_doc_bytes), _PDF,
                         'lo guardado no es el documento que se subió')
        import hashlib
        self.assertEqual(p.cargo_doc_hash, hashlib.sha256(_PDF).hexdigest())

    def test_B7_quien_aun_no_tiene_perfil_puede_adjuntar(self):
        """Antes respondía 404 a quien no tuviera perfil de organizador —es
        decir, a cualquiera que estuviese justo solicitando su cuenta—."""
        _, tok, uid = self.ciudadano()
        self.assertIsNone(self.perfil(uid), 'premisa: todavía no hay perfil')
        r = self.subir(tok, 'poder.pdf', _PDF, 'application/pdf')
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertIsNotNone(self.perfil(uid))

    def test_B8_sin_sesion_no_se_sube_nada(self):
        r = self.subir(None, 'poder.pdf', _PDF, 'application/pdf')
        self.assertIn(r.status_code, (401, 403), r.text[:200])

    def test_B9_el_panel_ve_el_documento_adjunto(self):
        _, tok, uid = self.ciudadano()
        self.subir(tok, 'poder.pdf', _PDF, 'application/pdf')
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud())
        r = self.client.get('/admin/accreditation/solicitudes?estado=pending',
                            headers=self.admin_cab())
        self.assertEqual(r.status_code, 200, r.text[:200])
        ficha = next(f for f in r.json()['solicitudes'] if f['user_id'] == uid)
        self.assertTrue(ficha['tiene_documento_de_cargo'])

    def test_B10_el_portal_sube_a_la_ruta_que_almacena(self):
        subida = _trozo('async function uploadEmpresaDoc',
                        'async function submitEmpresaVerify')
        self.assertIn('/organizer/upload-cargo-doc', subida)
        self.assertNotIn('/upload/image', subida,
                         'sigue subiendo a la ruta de imágenes')
        self.assertIn('docSubido = true', subida,
                      'no deja constancia de que el documento se adjuntó')
        self.assertIn('d.detail', subida,
                      'no muestra el motivo real que da el servidor')
        self.assertNotIn('document_url', _sin_comentarios(PORTAL),
                         'el campo que el servidor no lee sigue enviándose')


# ══════════════════════════════════════════════════════════════════════
# C. EL CORREO AL SUPERIOR DICE EL CARGO  (defecto 3)
# ══════════════════════════════════════════════════════════════════════

class TestC_ElCorreo(Base):
    """«El correo de autorización llega correctamente, pero muestra el RUT
    como cargo del solicitante.»

    Literalmente: `cargo = f'RUT {data.rut}'`. Al jefe le llegaba un correo
    pidiéndole autorizar a alguien con cargo «RUT 12.345.678-9».
    """

    def _interceptar(self):
        enviados = []
        original = main._send_supervisor_authorization_email

        def espia(**kw):
            enviados.append(kw)
        main._send_supervisor_authorization_email = espia
        self.addCleanup(
            lambda: setattr(main, '_send_supervisor_authorization_email',
                            original))
        return enviados

    def test_C1_el_cargo_del_correo_es_el_cargo(self):
        enviados = self._interceptar()
        _, tok, _ = self.ciudadano()
        mi_rut = _rut()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(
                                 rut=mi_rut, cargo='jefa de comunicaciones',
                                 boss_email='jefa@example.invalid'))
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(len(enviados), 1, 'no se avisó al superior')
        self.assertEqual(enviados[0]['cargo'], 'jefa de comunicaciones')
        self.assertNotIn(mi_rut, str(enviados[0]['cargo']))
        self.assertNotIn('RUT', str(enviados[0]['cargo']))

    def test_C2_el_RUT_de_la_persona_no_viaja_en_el_correo(self):
        """Dato personal: no tiene por qué ir al buzón del jefe."""
        enviados = self._interceptar()
        _, tok, _ = self.ciudadano()
        mi_rut = _rut()
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud(rut=mi_rut,
                                             boss_email='j@example.invalid'))
        self.assertNotIn(mi_rut, str(enviados[0]))

    def test_C3_el_superior_es_opcional(self):
        """Era obligatorio, y eso dejaba fuera el caso más común: el
        representante legal que se acredita a sí mismo y no tiene jefe a
        quien pedirle permiso. La pantalla le obligaba a inventarse un
        correo."""
        enviados = self._interceptar()
        _, tok, uid = self.ciudadano()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(boss_email=''))
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(enviados, [], 'no hay a quién avisar')
        self.assertFalse(r.json()['se_aviso_al_superior'])
        # Y aun así la solicitud QUEDA, para que Preferendum la revise.
        self.assertEqual(self.perfil(uid).status, 'pending')
        self.assertIn('Preferendum', r.json()['message'])

    def test_C4_nadie_se_pone_a_si_mismo_de_jefe(self):
        correo, tok, _ = self.ciudadano()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(boss_email=correo.upper()))
        self.assertEqual(r.status_code, 400, r.text[:300])
        self.assertIn('ti mismo', r.json()['detail'])

    def test_C5_un_correo_que_no_es_correo_se_explica(self):
        _, tok, _ = self.ciudadano()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(boss_email='mi jefe'))
        self.assertEqual(r.status_code, 400)
        detalle = r.json()['detail']
        self.assertIn('correo', detalle.lower())
        self.assertIn('en blanco', detalle.lower(),
                      'no dice qué hacer si no tiene jefe')

    def test_C6_el_token_del_enlace_es_imprevisible(self):
        _, tok, uid = self.ciudadano()
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud(boss_email='j2@example.invalid'))
        req = self.db.query(main.AuthorizationRequest).filter(
            main.AuthorizationRequest.employee_user_id == uid).first()
        self.assertIsNotNone(req)
        self.assertGreaterEqual(len(req.token), 32,
                                'un token corto se adivina a fuerza bruta')


# ══════════════════════════════════════════════════════════════════════
# D. EL ENLACE DEL CORREO ES UNA PANTALLA, NO UN JSON  (defecto 4)
# ══════════════════════════════════════════════════════════════════════

class TestD_LaPantallaDeAutorizacion(Base):
    """«Al pulsar Autorizar desde el correo, aparece un JSON con un token en
    lugar de una pantalla de confirmación. Revisar la seguridad e invalidar
    el token expuesto.»

    El enlace nunca autorizó nada por sí solo —autorizar es un POST con
    sesión, perfil aprobado, selfie, misma empresa y no ser el solicitante—,
    pero devolvía el token escrito en la página, que es justo el dato que no
    conviene dejar en una captura de pantalla.
    """

    def _solicitud_pendiente(self, jefe='jefe@example.invalid'):
        _, tok, uid = self.ciudadano()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(full_name='Ana Solicitante',
                                                 boss_email=jefe))
        self.assertEqual(r.status_code, 200, r.text[:300])
        req = self.db.query(main.AuthorizationRequest).filter(
            main.AuthorizationRequest.employee_user_id == uid).order_by(
            main.AuthorizationRequest.id.desc()).first()
        return uid, req

    def test_D1_es_HTML(self):
        _, req = self._solicitud_pendiente()
        r = self.client.get(f'/organizer/authorize/{req.token}', headers=_ip())
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertIn('text/html', r.headers['content-type'])
        self.assertIn('<!DOCTYPE html>', r.text)

    def test_D2_el_token_no_se_escribe_en_la_pagina(self):
        _, req = self._solicitud_pendiente()
        r = self.client.get(f'/organizer/authorize/{req.token}', headers=_ip())
        cuerpo = r.text.replace(f'/organizer/authorize/{req.token}', '')
        self.assertNotIn(req.token, cuerpo,
                         'el token sigue apareciendo en el cuerpo')

    def test_D3_dice_a_quien_hay_que_autorizar_y_que_hacer(self):
        _, req = self._solicitud_pendiente()
        r = self.client.get(f'/organizer/authorize/{req.token}', headers=_ip())
        self.assertIn('Ana Solicitante', r.text)
        self.assertIn('tu propia cuenta', r.text)
        self.assertIn('no hagas nada', r.text.lower())

    def test_D4_un_enlace_inventado_no_filtra_si_existe_o_no(self):
        r = self.client.get('/organizer/authorize/' + _uniq('x'), headers=_ip())
        self.assertEqual(r.status_code, 200)
        self.assertIn('no es válido', r.text)
        self.assertNotIn('Traceback', r.text)

    def test_D5_un_enlace_ya_resuelto_lo_dice_y_no_sirve_otra_vez(self):
        _, req = self._solicitud_pendiente()
        req.status = 'approved'
        self.db.commit()
        r = self.client.get(f'/organizer/authorize/{req.token}', headers=_ip())
        self.assertIn('ya fue autorizada', r.text)
        self.assertIn('una sola vez', r.text)

    def test_D6_el_enlace_CADUCA(self):
        """No caducaba nunca: un correo reenviado o filtrado seguía siendo
        válido meses después. Ahora vale los días que declara el código."""
        _, req = self._solicitud_pendiente()
        req.created_at = datetime.utcnow() - timedelta(
            days=main._DIAS_VALIDEZ_AUTORIZACION + 1)
        self.db.commit()
        r = self.client.get(f'/organizer/authorize/{req.token}', headers=_ip())
        self.assertIn('caducado', r.text)

    def test_D7_un_enlace_caducado_tampoco_autoriza_por_POST(self):
        """La pantalla es cortesía; lo que importa es que el POST lo rechace."""
        uid, req = self._solicitud_pendiente()
        req.created_at = datetime.utcnow() - timedelta(
            days=main._DIAS_VALIDEZ_AUTORIZACION + 1)
        self.db.commit()
        correo_jefe, tok_jefe, uid_jefe = self.ciudadano(selfie=True)
        emp, _ = main._resolver_empresa(self.db, country='CL',
                                        tax_id=_rut_empresa(), name='Horizonte',
                                        verified_tax_id=True)
        self.db.add(main.OrganizerProfile(
            user_id=uid_jefe, org_type='company', status='approved',
            is_supervisor=True, company_name='Horizonte', company_id=emp.id))
        self.db.commit()
        r = self.client.post(
            f'/organizer/authorize/{req.token}?action=approved',
            headers=self.cab(tok_jefe))
        self.assertEqual(r.status_code, 403, r.text[:300])
        self.assertIn('caducó', r.json()['detail'])

    def test_D8_lo_que_escribe_el_solicitante_se_escapa(self):
        """El nombre lo escribe un desconocido y se PINTA en la pantalla de
        su jefe: sin escapar, quien solicita elige el HTML que ve."""
        _, tok, uid = self.ciudadano()
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud(
                             full_name='<script>alert(1)</script>',
                             boss_email='j3@example.invalid'))
        req = self.db.query(main.AuthorizationRequest).filter(
            main.AuthorizationRequest.employee_user_id == uid).first()
        r = self.client.get(f'/organizer/authorize/{req.token}', headers=_ip())
        self.assertNotIn('<script>alert(1)</script>', r.text)
        self.assertIn('&lt;script&gt;', r.text)

    def test_D9_la_pagina_no_se_guarda_en_cache(self):
        _, req = self._solicitud_pendiente()
        r = self.client.get(f'/organizer/authorize/{req.token}', headers=_ip())
        self.assertIn('no-store', r.headers.get('cache-control', ''))


# ══════════════════════════════════════════════════════════════════════
# E. LA EMPRESA LLEGA IDENTIFICADA AL PANEL  (defecto 5)
# ══════════════════════════════════════════════════════════════════════

class TestE_LaEmpresaIdentificada(Base):
    """«Desde Administración recibo correctamente el código de seguridad,
    pero después no puedo aprobar porque la empresa figura sin identificar.»

    Era la consecuencia del defecto 1, no un fallo del panel: el panel se
    niega —y debe negarse— a aprobar una organización sin empresa
    vinculada, porque aprobar es decir «ésta es la empresa que representa».
    Lo que faltaba era recoger el país y el número tributario al solicitar.
    """

    def test_E1_la_solicitud_vincula_la_empresa_al_crearse(self):
        _, tok, uid = self.ciudadano()
        rut_emp = _rut_empresa()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(company_rut=rut_emp,
                                                 company_name='Horizonte SpA'))
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertTrue(r.json()['empresa_identificada'],
                        'la solicitud nace sin empresa: no se podrá aprobar')
        p = self.perfil(uid)
        self.assertIsNotNone(p.company_id)
        emp = self.db.query(main.Company).filter(
            main.Company.id == p.company_id).first()
        self.assertEqual(emp.country, 'CL')
        self.assertEqual(emp.tax_id_norm, main._norm_tax_id(rut_emp))

    def test_E2_el_panel_la_ve_identificada(self):
        _, tok, uid = self.ciudadano()
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud(company_rut='76.123.456-K',
                                             company_name='Horizonte SpA'))
        r = self.client.get('/admin/accreditation/solicitudes?estado=pending',
                            headers=self.admin_cab())
        self.assertEqual(r.status_code, 200, r.text[:200])
        ficha = next(f for f in r.json()['solicitudes'] if f['user_id'] == uid)
        self.assertTrue(ficha['empresa_identificada'],
                        'el panel sigue viéndola «sin identificar»')
        self.assertEqual(ficha['pais'], 'CL')
        self.assertTrue(ficha['identificacion'])
        self.assertEqual(ficha['cargo'], 'gerente general')

    def test_E3_y_SE_PUEDE_APROBAR(self):
        """La prueba del defecto, de punta a punta: solicitar desde el
        asistente y aprobar desde el panel sin tener que arreglar nada a
        mano por el camino."""
        _, tok, uid = self.ciudadano()
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud(company_name='Horizonte SpA'))
        r = self.client.post('/admin/accreditation/decide',
                             headers=self.admin_cab(),
                             json={'tipo': 'organizador', 'user_id': uid,
                                   'decision': 'approved',
                                   'motivo': 'Antecedentes comprobados',
                                   'decidido_por': 'pruebas'})
        self.assertEqual(r.status_code, 200, r.text[:400])
        self.assertEqual(self.perfil(uid).status, 'approved')

    def test_E4_aprobada_ya_puede_crear_consultas_empresariales(self):
        _, tok, uid = self.ciudadano()
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud(company_name='Horizonte SpA'))
        self.client.post('/admin/accreditation/decide', headers=self.admin_cab(),
                         json={'tipo': 'organizador', 'user_id': uid,
                               'decision': 'approved', 'motivo': 'ok',
                               'decidido_por': 'pruebas'})
        r = self.client.get('/organizer/status', headers=self.cab(tok))
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertTrue(r.json()['can_create_company_consultations'])

    def test_E5_sin_empresa_vinculada_el_panel_SIGUE_negandose(self):
        """La guarda no se tocó: lo que se arregló es que la solicitud
        llegue completa, no que se pueda aprobar a ciegas."""
        _, _, uid = self.ciudadano()
        self.db.add(main.OrganizerProfile(
            user_id=uid, org_type='company', status='pending',
            company_name='Sin identificar SpA', company_id=None))
        self.db.commit()
        r = self.client.post('/admin/accreditation/decide',
                             headers=self.admin_cab(),
                             json={'tipo': 'organizador', 'user_id': uid,
                                   'decision': 'approved', 'motivo': 'a ciegas',
                                   'decidido_por': 'pruebas'})
        self.assertEqual(r.status_code, 409, r.text[:300])
        self.assertEqual(self.perfil(uid).status, 'pending')

    def test_E6_mientras_esta_pendiente_no_crea_consultas_de_empresa(self):
        _, tok, uid = self.ciudadano()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(company_name='Horizonte SpA'))
        self.assertFalse(r.json()['puede_crear_consultas_empresariales'])
        s = self.client.get('/organizer/status', headers=self.cab(tok))
        self.assertFalse(s.json()['can_create_company_consultations'])
        self.assertEqual(s.json().get('estado_solicitud_empresarial'), 'pending')

    def test_E7_dos_personas_de_la_misma_empresa_resuelven_a_la_misma_fila(self):
        rut_emp = _rut_empresa()
        ids = []
        for _ in range(2):
            _, tok, uid = self.ciudadano()
            self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json=self.solicitud(company_rut=rut_emp,
                                                 company_name='Horizonte SpA'))
            ids.append(self.perfil(uid).company_id)
        self.assertIsNotNone(ids[0])
        self.assertEqual(ids[0], ids[1],
                         'la misma empresa no puede duplicarse por solicitante')


# ══════════════════════════════════════════════════════════════════════
# F. LOS MENSAJES SE ENTIENDEN  (defecto 6)
# ══════════════════════════════════════════════════════════════════════

class TestF_LosMensajes(Base):
    """«Mejorar los mensajes de error para que sean comprensibles para
    cualquier usuario.»

    Un mensaje sirve si dice QUÉ falta y QUÉ hacer. «Correo del jefe
    inválido» no dice ninguna de las dos.
    """

    CASOS = [
        ({'consent': False},        'términos'),
        ({'company_name': ''},      'razón social'),
        ({'company_rut': ''},       'tributario'),
        ({'cargo': ''},             'cargo'),
        ({'boss_email': 'pepe'},    'correo'),
    ]

    def test_F1_cada_mensaje_dice_que_falta(self):
        _, tok, _ = self.ciudadano()
        for cambio, palabra in self.CASOS:
            r = self.client.post('/organizer/empresa-verify',
                                 headers=self.cab(tok),
                                 json=self.solicitud(**cambio))
            self.assertEqual(r.status_code, 400, f'{cambio}: {r.text[:200]}')
            self.assertIn(palabra, r.json()['detail'].lower(),
                          f'{cambio}: «{r.json()["detail"]}» no nombra lo que falta')

    def test_F2_son_frases_y_no_telegramas(self):
        _, tok, _ = self.ciudadano()
        for cambio, _ in self.CASOS:
            r = self.client.post('/organizer/empresa-verify',
                                 headers=self.cab(tok),
                                 json=self.solicitud(**cambio))
            detalle = r.json()['detail']
            self.assertGreater(len(detalle), 40,
                               f'«{detalle}» es un telegrama')
            self.assertRegex(detalle, r'[.:]',
                             f'«{detalle}» no es una frase')

    def test_F3_ningun_mensaje_filtra_interioridades(self):
        _, tok, _ = self.ciudadano()
        for cambio, _ in self.CASOS + [({'company_rut': '...'}, '')]:
            r = self.client.post('/organizer/empresa-verify',
                                 headers=self.cab(tok),
                                 json=self.solicitud(**cambio))
            detalle = r.json()['detail']
            for filtracion in ('Traceback', 'sqlalchemy', 'OrganizerProfile',
                               'company_id', 'None', 'NULL'):
                self.assertNotIn(filtracion, detalle,
                                 f'«{detalle}» filtra {filtracion}')

    def test_F4_los_de_la_subida_dicen_formato_y_tamano(self):
        _, tok, _ = self.ciudadano()
        r = self.client.post('/organizer/upload-cargo-doc',
                             headers=self.cab(tok),
                             files={'file': ('a.txt', io.BytesIO(b'hola'),
                                             'text/plain')})
        self.assertGreater(len(r.json()['detail']), 40)
        self.assertIn('Adjunta', r.json()['detail'])

    def test_F5_el_portal_no_deja_mensajes_de_relleno(self):
        """La pantalla decía «Error al subir» sin más: era imposible saber
        si era el formato, el tamaño o la red."""
        subida = _trozo('async function uploadEmpresaDoc',
                        'async function submitEmpresaVerify')
        self.assertNotIn('Error al subir', subida)
        self.assertIn('Revisa tu red', subida,
                      'un fallo de red no se distingue de uno del documento')

    def test_F6_el_formulario_valida_campo_por_campo(self):
        """Antes era un único «Completa todos los campos»: el usuario tenía
        que adivinar cuál."""
        paso = _trozo('function empresaNext', 'async function uploadEmpresaDoc')
        self.assertNotIn('Completa todos los campos', paso)
        for pista in ('razón social', 'tributario', 'cargo', 'documento'):
            self.assertIn(pista, paso, f'el paso 2 no nombra {pista}')


# ══════════════════════════════════════════════════════════════════════
# G. LAS RESTRICCIONES SIGUEN EN PIE
# ══════════════════════════════════════════════════════════════════════

class TestG_LasGuardas(Base):
    """«Mantén las restricciones de seguridad y evita que un solicitante
    pueda aprobar su propia acreditación.»

    Ninguna de las correcciones anteriores toca estas guardas; aquí se
    comprueba que siguen donde estaban, después de cambiar el flujo
    alrededor.
    """

    def _pendiente_con_jefe(self, correo_jefe):
        _, tok, uid = self.ciudadano()
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud(boss_email=correo_jefe,
                                             company_rut='76.123.456-K'))
        req = self.db.query(main.AuthorizationRequest).filter(
            main.AuthorizationRequest.employee_user_id == uid).order_by(
            main.AuthorizationRequest.id.desc()).first()
        return uid, tok, req

    def _supervisor(self, company_id, aprobado=True, selfie=True,
                    supervisor=True):
        correo, tok, uid = self.ciudadano(selfie=selfie)
        self.db.add(main.OrganizerProfile(
            user_id=uid, org_type='company',
            status=('approved' if aprobado else 'pending'),
            is_supervisor=supervisor, company_name='Horizonte',
            company_id=company_id))
        self.db.commit()
        return correo, tok, uid

    def _empresa_de(self, uid):
        return self.perfil(uid).company_id

    def test_G1_el_solicitante_no_aprueba_SU_PROPIA_solicitud(self):
        """Ni teniendo el token, ni con perfil de supervisor aprobado, ni
        con selfie verificada: es su propia acreditación."""
        correo_jefe = f'{_uniq("j.")}@example.invalid'
        uid, tok, req = self._pendiente_con_jefe(correo_jefe)
        # Se le da TODO lo demás: supervisor, aprobado, selfie, empresa.
        p = self.perfil(uid)
        p.is_supervisor = True
        p.status = 'approved'
        self.db.commit()
        u = self.db.query(main.User).filter(main.User.id == uid).first()
        u.selfie_verified = True
        self.db.commit()
        r = self.client.post(f'/organizer/authorize/{req.token}?action=approved',
                             headers=self.cab(tok))
        self.assertEqual(r.status_code, 403, r.text[:300])
        self.db.expire_all()
        self.assertEqual(
            self.db.query(main.AuthorizationRequest).filter(
                main.AuthorizationRequest.id == req.id).first().status,
            'pending')

    def test_G2_tener_el_enlace_no_basta_sin_sesion(self):
        _, _, req = self._pendiente_con_jefe(f'{_uniq("j.")}@example.invalid')
        r = self.client.post(f'/organizer/authorize/{req.token}?action=approved',
                             headers=_ip())
        self.assertIn(r.status_code, (401, 403), r.text[:200])

    def test_G3_un_supervisor_de_otra_empresa_no_autoriza(self):
        correo_jefe = f'{_uniq("j.")}@example.invalid'
        uid, _, req = self._pendiente_con_jefe(correo_jefe)
        otra, _ = main._resolver_empresa(self.db, country='CL',
                                         tax_id=_rut_empresa(), name='Otra SpA',
                                         verified_tax_id=True)
        _, tok_jefe, _ = self._supervisor(otra.id)
        r = self.client.post(f'/organizer/authorize/{req.token}?action=approved',
                             headers=self.cab(tok_jefe))
        self.assertEqual(r.status_code, 403, r.text[:300])

    def test_G4_un_supervisor_sin_selfie_no_autoriza(self):
        correo_jefe = f'{_uniq("j.")}@example.invalid'
        uid, _, req = self._pendiente_con_jefe(correo_jefe)
        _, tok_jefe, _ = self._supervisor(self._empresa_de(uid), selfie=False)
        r = self.client.post(f'/organizer/authorize/{req.token}?action=approved',
                             headers=self.cab(tok_jefe))
        self.assertEqual(r.status_code, 403, r.text[:300])
        self.assertIn('selfie', r.json()['detail'].lower())

    def test_G5_un_perfil_no_aprobado_no_autoriza(self):
        correo_jefe = f'{_uniq("j.")}@example.invalid'
        uid, _, req = self._pendiente_con_jefe(correo_jefe)
        _, tok_jefe, _ = self._supervisor(self._empresa_de(uid), aprobado=False)
        r = self.client.post(f'/organizer/authorize/{req.token}?action=approved',
                             headers=self.cab(tok_jefe))
        self.assertEqual(r.status_code, 403, r.text[:300])

    def test_G6_quien_no_es_supervisor_no_autoriza(self):
        correo_jefe = f'{_uniq("j.")}@example.invalid'
        uid, _, req = self._pendiente_con_jefe(correo_jefe)
        _, tok_jefe, _ = self._supervisor(self._empresa_de(uid),
                                          supervisor=False)
        r = self.client.post(f'/organizer/authorize/{req.token}?action=approved',
                             headers=self.cab(tok_jefe))
        self.assertEqual(r.status_code, 403, r.text[:300])

    def test_G7_el_jefe_delega_SOBRE_SU_PROPIA_empresa_acreditada(self):
        """Las dos autorizaciones son distintas, y la del jefe es una
        DELEGACIÓN, no un atajo: alcanza únicamente a la empresa que
        Preferendum ya acreditó —la suya—, porque las guardas exigen que su
        propio perfil esté aprobado y que el company_id del solicitante sea
        el mismo. Un jefe sin acreditar no concede nada (G5); un jefe de
        otra empresa, tampoco (G3).

        Lo que se fija aquí es que la delegación no crea ni rebautiza
        ninguna empresa.
        """
        correo_jefe = f'{_uniq("j.")}@example.invalid'
        uid, tok, req = self._pendiente_con_jefe(correo_jefe)
        empresa_id = self._empresa_de(uid)
        empresas_antes = self.db.query(main.Company).count()
        _, tok_jefe, uid_jefe = self._supervisor(empresa_id)
        u = self.db.query(main.User).filter(main.User.id == uid_jefe).first()
        u.email = correo_jefe
        self.db.commit()
        r = self.client.post(f'/organizer/authorize/{req.token}?action=approved',
                             headers=self.cab(tok_jefe))
        self.assertEqual(r.status_code, 200, r.text[:400])
        p = self.perfil(uid)
        self.assertEqual(p.status, 'approved')
        self.assertEqual(p.company_id, empresa_id,
                         'la delegación cambió de empresa')
        self.assertEqual(self.db.query(main.Company).count(), empresas_antes,
                         'la delegación creó una empresa nueva')

    def test_G7b_la_delegacion_NO_deja_firmar_con_otro_nombre(self):
        """LO QUE ENCONTRÓ ESTA PRUEBA, y es lo más grave del repaso.

        Acreditar concede el derecho a firmar con la razón social del
        perfil, y esa razón social es texto libre que escribe el
        solicitante. Por la vía administrativa alguien la compara con los
        documentos; por la del superior, NADIE: el jefe ve el nombre y el
        correo de la persona, no lo que declaró como empresa. Así que un
        empleado de una empresa acreditada podía declararse «Volkswagen
        Chile» con el RUT correcto de la suya, pedirle el visto bueno a su
        propio jefe —que se lo da de buena fe— y acabar firmando consultas
        con ese nombre.

        Al aprobar, el nombre queda fijado al de la empresa verificada.
        """
        rut_emp = _rut_empresa()
        emp, _ = main._resolver_empresa(self.db, country='CL', tax_id=rut_emp,
                                        name='Horizonte SpA',
                                        verified_tax_id=True)
        correo_jefe = f'{_uniq("j.")}@example.invalid'
        # El solicitante declara OTRO nombre, con el RUT bueno.
        _, tok, uid = self.ciudadano()
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud(boss_email=correo_jefe,
                                             company_rut=rut_emp,
                                             company_name='Volkswagen Chile'))
        self.assertEqual(self.perfil(uid).company_name, 'Volkswagen Chile',
                         'premisa: lo declarado se guarda tal cual')
        req = self.db.query(main.AuthorizationRequest).filter(
            main.AuthorizationRequest.employee_user_id == uid).order_by(
            main.AuthorizationRequest.id.desc()).first()
        _, tok_jefe, uid_jefe = self._supervisor(emp.id)
        u = self.db.query(main.User).filter(main.User.id == uid_jefe).first()
        u.email = correo_jefe
        self.db.commit()
        r = self.client.post(f'/organizer/authorize/{req.token}?action=approved',
                             headers=self.cab(tok_jefe))
        self.assertEqual(r.status_code, 200, r.text[:400])
        self.assertEqual(self.perfil(uid).company_name, 'Horizonte SpA',
                         'sigue acreditado con el nombre que él se puso')
        # Y por conducta: no puede publicar firmando con el nombre ajeno.
        c = self.client.post('/organizer/consultations', headers=self.cab(tok),
                             json=self.consulta(inst_name='Volkswagen Chile'))
        self.assertEqual(c.status_code, 403, c.text[:300])

    def test_G7c_la_delegacion_queda_en_el_historial(self):
        """Concede los mismos permisos que una decisión administrativa, así
        que tiene que verse en el mismo historial: antes solo quedaba la
        fila de la solicitud, que dice que el jefe dijo sí, no que la
        cuenta quedara acreditada."""
        correo_jefe = f'{_uniq("j.")}@example.invalid'
        uid, _, req = self._pendiente_con_jefe(correo_jefe)
        _, tok_jefe, uid_jefe = self._supervisor(self._empresa_de(uid))
        u = self.db.query(main.User).filter(main.User.id == uid_jefe).first()
        u.email = correo_jefe
        self.db.commit()
        self.client.post(f'/organizer/authorize/{req.token}?action=approved',
                         headers=self.cab(tok_jefe))
        r = self.client.get('/admin/accreditation/historial',
                            headers=self.admin_cab())
        self.assertEqual(r.status_code, 200, r.text[:200])
        filas = [f for f in r.json()['decisiones'] if f['user_id'] == uid]
        self.assertTrue(filas, 'la aprobación delegada no deja rastro')
        self.assertEqual(filas[0]['decision'], 'approved')
        self.assertIn('supervisor', filas[0]['decidido_por'].lower())

    def test_G8_el_solicitante_no_entra_en_la_administracion(self):
        """La administración general es otra cosa, y la lista es nominal."""
        _, tok, uid = self.ciudadano()
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud())
        for ruta in ('/admin/accreditation/solicitudes',
                     '/admin/accreditation/historial',
                     '/admin/accreditation/quien-soy'):
            r = self.client.get(ruta, headers=self.cab(tok))
            self.assertEqual(r.status_code, 403, f'{ruta}: {r.text[:150]}')

    def test_G9_ni_aun_poniendose_rol_admin_en_la_fila(self):
        _, tok, uid = self.ciudadano()
        u = self.db.query(main.User).filter(main.User.id == uid).first()
        u.role = 'admin'
        self.db.commit()
        os.environ.pop('PREFY_ADMIN_ACCOUNTS', None)
        r = self.client.get('/admin/accreditation/solicitudes',
                            headers=self.cab(main.make_token(uid, 'admin')))
        self.assertEqual(r.status_code, 403, r.text[:200])

    def test_G10_pendiente_no_firma_con_el_nombre_de_la_empresa(self):
        """Mientras la acreditación no esté aprobada, el nombre de quien
        convoca sigue siendo el de la persona."""
        _, tok, uid = self.ciudadano()
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json=self.solicitud(company_name='Horizonte SpA'))
        r = self.client.post('/organizer/consultations', headers=self.cab(tok),
                             json=self.consulta(inst_name='Horizonte SpA'))
        self.assertEqual(r.status_code, 403, r.text[:300])


# ══════════════════════════════════════════════════════════════════════
# H. LA RUTA GEMELA DEL ANUNCIANTE
# ══════════════════════════════════════════════════════════════════════

class TestH_LaRutaGemela(Base):
    """El defecto 4 estaba DOS veces.

    JC recorrió el camino de las consultas. Una pantalla más abajo, en
    /marketer/authorize, estaba exactamente el mismo código: JSON con el
    token dentro, sin caducidad. Arreglar solo el que se recorrió habría
    dejado la mitad del defecto en pie, y el flujo del anunciante tiene que
    seguir funcionando igual que antes —eso es lo que se comprueba aquí—.
    """

    def _solicitud_de_anunciante(self):
        _, tok, uid = self.ciudadano()
        emp, _ = main._resolver_empresa(self.db, country='CL',
                                        tax_id=_rut_empresa(), name='Horizonte',
                                        verified_tax_id=True)
        self.db.add(main.MarketerProfile(
            user_id=uid, org_type='company', status='pending',
            company_name='Horizonte', company_id=emp.id))
        req = main.MarketerAuthorizationRequest(
            employee_user_id=uid, employee_name='Ana Anunciante',
            employee_email=f'{_uniq("a.")}@example.invalid',
            supervisor_email=f'{_uniq("j.")}@example.invalid',
            token=_uniq('t'))
        self.db.add(req)
        self.db.commit()
        self.db.refresh(req)
        return tok, uid, req

    def test_H1_tambien_es_una_pantalla(self):
        _, _, req = self._solicitud_de_anunciante()
        r = self.client.get(f'/marketer/authorize/{req.token}', headers=_ip())
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertIn('text/html', r.headers['content-type'])
        self.assertIn('Ana Anunciante', r.text)

    def test_H2_y_tampoco_escribe_el_token(self):
        _, _, req = self._solicitud_de_anunciante()
        r = self.client.get(f'/marketer/authorize/{req.token}', headers=_ip())
        cuerpo = r.text.replace(f'/marketer/authorize/{req.token}', '')
        self.assertNotIn(req.token, cuerpo)

    def test_H3_caduca_igual(self):
        _, _, req = self._solicitud_de_anunciante()
        req.created_at = datetime.utcnow() - timedelta(
            days=main._DIAS_VALIDEZ_AUTORIZACION + 1)
        self.db.commit()
        r = self.client.get(f'/marketer/authorize/{req.token}', headers=_ip())
        self.assertIn('caducado', r.text)

    def test_H4_un_enlace_caducado_no_autoriza_campanas(self):
        tok, uid, req = self._solicitud_de_anunciante()
        req.created_at = datetime.utcnow() - timedelta(
            days=main._DIAS_VALIDEZ_AUTORIZACION + 1)
        self.db.commit()
        _, tok_jefe, uid_jefe = self.ciudadano(selfie=True)
        self.db.add(main.MarketerProfile(
            user_id=uid_jefe, org_type='company', status='approved',
            is_supervisor=True, company_name='Horizonte',
            company_id=self.db.query(main.MarketerProfile).filter(
                main.MarketerProfile.user_id == uid).first().company_id))
        self.db.commit()
        r = self.client.post(f'/marketer/authorize/{req.token}?action=approved',
                             headers=self.cab(tok_jefe))
        self.assertEqual(r.status_code, 403, r.text[:300])
        self.assertIn('caducó', r.json()['detail'])

    def test_H5_el_anunciante_no_se_aprueba_a_si_mismo(self):
        """La guarda que JC pidió mantener, en el otro flujo."""
        tok, uid, req = self._solicitud_de_anunciante()
        p = self.db.query(main.MarketerProfile).filter(
            main.MarketerProfile.user_id == uid).first()
        p.is_supervisor = True
        p.status = 'approved'
        u = self.db.query(main.User).filter(main.User.id == uid).first()
        u.selfie_verified = True
        req.supervisor_email = u.email
        self.db.commit()
        r = self.client.post(f'/marketer/authorize/{req.token}?action=approved',
                             headers=self.cab(tok))
        self.assertEqual(r.status_code, 403, r.text[:300])
        self.assertIn('tu propia solicitud', r.json()['detail'])

    def test_H6_el_documento_del_anunciante_tiene_los_mismos_limites(self):
        _, tok, uid = self.ciudadano()
        self.db.add(main.MarketerProfile(
            user_id=uid, org_type='company', status='pending',
            company_name='Horizonte'))
        self.db.commit()
        # Un PDF normal entra.
        r = self.client.post('/marketer/upload-cargo-doc', headers=self.cab(tok),
                             files={'file': ('p.pdf', io.BytesIO(_PDF),
                                             'application/pdf')})
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(r.json()['tipo'], 'PDF')
        # Uno de 12 MB, no: antes no habia tope y entraba en base64 en la
        # base de datos.
        r = self.client.post(
            '/marketer/upload-cargo-doc', headers=self.cab(tok),
            files={'file': ('g.pdf', io.BytesIO(b'%PDF-' + b'0' * (12 * 1024 * 1024)),
                            'application/pdf')})
        self.assertEqual(r.status_code, 400, r.text[:200])
        self.assertIn('10 MB', r.json()['detail'])
        # Y uno vacio tampoco.
        r = self.client.post('/marketer/upload-cargo-doc', headers=self.cab(tok),
                             files={'file': ('v.pdf', io.BytesIO(b''),
                                             'application/pdf')})
        self.assertEqual(r.status_code, 400)
        self.assertIn('vacío', r.json()['detail'].lower())

    def test_H7_la_plantilla_es_LA_MISMA_en_los_dos_caminos(self):
        """Para que no vuelvan a divergir: si alguien arregla una pantalla y
        no la otra, esta prueba lo dice."""
        import inspect
        for fn in (main.supervisor_authorization_page,
                   main.marketer_authorization_page):
            fuente = inspect.getsource(fn)
            self.assertIn('_pagina_de_autorizacion', fuente)
            self.assertIn('_autorizacion_caducada', fuente)
            self.assertNotIn("'token':", fuente,
                             f'{fn.__name__} vuelve a devolver el token')


if __name__ == '__main__':
    unittest.main(verbosity=2)
