# -*- coding: utf-8 -*-
"""Pruebas de las cuentas del recorrido. Corren sin Odoo:
    python3 custom-addons/cristal_reparto/tests/test_ruta.py
"""
import importlib.util
import os
import unittest

_spec = importlib.util.spec_from_file_location(
    'ruta', os.path.join(os.path.dirname(__file__), '..', 'models', 'ruta.py'))
ruta = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ruta)

PLANTA = (-33.1159, -64.3788)


def p(i, lat, lon, desde=None, hasta=None):
    return {'id': i, 'lat': lat, 'lon': lon, 'desde': desde, 'hasta': hasta}


class TestRuta(unittest.TestCase):

    def test_distancia(self):
        # 0,01 grados de latitud son 1,11 km
        self.assertAlmostEqual(ruta.distancia_km((0, 0), (0.01, 0)), 1.112, places=2)

    def test_vecino_mas_cercano(self):
        orden, km = ruta.ordenar_paradas(PLANTA, [
            p(1, -33.14, -64.38), p(2, -33.12, -64.38), p(3, -33.13, -64.38)])
        self.assertEqual(orden, [2, 3, 1])
        self.assertAlmostEqual(km, 5.4, places=0)  # ida y vuelta

    def test_mediodia_va_ultimo(self):
        orden, _ = ruta.ordenar_paradas(PLANTA, [
            p(1, -33.117, -64.38, desde=12.0, hasta=13.0), p(2, -33.14, -64.38), p(3, -33.13, -64.38)])
        self.assertEqual(orden, [3, 2, 1])

    def test_hasta_va_primero(self):
        orden, _ = ruta.ordenar_paradas(PLANTA, [
            p(1, -33.12, -64.38), p(2, -33.15, -64.38, hasta=9.0)])
        self.assertEqual(orden, [2, 1])

    def test_sin_ubicar_no_rompe(self):
        orden, km = ruta.ordenar_paradas(PLANTA, [p(1, 0, 0), p(2, -33.12, -64.38)])
        self.assertEqual(orden, [2, 1])
        self.assertGreater(km, 0)

    def test_vacio(self):
        self.assertEqual(ruta.ordenar_paradas(PLANTA, []), ([], 0.0))

    def test_km_descarta_ruido(self):
        pts = [(-33.1, -64.3), (-33.10001, -64.3), (-33.11, -64.3)]
        self.assertAlmostEqual(ruta.km_del_recorrido(pts), 1.1, places=1)

    def test_desvio(self):
        r = [(-33.10, -64.38), (-33.14, -64.38)]
        self.assertLess(ruta.distancia_a_ruta_km((-33.12, -64.3801), r), 0.05)
        self.assertAlmostEqual(ruta.distancia_a_ruta_km((-33.12, -64.36), r), 1.86, places=1)

    def test_paradas_detectadas(self):
        base = (-33.12, -64.38)
        pts = [(0, -33.10, -64.38), (60, -33.11, -64.38)]
        pts += [(120 + 60 * i, base[0], base[1] + 0.00001 * i) for i in range(13)]  # 12 min quieto
        pts += [(1000, -33.14, -64.38)]
        det = ruta.paradas_detectadas(pts)
        self.assertEqual(len(det), 1)
        self.assertEqual(det[0][0], 120)
        self.assertEqual(ruta.paradas_detectadas(pts[:6]), [])

    def test_horario(self):
        self.assertTrue(ruta.en_horario(0, 9.5))
        self.assertFalse(ruta.en_horario(0, 14))
        self.assertTrue(ruta.en_horario(3, 14, camion=True))
        self.assertFalse(ruta.en_horario(3, 14))
        self.assertTrue(ruta.en_horario(5, 10))
        self.assertFalse(ruta.en_horario(5, 18))
        self.assertFalse(ruta.en_horario(6, 10))

    def test_horario_habitual(self):
        self.assertEqual(ruta.horario_habitual([9, 10, 11.5]), ('manana', 3))
        self.assertEqual(ruta.horario_habitual([18, 19, 9]), ('tarde', 3))
        self.assertEqual(ruta.horario_habitual([9, 18]), ('consultar', 2))
        self.assertEqual(ruta.horario_habitual([15, 22]), ('consultar', 2))
        self.assertEqual(ruta.horario_habitual([10]), ('manana', 1))


if __name__ == '__main__':
    unittest.main()
