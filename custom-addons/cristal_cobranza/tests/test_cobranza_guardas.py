# -*- coding: utf-8 -*-
"""
Tests de las guardas de cobranza (la decisión pura, sin red ni base de datos).

Dentro de Odoo:  odoo-bin -d <db> -u cristal_cobranza --test-tags /cristal_cobranza
Con Python suelto, desde la raíz del repo:
    python3 custom-addons/cristal_cobranza/tests/test_cobranza_guardas.py -v
"""
import os
import unittest
from datetime import date

try:  # dentro de Odoo
    from odoo.tests.common import BaseCase
    from ..models import cobranza_guardas as g
except ImportError:  # Python suelto: se carga el archivo por su ruta
    import importlib.util
    BaseCase = unittest.TestCase
    _ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         os.pardir, 'models', 'cobranza_guardas.py')
    _spec = importlib.util.spec_from_file_location('cobranza_guardas', _ruta)
    g = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(g)

MIERCOLES = date(2026, 12, 2)
SABADO = date(2026, 12, 5)
DOMINGO = date(2026, 12, 6)
MARTES_FERIADO = date(2026, 12, 8)


def _codigo(resultado):
    return resultado[0] if resultado else None


class TestCobranzaGuardas(BaseCase):

    # ── El día ──
    def test_dia_habil(self):
        self.assertIsNone(g.motivo_dia(MIERCOLES))

    def test_fin_de_semana(self):
        self.assertEqual(_codigo(g.motivo_dia(SABADO)), g.FIN_DE_SEMANA)
        self.assertEqual(_codigo(g.motivo_dia(DOMINGO)), g.FIN_DE_SEMANA)
        self.assertIn('sábado', g.motivo_dia(SABADO)[1])
        self.assertIn('domingo', g.motivo_dia(DOMINGO)[1])

    def test_feriado(self):
        motivo = g.motivo_dia(MARTES_FERIADO, 'feriado (Inmaculada Concepción)')
        self.assertEqual(_codigo(motivo), g.FERIADO)
        self.assertIn('Inmaculada', motivo[1])

    def test_feriado_en_fin_de_semana_gana_el_fin_de_semana(self):
        self.assertEqual(_codigo(g.motivo_dia(SABADO, 'feriado (x)')), g.FIN_DE_SEMANA)

    # ── El cliente ──
    def test_cliente_normal_se_avisa(self):
        self.assertIsNone(g.motivo_cliente(total_vencido=80000.0, minimo=5000.0))

    def test_excluido(self):
        for tipo in g.TIPOS:
            self.assertEqual(_codigo(g.motivo_cliente(tipo=tipo, excluido=True,
                                                     total_vencido=80000.0)), g.EXCLUIDO)

    def test_provisorio_pendiente_frena_todos_los_avisos(self):
        for tipo in g.TIPOS:
            motivo = g.motivo_cliente(tipo=tipo, provisorios_pendientes=2,
                                      total_vencido=80000.0, minimo=5000.0)
            self.assertEqual(_codigo(motivo), g.PROVISORIO, tipo)
            self.assertIn('2 recibo', motivo[1])

    def test_excluido_va_antes_que_provisorio(self):
        self.assertEqual(_codigo(g.motivo_cliente(excluido=True, provisorios_pendientes=1)),
                         g.EXCLUIDO)

    # ── Mínimo ──
    def test_minimo_por_debajo_no_avisa(self):
        self.assertEqual(_codigo(g.motivo_cliente(total_vencido=4999.99, minimo=5000.0)),
                         g.MINIMO)

    def test_minimo_importe_exacto_se_avisa(self):
        """Igual que el motor: se frena solo lo estrictamente menor."""
        self.assertIsNone(g.motivo_cliente(total_vencido=5000.0, minimo=5000.0))

    def test_minimo_cero_gestiona_todo(self):
        self.assertIsNone(g.motivo_cliente(total_vencido=1.0, minimo=0.0))
        self.assertIsNone(g.motivo_cliente(total_vencido=1.0, minimo=None))

    def test_minimo_no_frena_avisos_informativos(self):
        """El resumen del día 1 es justamente para los saldos chicos."""
        for tipo in (g.VENCIMIENTO, g.RESUMEN):
            self.assertIsNone(g.motivo_cliente(tipo=tipo, total_vencido=1200.0, minimo=5000.0))

    # ── Contado sin decisión ──
    def test_contado_todo_retenido_no_avisa(self):
        motivo = g.motivo_cliente(total_vencido=30000.0, vencido_contado_retenido=30000.0,
                                  minimo=5000.0)
        self.assertEqual(_codigo(motivo), g.CONTADO)

    def test_contado_con_cobrar_ya_se_avisa(self):
        """Con «cobrar ya» la factura deja de estar retenida."""
        self.assertIsNone(g.motivo_cliente(total_vencido=30000.0, vencido_contado_retenido=0.0,
                                           minimo=5000.0))

    def test_contado_mas_cuenta_corriente_sobre_el_minimo_se_avisa(self):
        self.assertIsNone(g.motivo_cliente(total_vencido=50000.0,
                                           vencido_contado_retenido=30000.0, minimo=5000.0))

    def test_contado_mas_cuenta_corriente_bajo_el_minimo_no_avisa(self):
        motivo = g.motivo_cliente(total_vencido=33000.0, vencido_contado_retenido=30000.0,
                                  minimo=5000.0)
        self.assertEqual(_codigo(motivo), g.MINIMO)
        self.assertIn('contado', motivo[1])

    def test_contado_retenido_mayor_que_el_vencido(self):
        """Con pagos a cuenta el vencido neto puede ser menor que lo retenido."""
        motivo = g.motivo_cliente(total_vencido=10000.0, vencido_contado_retenido=30000.0)
        self.assertEqual(_codigo(motivo), g.CONTADO)

    def test_contado_no_frena_avisos_informativos(self):
        for tipo in (g.VENCIMIENTO, g.RESUMEN):
            self.assertIsNone(g.motivo_cliente(tipo=tipo, total_vencido=30000.0,
                                               vencido_contado_retenido=30000.0))

    def test_tipo_desconocido(self):
        with self.assertRaises(ValueError):
            g.motivo_cliente(tipo='otro')

    # ── Todo junto ──
    def test_el_dia_va_antes_que_el_cliente(self):
        motivo = g.motivo_no_avisar(SABADO, excluido=True, total_vencido=80000.0)
        self.assertEqual(_codigo(motivo), g.FIN_DE_SEMANA)

    def test_dia_habil_y_cliente_normal(self):
        self.assertIsNone(g.motivo_no_avisar(MIERCOLES, None, total_vencido=80000.0,
                                             minimo=5000.0))

    def test_dia_habil_y_provisorio(self):
        motivo = g.motivo_no_avisar(MIERCOLES, None, provisorios_pendientes=1,
                                    total_vencido=80000.0)
        self.assertEqual(_codigo(motivo), g.PROVISORIO)


if __name__ == '__main__':
    unittest.main()
