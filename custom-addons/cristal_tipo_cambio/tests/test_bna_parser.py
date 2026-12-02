# -*- coding: utf-8 -*-
"""
Tests del lector de la página del Banco Nación. No usan red ni base de datos.

Dentro de Odoo:  odoo-bin -d <db> -i cristal_tipo_cambio --test-tags /cristal_tipo_cambio
Con Python suelto (sin Odoo; hace falta lxml), desde la raíz del repo:
    python3 custom-addons/cristal_tipo_cambio/tests/test_bna_parser.py -v
"""
import os
import unittest
from datetime import date

try:  # dentro de Odoo
    from odoo.tests.common import BaseCase
    from ..models import bna_parser
except ImportError:  # Python suelto: se carga el archivo del lector por su ruta
    import importlib.util
    BaseCase = unittest.TestCase
    _ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         os.pardir, 'models', 'bna_parser.py')
    _spec = importlib.util.spec_from_file_location('bna_parser', _ruta)
    bna_parser = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(bna_parser)

EJEMPLO = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bna_personas_ejemplo.html')
HOY = date(2026, 12, 2)


def _ejemplo():
    with open(EJEMPLO, 'rb') as archivo:
        return archivo.read()


def _tabla(fecha, filas, encabezado=('Compra', 'Venta')):
    cuerpo = ''.join('<tr><td>%s</td>%s</tr>' % (f[0], ''.join('<td>%s</td>' % v for v in f[1:]))
                     for f in filas)
    return ('<table><thead><tr><th>%s</th>%s</tr></thead><tbody>%s</tbody></table>'
            % (fecha, ''.join('<th>%s</th>' % e for e in encabezado), cuerpo))


BILLETES = [('Dolar U.S.A', '1590,00', '1640,00'), ('Euro', '1725,00', '1835,00'),
            ('Real *', '27100,00', '30100,00')]
DIVISAS = [('Dolar U.S.A', '1608.0000', '1617.0000'), ('Libra Esterlina', '2091.8472', '2108.4063'),
           ('YENES *', '1000.1139', '1007.4799')]


