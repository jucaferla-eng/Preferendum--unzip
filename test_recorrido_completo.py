"""Recorrido completo de Preferendum, de extremo a extremo y sin servidor.

Sustituye a test_system.py, que habia quedado obsoleto: pedia `.json()` a una
raiz que hoy sirve HTML y llamaba a rutas de una generacion anterior de la API
(/vote/, /results/1, /stats/global), asi que fallaba en el primer paso y
ninguno de los demas llegaba a ejecutarse. Nadie lo noto porque tampoco estaba
en la integracion continua.

Esta suite recorre lo que un usuario recorre de verdad -solicitar acceso, ser
acreditado, crear una consulta, intentar votar- usando el TestClient de
FastAPI, de modo que corre en CI sin levantar nada.

Lo que NO se simula: la verificacion facial y la de documentos siguen exigidas
tal cual. Aqui se comprueba que BLOQUEAN, no se les da un atajo.
"""
import os
import random
import string
import unittest

from fastapi.testclient import TestClient

import main

CLAVE = 'Recorrido2026!'


def _sufijo(n=8):
    return ''.join(random.choices(string.ascii_lowercase + string.digits, k=n))


def _rut():
    """RUT chileno con digito verificador correcto: el registro lo valida."""
    num = random.randint(5_000_000, 24_999_999)
    suma, mult = 0, 2
    for d in reversed(str(num)):
        suma += int(d) * mult
        mult = 3 if mult == 7 else mult + 1
    resto = 11 - (suma % 11)
    dv = {11: '0', 10: 'K'}.get(resto, str(resto))
    return f'{num}-{dv}'


def _correo(prefijo):
    """Dominio .invalid: reservado por norma, imposible que exista destinatario."""
    return f'{prefijo}.{_sufijo()}@example.invalid'


class _ClienteConIPPropia:
    """Envuelve al TestClient para que CADA peticion salga de una direccion
    distinta.

    Sin esto la suite se envenena sola: Preferendum limita por IP y, tras unas
    pocas altas seguidas, empieza a devolver 429 -y en las rutas /admin/*,
    un senuelo con datos falsos en vez de un 403 honesto-. Las dos cosas son
    el escudo funcionando como debe; el error seria interpretar sus respuestas
    como si fueran las de la aplicacion.
    """

    def __init__(self, app):
        self._c = TestClient(app)

    @staticmethod
    def _ip():
        return '10.%d.%d.%d' % (random.randint(1, 250), random.randint(1, 250),
                                random.randint(1, 250))

    def _llamar(self, metodo, ruta, **kw):
        cabeceras = dict(kw.pop('headers', {}) or {})
        cabeceras.setdefault('X-Forwarded-For', self._ip())
        return getattr(self._c, metodo)(ruta, headers=cabeceras, **kw)

    def get(self, ruta, **kw):
        return self._llamar('get', ruta, **kw)

    def post(self, ruta, **kw):
        return self._llamar('post', ruta, **kw)


class RecorridoBase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.c = _ClienteConIPPropia(main.app)

    def _registrar_votante(self):
        em = _correo('votante')
        r = self.c.post('/voter/register', json={
            'name': 'Votante Recorrido', 'email': em, 'password': CLAVE, 'country': 'CL',
            'phone': '+5690000' + str(random.randint(1000, 9999)), 'national_id': _rut(),
            'gender': 'otro', 'dob': '1990-01-01', 'commune': 'Santiago',
            'profession': 'ingeniero', 'cargo': 'analista', 'lang': 'es'})
        self.assertEqual(r.status_code, 200, r.text[:200])
        return em, r.json()['token'], r.json()['user']['id']

    def _registrar_organizador_empresa(self):
        em = _correo('organizador')
        r = self.c.post('/organizer/register', json={
            'name': 'Representante Recorrido', 'email': em, 'password': CLAVE,
            'country': 'CL', 'phone': '+5690000' + str(random.randint(1000, 9999)),
            'national_id': _rut(), 'organization': 'Empresa Recorrido SpA',
            'tax_id': '76.111.222-3', 'cargo': 'gerente', 'profession': 'ingeniero',
            'org_type': 'company'})
        self.assertEqual(r.status_code, 200, r.text[:200])
        j = r.json()
        return em, j['token'], j['user']['id']

    def _hacer_administrador(self, user_id):
        """Nombra la cuenta como administradora general.

        3 DIC 2026 — antes bastaba con escribir role='admin' en la fila.
        Desde que JC pidio que la administracion falle cerrada, la unica
        fuente es la lista nominal PREFY_ADMIN_ACCOUNTS: se nombra la
        cuenta por id Y correo, que es lo que hara produccion. El rol se
        sigue poniendo porque otras partes de la suite lo usan.

        Nunca toca produccion: la suite corre contra la base desechable de
        la propia ejecucion y una variable de entorno de este proceso.
        """
        s = main.SessionLocal()
        try:
            u = s.query(main.User).filter(main.User.id == user_id).first()
            u.role = 'admin'
            u.email_verified = True
            s.commit()
            correo = u.email
        finally:
            s.close()
        self._lista_previa = os.environ.get('PREFY_ADMIN_ACCOUNTS')
        os.environ['PREFY_ADMIN_ACCOUNTS'] = f'{user_id}:{correo}'
        self.addCleanup(self._restaurar_lista_administrativa)

    def _restaurar_lista_administrativa(self):
        if getattr(self, '_lista_previa', None) is None:
            os.environ.pop('PREFY_ADMIN_ACCOUNTS', None)
        else:
            os.environ['PREFY_ADMIN_ACCOUNTS'] = self._lista_previa

    def _aprobar_organizador(self, user_id):
        """Deja el perfil en 'approved' directamente en la base desechable.

        Es el atajo equivalente a que un administrador ya hubiera decidido;
        la decision en si tiene sus propias pruebas mas arriba. Sin esto, las
        comprobaciones sobre la consulta creada se saltaban, que es
        exactamente lo que no queremos de una prueba de regresion.
        """
        s = main.SessionLocal()
        try:
            p = s.query(main.OrganizerProfile).filter(
                main.OrganizerProfile.user_id == user_id).first()
            if p is not None:
                p.status = 'approved'
            u = s.query(main.User).filter(main.User.id == user_id).first()
            if u is not None:
                u.email_verified = True
            s.commit()
        finally:
            s.close()

    def _organizador_aprobado(self):
        em, tok, uid = self._registrar_organizador_empresa()
        self._aprobar_organizador(uid)
        return em, tok, uid

    def _auth(self, token):
        return {'Authorization': f'Bearer {token}'}


