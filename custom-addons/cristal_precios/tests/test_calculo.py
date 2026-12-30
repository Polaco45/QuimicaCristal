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

    def test_toda_suba_de_costo_se_aplica_sola(self):
        self.assertEqual(calculo.decidir(12740, 17260), (calculo.ESTADO_BAJO, 17260))
        self.assertEqual(calculo.decidir(1030, 1750), (calculo.ESTADO_BAJO, 1750))

    def test_mas_del_doble_es_error_de_carga(self):
        self.assertEqual(calculo.decidir(1000, 2100), (calculo.ESTADO_ESPERA, 2100))

    def test_tramo_derivado_nunca_a_perdida(self):
        # Harpic: costo 3.991,74; tramo fijo a 3.750 y fórmula 6.460 − 10 %.
        piso = calculo.piso_lista_derivada(3991.74)
        self.assertEqual(piso, 6040)
        self.assertEqual(calculo.precio_tramo_derivado(3750, 5810, piso), 6040)
        self.assertEqual(calculo.precio_tramo_derivado(None, 5810, piso), 6040)
        self.assertIsNone(calculo.precio_tramo_derivado(None, 7000, piso))
        self.assertIsNone(calculo.precio_tramo_derivado(8000, 7000, piso))
        self.assertEqual(calculo.precio_tramo_derivado(6040, 7000, piso), 7000)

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

    def test_canasta(self):
        ventas = {1: 500, 2: 300, 3: 150, 4: 50, 5: 0}
        self.assertEqual(calculo.armar_canasta(ventas, 65), [1, 2])       # 80 % ya cubre
        self.assertEqual(calculo.armar_canasta(ventas, 85), [1, 2, 3])
        self.assertEqual(calculo.armar_canasta({}, 65), [])

    def test_canasta_sube_3_por_mes(self):
        # La lista no se movió: la canasta sube 3 %.
        self.assertEqual(calculo.precio_canasta_mes(9000, 10000, 10), (9270, 7.3))
        # La lista subió 1,5 % (10.150): se suma solo la diferencia hasta 3 %.
        precio, desc = calculo.precio_canasta_mes(9000, 10150, 10)
        self.assertEqual(precio, 9270)
        # El proveedor subió 5 %: se toma el aumento real completo y el descuento queda.
        self.assertEqual(calculo.precio_canasta_mes(9000, 10500, 10), (9450, 10.0))
        # Nunca pasa el precio de lista.
        self.assertEqual(calculo.precio_canasta_mes(9900, 10000, 1), (10000, 0.0))
        # Sin referencia (renglón nuevo): sigue a la lista con su descuento.
        self.assertEqual(calculo.precio_canasta_mes(0, 10000, 5), (9500, 5.0))

    def test_regla_300_mil(self):
        self.assertEqual(calculo.promedio_mensual(900000, 90), 300000)
        self.assertEqual(calculo.decidir_lista_empresa(350000, 300000, 30), 'esperar')
        self.assertEqual(calculo.decidir_lista_empresa(350000, 300000, 120), 'grande')
        self.assertEqual(calculo.decidir_lista_empresa(299999, 300000, 120), 'empresa')


if __name__ == '__main__':
    unittest.main()
