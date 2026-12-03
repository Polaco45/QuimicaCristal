# -*- coding: utf-8 -*-
"""
Tests de las reglas de «facturas de proveedor que llegan por mail» (la decisión pura,
sin red ni base de datos). Los comprobantes son inventados: ningún dato es real.

Dentro de Odoo:  odoo-bin -d <db> -u cristal_agent --test-tags /cristal_agent:facturas_mail
Con Python suelto, desde la raíz del repo:
    python3 custom-addons/cristal_agent/tests/test_facturas_mail_reglas.py -v
"""
import os
import unittest
from datetime import date

try:  # dentro de Odoo
    from odoo.tests.common import BaseCase, tagged
    from ..services import facturas_mail_reglas as r
    from ..services import facturas_mail_lector as lector
except ImportError:  # Python suelto: se cargan los archivos por su ruta
    import importlib.util
    BaseCase = unittest.TestCase

    def tagged(*_tags):
        return lambda cls: cls

    def _cargar(nombre):
        ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            os.pardir, 'services', nombre + '.py')
        spec = importlib.util.spec_from_file_location(nombre, ruta)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        return modulo

    r = _cargar('facturas_mail_reglas')
    lector = _cargar('facturas_mail_lector')

HOY = date(2026, 12, 3)
CUIT_PROVEEDOR = '30500001735'      # inventado, con dígito verificador válido


def _cruda(**cambios):
    """Factura A inventada: 2 renglones, IVA 21 %, sin percepciones. Total 121.000."""
    base = {
        'legible': True, 'es_comprobante_fiscal': True,
        'clase': 'factura', 'letra': 'A', 'codigo_afip': '01',
        'punto_venta': '3', 'numero': '22502', 'fecha': '2026-12-01',
        'emisor_cuit': '30-50000173-5', 'emisor_nombre': 'Proveedor Inventado S.A.',
        'receptor_cuit': '30-71855127-3', 'moneda': 'ARS',
        'cae': '86440135953001', 'cae_vencimiento': '2026-12-11',
        'renglones': [
            {'codigo': 'A-10', 'descripcion': 'Artículo uno', 'cantidad': 10,
             'precio_unitario': 6000, 'bonificacion': 0, 'subtotal': 60000, 'iva': 21},
            {'codigo': 'B-20', 'descripcion': 'Artículo dos', 'cantidad': 20,
             'precio_unitario': 2000, 'bonificacion': 0, 'subtotal': 40000, 'iva': 21},
        ],
        'neto_gravado': 100000, 'no_gravado': 0, 'exento': 0,
        'iva': [{'alicuota': 21, 'importe': 21000}],
        'percepciones': [], 'otros_tributos': 0, 'total': 121000,
    }
    base.update(cambios)
    return base


def _lectura(**cambios):
    return r.normalizar_lectura(_cruda(**cambios))


def _codigos(problemas):
    return [codigo for codigo, _texto in problemas]


def _orden():
    """Orden inventada que coincide con la factura de _cruda()."""
    return [
        {'id': 101, 'descripcion': '[X1] Artículo uno', 'codigo_proveedor': 'A-10',
         'codigo_interno': 'X1', 'pedido': 10, 'recibido': 10, 'facturado': 0,
         'precio_neto': 6000.0},
        {'id': 102, 'descripcion': '[X2] Artículo dos', 'codigo_proveedor': '',
         'codigo_interno': 'X2', 'pedido': 20, 'recibido': 0, 'facturado': 0,
         'precio_neto': 2000.0},
    ]


