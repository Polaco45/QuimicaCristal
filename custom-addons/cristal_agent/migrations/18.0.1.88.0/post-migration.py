# -*- coding: utf-8 -*-
"""v1.88.0 — Seguimientos de empresas con las reglas de venta cruzada de Joaco (opcionales,
chiche con piso de margen, anti-repetición). Pone el tope de opcionales en 2 y pide el autotest."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente', 'client_draft_push_max': 2})
