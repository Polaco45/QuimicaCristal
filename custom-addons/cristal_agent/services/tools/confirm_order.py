# -*- coding: utf-8 -*-
"""
Tool: confirm_order (v1.53)

Claudio confirma solo los pedidos MAYORISTAS que cumplen la lista de control; el resto
sigue yendo a Joaco ("PEDIDO PARA CONFIRMAR"). Joaco (03/11/2026, "avanza con todo esto",
sobre la propuesta del plan): Río Cuarto / Las Higueras o retiro en planta, hasta el monto
de config, con stock de lo envasado, sin facturas vencidas, con dirección, bidones
resueltos y pago en efectivo o transferencia. Los pedidos de la ruta del camión siguen con
Joaco (dependen de la salida).

Antes, el 35 % de los pases a Joaco eran "¿se confirmó mi pedido?" de clientes que ya
habían dicho que sí (14 días: 254 pases, caso Florencia S06925).
"""
import logging
from datetime import date

from .base import AgentTool
from ..tool_registry import ToolRegistry

_logger = logging.getLogger(__name__)

PAYMENTS = {'efectivo': 'Efectivo (contra entrega o al retirar)',
            'transferencia': 'Transferencia anticipada'}
MAYORISTA_PRICELIST = 'Lista Mayorista'
MAX_DISCOUNT = 20.0


