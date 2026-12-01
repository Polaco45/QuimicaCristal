# -*- coding: utf-8 -*-
"""v1.94.0 — Borradores de empresas: un contacto que pide para más de una cuenta (Magda: A2
y Arena Club). El pedido va a la que nombra; si no dice cuál, se le pregunta al cliente.
Pide el autotest tras actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
