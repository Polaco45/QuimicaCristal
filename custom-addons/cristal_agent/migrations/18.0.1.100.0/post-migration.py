# -*- coding: utf-8 -*-
"""v1.100.0 — Borradores de empresas: el agente busca en el catálogo y en el historial
de la cuenta con herramientas (solo lectura). Pide el autotest tras
actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
