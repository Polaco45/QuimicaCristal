# -*- coding: utf-8 -*-
"""v1.102.0 — Borradores de empresas: quien escribe desde un número no cargado se
reconoce en la cuenta por su nombre; varios pedidos para el mismo lugar con distinta
persona que recibe van por separado. Pide el autotest tras actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        config.write({'client_draft_selftest_log': 'pendiente'})
