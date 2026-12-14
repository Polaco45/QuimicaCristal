# -*- coding: utf-8 -*-
"""v1.106.0 — Seguimientos de empresas: segundo mensaje antes de la llamada (cadena de avisos).
Siguen apagados (client_draft_outbound_enabled). Pide el autotest tras actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
