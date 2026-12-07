"""test_acreditacion_empresarial.py — UN SOLO procedimiento de acreditación.

CREAR CONSULTA y CAMPAÑAS comparten identidad de empresa, estados y guardas.
La identidad de una empresa es (país, identificación tributaria normalizada),
nunca su nombre ni el dominio de su correo: los dos son texto que cualquiera
escribe.

Lo que se comprueba, en este orden:

  A. La identidad de la empresa: resolución, reutilización, normalización y
     ausencia de identificación verificable.
  B. Los perfiles históricos: siguen aprobados y siguen SIN vincular.
  C. Las autorizaciones fraudulentas, que es el punto del encargo:
       · autoaprobación
       · supervisor distinto del designado en la solicitud (poseer el token
         no basta)
       · supervisor de OTRA empresa
       · supervisor sin empresa vinculada
       · reutilización del token ya resuelto
     Las cinco, en los DOS portales.
  D. El panel de revisión: el secreto viaja por cabecera y nunca por la URL,
     el listado no lleva documentos, y cada decisión registra quién, cuándo
     y con qué resultado.
  E. Los dos formularios publicados: que envíen de verdad lo que el servidor
     ya verificaba y que consulten el estado antes de ofrecer operar.
"""
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime as _dt, timedelta as _td

# Fechas relativas: un fixture con fechas fijas caduca y pone la suite
# en rojo sin que nada se haya roto. Paso el 6 de diciembre de 2026 con
# test_campanas_portal.
_AYER      = (_dt.utcnow() - _td(days=1)).strftime('%Y-%m-%dT00:00:00')
_EN_UN_MES = (_dt.utcnow() + _td(days=30)).strftime('%Y-%m-%dT23:59:59')
import unittest
import uuid

_TMP = tempfile.mkdtemp(prefix='prefy_acred_')
os.environ['DATABASE_URL'] = f'sqlite:///{os.path.join(_TMP, "acred.db")}'
os.environ.setdefault('ADMIN_SECRET', 'acred-solo-local')
os.environ.setdefault('JWT_SECRET', 'acred-solo-local')
os.environ.pop('ADMIN_SECRET_CANARY', None)

import bcrypt                                    # noqa: E402
from fastapi.testclient import TestClient        # noqa: E402

import main                                      # noqa: E402

ADMIN = os.environ['ADMIN_SECRET']


def _ip():
    _ip.n = getattr(_ip, 'n', 0) + 1
    return {'X-Forwarded-For': f'203.0.113.{_ip.n % 250 + 1}'}


def _uniq(p):
    return f'{p}-{uuid.uuid4().hex[:10]}'


class Base(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)
        cls.db = main.SessionLocal()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def auth(self, uid, rol):
        h = _ip()
        h['Authorization'] = 'Bearer ' + main.make_token(uid, rol)
        return h

    def _usuario(self, rol, email=None, selfie=True):
        em = email or (_uniq('u') + '@empresa-ficticia.invalid')
        u = main.User(name='Representante', email=em, role=rol,
                      password=bcrypt.hashpw(b'x', bcrypt.gensalt()).decode(),
                      country='CL', email_verified=True, selfie_verified=selfie)
        self.db.add(u); self.db.commit(); self.db.refresh(u)
        return u

    def _empresa(self, tax_id=None, country='CL', name='Empresa Ficticia'):
        emp, _ = main._resolver_empresa(
            self.db, country=country, tax_id=tax_id or _uniq('76'),
            name=name, verified_tax_id=True)
        return emp

    def _perfil(self, Modelo, uid, company_id=None, status='pending',
                supervisor=False, org_type='company'):
        p = Modelo(user_id=uid, org_type=org_type, status=status,
                   is_supervisor=supervisor, company_name='Empresa Ficticia',
                   company_id=company_id)
        self.db.add(p); self.db.commit()
        return p


# ══════════════════════════════════════════════════════════════════
# A. LA IDENTIDAD DE LA EMPRESA
# ══════════════════════════════════════════════════════════════════

class TestIdentidadDeEmpresa(Base):

    def test_normaliza_puntos_guiones_y_mayusculas(self):
        self.assertEqual(main._norm_tax_id('76.123.456-7'), '761234567')
        self.assertEqual(main._norm_tax_id(' 76123456-K '), '76123456K')
        self.assertEqual(main._norm_tax_id('76123456-k'), '76123456K')

    def test_mismo_rut_escrito_distinto_es_la_misma_empresa(self):
        a, creada_a = main._resolver_empresa(
            self.db, country='CL', tax_id='77.111.222-3', name='Alfa SpA',
            verified_tax_id=True)
        b, creada_b = main._resolver_empresa(
            self.db, country='cl', tax_id='771112223', name='ALFA SPA',
            verified_tax_id=True)
        self.assertTrue(creada_a)
        self.assertFalse(creada_b)
        self.assertEqual(a.id, b.id)

    def test_mismo_rut_en_otro_pais_es_otra_empresa(self):
        a, _ = main._resolver_empresa(self.db, country='CL', tax_id='77.999.888-1',
                                      name='Beta', verified_tax_id=True)
        b, _ = main._resolver_empresa(self.db, country='AR', tax_id='77.999.888-1',
                                      name='Beta', verified_tax_id=True)
        self.assertNotEqual(a.id, b.id)

    def test_el_nombre_NO_identifica_a_la_empresa(self):
        a, _ = main._resolver_empresa(self.db, country='CL', tax_id='77.555.111-1',
                                      name='Gamma Ltda', verified_tax_id=True)
        b, _ = main._resolver_empresa(self.db, country='CL', tax_id='77.555.222-2',
                                      name='Gamma Ltda', verified_tax_id=True)
        self.assertNotEqual(a.id, b.id,
                            'dos RUT distintos con el mismo nombre no pueden '
                            'resolver a la misma empresa')

    def test_sin_identificacion_no_hay_empresa(self):
        for basura in ('', '   ', '-', '...'):
            emp, creada = main._resolver_empresa(
                self.db, country='CL', tax_id=basura, name='Sin RUT SpA')
            self.assertIsNone(emp, f'{basura!r} no identifica a nadie')
            self.assertFalse(creada)

    def test_sin_pais_no_hay_empresa(self):
        emp, _ = main._resolver_empresa(self.db, country='', tax_id='77.333.444-5',
                                        name='Sin país SpA')
        self.assertIsNone(emp)

    def test_el_indice_unico_existe_en_el_modelo(self):
        nombres = {i.name for i in main.Company.__table__.indexes}
        self.assertIn('ux_companies_country_taxid', nombres)
        ix = next(i for i in main.Company.__table__.indexes
                  if i.name == 'ux_companies_country_taxid')
        self.assertTrue(ix.unique)
        self.assertEqual([c.name for c in ix.columns], ['country', 'tax_id_norm'])

    def test_los_dos_perfiles_tienen_company_id(self):
        for Modelo in (main.OrganizerProfile, main.MarketerProfile):
            self.assertIn('company_id', Modelo.__table__.c,
                          f'{Modelo.__name__} debe poder vincularse a una empresa')
            self.assertTrue(Modelo.__table__.c['company_id'].nullable,
                            'los perfiles históricos quedan en NULL')


# ══════════════════════════════════════════════════════════════════
# B. LOS PERFILES HISTÓRICOS
# ══════════════════════════════════════════════════════════════════

class TestPerfilesHistoricos(Base):

    def test_un_perfil_aprobado_sin_company_id_conserva_su_acceso(self):
        u = self._usuario('organizer')
        self._perfil(main.OrganizerProfile, u.id, company_id=None,
                     status='approved', supervisor=True)
        r = self.client.post('/organizer/consultations',
                             json={'title': _uniq('C'), 'context': 'Ficticia',
                                   'options': ['A', 'B'],
                                   'closes_at': '2027-06-30T23:59:59',
                                   'creator_type': 'company', 'scope': 'country',
                                   'scope_country': 'CL'},
                             headers=self.auth(u.id, 'organizer'))
        self.assertEqual(r.status_code, 200,
                         'un perfil histórico aprobado no pierde acceso por no '
                         f'estar vinculado: {r.text[:200]}')

    def test_la_migracion_no_vincula_ningun_perfil(self):
        cuerpo = _migracion()
        self.assertNotRegex(
            cuerpo, r'UPDATE\s+organizer_profiles\s+SET\s+company_id',
            'la migración nunca asigna company_id a un perfil existente')
        self.assertNotRegex(
            cuerpo, r'UPDATE\s+marketer_profiles\s+SET\s+company_id',
            'la migración nunca asigna company_id a un perfil existente')

    def test_la_migracion_de_company_id_es_aditiva(self):
        cuerpo = _migracion()
        self.assertIn('ADD COLUMN company_id INTEGER', cuerpo)
        self.assertNotIn('DROP COLUMN', cuerpo.upper())
        self.assertNotIn('NOT NULL', cuerpo.split('company_id INTEGER')[1][:80],
                         'la columna tiene que admitir NULL: los perfiles '
                         'históricos quedan sin vincular')


def _migracion():
    """El cuerpo de _migrate(), sin sus comentarios.

    Sin quitar los comentarios, cualquier aserción tropieza con el código
    viejo citado en las explicaciones; ya ha pasado varias veces.
    """
    import inspect
    fuente = inspect.getsource(main._migrate)
    return '\n'.join(l for l in fuente.splitlines()
                      if not l.strip().startswith('#'))


# ══════════════════════════════════════════════════════════════════
# C. AUTORIZACIONES FRAUDULENTAS — LAS CINCO, EN LOS DOS PORTALES
# ══════════════════════════════════════════════════════════════════

