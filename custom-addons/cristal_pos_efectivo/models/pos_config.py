# -*- coding: utf-8 -*-
from odoo import fields, models


class PosConfig(models.Model):
    _inherit = 'pos.config'

    # Sergio, 23/12/2026: al público se le dice el precio de lista y lo paga con cualquier
    # medio; si paga TODO en efectivo, la venta pasa sola a la lista de efectivo (10 % menos).
    # Con las dos listas cargadas la caja cambia entre ellas según la forma de pago; a una
    # venta con otra lista (mayorista, empresa, compra grande) no la toca.
    cristal_lista_publico_id = fields.Many2one(
        'product.pricelist', string="Precio de lista (público)",
        help="Lista con la que arranca la venta al público y la que queda cuando se cobra "
             "con tarjeta, transferencia o cuenta de cliente.")
    cristal_lista_efectivo_id = fields.Many2one(
        'product.pricelist', string="Lista de efectivo",
        help="Lista a la que pasa sola la venta al público cuando se cobra todo en efectivo.")
