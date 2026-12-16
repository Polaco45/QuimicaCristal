# -*- coding: utf-8 -*-
"""Migración 18.0.1.109.1 — Joaco (16/12/2026): "saquemos este 20% de descuento en la
primer compra, manejémoslo individualmente con promociones aisladas, porque es mucho margen
el que perdemos" (caso M. Birolo S08540).

- Parámetro cristal_agent.first_purchase_20 = 0 (el código ya no aplica ni deja mencionar
  el 20 %).
- Aviso al principio de los prompts mayorista e institucional: pisa las menciones viejas.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

MARK = "SIN 20% DE PRIMERA COMPRA"
BLOCK = (
    "## ⚠️ " + MARK + " (Joaco, 16/12/2026 — pisa cualquier otra indicación de este texto)\n"
    "El 20% OFF de primera compra **ya no existe**, para nadie (ni Río Cuarto, ni retiro, ni "
    "combos). **No lo ofrezcas, no lo menciones y no pases `discount_percent`.** Todo se "
    "cotiza a Lista Mayorista. Los descuentos se manejan solo con las promos puntuales que "
    "figuren vigentes en el contexto. Si el cliente pregunta por el 20%, decile que esa "
    "promo terminó y ofrecé las promos vigentes.\n\n")


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['ir.config_parameter'].set_param('cristal_agent.first_purchase_20', '0')
    for config in env['cristal.agent.config'].search([]):
        for field in ('system_prompt', 'system_prompt_institutional'):
            text = config[field] or ''
            if text and MARK not in text:
                config[field] = BLOCK + text
    _logger.info("✅ MIGRATION 1.109.1: sin 20%% de primera compra.")
