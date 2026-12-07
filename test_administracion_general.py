# -*- coding: utf-8 -*-
"""LA ADMINISTRACION GENERAL: quien manda, y por que no manda nadie mas.

DOS DEFECTOS REALES, los dos reproducidos antes de corregirlos.

PRIMERO — EL ROL DEL TOKEN SE GRABABA EN LA BASE. get_current_user hacia
`user.role = token_role` sobre un objeto ORM vivo, de modo que SQLAlchemy
lo marcaba sucio y CUALQUIER manejador posterior que hiciera db.commit()
—basta POST /profile/language, que guarda el idioma— escribia tambien ese
rol en la fila del usuario. Medido: un ciudadano con rol 'voter' al que se
le fabrica un token con rol 'admin' quedaba con role='admin' GRABADO tras
una sola llamada inofensiva, y a partir de ahi su token NORMAL ya abria la
administracion. Es, casi con seguridad, la anomalia que vimos en el
laboratorio en noviembre: un organizador que aparecia con rol
administrativo sin que ninguna ruta se lo hubiera concedido. Ademas hacia
inutil revocar: el rol volvia solo.

SEGUNDO — NO HABIA FORMA DE DECIR «SOLO ESTAS PERSONAS». Cualquier fila
con role='admin' mandaba, viniera de donde viniera.

LA REGLA AHORA: la administracion general es EXACTAMENTE la lista de
PREFY_ADMIN_ACCOUNTS, y cada entrada exige que casen el id Y el correo
contra la MISMA fila. users.role no concede administracion: ni solo, ni
como respaldo.

Y FALLA CERRADO. La primera version conservaba el comportamiento historico
cuando la variable no estaba configurada, para no endurecer a ciegas un
entorno que no habia nombrado a nadie. JC lo rechazo el 3 de diciembre, y
tenia razon: un respaldo que se activa cuando falta la configuracion se
activa justo cuando algo ha ido mal —una variable borrada, un servicio
nuevo sin configurar, una entrada mal escrita—. Ausente, vacia o mal
escrita, la administracion queda cerrada por sesion. Queda la cabecera
X-Admin-Secret, que es una credencial distinta y fuera de banda.

Esta suite tambien recorre el panel: pendientes/aprobadas/rechazadas,
contadores, historial de decisiones y retirada de un permiso concedido.
"""
import os
import unittest
import uuid

os.environ.setdefault('DATABASE_URL', 'sqlite:///./test_administracion.db')
os.environ.setdefault('ADMIN_SECRET', 'solo-pruebas')
os.environ.setdefault('JWT_SECRET', 'solo-pruebas')
os.environ.setdefault('SCHEDULER_DISABLED', '1')

import main
from fastapi.testclient import TestClient

ADMIN = os.environ['ADMIN_SECRET']

# Todas las rutas de la administracion general. Si se añade una, se añade
# aqui: las pruebas de denegacion las recorren todas, de modo que una ruta
# nueva sin proteger no puede pasar inadvertida.
RUTAS_ADMIN = [
    ('GET',  '/admin/accreditation/pending', None),
    ('GET',  '/admin/accreditation/solicitudes', None),
    ('GET',  '/admin/accreditation/historial', None),
    ('GET',  '/admin/accreditation/quien-soy', None),
    ('GET',  '/admin/accreditation/document?tipo=organizador&user_id=1', None),
    ('POST', '/admin/accreditation/request-code', {}),
    ('POST', '/admin/accreditation/decide',
     {'tipo': 'organizador', 'user_id': 1, 'decision': 'approved'}),
    ('POST', '/admin/accreditation/permiso',
     {'tipo': 'organizador', 'user_id': 1, 'accion': 'suspender', 'motivo': 'x'}),
]


def _uniq(p=''):
    return f'{p}{uuid.uuid4().hex[:10]}'


