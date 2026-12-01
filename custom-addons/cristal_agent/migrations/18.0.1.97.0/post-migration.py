# -*- coding: utf-8 -*-
"""v1.97.0 — Borradores de empresas, etapa 2: lo seguro sale solo y se avisa después. El
interruptor general nace apagado. Pide el autotest tras
actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