class _Fraude:
    """Las mismas cinco pruebas para los dos portales.

    `PORTAL` fija el modelo de perfil, el de solicitud y la ruta.
    """

    def _solicitud(self, empleado, supervisor_email, estado='pending'):
        req = self.SOLICITUD(
            employee_user_id=empleado.id, employee_name=empleado.name,
            employee_email=empleado.email, supervisor_email=supervisor_email,
            token=_uniq('tok'), status=estado)
        self.db.add(req); self.db.commit(); self.db.refresh(req)
        return req

    def _aprobar(self, req, supervisor, accion='approved'):
        return self.client.post(f'{self.RUTA}/{req.token}?action={accion}',
                                headers=self.auth(supervisor.id, self.ROL))

    # ── 1. Nadie se aprueba a sí mismo ────────────────────────────
    def test_autoaprobacion_rechazada(self):
        emp = self._empresa()
        u = self._usuario(self.ROL)
        self._perfil(self.PERFIL, u.id, company_id=emp.id,
                     status='approved', supervisor=True)
        req = self._solicitud(u, u.email)
        r = self._aprobar(req, u)
        self.assertEqual(r.status_code, 403, r.text[:200])
        self.assertIn('propia solicitud', r.json()['detail'])
        self.db.refresh(req)
        self.assertEqual(req.status, 'pending', 'la solicitud sigue sin resolver')

    # ── 2. Poseer el token no basta: hay que ser el designado ─────
    def test_supervisor_distinto_del_designado_rechazado(self):
        emp = self._empresa()
        jefe_real = self._usuario(self.ROL)
        otro_jefe = self._usuario(self.ROL)
        empleado = self._usuario(self.ROL)
        for jefe in (jefe_real, otro_jefe):
            self._perfil(self.PERFIL, jefe.id, company_id=emp.id,
                         status='approved', supervisor=True)
        self._perfil(self.PERFIL, empleado.id, company_id=emp.id)
        req = self._solicitud(empleado, jefe_real.email)
        r = self._aprobar(req, otro_jefe)
        self.assertEqual(r.status_code, 403, r.text[:200])
        self.assertIn('otro supervisor', r.json()['detail'])

    # ── 3. Supervisor de OTRA empresa ─────────────────────────────
    def test_supervisor_de_otra_empresa_rechazado(self):
        emp_a = self._empresa(name='Empresa A')
        emp_b = self._empresa(name='Empresa B')
        self.assertNotEqual(emp_a.id, emp_b.id)
        jefe_b = self._usuario(self.ROL)
        empleado_a = self._usuario(self.ROL)
        self._perfil(self.PERFIL, jefe_b.id, company_id=emp_b.id,
                     status='approved', supervisor=True)
        self._perfil(self.PERFIL, empleado_a.id, company_id=emp_a.id)
        # La solicitud va dirigida al jefe de la otra empresa: aunque el
        # destinatario coincida, la empresa no.
        req = self._solicitud(empleado_a, jefe_b.email)
        r = self._aprobar(req, jefe_b)
        self.assertEqual(r.status_code, 403, r.text[:200])
        self.assertIn('misma empresa', r.json()['detail'])
        perfil = self.db.query(self.PERFIL).filter(
            self.PERFIL.user_id == empleado_a.id).first()
        self.assertEqual(perfil.status, 'pending',
                         'el empleado de la otra empresa sigue pendiente')

    def test_empleado_sin_empresa_vinculada_rechazado(self):
        emp = self._empresa()
        jefe = self._usuario(self.ROL)
        empleado = self._usuario(self.ROL)
        self._perfil(self.PERFIL, jefe.id, company_id=emp.id,
                     status='approved', supervisor=True)
        self._perfil(self.PERFIL, empleado.id, company_id=None)
        req = self._solicitud(empleado, jefe.email)
        r = self._aprobar(req, jefe)
        self.assertEqual(r.status_code, 403, r.text[:200])
        self.assertIn('misma empresa', r.json()['detail'])

    # ── 4. Supervisor sin empresa vinculada (los 21 históricos) ───
    def test_supervisor_historico_sin_vincular_no_puede_acreditar(self):
        emp = self._empresa()
        jefe = self._usuario(self.ROL)
        empleado = self._usuario(self.ROL)
        self._perfil(self.PERFIL, jefe.id, company_id=None,
                     status='approved', supervisor=True)
        self._perfil(self.PERFIL, empleado.id, company_id=emp.id)
        req = self._solicitud(empleado, jefe.email)
        r = self._aprobar(req, jefe)
        self.assertEqual(r.status_code, 403, r.text[:200])
        self.assertIn('revision manual', r.json()['detail'])

    # ── 5. El token no se reutiliza ───────────────────────────────
    def test_token_ya_resuelto_no_se_reutiliza(self):
        emp = self._empresa()
        jefe = self._usuario(self.ROL)
        empleado = self._usuario(self.ROL)
        self._perfil(self.PERFIL, jefe.id, company_id=emp.id,
                     status='approved', supervisor=True)
        self._perfil(self.PERFIL, empleado.id, company_id=emp.id)
        req = self._solicitud(empleado, jefe.email)

        primera = self._aprobar(req, jefe)
        self.assertEqual(primera.status_code, 200, primera.text[:300])
        perfil = self.db.query(self.PERFIL).filter(
            self.PERFIL.user_id == empleado.id).first()
        self.db.refresh(perfil)
        self.assertEqual(perfil.status, 'approved',
                         'la autorización legítima sí funciona')

        segunda = self._aprobar(req, jefe)
        self.assertEqual(segunda.status_code, 404,
                         'un token ya resuelto no vuelve a servir')

    def test_token_inventado_no_sirve(self):
        emp = self._empresa()
        jefe = self._usuario(self.ROL)
        self._perfil(self.PERFIL, jefe.id, company_id=emp.id,
                     status='approved', supervisor=True)
        r = self.client.post(f'{self.RUTA}/{_uniq("inventado")}?action=approved',
                             headers=self.auth(jefe.id, self.ROL))
        self.assertEqual(r.status_code, 404)

    def test_la_autorizacion_legitima_registra_quien_aprobo(self):
        emp = self._empresa()
        jefe = self._usuario(self.ROL)
        empleado = self._usuario(self.ROL)
        self._perfil(self.PERFIL, jefe.id, company_id=emp.id,
                     status='approved', supervisor=True)
        self._perfil(self.PERFIL, empleado.id, company_id=emp.id)
        req = self._solicitud(empleado, jefe.email)
        r = self._aprobar(req, jefe)
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.db.refresh(req)
        self.assertEqual(req.status, 'approved')
        self.assertEqual(req.supervisor_user_id, jefe.id)
        self.assertIsNotNone(req.resolved_at)


class TestFraudeOrganizador(_Fraude, Base):
    PERFIL = main.OrganizerProfile
    SOLICITUD = main.AuthorizationRequest
    RUTA = '/organizer/authorize'
    ROL = 'organizer'


class TestFraudeAnunciante(_Fraude, Base):
    PERFIL = main.MarketerProfile
    SOLICITUD = main.MarketerAuthorizationRequest
    RUTA = '/marketer/authorize'
    ROL = 'marketer'


# ══════════════════════════════════════════════════════════════════
# D. EL PANEL DE REVISIÓN
# ══════════════════════════════════════════════════════════════════

