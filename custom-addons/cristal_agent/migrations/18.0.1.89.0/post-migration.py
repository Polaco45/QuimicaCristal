# -*- coding: utf-8 -*-
"""v1.89.0 — Borradores de empresas: el pedido se arma con el local que escribe, una
respuesta cortada de Claude ya no pasa por «no pide respuesta», y el envío es gratis desde
$65.000. Pide el autotest tras actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['ir.config_parameter'].set_param('cristal_agent.client_draft_free_shipping_from', '65000')
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
