# -*- coding: utf-8 -*-
"""Corre sin Odoo: python3 custom-addons/cristal_jornada/tests/test_plan_dia.py"""
import datetime
import importlib.util
import os
import unittest

_spec = importlib.util.spec_from_file_location(
    'plan_dia', os.path.join(os.path.dirname(__file__), '..', 'services', 'plan_dia.py'))
pd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pd)

VIERNES = datetime.date(2026, 12, 11)


def t(clave, minutos, **kw):
    return dict(clave=clave, minutos=minutos, **kw)


class TestPlanDia(unittest.TestCase):

    def test_tiempos_de_sergio(self):
        self.assertEqual(pd.minutos_reparto(12), 144)
        self.assertEqual(pd.minutos_reparto(30), 360)
        self.assertEqual(pd.minutos_envasado(1000), 120)
        self.assertEqual(pd.minutos_envasado(750), 90)
        self.assertEqual(pd.MIN_PREPARAR_MP + pd.MIN_CARGAR_TANQUE, 30)
        self.assertEqual((pd.MIN_CONTROL_MP, pd.MIN_LAVAR_TANQUE, pd.MIN_PREPARAR_PEDIDO, pd.MIN_LAVAR_BIDON), (5, 10, 5, 2))
        self.assertEqual(pd.minutos_reparto(20), 240)

    def test_bloques(self):
        self.assertEqual(pd.bloques(VIERNES), [(480, 780), (1020, 1200)])
        self.assertEqual(pd.bloques(datetime.date(2026, 12, 12)), [(540, 780)])
        self.assertEqual(pd.bloques(datetime.date(2026, 12, 13)), [])
        self.assertEqual(pd.bloques(datetime.date(2026, 12, 25), ['2026-12-25']), [])

    def test_dia_normal_12_pedidos(self):
        tareas = [t('reparto', 144, fija=True), t('envasar', 120), t('lavar', 10, entera=True),
                  t('preparar', 20, entera=True), t('cargar', 10, entera=True)]
        puestas, pasan = pd.armar(pd.bloques(VIERNES), tareas)
        self.assertEqual(pasan, [])
        d = {p['clave']: p for p in puestas}
        self.assertEqual((d['reparto']['inicio'], d['reparto']['fin']), (480, 624))
        self.assertEqual((d['envasar']['inicio'], d['envasar']['fin']), (624, 744))
        self.assertEqual(d['lavar']['fin'], 754)
        self.assertEqual(d['preparar']['inicio'], 754)

    def test_dia_muy_cargado(self):
        tareas = [t('reparto', 360, fija=True), t('preparar', 20, entera=True),
                  t('cargar', 10, entera=True), t('envasar_a', 90), t('envasar_b', 120)]
        puestas, pasan = pd.armar(pd.bloques(VIERNES), tareas)
        d = {p['clave']: p for p in puestas}
        self.assertEqual((d['reparto']['inicio'], d['reparto']['fin']), (480, 1080))
        self.assertEqual(d['envasar_a']['fin'], 1200)
        self.assertEqual(pasan, ['envasar_b'])

    def test_reparto_que_no_entra_se_anota_igual(self):
        puestas, pasan = pd.armar(pd.bloques(VIERNES), [t('reparto', 600, fija=True), t('envasar', 60)])
        self.assertEqual(puestas[0]['excede'], 120)
        self.assertEqual(pasan, ['envasar'])

    def test_lo_corto_entra_aunque_lo_largo_no(self):
        puestas, pasan = pd.armar([(480, 540)], [t('envasar', 120), t('cargar', 10, entera=True)])
        self.assertEqual(pasan, ['envasar'])
        self.assertEqual(puestas[0]['clave'], 'cargar')

    def test_reacomodar_desde_la_hora_de_vuelta(self):
        # Volvió del reparto a las 12:30: el envasado de 2 h sigue a la tarde.
        puestas, pasan = pd.armar(pd.bloques(VIERNES), [t('envasar', 120), t('lavar', 30, entera=True),
                                                        t('envasar2', 120)], desde=750)
        d = {p['clave']: p for p in puestas}
        self.assertEqual((d['envasar']['inicio'], d['envasar']['fin']), (750, 1110))
        self.assertEqual(pasan, ['envasar2'])

    def test_minutos_libres(self):
        puestas, _ = pd.armar(pd.bloques(VIERNES), [t('reparto', 144, fija=True), t('cargar', 10, entera=True)])
        self.assertEqual(pd.minutos_libres(pd.bloques(VIERNES), puestas), 480 - 154)

    def test_no_antes(self):
        puestas, _ = pd.armar(pd.bloques(VIERNES), [t('cargar', 10, entera=True, no_antes=600)])
        self.assertEqual(puestas[0]['inicio'], 600)

    def test_factor_aprendido(self):
        self.assertEqual(pd.factor_aprendido([(120, 150)] * 3), 1.0)
        self.assertEqual(pd.factor_aprendido([(120, 150)] * 6), 1.25)
        self.assertEqual(pd.factor_aprendido([(10, 100)] * 6), 2.0)

    def test_proximo_dia(self):
        self.assertEqual(pd.proximo_dia_de_trabajo(VIERNES), datetime.date(2026, 12, 12))
        self.assertEqual(pd.proximo_dia_de_trabajo(datetime.date(2026, 12, 16), sin_jueves=True),
                         datetime.date(2026, 12, 18))


if __name__ == '__main__':
    unittest.main()
