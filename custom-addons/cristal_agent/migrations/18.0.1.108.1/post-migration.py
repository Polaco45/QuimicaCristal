# -*- coding: utf-8 -*-
"""v1.108.1 — Envío sin cargo siempre por acuerdo de la cuenta. Coop Sur (61286) lo tiene
en su ficha desde el 02/11/2026 (Joaco 15/12/2026)."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['res.partner'].browse(61286).exists().write({'agent_free_shipping_always': True})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
