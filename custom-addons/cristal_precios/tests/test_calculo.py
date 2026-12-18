# -*- coding: utf-8 -*-
"""Pruebas de las cuentas (corren con python solo, sin Odoo):

    python custom-addons/cristal_precios/tests/test_calculo.py
"""
import importlib.util
import os
import unittest

_ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'services', 'calculo.py')
_spec = importlib.util.spec_from_file_location('calculo', _ruta)
calculo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(calculo)


class TestCalculo(unittest.TestCase):

    def test_piso_escobillon(self):
        # Escobillón andenero: 9.315,10 −19 % + 4 % de flete, margen 120 %.
        cr = 9315.1 * 0.81 * 1.04
        self.assertEqual(calculo.precio_piso(cr, 2.2), 17260)

    def test_sube_si_el_piso_es_mayor(self):
        self.assertEqual(calculo.decidir(2450, 2750), (calculo.ESTADO_BAJO, 2750))

    def test_no_baja_nunca(self):
        estado, nuevo = calculo.decidir(1620, 1020)
        self.assertEqual(estado, calculo.ESTADO_SOBRE)
        self.assertIsNone(nuevo)

    def test_en_margen(self):
        self.assertEqual(calculo.decidir(1030, 1020), (calculo.ESTADO_OK, None))

    def test_mas_de_25_espera(self):
        self.assertEqual(calculo.decidir(12740, 17260), (calculo.ESTADO_ESPERA, 17260))

    def test_sin_costo_a_revisar(self):
        self.assertEqual(calculo.decidir(1000, 0), (calculo.ESTADO_REVISAR, None))

    def test_sin_precio_toma_el_piso(self):
        self.assertEqual(calculo.decidir(0, 880), (calculo.ESTADO_BAJO, 880))

    def test_inflacion(self):
        self.assertEqual(calculo.precio_con_inflacion(1000, 2.5), 1030)   # 1.025 → 1.030
        self.assertEqual(calculo.precio_con_inflacion(1000, 2.5, piso=1100), 1100)
        self.assertEqual(calculo.precio_con_inflacion(1000, 0), 1000)

    def test_a_quien_le_toca_inflacion(self):
        self.assertTrue(calculo.corresponde_inflacion(False, False, False))
        self.assertFalse(calculo.corresponde_inflacion(True, False, False))
        self.assertFalse(calculo.corresponde_inflacion(False, True, False))
        self.assertFalse(calculo.corresponde_inflacion(False, False, True))

    def test_tramo(self):
        self.assertEqual(calculo.escalar_tramo(2200, 2450, 2750), 2470)

    def test_piso_derivadas(self):
        cr = 9315.1 * 0.81 * 1.04
        self.assertEqual(calculo.piso_lista_derivada(cr), 11870)
        self.assertEqual(calculo.precio_lista_derivada(17260, 10, 10), 15530)
        self.assertEqual(calculo.precio_lista_derivada(17260, 20, 1), 13808)

    def test_ipc(self):
        self.assertEqual(calculo.leer_ipc('2026-11:2,5'), ('2026-11', 2.5))
        self.assertIsNone(calculo.leer_ipc('2,5'))
        self.assertIsNone(calculo.leer_ipc('2026-11:80'))


if __name__ == '__main__':
    unittest.main()