def _ip():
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
        self._lista_previa = os.environ.get('PREFY_ADMIN_ACCOUNTS')

    def tearDown(self):
        if self._lista_previa is None:
            os.environ.pop('PREFY_ADMIN_ACCOUNTS', None)
        else:
            os.environ['PREFY_ADMIN_ACCOUNTS'] = self._lista_previa
        self.db.close()

    def ciudadano(self):
        correo = f'{_uniq("a.")}@example.invalid'
        r = self.client.post('/voter/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'country': 'CL',
            'phone': '+56933339999', 'national_id': _rut(), 'gender': 'otro',
            'dob': '1990-01-01', 'commune': 'Santiago',
            'profession': 'profesor', 'cargo': 'otro', 'lang': 'es'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        d = r.json()
        return correo, d['token'], d['user']['id']

    def cab(self, token=None, extra=None):
        c = _ip()
        if token:
            c['Authorization'] = f'Bearer {token}'
        if extra:
            c.update(extra)
        return c

    def rol_guardado(self, uid):
        self.db.expire_all()
        return self.db.query(main.User.role).filter(main.User.id == uid).scalar()

    def rutas_que_abren(self, token=None, extra=None):
        """Las rutas administrativas que NO devolvieron 403."""
        abiertas = []
        for metodo, ruta, cuerpo in RUTAS_ADMIN:
            f = self.client.get if metodo == 'GET' else self.client.post
            kw = {'headers': self.cab(token, extra)}
            if cuerpo is not None:
                kw['json'] = cuerpo
            r = f(ruta, **kw)
            if r.status_code != 403:
                abiertas.append(f'{metodo} {ruta} -> {r.status_code}')
        return abiertas


# ══════════════════════════════════════════════════════════════════════
# A. EL DEFECTO QUE ESCRIBIA EL ROL EN LA BASE
# ══════════════════════════════════════════════════════════════════════

class TestA_ElRolDelTokenNoLlegaALaBase(Base):

    def test_A1_una_peticion_que_hace_commit_no_graba_el_rol_del_token(self):
        """EL DEFECTO EXACTO, REPRODUCIDO. Antes de la correccion esta
        prueba terminaba con role='admin' en la fila del ciudadano."""
        _, _, uid = self.ciudadano()
        self.assertEqual(self.rol_guardado(uid), 'voter')
        token_falso = main.make_token(uid, 'admin')
        r = self.client.post('/profile/language',
                             headers=self.cab(token_falso), json={'lang': 'es'})
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(self.rol_guardado(uid), 'voter',
                         'el rol del token se grabo en la base')

    def test_A2_la_escritura_legitima_de_esa_misma_ruta_sigue_guardandose(self):
        """La correccion no puede haber roto lo que la ruta hace de verdad."""
        _, tok, uid = self.ciudadano()
        r = self.client.post('/profile/language', headers=self.cab(tok),
                             json={'lang': 'fr'})
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.db.expire_all()
        guardado = self.db.query(main.User.preferred_lang).filter(
            main.User.id == uid).scalar()
        self.assertEqual(guardado, 'fr', 'se dejo de guardar el idioma')

    def test_A3_la_impersonacion_sigue_sirviendo_dentro_de_la_peticion(self):
        """/admin/user-token?role=... es una herramienta de mantenimiento.
        No se retira: lo que se quita es que su efecto sea PERMANENTE."""
        _, _, uid = self.ciudadano()
        token_org = main.make_token(uid, 'organizer')
        r = self.client.get('/auth/me', headers=self.cab(token_org))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['role'], 'organizer',
                         'la impersonacion dejo de funcionar en la peticion')
        self.assertEqual(self.rol_guardado(uid), 'voter',
                         'pero no puede quedar escrita')

    def test_A4_un_token_con_rol_admin_no_abre_la_administracion(self):
        _, _, uid = self.ciudadano()
        token_falso = main.make_token(uid, 'admin')
        self.assertEqual(self.rutas_que_abren(token_falso), [])

    def test_A5_auth_me_no_anuncia_una_administracion_que_no_existe(self):
        """El portal decide con is_admin si enseña Administración. Si
        mintiera, ofreceria una puerta que luego da 403."""
        _, _, uid = self.ciudadano()
        r = self.client.get('/auth/me', headers=self.cab(main.make_token(uid, 'admin')))
        self.assertFalse(r.json()['is_admin'],
                         'is_admin se cree el rol del token')


# ══════════════════════════════════════════════════════════════════════
# B. NADIE SE CONCEDE LA ADMINISTRACION
# ══════════════════════════════════════════════════════════════════════

