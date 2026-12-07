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
                                   # El pais y el numero tributario de la
                                   # EMPRESA pasan a ser obligatorios: son lo
                                   # que la identifica, y sin ellos la
                                   # solicitud llegaba al panel «sin
                                   # identificar» y no se podia aprobar. Lo
                                   # encontro JC el 6 de diciembre probando
                                   # desde su telefono.
                                   'country': 'CL',
                                   'company_rut': '76.123.456-K',
                                   'boss_email': 'jefe@example.invalid',
                                   'consent': True, 'cargo': 'gerente'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        p = self.perfil(uid)
        self.assertTrue(main._es_organizacion(p.org_type))
        self.assertEqual(p.status, 'pending')
        self.assertFalse(r.json().get('puede_crear_consultas_empresariales'))
        # Y llega IDENTIFICADA, que es la mitad que faltaba: una solicitud
        # sin empresa vinculada es una que nadie puede aprobar.
        self.assertTrue(r.json().get('empresa_identificada'))
        self.assertIsNotNone(p.company_id)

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
# B bis. NADIE FIRMA EN NOMBRE DE OTRO
# ══════════════════════════════════════════════════════════════════════
#
# Señalado por JC: no basta con decidir quien puede PUBLICAR una consulta
# empresarial; hay que impedir tambien que una consulta se MODIFIQUE para
# representar a otra empresa. Tenia razon y habia dos huecos, no uno: el
# nombre de quien convoca -`inst_name`, que es lo que ve el votante- se
# tomaba tal cual del formulario al crear Y al editar.

