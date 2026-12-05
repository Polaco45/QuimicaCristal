# -*- coding: utf-8 -*-
"""
Tests de «vender con stock» (services/fabricacion_stock.py): la decisión pura, sin base.

Dentro de Odoo:  odoo-bin -d <db> -u cristal_agent --test-tags /cristal_agent:fabricacion_stock
Con Python suelto, desde la raíz del repo:
    python3 custom-addons/cristal_agent/tests/test_fabricacion_stock.py -v
"""
import os
import unittest
from datetime import date

try:  # dentro de Odoo
    from odoo.tests.common import BaseCase, tagged
    from ..services import fabricacion_stock as fab
except ImportError:  # Python suelto
    import importlib.util
    BaseCase = unittest.TestCase

    def tagged(*_tags):
        return lambda cls: cls

    ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                        'services', 'fabricacion_stock.py')
    spec = importlib.util.spec_from_file_location('fabricacion_stock', ruta)
    fab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fab)


@tagged('post_install', '-at_install', 'fabricacion_stock')
class TestEvaluar(BaseCase):

    def test_alcanza_el_stock(self):
        self.assertEqual(fab.evaluar(10, 6, [])['estado'], 'stock')

    def test_justo(self):
        self.assertEqual(fab.evaluar(6, 6, [])['estado'], 'stock')

    def test_lo_cubre_una_orden(self):
        r = fab.evaluar(2, 6, [(date(2026, 12, 9), 40, 'ENV/00200')])
        self.assertEqual((r['estado'], r['fecha'], r['orden']),
                         ('orden', date(2026, 12, 9), 'ENV/00200'))

    def test_toma_la_orden_que_completa(self):
        ordenes = [(date(2026, 12, 11), 30, 'B'), (date(2026, 12, 7), 3, 'A')]
        r = fab.evaluar(1, 10, ordenes)
        self.assertEqual((r['fecha'], r['orden']), (date(2026, 12, 11), 'B'))

    def test_stock_negativo_por_lo_vendido(self):
        # 5 en depósito, 8 vendidos sin entregar: neto -3; la orden de 10 no alcanza para 8.
        r = fab.evaluar(-3, 8, [(date(2026, 12, 9), 10, 'X')])
        self.assertEqual(r['estado'], 'sin_orden')
        self.assertAlmostEqual(r['falta'], 1.0)

    def test_sin_orden(self):
        self.assertEqual(fab.evaluar(0, 2, [])['estado'], 'sin_orden')


@tagged('post_install', '-at_install', 'fabricacion_stock')
class TestCalendario(BaseCase):

    def test_saltea_jueves_y_fin_de_semana(self):
        # Sábado 5/12: lunes 7, martes 8 es feriado, miércoles 9, (jueves no), viernes 11.
        self.assertEqual(fab.fecha_estimada(date(2026, 12, 5)), date(2026, 12, 11))

    def test_desde_un_lunes(self):
        # Lunes 14/12: martes 15, miércoles 16, viernes 18.
        self.assertEqual(fab.fecha_estimada(date(2026, 12, 14)), date(2026, 12, 18))

    def test_orden_atrasada_no_promete_antes_de_hoy(self):
        hoy = date(2026, 12, 5)
        self.assertEqual(fab.fecha_de_la_orden(date(2026, 12, 3), hoy), hoy)
        self.assertEqual(fab.fecha_de_la_orden(date(2026, 12, 9), hoy), date(2026, 12, 9))


if __name__ == '__main__':
    unittest.main()
