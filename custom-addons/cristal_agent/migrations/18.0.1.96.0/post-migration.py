# -*- coding: utf-8 -*-
"""v1.96.0 — Borradores de empresas: el monto adeudado sale del estado de cuenta real
(cuenta corriente con pagos a cuenta y notas de crédito). Pide el autotest tras
actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