class TestSolicitudesDeAcceso(RecorridoBase):
    """Puntos 2 del encargo: como se pide acceso a CREAR CONSULTA y CAMPANAS."""

    def test_solicitud_de_organizador_queda_pendiente(self):
        _, tok, _ = self._registrar_organizador_empresa()
        r = self.c.get('/organizer/status', headers=self._auth(tok))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['status'], 'pending',
                         'una solicitud nueva de empresa no puede nacer aprobada')

    def test_solicitud_de_anunciante_exige_categoria_de_empresa(self):
        r = self.c.post('/marketer/register', json={
            'name': 'Anunciante Recorrido', 'email': _correo('anunciante'),
            'password': CLAVE, 'national_id': _rut(), 'country': 'CL',
            'org_type': 'company', 'company_name': 'Agencia Recorrido Ltda',
            'company_rut': '77.333.444-5', 'cargo': 'gerente'})
        self.assertEqual(r.status_code, 403)
        self.assertIn('categor', r.json()['detail'].lower())

    def test_solicitud_de_anunciante_completa_se_acepta(self):
        r = self.c.post('/marketer/register', json={
            'name': 'Anunciante Recorrido', 'email': _correo('anunciante'),
            'password': CLAVE, 'national_id': _rut(), 'country': 'CL',
            'org_type': 'company', 'is_supervisor': True,
            'company_name': 'Agencia Recorrido Ltda', 'company_rut': '77.333.444-5',
            'business_category': 'tecnologia', 'cargo': 'gerente', 'lang': 'es'})
        self.assertEqual(r.status_code, 200, r.text[:200])


class TestAdministracionYPermisos(RecorridoBase):
    """Punto 1: solo el rol entra, y las decisiones piden segundo factor."""

    def test_solo_el_rol_administrativo_entra(self):
        _, tok_admin, uid = self._registrar_votante()
        self._hacer_administrador(uid)
        _, tok_ciudadano, _ = self._registrar_votante()
        _, tok_empresa, _ = self._registrar_organizador_empresa()

        self.assertEqual(
            self.c.get('/admin/accreditation/pending', headers=self._auth(tok_admin)).status_code,
            200, 'el administrador debe entrar')
        for nombre, tok in (('ciudadano', tok_ciudadano), ('representante', tok_empresa)):
            with self.subTest(quien=nombre):
                self.assertEqual(
                    self.c.get('/admin/accreditation/pending',
                               headers=self._auth(tok)).status_code, 403,
                    f'un {nombre} con sesion valida no puede entrar: se exige el ROL')
        self.assertEqual(self.c.get('/admin/accreditation/pending').status_code, 403,
                         'sin sesion tampoco')

    def test_la_decision_exige_segundo_factor(self):
        _, tok_admin, uid = self._registrar_votante()
        self._hacer_administrador(uid)
        _, _, uid_org = self._registrar_organizador_empresa()
        r = self.c.post('/admin/accreditation/decide', headers=self._auth(tok_admin), json={
            'tipo': 'organizador', 'user_id': uid_org, 'decision': 'approved',
            'motivo': 'prueba', 'decidido_por': 'suite'})
        self.assertEqual(r.status_code, 403)
        self.assertIn('codigo', r.json()['detail'].lower())

    def test_sin_segundo_factor_el_permiso_no_cambia(self):
        """No basta con devolver 403: el estado no puede quedar a medias."""
        _, tok_admin, uid = self._registrar_votante()
        self._hacer_administrador(uid)
        _, tok_org, uid_org = self._registrar_organizador_empresa()
        self.c.post('/admin/accreditation/decide', headers=self._auth(tok_admin), json={
            'tipo': 'organizador', 'user_id': uid_org, 'decision': 'approved',
            'motivo': 'prueba', 'decidido_por': 'suite'})
        r = self.c.get('/organizer/status', headers=self._auth(tok_org))
        self.assertEqual(r.json()['status'], 'pending',
                         'una decision rechazada por falta de codigo no puede aprobar igual')