class TestPanelDeRevision(Base):

    def test_sin_cabecera_no_se_entra(self):
        r = self.client.get('/admin/accreditation/pending', headers=_ip())
        self.assertEqual(r.status_code, 403)

    def test_el_secreto_en_la_URL_no_sirve(self):
        r = self.client.get(f'/admin/accreditation/pending?secret={ADMIN}',
                            headers=_ip())
        self.assertEqual(r.status_code, 403,
                         'el secreto por query string queda en el historial, '
                         'en los logs y en el Referer: no se acepta')

    def test_secreto_equivocado_rechazado(self):
        h = _ip(); h['X-Admin-Secret'] = ADMIN + 'x'
        r = self.client.get('/admin/accreditation/pending', headers=h)
        self.assertEqual(r.status_code, 403)

    def test_ninguna_ruta_de_acreditacion_declara_secret_en_la_firma(self):
        import inspect
        for fn in (main.admin_acreditaciones_pendientes,
                   main.admin_acreditacion_documento,
                   main.admin_acreditacion_decidir):
            params = inspect.signature(fn).parameters
            self.assertNotIn('secret', params,
                             f'{fn.__name__} no puede recibir el secreto por URL')

    def _admin(self):
        h = _ip(); h['X-Admin-Secret'] = ADMIN
        return h

    def test_el_listado_no_lleva_documentos_ni_datos_personales(self):
        u = self._usuario('organizer')
        emp = self._empresa()
        p = self._perfil(main.OrganizerProfile, u.id, company_id=emp.id)
        p.cargo_doc_hash = 'a' * 64
        p.cargo_doc_bytes = 'ZmFrZQ=='
        self.db.commit()

        r = self.client.get('/admin/accreditation/pending', headers=self._admin())
        self.assertEqual(r.status_code, 200, r.text[:200])
        cuerpo = r.text
        self.assertNotIn('ZmFrZQ==', cuerpo, 'el documento no viaja en el listado')
        self.assertNotIn(u.email, cuerpo, 'el correo del solicitante no va aquí')
        fila = next(f for f in r.json()['pendientes']
                    if f['user_id'] == u.id and f['tipo'] == 'organizador')
        self.assertTrue(fila['tiene_documento_de_cargo'])
        self.assertEqual(fila['identificacion'], emp.tax_id_norm)

    def test_el_documento_se_consulta_de_uno_en_uno_y_autenticado(self):
        u = self._usuario('marketer')
        p = self._perfil(main.MarketerProfile, u.id, company_id=self._empresa().id)
        p.cargo_doc_hash = 'b' * 64
        p.cargo_doc_bytes = 'ZG9jdW1lbnRv'
        self.db.commit()

        sin = self.client.get(
            f'/admin/accreditation/document?tipo=anunciante&user_id={u.id}',
            headers=_ip())
        self.assertEqual(sin.status_code, 403)

        con = self.client.get(
            f'/admin/accreditation/document?tipo=anunciante&user_id={u.id}',
            headers=self._admin())
        self.assertEqual(con.status_code, 200, con.text[:200])
        self.assertEqual(con.json()['contenido_base64'], 'ZG9jdW1lbnRv')
        self.assertEqual(con.json()['sha256'], 'b' * 64)

    def test_aprobar_vincula_y_registra_la_decision(self):
        u = self._usuario('organizer')
        emp = self._empresa()
        self._perfil(main.OrganizerProfile, u.id, company_id=emp.id)
        r = self.client.post('/admin/accreditation/decide',
                             json={'tipo': 'organizador', 'user_id': u.id,
                                   'decision': 'approved',
                                   'decidido_por': 'JC'},
                             headers=self._admin())
        self.assertEqual(r.status_code, 200, r.text[:300])
        d = r.json()
        self.assertEqual(d['estado'], 'approved')
        self.assertEqual(d['decidido_por'], 'JC')
        self.assertTrue(d['decidido_en'])
        p = self.db.query(main.OrganizerProfile).filter(
            main.OrganizerProfile.user_id == u.id).first()
        self.db.refresh(p)
        self.assertEqual(p.status, 'approved')
        self.assertIsNotNone(p.approved_at)

    def test_no_se_aprueba_una_organizacion_sin_empresa_identificada(self):
        u = self._usuario('marketer')
        self._perfil(main.MarketerProfile, u.id, company_id=None)
        r = self.client.post('/admin/accreditation/decide',
                             json={'tipo': 'anunciante', 'user_id': u.id,
                                   'decision': 'approved', 'decidido_por': 'JC'},
                             headers=self._admin())
        self.assertEqual(r.status_code, 409, r.text[:300])
        self.assertIn('vincular_company_id', r.json()['detail'])

    def test_se_puede_vincular_y_aprobar_en_la_misma_decision(self):
        u = self._usuario('marketer')
        emp = self._empresa()
        self._perfil(main.MarketerProfile, u.id, company_id=None)
        r = self.client.post('/admin/accreditation/decide',
                             json={'tipo': 'anunciante', 'user_id': u.id,
                                   'decision': 'approved', 'decidido_por': 'JC',
                                   'vincular_company_id': emp.id},
                             headers=self._admin())
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.json()['company_id'], emp.id)

    def test_no_se_vincula_a_una_empresa_inexistente(self):
        u = self._usuario('marketer')
        self._perfil(main.MarketerProfile, u.id, company_id=None)
        r = self.client.post('/admin/accreditation/decide',
                             json={'tipo': 'anunciante', 'user_id': u.id,
                                   'decision': 'approved', 'decidido_por': 'JC',
                                   'vincular_company_id': 99999999},
                             headers=self._admin())
        self.assertEqual(r.status_code, 404)

    def test_rechazar_guarda_el_motivo(self):
        u = self._usuario('organizer')
        self._perfil(main.OrganizerProfile, u.id, company_id=self._empresa().id)
        r = self.client.post('/admin/accreditation/decide',
                             json={'tipo': 'organizador', 'user_id': u.id,
                                   'decision': 'rejected',
                                   'motivo': 'El cargo no coincide con el poder',
                                   'decidido_por': 'JC'},
                             headers=self._admin())
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.json()['estado'], 'rejected')
        self.assertIn('no coincide', r.json()['motivo'])

    def test_pedir_antecedentes_mantiene_la_cuenta_pendiente(self):
        u = self._usuario('organizer')
        self._perfil(main.OrganizerProfile, u.id, company_id=self._empresa().id)
        r = self.client.post('/admin/accreditation/decide',
                             json={'tipo': 'organizador', 'user_id': u.id,
                                   'decision': 'more_info',
                                   'motivo': 'Falta el certificado de vigencia',
                                   'decidido_por': 'JC'},
                             headers=self._admin())
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.json()['estado'], 'pending')
        self.assertIn('certificado', r.json()['motivo'])

    def test_decision_invalida_rechazada(self):
        u = self._usuario('organizer')
        self._perfil(main.OrganizerProfile, u.id, company_id=self._empresa().id)
        r = self.client.post('/admin/accreditation/decide',
                             json={'tipo': 'organizador', 'user_id': u.id,
                                   'decision': 'aprobadisimo'},
                             headers=self._admin())
        self.assertEqual(r.status_code, 422)

    def test_tipo_invalido_rechazado(self):
        r = self.client.post('/admin/accreditation/decide',
                             json={'tipo': 'presidente', 'user_id': 1,
                                   'decision': 'approved'},
                             headers=self._admin())
        self.assertEqual(r.status_code, 422)


# ══════════════════════════════════════════════════════════════════
# D bis. COMPLETAR LOS ANTECEDENTES DE UNA SOLICITUD ANTIGUA
# ══════════════════════════════════════════════════════════════════
#
# Las solicitudes anteriores a la acreditacion se registraron con los
# formularios que no enviaban la identificacion tributaria: no hay ninguna
# empresa a la que vincularlas, y sin ella no se pueden aprobar. Quien
# revisa escribe los datos que acaba de comprobar en los antecedentes y se
# resuelven con la MISMA funcion del registro.

def _rut_valido():
    """Un RUT chileno distinto en cada llamada, con digito verificador
    correcto.

    Hace falta uno nuevo por prueba: la base es compartida dentro del
    archivo, asi que si dos pruebas reusan el mismo RUT la segunda
    REUTILIZA la empresa -que es el comportamiento correcto- y la asercion
    de "creada" deja de valer. Me paso.
    """
    _rut_valido.n = getattr(_rut_valido, 'n', 0) + 1
    digitos = 78000000 + _rut_valido.n
    n, suma, mult = digitos, 0, 2
    while n:
        suma += (n % 10) * mult
        n //= 10
        mult = 2 if mult == 7 else mult + 1
    dv = str(11 - suma % 11).replace('10', 'K').replace('11', '0')
    return f'{digitos}-{dv}' 


