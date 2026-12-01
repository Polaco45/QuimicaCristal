# -*- coding: utf-8 -*-
"""v1.95.0 — Borradores de empresas: facturas y pagos resueltos de verdad (PDF adjunto,
saldo y datos para transferir, comprobantes registrados). Pide el autotest tras
actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
