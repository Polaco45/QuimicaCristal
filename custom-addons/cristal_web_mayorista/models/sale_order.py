# -*- coding: utf-8 -*-
from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    cwm_web_order = fields.Boolean(
        "Pedido de la web Cristal Mayorista", copy=False, index=True,
        help="Lo armó el cliente solo en cristalmayorista.com.ar (tienda nueva).")
