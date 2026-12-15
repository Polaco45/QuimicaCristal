# -*- coding: utf-8 -*-
"""v1.108.2 — El "Detalle de pago" deja de ir en la nota de la cotización (sale en el PDF
y repetía los productos). Se saca de los pedidos que todavía no se facturaron; el resto
de la nota queda como estaba."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    orders = env['sale.order'].search([
        ('note', 'ilike', 'Detalle de pago'),
        ('state', '!=', 'cancel'),
        ('invoice_status', '!=', 'invoiced'),
    ])
    orders._cristal_refresh_payment_note()
