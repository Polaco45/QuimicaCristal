# -*- coding: utf-8 -*-
from odoo import api, fields, models


class PosPaymentMethod(models.Model):
    _inherit = 'pos.payment.method'

    cristal_desc_pago = fields.Float(
        string='Descuento por tipo de pago (%)',
        help='Descuento sobre el precio de lista cuando la venta se cobra con este medio. '
             'Si la venta se cobra con varios medios, cada parte lleva el suyo.')

    @api.model
    def _load_pos_data_fields(self, config_id):
        campos = super()._load_pos_data_fields(config_id)
        if campos and 'cristal_desc_pago' not in campos:
            campos = list(campos) + ['cristal_desc_pago']
        return campos
