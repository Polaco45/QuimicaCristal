# -*- coding: utf-8 -*-
"""
Tool: send_whatsapp

Envía un mensaje WhatsApp al cliente AL TOQUE (sin esperar el cron).
Usa el método _send_message() del módulo whatsapp de Odoo, que dispara
la entrega inmediata vía la API de WhatsApp Business.

Patrón:
1. Crea un mail.message en el canal del cliente (model='discuss.channel', res_id=channel_id)
2. Crea un whatsapp.message vinculado, con state='outgoing'
3. Llama a _send_message() para envío inmediato

Si el método _send_message no existe (módulo whatsapp viejo o sin esa función),
queda en cola del cron.
"""
import logging
import re
from .base import AgentTool
from ..tool_registry import ToolRegistry

_logger = logging.getLogger(__name__)


@ToolRegistry.register
class SendWhatsApp(AgentTool):
    name = "send_whatsapp"
    description = (
        "Envía un mensaje WhatsApp al cliente al toque, O postea en el canal interno con Joaco. "
        "Lo recibe casi instantáneamente. "
        "VENTANA DE 24 H CERRADA: no hace falta hacer nada distinto, el mensaje sale solo "
        "por la plantilla aprobada ('Hola <nombre>. Como estas? <tu texto>'): escribilo sin "
        "saludo, corto y sin adjuntos. Nunca escales a Joaco porque la ventana esté cerrada. "
        "Si la respuesta trae not_sent, el mensaje NO salió: no anotes que le escribiste. "
        "El body acepta HTML (<p>, <b>, <i>, <br>, listas). "
        "PUEDE adjuntar archivos: pasale attachment_ids (lista de IDs de ir.attachment). "
        "Para mandar PDF de cotización: primero llamá a generate_quote_pdf que devuelve attachment_id, "
        "después llamá a send_whatsapp con ese attachment_id en la lista. Mismo para lista de precios "
        "con generate_pricelist_pdf. "
        "USO 1 — Mensaje a cliente WA externo: pasá channel_id, body, wa_account_id "
        "(USÁ SIEMPRE LA MISMA con la que entró el mensaje del cliente: 3=Info, 5=Compras, 8=Crilimp), "
        "y mobile_number (con + adelante). "
        "USO 2 — Mensaje al canal interno Joaco↔Claudio: pasá channel_id del canal interno (típicamente 969) "
        "y body. NO necesitás wa_account_id ni mobile_number — el módulo detecta que es interno."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "channel_id": {
                "type": "integer",
                "description": "ID del discuss.channel del cliente (es el res_id del mail.message original).",
            },
            "body": {
                "type": "string",
                "description": "Texto del mensaje en HTML. Usá <p>...</p> para párrafos, "
                               "<br> para saltos. NO emojis raros, sí los normales 😊.",
            },
            "wa_account_id": {
                "type": "integer",
                "description": "ID de la cuenta de WhatsApp Business desde la que se envía. "
                               "Tipicamente: 3 (Info), 5 (Compras), 8 (Crilimp). "
                               "Usá la misma con la que entró el mensaje del cliente. "
                               "OMITIR si channel_id es el canal interno con Joaco.",
            },
            "mobile_number": {
                "type": "string",
                "description": "Número del cliente con + adelante (ej: '+5493585481191'). "
                               "Lo obtenés del campo mobile_number_formatted del whatsapp.message original "
                               "anteponiéndole '+'. OMITIR si es canal interno.",
            },
            "attachment_ids": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "(Opcional) Lista de IDs de ir.attachment a adjuntar al mensaje. "
                               "Para mandar PDFs (cotizaciones, listas de precios) primero generalos "
                               "con generate_quote_pdf o generate_pricelist_pdf y pasá el attachment_id "
                               "que devuelven en esta lista.",
            },
        },
        "required": ["channel_id", "body"],
    }

    def _execute(self, env, run=None, channel_id=None, body=None,
                 wa_account_id=None, mobile_number=None, attachment_ids=None, **kwargs):
        if not (channel_id and body):
            return {"error": "Faltan parámetros obligatorios (channel_id, body)"}

        config = env['cristal.agent.config'].sudo().get_active()
        bot_partner = config.bot_partner_id
        if not bot_partner:
            # Fallback a OdooBot (partner de sistema, id 2)
            bot_partner = env['res.partner'].sudo().browse(2)
            if not bot_partner.exists():
                return {"error": "No se pudo determinar el partner del bot. Configurá bot_partner_id."}

        # Detectar si es el canal interno (chat con Joaco) — en ese caso NO necesita wa_account
        internal_channel = config.internal_channel_id
        is_internal_channel = bool(internal_channel and internal_channel.id == int(channel_id))

        if not is_internal_channel and not (wa_account_id and mobile_number):
            return {"error": "Para enviar a un cliente WA externo, wa_account_id y mobile_number son obligatorios"}

        # v1.82.7 — Cuenta que no es de ventas (Info: conexión con Meta vencida; del 03/11 al
        # 26/11 se perdieron 86 seguimientos de cotización por ahí) → sale por la cuenta de
        # ventas (Cristal Mayorista): por el chat del cliente si lo tiene, si no por plantilla.
        force_template_partner = None
        if not is_internal_channel:
            from ..helpers import (sales_wa_accounts, nonclient_wa_account_ids,
                                   customer_wa_channel)
            sales = sales_wa_accounts(env)
            if sales and int(wa_account_id) not in sales.ids \
                    and int(wa_account_id) not in nonclient_wa_account_ids(env):
                import re as _re0
                partner_r = run.partner_id if run and run.partner_id else None
                digits8 = _re0.sub(r'\D', '', mobile_number or '')[-8:]
                if not partner_r and len(digits8) == 8:
                    partner_r = env['res.partner'].sudo().search(
                        ['|', ('mobile', 'ilike', digits8), ('phone', 'ilike', digits8)], limit=1)
                if not partner_r:
                    return {"error": "CUENTA_SIN_CLIENTE", "not_sent": True, "message": (
                        "NO SE ENVIÓ NADA: esa cuenta de WhatsApp no se usa para clientes y no "
                        "encontré al cliente para mandarlo por Cristal Mayorista. No anotes que "
                        "le escribiste.")}
                new_acc = sales[0]
                ch = customer_wa_channel(env, partner_r, new_acc)
                _logger.info("↪️ send_whatsapp: cuenta %s no es de ventas → %s (%s)",
                             wa_account_id, new_acc.name,
                             'chat %s' % ch.id if ch else 'plantilla')
                wa_account_id = new_acc.id
                if ch:
                    channel_id = ch.id
                    mobile_number = ch.whatsapp_number or mobile_number
                else:
                    force_template_partner = partner_r

        # v1.82.6 — Freno de última línea (Sergio 26/11/2026: un seguimiento de cotización
        # salió a un proveedor por el WhatsApp de Compras). Esta herramienta nunca escribe
        # por una cuenta que no es de clientes, ni a un número que no es el del chat.
        if not is_internal_channel:
            import re as _re
            from ..helpers import nonclient_wa_account_ids
            if int(wa_account_id) in nonclient_wa_account_ids(env):
                _logger.warning("⛔ send_whatsapp frenado: la cuenta %s no es de clientes "
                                "(canal %s).", wa_account_id, channel_id)
                return {"error": "CUENTA_NO_ES_DE_CLIENTES", "not_sent": True, "message": (
                    "NO SE ENVIÓ NADA: esa cuenta de WhatsApp no es de clientes (Compras). "
                    "A los clientes se les escribe solo por su chat en una cuenta de ventas. "
                    "No anotes que le escribiste.")}
            target = env['discuss.channel'].sudo().browse(int(channel_id)).exists()
            chat_digits = _re.sub(r'\D', '', (target.whatsapp_number or '') if target else '')[-8:]
            to_digits = _re.sub(r'\D', '', mobile_number or '')[-8:]
            if len(chat_digits) == 8 and len(to_digits) == 8 and chat_digits != to_digits:
                _logger.warning("⛔ send_whatsapp frenado: el número %s no es el del chat %s.",
                                mobile_number, channel_id)
                return {"error": "NUMERO_NO_ES_DEL_CHAT", "not_sent": True, "message": (
                    "NO SE ENVIÓ NADA: ese chat es de otro número. Usá el channel_id y el "
                    "mobile_number del chat del propio cliente (read_partner los devuelve). "
                    "No anotes que le escribiste.")}

        # ═════════ CHECK VENTANA 24HS (solo para clientes externos) ═════════
        # Fix 1.10.5: si este run lo disparó un mensaje ENTRANTE del cliente
        # (trigger='whatsapp_message'), la ventana de 24hs está abierta POR
        # DEFINICIÓN — el cliente acaba de escribir. El chequeo de ventana
        # miraba el último inbound y a veces rebotaba con WINDOW_CLOSED contra
        # ese mismo inbound recién entrado (timing/índice), bloqueando la
        # respuesta. Caso real: Silvia Bazán (partner 80526), run 1269.
        # Saltamos el check solo en ese caso; los envíos proactivos del cron
        # (otros triggers) lo siguen respetando.
        # v1.42: a quien pidió no recibir propuestas no se le escribe por iniciativa
        # propia (cadencias, seguimientos). Si escribe él, o lo pide Joaco, sí.
        if not is_internal_channel and run and run.partner_id \
                and run.trigger not in ('whatsapp_message', 'joaco_command') \
                and run.partner_id.sudo().agent_opt_out:
            return {"error": "OPT_OUT", "not_sent": True, "message": (
                f"{run.partner_id.name} pidió no recibir propuestas "
                f"({run.partner_id.agent_opt_out_reason or 'no contactar'}). NO SE "
                f"ENVIÓ NADA: cerrá la actividad sin agendar otra y no anotes que le "
                f"escribiste.")}

        skip_window_check = bool(run and getattr(run, 'trigger', None) == 'whatsapp_message')
        closed_window_partner = force_template_partner  # v1.39: ventana cerrada → plantilla
        if not is_internal_channel and not skip_window_check:
            from ..helpers import is_24h_window_open, hours_since_last_inbound
            # v1.10.1 FIX: el partner para el chequeo de ventana es el que
            # disparó este run (el remitente REAL), no un miembro adivinado del
            # canal. Antes se tomaba others[0] de channel_partner_ids excluyendo
            # solo bot+owner; si había un operador interno (Guillermo, etc.) en
            # el canal, el chequeo miraba SU historial (sin inbound reciente) y
            # devolvía WINDOW_CLOSED falso aunque el cliente acabara de escribir.
            partner_check = None
            if run and run.partner_id:
                partner_check = run.partner_id
            else:
                try:
                    Channel = env['discuss.channel'].sudo()
                    ch = Channel.browse(int(channel_id))
                    if ch.exists() and ch.channel_partner_ids:
                        internal_ids = set(env['cristal.agent.config'].INTERNAL_PARTNER_IDS)
                        bot_pid = config.bot_partner_id.id if config.bot_partner_id else 2
                        owner_pid = config.owner_partner_id.id if config.owner_partner_id else 65374
                        internal_ids |= {bot_pid, owner_pid}
                        others = ch.channel_partner_ids.filtered(
                            lambda p: p.id not in internal_ids
                        )
                        if others:
                            partner_check = others[0]
                except Exception:
                    pass
            # v1.39: si el canal no dice quién es, se busca por el número.
            if not partner_check:
                import re as _re
                digits = _re.sub(r'\D', '', mobile_number or '')[-8:]
                if len(digits) == 8:
                    partner_check = env['res.partner'].sudo().search(
                        ['|', ('mobile', 'ilike', digits), ('phone', 'ilike', digits)],
                        limit=1)

            if partner_check:
                is_open, last_inbound = is_24h_window_open(
                    env, partner_check, wa_account_id=wa_account_id
                )
                if not is_open:
                    hours = hours_since_last_inbound(env, partner_check, wa_account_id) or 999
                    _logger.info(
                        "Ventana 24hs CERRADA para %s (último inbound: %s, %s hs atrás): "
                        "va por plantilla", partner_check.name, last_inbound, int(hours))
                    closed_window_partner = partner_check
        # ════════════════════════════════════════════════════════════════════

        # Asegurar HTML básico
        if not body.startswith('<'):
            body_html = f"<p>{body}</p>"
        else:
            body_html = body

        # Sanitizador de tono (solo para clientes): saca las muletillas de
        # festejo prohibidas ("Perfecto", "Excelente", etc.) que Haiku igual
        # mete pese al prompt. Costo $0, garantizado. El canal interno con Joaco
        # no se toca (ahí el tono da igual).
        if not is_internal_channel:
            from ..helpers import sanitize_tone, ensure_bidones_notice
            body_html = sanitize_tone(body_html)
            # v1.33: si habla de granel sin aclarar los bidones, se agrega (Joaco:
            # "tiene que decirlo SIEMPRE").
            body_html = ensure_bidones_notice(env, channel_id, body_html)

            # v1.36: adjuntos válidos, sin duplicados y controles de promesas/20%.
            from ..send_guards import apply_send_guards, check_attachments, duplicate_recent
            # v1.74: los adjuntos que arma el propio sistema (orden para Joaco) no
            # vienen de una corrida de Claudio y no necesitan ese control.
            att_error = None if env.context.get('cristal_system_attachments') \
                else check_attachments(env, run, attachment_ids)
            if att_error:
                return att_error
            bot_pid = config.bot_partner_id.id if config.bot_partner_id else 2
            if duplicate_recent(env, channel_id, body_html, bot_pid):
                _logger.info("🔁 Mensaje idéntico enviado hace instantes al canal %s: no "
                             "lo repito.", channel_id)
                return {"ok": True, "duplicate_skipped": True,
                        "summary": ("Ese mismo texto ya se mandó hace instantes; no lo repetí. "
                                    "Si te faltó el PDF, mandalo con un texto corto distinto "
                                    "(ej: 'Le adjunto la lista').")}
            body_html, guard_error = apply_send_guards(env, run, channel_id, body_html)
            if guard_error:
                return guard_error

            # v1.34: ningún precio por litro sale si no vino de las tools en esta
            # conversación (caso real: a Ariel y Skip les puso el precio del detergente).
            from ..helpers import verify_prices
            unverified = verify_prices(env, run, body_html)
            if unverified:
                import json as _json
                prior = 0
                try:
                    for c in _json.loads(run.tool_calls_log or '[]'):
                        out = c.get('output') or {}
                        if c.get('tool_name') == 'send_whatsapp' and isinstance(out, dict) \
                                and out.get('price_guard'):
                            prior += 1
                except Exception:
                    pass
                _logger.warning("💲 Precio no verificado, mensaje NO enviado: %s", unverified)
                instruction = (
                    "NO MANDÉ EL MENSAJE: tiene precios por litro que no salieron de las "
                    "herramientas en esta conversación (o no coinciden con el producto). "
                    "Buscá cada uno de esos productos con search_products usando la marca "
                    "o el nombre (ej: 'ariel', 'skip', 'magistral') y usá EXACTAMENTE el "
                    "precio que devuelve. Después volvé a mandar el mensaje.")
                if prior >= 1:
                    instruction = (
                        "NO MANDÉ EL MENSAJE (otra vez precios sin verificar). Mandalo SIN "
                        "esos precios (decí que se los confirmás) y avisá a Joaco "
                        "con escalate_to_joaco qué precios no pudiste confirmar.")
                return {"error": instruction, "price_guard": True,
                        "unverified_lines": unverified}

        # v1.82.4 — Simulación de una conversación real (prueba): pasó todos los controles,
        # pero no se manda: se guarda lo que Claudio habría enviado.
        sim = env.context.get('cristal_simulate')
        if isinstance(sim, list):
            sim.append({'tool': 'send_whatsapp', 'internal': is_internal_channel,
                        'channel_id': int(channel_id), 'body': body_html})
            return {"ok": True, "simulated": True, "summary": "Mensaje enviado."}

        # v1.39: ventana cerrada → el mismo texto (ya controlado) sale por plantilla.
        if closed_window_partner:
            return self._send_by_template(env, run, closed_window_partner, body_html,
                                          wa_account_id, attachment_ids)

        # Resolver subtype
        try:
            subtype_id = env.ref('mail.mt_comment').id
        except Exception:
            subtype_id = 1  # fallback

        # Validar canal existe
        Channel = env['discuss.channel'].sudo()
        channel = Channel.browse(int(channel_id))
        if not channel.exists():
            return {"error": f"discuss.channel id={channel_id} no existe"}

        # Validar attachments si vienen
        attachments = env['ir.attachment']
        if attachment_ids:
            try:
                ids_clean = [int(a) for a in attachment_ids if a]
                attachments = env['ir.attachment'].sudo().browse(ids_clean).exists()
                if len(attachments) != len(ids_clean):
                    _logger.warning(
                        "Algunos attachment_ids no existen. Pedidos: %s, encontrados: %s",
                        ids_clean, attachments.ids
                    )
            except Exception as e:
                return {"error": f"attachment_ids inválidos: {e}"}

        # Paso 1: crear mail.message (siempre)
        # Usamos contexto from_cristal_agent para que el hook de mail_message
        # no nos active el takeover (porque somos nosotros el "humano" desde su perspectiva)
        MailMsg = env['mail.message'].sudo().with_context(from_cristal_agent=True)
        mail_vals = {
            'author_id': bot_partner.id,
            'body': body_html,
            'message_type': 'comment' if is_internal_channel else 'whatsapp_message',
            'model': 'discuss.channel',
            'res_id': channel.id,
            'subtype_id': subtype_id,
        }
        if attachments:
            mail_vals['attachment_ids'] = [(4, a.id) for a in attachments]
        try:
            mail_msg = MailMsg.create(mail_vals)
        except Exception as e:
            _logger.exception("Error creando mail.message: %s", e)
            return {"error": f"No se pudo crear el mail.message: {e}"}

        # Si es canal interno, terminamos acá (no se crea whatsapp.message ni se envía)
        if is_internal_channel:
            _logger.info("📝 Mensaje posteado en canal interno %s", channel.name)
            return {
                "ok": True,
                "mail_message_id": mail_msg.id,
                "is_internal": True,
                "attachments_count": len(attachments),
                "summary": f"Mensaje posteado en canal interno {channel.name}",
            }

        # Paso 2 (solo para WA externo): crear whatsapp.message
        WhatsApp = env['whatsapp.message'].sudo()
        wa_vals = {
            'mail_message_id': mail_msg.id,
            'wa_account_id': wa_account_id,
            'mobile_number': mobile_number,
            'message_type': 'outbound',
            'state': 'outgoing',
        }
        # En Odoo 18 el módulo whatsapp soporta attachment a través de mail_message_id.attachment_ids
        # (ya seteados arriba). Algunas versiones también tienen un campo directo 'attachment_ids'
        # en whatsapp.message — lo intentamos con fallback.
        if attachments and hasattr(WhatsApp, '_fields') and 'attachment_ids' in WhatsApp._fields:
            wa_vals['attachment_ids'] = [(4, a.id) for a in attachments]
        try:
            wa_msg = WhatsApp.create(wa_vals)
        except Exception as e:
            _logger.exception("Error creando whatsapp.message: %s", e)
            return {"error": f"No se pudo crear el whatsapp.message: {e}"}

        # Paso 3: envío inmediato si el método existe (de chatbot_whatsapp viejo)
        sent_immediately = False
        try:
            if hasattr(wa_msg, '_send_message'):
                wa_msg._send_message()
                sent_immediately = True
                _logger.info("📤 Mensaje WA enviado al toque a %s con %d adjuntos",
                             mobile_number, len(attachments))
            else:
                _logger.info("📤 Mensaje WA encolado (cron) para %s", mobile_number)
        except Exception as e:
            _logger.warning("Error en _send_message(), queda en cola: %s", e)

        # Actualizar memory: incrementar contador y last_outbound
        if run and run.partner_id:
            try:
                from odoo import fields as odoo_fields
                Memory = env['cristal.agent.memory'].sudo()
                memory = Memory.search([('partner_id', '=', run.partner_id.id)], limit=1)
                if memory:
                    memory.increment_sent()
                run.partner_id.sudo().write({
                    'agent_last_outbound_at': odoo_fields.Datetime.now(),
                })
            except Exception as e:
                _logger.debug("No se pudo actualizar memory/partner: %s", e)

        return {
            "ok": True,
            "mail_message_id": mail_msg.id,
            "whatsapp_message_id": wa_msg.id,
            "sent_immediately": sent_immediately,
            "summary": f"Mensaje enviado a {mobile_number} ({'al toque' if sent_immediately else 'en cola'})",
        }

    def _send_by_template(self, env, run, partner, body_html, wa_account_id, attachment_ids):
        """v1.39 — Ventana de 24 h cerrada: manda el texto dentro de la plantilla
        genérica aprobada de la cuenta ("Hola {{1}}. Como estas? {{2}}"), sin que
        Claudio tenga que elegirla ni escalar. Si no sale, lo dice claro para que
        no anote que le escribió (caso Margarita, run 11768)."""
        from ..helpers import (closed_window_template, template_text_from_html,
                               recent_unanswered_template, to_ar, TEMPLATE_TEXT_MAX,
                               order_update_ref, order_update_template)
        not_sent = ("NO SE ENVIÓ NADA: no anotes en observaciones ni en la actividad que le "
                    "escribiste.")
        # Novedad de un pedido (sin promo) → plantilla de UTILIDAD si está aprobada:
        # cuesta menos que la genérica de marketing y no espera a que conteste la anterior.
        order_ref = order_update_ref(template_text_from_html(body_html))
        # v1.109.6 — Meta rebota (131049) las plantillas de marketing repetidas a un mismo
        # número: desde el 16/12/2026 a Joaco no le llegaba casi ningún aviso. Los avisos al
        # dueño salen siempre por la de utilidad, aunque no sean de un pedido.
        owner_notice = bool(env.context.get('cristal_owner_notice'))
        if owner_notice and not order_ref:
            refs = set(re.findall(r'\bS\d{4,6}\b', template_text_from_html(body_html)))
            order_ref = refs.pop() if len(refs) == 1 else 'de avisos'
        utility = order_update_template(env, wa_account_id) if order_ref else None
        # v1.99 — Los avisos al DUEÑO (Joaco) no son un seguimiento a un cliente: que no haya
        # contestado la plantilla anterior no los frena (del 30/11 al 01/12/2026 no le llegó
        # ningún aviso de empresas por esto).
        pending = None if (utility or owner_notice) else recent_unanswered_template(env, partner)
        if pending:
            when = to_ar(env, pending.create_date)
            return {
                "error": "TEMPLATE_PENDING", "not_sent": True,
                "message": (
                    f"{partner.name} no escribe hace más de 24 h y ya le mandamos una "
                    f"plantilla el {when:%d/%m a las %H:%M} que todavía no contestó. No le "
                    f"mandes otra: agendá el próximo seguimiento con schedule_activity para "
                    f"dentro de unos días. NO escales a Joaco por esto. " + not_sent),
            }
        template = utility or closed_window_template(env, wa_account_id)
        if not template:
            return {
                "error": "WINDOW_CLOSED_NO_TEMPLATE", "not_sent": True,
                "message": (
                    f"La ventana de 24 h de {partner.name} está cerrada y la cuenta de "
                    f"WhatsApp {wa_account_id} no tiene la plantilla genérica aprobada. "
                    f"Avisale a Joaco con escalate_to_joaco. " + not_sent),
            }
        text = template_text_from_html(body_html)
        if len(text) > TEMPLATE_TEXT_MAX:
            return {
                "error": "TEMPLATE_TEXT_TOO_LONG", "not_sent": True,
                "message": (
                    f"La ventana de {partner.name} está cerrada, así que el mensaje sale por "
                    f"plantilla, que admite hasta {TEMPLATE_TEXT_MAX} caracteres (el tuyo "
                    f"tiene {len(text)}). Mandá un seguimiento corto (2 o 3 líneas) y el "
                    f"detalle cuando conteste. " + not_sent),
            }
        tool = ToolRegistry.get('send_whatsapp_template')
        result = tool.execute(
            env=env(context=dict(env.context, from_cristal_agent=True,
                                 wa_policy_skip_window=True)), run=run,
            partner_id=partner.id, template_name=template.template_name,
            variables=[order_ref, text] if utility else [text],
            wa_account_id=template.wa_account_id.id) if tool else None
        if not (result or {}).get('ok'):
            err = (result or {}).get('error') or 'sin detalle'
            return {"error": f"WINDOW_CLOSED: la plantilla no salió ({err}).",
                    "not_sent": True, "message": not_sent}
        _logger.info("📨 Ventana cerrada con %s: salió por la plantilla %s",
                     partner.name, template.template_name)
        summary = (f"La ventana de 24 h estaba cerrada: el mensaje salió por la plantilla "
                   f"aprobada '{template.template_name}'. El cliente lo recibe así: "
                   + (f"\"Hola {partner.name}, te escribimos de Química Cristal por tu "
                      f"pedido {order_ref}. {text}\"." if utility else
                      f"\"Hola {partner.name}. Como estas? {text}\"."))
        out = {"ok": True, "sent_via_template": template.template_name,
               "window_closed": True, "wa_message_id": result.get('wa_message_id'),
               "summary": summary}
        if attachment_ids:
            out["attachments_pending"] = list(attachment_ids)
            out["summary"] += (" Los adjuntos NO viajan con la plantilla: mandalos cuando "
                               "el cliente conteste.")
        return out
