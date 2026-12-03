# -*- coding: utf-8 -*-
"""v1.101.0 — Borradores de empresas: un celular cargado en dos empresas va a la que
más compra y la otra queda como cuenta del mismo número. Pide el autotest tras
actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
