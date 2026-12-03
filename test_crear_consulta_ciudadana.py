# -*- coding: utf-8 -*-
"""CREAR CONSULTA: un ciudadano entra con su sesion; una empresa, acreditada.

EL DEFECTO, CONTADO POR JC el 3 de diciembre de 2026: con la sesion ya
abierta en Preferendum, entrar en CREAR CONSULTA volvia a pedir correo y
contrasena; al darlos respondia que no tenia cuenta de organizador; y si
en cambio pulsaba CREAR CUENTA con esos mismos datos, entraba. La unica
forma de pasar era concederse a si mismo otro rol.

Tenia tres causas encadenadas, y cada una tiene aqui sus pruebas:

  1. /organizer/login exigia `role in ('organizer','admin')`, asi que un
     ciudadano rebotaba en la puerta.
  2. /organizer/register, al reconocer el correo, hacia
     `existing.role = 'organizer'`: la puerta se abria cambiandose la
     etiqueta, no presentando una credencial.
  3. Y la puerta miraba esa etiqueta en vez de la ACREDITACION. POST
     /organizers/debates -la ruta que el portal usa de verdad- comprobaba
     solo el rol: ni perfil aprobado, ni moderacion. De modo que el
     recorrido «crear cuenta -> role=organizer -> publicar» se saltaba
     entera la verificacion de representacion empresarial.

LO QUE SE FIJA AQUI, y es la regla de producto:

  · consulta CIUDADANA  -> cualquier persona con sesion valida;
  · consulta EMPRESARIAL -> perfil de organizacion APROBADO por
    Preferendum, y hasta entonces 403 con el motivo.

Ninguno de los dos casos concede permisos administrativos.
"""
import os
import unittest
import uuid

os.environ.setdefault('DATABASE_URL', 'sqlite:///./test_crear_consulta.db')
os.environ.setdefault('ADMIN_SECRET', 'solo-pruebas')
os.environ.setdefault('JWT_SECRET', 'solo-pruebas')
os.environ.setdefault('SCHEDULER_DISABLED', '1')

import main
from fastapi.testclient import TestClient

ADMIN = os.environ['ADMIN_SECRET']


def _uniq(p=''):
    return f'{p}{uuid.uuid4().hex[:10]}'


def _ip():
    """Cada peticion desde una direccion distinta.

    El escudo del servidor bloquea una IP tras varios intentos contra
    /admin/* y a partir de ahi responde 200 con datos FABRICADOS. Sin esto
    la suite se envenena sola y mide un señuelo.
    """
    import random
    return {'X-Forwarded-For': '10.%d.%d.%d' % (random.randint(1, 250),
                                                random.randint(1, 250),
                                                random.randint(1, 250))}


def _rut():
    import random
    n = random.randint(5_000_000, 24_999_999)
    s, m = 0, 2
    for d in reversed(str(n)):
        s += int(d) * m
        m = 3 if m == 7 else m + 1
    r = 11 - (s % 11)
    return f"{n}-{ {11: '0', 10: 'K'}.get(r, str(r)) }".replace(' ', '')


