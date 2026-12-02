"""El canal de segundo factor del laboratorio NO puede existir en produccion.

Se anadio para poder recorrer la interfaz completa -administracion incluida-
en una copia aislada sin credenciales de correo. Un canal asi es util
exactamente en la medida en que sea IMPOSIBLE de encender fuera del
laboratorio, asi que eso es lo que vigilan estas pruebas: no que funcione,
sino que no pueda funcionar donde no debe.

Produccion corre PostgreSQL. El canal exige sqlite Y una variable propia, de
modo que ninguna variable suelta lo activa.
"""
import os
import tempfile
import unittest

import main


class _Entorno:
    """Sustituye variables de entorno y las restaura al salir."""

    def __init__(self, **valores):
        self.valores = valores
        self.previos = {}

    def __enter__(self):
        for k, v in self.valores.items():
            self.previos[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *_):
        for k, v in self.previos.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


POSTGRES = 'postgresql://usuario:clave@servidor:5432/preferendum'
SQLITE = 'sqlite:///./laboratorio.db'


class TestCanalDeLaboratorioApagadoEnProduccion(unittest.TestCase):

    def test_sin_variable_no_hay_canal(self):
        with _Entorno(PREFY_LAB_OTP_FILE=None, DATABASE_URL=SQLITE):
            self.assertEqual(main._laboratorio_otp_destino(), '')

    def test_con_postgres_no_hay_canal_aunque_la_variable_este_puesta(self):
        """El caso de produccion: la variable se filtra a Render y aun asi
        el canal sigue apagado, porque la base es PostgreSQL."""
        with tempfile.NamedTemporaryFile(suffix='.txt') as f:
            with _Entorno(PREFY_LAB_OTP_FILE=f.name, DATABASE_URL=POSTGRES):
                self.assertEqual(main._laboratorio_otp_destino(), '')
                self.assertFalse(
                    main._entregar_codigo_en_laboratorio('alguien@preferendum.com', '123456'))

    def test_con_postgres_no_escribe_absolutamente_nada(self):
        """No basta con devolver False: el archivo no debe tocarse."""
        with tempfile.TemporaryDirectory() as d:
            destino = os.path.join(d, 'codigos.txt')
            with _Entorno(PREFY_LAB_OTP_FILE=destino, DATABASE_URL=POSTGRES):
                main._entregar_codigo_en_laboratorio('alguien@preferendum.com', '123456')
            self.assertFalse(os.path.exists(destino),
                             'con PostgreSQL no debe crearse el archivo de codigos')

    def test_variantes_de_postgres_tambien_quedan_apagadas(self):
        with tempfile.TemporaryDirectory() as d:
            destino = os.path.join(d, 'codigos.txt')
            for url in ('postgres://a:b@c/d', 'POSTGRESQL://A:B@C/D',
                        'postgresql+psycopg2://a:b@c/d', 'mysql://a:b@c/d', ''):
                with self.subTest(url=url):
                    with _Entorno(PREFY_LAB_OTP_FILE=destino, DATABASE_URL=url):
                        self.assertEqual(main._laboratorio_otp_destino(), '')

    def test_con_sqlite_y_variable_el_canal_si_funciona(self):
        """La otra cara: en el laboratorio tiene que servir de verdad, o no
        habria forma de recorrer la interfaz."""
        with tempfile.TemporaryDirectory() as d:
            destino = os.path.join(d, 'codigos.txt')
            with _Entorno(PREFY_LAB_OTP_FILE=destino, DATABASE_URL=SQLITE):
                self.assertEqual(main._laboratorio_otp_destino(), destino)
                self.assertTrue(
                    main._entregar_codigo_en_laboratorio('prueba@example.invalid', '424242'))
            contenido = open(destino, encoding='utf-8').read()
            self.assertIn('424242', contenido)
            self.assertIn('prueba@example.invalid', contenido)

    def test_una_ruta_imposible_no_lanza_excepcion(self):
        """Si no puede escribir, se comporta como si el canal no existiera:
        nunca debe tumbar un inicio de sesion."""
        with _Entorno(PREFY_LAB_OTP_FILE='/directorio/que/no/existe/x.txt',
                      DATABASE_URL=SQLITE):
            self.assertFalse(
                main._entregar_codigo_en_laboratorio('prueba@example.invalid', '111111'))


class TestLaLlamadaViveDetrasDelEnvioReal(unittest.TestCase):
    """El canal de laboratorio solo puede usarse DESPUES de que el envio real
    haya fallado, nunca en su lugar. Se comprueba sobre el arbol sintactico
    del propio main.py, no por texto suelto."""

    def test_solo_se_invoca_cuando_el_envio_real_fallo(self):
        import ast
        with open('main.py', encoding='utf-8') as f:
            arbol = ast.parse(f.read())
        llamadas = []
        for nodo in ast.walk(arbol):
            if (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name)
                    and nodo.func.id == '_entregar_codigo_en_laboratorio'):
                llamadas.append(nodo)
        self.assertTrue(llamadas, 'no se encontro ninguna llamada al canal de laboratorio')

        # Cada llamada dentro de una ruta debe estar bajo un `if not <algo>_sent`.
        guardadas = 0
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, ast.If):
                continue
            prueba = nodo.test
            if not (isinstance(prueba, ast.UnaryOp) and isinstance(prueba.op, ast.Not)
                    and isinstance(prueba.operand, ast.Name)
                    and prueba.operand.id.endswith('_sent')):
                continue
            for hijo in ast.walk(nodo):
                if (isinstance(hijo, ast.Call) and isinstance(hijo.func, ast.Name)
                        and hijo.func.id == '_entregar_codigo_en_laboratorio'):
                    guardadas += 1
        self.assertEqual(guardadas, len(llamadas),
                         'toda llamada al canal de laboratorio debe estar bajo '
                         '"if not ..._sent": nunca sustituye al envio real')


