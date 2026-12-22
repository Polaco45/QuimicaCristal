# -*- coding: utf-8 -*-
"""Tool de Claudio: link personal a la web Cristal Mayorista.

Se registra en el ToolRegistry de cristal_agent al cargar este módulo. Hasta el
lanzamiento queda apagada con el parámetro cristal_web_mayorista.claudio_link = 0."""
from odoo.addons.cristal_agent.services.tool_registry import ToolRegistry
from odoo.addons.cristal_agent.services.tools.base import AgentTool


@ToolRegistry.register
class GetShopLink(AgentTool):
    name = "get_shop_link"
    description = (
        "MAYORISTA. Devuelve el link PERSONAL del cliente a la web cristalmayorista.com.ar "
        "(entra sin contraseña, ve sus precios, repite su último pedido con un toque). Usalo "
        "SOLO si el cliente pide comprar por la web, ver la lista con fotos o 'el link'. "
        "Pasale el link tal cual, en una línea. Vale 30 días.")
    input_schema = {
        "type": "object",
        "properties": {"partner_id": {"type": "integer", "description": "ID del cliente."}},
        "required": ["partner_id"],
    }

    def _execute(self, env, run=None, partner_id=None, **kwargs):
        param = env['ir.config_parameter'].sudo().get_param(
            'cristal_web_mayorista.claudio_link', '0')
        if param in ('0', 'false', 'False', ''):
            return {"ok": False, "disabled": True,
                    "message_for_bot": "La web nueva todavía no está lanzada: no mandes link. "
                                       "Seguí tomando el pedido por acá."}
        partner = env['res.partner'].sudo().browse(int(partner_id or 0)).exists()
        if not partner:
            return {"error": "partner_id no existe"}
        link = env['cristal.web.auth'].public_link(partner)
        return {"ok": True, "link": link,
                "message_for_bot": f"Pasale este link tal cual: {link} (vale 30 días; entra "
                                   f"sin contraseña)."}