class Base(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        main.Base.metadata.create_all(bind=main.engine)
        cls.client = TestClient(main.app)

    def setUp(self):
        self.db = main.SessionLocal()

    def tearDown(self):
        self.db.close()

    # ── utilidades ───────────────────────────────────────────────────
    def ciudadano(self):
        """Una persona registrada por el portal del votante, como cualquiera."""
        correo = f'{_uniq("c.")}@example.invalid'
        r = self.client.post('/voter/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'country': 'CL',
            'phone': '+5693333' + _uniq()[:4].translate(str.maketrans('abcdef', '123456')),
            'national_id': _rut(), 'gender': 'otro', 'dob': '1990-01-01',
            'commune': 'Santiago', 'profession': 'profesor', 'cargo': 'otro',
            'lang': 'es'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        d = r.json()
        return correo, d['token'], d['user']['id']

    def cab(self, token):
        return {**_ip(), 'Authorization': f'Bearer {token}'}

    def consulta(self, **extra):
        cuerpo = {
            'title': _uniq('Consulta '), 'context': 'Contexto de prueba.',
            'options': ['Alternativa A', 'Alternativa B'],
            'closes_at': '2027-06-30T23:59:59', 'scope_country': 'CL',
            'creator_type': 'citizen',
        }
        cuerpo.update(extra)
        return cuerpo

    def rol_guardado(self, uid):
        return self.db.query(main.User.role).filter(main.User.id == uid).scalar()

    def perfil(self, uid):
        self.db.expire_all()
        return self.db.query(main.OrganizerProfile).filter(
            main.OrganizerProfile.user_id == uid).first()


# ══════════════════════════════════════════════════════════════════════
# A. EL CIUDADANO, CON SU SESION DE SIEMPRE
# ══════════════════════════════════════════════════════════════════════

class TestA_ElCiudadanoEntraConSuSesion(Base):

    def test_A1_la_sesion_de_preferendum_sirve_en_crear_consulta(self):
        """No se le pide correo ni contrasena otra vez: /organizer/status
        responde con el token que ya tiene."""
        _, tok, _ = self.ciudadano()
        r = self.client.get('/organizer/status', headers=self.cab(tok))
        self.assertEqual(r.status_code, 200, r.text[:300])
        d = r.json()
        self.assertTrue(d['can_create_consultations'])
        self.assertFalse(d['can_create_company_consultations'])
        self.assertTrue(d['puede_solicitar_cuenta_empresarial'])

    def test_A2_antes_esto_respondia_404_y_obligaba_a_registrarse(self):
        """La ruta exigia un OrganizerProfile preexistente y devolvia 404 a
        quien no lo tuviera; el portal lo leia como «cuenta sin acreditar»
        y empujaba al registro. Ahora el perfil de persona se crea solo."""
        _, tok, uid = self.ciudadano()
        self.assertIsNone(self.perfil(uid), 'no deberia tener perfil aun')
        self.client.get('/organizer/status', headers=self.cab(tok))
        p = self.perfil(uid)
        self.assertIsNotNone(p, 'no se le creo el perfil de persona')
        self.assertEqual(p.org_type, 'person')
        self.assertEqual(p.status, 'approved',
                         'una persona no acredita ninguna representacion ajena')

    def test_A3_el_login_de_organizador_ya_no_rebota_al_ciudadano(self):
        """Aqui salia «No tienes cuenta de organizador» con un 403."""
        correo, _, _ = self.ciudadano()
        r = self.client.post('/organizer/login', headers=_ip(),
                             json={'email': correo, 'password': 'Laboratorio2026!'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertIn('token', r.json())

    def test_A4_publica_una_consulta_ciudadana_sin_cambiar_de_rol(self):
        _, tok, uid = self.ciudadano()
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta())
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertTrue((r.json().get('debate') or {}).get('id'))
        self.assertEqual(self.rol_guardado(uid), 'voter',
                         'publicar una consulta no puede cambiarle el rol')

    def test_A5_y_la_ve_en_su_propio_listado(self):
        """Las rutas de gestion exigian rol de organizador, asi que un
        ciudadano publicaba y despues no podia ni listar lo suyo."""
        _, tok, _ = self.ciudadano()
        self.client.post('/organizers/debates', headers=self.cab(tok),
                         json=self.consulta())
        for ruta, clave in (('/organizer/consultations', 'consultations'),
                            ('/organizers/me/debates', 'debates')):
            r = self.client.get(ruta, headers=self.cab(tok))
            self.assertEqual(r.status_code, 200, f'{ruta}: {r.text[:200]}')
            self.assertGreaterEqual(len(r.json()[clave]), 1, ruta)

    def test_A6_las_dos_rutas_de_creacion_se_comportan_igual(self):
        """Habia DOS puertas para lo mismo y una era mas floja:
        /organizers/debates no exigia perfil ni pasaba por moderacion,
        mientras /organizer/consultations hacia las dos cosas. Y la floja
        era justo la que usa el portal."""
        _, tok, _ = self.ciudadano()
        r1 = self.client.post('/organizers/debates', headers=self.cab(tok),
                              json=self.consulta())
        r2 = self.client.post('/organizer/consultations', headers=self.cab(tok),
                              json=self.consulta())
        self.assertEqual(r1.status_code, r2.status_code)
        # La ruta del portal tiene que devolver tambien el veredicto de
        # moderacion: si no lo trae, es que no paso por ella.
        self.assertIn('moderation', r1.json(),
                      '/organizers/debates no pasa por moderacion')
        self.assertIn('decision', r1.json()['moderation'])

    def test_A7_la_moderacion_sigue_decidiendo_si_se_publica(self):
        """Control existente que no puede perderse al unificar las rutas."""
        _, tok, _ = self.ciudadano()
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta())
        consulta = r.json()['debate']
        decision = r.json()['moderation']['decision']
        esperado = 'live' if decision == 'approved' else 'draft'
        fila = self.db.query(main.Debate).filter(
            main.Debate.id == consulta['id']).first()
        self.assertEqual(fila.status, esperado,
                         'el estado de publicacion no sigue a la moderacion')
        self.assertTrue(
            self.db.query(main.ConsultationModerationLog).filter(
                main.ConsultationModerationLog.debate_id == consulta['id']).first(),
            'no quedo registro de moderacion')

    def test_A8_el_anonimato_del_ciudadano_sobrevive_a_la_unificacion(self):
        """is_anonymous solo existia en la ruta floja. Al unificar habia que
        llevarlo a la que queda, o la casilla «publicar de forma anonima»
        dejaba de tener efecto sin que nada avisara."""
        _, tok, _ = self.ciudadano()
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(is_anonymous=True))
        self.assertEqual(r.status_code, 200, r.text[:300])
        fila = self.db.query(main.Debate).filter(
            main.Debate.id == r.json()['debate']['id']).first()
        self.assertTrue(fila.is_anonymous)


# ══════════════════════════════════════════════════════════════════════
# B. LA EMPRESA, SOLO ACREDITADA
# ══════════════════════════════════════════════════════════════════════

class TestB_LaEmpresaExigeAcreditacion(Base):

    def test_B1_un_ciudadano_no_publica_en_nombre_de_una_empresa(self):
        _, tok, _ = self.ciudadano()
        for tipo in ('organization', 'company', 'public'):
            with self.subTest(creator_type=tipo):
                r = self.client.post('/organizers/debates', headers=self.cab(tok),
                                     json=self.consulta(creator_type=tipo,
                                                        inst_name='Empresa Ajena SpA'))
                self.assertEqual(r.status_code, 403, f'{tipo}: {r.text[:200]}')

    def test_B2_un_creator_type_desconocido_tambien_exige_acreditacion(self):
        """La regla es por EXCLUSION. Al revés -comparar con el literal
        'organization'- un valor nuevo o inventado se colaba como consulta
        ciudadana. Me paso: el portal manda 'company' y se colaba."""
        _, tok, _ = self.ciudadano()
        for tipo in ('ONG', 'foundation', 'cualquier-cosa', 'ORGANIZATION'):
            with self.subTest(creator_type=tipo):
                r = self.client.post('/organizers/debates', headers=self.cab(tok),
                                     json=self.consulta(creator_type=tipo))
                self.assertEqual(r.status_code, 403, f'{tipo}: {r.text[:200]}')

    def test_B3_solicitar_la_cuenta_deja_el_perfil_pendiente_sin_ascender_rol(self):
        correo, tok, uid = self.ciudadano()
        r = self.client.post('/organizer/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'org_type': 'company',
            'country': 'CL', 'company_name': 'Horizonte SpA',
            'company_rut': '76.123.456-K', 'cargo': 'gerente',
            'is_supervisor': True})
        self.assertEqual(r.status_code, 200, r.text[:300])
        p = self.perfil(uid)
        self.assertEqual(p.org_type, 'company')
        self.assertEqual(p.status, 'pending', 'una organizacion no se autoaprueba')
        self.assertFalse(p.is_supervisor, 'se autoacredito como supervisor')
        self.assertEqual(self.rol_guardado(uid), 'voter',
                         'CREAR CUENTA volvio a ascender el rol')

    def test_B4_pendiente_sigue_sin_poder_y_el_motivo_lo_explica(self):
        correo, tok, uid = self.ciudadano()
        self.client.post('/organizer/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'org_type': 'company',
            'country': 'CL', 'company_name': 'Horizonte SpA',
            'cargo': 'gerente', 'is_supervisor': True})
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(creator_type='organization'))
        self.assertEqual(r.status_code, 403)
        self.assertIn('pendiente', r.text.lower())

    def test_B5_pero_mientras_espera_sigue_publicando_como_ciudadano(self):
        """Pedir una cuenta empresarial no puede quitarle a nadie su voz."""
        correo, tok, _ = self.ciudadano()
        self.client.post('/organizer/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'org_type': 'company',
            'country': 'CL', 'company_name': 'Horizonte SpA',
            'cargo': 'gerente', 'is_supervisor': True})
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta())
        self.assertEqual(r.status_code, 200, r.text[:300])

    def test_B6_la_solicitud_llega_a_la_bandeja_del_administrador(self):
        correo, _, uid = self.ciudadano()
        self.client.post('/organizer/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'org_type': 'company',
            'country': 'CL', 'company_name': 'Horizonte SpA',
            'cargo': 'gerente', 'is_supervisor': True})
        r = self.client.get('/admin/accreditation/solicitudes?estado=pending',
                            headers={**_ip(), 'X-Admin-Secret': ADMIN})
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertTrue([s for s in r.json()['solicitudes'] if s['user_id'] == uid],
                        'la solicitud no aparece en la bandeja de revision')

    def test_B7_el_asistente_del_portal_tambien_la_envia_a_revision(self):
        """/organizer/empresa-verify avisaba al JEFE del solicitante y nada
        mas: el perfil seguia siendo de persona y aprobado, asi que la
        solicitud no llegaba nunca a Preferendum. Las dos autorizaciones
        hacen falta."""
        _, tok, uid = self.ciudadano()
        r = self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                             json={'full_name': 'Persona Prueba', 'rut': _rut(),
                                   'company_name': 'Horizonte SpA',
                                   'boss_email': 'jefe@example.invalid',
                                   'consent': True, 'cargo': 'gerente'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        p = self.perfil(uid)
        self.assertTrue(main._es_organizacion(p.org_type))
        self.assertEqual(p.status, 'pending')
        self.assertFalse(r.json().get('puede_crear_consultas_empresariales'))

    def test_B8_aprobada_por_el_administrador_ya_publica_como_empresa(self):
        correo, tok, uid = self.ciudadano()
        self.client.post('/organizer/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'org_type': 'company',
            'country': 'CL', 'company_name': 'Horizonte SpA',
            'company_rut': '76.123.456-K', 'cargo': 'gerente',
            'is_supervisor': True})
        r = self.client.post('/admin/accreditation/decide',
                             headers={**_ip(), 'X-Admin-Secret': ADMIN},
                             json={'tipo': 'organizador', 'user_id': uid,
                                   'decision': 'approved',
                                   'motivo': 'Antecedentes comprobados',
                                   'decidido_por': 'pruebas',
                                   'crear_empresa': {'country': 'CL',
                                                     'tax_id': '76.123.456-K',
                                                     'name': 'Horizonte SpA'}})
        self.assertEqual(r.status_code, 200, r.text[:300])
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(creator_type='organization',
                                                inst_name='Horizonte SpA'))
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertNotEqual(self.rol_guardado(uid), 'admin',
                            'acreditar una empresa no concede administracion')


