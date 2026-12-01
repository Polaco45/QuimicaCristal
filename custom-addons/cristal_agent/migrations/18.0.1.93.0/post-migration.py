# -*- coding: utf-8 -*-
"""v1.93.0 — Borradores de empresas: el mensaje de ausencia de la app ya no cuenta como
una persona contestando, se leen las fotos de planillas, el pedido va a la cuenta o sede
que nombra el mensaje, todo se le avisa a Joaco y la respuesta sigue una estructura de
venta (alternativas, cierre, opcionales). Pide el autotest tras actualizar."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    config = env['cristal.agent.config'].search([], limit=1)
    if config:
        vals = {'client_draft_selftest_log': 'pendiente'}
        # Para ofrecer con criterio hacen falta candidatos: como mucho 2 por pedido.
        if 'client_draft_push_max' in config._fields and not config.client_draft_push_max:
            vals['client_draft_push_max'] = 2
        config.write(vals)