class TestB_NadieSeConcedeLaAdministracion(Base):

    def test_B1_sin_sesion_ninguna_ruta_administrativa_responde(self):
        self.assertEqual(self.rutas_que_abren(None), [],
                         'conocer la URL concede algo')

    def test_B2_un_ciudadano_con_sesion_valida_tampoco(self):
        _, tok, _ = self.ciudadano()
        self.assertEqual(self.rutas_que_abren(tok), [])

    def test_B3_el_registro_no_concede_rol_administrativo(self):
        """Se cuela `role` en el cuerpo, que es lo primero que intentaria
        cualquiera."""
        for payload in (
            {'name': 'X', 'email': f'{_uniq("esc.")}@example.invalid',
             'password': 'Laboratorio2026!', 'country': 'CL', 'role': 'admin'},
            {'name': 'X', 'email': f'{_uniq("esc.")}@example.invalid',
             'password': 'Laboratorio2026!', 'country': 'CL',
             'org_type': 'person', 'role': 'admin'},
        ):
            r = self.client.post('/organizer/register', headers=_ip(), json=payload)
            if r.status_code == 200:
                uid = r.json()['user']['id']
                self.assertNotEqual(self.rol_guardado(uid), 'admin',
                                    'el registro concedio rol administrativo')

    def test_B4_crear_cuenta_con_el_correo_propio_no_asciende_el_rol(self):
        """El paso exacto que describio JC: «si selecciono Crear Cuenta e
        ingreso mis datos, consigo entrar». Lo conseguia porque la ruta
        hacia `existing.role = 'organizer'`."""
        correo, _, uid = self.ciudadano()
        r = self.client.post('/organizer/register', headers=_ip(), json={
            'name': 'Persona Prueba', 'email': correo,
            'password': 'Laboratorio2026!', 'org_type': 'person',
            'country': 'CL'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(self.rol_guardado(uid), 'voter')

    def test_B5_modificar_el_perfil_no_cambia_el_rol(self):
        _, tok, uid = self.ciudadano()
        for ruta, cuerpo in (('/profile/language', {'lang': 'es', 'role': 'admin'}),
                             ('/profile/profession',
                              {'profession': 'abogado', 'role': 'admin'})):
            self.client.post(ruta, headers=self.cab(tok), json=cuerpo)
        self.assertEqual(self.rol_guardado(uid), 'voter')

    def test_B6_ninguna_ruta_del_producto_escribe_rol_admin(self):
        """Lectura del fuente: solo existen las dos asignaciones de rol de
        los registros (organizer / marketer), y ninguna pone 'admin'."""
        import ast
        arbol = ast.parse(open('main.py', encoding='utf-8').read())
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, ast.Assign):
                continue
            for destino in nodo.targets:
                if (isinstance(destino, ast.Attribute) and destino.attr == 'role'
                        and isinstance(nodo.value, ast.Constant)
                        and nodo.value.value == 'admin'):
                    self.fail(f'main.py asigna role="admin" en la linea {nodo.lineno}')


# ══════════════════════════════════════════════════════════════════════
# C. LA LISTA NOMINAL
# ══════════════════════════════════════════════════════════════════════

class TestC_LaListaNominal(Base):

    def _nombrar(self, uid, correo):
        os.environ['PREFY_ADMIN_ACCOUNTS'] = f'{uid}:{correo}'

    def _hacer_admin_en_la_base(self, uid):
        self.db.query(main.User).filter(main.User.id == uid).update({'role': 'admin'})
        self.db.commit()

    def test_C1_la_cuenta_nombrada_entra(self):
        correo, tok, uid = self.ciudadano()
        self._nombrar(uid, correo)
        r = self.client.get('/admin/accreditation/quien-soy', headers=self.cab(tok))
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(r.json()['user_id'], uid)
        self.assertEqual(r.json()['email'], correo)

    def test_C2_las_demas_no_entran_aunque_la_base_diga_admin(self):
        """Lo que hace que la lista sirva de algo: con ella configurada, la
        columna role deja de bastar por si sola."""
        correo_a, _, uid_a = self.ciudadano()
        _, tok_b, uid_b = self.ciudadano()
        self._nombrar(uid_a, correo_a)
        self._hacer_admin_en_la_base(uid_b)
        self.assertEqual(self.rutas_que_abren(tok_b), [],
                         "role='admin' en la fila abrio la administracion")

    def test_C3_el_correo_tiene_que_casar(self):
        """Si manana cambia el correo de esa cuenta, el acceso se cierra
        solo en vez de seguir abierto para quien sea."""
        _, tok, uid = self.ciudadano()
        self._hacer_admin_en_la_base(uid)
        self._nombrar(uid, 'otro.correo@example.invalid')
        self.assertEqual(self.rutas_que_abren(tok), [])

    def test_C4_el_id_tiene_que_casar(self):
        """Y si alguien crea otra cuenta con ese correo, tampoco entra."""
        correo, tok, uid = self.ciudadano()
        self._hacer_admin_en_la_base(uid)
        self._nombrar(uid + 10_000, correo)
        self.assertEqual(self.rutas_que_abren(tok), [])

    def test_C5_una_lista_mal_escrita_no_autoriza_a_nadie(self):
        """Falla cerrado: una entrada que no se entiende se descarta, no se
        interpreta con buena voluntad."""
        correo, tok, uid = self.ciudadano()
        self._hacer_admin_en_la_base(uid)
        for valor in (f'{uid}', correo, f'{uid}-{correo}', f'abc:{correo}',
                      f'{uid}:sin-arroba', '', '   ', ':', f'{uid}:'):
            with self.subTest(valor=valor):
                os.environ['PREFY_ADMIN_ACCOUNTS'] = valor
                self.assertEqual(main._cuentas_administrativas(), {},
                                 f'{valor!r} se interpreto como una cuenta')

    def test_C6_se_pueden_nombrar_varias(self):
        """Hace falta para sumar una segunda cuenta mas adelante sin tocar
        el codigo: se cambia la variable y ya."""
        correo_a, tok_a, uid_a = self.ciudadano()
        correo_b, tok_b, uid_b = self.ciudadano()
        os.environ['PREFY_ADMIN_ACCOUNTS'] = (
            f'{uid_a}:{correo_a}, {uid_b}:{correo_b.upper()}')
        for tok in (tok_a, tok_b):
            r = self.client.get('/admin/accreditation/quien-soy', headers=self.cab(tok))
            self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(r.json()['cuentas_autorizadas'], 2)

    def test_C7_sin_lista_no_entra_NADIE_por_sesion(self):
        """FALLA CERRADO, por decision expresa de JC el 3 de diciembre.

        La primera version de esto conservaba el comportamiento historico
        -mandaba users.role- cuando la variable no estaba configurada, para
        no endurecer a ciegas un entorno que no habia nombrado a nadie. Es
        justo al reves: un respaldo que se activa cuando falta la
        configuracion se activa cuando algo ha ido mal. Una variable
        borrada por error, un servicio nuevo sin configurar o una entrada
        mal escrita devolvian el sistema al criterio que se acababa de
        retirar.
        """
        _, tok, uid = self.ciudadano()
        self._hacer_admin_en_la_base(uid)
        for valor in (None, '', '   ', 'basura-sin-formato', f'{uid}', ':'):
            with self.subTest(variable=valor):
                if valor is None:
                    os.environ.pop('PREFY_ADMIN_ACCOUNTS', None)
                else:
                    os.environ['PREFY_ADMIN_ACCOUNTS'] = valor
                self.assertEqual(
                    self.rutas_que_abren(tok), [],
                    f"con PREFY_ADMIN_ACCOUNTS={valor!r} y role='admin' en la "
                    f'fila, la sesion abrio la administracion')

    def test_C7b_sin_lista_la_cabecera_sigue_siendo_una_via(self):
        """Lo que NO puede pasar es quedarse sin ninguna entrada: la
        cabecera administrativa es una credencial distinta y fuera de
        banda, no un salto del rol antiguo."""
        os.environ.pop('PREFY_ADMIN_ACCOUNTS', None)
        r = self.client.get('/admin/accreditation/quien-soy',
                            headers=self.cab(None, {'X-Admin-Secret': ADMIN}))
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(r.json()['via'], 'cabecera')
        self.assertFalse(r.json()['lista_nominal_configurada'])

    def test_C8_el_correo_no_distingue_mayusculas_ni_espacios(self):
        correo, tok, uid = self.ciudadano()
        os.environ['PREFY_ADMIN_ACCOUNTS'] = f'  {uid} : {correo.upper()}  '
        r = self.client.get('/admin/accreditation/quien-soy', headers=self.cab(tok))
        self.assertEqual(r.status_code, 200, r.text[:200])

    def test_C9_la_cabecera_administrativa_sigue_siendo_una_via_valida(self):
        """Mecanismo de mantenimiento existente: no se retira."""
        correo, _, uid = self.ciudadano()
        self._nombrar(uid, correo)
        r = self.client.get('/admin/accreditation/quien-soy',
                            headers=self.cab(None, {'X-Admin-Secret': ADMIN}))
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(r.json()['via'], 'cabecera')


# ══════════════════════════════════════════════════════════════════════
# C bis. NINGUNA RUTA SE SALTA LA RESTRICCION
# ══════════════════════════════════════════════════════════════════════
#
# JC pidio revisar TODAS las rutas administrativas, no solo las del panel.
# Esto lo comprueba sobre el fuente, de modo que una ruta nueva que se
# apoye en el rol antiguo no pueda entrar sin que esto se ponga rojo.

class TestCbis_NingunaRutaSeSalta(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import ast
        cls.ast = ast
        cls.arbol = ast.parse(open('main.py', encoding='utf-8').read())
        cls.rutas = []
        for nodo in ast.walk(cls.arbol):
            if not isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for d in nodo.decorator_list:
                if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                        and d.args and isinstance(d.args[0], ast.Constant)):
                    cls.rutas.append((d.func.attr.upper(), str(d.args[0].value),
                                      nodo.name, ast.unparse(nodo)))

    def test_Cb1_ninguna_ruta_admin_se_autoriza_con_el_rol_de_sesion(self):
        """La pregunta exacta de JC: ¿queda alguna via por la que un rol
        antiguo abra administracion? Sobre 175 rutas /admin/*, ninguna."""
        culpables = []
        for metodo, ruta, nombre, src in self.rutas:
            if not ruta.startswith('/admin'):
                continue
            if "user.role == 'admin'" in src or "user.role != 'admin'" in src:
                culpables.append(f'{metodo} {ruta} ({nombre})')
        self.assertEqual(culpables, [],
                         'rutas administrativas que deciden por el rol de '
                         f'la sesion: {culpables}')

    def test_Cb2_toda_ruta_admin_comprueba_algo(self):
        """Ninguna ruta /admin/* puede quedarse sin credencial.

        Se exceptuan dos a proposito: /admin/ping, que solo devuelve
        {'pong': True}, y /admin/approve, que sirve el ARMAZON HTML del
        panel —sin datos: lo que se vea dentro lo decide el servidor en
        cada peticion, y a quien no esta autorizado le dice que no lo
        esta—.
        """
        SIN_DATOS = {'/admin/ping', '/admin/approve'}
        desprotegidas = []
        for metodo, ruta, nombre, src in self.rutas:
            if not ruta.startswith('/admin') or ruta in SIN_DATOS:
                continue
            tiene = ('_require_admin_access' in src or '_require_admin_header' in src
                     or '_check_admin(' in src or "os.getenv('ADMIN_SECRET')" in src
                     or 'x_agent_secret' in src)
            if not tiene:
                desprotegidas.append(f'{metodo} {ruta} ({nombre})')
        self.assertEqual(desprotegidas, [],
                         f'rutas /admin/* sin credencial: {desprotegidas}')

    def test_Cb3_fuera_de_admin_tampoco_queda_un_superusuario_por_rol(self):
        """El subsistema de campanas trataba `user.role == 'admin'` como un
        salto por encima de la propiedad —y ese rol llega del TOKEN—, de
        modo que un token con rol admin abria el presupuesto y la audiencia
        de cualquier anunciante. Mismo agujero, otra parte del programa."""
        fuente = open('main.py', encoding='utf-8').read()
        import re
        vivos = []
        for linea in fuente.split('\n'):
            limpia = linea.strip()
            if limpia.startswith('#'):
                continue
            if re.search(r"user\.role\s*[=!]=\s*'admin'", limpia):
                vivos.append(limpia)
        self.assertEqual(vivos, [],
                         f'queda codigo vivo que decide por el rol: {vivos}')

    def test_Cb3b_una_consulta_restringida_no_se_abre_con_el_rol(self):
        """La visibilidad de una consulta RESTRINGIDA —lista cerrada o
        segmentada— tambien escapaba por `user.role == 'admin'`, y ese rol
        llega del token. Los dos predicados que la deciden son
        _may_see_results y _may_see_consultation_content."""
        for nombre in ('_may_see_results', '_may_see_consultation_content'):
            with self.subTest(funcion=nombre):
                src = self.ast.unparse(
                    next(n for n in self.ast.walk(self.arbol)
                         if isinstance(n, self.ast.FunctionDef) and n.name == nombre))
                self.assertNotIn("== 'admin'", src,
                                 f'{nombre} vuelve a decidir por el rol')
                self.assertIn('_es_administrador(', src,
                              f'{nombre} ya no consulta la lista nominal')

    def test_Cb4_la_puerta_del_panel_no_consulta_ninguna_columna_de_rol(self):
        src = self.ast.unparse(
            next(n for n in self.ast.walk(self.arbol)
                 if isinstance(n, self.ast.FunctionDef)
                 and n.name == '_es_administrador'))
        self.assertNotIn("'admin'", src,
                         '_es_administrador vuelve a mirar el rol')
        self.assertIn('_cuentas_administrativas()', src)


# ══════════════════════════════════════════════════════════════════════
# C ter. EL SECRETO, FUERA DE LA DIRECCION
# ══════════════════════════════════════════════════════════════════════
#
# 165 rutas /admin/* reciben ADMIN_SECRET como parametro de la direccion,
# y entre ellas hay 5 DELETE y una treintena de escrituras masivas. Una
# direccion queda en el historial del navegador, en los registros del
# proxy y de Render, en la cabecera Referer y en cualquier captura. Se
# acepta el mismo secreto por cabecera SIN tocar ninguna de las 165
# firmas, de modo que las integraciones actuales siguen funcionando.

class TestCter_ElSecretoFueraDeLaDireccion(Base):

    RUTA = '/admin/tier-summary'   # ruta de solo lectura, representativa

    def test_Ct1_la_direccion_con_secreto_sigue_funcionando(self):
        """Lo primero que no puede romperse: las integraciones de hoy."""
        r = self.client.get(f'{self.RUTA}?secret={ADMIN}', headers=self.cab())
        self.assertEqual(r.status_code, 200, r.text[:200])

    def test_Ct2_la_cabecera_tambien_vale(self):
        r = self.client.get(self.RUTA,
                            headers=self.cab(None, {'X-Admin-Secret': ADMIN}))
        self.assertEqual(r.status_code, 200, r.text[:200])

    def test_Ct3_una_cabecera_equivocada_no_abre(self):
        r = self.client.get(self.RUTA,
                            headers=self.cab(None, {'X-Admin-Secret': 'no-es'}))
        self.assertEqual(r.status_code, 403)

    def test_Ct4_sin_credencial_no_abre(self):
        r = self.client.get(self.RUTA, headers=self.cab())
        self.assertNotEqual(r.status_code, 200)

    def test_Ct5_la_cabecera_NO_pisa_un_secreto_de_la_direccion(self):
        """Si vienen los dos manda el de la direccion, que es el
        comportamiento que las integraciones ya tienen. Al reves, una
        cabecera podria rescatar en silencio una llamada mal formada."""
        r = self.client.get(f'{self.RUTA}?secret=equivocado',
                            headers=self.cab(None, {'X-Admin-Secret': ADMIN}))
        self.assertEqual(r.status_code, 403)

    def test_Ct6_los_demas_parametros_se_conservan(self):
        r = self.client.get('/admin/users/search?q=%40example.invalid',
                            headers=self.cab(None, {'X-Admin-Secret': ADMIN}))
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertIn('users', r.json())

    def test_Ct7_fuera_de_admin_la_cabecera_no_hace_nada(self):
        """El traslado se limita a /admin/*: no puede inyectar un `secret`
        en ninguna otra ruta."""
        r = self.client.get('/health',
                            headers=self.cab(None, {'X-Admin-Secret': ADMIN}))
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('secret', r.text)

    def test_Ct7b_el_traslado_NO_toca_el_scope_que_uvicorn_registra(self):
        """EL DEFECTO QUE ESTA PREGUNTA DESTAPO, y que era mio.

        La primera version mutaba `request.scope['query_string']`, es
        decir, EL MISMO diccionario que uvicorn creo para la peticion. Y
        uvicorn compone su linea de acceso leyendo ese campo DESPUES de
        que la aplicacion responda. Medido contra un uvicorn real:

            INFO: ... "GET /admin/tier-summary?secret=<EL SECRETO>" 200 OK

        ...para una llamada que NO llevaba el secreto en la direccion. La
        correccion sacaba la credencial de la URL del cliente y la metia
        en los registros del servidor. Peor, porque el cliente al menos
        controla su historial.

        Ahora el middleware pasa una COPIA del scope hacia abajo. Esta
        prueba lo ejecuta directamente y mira las dos mitades: lo que ve
        la aplicacion y lo que le queda a uvicorn.
        """
        import asyncio

        visto = {}

        async def aplicacion_falsa(scope, receive, send):
            visto['query_string'] = scope.get('query_string')

        mw = main.TrasladoDelSecretoAdministrativo(aplicacion_falsa)
        original = {
            'type': 'http', 'path': '/admin/tier-summary',
            'query_string': b'',
            'headers': [(b'x-admin-secret', ADMIN.encode())],
        }
        asyncio.get_event_loop().run_until_complete(mw(original, None, None))

        self.assertIn(b'secret=', visto['query_string'],
                      'la ruta no recibio el secreto trasladado')
        self.assertEqual(
            original['query_string'], b'',
            'el middleware mutó el scope de uvicorn: el secreto acabaria '
            'en el registro de acceso del servidor')

    def test_Ct7c_con_parametros_previos_tampoco_se_toca_el_original(self):
        import asyncio
        visto = {}

        async def aplicacion_falsa(scope, receive, send):
            visto['qs'] = scope.get('query_string')

        mw = main.TrasladoDelSecretoAdministrativo(aplicacion_falsa)
        original = {
            'type': 'http', 'path': '/admin/users/search',
            'query_string': b'q=%40example.invalid',
            'headers': [(b'x-admin-secret', ADMIN.encode())],
        }
        asyncio.get_event_loop().run_until_complete(mw(original, None, None))
        self.assertIn(b'q=%40example.invalid', visto['qs'],
                      'se perdieron los parametros originales')
        self.assertIn(b'secret=', visto['qs'])
        self.assertEqual(original['query_string'], b'q=%40example.invalid',
                         'el scope original quedo contaminado')

    def test_Ct7d_los_agentes_no_mandan_el_secreto_en_la_direccion(self):
        """La unica fuente RECURRENTE de exposicion que encontramos.

        preferendum_agent.py hacia tres llamadas con
        `params={"secret": ADMIN_SECRET}` contra el propio despliegue, de
        modo que la credencial quedaba escrita en el registro de acceso de
        Render en cada ejecucion del planificador, varias veces al dia.

        Se mira por arbol de sintaxis, no por texto: lo que importa es si
        una llamada A UNA RUTA /admin/* pone el secreto en `params`. Hay
        una llamada mas que lo hace, a `/debates/create`, y se deja fuera
        a proposito: esa ruta NO EXISTE en main.py —la creacion por agente
        es POST /debates con X-Agent-Secret— asi que lleva fallando con
        404 desde que se escribio. Corregirla es decidir que deberia hacer
        el rescate de campanas, no mover una credencial de sitio.
        """
        import ast
        for archivo in ('preferendum_agent.py', 'se_lifestyle_agent.py'):
            with self.subTest(archivo=archivo):
                arbol = ast.parse(open(archivo, encoding='utf-8').read())
                culpables = []
                for n in ast.walk(arbol):
                    if not isinstance(n, ast.Call):
                        continue
                    params = next((k.value for k in n.keywords if k.arg == 'params'), None)
                    if params is None or 'secret' not in ast.unparse(params):
                        continue
                    destino = ast.unparse(n.args[0]) if n.args else ''
                    if '/admin/' in destino:
                        culpables.append(f'{destino} (linea {n.lineno})')
                self.assertEqual(
                    culpables, [],
                    f'{archivo} manda el secreto en la direccion de una ruta '
                    f'administrativa: {culpables}')

    def test_Ct8_el_traslado_corre_ANTES_del_escudo(self):
        """El escudo lee `secret` de la direccion para detectar el senuelo
        (canary). Si el traslado ocurriera despues, un senuelo enviado por
        cabecera no se detectaria. Se comprueba el ORDEN declarado."""
        fuente = open('main.py', encoding='utf-8').read()
        pos_traslado = fuente.index('app.add_middleware(TrasladoDelSecretoAdministrativo)')
        pos_escudo = fuente.index('async def security_shield_middleware')
        self.assertGreater(
            pos_traslado, pos_escudo,
            'Starlette hace mas EXTERNO al ultimo anadido: el traslado '
            'tiene que anadirse despues del escudo para correr antes')


# ══════════════════════════════════════════════════════════════════════
# D. EL PANEL
# ══════════════════════════════════════════════════════════════════════

class TestD_ElPanel(Base):

    def _empresa_pendiente(self):
        correo = f'{_uniq("e.")}@example.invalid'
        r = self.client.post('/voter/register', headers=_ip(), json={
            'name': 'Representante', 'email': correo,
            'password': 'Laboratorio2026!', 'country': 'CL',
            'phone': '+56933338888', 'national_id': _rut(), 'gender': 'otro',
            'dob': '1985-01-01', 'commune': 'Santiago',
            'profession': 'abogado', 'cargo': 'gerente', 'lang': 'es'})
        uid = r.json()['user']['id']
        tok = r.json()['token']
        self.client.post('/organizer/register', headers=_ip(), json={
            'name': 'Representante', 'email': correo,
            'password': 'Laboratorio2026!', 'org_type': 'company',
            'country': 'CL', 'company_name': 'Empresa ' + _uniq(),
            'company_rut': '76.123.456-K', 'cargo': 'gerente',
            'is_supervisor': True})
        return correo, tok, uid

    def _aprobar(self, uid):
        return self.client.post(
            '/admin/accreditation/decide',
            headers=self.cab(None, {'X-Admin-Secret': ADMIN}),
            json={'tipo': 'organizador', 'user_id': uid, 'decision': 'approved',
                  'motivo': 'Antecedentes comprobados en pruebas',
                  'decidido_por': 'pruebas',
                  'crear_empresa': {'country': 'CL', 'tax_id': '76.123.456-K',
                                    'name': 'Empresa Prueba'}})

    def _razon_social(self, uid):
        """Con que nombre puede firmar esa cuenta, segun el servidor.

        Importa porque la acreditacion registra DOS nombres -el declarado
        en la solicitud y el verificado al aprobar- y una consulta
        empresarial solo puede firmarse con los suyos."""
        self.db.expire_all()
        p = self.db.query(main.OrganizerProfile).filter(
            main.OrganizerProfile.user_id == uid).first()
        return (p.company_name or '').strip()

    def test_D1_lista_por_estado_y_cuenta_cuanto_hay(self):
        _, _, uid = self._empresa_pendiente()
        cab = self.cab(None, {'X-Admin-Secret': ADMIN})
        r = self.client.get('/admin/accreditation/solicitudes?estado=pending',
                            headers=cab)
        self.assertEqual(r.status_code, 200, r.text[:200])
        d = r.json()
        self.assertTrue([s for s in d['solicitudes'] if s['user_id'] == uid])
        self.assertGreaterEqual(d['contadores']['total_pendientes'], 1)
        for clase in ('organizador', 'anunciante'):
            for estado in ('pending', 'approved', 'rejected', 'suspended'):
                self.assertIn(estado, d['contadores'][clase])

    def test_D2_los_estados_resueltos_tambien_se_consultan(self):
        """Un panel que solo enseña la bandeja de entrada no permite
        responder quien esta acreditado hoy."""
        _, _, uid = self._empresa_pendiente()
        self._aprobar(uid)
        cab = self.cab(None, {'X-Admin-Secret': ADMIN})
        r = self.client.get('/admin/accreditation/solicitudes?estado=approved',
                            headers=cab)
        self.assertEqual(r.status_code, 200)
        self.assertTrue([s for s in r.json()['solicitudes'] if s['user_id'] == uid])

    def test_D3_un_estado_inventado_se_rechaza(self):
        r = self.client.get('/admin/accreditation/solicitudes?estado=loquesea',
                            headers=self.cab(None, {'X-Admin-Secret': ADMIN}))
        self.assertEqual(r.status_code, 422)

    def test_D4_el_listado_no_lleva_documentos_ni_datos_personales(self):
        """Privacidad deliberada: los documentos se piden de uno en uno por
        su propia ruta autenticada."""
        correo, _, uid = self._empresa_pendiente()
        r = self.client.get('/admin/accreditation/solicitudes?estado=pending',
                            headers=self.cab(None, {'X-Admin-Secret': ADMIN}))
        cuerpo = r.text
        self.assertNotIn(correo, cuerpo, 'el listado lleva el correo del solicitante')
        self.assertNotIn('cargo_doc_bytes', cuerpo)
        self.assertNotIn('contenido_base64', cuerpo)

    def test_D5_la_decision_queda_en_el_historial(self):
        """Antes el unico rastro era un print en el log del servidor: se
        perdia al reiniciar y no se podia consultar desde ninguna parte."""
        _, _, uid = self._empresa_pendiente()
        self._aprobar(uid)
        r = self.client.get(f'/admin/accreditation/historial?user_id={uid}',
                            headers=self.cab(None, {'X-Admin-Secret': ADMIN}))
        self.assertEqual(r.status_code, 200, r.text[:200])
        ds = r.json()['decisiones']
        self.assertTrue(ds, 'no se registro la decision')
        self.assertEqual(ds[0]['decision'], 'approved')
        self.assertEqual(ds[0]['estado_previo'], 'pending')
        self.assertEqual(ds[0]['estado_nuevo'], 'approved')
        self.assertIn('comprobados', ds[0]['motivo'])
        self.assertTrue(ds[0]['decidido_por'])
        self.assertTrue(ds[0]['fecha'])

    def test_D5b_cada_decision_deja_su_fila_sin_excepcion(self):
        """Toda decision, del tipo que sea, queda registrada."""
        for decision, esperado in (('rejected', 'rejected'),
                                   ('more_info', 'pending')):
            with self.subTest(decision=decision):
                _, _, uid = self._empresa_pendiente()
                r = self.client.post(
                    '/admin/accreditation/decide',
                    headers=self.cab(None, {'X-Admin-Secret': ADMIN}),
                    json={'tipo': 'organizador', 'user_id': uid,
                          'decision': decision, 'motivo': 'motivo de prueba',
                          'decidido_por': 'pruebas'})
                self.assertEqual(r.status_code, 200, r.text[:200])
                self.db.expire_all()
                filas = self.db.query(main.AccreditationDecision).filter(
                    main.AccreditationDecision.user_id == uid).all()
                self.assertEqual(len(filas), 1, f'{decision} no dejo historial')
                self.assertEqual(filas[0].estado_nuevo, esperado)
                self.assertEqual(filas[0].motivo, 'motivo de prueba')

    def test_D5c_si_el_historial_no_se_puede_guardar_la_decision_NO_se_aplica(self):
        """ATOMICIDAD. La primera version hacia dos commits: primero el
        cambio de estado y despues, en un try/except aparte, la fila del
        historial. Si lo segundo fallaba quedaba una acreditacion concedida
        de la que no habia constancia de quien la concedio ni por que —el
        caso exacto en que el historial hace falta—.

        Se simula el fallo haciendo imposible escribir la fila.
        """
        _, _, uid = self._empresa_pendiente()
        original = main.AccreditationDecision

        class Rota:
            def __init__(self, **kw):
                raise RuntimeError('no se puede escribir el historial')

        main.AccreditationDecision = Rota
        try:
            r = self.client.post(
                '/admin/accreditation/decide',
                headers=self.cab(None, {'X-Admin-Secret': ADMIN}),
                json={'tipo': 'organizador', 'user_id': uid,
                      'decision': 'approved', 'motivo': 'x',
                      'decidido_por': 'pruebas',
                      'crear_empresa': {'country': 'CL',
                                        'tax_id': '76.123.456-K',
                                        'name': 'Empresa Prueba'}})
        except BaseException:
            # El fallo sale a la superficie —TestClient lo reenvuelve— en
            # vez de tragarse. Lo que importa es lo que quedo en la base.
            r = None
        finally:
            main.AccreditationDecision = original

        self.db.expire_all()
        p = self.db.query(main.OrganizerProfile).filter(
            main.OrganizerProfile.user_id == uid).first()
        self.assertEqual(
            p.status, 'pending',
            'la acreditacion se concedio sin que quedara constancia de ella')
        if r is not None:
            self.assertNotEqual(r.status_code, 200,
                                'se respondio exito sin guardar el historial')

    def test_D6_un_permiso_concedido_se_puede_retirar_y_reponer(self):
        """La otra mitad de aprobar. Sin esto, una acreditacion concedida
        solo se podia deshacer tocando la base a mano."""
        _, tok, uid = self._empresa_pendiente()
        self._aprobar(uid)
        cab = self.cab(None, {'X-Admin-Secret': ADMIN})
        consulta = {'title': _uniq('C '), 'context': 'x',
                    'options': ['A', 'B'], 'closes_at': '2027-06-30T23:59:59',
                    'creator_type': 'organization',
                    'inst_name': self._razon_social(uid)}

        r = self.client.post('/organizers/debates', headers=self.cab(tok), json=consulta)
        self.assertEqual(r.status_code, 200, 'no publicaba estando aprobada')

        r = self.client.post('/admin/accreditation/permiso', headers=cab, json={
            'tipo': 'organizador', 'user_id': uid, 'accion': 'suspender',
            'motivo': 'Los antecedentes no se sostienen'})
        self.assertEqual(r.status_code, 200, r.text[:200])
        r = self.client.post('/organizers/debates', headers=self.cab(tok), json=consulta)
        self.assertEqual(r.status_code, 403, 'la suspension no surtio efecto')

        r = self.client.post('/admin/accreditation/permiso', headers=cab, json={
            'tipo': 'organizador', 'user_id': uid, 'accion': 'reactivar',
            'motivo': 'Se restituye'})
        self.assertEqual(r.status_code, 200, r.text[:200])
        r = self.client.post('/organizers/debates', headers=self.cab(tok), json=consulta)
        self.assertEqual(r.status_code, 200, 'reactivar no devolvio el permiso')

    def test_D7_suspender_una_empresa_no_silencia_a_la_persona(self):
        """Retirar una REPRESENTACION no es sancionar a un ciudadano: son
        dos cosas distintas y el perfil es uno solo, asi que habia que
        separarlas a mano."""
        _, tok, uid = self._empresa_pendiente()
        self._aprobar(uid)
        self.client.post('/admin/accreditation/permiso',
                         headers=self.cab(None, {'X-Admin-Secret': ADMIN}),
                         json={'tipo': 'organizador', 'user_id': uid,
                               'accion': 'suspender', 'motivo': 'prueba'})
        r = self.client.post('/organizers/debates', headers=self.cab(tok), json={
            'title': _uniq('Ciudadana '), 'context': 'x', 'options': ['A', 'B'],
            'closes_at': '2027-06-30T23:59:59', 'creator_type': 'citizen'})
        self.assertEqual(r.status_code, 200, r.text[:200])

    def test_D8_retirar_un_permiso_exige_motivo(self):
        _, _, uid = self._empresa_pendiente()
        self._aprobar(uid)
        r = self.client.post('/admin/accreditation/permiso',
                             headers=self.cab(None, {'X-Admin-Secret': ADMIN}),
                             json={'tipo': 'organizador', 'user_id': uid,
                                   'accion': 'suspender', 'motivo': '   '})
        self.assertEqual(r.status_code, 422, r.text[:200])

    def test_D9_no_se_suspende_lo_que_no_esta_concedido(self):
        _, _, uid = self._empresa_pendiente()
        r = self.client.post('/admin/accreditation/permiso',
                             headers=self.cab(None, {'X-Admin-Secret': ADMIN}),
                             json={'tipo': 'organizador', 'user_id': uid,
                                   'accion': 'suspender', 'motivo': 'x'})
        self.assertEqual(r.status_code, 409, r.text[:200])

    def test_D10_una_accion_inventada_se_rechaza(self):
        _, _, uid = self._empresa_pendiente()
        r = self.client.post('/admin/accreditation/permiso',
                             headers=self.cab(None, {'X-Admin-Secret': ADMIN}),
                             json={'tipo': 'organizador', 'user_id': uid,
                                   'accion': 'borrar', 'motivo': 'x'})
        self.assertEqual(r.status_code, 422)

    def test_D11_la_segunda_verificacion_sigue_exigiendose_por_sesion(self):
        """Por cabecera no se pide -ese secreto no vive en el navegador-,
        pero desde una sesion si: una sesion abierta en un equipo ajeno no
        puede bastar para habilitar o inhabilitar a una empresa."""
        correo, tok, uid_admin = self.ciudadano()
        os.environ['PREFY_ADMIN_ACCOUNTS'] = f'{uid_admin}:{correo}'
        _, _, uid = self._empresa_pendiente()
        r = self.client.post('/admin/accreditation/decide', headers=self.cab(tok),
                             json={'tipo': 'organizador', 'user_id': uid,
                                   'decision': 'approved', 'motivo': 'sin codigo'})
        self.assertEqual(r.status_code, 403, r.text[:200])
        self.assertIn('codigo', r.text.lower())
        self.db.expire_all()
        p = self.db.query(main.OrganizerProfile).filter(
            main.OrganizerProfile.user_id == uid).first()
        self.assertEqual(p.status, 'pending', 'se aplico sin segundo factor')


# ══════════════════════════════════════════════════════════════════════
# E. LAS PANTALLAS
# ══════════════════════════════════════════════════════════════════════

class TestE_LasPantallas(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.portal = open('voter_portal.html', encoding='utf-8').read()
        cls.panel = main.ADMIN_APPROVE_PAGE_HTML

    def test_E1_el_portal_ofrece_administracion_en_el_menu_de_la_cuenta(self):
        """JC la pidio «accesible desde el menú de mi cuenta», y en el
        telefono la barra superior va demasiado apretada para fiarlo a
        ella sola."""
        self.assertIn('id="admin-card"', self.portal)
        self.assertIn('Abrir administración', self.portal)
        self.assertIn('/admin/approve', self.portal)

    def test_E2_nace_oculta_y_solo_la_revela_el_servidor(self):
        i = self.portal.index('id="admin-card"')
        bloque = self.portal[i - 200:i + 60]
        self.assertIn('display:none', bloque,
                      'la tarjeta de administracion no nace oculta')
        self.assertIn("document.getElementById('admin-card')", self.portal)
        self.assertIn('aplicarMenuAdministracion(d.is_admin)', self.portal,
                      'la decision no viene de /auth/me')

    def test_E3_la_cuenta_autorizada_no_se_escribe_en_el_codigo(self):
        """El repositorio es PUBLICO: la cuenta que manda se nombra por
        variable de entorno, nunca escrita aqui.

        La comprobacion se limita a la cuenta designada. main.py arrastra
        de antes otras direcciones personales (constantes historicas y
        valores por omision de GMAIL_USER / SECURITY_ALERT_EMAILS); sacarlas
        es un trabajo aparte, y fingir aqui que no existen seria peor que
        decirlo.
        """
        for nombre, fuente in (('voter_portal.html', self.portal),
                               ('panel', self.panel),
                               ('main.py', open('main.py', encoding='utf-8').read()),
                               ('preferendum_organizer.html',
                                open('preferendum_organizer.html', encoding='utf-8').read())):
            with self.subTest(archivo=nombre):
                self.assertNotIn('joss0525agreda', fuente)

    def test_E4_la_lista_se_lee_del_entorno(self):
        fuente = open('main.py', encoding='utf-8').read()
        self.assertIn("os.getenv('PREFY_ADMIN_ACCOUNTS'", fuente)

    def test_E5_el_panel_ofrece_todo_lo_que_pidio_JC(self):
        for texto in ('Pendientes', 'Aprobadas', 'Rechazadas', 'Suspendidas',
                      'Historial', 'Ver documento', 'Aprobar', 'Rechazar',
                      'Suspender permiso', 'Reactivar permiso'):
            with self.subTest(texto=texto):
                self.assertIn(texto, self.panel)

    def test_E6_el_panel_no_lleva_secretos_al_navegador(self):
        """La pantalla se autoriza con la SESION, nunca con un secreto.

        La aserción mira que no se ENVÍE ninguno. Buscar «?secret=» a secas
        no vale: la página contiene esa cadena precisamente en el aviso que
        dice que una dirección con secreto no sirve para nada aquí —es lo
        contrario de una fuga—. Me pasó al escribir esta prueba.
        """
        self.assertNotIn('X-Admin-Secret', self.panel,
                         'el navegador conoceria el secreto administrativo')
        for patron in ("?secret=' +", '?secret=" +', 'secret: ', 'secret='):
            if patron == 'secret=':
                continue
            self.assertNotIn(patron, self.panel,
                             f'la pantalla compone una credencial ({patron})')
        # Y la unica mencion que queda es la del aviso defensivo.
        self.assertIn("get('secret')", self.panel)
        self.assertIn('no transporta credenciales', self.panel)


if __name__ == '__main__':
    unittest.main()
