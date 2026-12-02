# -*- coding: utf-8 -*-
"""v1.99.0 — Borradores de empresas: variantes (talle, fragancia, tamaño) de lo que ya
lleva y segunda vuelta al catálogo con lo sin identificar. Pide el autotest tras
actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
