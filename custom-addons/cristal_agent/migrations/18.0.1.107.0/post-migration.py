# -*- coding: utf-8 -*-
"""v1.107.0 — Oferta semanal que se arma sola, con OK de Joaco y en tandas.
El cron de los lunes pasa a correr cada 10 minutos (él mismo mira día, hora y OK). No se
prende acá: queda como estaba."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    cron = env.ref('cristal_agent.cron_weekly_offer_broadcast', raise_if_not_found=False)
    if cron:
        cron.write({'name': "Cristal Agent: Enviar la oferta semanal (lunes 14 h, en tandas)",
                    'interval_number': 10, 'interval_type': 'minutes'})
