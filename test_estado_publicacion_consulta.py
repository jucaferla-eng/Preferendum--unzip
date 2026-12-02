"""Lo que informa la API sobre una consulta tiene que coincidir con lo que
guarda la base de datos.

Defecto medido en la auditoria del 2 de diciembre de 2026: al crear una
consulta que la moderacion dejaba en BORRADOR, la respuesta devolvia
`status: "live"` mientras la fila guardaba `draft`. El control de publicacion
si funcionaba -la consulta no se publicaba-, pero la respuesta mentia.

Causa: dos conceptos distintos llamados "status". La columna `debates.status`
es la PUBLICACION (draft/live) y get_debate_status() calculaba el CICLO DE
VIDA solo a partir de las fechas, sin mirar la publicacion.
"""
from datetime import datetime, timedelta
import unittest

import main


class _Consulta:
    """Lo minimo que mira get_debate_status."""

    def __init__(self, status, closes_at=None, verify_opens_at=None, verify_closes_at=None):
        self.status = status
        self.closes_at = closes_at
        self.verify_opens_at = verify_opens_at
        self.verify_closes_at = verify_closes_at


class TestBorradorNuncaSeInformaComoViva(unittest.TestCase):

    def test_borrador_con_cierre_futuro_no_es_live(self):
        """El caso exacto que fallaba."""
        c = _Consulta('draft', closes_at=datetime.utcnow() + timedelta(days=90))
        self.assertEqual(main.get_debate_status(c), 'draft')

    def test_borrador_sin_fecha_de_cierre_tampoco_es_live(self):
        self.assertEqual(main.get_debate_status(_Consulta('draft')), 'draft')

    def test_borrador_ya_vencido_sigue_siendo_borrador(self):
        c = _Consulta('draft', closes_at=datetime.utcnow() - timedelta(days=5))
        self.assertEqual(main.get_debate_status(c), 'draft')

    def test_mayusculas_y_espacios_no_burlan_la_comprobacion(self):
        for valor in ('DRAFT', ' draft ', 'Draft'):
            with self.subTest(valor=valor):
                c = _Consulta(valor, closes_at=datetime.utcnow() + timedelta(days=10))
                self.assertEqual(main.get_debate_status(c), 'draft')


class TestElCicloDeVidaSigueIntacto(unittest.TestCase):
    """La correccion no debe alterar el comportamiento de lo YA PUBLICADO."""

    def test_publicada_y_abierta_es_live(self):
        c = _Consulta('live', closes_at=datetime.utcnow() + timedelta(days=30))
        self.assertEqual(main.get_debate_status(c), 'live')

    def test_publicada_sin_fecha_de_cierre_es_live(self):
        self.assertEqual(main.get_debate_status(_Consulta('live')), 'live')

    def test_publicada_y_recien_cerrada_es_closed(self):
        ahora = datetime.utcnow()
        c = _Consulta('live', closes_at=ahora - timedelta(hours=2),
                      verify_opens_at=ahora + timedelta(hours=22))
        self.assertEqual(main.get_debate_status(c), 'closed')

    def test_publicada_en_ventana_de_verificacion(self):
        ahora = datetime.utcnow()
        c = _Consulta('live', closes_at=ahora - timedelta(days=2),
                      verify_opens_at=ahora - timedelta(days=1),
                      verify_closes_at=ahora + timedelta(days=5))
        self.assertEqual(main.get_debate_status(c), 'verifying')

    def test_publicada_con_verificacion_terminada(self):
        ahora = datetime.utcnow()
        c = _Consulta('live', closes_at=ahora - timedelta(days=20),
                      verify_opens_at=ahora - timedelta(days=19),
                      verify_closes_at=ahora - timedelta(days=10))
        self.assertEqual(main.get_debate_status(c), 'verified')

    def test_un_estado_desconocido_no_se_trata_como_borrador(self):
        """Solo 'draft' frena el calculo; cualquier otro valor sigue el ciclo
        de vida de siempre, para no cambiar el comportamiento historico."""
        c = _Consulta('publicada', closes_at=datetime.utcnow() + timedelta(days=3))
        self.assertEqual(main.get_debate_status(c), 'live')

    def test_sin_atributo_status_no_revienta(self):
        class Vieja:
            closes_at = None
        self.assertEqual(main.get_debate_status(Vieja()), 'live')


if __name__ == '__main__':
    unittest.main()
