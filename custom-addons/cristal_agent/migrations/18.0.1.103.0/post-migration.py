# -*- coding: utf-8 -*-
"""v1.103.0 — Borradores de empresas: sin stock va el reemplazo directo (campo
«Alternativas directas» del producto o uno del mismo tipo y medida); sin reemplazo
le pregunta a Joaco, no al cliente. Pide el autotest tras actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
