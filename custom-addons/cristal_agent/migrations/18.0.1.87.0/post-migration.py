# -*- coding: utf-8 -*-
"""v1.87.0 — Venta cruzada con criterio en los seguimientos de empresas: pide el autotest."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
