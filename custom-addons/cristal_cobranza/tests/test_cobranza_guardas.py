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
FERIADOS = g.parse_feriados('2026-12-07, 2026-12-08,2026-12-25')


def _frena(resultado):
    return resultado['frena'][0] if resultado['frena'] else None


def _prueba(resultado):
    return [codigo for codigo, _texto in resultado['prueba']]


class TestCobranzaGuardas(BaseCase):

    # ── El día (igual que la base: sábado, domingo o qc.cobranza.feriados) ──
    def test_parse_feriados(self):
        self.assertEqual(FERIADOS, {'2026-12-07', '2026-12-08', '2026-12-25'})
        self.assertEqual(g.parse_feriados(''), set())
        self.assertEqual(g.parse_feriados(None), set())
        self.assertEqual(g.parse_feriados(' , '), set())

    def test_dia_habil(self):
        self.assertIsNone(g.motivo_dia(MIERCOLES, FERIADOS))
        self.assertIsNone(g.motivo_dia(MIERCOLES))

    def test_fin_de_semana(self):
        self.assertEqual(g.motivo_dia(SABADO)[0], g.FIN_DE_SEMANA)
        self.assertEqual(g.motivo_dia(DOMINGO, FERIADOS)[0], g.FIN_DE_SEMANA)
        self.assertIn('sábado', g.motivo_dia(SABADO)[1])
        self.assertIn('domingo', g.motivo_dia(DOMINGO)[1])

    def test_feriado(self):
        motivo = g.motivo_dia(MARTES_FERIADO, FERIADOS)
        self.assertEqual(motivo[0], g.FERIADO)
        self.assertIn('08/12/2026', motivo[1])
        self.assertIsNone(g.motivo_dia(MARTES_FERIADO))      # sin lista, es día hábil

    # ── Cliente normal y excluido ──
    def test_cliente_normal_se_avisa(self):
        for tipo in g.TIPOS:
            r = g.evaluar_cliente(tipo, total_vencido=80000.0, saldo_abierto=80000.0, minimo=5000.0)
            self.assertEqual((r['frena'], r['prueba']), (None, []), tipo)

    def test_excluido_frena_todo(self):
        for tipo in g.TIPOS:
            self.assertEqual(_frena(g.evaluar_cliente(tipo, excluido=True, total_vencido=80000.0,
                                                    saldo_abierto=80000.0)), g.EXCLUIDO)

    def test_tipo_desconocido(self):
        with self.assertRaises(ValueError):
            g.evaluar_cliente('reclamo')

    # ── Mínimo ──
    def test_cadencia_minimo_frena_siempre(self):
        """En la cadencia el mínimo no tiene modo: compara el total VENCIDO."""
        r = g.evaluar_cliente(g.CADENCIA, total_vencido=4999.99, minimo=5000.0, minimo_activo=False)
        self.assertEqual(_frena(r), g.MINIMO)

    def test_cadencia_minimo_importe_exacto_se_avisa(self):
        self.assertIsNone(g.evaluar_cliente(g.CADENCIA, total_vencido=5000.0, minimo=5000.0)['frena'])

    def test_cadencia_minimo_cero_gestiona_todo(self):
        self.assertIsNone(g.evaluar_cliente(g.CADENCIA, total_vencido=1.0, minimo=0.0)['frena'])
        self.assertIsNone(g.evaluar_cliente(g.CADENCIA, total_vencido=1.0, minimo=None)['frena'])

    def test_vencimiento_minimo_compara_el_saldo_abierto(self):
        """El aviso del día mira el saldo abierto total, no lo vencido."""
        r = g.evaluar_cliente(g.VENCIMIENTO, total_vencido=0.0, saldo_abierto=3000.0,
                              minimo=5000.0, minimo_activo=True)
        self.assertEqual(_frena(r), g.MINIMO)
        r = g.evaluar_cliente(g.VENCIMIENTO, total_vencido=0.0, saldo_abierto=5000.0,
                              minimo=5000.0, minimo_activo=True)
        self.assertIsNone(r['frena'])

    def test_vencimiento_minimo_en_prueba_no_frena(self):
        r = g.evaluar_cliente(g.VENCIMIENTO, saldo_abierto=3000.0, minimo=5000.0,
                              minimo_activo=False)
        self.assertIsNone(r['frena'])
        self.assertEqual(_prueba(r), [g.MINIMO])
        self.assertIn('modo prueba', r['prueba'][0][1])

    def test_vencimiento_minimo_cero_no_aplica(self):
        r = g.evaluar_cliente(g.VENCIMIENTO, saldo_abierto=0.0, minimo=0.0, minimo_activo=True)
        self.assertEqual((r['frena'], r['prueba']), (None, []))

    def test_resumen_no_tiene_minimo(self):
        """El resumen del día 1 es justamente para los saldos chicos."""
        r = g.evaluar_cliente(g.RESUMEN, total_vencido=1200.0, saldo_abierto=1200.0,
                              minimo=5000.0, minimo_activo=True)
        self.assertEqual((r['frena'], r['prueba']), (None, []))

    # ── Contado sin cobrar ──
    def test_contado_retenido_ficha(self):
        todo_contado = [(1, False), (None, False)]
        self.assertTrue(g.contado_retenido(None, todo_contado))     # ficha sin plazo
        self.assertTrue(g.contado_retenido(1, todo_contado))        # ficha Contado
        self.assertFalse(g.contado_retenido(4, todo_contado))       # ficha con 30 días: no se evalúa
        self.assertFalse(g.contado_retenido(1, []))                 # sin facturas

    def test_contado_retenido_facturas(self):
        self.assertFalse(g.contado_retenido(1, [(1, False), (1, True)]))    # una con «cobrar ya»
        self.assertFalse(g.contado_retenido(1, [(1, False), (4, False)]))   # una con otro plazo
        self.assertTrue(g.contado_retenido(None, [(None, False)]))          # factura sin plazo

    def test_contado_segun_modo(self):
        for tipo in (g.CADENCIA, g.RESUMEN):
            activo = g.evaluar_cliente(tipo, total_vencido=30000.0, es_contado_retenido=True,
                                       contado_activo=True)
            self.assertEqual(_frena(activo), g.CONTADO, tipo)
            prueba = g.evaluar_cliente(tipo, total_vencido=30000.0, es_contado_retenido=True,
                                       contado_activo=False)
            self.assertIsNone(prueba['frena'], tipo)
            self.assertEqual(_prueba(prueba), [g.CONTADO], tipo)

    def test_contado_no_aplica_al_aviso_del_vencimiento(self):
        r = g.evaluar_cliente(g.VENCIMIENTO, saldo_abierto=30000.0, es_contado_retenido=True,
                              contado_activo=True)
        self.assertEqual((r['frena'], r['prueba']), (None, []))

    # ── Recibo provisorio por validar ──
    def test_provisorio_en_la_cadencia_frena_siempre(self):
        r = g.evaluar_cliente(g.CADENCIA, total_vencido=80000.0, provisorios=2,
                              provisorio_activo=False)
        self.assertEqual(_frena(r), g.PROVISORIO)
        self.assertIn('2 recibo', r['frena'][1])

    def test_provisorio_en_avisos_informativos_segun_modo(self):
        for tipo in (g.VENCIMIENTO, g.RESUMEN):
            activo = g.evaluar_cliente(tipo, saldo_abierto=80000.0, provisorios=1,
                                       provisorio_activo=True)
            self.assertEqual(_frena(activo), g.PROVISORIO, tipo)
            prueba = g.evaluar_cliente(tipo, saldo_abierto=80000.0, provisorios=1,
                                       provisorio_activo=False)
            self.assertIsNone(prueba['frena'], tipo)
            self.assertEqual(_prueba(prueba), [g.PROVISORIO], tipo)

    # ── Orden de la base: mínimo → contado → provisorio ──
    def test_orden_minimo_antes_que_contado_y_provisorio(self):
        r = g.evaluar_cliente(g.CADENCIA, total_vencido=3000.0, minimo=5000.0,
                              es_contado_retenido=True, contado_activo=True, provisorios=1)
        self.assertEqual(_frena(r), g.MINIMO)

    def test_orden_contado_antes_que_provisorio(self):
        r = g.evaluar_cliente(g.CADENCIA, total_vencido=30000.0, minimo=5000.0,
                              es_contado_retenido=True, contado_activo=True, provisorios=1)
        self.assertEqual(_frena(r), g.CONTADO)

    def test_contado_en_prueba_y_provisorio_frena(self):
        """El contado en prueba se anota y se sigue: el provisorio igual frena."""
        r = g.evaluar_cliente(g.CADENCIA, total_vencido=30000.0, minimo=5000.0,
                              es_contado_retenido=True, contado_activo=False, provisorios=1)
        self.assertEqual(_frena(r), g.PROVISORIO)
        self.assertEqual(_prueba(r), [g.CONTADO])

    def test_excluido_antes_que_todo(self):
        r = g.evaluar_cliente(g.CADENCIA, excluido=True, total_vencido=3000.0, minimo=5000.0,
                              provisorios=1)
        self.assertEqual(_frena(r), g.EXCLUIDO)

    # ── Resto de un cobro (aviso del vencimiento) ──
    def test_resto_de_cobro(self):
        self.assertTrue(g.es_resto_de_cobro('partial', 5000.0, 100000.0))      # justo el 5 %
        self.assertTrue(g.es_resto_de_cobro('partial', 3500.0, 100000.0))
        self.assertFalse(g.es_resto_de_cobro('partial', 5000.01, 100000.0))
        self.assertFalse(g.es_resto_de_cobro('not_paid', 3500.0, 100000.0))


if __name__ == '__main__':
    unittest.main()