class TestCompletarAntecedentes(Base):

    def _admin(self):
        h = _ip(); h['X-Admin-Secret'] = ADMIN
        return h

    def _antigua(self, Modelo=None, org_type='company'):
        """Una solicitud como las diez pendientes: sin RUT y sin empresa."""
        Modelo = Modelo or main.OrganizerProfile
        rol = 'organizer' if Modelo is main.OrganizerProfile else 'marketer'
        u = self._usuario(rol)
        p = Modelo(user_id=u.id, org_type=org_type, status='pending',
                   is_supervisor=False, company_name='Empresa Antigua',
                   company_rut='', rut_verified=False, company_id=None)
        self.db.add(p); self.db.commit()
        return u, p

    def _decidir(self, tipo, user_id, **extra):
        cuerpo = {'tipo': tipo, 'user_id': user_id, 'decidido_por': 'JC'}
        cuerpo.update(extra)
        return self.client.post('/admin/accreditation/decide', json=cuerpo,
                                headers=self._admin())

    # ── Condicion 1: se pueden completar y aprobar ────────────────
    def test_completar_y_aprobar(self):
        u, _ = self._antigua()
        rut = _rut_valido()
        r = self._decidir('organizador', u.id, decision='approved',
                          crear_empresa={'country': 'CL', 'tax_id': rut,
                                         'name': 'Empresa Antigua SpA'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        d = r.json()
        self.assertEqual(d['estado'], 'approved')
        self.assertTrue(d['company_id'])
        self.assertTrue(d['empresa']['creada'])
        self.assertEqual(d['empresa']['identificacion_normalizada'],
                         main._norm_tax_id(rut))
        self.assertTrue(d['empresa']['identificacion_verificada'],
                        'el digito verificador de este RUT es correcto')

    def test_completar_y_rechazar(self):
        u, _ = self._antigua()
        r = self._decidir('organizador', u.id, decision='rejected',
                          motivo='El poder no acredita el cargo',
                          crear_empresa={'country': 'CL', 'tax_id': _rut_valido(),
                                         'name': 'Empresa Antigua SpA'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.json()['estado'], 'rejected')
        self.assertIn('no acredita', r.json()['motivo'])

    # ── Condicion 2: escribir los datos NO aprueba ────────────────
    def test_completar_sin_aprobar_deja_la_cuenta_PENDIENTE(self):
        u, _ = self._antigua()
        r = self._decidir('organizador', u.id, decision='more_info',
                          motivo='Falta el certificado de vigencia',
                          crear_empresa={'country': 'CL', 'tax_id': _rut_valido(),
                                         'name': 'Empresa Antigua SpA'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.json()['estado'], 'pending',
                         'identificar la empresa no es acreditar al '
                         'representante')
        self.assertTrue(r.json()['company_id'], 'pero si queda identificada')
        p = self.db.query(main.OrganizerProfile).filter(
            main.OrganizerProfile.user_id == u.id).first()
        self.db.refresh(p)
        self.assertEqual(p.status, 'pending')
        self.assertIsNone(p.approved_at)

    def test_la_decision_es_obligatoria(self):
        u, _ = self._antigua()
        r = self._decidir('organizador', u.id,
                          crear_empresa={'country': 'CL', 'tax_id': _rut_valido(),
                                         'name': 'X'})
        self.assertEqual(r.status_code, 422,
                         'sin decision expresa no pasa nada')

    def test_sin_credencial_no_se_completa_nada(self):
        u, _ = self._antigua()
        r = self.client.post('/admin/accreditation/decide',
                             json={'tipo': 'organizador', 'user_id': u.id,
                                   'decision': 'approved',
                                   'crear_empresa': {'country': 'CL',
                                                     'tax_id': _rut_valido(),
                                                     'name': 'X'}},
                             headers=_ip())
        self.assertEqual(r.status_code, 403)
        p = self.db.query(main.OrganizerProfile).filter(
            main.OrganizerProfile.user_id == u.id).first()
        self.db.refresh(p)
        self.assertEqual(p.status, 'pending')
        self.assertIsNone(p.company_id)

    def test_el_secreto_por_la_URL_tampoco(self):
        u, _ = self._antigua()
        r = self.client.post(f'/admin/accreditation/decide?secret={ADMIN}',
                             json={'tipo': 'organizador', 'user_id': u.id,
                                   'decision': 'approved',
                                   'crear_empresa': {'country': 'CL',
                                                     'tax_id': _rut_valido(),
                                                     'name': 'X'}},
                             headers=_ip())
        self.assertEqual(r.status_code, 403)

    def test_la_decision_queda_registrada(self):
        u, _ = self._antigua()
        r = self._decidir('organizador', u.id, decision='approved',
                          crear_empresa={'country': 'CL', 'tax_id': _rut_valido(),
                                         'name': 'Empresa Antigua SpA'})
        d = r.json()
        self.assertEqual(d['decidido_por'], 'JC')
        self.assertTrue(d['decidido_en'].endswith('Z'))

    # ── Condicion 3: duplicados ───────────────────────────────────
    def test_dos_solicitudes_del_mismo_rut_comparten_empresa(self):
        antes = self.db.query(main.Company).count()
        u1, _ = self._antigua()
        u2, _ = self._antigua(main.MarketerProfile)
        rut = _rut_valido()
        r1 = self._decidir('organizador', u1.id, decision='more_info',
                           crear_empresa={'country': 'CL', 'tax_id': rut,
                                          'name': 'Compartida SpA'})
        r2 = self._decidir('anunciante', u2.id, decision='more_info',
                           crear_empresa={'country': 'cl',
                                          'tax_id': main._norm_tax_id(rut),
                                          'name': 'COMPARTIDA S.P.A.'})
        self.assertEqual(r1.status_code, 200, r1.text[:200])
        self.assertEqual(r2.status_code, 200, r2.text[:200])
        self.assertEqual(r1.json()['company_id'], r2.json()['company_id'],
                         'la identidad es (pais, identificacion), no el nombre')
        self.assertTrue(r1.json()['empresa']['creada'])
        self.assertFalse(r2.json()['empresa']['creada'],
                         'la segunda reutiliza la empresa, no la duplica')
        self.assertEqual(self.db.query(main.Company).count(), antes + 1)

    def test_no_se_reasigna_un_perfil_a_otra_empresa(self):
        u, _ = self._antigua()
        otra = self._empresa()
        self._decidir('organizador', u.id, decision='more_info',
                      vincular_company_id=otra.id)
        r = self._decidir('organizador', u.id, decision='approved',
                          crear_empresa={'country': 'CL', 'tax_id': _rut_valido(),
                                         'name': 'Otra SpA'})
        self.assertEqual(r.status_code, 409, r.text[:300])
        self.assertIn('otra empresa', r.json()['detail'])

    def test_las_dos_vias_juntas_se_rechazan(self):
        u, _ = self._antigua()
        emp = self._empresa()
        r = self._decidir('organizador', u.id, decision='approved',
                          vincular_company_id=emp.id,
                          crear_empresa={'country': 'CL', 'tax_id': _rut_valido(),
                                         'name': 'X'})
        self.assertEqual(r.status_code, 422)

    # ── Datos insuficientes: nunca se inventa una empresa ─────────
    def test_sin_identificacion_normalizable_no_se_crea_nada(self):
        for basura in ('', '   ', '-', '...'):
            u, _ = self._antigua()
            antes = self.db.query(main.Company).count()
            r = self._decidir('organizador', u.id, decision='approved',
                              crear_empresa={'country': 'CL',
                                             'tax_id': basura, 'name': 'X'})
            self.assertEqual(r.status_code, 422, f'{basura!r}: {r.text[:120]}')
            self.assertEqual(self.db.query(main.Company).count(), antes)
            p = self.db.query(main.OrganizerProfile).filter(
                main.OrganizerProfile.user_id == u.id).first()
            self.db.refresh(p)
            self.assertEqual(p.status, 'pending')

    def test_sin_pais_ni_razon_social_no_se_crea_nada(self):
        u, _ = self._antigua()
        r = self._decidir('organizador', u.id, decision='approved',
                          crear_empresa={'tax_id': _rut_valido(), 'name': 'X'})
        self.assertEqual(r.status_code, 422)
        r = self._decidir('organizador', u.id, decision='approved',
                          crear_empresa={'country': 'CL', 'tax_id': _rut_valido()})
        self.assertEqual(r.status_code, 422)

    def test_crear_empresa_tiene_que_ser_un_objeto(self):
        u, _ = self._antigua()
        r = self._decidir('organizador', u.id, decision='approved',
                          crear_empresa='Empresa Antigua SpA')
        self.assertEqual(r.status_code, 422)

    def test_un_rut_con_digito_equivocado_no_queda_verificado(self):
        u, _ = self._antigua()
        r = self._decidir('organizador', u.id, decision='more_info',
                          crear_empresa={'country': 'CL',
                                         'tax_id': '78.555.222-1',
                                         'name': 'Digito Malo SpA'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertFalse(r.json()['empresa']['identificacion_verificada'],
                         'se identifica pero NO se marca como verificada')

    def test_empresa_extranjera_se_identifica_sin_verificar(self):
        u, _ = self._antigua()
        r = self._decidir('organizador', u.id, decision='more_info',
                          crear_empresa={'country': 'ES',
                                         'tax_id': 'B-12345678',
                                         'name': 'Sociedad Iberica SL'})
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertTrue(r.json()['company_id'])
        self.assertFalse(r.json()['empresa']['identificacion_verificada'],
                         'fuera de Chile no hay validador: igual que en el '
                         'registro, queda sin verificar')

    # ── Condicion 3: las guardas del supervisor siguen intactas ───
    def test_completar_NO_abre_la_puerta_a_otra_empresa(self):
        """Tras completar los antecedentes, un supervisor de OTRA empresa
        sigue sin poder acreditar a este representante."""
        u, _ = self._antigua(main.MarketerProfile)
        r = self._decidir('anunciante', u.id, decision='more_info',
                          crear_empresa={'country': 'CL', 'tax_id': _rut_valido(),
                                         'name': 'Empresa Antigua SpA'})
        self.assertEqual(r.status_code, 200, r.text[:200])

        otra = self._empresa()
        jefe = self._usuario('marketer')
        self._perfil(main.MarketerProfile, jefe.id, company_id=otra.id,
                     status='approved', supervisor=True)
        req = main.MarketerAuthorizationRequest(
            employee_user_id=u.id, employee_name=u.name,
            employee_email=u.email, supervisor_email=jefe.email,
            token=_uniq('tok'), status='pending')
        self.db.add(req); self.db.commit()
        rr = self.client.post(f'/marketer/authorize/{req.token}?action=approved',
                              headers=self.auth(jefe.id, 'marketer'))
        self.assertEqual(rr.status_code, 403, rr.text[:200])
        self.assertIn('misma empresa', rr.json()['detail'])

    def test_un_ciudadano_no_necesita_empresa(self):
        u = self._usuario('organizer')
        self._perfil(main.OrganizerProfile, u.id, company_id=None,
                     status='pending', org_type=main._ORG_TYPE_PERSONA)
        r = self._decidir('organizador', u.id, decision='approved')
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.json()['estado'], 'approved')
        self.assertIsNone(r.json()['company_id'])


# ══════════════════════════════════════════════════════════════════
# D ter. EL CICLO COMPLETO: SOLICITUD -> REVISION -> DECISION -> AVISO
# ══════════════════════════════════════════════════════════════════

class TestCicloCompleto(Base):
    """Cualquier empresa y representante nuevos, no casos particulares."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._web = main._verify_company_web
        cls._dom = main._verify_email_domain
        cls._get = main._requests.get
        cls._post = main._requests.post
        main._verify_company_web = lambda *a, **k: {'valid': True}
        main._verify_email_domain = lambda *a, **k: {'valid': True}
        main._requests.get = lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError('sin red en pruebas'))
        # Los correos no salen: se registran para poder comprobarlos.
        cls.enviados = []

        class _Resp:
            status_code = 200
            def json(self): return {'id': 'prueba'}

        def _capturar(url, **kw):
            cls.enviados.append({'url': url, 'json': kw.get('json') or {}})
            return _Resp()
        main._requests.post = _capturar
        os.environ['RESEND_API_KEY'] = 'clave-de-prueba-local'

    @classmethod
    def tearDownClass(cls):
        main._verify_company_web = cls._web
        main._verify_email_domain = cls._dom
        main._requests.get = cls._get
        main._requests.post = cls._post
        os.environ.pop('RESEND_API_KEY', None)
        super().tearDownClass()

    def _admin(self):
        h = _ip(); h['X-Admin-Secret'] = ADMIN
        return h

    def _solicitud(self, ruta='/marketer/register', **extra):
        """Una empresa NUEVA pide acreditacion, por la ruta real."""
        type(self).enviados.clear()
        correo = _uniq('rep') + '@empresa-ficticia.invalid'
        cuerpo = {'name': _uniq('Empresa') + ' SpA', 'email': correo,
                  'password': 'Clave-de-prueba-2026', 'country': 'CL',
                  'company_name': _uniq('Empresa') + ' SpA',
                  'business_category': 'retail_comercio',
                  'company_rut': _rut_valido(), 'cargo': 'Gerente',
                  'company_web': 'https://www.empresa-ficticia.invalid',
                  'is_supervisor': True, 'phone': '+56900000000'}
        cuerpo.update(extra)
        r = self.client.post(ruta, json=cuerpo, headers=_ip())
        self.assertEqual(r.status_code, 200, r.text[:300])
        u = self.db.query(main.User).filter(
            main.func.lower(main.User.email) == correo.lower()).first()
        return r.json().get('token', ''), u, correo

    # ── 1. Queda pendiente y se avisa a quien revisa ──────────────
    def test_la_solicitud_queda_pendiente_y_avisa_al_revisor(self):
        _, u, _ = self._solicitud()
        p = self.db.query(main.MarketerProfile).filter(
            main.MarketerProfile.user_id == u.id).first()
        self.assertEqual(p.status, 'pending')
        avisos = [e for e in self.enviados
                  if main.REVISION_ACREDITACION_EMAIL in (e['json'].get('to') or [])]
        self.assertTrue(avisos, f'no se avisó a quien revisa: {self.enviados}')
        cuerpo = json.dumps(avisos[-1]['json'], ensure_ascii=False)
        self.assertIn('acreditacion', cuerpo.lower())
        for prohibido in ('password', 'Clave-de-prueba', 'X-Admin-Secret',
                          'secret='):
            self.assertNotIn(prohibido, cuerpo,
                             f'el aviso no puede llevar {prohibido}')

    def test_tambien_para_CREAR_CONSULTA(self):
        """El mismo mecanismo, no uno duplicado."""
        # OrganizerRegisterFullInput trae org_type='person' por omision; el
        # portal lo envia explicitamente desde la correccion del formulario.
        _, u, _ = self._solicitud(ruta='/organizer/register', org_type='company')
        p = self.db.query(main.OrganizerProfile).filter(
            main.OrganizerProfile.user_id == u.id).first()
        self.assertEqual(p.status, 'pending')
        self.assertTrue([e for e in self.enviados
                         if main.REVISION_ACREDITACION_EMAIL in (e['json'].get('to') or [])])

    # ── 2. Revisión: todos los datos y el documento ───────────────
    def test_la_revision_ve_los_datos_y_el_documento(self):
        tok, u, _ = self._solicitud()
        pdf = b'%PDF-1.4 documento ficticio\n%%EOF'
        r = self.client.post('/marketer/upload-cargo-doc',
                             files={'file': ('doc.pdf', pdf, 'application/pdf')},
                             headers={'Authorization': 'Bearer ' + tok, **_ip()})
        self.assertEqual(r.status_code, 200, r.text[:200])
        pend = self.client.get('/admin/accreditation/pending',
                               headers=self._admin()).json()['pendientes']
        fila = next(f for f in pend if f['user_id'] == u.id and f['tipo'] == 'anunciante')
        for campo in ('org_type', 'cargo', 'company_id', 'pais', 'identificacion',
                      'identificacion_verificada', 'verificaciones',
                      'tiene_documento_de_cargo', 'solicitado_en'):
            self.assertIn(campo, fila)
        self.assertTrue(fila['tiene_documento_de_cargo'])
        doc = self.client.get(
            f'/admin/accreditation/document?tipo=anunciante&user_id={u.id}',
            headers=self._admin())
        self.assertEqual(doc.status_code, 200, doc.text[:200])
        self.assertEqual(doc.json()['sha256'],
                         hashlib.sha256(pdf).hexdigest(),
                         'el documento guardado no es el que se envió')

    # ── 3 y 5. Las tres decisiones, con registro y aviso ──────────
    def _decidir(self, u, decision, **extra):
        type(self).enviados.clear()
        cuerpo = {'tipo': 'anunciante', 'user_id': u.id, 'decision': decision,
                  'decidido_por': 'JC'}
        cuerpo.update(extra)
        return self.client.post('/admin/accreditation/decide', json=cuerpo,
                                headers=self._admin())

    def _aviso_al_solicitante(self, correo):
        return [e for e in self.enviados if correo in (e['json'].get('to') or [])]

    def test_aprobar_registra_avisa_y_habilita_el_panel(self):
        tok, u, correo = self._solicitud()
        r = self._decidir(u, 'approved')
        self.assertEqual(r.status_code, 200, r.text[:300])
        d = r.json()
        self.assertEqual(d['estado'], 'approved')
        self.assertEqual(d['decidido_por'], 'JC')
        self.assertTrue(d['decidido_en'].endswith('Z'))
        self.assertTrue(d['notificado_al_solicitante'],
                        'no se avisó al representante de su aprobación')
        avisos = self._aviso_al_solicitante(correo)
        self.assertTrue(avisos, 'el representante no recibió nada')
        texto = json.dumps(avisos[-1]['json'], ensure_ascii=False)
        self.assertIn('APROBADA', texto)
        for prohibido in ('Clave-de-prueba', 'secret', 'Bearer'):
            self.assertNotIn(prohibido, texto,
                             f'el aviso no puede llevar {prohibido}')
        # Y el acceso queda habilitado SIN ninguna otra intervencion.
        est = self.client.get('/marketer/status',
                              headers={'Authorization': 'Bearer ' + tok, **_ip()})
        self.assertEqual(est.json()['status'], 'approved')

    def test_rechazar_avisa_con_el_motivo(self):
        _, u, correo = self._solicitud()
        r = self._decidir(u, 'rejected', motivo='El poder no acredita el cargo')
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.json()['estado'], 'rejected')
        self.assertTrue(r.json()['notificado_al_solicitante'])
        texto = json.dumps(self._aviso_al_solicitante(correo)[-1]['json'],
                           ensure_ascii=False)
        self.assertIn('NO fue aprobada', texto)
        self.assertIn('no acredita el cargo', texto)

    def test_pedir_antecedentes_avisa_y_deja_pendiente(self):
        _, u, correo = self._solicitud()
        r = self._decidir(u, 'more_info', motivo='Falta certificado de vigencia')
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.json()['estado'], 'pending')
        texto = json.dumps(self._aviso_al_solicitante(correo)[-1]['json'],
                           ensure_ascii=False)
        self.assertIn('antecedentes adicionales', texto)
        self.assertIn('certificado de vigencia', texto)

    # ── 4. Habilitado sin ninguna otra intervencion ───────────────
    def test_tras_aprobar_el_representante_opera_sin_mas_tramites(self):
        tok, u, correo = self._solicitud()
        cab = {'Authorization': 'Bearer ' + tok, **_ip()}
        bloq = self.client.post('/payments/demo-credits', json={}, headers=cab)
        self.assertEqual(bloq.status_code, 403, 'pendiente debe estar bloqueado')
        self._decidir(u, 'approved')
        # El correo lo exige el servidor por su cuenta: se confirma como en
        # el portal, leyendo el codigo de la base.
        otp = self.client.get(f'/admin/test-otp?email={correo}&secret={ADMIN}',
                              headers=_ip()).json()['code']
        self.client.post('/verify/email/confirm', json={'code': otp}, headers=cab)
        libre = self.client.post('/payments/demo-credits', json={}, headers=cab)
        self.assertEqual(libre.status_code, 200,
                         f'tras aprobar no deberia hacer falta nada mas: {libre.text[:200]}')
        camp = self.client.post('/marketer/campaigns', json={
            'advertiser_email': correo, 'advertiser_name': 'Empresa Ficticia',
            'campaign_title': _uniq('Campana'), 'budget_clp': 95000,
            'value_class': 'DEMO', 'target_country': 'CL',
            'start_date': _AYER, 'end_date': _EN_UN_MES,
            'ad_type': 'banner'}, headers=cab)
        self.assertEqual(camp.status_code, 200, camp.text[:200])
        c = self.db.query(main.AdCampaign).filter(
            main.AdCampaign.id == camp.json()['campaign_id']).first()
        self.assertFalse(c.is_active, 'la campaña debe nacer pausada')

    # ── 7. Una sola puerta: la ruta antigua aplica la misma regla ──
    def test_la_ruta_antigua_no_es_una_segunda_puerta(self):
        _, u, correo = self._solicitud(company_rut='')     # sin identificacion
        p = self.db.query(main.MarketerProfile).filter(
            main.MarketerProfile.user_id == u.id).first()
        self.assertIsNone(p.company_id)
        r = self.client.post(f'/admin/marketer/{u.id}/status'
                             f'?secret={ADMIN}&status=approved', headers=_ip())
        self.assertEqual(r.status_code, 409,
                         'la ruta antigua aprobaba sin empresa identificada')
        self.db.expire_all()
        p = self.db.query(main.MarketerProfile).filter(
            main.MarketerProfile.user_id == u.id).first()
        self.assertEqual(p.status, 'pending')

    def test_la_ruta_antigua_tambien_avisa_al_solicitante(self):
        _, u, correo = self._solicitud()
        type(self).enviados.clear()
        r = self.client.post(f'/admin/marketer/{u.id}/status'
                             f'?secret={ADMIN}&status=approved', headers=_ip())
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertTrue(r.json()['notificado_al_solicitante'])
        self.assertTrue(self._aviso_al_solicitante(correo))

    # ── La pantalla de revision ───────────────────────────────────
    def test_la_pantalla_de_revision_no_transporta_credenciales(self):
        h = main.ADMIN_APPROVE_PAGE_HTML
        self.assertNotIn("?secret=' + encodeURIComponent(secret)", h,
                         'ya no se pasa por la dirección')
        self.assertNotIn('X-Admin-Secret', h,
                         'el navegador no debe conocer el secreto')
        # 3 DIC 2026 — el listado paso de /pending a /solicitudes, que
        # ademas de lo pendiente devuelve lo aprobado, lo rechazado, lo
        # suspendido y los contadores. Se exigen todas las rutas que la
        # pantalla usa ahora, incluidas las nuevas: la comprobacion no se
        # relaja, se amplia.
        self.assertIn('/admin/accreditation/solicitudes', h)
        self.assertIn('/admin/accreditation/document', h)
        self.assertIn('/admin/accreditation/decide', h)
        self.assertIn('/admin/accreditation/historial', h)
        self.assertIn('/admin/accreditation/permiso', h)
        for texto in ('Aprobar', 'Rechazar', 'Pedir antecedentes',
                      'Ver documento', 'crear_empresa',
                      'Suspender permiso', 'Reactivar permiso', 'Historial'):
            self.assertIn(texto, h, f'la pantalla no ofrece {texto}')
        # Y las decisiones siguen pidiendo el segundo factor.
        self.assertIn('/admin/accreditation/request-code', h)
        self.assertIn('codigo_verificacion', h)


# ══════════════════════════════════════════════════════════════════
# D quater. SOLO ADMINISTRADORES AUTORIZADOS
# ══════════════════════════════════════════════════════════════════
#
# La plataforma esta abierta a ciudadanos de todo el mundo. Conocer la URL
# no puede conceder nada, y tener una sesion valida tampoco: lo que se
# exige es el ROL, comprobado en la base por el servidor.

RUTAS_ADMIN = [
    ('GET',  '/admin/accreditation/pending', None),
    ('GET',  '/admin/accreditation/document?tipo=anunciante&user_id=1', None),
    ('POST', '/admin/accreditation/decide',
     {'tipo': 'anunciante', 'user_id': 1, 'decision': 'approved'}),
    ('POST', '/admin/accreditation/request-code', None),
]


class TestSoloAdministradores(Base):

    def _llamar(self, metodo, ruta, cuerpo, cab):
        if metodo == 'GET':
            return self.client.get(ruta, headers=cab)
        return self.client.post(ruta, json=(cuerpo or {}), headers=cab)

    def setUp(self):
        super().setUp() if hasattr(super(), 'setUp') else None
        self._lista_previa = os.environ.get('PREFY_ADMIN_ACCOUNTS')

    def tearDown(self):
        if self._lista_previa is None:
            os.environ.pop('PREFY_ADMIN_ACCOUNTS', None)
        else:
            os.environ['PREFY_ADMIN_ACCOUNTS'] = self._lista_previa
        if hasattr(super(), 'tearDown'):
            super().tearDown()

    def _sesion(self, rol, rol_en_base=None):
        """Una sesion real de la plataforma, con el rol indicado.

        3 DIC 2026 — pedir rol 'admin' aqui ya no basta para la
        administracion general: desde que JC pidio que fallara cerrado, la
        unica fuente es la lista nominal PREFY_ADMIN_ACCOUNTS. Asi que una
        sesion administrativa se construye NOMBRANDO la cuenta, que es
        exactamente lo que hara produccion. La columna role sigue puesta
        para que el resto de la suite -que la usa para otras cosas- no
        cambie.
        """
        u = self._usuario(rol_en_base or rol)
        h = _ip()
        h['Authorization'] = 'Bearer ' + main.make_token(u.id, rol)
        if rol == 'admin':
            os.environ['PREFY_ADMIN_ACCOUNTS'] = f'{u.id}:{u.email}'
        return u, h

    def test_un_ciudadano_con_sesion_valida_no_entra(self):
        _, cab = self._sesion('voter')
        for metodo, ruta, cuerpo in RUTAS_ADMIN:
            r = self._llamar(metodo, ruta, cuerpo, cab)
            self.assertEqual(r.status_code, 403,
                             f'{metodo} {ruta} dejo entrar a un ciudadano: '
                             f'{r.status_code} {r.text[:120]}')

    def test_un_representante_empresarial_aprobado_no_entra(self):
        u, cab = self._sesion('marketer')
        self._perfil(main.MarketerProfile, u.id, company_id=self._empresa().id,
                     status='approved', supervisor=True)
        for metodo, ruta, cuerpo in RUTAS_ADMIN:
            r = self._llamar(metodo, ruta, cuerpo, cab)
            self.assertEqual(r.status_code, 403,
                             f'{metodo} {ruta} dejo entrar a un anunciante '
                             f'acreditado: {r.status_code}')

    def test_un_organizador_aprobado_no_entra(self):
        u, cab = self._sesion('organizer')
        self._perfil(main.OrganizerProfile, u.id, company_id=self._empresa().id,
                     status='approved', supervisor=True)
        for metodo, ruta, cuerpo in RUTAS_ADMIN:
            r = self._llamar(metodo, ruta, cuerpo, cab)
            self.assertEqual(r.status_code, 403, f'{metodo} {ruta}: {r.status_code}')

    def test_sin_credencial_alguna_no_se_entra(self):
        for metodo, ruta, cuerpo in RUTAS_ADMIN:
            r = self._llamar(metodo, ruta, cuerpo, _ip())
            self.assertIn(r.status_code, (401, 403),
                          f'{metodo} {ruta}: {r.status_code}')

    def test_un_token_que_DICE_admin_no_basta_si_la_base_dice_otra_cosa(self):
        """get_current_user deja que el rol del TOKEN sobrescriba el de la
        base. Para la administracion de acreditaciones eso no vale: la
        autoridad es la fila del usuario."""
        u = self._usuario('voter')                    # en la base: voter
        cab = _ip()
        cab['Authorization'] = 'Bearer ' + main.make_token(u.id, 'admin')
        for metodo, ruta, cuerpo in RUTAS_ADMIN:
            r = self._llamar(metodo, ruta, cuerpo, cab)
            self.assertEqual(r.status_code, 403,
                             f'{metodo} {ruta} acepto un rol inventado en el '
                             f'token: {r.status_code}')

    def test_un_token_firmado_con_otra_clave_no_basta(self):
        u = self._usuario('admin')
        import jwt as _jwt
        falso = _jwt.encode({'sub': str(u.id), 'role': 'admin',
                             'exp': main.datetime.utcnow() + main.timedelta(days=1)},
                            'otra-clave-cualquiera', algorithm='HS256')
        cab = _ip(); cab['Authorization'] = 'Bearer ' + falso
        r = self.client.get('/admin/accreditation/pending', headers=cab)
        self.assertEqual(r.status_code, 403)

    def test_un_administrador_SI_entra_con_su_sesion(self):
        u, cab = self._sesion('admin')
        r = self.client.get('/admin/accreditation/pending', headers=cab)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertIn('pendientes', r.json())

    def test_el_administrador_necesita_SEGUNDA_verificacion_para_decidir(self):
        admin, cab = self._sesion('admin')
        sol = self._usuario('marketer')
        self._perfil(main.MarketerProfile, sol.id,
                     company_id=self._empresa().id, status='pending')
        sin = self.client.post('/admin/accreditation/decide',
                               json={'tipo': 'anunciante', 'user_id': sol.id,
                                     'decision': 'approved'}, headers=cab)
        self.assertEqual(sin.status_code, 403,
                         'una sesion abierta no debe bastar para habilitar '
                         'a una empresa')
        self.assertIn('codigo', sin.json()['detail'].lower())
        p = self.db.query(main.MarketerProfile).filter(
            main.MarketerProfile.user_id == sol.id).first()
        self.db.refresh(p)
        self.assertEqual(p.status, 'pending', 'no se decidio nada')

        mal = self.client.post('/admin/accreditation/decide',
                               json={'tipo': 'anunciante', 'user_id': sol.id,
                                     'decision': 'approved',
                                     'codigo_verificacion': '000000'}, headers=cab)
        self.assertEqual(mal.status_code, 403, 'acepto un codigo inventado')

        rc = self.client.post('/admin/accreditation/request-code', headers=cab)
        self.assertEqual(rc.status_code, 200, rc.text[:200])
        self.assertTrue(rc.json()['requiere_codigo'])
        otp = self.db.query(main.OTPCode).filter(
            main.OTPCode.user_id == admin.id,
            main.OTPCode.used == False).order_by(main.OTPCode.id.desc()).first()
        bien = self.client.post('/admin/accreditation/decide',
                                json={'tipo': 'anunciante', 'user_id': sol.id,
                                      'decision': 'approved',
                                      'codigo_verificacion': otp.code}, headers=cab)
        self.assertEqual(bien.status_code, 200, bien.text[:300])
        self.assertEqual(bien.json()['estado'], 'approved')
        self.assertIn(f'user {admin.id}', bien.json()['decidido_por'],
                      'la decision debe quedar a nombre de quien la tomo')

    def test_el_codigo_no_se_reutiliza(self):
        admin, cab = self._sesion('admin')
        s1 = self._usuario('marketer')
        s2 = self._usuario('marketer')
        emp = self._empresa()
        for u in (s1, s2):
            self._perfil(main.MarketerProfile, u.id, company_id=emp.id,
                         status='pending')
        self.client.post('/admin/accreditation/request-code', headers=cab)
        otp = self.db.query(main.OTPCode).filter(
            main.OTPCode.user_id == admin.id,
            main.OTPCode.used == False).order_by(main.OTPCode.id.desc()).first()
        codigo = otp.code
        r1 = self.client.post('/admin/accreditation/decide',
                              json={'tipo': 'anunciante', 'user_id': s1.id,
                                    'decision': 'approved',
                                    'codigo_verificacion': codigo}, headers=cab)
        self.assertEqual(r1.status_code, 200, r1.text[:200])
        r2 = self.client.post('/admin/accreditation/decide',
                              json={'tipo': 'anunciante', 'user_id': s2.id,
                                    'decision': 'approved',
                                    'codigo_verificacion': codigo}, headers=cab)
        self.assertEqual(r2.status_code, 403, 'el codigo se reutilizo')

    def test_el_codigo_de_otro_administrador_no_sirve(self):
        a1, cab1 = self._sesion('admin')
        a2, _ = self._sesion('admin')
        sol = self._usuario('marketer')
        self._perfil(main.MarketerProfile, sol.id,
                     company_id=self._empresa().id, status='pending')
        self.db.add(main.OTPCode(user_id=a2.id, email=a2.email, code='123456',
                                 channel='email',
                                 expires_at=main.datetime.utcnow()
                                 + main.timedelta(minutes=10)))
        self.db.commit()
        r = self.client.post('/admin/accreditation/decide',
                             json={'tipo': 'anunciante', 'user_id': sol.id,
                                   'decision': 'approved',
                                   'codigo_verificacion': '123456'}, headers=cab1)
        self.assertEqual(r.status_code, 403,
                         'acepto el codigo emitido a OTRO administrador')

    def test_la_cabecera_sigue_sirviendo_fuera_del_navegador(self):
        h = _ip(); h['X-Admin-Secret'] = ADMIN
        r = self.client.get('/admin/accreditation/pending', headers=h)
        self.assertEqual(r.status_code, 200, r.text[:200])

    def test_el_menu_del_portal_se_revela_con_el_rol_del_servidor(self):
        portal = open('voter_portal.html', encoding='utf-8').read()
        self.assertIn('id="admin-menu"', portal)
        self.assertIn('Solicitudes de acreditación', portal)
        self.assertIn('/admin/approve', portal)
        self.assertIn('aplicarMenuAdministracion(d.is_admin)', portal,
                      'el menu debe depender de lo que diga el servidor')
        # Oculto por omision: un ciudadano no lo ve ni un instante.
        i = portal.index('id="admin-menu"')
        self.assertIn('display:none', portal[i:i + 120])

    def test_auth_me_informa_del_rol(self):
        _, cab = self._sesion('voter')
        d = self.client.get('/auth/me', headers=cab).json()
        self.assertIs(d['is_admin'], False)
        _, cab_a = self._sesion('admin')
        d = self.client.get('/auth/me', headers=cab_a).json()
        self.assertIs(d['is_admin'], True)

    def test_la_pantalla_no_pide_ningun_secreto_al_navegador(self):
        h = main.ADMIN_APPROVE_PAGE_HTML
        self.assertNotIn('X-Admin-Secret', h,
                         'el navegador no debe conocer el secreto')
        self.assertNotIn('ADMIN_SECRET', h)
        self.assertIn("'Authorization': 'Bearer ' + tok()", h)
        self.assertIn('/admin/accreditation/request-code', h,
                      'falta la segunda verificacion en la pantalla')


# ══════════════════════════════════════════════════════════════════
# E. EL AVISO AL REVISOR NO LLEVA DATOS PERSONALES NI DOCUMENTOS
# ══════════════════════════════════════════════════════════════════

class TestAvisoDeRevision(Base):

    def test_el_aviso_no_lleva_documentos_ni_credenciales(self):
        import inspect
        cuerpo = inspect.getsource(main._notificar_revision_acreditacion)
        for prohibido in ('cargo_doc_bytes', 'cargo_doc_hash', 'password',
                          'make_token', 'ADMIN_SECRET'):
            self.assertNotIn(prohibido, cuerpo,
                             f'el correo de revisión no puede llevar {prohibido}')

    def test_el_aviso_nunca_lanza(self):
        # Sin proveedor de correo la solicitud sigue existiendo igual: la
        # notificación es un aviso, no la autorización.
        ok = main._notificar_revision_acreditacion(
            perfil_tipo='organizador', user_id=1, company_id=None,
            company_name='X', country='CL', tax_id_norm='',
            cargo='Gerente', tiene_documento=False, motivo='prueba')
        self.assertIn(ok, (True, False))


# ══════════════════════════════════════════════════════════════════
# F. LOS DOS FORMULARIOS PUBLICADOS
# ══════════════════════════════════════════════════════════════════

def _js(ruta):
    s = open(ruta, encoding='utf-8').read()
    bloques = re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', s, re.S)
    return s, '\n'.join(bloques)


class TestFormularioCrearConsulta(Base):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.html, cls.js = _js('preferendum_organizer.html')

    def test_pregunta_a_quien_representa(self):
        self.assertIn('id="r-org-type"', self.html)
        for valor in ('value="person"', 'value="company"', 'value="public"'):
            self.assertIn(valor, self.html)

    def test_pide_identificacion_tributaria_cargo_y_web(self):
        for campo in ('id="r-tax-id"', 'id="r-cargo"', 'id="r-web"',
                      'id="r-country"'):
            self.assertIn(campo, self.html)

    def test_el_registro_envia_org_type(self):
        self.assertIn('org_type: tipo', self.js,
                      'sin org_type todo perfil nacía person y se aprobaba solo')

    def test_el_registro_envia_los_datos_que_el_servidor_verifica(self):
        for clave in ('cuerpo.company_name', 'cuerpo.company_rut',
                      'cuerpo.company_web', 'cuerpo.cargo'):
            self.assertIn(clave, self.js)

    def test_el_registro_ofrece_la_via_del_supervisor(self):
        self.assertIn('id="r-tiene-supervisor"', self.html)
        self.assertIn('cuerpo.is_supervisor', self.js)
        self.assertIn('cuerpo.supervisor_email', self.js)

    def test_ya_no_envia_el_campo_inexistente_organization(self):
        self.assertNotIn('organization:org', self.js.replace(' ', ''),
                         'el servidor descartaba ese campo en silencio')

    def test_consulta_el_estado_de_acreditacion(self):
        self.assertIn('/organizer/status', self.js)
        self.assertIn('_estadoOrganizador', self.js)

    def test_oculta_nueva_consulta_cuando_no_puede_publicar(self):
        self.assertIn('can_create_consultations', self.js)
        self.assertRegex(self.js, r"nueva-consulta-cta")

    def test_conecta_la_subida_del_documento_de_cargo(self):
        self.assertIn('/organizer/upload-cargo-doc', self.js)
        self.assertIn('subirDocCargo', self.js)
        self.assertIn('id="acred-subir-doc"', self.html)

    def test_escapa_el_html_del_estado(self):
        """El estado que viene del servidor no puede inyectar HTML.

        3 DIC 2026 — la prueba exigia el literal `_escaparHtml(est.status`.
        El campo pasó a llamarse `estado_solicitud_empresarial` (hay dos
        estados distintos que antes se confundian en uno), y la prueba se
        puso roja aunque el escape seguia ahi. Vigilaba un NOMBRE.
        Ahora vigila la conducta: todo lo que venga de `est.` y se inyecte
        en innerHTML pasa por _escaparHtml.
        """
        import re
        # Cada interpolacion de un campo del estado dentro del innerHTML
        # tiene que ir envuelta. Se buscan las que NO lo estan.
        sospechosas = re.findall(r"\+\s*(est\.[a-z_]+)\s*\+", self.js)
        for expr in sospechosas:
            self.fail(f'{expr} se concatena al HTML sin _escaparHtml')
        self.assertIn('_escaparHtml(est.', self.js,
                      'el estado del servidor ya no se escapa en ninguna parte')
        for campo in ('estado_solicitud_empresarial', 'company_name', 'cargo',
                      'motivo_rechazo'):
            self.assertIn(f'_escaparHtml(est.{campo}', self.js,
                          f'est.{campo} se pinta sin escapar')

    def test_el_campo_requerido_no_falla_en_silencio(self):
        # Un retorno mudo en un botón es indistinguible de "no pasó nada".
        self.assertIn("err.textContent = 'Indica la razón social", self.js)
        self.assertIn("err.textContent = 'Indica tu cargo", self.js)


class TestFormularioCampanas(Base):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.html, cls.js = _js('marketer_portal.html')

    def test_pide_identificacion_tributaria_web_y_cargo(self):
        for campo in ('id="reg-tax-id"', 'id="reg-web"', 'id="reg-cargo"'):
            self.assertIn(campo, self.html)

    def test_el_registro_envia_esos_datos(self):
        for clave in ('company_rut: taxId', 'company_web: web', 'cargo: cargo'):
            self.assertIn(clave, self.js)

    def test_el_registro_ofrece_la_via_del_supervisor(self):
        self.assertIn('id="reg-tiene-supervisor"', self.html)
        self.assertIn('id="reg-sup-email"', self.html)
        self.assertIn('is_supervisor: !tieneSup', self.js)
        self.assertIn('supervisor_email: tieneSup', self.js)

    def test_el_formulario_pide_el_documento_y_lo_sube(self):
        self.assertIn('id="reg-doc"', self.html)
        self.assertIn('/marketer/upload-cargo-doc', self.js,
                      'reutiliza el mecanismo que ya existia')
        self.assertIn("faltantes.push('el documento que acredita tu representación')",
                      self.js, 'sin documento no se envia la solicitud')

    def test_el_boton_dice_ENVIAR_SOLICITUD(self):
        self.assertIn('>ENVIAR SOLICITUD<', self.html)
        self.assertNotIn('Create Account', self.html,
                         'registrarse es enviar una solicitud, no abrir una cuenta')

    def test_el_acuse_es_exactamente_el_texto_acordado(self):
        self.assertIn('SOLICITUD RECIBIDA.', self.js)
        self.assertIn('Su solicitud de acreditación empresarial ha sido recibida',
                      self.js)
        self.assertIn('Le notificaremos por correo electrónico cuando haya', self.js)
        self.assertIn('sido revisada y autorizada.', self.js)

    def test_el_panel_no_se_abre_sin_aprobacion(self):
        self.assertIn('if (!aprobado) { _pantallaSolicitudRecibida(); return; }',
                      self.js, 'la guarda final de showApp')
        self.assertIn("origen === 'cuenta-creada' && !aprobado", self.js)

    def test_el_aviso_dice_a_quien_se_pidio_la_autorizacion(self):
        self.assertIn('supervisorSolicitado', self.js)
        self.assertIn('_escaparHtml(supervisorSolicitado)', self.js)

    def test_sigue_consultando_el_estado_antes_de_abrir_el_panel(self):
        self.assertIn('/marketer/status', self.js)
        self.assertIn('_estadoAnunciante', self.js)

    def test_los_dos_portales_piden_la_misma_identidad(self):
        _, js_org = _js('preferendum_organizer.html')
        for texto in ('Identificación tributaria o registral',):
            self.assertIn(texto, self.html)
            self.assertIn(texto, open('preferendum_organizer.html',
                                      encoding='utf-8').read())


# ══════════════════════════════════════════════════════════════════
# G. LOS RECORRIDOS REALES DE REGISTRO, EN LOS DOS PORTALES
# ══════════════════════════════════════════════════════════════════

# RUT con dígito verificador válido: el que el formulario enviará de verdad.
RUT_A = '76.123.456-0'
RUT_B = '77.999.111-3'


class _Registro:
    """El alta por la ruta real, no por inserción directa en la base.

    Sin red: las verificaciones externas (SII, sitio web) se sustituyen por
    respuestas deterministas. Lo que se comprueba es la acreditación, no la
    disponibilidad del SII.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._web = main._verify_company_web
        cls._dom = main._verify_email_domain
        cls._get = main._requests.get
        main._verify_company_web = lambda *a, **k: {'valid': True}
        main._verify_email_domain = lambda *a, **k: {'valid': True}

        def _sin_red(*a, **k):
            raise RuntimeError('sin red en pruebas')
        main._requests.get = _sin_red

    @classmethod
    def tearDownClass(cls):
        main._verify_company_web = cls._web
        main._verify_email_domain = cls._dom
        main._requests.get = cls._get
        super().tearDownClass()

    def _alta(self, **extra):
        email = _uniq('rep') + '@empresa-ficticia.invalid'
        cuerpo = dict(self.CUERPO_BASE)
        cuerpo.update({'email': email, 'password': 'Clave-larga-1234',
                       'name': 'Representante Ficticio'})
        cuerpo.update(extra)
        r = self.client.post(self.RUTA_ALTA, json=cuerpo, headers=_ip())
        return r, email

    def _perfil_de(self, email):
        u = self.db.query(main.User).filter(
            main.func.lower(main.User.email) == email.lower()).first()
        self.db.expire_all()
        p = self.db.query(self.PERFIL).filter(
            self.PERFIL.user_id == u.id).first()
        return u, p

    def test_una_empresa_nace_pendiente_y_vinculada(self):
        r, email = self._alta(org_type='company', company_name='Delta SpA',
                              company_rut=RUT_A, country='CL',
                              cargo='Gerente', company_web='https://delta.cl')
        self.assertEqual(r.status_code, 200, r.text[:300])
        u, p = self._perfil_de(email)
        self.assertEqual(p.status, 'pending',
                         'el primer representante no se aprueba solo')
        self.assertFalse(p.is_supervisor,
                         'una organización no nace supervisora de sí misma')
        self.assertIsNotNone(p.company_id, 'con RUT válido queda vinculada')
        emp = self.db.query(main.Company).filter(
            main.Company.id == p.company_id).first()
        self.assertEqual(emp.tax_id_norm, main._norm_tax_id(RUT_A))
        self.assertEqual(emp.country, 'CL')
        self.assertTrue(emp.verified_tax_id)

    def test_dos_representantes_del_mismo_rut_comparten_empresa(self):
        _, e1 = self._alta(org_type='company', company_name='Épsilon SpA',
                           company_rut=RUT_B, country='CL', cargo='Gerente')
        _, e2 = self._alta(org_type='company', company_name='EPSILON S.P.A.',
                           company_rut=main._norm_tax_id(RUT_B), country='cl',
                           cargo='Subgerente')
        _, p1 = self._perfil_de(e1)
        _, p2 = self._perfil_de(e2)
        self.assertIsNotNone(p1.company_id)
        self.assertEqual(p1.company_id, p2.company_id,
                         'la identidad es el RUT, no cómo se escriba el nombre')
        self.assertEqual(p2.status, 'pending',
                         'el segundo tampoco se aprueba solo: lo autoriza un '
                         'supervisor acreditado de su misma empresa')

    def test_sin_identificacion_queda_pendiente_y_sin_vincular(self):
        r, email = self._alta(org_type='company', company_name='Sin RUT SpA',
                              company_rut='', country='CL', cargo='Gerente')
        self.assertEqual(r.status_code, 200, r.text[:300])
        _, p = self._perfil_de(email)
        self.assertEqual(p.status, 'pending')
        self.assertIsNone(p.company_id,
                          'sin identificación verificable no se inventa una '
                          'empresa: queda para revisión excepcional')

    def test_un_rut_invalido_no_se_marca_como_verificado(self):
        r, email = self._alta(org_type='company', company_name='Zeta SpA',
                              company_rut='76.123.456-9', country='CL',
                              cargo='Gerente')
        self.assertEqual(r.status_code, 200, r.text[:300])
        _, p = self._perfil_de(email)
        self.assertFalse(p.rut_verified)
        if p.company_id:
            emp = self.db.query(main.Company).filter(
                main.Company.id == p.company_id).first()
            self.assertFalse(emp.verified_tax_id,
                             'un dígito verificador que no cuadra no es una '
                             'identificación verificada')

    def test_una_empresa_pendiente_no_puede_operar(self):
        r, email = self._alta(org_type='company', company_name='Eta SpA',
                              company_rut=RUT_A, country='CL', cargo='Gerente')
        u, p = self._perfil_de(email)
        self.assertEqual(p.status, 'pending')
        bloqueada = self.OPERACION(self, u, email)
        self.assertEqual(bloqueada.status_code, 403,
                         f'una cuenta pendiente no opera: {bloqueada.text[:200]}')

    def test_la_solicitud_al_supervisor_se_crea_de_verdad(self):
        jefe = _uniq('jefe') + '@empresa-ficticia.invalid'
        r, email = self._alta(org_type='company', company_name='Theta SpA',
                              company_rut=RUT_B, country='CL', cargo='Analista',
                              is_supervisor=False, supervisor_email=jefe,
                              supervisor_name='Jefa Ficticia')
        self.assertEqual(r.status_code, 200, r.text[:300])
        u, _ = self._perfil_de(email)
        req = self.db.query(self.SOLICITUD).filter(
            self.SOLICITUD.employee_user_id == u.id).first()
        self.assertIsNotNone(req, 'la vía del supervisor tiene que crear la '
                                  'solicitud que el portal ahora ofrece')
        self.assertTrue(main._same_email(req.supervisor_email, jefe))
        self.assertEqual(req.status, 'pending')


class TestRegistroOrganizador(_Registro, Base):
    PERFIL = main.OrganizerProfile
    SOLICITUD = main.AuthorizationRequest
    RUTA_ALTA = '/organizer/register'
    CUERPO_BASE = {'phone': '+56900000000'}

    @staticmethod
    def OPERACION(self, u, email):
        return self.client.post(
            '/organizer/consultations',
            json={'title': _uniq('C'), 'context': 'Ficticia',
                  'options': ['A', 'B'], 'closes_at': '2027-06-30T23:59:59',
                  'creator_type': 'company', 'scope': 'country',
                  'scope_country': 'CL'},
            headers=self.auth(u.id, 'organizer'))

    def test_un_ciudadano_conserva_su_procedimiento(self):
        r, email = self._alta(org_type='person')
        self.assertEqual(r.status_code, 200, r.text[:300])
        _, p = self._perfil_de(email)
        self.assertEqual(p.status, 'approved',
                         'un ciudadano a título personal no necesita que '
                         'nadie lo acredite: se representa a sí mismo')
        self.assertTrue(p.is_supervisor)
        self.assertIsNone(p.company_id, 'una persona no es una empresa')


class TestRegistroAnunciante(_Registro, Base):
    PERFIL = main.MarketerProfile
    SOLICITUD = main.MarketerAuthorizationRequest
    RUTA_ALTA = '/marketer/register'
    CUERPO_BASE = {'phone': '+56900000000',
                   'business_category': 'retail_comercio'}

    @staticmethod
    def OPERACION(self, u, email):
        return self.client.post(
            '/payments/demo-credits', json={'credits': 100},
            headers=self.auth(u.id, 'marketer'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
