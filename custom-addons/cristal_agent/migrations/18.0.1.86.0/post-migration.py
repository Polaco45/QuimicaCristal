# -*- coding: utf-8 -*-
"""v1.86.0 — Borradores de empresas: los pedidos se pasan con el criterio de la habilidad
de Joaco (historial, jerga, catálogo, stock, envío). Pide el autotest tras actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