@ToolRegistry.register
class ConfirmOrder(AgentTool):
    name = "confirm_order"
    description = (
        "MAYORISTA. Cuando el cliente ACEPTA la cotización y ya confirmaste la dirección "
        "exacta (o que retira en planta), los bidones y la forma de pago (efectivo o "
        "transferencia): confirmá vos el pedido con esta tool. Si devuelve ok, el pedido YA "
        "ESTÁ CONFIRMADO (no digas 'pendiente de Joaquín'). Si devuelve not_confirmed, "
        "resolvé lo que diga o seguí el camino normal: escalate_to_joaco('PEDIDO PARA "
        "CONFIRMAR …') para que lo confirme él."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "partner_id": {"type": "integer", "description": "ID del cliente."},
            "order_id": {"type": "integer", "description": "ID de la cotización (create_sale_order)."},
            "payment": {"type": "string", "enum": list(PAYMENTS),
                        "description": "efectivo | transferencia"},
            "sin_email": {"type": "boolean",
                          "description": "SOLO si ya le pediste el email DOS veces y el "
                                         "cliente dijo que no tiene. Nunca la primera vez."},
        },
        "required": ["partner_id", "order_id", "payment"],
    }

    def _overdue_invoices(self, env, partner):
        Move = env['account.move'].sudo()
        return Move.search([
            ('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
            ('payment_state', 'in', ('not_paid', 'partial')),
            ('invoice_date_due', '<', date.today()),
            ('commercial_partner_id', '=', partner.commercial_partner_id.id)], limit=3)

    def _problems(self, env, config, partner, order):
        from .search_products import is_made_to_order, is_granel
        problems = []
        if not config.auto_confirm_enabled:
            problems.append("la confirmación automática está apagada")
        if 'cristal_customer_type' in partner._fields and partner.cristal_customer_type == 'cf':
            problems.append("el cliente figura como consumidor final (usá confirm_cf_order "
                            "con una cotización a precio público)")
        if order.partner_id.commercial_partner_id != partner.commercial_partner_id:
            problems.append("la cotización es de otro cliente")
        if order.state not in ('draft', 'sent'):
            problems.append(f"la cotización está en estado {order.state}")
        from ..helpers import listas_nuevas
        if listas_nuevas(env):
            if order.pricelist_id not in env['cristal.listas'].sudo().vigentes():
                problems.append("no está cotizada con el precio de lista vigente")
        elif order.pricelist_id.name != MAYORISTA_PRICELIST:
            problems.append("no está cotizada con la Lista Mayorista")
        # v1.67 — Joaco (12/11/2026): "confirma todos los pedidos hasta 200k, no solo los de
        # ruta". Los de la ruta del camión también los confirma Claudio (con salida asignada).
        route = bool(order.route_departure_id)
        if route and order.route_departure_id.state in ('realizada', 'postergada'):
            problems.append("la salida del camión ya salió o se postergó")
        limit = config.auto_confirm_max_amount or 0.0
        if limit and order.amount_untaxed > limit:
            problems.append(f"supera el monto de confirmación automática "
                            f"(${order.amount_untaxed:,.0f} > ${limit:,.0f})".replace(',', '.'))
        pickup = getattr(order, 'cristal_delivery_mode', False) == 'retiro'
        if not pickup:
            zone = partner.agent_zone
            if zone not in ('rio_cuarto', 'las_higueras') and not route:
                kind = env['cristal.agent.circuit'].sudo().classify_city(partner.city).get('kind')
                if kind != 'rio_cuarto':
                    problems.append(f"envío fuera de Río Cuarto / Las Higueras "
                                    f"({partner.city or 'sin localidad'})")
            if not (partner.street or '').strip():
                problems.append("falta la dirección de entrega")
        lines = order.order_line.filtered(
            lambda l: not l.display_type and l.product_id and not getattr(l, 'is_delivery', False))
        if not lines:
            problems.append("la cotización no tiene productos")
        from .search_products import is_bidon20
        granel = lines.filtered(lambda l: is_granel(l.product_id) or is_bidon20(l.product_id))
        if granel and not order.cristal_bidones_answered:
            problems.append("falta confirmar los bidones de recambio (create_sale_order con bidones_nuevos)")
        for line in lines:
            p = line.product_id
            if p.is_storable and p.type != 'service' and not is_made_to_order(p):
                if p.free_qty < line.product_uom_qty:
                    problems.append(
                        f"no hay stock suficiente de {p.display_name} (pide "
                        f"{line.product_uom_qty:g}, hay {max(p.free_qty, 0):g})")
            if (line.discount or 0.0) > MAX_DISCOUNT:
                problems.append(f"descuento mayor al 20% en {p.display_name}")
        overdue = self._overdue_invoices(env, partner)
        if overdue:
            problems.append("tiene facturas vencidas sin pagar (" + ', '.join(overdue.mapped('name'))
                            + "): lo confirma Joaquín")
        return problems

    def _execute(self, env, run=None, partner_id=None, order_id=None, payment=None, **kwargs):
        partner = env['res.partner'].sudo().browse(int(partner_id or 0))
        order = env['sale.order'].sudo().browse(int(order_id or 0))
        if not partner.exists() or not order.exists():
            return {"error": "partner_id u order_id no existen"}
        if payment not in PAYMENTS:
            return {"ok": False, "not_confirmed": True,
                    "message_for_bot": "Solo se confirma solo con efectivo o transferencia. "
                                       "Preguntale cuál prefiere."}
        # v1.109 — Joaco (16/12/2026): ficha completa, "hace falta fuerza". Sin nombre y
        # apellido + email no se confirma (el email solo se perdona si el cliente dijo dos
        # veces que no tiene; queda anotado en el historial).
        from ..partner_identity import identity_problems, identity_guidance
        who = order.partner_id if order.partner_id else partner
        missing = identity_problems(who)
        if kwargs.get('sin_email'):
            missing = [m for m in missing if 'EMAIL' not in m]
        if missing:
            return {"ok": False, "not_confirmed": True, "needs_identity": True,
                    "problems": missing,
                    "message_for_bot": "NO lo confirmé todavía: " + "; ".join(missing) + ". "
                                       + identity_guidance(missing)
                                       + " Con eso queda confirmado."}
        if kwargs.get('sin_email') and not any(
                (e or '').strip() for e in (who.email, who.commercial_partner_id.email)):
            order.with_context(from_cristal_agent=True).message_post(
                body="📭 El cliente dijo que no tiene email (se le pidió dos veces).",
                subtype_xmlid='mail.mt_note')
        config = env['cristal.agent.config'].sudo().get_active()
        problems = self._problems(env, config, partner, order)
        from ..owner_confirm import owner_confirm_enabled, autonomous_guidance
        if problems and not owner_confirm_enabled(env):
            # v1.76 — Joaco ya no confirma pedidos: se resuelve con el cliente.
            return {"ok": False, "not_confirmed": True, "problems": problems,
                    "message_for_bot": (
                        "NO lo confirmé todavía. Resolvelo CON EL CLIENTE y volvé a llamar "
                        "confirm_order: " + autonomous_guidance(problems) + ". Decile al "
                        "cliente qué falta y que con eso queda confirmado. NO digas "
                        "'pendiente de confirmación de Joaquín' ni escales a Joaco: él ya no "
                        "confirma pedidos.")}
        if problems:
            return {"ok": False, "not_confirmed": True, "problems": problems,
                    "message_for_bot": (
                        "NO lo confirmé: " + "; ".join(problems) + ". Si se puede resolver con "
                        "el cliente (dirección, bidones, retiro, otro producto), resolvelo y "
                        "volvé a llamar. Si no, escalá: escalate_to_joaco('PEDIDO PARA "
                        "CONFIRMAR — …') con el número de cotización, y decile al cliente que "
                        "queda pendiente de confirmación de Joaquín.")}
        pickup = order.cristal_delivery_mode == 'retiro'
        order.with_context(from_cristal_agent=True).message_post(
            body=f"Confirmado por Claudio (mayorista, lista de control OK). Pago: {PAYMENTS[payment]}.")
        # v1.73 — la forma de pago queda en el pedido (sale en el detalle de pago).
        order.with_context(from_cristal_agent=True).write({'cristal_payment': payment})
        order.with_context(from_cristal_agent=True).action_confirm()
        _logger.info("✅ Claudio confirmó %s (%s, %s)", order.name, partner.name, payment)
        payment_detail = "\n".join(order._cristal_payment_detail())
        try:
            if config.internal_channel_id:
                config.internal_channel_id.sudo().with_context(from_cristal_agent=True).message_post(
                    body=(f"🛒 Claudio confirmó el pedido {order.name} de {partner.name} "
                          f"(mayorista): ${order.amount_untaxed:,.0f} sin IVA, pago "
                          f"{PAYMENTS[payment].lower()}, "
                          f"{'retira en planta' if pickup else 'envío a ' + (partner.street or '') + ', ' + (partner.city or '')}."
                          ).replace(',', '.'),
                    message_type='comment', subtype_xmlid='mail.mt_comment')
        except Exception:  # noqa: BLE001 — el aviso no frena la venta
            _logger.exception("No pude avisar en el canal interno la confirmación de %s", order.name)
        return {
            "ok": True, "confirmed": True, "order_name": order.name,
            "total": order.amount_total, "subtotal_sin_iva": order.amount_untaxed,
            "payment_detail": payment_detail,
            "message_for_bot": (
                f"Pedido {order.name} CONFIRMADO. Decile al cliente que quedó confirmado y, EN EL "
                f"MISMO MENSAJE, copiá TEXTUAL `payment_detail` (renglón por renglón, con el "
                f"TOTAL A PAGAR y la forma de pago): es lo que se le va a cobrar al entregar. "
                f"PROHIBIDO resumirlo, redondear, cambiar un monto o dar otro total"
                + ("; pasale además los datos para transferir TEXTUALES de la KB" if payment == 'transferencia' else '')
                + ". " + ("Retiro: decile que lo preparamos en el día, que el depósito le confirma por acá la hora en que queda listo y le avisamos cuando "
                           "esté listo para retirar en San Martín 2350 (no se arma en el "
                           "momento: que no pase antes del aviso; se prepara en el día) y que traiga sus bidones "
                           "vacíos con tapa." if pickup else
                           "Envío: el reparto en Río Cuarto es por la mañana y nunca los miércoles; "
                           "decile que le avisamos el día de entrega (no prometas día ni hora).")
                + " NO escales a Joaco por este pedido: ya está confirmado y avisado."),
        }
