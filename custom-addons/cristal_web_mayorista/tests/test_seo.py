# -*- coding: utf-8 -*-
import json

from odoo.tests import TransactionCase, tagged

from ..models.web_seo import cut, jsonld


@tagged('post_install', '-at_install')
class TestSeo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.seo = cls.env['cristal.web.seo']
        cls.own = cls.env['product.category'].create({'name': 'Fabricación prueba SEO'})
        cls.other = cls.env['product.category'].create({'name': 'Distribución prueba SEO'})

    def _tmpl(self, name, categ=None):
        return self.env['product.template'].create({
            'name': name, 'categ_id': (categ or self.own).id, 'list_price': 20000})

    def test_nombre_sin_abreviaturas_y_marca_como_referencia(self):
        self.assertEqual(self.seo.product_name(self._tmpl('Jabon B/E Ariel x 20 lts')),
                         'Jabón líquido para ropa tipo Ariel')
        # Un producto de marca que distribuimos conserva su nombre.
        self.assertEqual(self.seo.product_name(self._tmpl('Limpiador Cif', self.other)),
                         'Limpiador Cif')

    def test_direccion_termina_en_id(self):
        t = self._tmpl('Detergente Fluor x 20 lts')
        self.assertEqual(self.seo.product_path(t), f'/producto/detergente-fluor-{t.id}')

    def test_sin_cloro_no_se_describe_como_cloro(self):
        use = self.seo.product_use(self._tmpl('Tratamiento para Pileta Sin Cloro x 20 lts'))
        self.assertIn('sin usar cloro', use)

    def test_texto_a_mano_gana(self):
        t = self._tmpl('Detergente Fluor x 20 lts')
        t.cwm_texto = 'Texto propio.'
        self.assertEqual(self.seo.product_use(t), 'Texto propio.')

    def test_jsonld_no_cierra_el_script(self):
        out = str(jsonld({'a': '</script><b>&'}))
        self.assertNotIn('<', out)
        self.assertEqual(json.loads(out), {'a': '</script><b>&'})

    def test_robots_solo_dominio_oficial(self):
        host = self.seo.base_url().split('//')[1]
        self.assertIn('Sitemap:', self.seo.robots(host))
        self.assertEqual(self.seo.robots('staging.odoo.com'), "User-agent: *\nDisallow: /\n")

    def test_cut(self):
        self.assertLessEqual(len(cut('palabra ' * 40)), 158)
