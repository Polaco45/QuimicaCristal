# -*- coding: utf-8 -*-
"""v1.84.0 — Seguimientos salientes del WhatsApp de empresas (nacen apagados): pide el autotest."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