class TestEstadoDeLaConsultaCoherente(RecorridoBase):
    """La regresion corregida el 2 de diciembre de 2026: la API informaba
    `live` mientras la base guardaba `draft`."""

    def test_lo_informado_coincide_con_lo_almacenado(self):
        _, tok, _ = self._organizador_aprobado()
        r = self.c.post('/organizer/consultations', headers=self._auth(tok), json={
            'title': f'Consulta de recorrido {_sufijo(5)}',
            'description': 'Creada por la suite automatizada. Base desechable.',
            'options': ['Si', 'No'], 'country': 'CL', 'closes_at': '2027-12-31'})
        self.assertEqual(r.status_code, 200,
                         f'un organizador aprobado debe poder crear: {r.text[:160]}')
        informado = r.json()['consultation']['status']

        s = main.SessionLocal()
        try:
            fila = s.query(main.Debate).filter(
                main.Debate.id == r.json()['consultation']['id']).first()
            almacenado = fila.status
        finally:
            s.close()

        self.assertEqual(
            informado, almacenado,
            f'la API informa "{informado}" y la base guarda "{almacenado}": '
            'exactamente la incoherencia que se corrigio')

    def test_un_borrador_nunca_se_informa_como_vivo(self):
        _, tok, _ = self._organizador_aprobado()
        r = self.c.post('/organizer/consultations', headers=self._auth(tok), json={
            'title': f'Consulta en borrador {_sufijo(5)}',
            'description': 'Creada por la suite automatizada.',
            'options': ['A', 'B'], 'country': 'CL', 'closes_at': '2027-12-31'})
        self.assertEqual(r.status_code, 200, r.text[:160])
        j = r.json()
        if j['moderation']['decision'] != 'approved':
            self.assertNotEqual(
                j['consultation']['status'], 'live',
                'la moderacion no aprobo, asi que no puede informarse como viva')


class TestBarrerasDelVotoIntactas(RecorridoBase):
    """Punto 6: nada de esto se debilita. Se comprueba que BLOQUEA."""

    def test_votar_sin_token_facial_se_rechaza(self):
        _, tok, _ = self._registrar_votante()
        r = self.c.post('/debates/1/vote', headers=self._auth(tok), json={'option': 'Si'})
        self.assertIn(r.status_code, (400, 401, 403, 404),
                      'un voto sin verificacion facial jamas puede aceptarse')
        self.assertNotEqual(r.status_code, 200)

    def test_pedir_token_facial_exige_identidad_verificada(self):
        _, tok, _ = self._registrar_votante()
        r = self.c.post('/debates/1/face-token', headers=self._auth(tok),
                        files={'file': ('x.jpg', b'\xff\xd8\xff\xdb' + b'0' * 64, 'image/jpeg')})
        self.assertNotEqual(r.status_code, 200)


class TestProteccionEntreAnunciantes(RecorridoBase):
    """Punto 3: un anunciante no puede ver las campanas de otro."""

    def test_sin_sesion_no_se_listan_campanas_de_nadie(self):
        r = self.c.get('/advertiser/campaigns', params={'email': 'otro@example.invalid'})
        self.assertEqual(r.status_code, 403)

    def test_con_sesion_no_se_pueden_pedir_las_de_otro_correo(self):
        _, tok, _ = self._registrar_votante()
        r = self.c.get('/advertiser/campaigns', params={'email': 'ajeno@example.invalid'},
                       headers=self._auth(tok))
        self.assertNotEqual(r.status_code, 200,
                            'pedir el correo de otro no puede devolver sus campanas')


class TestPortalesYSalud(RecorridoBase):

    def test_las_paginas_publicas_responden(self):
        for ruta in ('/', '/voter', '/organizers', '/marketers', '/organizer-panel',
                     '/lang.js', '/prefy-video.js', '/prefy-video.css'):
            with self.subTest(ruta=ruta):
                self.assertEqual(self.c.get(ruta).status_code, 200)

    def test_la_raiz_sirve_html_no_json(self):
        """Lo que test_system.py daba por hecho y llevaba tiempo sin ser cierto."""
        r = self.c.get('/')
        self.assertIn('html', r.headers.get('content-type', '').lower())

    def test_salud_del_servicio(self):
        j = self.c.get('/health').json()
        self.assertEqual(j['status'], 'ok')
        self.assertEqual(j['db'], 'ok')


if __name__ == '__main__':
    unittest.main()
