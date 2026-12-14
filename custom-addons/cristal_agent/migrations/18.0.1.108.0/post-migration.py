# -*- coding: utf-8 -*-
"""v1.108 — El WhatsApp de empresas trabaja solo (OK de Joaco, 14/12/2026), con tope de
US$ 70 por mes. Pide el autotest tras actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({
            'client_draft_auto_all': True,
            'client_draft_budget_usd': 70.0,
            'client_draft_model_top': 'claude-opus-5-5',
            'client_draft_selftest_log': 'pendiente'})
