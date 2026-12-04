# -*- coding: utf-8 -*-
"""
Tests del lector de facturas de proveedor (la parte pura, sin red ni base de datos).

Dentro de Odoo:  odoo-bin -d <db> -u cristal_agent --test-tags /cristal_agent
Con Python suelto, desde la raíz del repo:
    python3 custom-addons/cristal_agent/tests/test_vendor_bill_reader.py -v
"""
import os
import unittest

try:  # dentro de Odoo
    from odoo.tests.common import BaseCase
    from ..services import vendor_bill_reader as lector
except ImportError:  # Python suelto: se carga el archivo por su ruta
    import importlib.util
    BaseCase = unittest.TestCase
    _ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         os.pardir, 'services', 'vendor_bill_reader.py')
    _spec = importlib.util.spec_from_file_location('vendor_bill_reader', _ruta)
    lector = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(lector)

# Cañuelas Gas FA-A 00637-00076961 del 30/11/2026: garrafa con percepción de IVA 1,75 %.
RESPUESTA_GAS = '''Acá está:
```json
{"es_comprobante": true, "legible": true, "tipo": "factura", "letra": "A",
 "punto_venta": "637", "numero": "76961", "fecha": "2026-11-30", "vencimiento": null,
 "emisor_cuit": "30-50795084-8", "emisor_nombre": "CAÑUELAS GAS S.A.",
 "receptor_cuit": "30718551273", "receptor_nombre": "CRILIM S.A.S.", "moneda": "ARS",
 "neto_gravado": 21097.56, "no_gravado": 0, "exento": 0, "iva": 4430.49,
 "percepciones": [{"nombre": "Percepción IVA", "importe": 369.21}, {"nombre": "IIBB", "importe": 0}],
 "otros_impuestos": 0, "total": 25897.26, "orden_compra": null,
 "renglones": [{"codigo": "G10", "descripcion": "Garrafa 10 kg {butano}", "cantidad": 1,
                "precio_unitario": 21097.56, "subtotal": 21097.56}],
 "dudas": ""}
```'''


class TestLectorFacturas(BaseCase):

    def test_numeros(self):
        self.assertEqual(lector.a_numero(1234.5), 1234.5)
        self.assertEqual(lector.a_numero('1.234,56'), 1234.56)
        self.assertEqual(lector.a_numero('$ 1,234.56'), 1234.56)
        self.assertEqual(lector.a_numero('25903,85'), 25903.85)
        self.assertEqual(lector.a_numero('1.421.990'), 1421990.0)
        self.assertEqual(lector.a_numero('12.5'), 12.5)
        self.assertEqual(lector.a_numero(None), 0.0)
        self.assertEqual(lector.a_numero('sin dato'), 0.0)
        self.assertEqual(lector.a_numero(True), 0.0)

    def test_json_envuelto(self):
        dato = lector.extraer_json(RESPUESTA_GAS)
        self.assertEqual(dato['numero'], '76961')
        self.assertEqual(dato['renglones'][0]['descripcion'], 'Garrafa 10 kg {butano}')
        self.assertIsNone(lector.extraer_json('no hay nada'))
        self.assertIsNone(lector.extraer_json('{"roto": '))
        self.assertIsNone(lector.extraer_json(''))

    def test_normalizar(self):
        d = lector.normalizar(lector.extraer_json(RESPUESTA_GAS))
        self.assertEqual(d['emisor_cuit'], '30507950848')
        self.assertEqual(d['numero_documento'], '00637-00076961')
        self.assertEqual(d['fecha'], '2026-11-30')
        self.assertEqual(d['vencimiento'], '')
        self.assertEqual(d['neto'], 21097.56)
        self.assertEqual(len(d['percepciones']), 1)       # la de importe 0 no cuenta
        self.assertEqual(d['percepciones_total'], 369.21)
        self.assertEqual(len(d['renglones']), 1)
        self.assertTrue(d['es_comprobante'] and d['legible'])

    def test_normalizar_basura(self):
        d = lector.normalizar({'renglones': ['x', {'descripcion': 'vacío'}], 'fecha': '30/11/2026',
                               'total': '1.000,50', 'es_comprobante': False})
        self.assertEqual(d['renglones'], [])
        self.assertEqual(d['fecha'], '')
        self.assertEqual(d['total'], 1000.5)
        self.assertFalse(d['es_comprobante'])
        self.assertEqual(lector.normalizar(None)['total'], 0.0)

    def test_tipo_y_numero(self):
        self.assertEqual(lector.codigo_tipo('factura', 'a'), '1')
        self.assertEqual(lector.codigo_tipo('Factura', 'C'), '11')
        self.assertEqual(lector.codigo_tipo('nota_credito', 'B'), '8')
        self.assertIsNone(lector.codigo_tipo('presupuesto', 'X'))
        self.assertIsNone(lector.codigo_tipo('factura', ''))
        self.assertEqual(lector.numero_documento('3', '18668'), '00003-00018668')
        self.assertEqual(lector.numero_documento('', '18668'), '')
        self.assertEqual(lector.cuit_con_guiones('30718551273'), '30-71855127-3')

    def test_precio_y_percepcion(self):
        # El subtotal dividido la cantidad manda: ya trae la bonificación.
        self.assertEqual(lector.precio_del_renglon(
            {'cantidad': 10, 'precio_unitario': 100.0, 'subtotal': 900.0}), 90.0)
        self.assertEqual(lector.precio_del_renglon(
            {'cantidad': 0, 'precio_unitario': 55.0, 'subtotal': 0}), 55.0)
        self.assertAlmostEqual(lector.tasa_percepcion(369.21, 21097.56), 1.75, places=2)
        self.assertEqual(lector.tasa_percepcion(10, 0), 0.0)
        self.assertTrue(lector.totales_coinciden(25897.26, 25897.90))
        self.assertFalse(lector.totales_coinciden(25897.26, 25903.85))

    def test_mapa_todo_o_nada(self):
        ok = {'mapa': [{'renglon': 0, 'po_line_id': 11}, {'renglon': 1, 'po_line_id': 12}]}
        self.assertEqual(lector.validar_mapa(ok, 2, [11, 12, 13]), {0: 11, 1: 12})
        # un renglón sin orden
        self.assertIsNone(lector.validar_mapa(
            {'mapa': [{'renglon': 0, 'po_line_id': 11}, {'renglon': 1, 'po_line_id': None}]}, 2, [11, 12]))
        # el mismo renglón de orden dos veces
        self.assertIsNone(lector.validar_mapa(
            {'mapa': [{'renglon': 0, 'po_line_id': 11}, {'renglon': 1, 'po_line_id': 11}]}, 2, [11, 12]))
        # un id que no estaba entre los candidatos
        self.assertIsNone(lector.validar_mapa({'mapa': [{'renglon': 0, 'po_line_id': 99}]}, 1, [11]))
        # falta un renglón
        self.assertIsNone(lector.validar_mapa({'mapa': [{'renglon': 0, 'po_line_id': 11}]}, 2, [11, 12]))
        # respuesta rota
        self.assertIsNone(lector.validar_mapa(None, 1, [11]))
        self.assertIsNone(lector.validar_mapa({'mapa': ['x']}, 1, [11]))
        self.assertIsNone(lector.validar_mapa({'mapa': []}, 0, [11]))


if __name__ == '__main__':
    unittest.main()