@tagged('post_install', '-at_install', 'facturas_mail')
class TestFacturasMailReglas(BaseCase):

    # ── Utilidades ──
    def test_cuit(self):
        self.assertTrue(r.cuit_valido(r.CUIT_CRILIM))
        self.assertTrue(r.cuit_valido(CUIT_PROVEEDOR))
        self.assertFalse(r.cuit_valido('30500001736'))
        self.assertFalse(r.cuit_valido('305000017'))
        self.assertEqual(r.cuit_con_guiones(CUIT_PROVEEDOR), '30-50000173-5')

    def test_numeros(self):
        self.assertEqual(r.a_numero(1234.5), 1234.5)
        self.assertEqual(r.a_numero('1.234,50'), 1234.5)
        self.assertEqual(r.a_numero('1,234.50'), 1234.5)
        self.assertEqual(r.a_numero('$ 1.234.567,89'), 1234567.89)
        self.assertEqual(r.a_numero('12.500'), 12500.0)
        self.assertEqual(r.a_numero('1234,5'), 1234.5)
        self.assertEqual(r.a_numero('21%'), 21.0)
        self.assertEqual(r.a_numero('-5,20'), -5.2)
        self.assertIsNone(r.a_numero(None))
        self.assertIsNone(r.a_numero('s/d'))
        self.assertIsNone(r.a_numero(True))

    def test_fechas(self):
        self.assertEqual(r.a_fecha('2026-12-01'), date(2026, 12, 1))
        self.assertEqual(r.a_fecha('01/12/2026'), date(2026, 12, 1))
        self.assertEqual(r.a_fecha('1-12-26'), date(2026, 12, 1))
        self.assertIsNone(r.a_fecha('31/02/2026'))
        self.assertIsNone(r.a_fecha(''))

    def test_numero_comprobante(self):
        self.assertEqual(r.numero_comprobante('3', '22502'), '00003-00022502')
        self.assertEqual(r.numero_comprobante('0003-00022502'), '00003-00022502')
        self.assertEqual(r.numero_comprobante('00637', '00076961'), '00637-00076961')
        self.assertIsNone(r.numero_comprobante('', '22502'))
        self.assertIsNone(r.numero_comprobante('3', '0'))
        self.assertIsNone(r.numero_comprobante('123456', '1'))

    def test_plata(self):
        self.assertEqual(r.plata(1234567.891), '$ 1.234.567,89')
        self.assertEqual(r.plata(0.5), '$ 0,50')
        self.assertEqual(r.plata(1500, 'USD'), 'USD 1.500,00')
        self.assertEqual(r.plata(None), 's/d')

    # ── Normalizar la lectura ──
    def test_normaliza(self):
        l = _lectura()
        self.assertEqual(l['clase'], 'factura')
        self.assertEqual(l['codigo_afip'], '1')
        self.assertEqual(l['numero'], '00003-00022502')
        self.assertEqual(l['fecha'], date(2026, 12, 1))
        self.assertEqual(l['emisor_cuit'], CUIT_PROVEEDOR)
        self.assertEqual(l['receptor_cuit'], r.CUIT_CRILIM)
        self.assertEqual(l['moneda'], 'ARS')
        self.assertEqual(len(l['renglones']), 2)
        self.assertEqual(l['renglones'][0]['iva'], 21.0)
        self.assertEqual(r.suma_renglones(l), 100000.0)
        self.assertEqual(r.neto_comprobante(l), 100000.0)

    def test_codigo_por_letra_y_clase(self):
        self.assertEqual(_lectura(codigo_afip=None, letra='B')['codigo_afip'], '6')
        self.assertEqual(_lectura(codigo_afip=None, letra='C')['codigo_afip'], '11')
        nc = _lectura(codigo_afip=None, clase='Nota de Crédito', letra='A')
        self.assertEqual((nc['clase'], nc['codigo_afip']), ('nota_credito', '3'))
        tique = _lectura(codigo_afip='081', letra='')
        self.assertEqual((tique['clase'], tique['letra']), ('factura', 'A'))

    def test_orden_de_compra_mencionada(self):
        self.assertEqual(_lectura(orden_compra='OC P00496')['orden_compra'], 'P00496')
        self.assertEqual(_lectura(orden_compra='p 514')['orden_compra'], 'P00514')
        self.assertEqual(_lectura(orden_compra='pedido 12')['orden_compra'], '')

    def test_lectura_vacia(self):
        l = r.normalizar_lectura({})
        self.assertFalse(l['legible'])
        self.assertEqual(_codigos(r.controlar_lectura(l, HOY)), [r.ILEGIBLE])
        self.assertTrue(r.bloquea_lectura(r.controlar_lectura(l, HOY)))

    # ── Controlar la lectura ──
    def test_factura_que_cierra(self):
        self.assertEqual(r.controlar_lectura(_lectura(), HOY), [])

    def test_no_es_factura(self):
        problemas = r.controlar_lectura(_lectura(es_comprobante_fiscal=False), HOY)
        self.assertEqual(_codigos(problemas), [r.NO_ES_FACTURA])
        self.assertTrue(r.bloquea_lectura(problemas))

    def test_cuit_mal_leido(self):
        self.assertIn(r.CUIT_INVALIDO,
                      _codigos(r.controlar_lectura(_lectura(emisor_cuit='30-50000173-6'), HOY)))
        self.assertIn(r.SIN_CUIT, _codigos(r.controlar_lectura(_lectura(emisor_cuit=None), HOY)))
        self.assertIn(r.EMISOR_ES_CRILIM,
                      _codigos(r.controlar_lectura(_lectura(emisor_cuit=r.CUIT_CRILIM), HOY)))

    def test_a_nombre_de_otro(self):
        problemas = r.controlar_lectura(_lectura(receptor_cuit='20-11111111-2'), HOY)
        self.assertIn(r.OTRO_RECEPTOR, _codigos(problemas))
        self.assertTrue(r.bloquea_lectura(problemas))

    def test_nota_de_credito_no_se_carga_sola(self):
        problemas = r.controlar_lectura(_lectura(clase='nota_credito', codigo_afip='03'), HOY)
        self.assertIn(r.NOTA_CREDITO, _codigos(problemas))
        self.assertTrue(r.bloquea_lectura(problemas))

    def test_fecha_rara_no_bloquea_pero_avisa(self):
        problemas = r.controlar_lectura(_lectura(fecha='2027-01-15'), HOY)
        self.assertEqual(_codigos(problemas), [r.FECHA_RARA])
        self.assertFalse(r.bloquea_lectura(problemas))

    def test_renglones_no_suman(self):
        l = _lectura(neto_gravado=95000, iva=[{'alicuota': 21, 'importe': 19950}], total=114950)
        self.assertEqual(_codigos(r.controlar_lectura(l, HOY)), [r.NO_SUMA_RENGLONES])

    def test_total_no_suma(self):
        l = _lectura(total=125000)
        self.assertEqual(_codigos(r.controlar_lectura(l, HOY)), [r.NO_SUMA_TOTAL])

    def test_total_con_percepciones(self):
        l = _lectura(percepciones=[{'tipo': 'Percepción IIBB', 'jurisdiccion': 'Córdoba',
                                    'alicuota': 2.5, 'importe': 2500}], total=123500)
        self.assertEqual(r.controlar_lectura(l, HOY), [])
        self.assertEqual(l['percepciones'][0]['tipo'], 'iibb')

    def test_factura_c_sin_iva(self):
        l = _lectura(letra='C', codigo_afip='11', neto_gravado=None, iva=[], total=100000,
                     renglones=[{'descripcion': 'Servicio', 'cantidad': 1,
                                 'precio_unitario': 100000, 'subtotal': 100000}])
        self.assertEqual(r.controlar_lectura(l, HOY), [])
        self.assertEqual(r.neto_comprobante(l), 100000)

    # ── Precio y descuento del renglón ──
    def test_precio_y_descuento(self):
        self.assertEqual(r.precio_y_descuento(
            {'cantidad': 10, 'precio_unitario': 100.0, 'bonificacion': 5.0, 'subtotal': 950.0}),
            (100.0, 5.0))
        # Lo impreso no cierra: manda el subtotal.
        self.assertEqual(r.precio_y_descuento(
            {'cantidad': 10, 'precio_unitario': 100.0, 'bonificacion': 0.0, 'subtotal': 900.0}),
            (90.0, 0.0))
        self.assertEqual(r.precio_y_descuento(
            {'cantidad': 4, 'precio_unitario': None, 'bonificacion': 0.0, 'subtotal': 1000.0}),
            (250.0, 0.0))

    # ── Percepciones ──
    def test_percepcion(self):
        p = {'tipo': 'iva', 'alicuota': None, 'base': None, 'importe': 3000.0}
        self.assertEqual(r.alicuota_percepcion(p, 100000.0), 3.0)
        self.assertTrue(r.percepcion_cierra(p, 3.0, 100000.0))
        self.assertFalse(r.percepcion_cierra(p, 2.5, 100000.0))
        self.assertFalse(r.percepcion_cierra(p, 3.0, 0))

    # ── Elegir la orden ──
    def test_elegir_orden(self):
        self.assertEqual(r.elegir_orden(100000, [])[0], None)
        una = [{'id': 1, 'nombre': 'P00001', 'neto_pendiente': 5.0}]
        self.assertEqual(r.elegir_orden(100000, una), (1, ''))
        dos = [{'id': 1, 'nombre': 'P00001', 'neto_pendiente': 80000.0},
               {'id': 2, 'nombre': 'P00002', 'neto_pendiente': 100000.4}]
        self.assertEqual(r.elegir_orden(100000, dos)[0], 2)
        elegido, motivo = r.elegir_orden(90000, dos)
        self.assertIsNone(elegido)
        self.assertIn('P00001', motivo)
        iguales = [dict(dos[1], id=3, nombre='P00003'), dos[1]]
        self.assertIsNone(r.elegir_orden(100000, iguales)[0])
        self.assertIsNone(r.elegir_orden(100000, dos, comparable=False)[0])

    # ── Vincular con la orden ──
    def test_cantidad_esperada(self):
        self.assertEqual(r.cantidad_esperada({'pedido': 100, 'recibido': 60, 'facturado': 0}), 60)
        self.assertEqual(r.cantidad_esperada({'pedido': 100, 'recibido': 0, 'facturado': 0}), 100)
        self.assertEqual(r.cantidad_esperada({'pedido': 100, 'recibido': 100, 'facturado': 40}), 60)

    def test_vincula_por_codigo_y_por_cantidad_y_precio(self):
        l = _lectura()
        vinculos = r.vincular_por_reglas(l['renglones'], _orden())
        self.assertEqual(vinculos, {0: 101, 1: 102})   # 0 por código, 1 por cantidad y precio

    def test_no_vincula_si_hay_dos_iguales(self):
        orden = _orden() + [dict(_orden()[1], id=103)]
        l = _lectura()
        self.assertEqual(r.vincular_por_reglas(l['renglones'], orden), {0: 101})

    def test_no_vincula_con_otro_precio(self):
        orden = _orden()
        orden[1]['precio_neto'] = 1800.0
        self.assertEqual(r.vincular_por_reglas(_lectura()['renglones'], orden), {0: 101})

    # ── Controlar contra la orden ──
    def test_cierra_contra_la_orden(self):
        l = _lectura()
        self.assertEqual(
            r.controlar_contra_orden(l['renglones'], {0: 101, 1: 102}, _orden()), [])

    def test_aumento_de_precio(self):
        orden = _orden()
        orden[1]['precio_neto'] = 1800.0
        difs = r.controlar_contra_orden(_lectura()['renglones'], {0: 101, 1: 102}, orden)
        self.assertEqual([d['codigo'] for d in difs], [r.PRECIO])
        self.assertTrue(difs[0]['bloquea'])
        self.assertIn('aumento de precio', difs[0]['texto'])
        self.assertIn('+11,1 %', difs[0]['texto'])
        self.assertAlmostEqual(difs[0]['importe'], 4000.0)

    def test_precio_dentro_de_la_tolerancia(self):
        orden = _orden()
        orden[1]['precio_neto'] = 2000.04       # centavos de redondeo: no es aumento
        self.assertEqual(
            r.controlar_contra_orden(_lectura()['renglones'], {0: 101, 1: 102}, orden), [])

    def test_cantidad_distinta(self):
        orden = _orden()
        orden[0]['recibido'] = 8                 # llegaron 8 y facturaron 10
        difs = r.controlar_contra_orden(_lectura()['renglones'], {0: 101, 1: 102}, orden)
        self.assertEqual([d['codigo'] for d in difs], [r.CANTIDAD])
        self.assertIn('facturado 10 y se esperaba 8', difs[0]['texto'])

    def test_renglon_que_no_esta_en_la_orden(self):
        difs = r.controlar_contra_orden(_lectura()['renglones'], {0: 101}, _orden())
        self.assertEqual([d['codigo'] for d in difs], [r.SIN_VINCULO, r.SIN_FACTURAR])
        self.assertTrue(difs[0]['bloquea'])
        self.assertFalse(difs[1]['bloquea'])     # lo que quedó sin facturar solo se informa

    def test_mismo_articulo_en_dos_renglones(self):
        cruda = _cruda()
        cruda['renglones'] = [
            dict(cruda['renglones'][0], cantidad=4, subtotal=24000),
            dict(cruda['renglones'][0], cantidad=6, subtotal=36000),
            cruda['renglones'][1]]
        l = r.normalizar_lectura(cruda)
        self.assertEqual(
            r.controlar_contra_orden(l['renglones'], {0: 101, 1: 101, 2: 102}, _orden()), [])

    def test_orden_en_otra_moneda_no_compara_precio(self):
        orden = _orden()
        orden[1]['precio_neto'] = 1.5            # la orden está en dólares
        difs = r.controlar_contra_orden(_lectura()['renglones'], {0: 101, 1: 102}, orden,
                                        comparar_precio=False)
        self.assertEqual([d['codigo'] for d in difs if d['codigo'] == r.PRECIO], [])

    # ── La decisión ──
    def _hechos(self, **cambios):
        hechos = {'problemas_lectura': [], 'proveedor': 'ok', 'camino': r.CAMINO_ORDEN,
                  'moneda_factura': 'ARS', 'moneda_orden': 'ARS', 'tipo_documento_ok': True,
                  'percepciones_sin_impuesto': [], 'diferencias_orden': [],
                  'total_odoo': 121000.0, 'total_comprobante': 121000.0}
        hechos.update(cambios)
        return hechos

    def test_confirma_solo_lo_que_cierra_entero(self):
        decision = r.decidir(self._hechos())
        self.assertTrue(decision['confirmar'])
        self.assertEqual(decision['motivos'], [])

    def test_centavos_de_diferencia_en_el_total(self):
        self.assertTrue(r.decidir(self._hechos(total_odoo=121000.04))['confirmar'])
        self.assertFalse(r.decidir(self._hechos(total_odoo=121001.5))['confirmar'])

    def test_no_confirma_proveedor_nuevo(self):
        decision = r.decidir(self._hechos(proveedor='nuevo', camino=None, total_odoo=None))
        self.assertFalse(decision['confirmar'])
        self.assertIn('proveedor nuevo', decision['motivos'][0])

    def test_no_confirma_con_diferencia_contra_la_orden(self):
        dif = {'codigo': r.PRECIO, 'texto': 'aumento de precio', 'importe': 10.0, 'bloquea': True}
        decision = r.decidir(self._hechos(diferencias_orden=[dif]))
        self.assertFalse(decision['confirmar'])
        self.assertEqual(decision['motivos'], ['aumento de precio'])

    def test_lo_que_solo_informa_no_frena(self):
        dif = {'codigo': r.SIN_FACTURAR, 'texto': 'queda sin facturar', 'importe': 0.0,
               'bloquea': False}
        self.assertTrue(r.decidir(self._hechos(diferencias_orden=[dif]))['confirmar'])

    def test_no_confirma_factura_sin_orden(self):
        decision = r.decidir(self._hechos(camino=r.CAMINO_MERCADERIA_SIN_ORDEN,
                                          motivo_orden='no tiene ninguna orden abierta',
                                          total_odoo=None))
        self.assertFalse(decision['confirmar'])
        self.assertIn('sin orden de compra', decision['motivos'][0])

    def test_servicio_nunca_lo_confirma_este_flujo(self):
        decision = r.decidir(self._hechos(camino=r.CAMINO_SERVICIO, variacion_servicio=4.0))
        self.assertFalse(decision['confirmar'])
        self.assertIn('regla de servicios', decision['motivos'][0])
        decision = r.decidir(self._hechos(camino=r.CAMINO_SERVICIO, variacion_servicio=45.0))
        self.assertFalse(decision['confirmar'])
        self.assertIn('más de 30 %', decision['motivos'][0])

    def test_no_confirma_sin_antecedente(self):
        decision = r.decidir(self._hechos(camino=r.CAMINO_SIN_ANTECEDENTE, total_odoo=None))
        self.assertFalse(decision['confirmar'])

    def test_no_confirma_con_percepcion_sin_impuesto(self):
        p = {'tipo': 'iibb', 'descripcion': 'Perc IIBB', 'importe': 1500.0}
        decision = r.decidir(self._hechos(percepciones_sin_impuesto=[p]))
        self.assertFalse(decision['confirmar'])
        self.assertIn('$ 1.500,00', decision['motivos'][0])

    def test_no_confirma_en_otra_moneda(self):
        self.assertFalse(r.decidir(self._hechos(moneda_factura='USD',
                                                moneda_orden='USD'))['confirmar'])
        decision = r.decidir(self._hechos(moneda_orden='USD'))
        self.assertFalse(decision['confirmar'])
        self.assertIn('no se puede comparar', decision['motivos'][0])

    def test_no_confirma_con_problema_de_lectura(self):
        decision = r.decidir(self._hechos(problemas_lectura=[(r.FECHA_RARA, 'fecha rara')]))
        self.assertFalse(decision['confirmar'])
        self.assertEqual(decision['motivos'], ['fecha rara'])

    def test_no_confirma_sin_tipo_de_comprobante_ni_duplicada(self):
        self.assertFalse(r.decidir(self._hechos(tipo_documento_ok=False))['confirmar'])
        self.assertFalse(r.decidir(self._hechos(duplicada='FA-A 1-1 (id 9)'))['confirmar'])

    def test_variacion(self):
        self.assertAlmostEqual(r.variacion_pct(130.0, 100.0), 30.0)
        self.assertIsNone(r.variacion_pct(130.0, 0))

    # ── La nota ──
    def test_nota_en_prueba_dice_que_se_confirmaria(self):
        lineas = r.texto_nota('prueba', {
            'estado': 'completada', 'lectura': _lectura(), 'proveedor_nombre': 'Proveedor',
            'orden_nombre': 'P00001', 'hecho': ['cabecera cargada'],
            'decision': {'confirmar': True, 'motivos': []}, 'confirmada': False})
        self.assertTrue(lineas[0].startswith(r.MARCA + ' PRUEBA ·'))
        self.assertIn('en modo activo se confirmaba sola', lineas[0])
        self.assertTrue(any('00003-00022502' in t and '$ 121.000,00' in t for t in lineas))

    def test_nota_para_sergio_lista_los_motivos(self):
        lineas = r.texto_nota('activo', {
            'estado': 'completada', 'lectura': _lectura(), 'con_renglones': True,
            'decision': {'confirmar': False, 'motivos': ['aumento de precio']},
            'confirmada': False})
        self.assertEqual(lineas[0], r.MARCA + ' completada · queda en borrador para Sergio')
        self.assertIn('- aumento de precio', lineas)

    def test_nota_titulos(self):
        base = {'lectura': _lectura(), 'decision': {'confirmar': False, 'motivos': ['x']}}
        self.assertIn('solo la cabecera', r.texto_nota('activo', dict(base, estado='completada'))[0])
        self.assertIn('servicio sin pedido', r.texto_nota('activo', dict(
            base, estado='completada', con_renglones=True, camino=r.CAMINO_SERVICIO))[0])
        self.assertIn('no se completó', r.texto_nota('activo', dict(base, estado='sin_tocar'))[0])
        self.assertIn('no se pudo completar', r.texto_nota('activo', dict(base, estado='error'))[0])
        # El nombre que ya termina en punto no queda con dos.
        lineas = r.texto_nota('activo', dict(base, estado='completada', proveedor_nombre='Uno S.A.'))
        self.assertIn('Proveedor en Odoo: Uno S.A.', lineas)

    def test_nota_repetida(self):
        base = {'estado': 'sin_tocar', 'lectura': _lectura(), 'duplicada_id': 9,
                'decision': {'confirmar': False, 'motivos': ['ya está cargada: FA-A 1-1 (id 9)']}}
        self.assertIn('en modo activo se cancelaba', r.texto_nota('prueba', base)[0])
        self.assertIn('borrador cancelado', r.texto_nota('activo', dict(base, descartada=True))[0])
        self.assertIn('queda en borrador', r.texto_nota('activo', base)[0])

    def test_porcentaje(self):
        self.assertEqual(r.porcentaje(11.11, 1), '+11,1')
        self.assertEqual(r.porcentaje(-3.4), '-3')
        self.assertEqual(r.porcentaje(45.0), '+45')

    def test_nota_confirmada(self):
        lineas = r.texto_nota('activo', {
            'estado': 'completada', 'lectura': _lectura(),
            'decision': {'confirmar': True, 'motivos': []}, 'confirmada': True})
        self.assertEqual(lineas[0], r.MARCA + ' confirmada sola')
        self.assertFalse(any('Por qué no' in t for t in lineas))

    # ── El lector (solo lo que no usa red) ──
    def test_extraer_json(self):
        self.assertEqual(lector.extraer_json('Acá va:\n{"total": 10.5, "x": [1]}\nlisto'),
                         {'total': 10.5, 'x': [1]})
        self.assertEqual(lector.extraer_json('sin json'), {})
        self.assertEqual(lector.extraer_json('{roto'), {})
        self.assertEqual(lector.extraer_json('[1, 2]'), {})
        self.assertEqual(lector.extraer_json(None), {})


if __name__ == '__main__':
    unittest.main()
