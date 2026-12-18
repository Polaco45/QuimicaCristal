# -*- coding: utf-8 -*-
"""Pruebas de la limpieza de direcciones y de la comparación de calles
(services/geo.py). No consultan ningún mapa. Corren sin Odoo:
    python3 custom-addons/cristal_reparto/tests/test_geo.py
Casos tomados de clientes reales con envío (medición del 11/12/2026).
"""
import importlib.util
import os
import sys
import types
import unittest

try:  # en Odoo.sh corre como prueba del módulo; suelta, con unittest
    from odoo.tests.common import BaseCase as _Base, tagged
except ImportError:  # pragma: no cover
    _Base = unittest.TestCase

    def tagged(*_a):
        return lambda c: c

# geo.py importa requests solo para consultar; acá no se consulta nada.
sys.modules.setdefault('requests', types.ModuleType('requests'))
_spec = importlib.util.spec_from_file_location(
    'geo', os.path.join(os.path.dirname(__file__), '..', 'services', 'geo.py'))
geo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(geo)


@tagged("post_install", "-at_install", "cristal_reparto")
class TestLimpiar(_Base):

    def test_saca_aclaraciones_y_barrio(self):
        self.assertEqual(geo.limpiar("Bv. Fangio 549 (portón verde), General Cabrera"),
                         ("Bv. Fangio 549", True))
        self.assertEqual(geo.limpiar("José Cardarelli 2369, Banda Norte (130 viviendas)"),
                         ("José Cardarelli 2369", True))
        self.assertEqual(geo.limpiar("Yamanas 2375, barrio Jardin Norte"), ("Yamanas 2375", True))

    def test_numero_pegado_y_nte(self):
        self.assertEqual(geo.limpiar("Sarmiento1989"), ("Sarmiento 1989", True))
        self.assertEqual(geo.limpiar("Wenceslao Tejerina Nte 502"), ("Wenceslao Tejerina 502", True))

    def test_esquina(self):
        s, num = geo.limpiar("Unión de los Argentinos 21 esq. Sobremonte (al lado de una peluquería)")
        self.assertEqual(s, "Unión de los Argentinos 21")   # la altura manda; la esquina sobra
        self.assertTrue(num)

    def test_sin_altura(self):
        # «Calle 24 S/N»: el 24 es el nombre de la calle, no la altura
        self.assertFalse(geo.limpiar("Calle 24 S/N, Av. Banda Sur (casa antigua al frente)")[1])
        self.assertFalse(geo.limpiar("Avda Marcelo T de Alvear. Parque Sarmiento")[1])
        self.assertTrue(geo.limpiar("Calle 9 650")[1])

    def test_texto_despues_de_la_altura(self):
        self.assertEqual(geo.limpiar("Guardias Nacionales 1380. Descargar por atrás")[0], "Guardias Nacionales 1380")
        self.assertEqual(geo.limpiar("Losino 503 entre Gobernador Rodríguez y Mitre")[0], "Losino 503")
        self.assertEqual(geo.limpiar("Edificio Alberdi 1240 (2C Oscar)")[0], "Alberdi 1240")
        self.assertEqual(geo.limpiar("25 de Mayo 450 local 3")[0], "25 de Mayo 450")

    def test_departamento(self):
        self.assertEqual(geo.limpiar("Sobremonte 491 PB")[0], "Sobremonte 491")

    def test_candidatos_expande_abreviaturas(self):
        c = geo.candidatos("Av. Sabattini 3801")
        self.assertIn("Avenida Sabattini 3801", c)
        self.assertIn("Sabattini 3801", c)


@tagged("post_install", "-at_install", "cristal_reparto")
class TestMismaCalle(_Base):

    def test_iguales_con_errores_de_tipeo(self):
        self.assertTrue(geo.misma_calle("Velez Sarfield 234", "VELEZ SARSFIELD 234, Río Cuarto, Córdoba"))
        self.assertTrue(geo.misma_calle("Sarmiento 1989", "SARMIENTO 1989, Río Cuarto, Córdoba"))
        self.assertTrue(geo.misma_calle("Gral Paz 1022", "GENERAL PAZ 1022, Río Cuarto"))
        self.assertTrue(geo.misma_calle("Sobremonte 1471", "Rafael de Sobremonte"))

    def test_nombre_mas_corto_en_el_mapa(self):
        self.assertTrue(geo.misma_calle("Manuel Belgrano 499", "BELGRANO 499, Río Cuarto, Córdoba"))

    def test_calle_numerada_no_es_otra(self):
        # El error real del 11/12/2026: «Calle 9» lo daban como «9 de Julio»
        self.assertFalse(geo.misma_calle("Calle 9 650", "9 DE JULIO 650, Río Cuarto, Córdoba"))
        self.assertFalse(geo.misma_calle("Calle 24", "24 de Septiembre"))

    def test_distinta(self):
        self.assertFalse(geo.misma_calle("Humberto Primo 251", "Belgrano 251"))

    def test_esquina(self):
        self.assertTrue(geo.misma_calle("Adelia Maria y Malabia", "ADELIA MARIA y MALABIA, Río Cuarto"))
        self.assertTrue(geo.misma_calle("Muniz y Colombia", "Colombia"))


@tagged("post_install", "-at_install", "cristal_reparto")
class TestCiudadYDistancia(_Base):

    def test_barrio_como_ciudad(self):
        self.assertEqual(geo.localidad_real("Banda Norte"), "Río Cuarto")
        self.assertEqual(geo.localidad_real(""), "Río Cuarto")
        self.assertEqual(geo.localidad_real("Sampacho"), "Sampacho")

    def test_misma_ciudad(self):
        self.assertTrue(geo.misma_ciudad("Río Cuarto", "Rio Cuarto"))
        self.assertFalse(geo.misma_ciudad("Río Cuarto", "Córdoba"))

    def test_distancia(self):
        # 0,001 grados de latitud ≈ 111 m
        self.assertAlmostEqual(geo.distancia_m((-33.12, -64.34), (-33.121, -64.34)), 111, delta=2)


if __name__ == '__main__':
    unittest.main()