class TestBnaParser(BaseCase):

    # ── La página de ejemplo ──
    def test_ejemplo_billete_venta(self):
        cot = bna_parser.parse_billete_venta(_ejemplo())
        self.assertEqual(cot['venta'], 1640.0)
        self.assertEqual(cot['compra'], 1590.0)
        self.assertEqual(cot['fecha'], date(2026, 12, 2))
        self.assertEqual(cot['hora'], '09:53')
        self.assertEqual(cot['identificada_por'], 'rotulo')

    def test_ejemplo_nunca_divisa(self):
        """El valor de la tabla de divisas (1617) no puede salir nunca."""
        cot = bna_parser.parse_billete_venta(_ejemplo())
        self.assertNotEqual(cot['venta'], 1617.0)

    def test_ejemplo_como_texto(self):
        cot = bna_parser.parse_billete_venta(_ejemplo().decode('utf-8').split('-->', 1)[1])
        self.assertEqual(cot['venta'], 1640.0)

    # ── Tolerancia a cambios menores ──
    def test_divisas_primero(self):
        """Si el banco invierte el orden de las pestañas, igual sale billetes."""
        pagina = ('<div id="divisas">%s</div><div id="billetes">%s</div>'
                  % (_tabla('1/12/2026', DIVISAS), _tabla('2/12/2026', BILLETES)))
        self.assertEqual(bna_parser.parse_billete_venta(pagina)['venta'], 1640.0)

    def test_columnas_invertidas(self):
        """Se busca la columna por su título, no por la posición."""
        filas = [(n, v, c) for n, c, v in BILLETES]
        pagina = '<div id="billetes">%s</div>' % _tabla('2/12/2026', filas, ('Venta', 'Compra'))
        cot = bna_parser.parse_billete_venta(pagina)
        self.assertEqual((cot['venta'], cot['compra']), (1640.0, 1590.0))

    def test_rotulo_en_la_clase(self):
        pagina = ('<section class="Cotizacion-Billetes">%s</section><section class="x">%s</section>'
                  % (_tabla('2/12/2026', BILLETES), _tabla('1/12/2026', DIVISAS)))
        cot = bna_parser.parse_billete_venta(pagina)
        self.assertEqual((cot['venta'], cot['identificada_por']), (1640.0, 'rotulo'))

    def test_sin_rotulos_se_reconoce_por_monedas(self):
        pagina = _tabla('2/12/2026', BILLETES) + _tabla('1/12/2026', DIVISAS)
        cot = bna_parser.parse_billete_venta(pagina)
        self.assertEqual((cot['venta'], cot['identificada_por']), (1640.0, 'monedas'))

    def test_miles_con_punto_y_nombre_distinto(self):
        filas = [('Dólar  U.S.A.', '$ 1.590,00', '$ 1.640,50')]
        pagina = '<div id="billetes">%s</div>' % _tabla('02/12/2026', filas, ('COMPRA', ' Venta '))
        cot = bna_parser.parse_billete_venta(pagina)
        self.assertEqual((cot['venta'], cot['fecha']), (1640.5, date(2026, 12, 2)))

    def test_latin1_y_declaracion_xml(self):
        pagina = ('<?xml version="1.0" encoding="iso-8859-1"?><html><body><div id="billetes">%s</div>'
                  '<p>Hora Actualización: 10.15</p></body></html>'
                  % _tabla('2/12/2026', [('Dólar U.S.A', '1590,00', '1640,00')]))
        cot = bna_parser.parse_billete_venta(pagina.encode('latin-1'))
        self.assertEqual((cot['venta'], cot['hora']), (1640.0, '10:15'))

    # ── Lo que NO se acepta ──
    def test_solo_divisas_es_error(self):
        pagina = '<div id="divisas">%s</div>' % _tabla('1/12/2026', DIVISAS)
        with self.assertRaises(bna_parser.BnaParseError):
            bna_parser.parse_billete_venta(pagina)

    def test_solo_divisas_sin_rotulo_es_error(self):
        with self.assertRaises(bna_parser.BnaParseError):
            bna_parser.parse_billete_venta(_tabla('1/12/2026', DIVISAS))

    def test_dos_tablas_dudosas_es_error(self):
        pagina = _tabla('2/12/2026', BILLETES) + _tabla('2/12/2026', BILLETES)
        with self.assertRaises(bna_parser.BnaParseError):
            bna_parser.parse_billete_venta(pagina)

    def test_sin_columna_venta_es_error(self):
        pagina = '<div id="billetes">%s</div>' % _tabla('2/12/2026', BILLETES, ('Compra', 'Otra'))
        with self.assertRaises(bna_parser.BnaParseError):
            bna_parser.parse_billete_venta(pagina)

    def test_sin_dolar_es_error(self):
        pagina = '<div id="billetes">%s</div>' % _tabla('2/12/2026', BILLETES[1:])
        with self.assertRaises(bna_parser.BnaParseError):
            bna_parser.parse_billete_venta(pagina)

    def test_celda_sin_numero_es_error(self):
        filas = [('Dolar U.S.A', '1590,00', 's/c')]
        with self.assertRaises(bna_parser.BnaParseError):
            bna_parser.parse_billete_venta('<div id="billetes">%s</div>' % _tabla('2/12/2026', filas))

    def test_pagina_vacia_o_rota_es_error(self):
        for contenido in (b'', '   ', '<html><body><p>Sitio en mantenimiento</p></body></html>'):
            with self.assertRaises(bna_parser.BnaParseError):
                bna_parser.parse_billete_venta(contenido)

    # ── Importes y fechas ──
    def test_importes(self):
        casos = {'1640,00': 1640.0, '1.640,00': 1640.0, '1617.0000': 1617.0, '1.640': 1640.0,
                 '$ 1.640,5': 1640.5, '1,640.25': 1640.25, '27100,00': 27100.0, '1640': 1640.0,
                 '1640.5': 1640.5, '': None, 's/c': None}
        for texto, esperado in casos.items():
            self.assertEqual(bna_parser.parse_amount(texto), esperado, texto)

    def test_fechas(self):
        self.assertEqual(bna_parser.parse_date('2/12/2026'), date(2026, 12, 2))
        self.assertEqual(bna_parser.parse_date('Fecha: 02-12-2026 '), date(2026, 12, 2))
        self.assertIsNone(bna_parser.parse_date('31/02/2026'))
        self.assertIsNone(bna_parser.parse_date('Compra'))

    # ── Controles antes de cargar ──
    def test_control_pasa(self):
        cot = bna_parser.parse_billete_venta(_ejemplo())
        self.assertEqual(bna_parser.revisar_cotizacion(cot, HOY, 1630.0, 10.0), '')
        self.assertEqual(bna_parser.revisar_cotizacion(cot, HOY, None, 10.0), '')

    def test_control_fecha_distinta(self):
        cot = bna_parser.parse_billete_venta(_ejemplo())
        motivo = bna_parser.revisar_cotizacion(cot, date(2026, 12, 3), 1630.0, 10.0)
        self.assertIn('02/12/2026', motivo)
        self.assertIn('03/12/2026', motivo)

    def test_control_sin_fecha(self):
        self.assertTrue(bna_parser.revisar_cotizacion({'venta': 1640.0, 'fecha': None}, HOY, 1630.0))

    def test_control_valor_no_positivo(self):
        for venta in (0, -5.0, None, float('nan')):
            self.assertTrue(bna_parser.revisar_cotizacion({'venta': venta, 'fecha': HOY}, HOY, 1630.0))

    def test_control_tope_de_variacion(self):
        cot = {'venta': 1640.0, 'fecha': HOY}
        self.assertTrue(bna_parser.revisar_cotizacion(cot, HOY, 1400.0, 10.0))   # +17 %
        self.assertTrue(bna_parser.revisar_cotizacion(cot, HOY, 1900.0, 10.0))   # −13,7 %
        self.assertEqual(bna_parser.revisar_cotizacion(cot, HOY, 1500.0, 10.0), '')  # +9,3 %
        self.assertEqual(bna_parser.revisar_cotizacion(cot, HOY, 1400.0, 20.0), '')


if __name__ == '__main__':
    unittest.main()
