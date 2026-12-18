# -*- coding: utf-8 -*-
"""En el momento: cuando cambia un precio de compra, Odoo recalcula el producto
y los fabricados que lo usan."""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

CAMPOS_PRECIO = {'price', 'discount', 'currency_id', 'product_uom', 'sequence',
                 'partner_id', 'product_id', 'product_tmpl_id', 'date_start', 'date_end', 'min_qty'}


class ProductSupplierinfo(models.Model):
    _inherit = 'product.supplierinfo'

    def _cristal_precios_avisar(self):
        if self.env.context.get('cristal_precios_no_recalcular'):
            return
        try:
            productos = self.mapped('product_id') | self.filtered(
                lambda s: not s.product_id).mapped('product_tmpl_id.product_variant_ids')
            if productos:
                with self.env.cr.savepoint():
                    self.env['cristal.precios'].sudo()._costo_cambio(productos)
        except Exception:  # noqa: BLE001 — cargar un precio de compra nunca tiene que fallar por esto
            _logger.exception("Control de precios: no se pudo recalcular tras cambiar un precio de compra")

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        registros._cristal_precios_avisar()
        return registros

    def write(self, vals):
        res = super().write(vals)
        if CAMPOS_PRECIO & set(vals):
            self._cristal_precios_avisar()
        return res