# ══════════════════════════════════════════════════════════════════════
# C. LO QUE NO PUEDE ROMPERSE
# ══════════════════════════════════════════════════════════════════════

class TestC_LoQueNoPuedeRomperse(Base):

    def test_C1_sin_sesion_no_se_crea_nada(self):
        for ruta in ('/organizers/debates', '/organizer/consultations'):
            with self.subTest(ruta=ruta):
                r = self.client.post(ruta, headers=_ip(), json=self.consulta())
                self.assertIn(r.status_code, (401, 403), f'{ruta}: {r.status_code}')

    def test_C2_la_propiedad_sigue_decidiendo_lo_que_se_ve(self):
        """Se quito el filtro por rol de las rutas de gestion. Lo que tenia
        que seguir en pie -y sigue- es el filtro por propietario."""
        _, tok_a, _ = self.ciudadano()
        _, tok_b, _ = self.ciudadano()
        r = self.client.post('/organizers/debates', headers=self.cab(tok_a),
                             json=self.consulta())
        did = r.json()['debate']['id']
        for metodo, ruta in ((self.client.get, f'/organizers/debates/{did}/results'),
                             (self.client.put, f'/organizers/debates/{did}/close')):
            resp = metodo(ruta, headers=self.cab(tok_b))
            self.assertEqual(resp.status_code, 404,
                             f'{ruta} deja ver o tocar lo ajeno')

    def test_C3_los_codigos_de_recompensa_ajenos_ya_no_se_cuentan(self):
        """Esta ruta era la unica de las seis que NO filtraba por
        propietario: devolvia cuantos premios ofrece y lleva repartidos
        cualquier consulta, con solo poner su id."""
        _, tok_a, _ = self.ciudadano()
        _, tok_b, _ = self.ciudadano()
        r = self.client.post('/organizers/debates', headers=self.cab(tok_a),
                             json=self.consulta())
        did = r.json()['debate']['id']
        propia = self.client.get(
            f'/organizer/consultations/{did}/reward-codes/status',
            headers=self.cab(tok_a))
        ajena = self.client.get(
            f'/organizer/consultations/{did}/reward-codes/status',
            headers=self.cab(tok_b))
        self.assertEqual(propia.status_code, 200)
        self.assertEqual(ajena.status_code, 404, ajena.text[:200])

    def test_C4_el_administrador_sigue_pudiendo_todo(self):
        _, tok, uid = self.ciudadano()
        self.db.query(main.User).filter(main.User.id == uid).update({'role': 'admin'})
        self.db.commit()
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(creator_type='organization',
                                                inst_name='Cualquiera SA'))
        self.assertEqual(r.status_code, 200, r.text[:300])


if __name__ == '__main__':
    unittest.main()