class TestNoHayOtraPuertaDeEntrada(unittest.TestCase):
    """No basta con que la puerta este bien cerrada: hay que comprobar que no
    existe una segunda puerta. Todo esto se mide sobre el arbol sintactico de
    main.py, no por busqueda de texto."""

    @classmethod
    def setUpClass(cls):
        import ast
        with open('main.py', encoding='utf-8') as f:
            cls.fuente = f.read()
        cls.arbol = ast.parse(cls.fuente)

    def test_la_variable_solo_se_lee_en_un_sitio(self):
        """Si PREFY_LAB_OTP_FILE se leyera en otro punto, ese punto podria
        saltarse la comprobacion de sqlite.

        Se cuentan LECTURAS REALES sobre el arbol sintactico, no menciones de
        texto: el nombre aparece tambien en el comentario que explica el
        diseno, y contar eso daria un falso positivo.
        """
        import ast
        lecturas = []
        for nodo in ast.walk(self.arbol):
            if (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)
                    and nodo.func.attr == 'getenv' and nodo.args
                    and isinstance(nodo.args[0], ast.Constant)
                    and nodo.args[0].value == 'PREFY_LAB_OTP_FILE'):
                lecturas.append(nodo.lineno)
        self.assertEqual(
            len(lecturas), 1,
            f'la variable del canal de laboratorio debe leerse exactamente una vez, '
            f'dentro de _laboratorio_otp_destino, que es donde vive la guarda. '
            f'Lecturas encontradas en las lineas {lecturas}')

        # y esa unica lectura tiene que estar dentro de la funcion-guarda
        guarda = next(n for n in ast.walk(self.arbol)
                      if isinstance(n, ast.FunctionDef)
                      and n.name == '_laboratorio_otp_destino')
        self.assertTrue(
            guarda.lineno <= lecturas[0] <= (guarda.end_lineno or guarda.lineno),
            'la lectura de la variable ocurre fuera de _laboratorio_otp_destino')

    def test_solo_una_funcion_escribe_el_archivo(self):
        """El unico escritor posible es _entregar_codigo_en_laboratorio."""
        import ast
        escritores = []
        for nodo in ast.walk(self.arbol):
            if not isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for hijo in ast.walk(nodo):
                if (isinstance(hijo, ast.Call) and isinstance(hijo.func, ast.Name)
                        and hijo.func.id == 'open'
                        and len(hijo.args) > 1
                        and isinstance(hijo.args[1], ast.Constant)
                        and 'a' in str(hijo.args[1].value)):
                    escritores.append(nodo.name)
        self.assertEqual(
            [e for e in escritores if 'laboratorio' in e], ['_entregar_codigo_en_laboratorio'],
            f'escritores en modo anexar encontrados: {escritores}')

    def test_la_guarda_se_invoca_dentro_del_escritor(self):
        import ast
        destino = None
        for nodo in ast.walk(self.arbol):
            if (isinstance(nodo, ast.FunctionDef)
                    and nodo.name == '_entregar_codigo_en_laboratorio'):
                destino = nodo
        self.assertIsNotNone(destino, 'no existe _entregar_codigo_en_laboratorio')
        llamadas = [h.func.id for h in ast.walk(destino)
                    if isinstance(h, ast.Call) and isinstance(h.func, ast.Name)]
        self.assertIn(
            '_laboratorio_otp_destino', llamadas,
            'el escritor debe preguntar SIEMPRE a la guarda antes de escribir')

    def test_la_guarda_exige_las_dos_condiciones(self):
        """Ni la variable sola ni sqlite solo pueden abrir el canal."""
        import ast
        fn = None
        for nodo in ast.walk(self.arbol):
            if isinstance(nodo, ast.FunctionDef) and nodo.name == '_laboratorio_otp_destino':
                fn = nodo
        self.assertIsNotNone(fn)
        src = ast.get_source_segment(self.fuente, fn)
        self.assertIn('PREFY_LAB_OTP_FILE', src)
        self.assertIn('DATABASE_URL', src)
        self.assertIn('sqlite', src)
        # dos retornos tempranos: uno por condicion
        retornos_vacios = sum(
            1 for n in ast.walk(fn)
            if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant)
            and n.value.value == '')
        self.assertGreaterEqual(
            retornos_vacios, 2,
            'debe haber una salida por cada condicion incumplida')


if __name__ == '__main__':
    unittest.main()
