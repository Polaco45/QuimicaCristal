# -*- coding: utf-8 -*-
"""v1.90.0 — Borradores de empresas: un pedido largo ya no se queda sin respuesta (se
reintenta razonando menos) y un mensaje con dos sedes arma una cotización por sede. Pide
el autotest tras actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
