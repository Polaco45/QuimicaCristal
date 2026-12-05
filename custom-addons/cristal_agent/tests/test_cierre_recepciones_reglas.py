# -*- coding: utf-8 -*-
"""
Tests de las reglas del «Cierre de recepciones» (decisión pura, sin red ni base).

Dentro de Odoo:  odoo-bin -d <db> -u cristal_agent --test-tags /cristal_agent:cierre_recepciones
Con Python suelto, desde la raíz del repo:
    python3 custom-addons/cristal_agent/tests/test_cierre_recepciones_reglas.py -v
"""
import os
import unittest
from datetime import date, datetime

try:  # dentro de Odoo
    from odoo.tests.common import BaseCase, tagged
    from ..services import cierre_recepciones_reglas as r
except ImportError:  # Python suelto
    import importlib.util
    BaseCase = unittest.TestCase

    def tagged(*_tags):
        return lambda cls: cls

    _ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                         'services', 'cierre_recepciones_reglas.py')
    _spec = importlib.util.spec_from_file_location('cierre_recepciones_reglas', _ruta)
    r = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(r)


@tagged('cierre_recepciones', 'post_install', '-at_install')
class TestPrecioProveedor(BaseCase):

    def test_sin_precio_se_crea(self):
        d = r.decidir_precio_proveedor(None, 1000)
        self.assertEqual(d['accion'], r.CREAR)

    def test_igual_por_redondeo(self):
        self.assertEqual(r.decidir_precio_proveedor(1000, 1004)['accion'], r.IGUAL)

    def test_suba_chica_se_actualiza_sin_informar(self):
        d = r.decidir_precio_proveedor(1000, 1080)
        self.assertEqual(d['accion'], r.ACTUALIZAR)
        self.assertFalse(d['informar'])
        self.assertAlmostEqual(d['variacion'], 8.0)

    def test_suba_de_mas_de_10_se_actualiza_e_informa(self):
        d = r.decidir_precio_proveedor(1000, 1200)
        self.assertEqual(d['accion'], r.ACTUALIZAR)
        self.assertTrue(d['informar'])

    def test_baja_tambien_se_actualiza(self):
        self.assertEqual(r.decidir_precio_proveedor(1000, 900)['accion'], r.ACTUALIZAR)

    def test_mas_de_25_se_consulta(self):
        self.assertEqual(r.decidir_precio_proveedor(1000, 1300)['accion'], r.CONSULTAR)
        self.assertEqual(r.decidir_precio_proveedor(1000, 700)['accion'], r.CONSULTAR)

    def test_con_lista_manda_la_lista(self):
        self.assertEqual(r.decidir_precio_proveedor(1000, 1009, con_lista=True)['accion'], r.IGUAL)
        d = r.decidir_precio_proveedor(1000, 1050, con_lista=True)
        self.assertEqual(d['accion'], r.CONSULTAR)
        self.assertIn('lista', d['motivo'])

    def test_otra_moneda_se_consulta(self):
        d = r.decidir_precio_proveedor(10, 15000, misma_moneda=False)
        self.assertEqual(d['accion'], r.CONSULTAR)

    def test_renglon_en_cero_se_consulta(self):
        self.assertEqual(r.decidir_precio_proveedor(1000, 0)['accion'], r.CONSULTAR)

    def test_ficha_en_cero_se_carga(self):
        self.assertEqual(r.decidir_precio_proveedor(0, 500)['accion'], r.ACTUALIZAR)

    def test_neto_con_descuento(self):
        self.assertAlmostEqual(r.neto(1000, 10), 900)