class TestBbis_NadieFirmaEnNombreDeOtro(Base):

    def _empresa_acreditada(self, razon='Constructora Andes SpA'):
        correo, tok, uid = self.ciudadano()
        self.client.post('/organizer/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'org_type': 'company',
            'country': 'CL', 'company_name': razon,
            'company_rut': '76.123.456-K', 'cargo': 'gerente',
            'is_supervisor': True})
        r = self.client.post('/admin/accreditation/decide',
                             headers={**_ip(), 'X-Admin-Secret': ADMIN},
                             json={'tipo': 'organizador', 'user_id': uid,
                                   'decision': 'approved', 'motivo': 'ok',
                                   'decidido_por': 'pruebas',
                                   'crear_empresa': {'country': 'CL',
                                                     'tax_id': '76.123.456-K',
                                                     'name': razon}})
        self.assertEqual(r.status_code, 200, r.text[:200])
        return correo, tok, uid

    def test_Bb1_un_ciudadano_no_firma_una_consulta_con_nombre_de_empresa(self):
        """EL HUECO AL CREAR: una consulta CIUDADANA -que cualquiera puede
        publicar- salia firmada con el nombre que se escribiera."""
        _, tok, _ = self.ciudadano()
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(inst_name='Volkswagen Chile'))
        self.assertEqual(r.status_code, 403, r.text[:300])
        self.assertEqual(
            self.db.query(main.Debate).filter(
                main.Debate.inst_name == 'Volkswagen Chile').count(), 0,
            'quedo publicada una consulta firmada por una empresa ajena')

    def test_Bb2_firmar_con_el_propio_nombre_si_se_permite(self):
        _, tok, uid = self.ciudadano()
        yo = self.db.query(main.User.name).filter(main.User.id == uid).scalar()
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(inst_name=yo))
        self.assertEqual(r.status_code, 200, r.text[:300])

    def test_Bb3_sin_nombre_se_firma_con_el_de_la_persona(self):
        _, tok, uid = self.ciudadano()
        yo = self.db.query(main.User.name).filter(main.User.id == uid).scalar()
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(inst_name=''))
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.json()['debate']['inst_name'], yo)

    def test_Bb4_EDITAR_no_es_la_puerta_de_atras_de_crear(self):
        """EL HUECO PEOR: publicar una consulta ciudadana legitima y
        renombrarla despues. La consulta ya estaba publicada y visible
        cuando cambiaba de firma."""
        _, tok, uid = self.ciudadano()
        yo = self.db.query(main.User.name).filter(main.User.id == uid).scalar()
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(inst_name=yo))
        did = r.json()['debate']['id']

        r = self.client.put(f'/organizers/debates/{did}', headers=self.cab(tok),
                            json=self.consulta(inst_name='Volkswagen Chile'))
        self.assertEqual(r.status_code, 403, r.text[:300])
        self.db.expire_all()
        fila = self.db.query(main.Debate).filter(main.Debate.id == did).first()
        self.assertEqual(fila.inst_name, yo,
                         'la consulta cambio de firma tras publicarse')

    def test_Bb5_tampoco_cambiando_el_tipo_al_editar(self):
        _, tok, uid = self.ciudadano()
        yo = self.db.query(main.User.name).filter(main.User.id == uid).scalar()
        did = self.client.post('/organizers/debates', headers=self.cab(tok),
                               json=self.consulta(inst_name=yo)
                               ).json()['debate']['id']
        r = self.client.put(f'/organizers/debates/{did}', headers=self.cab(tok),
                            json=self.consulta(creator_type='organization',
                                               inst_name='Volkswagen Chile'))
        self.assertEqual(r.status_code, 403, r.text[:300])

    def test_Bb6_una_empresa_acreditada_firma_con_la_suya(self):
        _, tok, _ = self._empresa_acreditada('Constructora Andes SpA')
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(creator_type='organization',
                                                inst_name='Constructora Andes SpA'))
        self.assertEqual(r.status_code, 200, r.text[:300])

    def test_Bb7_pero_NO_con_la_de_otra_empresa(self):
        """Acreditada no es un cheque en blanco: lo es para SU empresa."""
        _, tok, _ = self._empresa_acreditada('Constructora Andes SpA')
        for ajena in ('Volkswagen Chile', 'Clinica del Valle Ltda', 'Nike'):
            with self.subTest(empresa=ajena):
                r = self.client.post('/organizers/debates', headers=self.cab(tok),
                                     json=self.consulta(creator_type='organization',
                                                        inst_name=ajena))
                self.assertEqual(r.status_code, 403, r.text[:200])
                self.assertIn('acreditada para representar', r.text)

    def test_Bb8_ni_renombrando_despues_una_consulta_suya(self):
        _, tok, _ = self._empresa_acreditada('Constructora Andes SpA')
        did = self.client.post(
            '/organizers/debates', headers=self.cab(tok),
            json=self.consulta(creator_type='organization',
                               inst_name='Constructora Andes SpA')
        ).json()['debate']['id']
        r = self.client.put(f'/organizers/debates/{did}', headers=self.cab(tok),
                            json=self.consulta(creator_type='organization',
                                               inst_name='Volkswagen Chile'))
        self.assertEqual(r.status_code, 403, r.text[:300])
        self.db.expire_all()
        fila = self.db.query(main.Debate).filter(main.Debate.id == did).first()
        self.assertEqual(fila.inst_name, 'Constructora Andes SpA')

    def test_Bb10_sin_razon_social_registrada_no_se_firma_nada(self):
        """Una acreditacion que no dice A QUIEN acredita no acredita.

        La primera version dejaba pasar cualquier nombre cuando el perfil
        no tenia razon social registrada, razonando que a un perfil
        historico no se le puede contrastar nada. JC lo rechazo: eso
        convierte «no hay dato» en «vale cualquier dato», que es la peor
        lectura posible de un hueco en los antecedentes. El arreglo es
        completar la acreditacion, no firmar a ciegas.
        """
        _, tok, uid = self.ciudadano()
        # Un perfil de organizacion aprobado pero sin razon social ni
        # empresa vinculada: el caso historico exacto.
        self.db.add(main.OrganizerProfile(
            user_id=uid, org_type='company', status='approved',
            is_supervisor=False, company_name=''))
        self.db.commit()
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(creator_type='organization',
                                                inst_name='Lo Que Sea SA'))
        self.assertEqual(r.status_code, 403, r.text[:300])
        self.assertIn('incompleta', r.text.lower())

    def test_Bb11_una_empresa_acreditada_no_puede_renombrarse_sola(self):
        """SI LA RAZON SOCIAL AUTORIZA LA FIRMA, NO PUEDE SER EDITABLE.

        De poco serviria exigir que el nombre case con el acreditado si el
        propio interesado pudiera reescribirlo. Se intenta por las dos
        rutas que escriben ese campo.
        """
        correo, tok, uid = self._empresa_acreditada('Constructora Andes SpA')

        self.client.post('/organizer/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'org_type': 'company',
            'country': 'CL', 'company_name': 'Volkswagen Chile',
            'cargo': 'gerente', 'is_supervisor': True})
        self.client.post('/organizer/empresa-verify', headers=self.cab(tok),
                         json={'full_name': 'Persona Prueba', 'rut': _rut(),
                               'company_name': 'Volkswagen Chile',
                               'boss_email': 'jefe@example.invalid',
                               'consent': True, 'cargo': 'gerente'})

        self.db.expire_all()
        p = self.db.query(main.OrganizerProfile).filter(
            main.OrganizerProfile.user_id == uid).first()
        self.assertEqual(p.company_name, 'Constructora Andes SpA',
                         'una empresa acreditada se reescribio la razon social')
        self.assertEqual(p.status, 'approved',
                         'y ademas perdio o cambio su estado')

        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(creator_type='organization',
                                                inst_name='Volkswagen Chile'))
        self.assertEqual(r.status_code, 403, r.text[:300])

    def test_Bb12_un_ciudadano_no_puede_renombrarse_a_si_mismo(self):
        """La otra mitad: un ciudadano firma con SU nombre, asi que ese
        nombre tampoco puede ser libremente editable. Solo lo cambia
        /admin/users/fix, que exige el secreto administrativo."""
        import ast
        arbol = ast.parse(open('main.py', encoding='utf-8').read())
        rutas = []
        for n in ast.walk(arbol):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for d in n.decorator_list:
                    if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                            and d.args and isinstance(d.args[0], ast.Constant)):
                        rutas.append((n.lineno, n.end_lineno, str(d.args[0].value)))

        def ruta_de(linea):
            for a, b, r in rutas:
                if a <= linea <= b:
                    return r
            return '(helper)'

        escritores = set()
        for n in ast.walk(arbol):
            if isinstance(n, ast.Assign):
                for d in n.targets:
                    if (isinstance(d, ast.Attribute) and d.attr == 'name'
                            and isinstance(d.value, ast.Name)
                            and d.value.id in ('user', 'u', 'existing')):
                        escritores.add(ruta_de(n.lineno))
        self.assertTrue(
            escritores <= {'/admin/users/fix'},
            f'hay rutas que dejan cambiar el nombre del usuario: {escritores}')

    def test_Bb9_la_comparacion_no_se_burla_con_mayusculas_ni_espacios(self):
        _, tok, _ = self._empresa_acreditada('Constructora Andes SpA')
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(creator_type='organization',
                                                inst_name='  constructora   ANDES spa '))
        self.assertEqual(r.status_code, 200, r.text[:300])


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

    def test_C3b_la_cuenta_de_demostracion_conserva_su_autoridad(self):
        """EL HUECO QUE HABRIA APARECIDO EN MITAD DE UNA DEMOSTRACION.

        Las dos cuentas designadas por variable de entorno —el revisor de
        Google Play y la cuenta de demostracion en vivo— ya tenian
        autoridad elevada de creacion: /organizer/login les devuelve
        effective_role='organizer' y la puerta antigua miraba ese rol.

        Al pasar la puerta a mirar la ACREDITACION en vez de la etiqueta,
        esa via se cerro sin querer: la cuenta de demostracion creaba
        consultas ciudadanas y recibia 403 en las empresariales. Medido en
        laboratorio un dia antes de una demostracion presencial.
        _require_campaign_authority ya conservaba estas cuentas; a esta
        puerta le faltaba la misma linea.
        """
        correo, tok, _ = self.ciudadano()
        previo = main.JC_FULL_DEMO_EMAIL
        try:
            main.JC_FULL_DEMO_EMAIL = correo.lower()
            r = self.client.post('/organizers/debates', headers=self.cab(tok),
                                 json=self.consulta(creator_type='organization',
                                                    inst_name='Municipalidad de Santiago'))
            self.assertEqual(r.status_code, 200, r.text[:300])
            self.assertEqual(r.json()['debate']['inst_name'],
                             'Municipalidad de Santiago',
                             'la cuenta de demostracion no pudo firmar con la '
                             'institucion que presenta')
        finally:
            main.JC_FULL_DEMO_EMAIL = previo

    def test_C3c_y_sin_la_variable_esa_cuenta_no_es_nadie(self):
        """La autoridad viene de la variable, no del correo en si: si no
        esta designada, es un ciudadano como cualquier otro."""
        _, tok, _ = self.ciudadano()
        previo = main.JC_FULL_DEMO_EMAIL
        try:
            main.JC_FULL_DEMO_EMAIL = ''
            r = self.client.post('/organizers/debates', headers=self.cab(tok),
                                 json=self.consulta(creator_type='organization',
                                                    inst_name='Municipalidad de Santiago'))
            self.assertEqual(r.status_code, 403, r.text[:300])
        finally:
            main.JC_FULL_DEMO_EMAIL = previo

    def test_C4_el_administrador_sigue_pudiendo_todo(self):
        """La administracion general publica en nombre de quien sea.

        3 DIC 2026 — esta prueba ponia role='admin' en la fila y daba por
        hecho que eso bastaba. Ya no: la administracion general es la lista
        nominal de PREFY_ADMIN_ACCOUNTS y nada mas. Se nombra la cuenta,
        que es lo que hara produccion.
        """
        correo, tok, uid = self.ciudadano()
        previo = os.environ.get('PREFY_ADMIN_ACCOUNTS')
        try:
            os.environ['PREFY_ADMIN_ACCOUNTS'] = f'{uid}:{correo}'
            r = self.client.post('/organizers/debates', headers=self.cab(tok),
                                 json=self.consulta(creator_type='organization',
                                                    inst_name='Cualquiera SA'))
            self.assertEqual(r.status_code, 200, r.text[:300])
        finally:
            if previo is None:
                os.environ.pop('PREFY_ADMIN_ACCOUNTS', None)
            else:
                os.environ['PREFY_ADMIN_ACCOUNTS'] = previo

    def test_C5_el_rol_admin_en_la_fila_ya_no_concede_nada(self):
        """La otra mitad de C4, y la que de verdad importa: escribir
        role='admin' en una fila -que es como se colaba la anomalia de
        noviembre- no permite firmar en nombre de una empresa ajena."""
        _, tok, uid = self.ciudadano()
        self.db.query(main.User).filter(main.User.id == uid).update({'role': 'admin'})
        self.db.commit()
        r = self.client.post('/organizers/debates', headers=self.cab(tok),
                             json=self.consulta(creator_type='organization',
                                                inst_name='Cualquiera SA'))
        self.assertEqual(r.status_code, 403, r.text[:300])


if __name__ == '__main__':
    unittest.main()
