"""El desvio de codigos de 2FA vive FUERA del producto, y no puede apuntarse
a produccion.

Para recorrer la interfaz autenticada en una copia aislada hace falta pasar el
segundo factor, y un laboratorio no tiene -ni debe tener- credenciales de
correo. La primera version de esto fueron dos funciones dentro de main.py,
protegidas por dos condiciones. Funcionaba, pero significaba que codigo
pensado solo para pruebas viajaba en cada despliegue.

Ahora el desvio es una HERRAMIENTA, tools/laboratorio_otp.py, que se ejecuta
a mano para levantar el laboratorio. main.py no contiene ni una linea: si la
herramienta no se ejecuta, Preferendum se comporta exactamente igual que en
produccion. Estas pruebas vigilan las dos mitades de esa promesa.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERRAMIENTA = Path(__file__).with_name('tools') / 'laboratorio_otp.py'
MAIN = Path(__file__).with_name('main.py')


class TestElProductoNoLLevaNadaDeEsto(unittest.TestCase):
    """La mitad mas importante: main.py tiene que estar limpio."""

    @classmethod
    def setUpClass(cls):
        cls.fuente = MAIN.read_text(encoding='utf-8')

    def test_main_no_menciona_el_desvio_de_laboratorio(self):
        for rastro in ('PREFY_LAB_OTP_FILE', '_laboratorio_otp_destino',
                       '_entregar_codigo_en_laboratorio', 'laboratorio_otp'):
            with self.subTest(rastro=rastro):
                self.assertNotIn(
                    rastro, self.fuente,
                    f'main.py menciona "{rastro}": el desvio de codigos debe vivir '
                    'solo en la herramienta de pruebas, no en el producto')

    def test_main_no_importa_la_herramienta(self):
        import ast
        arbol = ast.parse(self.fuente)
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.ImportFrom) and 'laboratorio' in (nodo.module or ''):
                self.fail(f'main.py importa la herramienta de laboratorio en la linea {nodo.lineno}')
            if isinstance(nodo, ast.Import):
                for alias in nodo.names:
                    self.assertNotIn('laboratorio', alias.name,
                                     'main.py importa la herramienta de laboratorio')

    def test_el_envio_de_correo_no_tiene_ramas_de_respaldo_en_disco(self):
        """Ninguna funcion de main.py puede escribir codigos a un archivo."""
        import ast
        arbol = ast.parse(self.fuente)
        for nodo in ast.walk(arbol):
            if (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name)
                    and nodo.func.id == 'open' and len(nodo.args) > 1
                    and isinstance(nodo.args[1], ast.Constant)
                    and 'a' in str(nodo.args[1].value)):
                self.fail(
                    f'main.py abre un archivo en modo anexar en la linea {nodo.lineno}: '
                    'revisar que no sea un desvio de codigos')


class TestLaHerramientaSeNiegaAApuntarAProduccion(unittest.TestCase):
    """La otra mitad: la herramienta tiene sus propias salvaguardas."""

    def _ejecutar(self, entorno):
        env = dict(os.environ)
        for k in ('GMAIL_USER', 'GMAIL_APP_PASSWORD', 'RESEND_API_KEY',
                  'TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN'):
            env.pop(k, None)
        env.update(entorno)
        env['PYTHONPATH'] = str(Path(__file__).parent)
        return subprocess.run(
            [sys.executable, str(HERRAMIENTA), '--archivo', '/tmp/no_deberia_existir.txt'],
            capture_output=True, text=True, timeout=90, env=env,
            cwd=str(Path(__file__).parent))

    def test_la_herramienta_existe(self):
        self.assertTrue(HERRAMIENTA.is_file(), f'falta {HERRAMIENTA}')

    def test_con_postgres_se_niega_a_arrancar(self):
        """El caso que importa: nadie puede apuntarla a produccion."""
        r = self._ejecutar({'DATABASE_URL': 'postgresql://u:c@servidor:5432/preferendum'})
        self.assertEqual(r.returncode, 2, f'deberia abortar; salio {r.returncode}')
        self.assertIn('no es sqlite', r.stderr)

    def test_variantes_de_postgres_tambien_se_rechazan(self):
        for url in ('postgres://a:b@c/d', 'POSTGRESQL://A:B@C/D',
                    'postgresql+psycopg2://a:b@c/d', 'mysql://a:b@c/d'):
            with self.subTest(url=url):
                r = self._ejecutar({'DATABASE_URL': url})
                self.assertEqual(r.returncode, 2, f'{url} deberia abortar')

    def test_sin_database_url_tampoco_arranca(self):
        env = dict(os.environ)
        env.pop('DATABASE_URL', None)
        env['PYTHONPATH'] = str(Path(__file__).parent)
        r = subprocess.run(
            [sys.executable, str(HERRAMIENTA)], capture_output=True, text=True,
            timeout=90, env=env, cwd=str(Path(__file__).parent))
        self.assertEqual(r.returncode, 2)

    def test_con_credenciales_de_correo_se_niega(self):
        """Si hay un canal real disponible, interceptar codigos no tiene
        sentido y seria peligroso."""
        r = self._ejecutar({'DATABASE_URL': 'sqlite:///./x.db',
                            'RESEND_API_KEY': 'clave-de-mentira'})
        self.assertEqual(r.returncode, 2)
        self.assertIn('credenciales de envio', r.stderr)

    def test_con_postgres_no_crea_el_archivo(self):
        """No basta con abortar: no debe tocar el disco."""
        with tempfile.TemporaryDirectory() as d:
            destino = os.path.join(d, 'codigos.txt')
            env = dict(os.environ)
            env.update({'DATABASE_URL': 'postgresql://u:c@s:5432/p',
                        'PYTHONPATH': str(Path(__file__).parent)})
            subprocess.run([sys.executable, str(HERRAMIENTA), '--archivo', destino],
                           capture_output=True, text=True, timeout=90, env=env,
                           cwd=str(Path(__file__).parent))
            self.assertFalse(os.path.exists(destino))


class TestLaHerramientaHaceSuTrabajo(unittest.TestCase):
    """Y en el laboratorio, tiene que servir de verdad."""

    def test_el_desvio_escribe_el_codigo_cuando_no_hay_envio_real(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('_lab_otp', HERRAMIENTA)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)

        import main
        original = main.send_email_otp
        try:
            main.send_email_otp = lambda *a, **k: False   # el envio real falla
            with tempfile.TemporaryDirectory() as d:
                destino = os.path.join(d, 'codigos.txt')
                modulo.instalar_desvio(destino)
                self.assertTrue(main.send_email_otp('alguien@example.invalid', '424242'))
                contenido = open(destino, encoding='utf-8').read()
                self.assertIn('424242', contenido)
                self.assertIn('alguien@example.invalid', contenido)
        finally:
            main.send_email_otp = original

    def test_si_el_envio_real_funciona_no_se_escribe_nada(self):
        """El desvio es un ultimo recurso, nunca un sustituto."""
        import importlib.util
        spec = importlib.util.spec_from_file_location('_lab_otp2', HERRAMIENTA)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)

        import main
        original = main.send_email_otp
        try:
            main.send_email_otp = lambda *a, **k: True    # el envio real sale bien
            with tempfile.TemporaryDirectory() as d:
                destino = os.path.join(d, 'codigos.txt')
                modulo.instalar_desvio(destino)
                self.assertTrue(main.send_email_otp('alguien@example.invalid', '999999'))
                self.assertFalse(
                    os.path.exists(destino),
                    'con envio real correcto no debe escribirse ningun codigo en disco')
        finally:
            main.send_email_otp = original


if __name__ == '__main__':
    unittest.main()