@tagged('cierre_recepciones', 'post_install', '-at_install')
class TestFlete(BaseCase):

    def test_la_ficha_manda(self):
        self.assertEqual(r.tipo_flete(r.CUARTO_DE_MILLA, 'Río Cuarto', 'Córdoba'),
                         r.CUARTO_DE_MILLA)
        self.assertEqual(r.tipo_flete(r.RETIRA), r.SIN_FLETE)

    def test_rio_cuarto_sin_flete(self):
        self.assertEqual(r.tipo_flete(False, 'Rio Cuarto', 'Córdoba (AR)'), r.SIN_FLETE)

    def test_rio_cuarto_de_otra_provincia_no_se_sabe(self):
        # Antecedente Argen Pel: ciudad «Rio Cuarto» con provincia CABA.
        self.assertEqual(r.tipo_flete(False, 'Rio Cuarto', 'Ciudad Autónoma de Buenos Aires'),
                         r.DESCONOCIDO)

    def test_proveedor_de_la_lista_sin_flete(self):
        self.assertEqual(r.tipo_flete(False, 'Córdoba', 'Córdoba', proveedor_sin_flete=True),
                         r.SIN_FLETE)

    def test_sin_dato_no_se_sabe(self):
        self.assertEqual(r.tipo_flete(False, 'Córdoba', 'Córdoba'), r.DESCONOCIDO)

    def test_materia_prima(self):
        self.assertTrue(r.es_materia_prima([1, 48], 1))
        self.assertTrue(r.es_materia_prima([5], 6893))
        self.assertFalse(r.es_materia_prima([5], 10))

    def test_importes_de_fletes_ya_cargados(self):
        # FACT1/2026/11/0020 y 0019 (cargadas a mano en noviembre).
        self.assertEqual(r.calcular_flete([(142006.50, True)])['importe'], 3550)
        self.assertEqual(r.calcular_flete([(896713.75, True)])['importe'], 22418)

    def test_mercaderia_4(self):
        f = r.calcular_flete([(100000, False)])
        self.assertEqual(f['importe'], 4000)
        self.assertEqual(f['porcentaje'], '4 %')

    def test_mezcla(self):
        f = r.calcular_flete([(100000, False), (100000, True)])
        self.assertEqual(f['importe'], 6500)
        self.assertEqual(f['porcentaje'], '4 % y 2,5 %')
        self.assertEqual(f['neto'], 200000)

    def test_nombre_igual_a_los_cargados(self):
        self.assertEqual(
            r.nombre_flete('Pire Esencias', 'FA-A 00006-00007414', 142006.5, '2,5 %',
                           'SM/IN/00447'),
            'Flete Pire Esencias FA-A 00006-00007414 · neto $142.006,50 · 2,5 % · SM/IN/00447')
        self.assertEqual(r.referencia_flete('SM/IN/00447'), 'Flete SM/IN/00447')

    def test_reparto_entre_recepciones(self):
        reparto = r.repartir_neto(1000, 10, {'IN/1': 6, 'IN/2': 4})
        self.assertAlmostEqual(reparto['IN/1'], 600)
        self.assertAlmostEqual(reparto['IN/2'], 400)

    def test_reparto_no_pasa_lo_facturado(self):
        reparto = r.repartir_neto(1000, 10, {'IN/1': 8, 'IN/2': 8})
        self.assertAlmostEqual(sum(reparto.values()), 1000)

    def test_reparto_sin_recepcion(self):
        self.assertEqual(r.repartir_neto(1000, 10, {}), {})


@tagged('cierre_recepciones', 'post_install', '-at_install')
class TestSinFactura(BaseCase):

    def test_a_los_3_dias(self):
        hoy = date(2026, 12, 7)
        recepciones = [
            {'nombre': 'IN/1', 'fecha': date(2026, 12, 4), 'facturada': False},
            {'nombre': 'IN/2', 'fecha': date(2026, 12, 5), 'facturada': False},
            {'nombre': 'IN/3', 'fecha': datetime(2026, 12, 1, 15, 0), 'facturada': False},
            {'nombre': 'IN/4', 'fecha': date(2026, 12, 1), 'facturada': True},
        ]
        salida = r.recepciones_sin_factura(recepciones, hoy)
        self.assertEqual([x['nombre'] for x in salida], ['IN/3', 'IN/1'])
        self.assertEqual(salida[0]['dias'], 6)


@tagged('cierre_recepciones', 'post_install', '-at_install')
class TestTextos(BaseCase):

    def test_pesos(self):
        self.assertEqual(r.pesos(142006.5), '142.006,50')
        self.assertEqual(r.pesos(0), '0,00')
        self.assertEqual(r.pesos(-1234), '-1.234,00')

    def test_pct(self):
        self.assertEqual(r.pct_texto(2.5, signo=False), '2,5 %')
        self.assertEqual(r.pct_texto(4.0, signo=False), '4 %')
        self.assertEqual(r.pct_texto(-12.345), '-12,3 %')


if __name__ == '__main__':
    unittest.main()
