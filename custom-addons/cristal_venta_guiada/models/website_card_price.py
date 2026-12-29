# -*- coding: utf-8 -*-
from odoo import models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    def _get_sales_prices(self, website):
        """La tarjeta de la tienda muestra el mismo precio que abre la ficha.

        Odoo calcula la tarjeta sobre la plantilla y la ficha sobre la primera
        variante. Con precios cargados por variante, la tarjeta caía en la regla
        de la categoría y mostraba otro número. Va con sudo porque solo devuelve
        el precio de plantillas que ya se están mostrando.
        """
        res = super()._get_sales_prices(website)
        for template in self.sudo().with_context(website_id=website.id):
            if template.id not in res or len(template.product_variant_ids) < 2:
                continue
            info = template._get_combination_info()
            if not info.get('product_id'):
                continue
            vals = res[template.id]
            vals['price_reduce'] = info['price']
            antes = (info['list_price'] if info.get('has_discounted_price')
                     else info.get('compare_list_price'))
            if antes and website.currency_id.compare_amounts(antes, info['price']) > 0:
                vals['base_price'] = antes
            else:
                vals.pop('base_price', None)
        return res
