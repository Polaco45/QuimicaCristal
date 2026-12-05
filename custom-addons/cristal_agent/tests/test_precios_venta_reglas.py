# -*- coding: utf-8 -*-
"""
Tests de las reglas de precio de venta en L.C 1 que usa el cierre de recepciones.

Con Python suelto, desde la raíz del repo:
    python3 custom-addons/cristal_agent/tests/test_precios_venta_reglas.py -v
"""
import os
import unittest

try:  # dentro de Odoo
    from odoo.tests.common import BaseCase, tagged
    from ..services import precios_venta_reglas as pv
except ImportError:
    import importlib.util
    BaseCase = unittest.TestCase

    def tagged(*_tags):
        return lambda cls: cls

    _ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                         'services', 'precios_venta_reglas.py')
    _spec = importlib.util.spec_from_file_location('precios_venta_reglas', _ruta)
    pv = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(pv)


@tagged('cierre_recepciones', 'post_install', '-at_install')
class TestPreciosVenta(BaseCase):

    def test_factor_categoria_mas_especifica(self):
        descuentos = {1: -80, 10: -140}
        self.assertAlmostEqual(pv.factor_categoria([1, 10, 11], descuentos), 2.4)
        self.assertAlmostEqual(pv.factor_categoria([1, 5], descuentos), 1.8)
        self.assertIsNone(pv.factor_categoria([2, 3], descuentos))

    def test_flete_para_costo(self):
        self.assertEqual(pv.pct_flete('sin_flete', False), 0.0)
        self.assertEqual(pv.pct_flete('retira', True), 0.0)
        self.assertEqual(pv.pct_flete('cuarto_de_milla', True), 2.5)
        self.assertEqual(pv.pct_flete('desconocido', False), 4.0)

    def test_costo_y_precio(self):
        cr = pv.costo_reposicion(1000, 4.0)
        self.assertAlmostEqual(cr, 1040)
        self.assertEqual(pv.precio_calculado(cr, 2.2), 2290)   # 2288 → 2290

    def test_costo_en_dolares(self):
        self.assertAlmostEqual(pv.costo_reposicion(1, 2.5, 1500), 1537.5)

    def test_decidir(self):
        self.assertEqual(pv.decidir(None, 1000)['accion'], pv.APLICAR)
        self.assertEqual(pv.decidir(1.0, 1000)['accion'], pv.APLICAR)
        self.assertEqual(pv.decidir(1000, 1003)['accion'], pv.IGUAL)
        self.assertEqual(pv.decidir(1000, 1100)['accion'], pv.APLICAR)
        self.assertEqual(pv.decidir(1000, 900)['accion'], pv.APLICAR)
        self.assertEqual(pv.decidir(1000, 1300)['accion'], pv.CONSULTAR)
        self.assertEqual(pv.decidir(1000, 1100, a_mano=True)['accion'], pv.A_MANO)

    def test_a_mano(self):
        self.assertFalse(pv.es_a_mano('2026-09-01 10:00:00', 100, None))
        self.assertTrue(pv.es_a_mano('2026-11-01 10:00:00', 100, None))
        self.assertFalse(pv.es_a_mano('2026-11-01 10:00:00', 100, 100.0))
        self.assertTrue(pv.es_a_mano('2026-11-01 10:00:00', 120, 100.0))

    def test_piso(self):
        self.assertEqual(pv.piso(1000), 1520)      # 1512,5 → 1520 (para arriba)

    def test_renglones_piso(self):
        # L.C 1 a 2000 y tramo de 10 a 1600; L.E 2 = -10 % a $10.
        salida = pv.renglones_piso([(0, 2000), (10, 1600)], 1000, 10, 10)
        self.assertEqual(salida, [(0, None), (10, 1520.0)])   # 1440 < 1520

    def test_parsear_nota(self):
        self.assertEqual(pv.parsear_nota_aplicado(
            "[Agente precios] Aplicado 2026-11-16 (dólar)\n123:4500.0, 124:1200 x:9"),
            {123: 4500.0, 124: 1200.0})
        nota = ("[Agente precios] Aplicado 2026-11-27 (cierre de recepciones). Compra Makro "
                "FA-A 01947-00000205 (P00520, SM/IN/00489): 48230:7740 (Raid aerosol, CR "
                "$4.297,52 sin flete x 1,8; antes 7730). Sin cambio: 48151:7730 (Off 165). "
                "Tramo 3+ de Raid (50116:6950) no se tocó. Hora 20:15.")
        self.assertEqual(pv.parsear_nota_aplicado(nota),
                         {48230: 7740.0, 48151: 7730.0, 50116: 6950.0})


if __name__ == '__main__':
    unittest.main()
