# -*- coding: utf-8 -*-
"""
Hook en whatsapp.message.

Cuando llega un mensaje WhatsApp entrante (state='received' o 'inbound'),
este hook lo intercepta y dispara el agente Claudio.

Reusa la lógica de búsqueda de partner por phone_sanitized del módulo viejo
chatbot_whatsapp (agradecimientos a Felipe Martínez por esa lógica).
"""
import logging
import re
from datetime import datetime, timedelta
from odoo import models, api, fields

_logger = logging.getLogger(__name__)

HTML_TAGS = re.compile(r"<[^>]+>")


def _clean_html(text):
    """Limpia HTML del texto."""
    if not text:
        return ""
    return re.sub(HTML_TAGS, "", text).strip()


def _sanitize_phone(phone):
    """Normaliza un teléfono al formato +E164 (solo dígitos con + adelante)."""
    if not phone:
        return ''
    return '+' + re.sub(r'\D', '', phone)


def _get_local_number(phone):
    """Devuelve el número local sin código país ni '9' argentino."""
    sanitized = re.sub(r'\D', '', phone or '')
    if sanitized.startswith('549'):
        return sanitized[3:]
    if sanitized.startswith('54'):
        return sanitized[2:]
    return sanitized


class WhatsAppMessage(models.Model):
    _inherit = 'whatsapp.message'

    cristal_owner_pending = fields.Boolean(
        "Indicación de Joaco pendiente", default=False, index=True, copy=False,
        help="Respuesta libre de Joaco por WhatsApp sobre un pedido, esperando que Claudio "
             "la atienda (cron).")

    cristal_client_owner_pending = fields.Boolean(
        "Respuesta de Joaco a un borrador de empresas pendiente", default=False, index=True,
        copy=False,
        help="v1.83.1 — Joaco contestó por WhatsApp sobre un borrador del WhatsApp de "
             "empresas; lo interpreta y lo atiende el cron.")

    cristal_staff_pending = fields.Boolean(
        "Respuesta del depósito pendiente", default=False, index=True, copy=False,
        help="v1.81 — Guillermo contestó por WhatsApp sobre un pedido para retirar; lo "
             "procesa el cron (hora en que queda listo / listo).")

    @api.model
    def cron_pickup_staff_replies(self):
        """v1.81 — Respuestas del depósito sobre pedidos para retirar (una por vez,
        desmarcando antes para no repetir si algo falla)."""
        from ..services.pickup_staff import handle_staff_reply
        for msg in self.sudo().search([('cristal_staff_pending', '=', True)], order='id', limit=10):
            msg.cristal_staff_pending = False
            self.env.cr.commit()
            try:
                done = handle_staff_reply(self.env, _clean_html(msg.body or ""))
                _logger.info("📦 Respuesta del depósito (wa.msg %s): %s", msg.id, done)
                self.env.cr.commit()
            except Exception as e:  # noqa: BLE001
                self.env.cr.rollback()
                _logger.exception("Respuesta del depósito (wa.msg %s) falló: %s", msg.id, e)

    @api.model
    def cron_owner_instructions(self):
        """v1.72.3 — Atiende las indicaciones de Joaco por WhatsApp sobre pedidos que se le
        pidió confirmar. Una por vez, desmarcando antes para no repetir si algo falla."""
        from ..services.claude_client import dispatch_agent_for_owner_whatsapp
        from ..services.owner_confirm import pending_order_for_reply, _send_to_owner
        for msg in self.sudo().search([('cristal_owner_pending', '=', True)], order='id', limit=5):
            msg.cristal_owner_pending = False
            self.env.cr.commit()
            text = _clean_html(msg.body or "")
            order, failed = self.env['sale.order'], ''
            try:
                # v1.72.5 — el pedido pudo confirmarse mientras el mensaje esperaba: se busca
                # igual (open_only=False) y a Claudio se le dice en qué estado está.
                order = pending_order_for_reply(self.env, text, at=msg.create_date,
                                                open_only=False)
                if not order:
                    failed = "no pude saber de qué pedido me hablás"
                elif dispatch_agent_for_owner_whatsapp(self.env, msg, text, order=order) is None:
                    failed = f"algo falló al ocuparme de {order.name}"
                self.env.cr.commit()
            except Exception as e:  # noqa: BLE001
                self.env.cr.rollback()
                failed = f"algo falló al ocuparme de {order.name if order else 'tu indicación'}"
                _logger.exception("Indicación de Joaco (wa.msg %s) falló: %s", msg.id, e)
            if failed:
                # v1.72.5 — nunca en silencio: Joaco se entera de que su indicación no se hizo.
                try:
                    config = self.env['cristal.agent.config'].sudo().get_active()
                    _send_to_owner(self.env, config,
                                   f"Recibí tu mensaje pero {failed}. Mandámelo de nuevo con el "
                                   f"número de pedido adelante, o hacelo desde Odoo.")
                    self.env.cr.commit()
                except Exception as e:  # noqa: BLE001
                    self.env.cr.rollback()
                    _logger.exception("No pude avisarle a Joaco del fallo: %s", e)

    @api.model_create_multi
    def create(self, vals_list):
        """
        Override de create. Si es un mensaje entrante, dispara el agente
        DESPUÉS de que el registro fue creado normalmente.
        """
        records = super().create(vals_list)

        # Solo procesar entrantes
        for record in records:
            try:
                self._maybe_trigger_agent(record)
            except Exception as e:
                _logger.exception("Error disparando agente para wa.msg %s: %s", record.id, e)
                # NO propagamos la excepción para no romper la recepción del mensaje

        return records

    def _maybe_trigger_agent(self, wa_message):
        """Decide si dispara el agente para este mensaje y, si sí, lo dispara."""
        # 1) Solo entrantes
        if wa_message.state not in ('received', 'inbound'):
            return

        # 2) Tiene contenido?
        plain_body = _clean_html(wa_message.body or "")
        phone_raw = wa_message.mobile_number or getattr(wa_message, 'phone', '') or ""
        if not phone_raw:
            return

        # 3) Está habilitado el agente?
        config = self.env['cristal.agent.config'].sudo().get_active()

        # 2.9) v1.77 — Cuenta de Compras en modo consulta: nada de lo que entra por ese
        # número pasa por el agente de ventas. Se arma un borrador y decide Sergio.
        from ..services import purchase_consult as pc
        if pc.is_purchase_message(config, wa_message):
            try:
                self._purchase_consult_inbound(config, wa_message, plain_body, phone_raw)
            except Exception as e:  # noqa: BLE001
                _logger.exception("Compras consulta: falló el mensaje %s: %s", wa_message.id, e)
            return

        # 2.92) v1.83 — WhatsApp de empresas en modo borrador: lo que entra por esa cuenta
        # tampoco pasa por el agente de ventas. Se arma un borrador y decide Joaco.
        from ..services import client_consult as cc
        if cc.is_client_message(config, wa_message):
            try:
                # savepoint: si algo falla acá, la recepción del mensaje no se pierde.
                with self.env.cr.savepoint():
                    # v1.86 — con los saltos de línea: un pedido es una lista de renglones.
                    self._client_consult_inbound(
                        config, wa_message,
                        cc.pc.plain(wa_message.body or '') or plain_body, phone_raw)
            except Exception as e:  # noqa: BLE001
                _logger.exception("Borradores de empresas: falló el mensaje %s: %s",
                                  wa_message.id, e)
            return

        # 2.95) v1.81 — ¿Es el DEPÓSITO (Guillermo) contestando a qué hora queda listo un
        # pedido para retirar? No es un cliente: nunca pasa por el agente de ventas.
        try:
            from ..services import pickup_staff as ps
            if ps.is_staff_number(self.env, phone_raw):
                acc = ps._account(self.env)
                if not acc or wa_message.wa_account_id == acc:
                    if plain_body:
                        wa_message.sudo().write({'cristal_staff_pending': True})
                        cron = self.env.ref('cristal_agent.cron_pickup_staff_replies',
                                            raise_if_not_found=False)
                        if cron:
                            cron.sudo()._trigger()
                    _logger.info("📦 Mensaje del depósito por WhatsApp: en cola (retiros).")
                    return
        except Exception as e:  # noqa: BLE001
            _logger.exception("Mensaje del depósito por WhatsApp falló: %s", e)

        if not config.enabled:
            _logger.info("⏸️  Agente deshabilitado (config). Ignorando mensaje %s.", wa_message.id)
            return

        # 3.05) v1.22 — ¿Es JOACO (operador) escribiéndole por WhatsApp?
        # Su número NO es un cliente: sus mensajes son órdenes del operador. Lo
        # mandamos al flujo interno (el bot le obedece y le responde por WA), y
        # NUNCA lo tratamos como cliente al que venderle.
        try:
            owner_digits = config.get_owner_whatsapp_digits()
        except Exception:
            owner_digits = ''
        if owner_digits and owner_digits in re.sub(r'\D', '', phone_raw or ''):
            # v1.31 — El chat con Joaco por WhatsApp se ELIMINÓ (pedido de Joaco:
            # "no sirve"). Sus mensajes por WhatsApp ya NO disparan al bot; para
            # darle órdenes o preguntarle algo a Claudio, Joaco usa el CANAL
            # INTERNO de Odoo. Igual NUNCA se lo trata como cliente.
            # v1.107 — ¿contesta la propuesta de oferta semanal? ("OK OFERTA" / "NO OFERTA")
            try:
                with self.env.cr.savepoint():
                    if self.env["cristal.agent.offer"].sudo().handle_owner_weekly_reply(plain_body):
                        _logger.info("🧑‍💼 Joaco respondió la oferta semanal por WhatsApp.")
                        return
            except Exception as e:  # noqa: BLE001
                _logger.exception("Respuesta de Joaco a la oferta semanal falló: %s", e)
            # v1.83 — ¿está contestando un borrador del WhatsApp de empresas? ("dale", "no"
            # o una corrección, citando el aviso o con el código B123).
            try:
                taken = False
                if cc.is_enabled(config):
                    with self.env.cr.savepoint():
                        taken = cc.handle_owner_message(
                            self.env, config, wa_message, plain_body)
                if taken:
                    _logger.info("🧑‍💼 Joaco respondió un borrador de empresas por WhatsApp.")
                    return
            except Exception as e:  # noqa: BLE001
                _logger.exception("Respuesta de Joaco a un borrador de empresas falló: %s", e)
            # v1.67 — excepción: la confirmación de pedidos (Joaco 12/11/2026: "que me
            # escriba por WhatsApp para confirmar pedidos"). "OK S07123" / "NO S07123".
            try:
                from ..services.owner_confirm import handle_owner_reply
                if handle_owner_reply(self.env, plain_body):
                    _logger.info("🧑‍💼 Joaco respondió una confirmación de pedido por WhatsApp.")
                    return
            except Exception as e:  # noqa: BLE001
                _logger.exception("Confirmación de Joaco por WhatsApp falló: %s", e)
            # v1.72.3 — respuesta LIBRE sobre un pedido que se le pidió confirmar
            # ("modifiqué la cotización, mandásela corregida"): Claudio la atiende como
            # orden del operador. Se encola: la llamada a Claude no corre en el webhook.
            try:
                from ..services.owner_confirm import (
                    pending_order_for_reply, ask_owner_which_order)
                if plain_body and not pending_order_for_reply(self.env, plain_body):
                    # Varios pedidos esperando y no nombró ninguno: se le pregunta cuál.
                    if ask_owner_which_order(self.env):
                        return
                elif plain_body:
                    wa_message.sudo().write({'cristal_owner_pending': True})
                    cron = self.env.ref('cristal_agent.cron_owner_instructions',
                                        raise_if_not_found=False)
                    if cron:
                        cron.sudo()._trigger()
                    _logger.info("🧑‍💼 Indicación de Joaco por WhatsApp sobre un pedido: en cola.")
                    return
            except Exception as e:  # noqa: BLE001
                _logger.exception("Indicación de Joaco por WhatsApp falló: %s", e)
            _logger.info("🧑‍💼 Mensaje de Joaco por WhatsApp IGNORADO (el chat con "
                         "Joaco es solo por el canal interno de Odoo).")
            return

        # 3.1) v1.13/v1.14 — ¿Es una nota de voz? (sin texto pero con audio adjunto).
        # La API de Claude no entiende audio. ⚠️ NO transcribimos acá: la llamada
        # HTTP a OpenAI NUNCA debe correr dentro del webhook (bloquearía la
        # respuesta a Meta y puede tumbar la entrega de mensajes). Solo MARCAMOS el
        # audio; lo transcribe el cron, fuera del webhook (v1.14). Si la
        # transcripción está apagada o sin key, avisamos a Joaco y cortamos.
        audio_att = None
        if not plain_body:
            candidate = self._get_audio_attachment(wa_message)
            if candidate:
                ConfigModel = self.env['cristal.agent.config'].sudo()
                if config.enable_audio_transcription and ConfigModel.get_openai_key():
                    audio_att = candidate
                else:
                    self._notify_joaco_audio(
                        wa_message, "Transcripción de audio desactivada o sin API key")
                    return

        # 2.a) v1.43 — Foto o PDF sin texto (ej. una lista escrita a mano): antes se
        # descartaba y el cliente quedaba sin respuesta. Ahora entra como mensaje y
        # la imagen/PDF le llega a Claudio adjunta (ver dispatch_agent_for_message).
        if not plain_body and not audio_att and wa_message.mail_message_id:
            mimes = [a.mimetype or '' for a in wa_message.mail_message_id.attachment_ids]
            if any(m == 'application/pdf' for m in mimes):
                plain_body = "[El cliente mandó un PDF, sin texto]"
            elif any(m.startswith('image/') for m in mimes):
                plain_body = "[El cliente mandó una foto, sin texto]"

        # 2.b) Sin texto ni audio → nada que procesar
        if not plain_body and not audio_att:
            return

        # 3.5) ¿Esta cuenta WA está en la lista de cuentas permitidas?
        # Si restricted_wa_account_ids tiene cuentas, solo procesamos esas.
        # Si está vacío, procesamos todas (compatibilidad hacia atrás).
        allowed_accounts = config.restricted_wa_account_ids if hasattr(config, 'restricted_wa_account_ids') else None
        if allowed_accounts and wa_message.wa_account_id:
            if wa_message.wa_account_id.id not in allowed_accounts.ids:
                _logger.info(
                    "⏭️  Mensaje %s ignorado: cuenta WA '%s' (id=%s) no está en cuentas permitidas %s",
                    wa_message.id, wa_message.wa_account_id.name,
                    wa_message.wa_account_id.id, allowed_accounts.ids
                )
                return

        # 4) Buscar / crear partner
        partner = self._find_or_create_partner(phone_raw)
        if not partner:
            _logger.warning("No se pudo identificar partner para mensaje %s", wa_message.id)
            return

        # 4.5) v1.23 — Ponerle NOMBRE al chat de WhatsApp (no el número).
        # Odoo crea el canal con el número como nombre, pero el nombre real del
        # contacto (perfil de WhatsApp) ya está en whatsapp_partner_id. Lo
        # copiamos al nombre del canal para que Joaco lo identifique de un vistazo.
        try:
            self._sync_whatsapp_channel_name(wa_message)
        except Exception as e:
            _logger.warning("No se pudo renombrar el canal de WhatsApp: %s", e)

        # 5) Obtener / crear memoria
        Memory = self.env['cristal.agent.memory'].sudo()
        memory = Memory.get_or_create(partner)
        memory.increment_received()

        # 5.4) v1.81.3 — "No me manden promociones" / "no quiero que me envíes nada más":
        # se marca No contactar ACÁ, sin depender de que el modelo llame a mark_opt_out
        # (25-26/11: Claudio contestaba "listo, no te mandamos más" y no lo marcaba).
        # Claudio igual responde (se despide en una línea).
        try:
            from ..services.helpers import detect_opt_out_request
            if plain_body and not partner.agent_opt_out and detect_opt_out_request(plain_body):
                partner.set_agent_opt_out(
                    'pidió que no le escriban más ("%s")' % plain_body.strip()[:150])
                _logger.info("⛔ %s marcado No contactar por su mensaje: %s",
                             partner.name, plain_body[:80])
        except Exception as e:  # noqa: BLE001
            _logger.warning("No se pudo marcar No contactar a %s: %s", partner.name, e)

        # 5.5) v1.70 — La respuesta a la encuesta se registra SIEMPRE, antes de cualquier
        # corte (takeover, bypass): hasta el 12/11 no había quedado guardada ninguna.
        try:
            if hasattr(partner, 'agent_capture_survey'):
                partner.agent_capture_survey(plain_body, when=wa_message.create_date)
        except Exception as e:  # noqa: BLE001
            _logger.warning("No se pudo registrar la encuesta de %s: %s", partner.name, e)

        # 5.6) v1.82 — Cupones de eventos (HISPANO15 / OUTLON15): registro por código del
        # contacto (etiqueta, lead, lista), bajas y respuesta post-compra. Sin IA ni envíos.
        try:
            with self.env.cr.savepoint():
                self.env['cristal.agent.event.contact'].sudo().capture_inbound(
                    partner, plain_body, when=wa_message.create_date)
        except Exception as e:  # noqa: BLE001
            _logger.exception("Cupón de evento: no se pudo registrar a %s: %s", partner.name, e)

        # 6) Takeover humano activo? Bot pausado?
        if memory.is_takeover_active():
            # v1.60.1 — Si lo único que "intervino" fue una PLANTILLA mandada por campaña
            # (ej. "Hola X. Como estas? Hoy martes cerramos el camión…" con el usuario de
            # Joaco), no es una persona atendiendo: el cliente que responde tiene que tener
            # respuesta YA. Antes quedaba 12 h sin Claudio (Elisa, Claudia, Mónica: 37 de 92
            # respuestas a campañas sin contestar entre el 20/10 y el 05/11).
            if self._takeover_only_templates(memory, wa_message, config):
                memory.deactivate_takeover()
                _logger.info("📣 Takeover por plantilla de campaña liberado para %s: responde Claudio.",
                             partner.name)
            else:
                _logger.info("🤫 Takeover activo para %s. Bot ignora el mensaje.", partner.name)
                return

        # 6.5) v1.9.0 — Detectar client_type y aplicar bypass institucional
        #
        # v1.9.10 FIX CRÍTICO: el wa_account_id del mensaje ENTRANTE manda
        # SIEMPRE. Antes la memoria histórica pisaba la detección, lo que
        # causaba el loop circular: cliente escribía primero a Crilimp →
        # memory.client_type='mayorista' → después escribía a Compras pero
        # el bot lo seguía tratando como mayorista → derivaba al canal donde
        # ya estaba.
        wa_account_id = wa_message.wa_account_id.id if wa_message.wa_account_id else None

        if wa_account_id:
            # Hay cuenta WA: la cuenta es autoridad sobre la memoria
            detected = config.detect_client_type(wa_account_id=wa_account_id, partner=partner)
            if detected != 'unknown':
                client_type = detected
                # Si la memoria histórica difiere, la actualizamos para reflejar
                # el canal actual del cliente (puede haber cambiado de canal).
                if memory.client_type != client_type:
                    old = memory.client_type
                    memory.sudo().write({'client_type': client_type})
                    _logger.info(
                        "🔄 client_type actualizado por wa_account: %s → %s "
                        "(partner=%s, wa_account=%s)",
                        old or '(none)', client_type, partner.name, wa_account_id
                    )
            else:
                # wa_account no resuelve (no está en la lista conocida) → fallback memoria
                client_type = memory.client_type or 'unknown'
        else:
            # Sin wa_account_id (cron, trigger manual): usar memoria como fallback
            client_type = memory.client_type or config.detect_client_type(partner=partner)

        _logger.info("🏷️  Client type para este mensaje: %s (wa_account=%s, partner=%s)",
                     client_type, wa_account_id, partner.name)

        # BYPASS: solo aplica a institucional. Para mayorista NUNCA hay bypass.
        should_bypass, bypass_reason = config.should_bypass_qualification(
            client_type=client_type,
            partner=partner,
            memory=memory,
        )
        if should_bypass:
            _logger.info(
                "🚦 Bypass institucional para %s — motivo: %s",
                partner.name, bypass_reason
            )
            # Activamos takeover indefinido y notificamos a Joaco
            memory.activate_takeover(reason=bypass_reason, duration_hours=0)
            self._notify_joaco_institutional_bypass(wa_message, partner, bypass_reason, plain_body)
            return

        # 6.9) v1.52 — Origen del contacto (código del anuncio o frase prellenada).
        # Solo la primera vez; el primer mensaje sin anuncio conocido queda ORGANICO.
        try:
            partner.agent_capture_origin(
                plain_body, first_message=(memory.total_messages_received or 0) <= 1,
                when=wa_message.create_date)
        except Exception as e:
            _logger.warning("No se pudo captar el origen de %s: %s", partner.name, e)
        # v1.57 — Respuesta a la encuesta post-compra (botón o texto corto).
        try:
            if hasattr(partner, 'agent_capture_survey'):
                partner.agent_capture_survey(plain_body, when=wa_message.create_date)
        except Exception as e:  # noqa: BLE001
            _logger.warning("No se pudo registrar la encuesta de %s: %s", partner.name, e)

        # 7) Actualizar timestamp de último inbound
        partner.sudo().write({'agent_last_inbound_at': fields.Datetime.now()})

        # 8) Disparar el agente — con DEBOUNCE (v1.11.0).
        # Antes se disparaba un run completo por CADA mensaje entrante, de forma
        # sincrónica dentro del create(). Cuando el cliente mandaba una ráfaga
        # (típico: 5-9 mensajes en pocos minutos durante la calificación) eso
        # generaba 5-9 runs caros y 5-9 burbujas de respuesta. Ahora juntamos la
        # ráfaga: encolamos el texto y procesamos todo en UN run tras N segundos
        # de silencio. Resultado: menos costo + respuesta más completa y menos
        # "manda muchos mensajes".
        debounce = config.debounce_seconds or 0

        # v1.14 — Las notas de voz SIEMPRE van por la cola asíncrona, sin importar
        # el debounce: la transcripción (OpenAI) corre en el cron, jamás dentro del
        # webhook. Así el webhook responde al instante y no se puede volver a colgar.
        if audio_att:
            _logger.info("🎙️ Encolando nota de voz de %s para transcribir (async).",
                         partner.name)
            memory.enqueue_pending_audio(audio_att.id, wa_message=wa_message)
            self._schedule_debounce_cron(config)
            return

        if debounce <= 0:
            _logger.info("🚀 Disparando agente (sin debounce) para %s: %r",
                         partner.name, plain_body[:120])
            from ..services.claude_client import dispatch_agent_for_message
            dispatch_agent_for_message(self.env, wa_message, partner, memory, plain_body)
            return

        _logger.info("⏳ Encolando mensaje de %s (debounce %ss): %r",
                     partner.name, debounce, plain_body[:80])
        memory.enqueue_pending(plain_body, wa_message=wa_message)
        self._schedule_debounce_cron(config)

    def _client_consult_inbound(self, config, wa_message, plain_body, phone_raw):
        """v1.83 — Entrante en el WhatsApp de empresas: de Joaco desde su personal (respuesta
        a un borrador) o de un cliente (se suma a la consulta en curso)."""
        from ..services import client_consult as cc
        from ..services import purchase_consult as pc
        Draft = self.env['cristal.agent.client.draft'].sudo()
        if pc.same_number(phone_raw, cc.owner_number(config)):
            cc.handle_owner_message(self.env, config, wa_message, plain_body)
            return
        # v1.109.3 — Pausa sin vencimiento («/off», o puesta a mano): el 1199 tampoco le
        # contesta (Joaco, 17/12: Matías Birolo). La pausa de 12 h que deja un mensaje a mano
        # no frena al 1199: ahí Joaco escribe y el borrador sigue.
        mm = wa_message.mail_message_id
        channel = self.env['discuss.channel'].sudo().browse(
            mm.res_id if (mm and mm.model == 'discuss.channel') else 0).exists()
        client = channel.whatsapp_partner_id if channel else False
        if client:
            mem = self.env['cristal.agent.memory'].sudo().search(
                [('partner_id', '=', client.id)], limit=1)
            if mem and mem.human_takeover and not mem.takeover_until:
                _logger.info("Empresas: %s tiene el agente apagado, no se arma borrador",
                             client.name)
                return
        text = plain_body
        audio = self._get_audio_attachment(wa_message) if not text else False
        if audio:
            # Se transcribe en el cron, nunca dentro del webhook.
            Draft.enqueue_inbound(config, wa_message, '', audio=audio)
            return
        # v1.93 — Las fotos y los PDF (planillas de pedido, listas, comprobantes) se guardan
        # en el borrador: el modelo los lee al armarlo, ya no quedan en «mirala en el chat».
        images = self.env['ir.attachment'].sudo()
        if wa_message.mail_message_id:
            atts = wa_message.mail_message_id.sudo().attachment_ids
            mimes = [m for m in ((a.mimetype or '').lower() for a in atts)
                     if m != 'image/webp']      # los stickers no son fotos
            images = atts.filtered(lambda a: ((a.mimetype or '').lower().startswith('image/')
                                              and (a.mimetype or '').lower() != 'image/webp')
                                   or (a.mimetype or '').lower() == 'application/pdf')
            mark = ''
            if any(m == 'application/pdf' for m in mimes):
                mark = "[mandó un PDF]"
            elif any(m.startswith('image/') for m in mimes):
                mark = "[mandó una foto]"
            elif mimes and not text:
                mark = "[mandó un archivo: miralo en el chat]"
            if mark:
                text = (mark + ' ' + (text or '')).strip()
        if not text:
            return
        Draft.enqueue_inbound(config, wa_message, text, images=images or None)

    def _purchase_consult_inbound(self, config, wa_message, plain_body, phone_raw):
        """v1.77 — Entrante en la cuenta de Compras: de Sergio (respuesta a un borrador) o
        de un proveedor (se suma a la consulta en curso)."""
        from ..services import purchase_consult as pc
        if pc.same_number(phone_raw, pc.owner_number(config)):
            pc.handle_owner_message(self.env, config, wa_message, plain_body)
            return
        text = plain_body
        audio = self._get_audio_attachment(wa_message) if not text else False
        if audio:
            # Se transcribe en el cron, nunca dentro del webhook.
            self.env['cristal.agent.supplier.draft'].sudo().enqueue_inbound(
                config, wa_message, '', audio=audio)
            return
        if not text and wa_message.mail_message_id:
            mimes = [(a.mimetype or '').lower()
                     for a in wa_message.mail_message_id.attachment_ids]
            if any(m == 'application/pdf' for m in mimes):
                text = "[mandó un PDF]"
            elif any(m.startswith('image/') for m in mimes):
                text = "[mandó una foto]"
            elif mimes:
                text = "[mandó un archivo]"
        if not text:
            return
        self.env['cristal.agent.supplier.draft'].sudo().enqueue_inbound(config, wa_message, text)

    def _schedule_debounce_cron(self, config):
        """Programa el cron one-shot del debounce apenas pase la ventana de
        silencio. (Hay además un cron de 1 min de fallback por si el trigger falla.)"""
        debounce = config.debounce_seconds or 0
        try:
            cron = self.env.ref('cristal_agent.cron_process_debounced', raise_if_not_found=False)
            if cron:
                cron.sudo()._trigger(at=fields.Datetime.now() + timedelta(seconds=debounce + 1))
        except Exception as e:
            _logger.warning("No se pudo programar el trigger de debounce: %s", e)

    # ─────────── Notas de voz / transcripción (v1.13/v1.14) ───────────
    def _get_audio_attachment(self, wa_message):
        """Devuelve el primer ir.attachment de audio colgado del mensaje, o False.
        En Odoo, el media entrante de WhatsApp queda en mail_message_id.attachment_ids."""
        mm = wa_message.mail_message_id
        if not mm:
            return False
        for att in mm.attachment_ids:
            if (att.mimetype or '').lower().startswith('audio/'):
                return att
        return False

    def _notify_joaco_audio(self, wa_message, reason, partner=None):
        """Avisa a Joaco por canal interno cuando llega una nota de voz que el bot
        no procesó (transcripción apagada o fallida). Usable desde el webhook
        (wa_message) o desde el cron (partner como fallback)."""
        try:
            config = self.env['cristal.agent.config'].sudo().get_active()
            channel_id = config.internal_channel_id.id if config.internal_channel_id else 969
            channel = self.env['discuss.channel'].sudo().browse(channel_id)
            if not channel.exists():
                _logger.warning("Canal interno %s no existe — skip aviso de audio", channel_id)
                return
            phone = (wa_message.mobile_number if wa_message else None) \
                or ((partner.mobile or partner.phone) if partner else None) or '?'
            wa_account_name = wa_message.wa_account_id.name if (wa_message and wa_message.wa_account_id) else "?"
            msg = (
                f"🎙️ Nota de voz recibida (el bot no la procesó)\n"
                f"📞 WhatsApp: {phone}\n"
                f"🏷️ Cuenta WA: {wa_account_name}\n"
                f"⚠️ Motivo: {reason}\n"
                f"Escuchala y respondé vos."
            )
            channel.message_post(
                body=msg.replace('\n', '<br/>'),
                message_type='comment',
                subtype_xmlid='mail.mt_comment',
            )
            _logger.info("📣 Aviso de nota de voz enviado a canal %s", channel_id)
        except Exception as e:
            _logger.exception("Error notificando nota de voz a Joaco: %s", e)

    def _notify_joaco_institutional_bypass(self, wa_message, partner, reason, plain_body):
        """
        v1.9.0 — Notifica a Joaco vía canal interno cuando el bot se saltea
        la calificación institucional (cliente activo o ya calificado).
        """
        try:
            JOACO_INTERNAL_CHANNEL = 969  # Canal interno con Joaco

            channel = self.env['discuss.channel'].sudo().browse(JOACO_INTERNAL_CHANNEL)
            if not channel.exists():
                _logger.warning("Canal interno %s no existe — skip notificación", JOACO_INTERNAL_CHANNEL)
                return

            wa_account_name = wa_message.wa_account_id.name if wa_message.wa_account_id else "?"
            preview = plain_body[:120] if plain_body else ""

            msg = (
                f"🚦 Bypass institucional activado\n"
                f"👤 Cliente: {partner.name} (id={partner.id})\n"
                f"📞 WhatsApp: {wa_message.mobile_number}\n"
                f"🏷️ Cuenta WA: {wa_account_name}\n"
                f"💬 Motivo: {reason}\n"
                f"📨 Mensaje: \"{preview}\"\n\n"
                f"Atendelo manualmente."
            )
            channel.message_post(
                body=msg.replace('\n', '<br/>'),
                message_type='comment',
                subtype_xmlid='mail.mt_comment',
            )
            _logger.info("📣 Notificación de bypass enviada a canal %s", JOACO_INTERNAL_CHANNEL)
        except Exception as e:
            _logger.exception("Error notificando bypass institucional: %s", e)

    @staticmethod
    def _looks_like_bare_number(txt):
        """True si el texto es solo un número (con +, espacios o guiones)."""
        if not txt:
            return True
        cleaned = re.sub(r'[\s\-\+()]', '', txt)
        return cleaned.isdigit()

    def _takeover_only_templates(self, memory, wa_message, config):
        """True si el takeover vigente es por "Intervención manual" y, desde que empezó,
        todo lo que se le mandó a este número fueron PLANTILLAS (campañas, avisos), sin
        ningún mensaje escrito a mano. En ese caso nadie está atendiendo el chat."""
        reason = memory.takeover_reason or ''
        if not reason.startswith('Intervención manual') or not memory.takeover_until:
            return False
        hours = getattr(config, 'human_takeover_hours', 12) or 12
        since = memory.takeover_until - timedelta(hours=hours) - timedelta(minutes=5)
        digits = re.sub(r'\D', '', wa_message.mobile_number or '')[-8:]
        if not digits:
            return False
        outbound = self.sudo().search([
            ('id', '!=', wa_message.id),
            ('message_type', '=', 'outbound'),
            ('mobile_number', 'like', digits),
            ('create_date', '>=', since),
        ])
        return bool(outbound) and all(m.wa_template_id for m in outbound)

    def _sync_whatsapp_channel_name(self, wa_message):
        """Renombra el canal de WhatsApp para que muestre el NOMBRE del contacto
        (perfil de WhatsApp) en vez del número. Idempotente y barato."""
        mm = wa_message.mail_message_id
        if not (mm and mm.model == 'discuss.channel' and mm.res_id):
            return
        channel = self.env['discuss.channel'].sudo().browse(mm.res_id)
        if not channel.exists():
            return
        # Nombre real: el del perfil de WhatsApp (whatsapp_partner_id). Si es un
        # número o está vacío, no tenemos con qué mejorar → dejamos el canal como está.
        wa_partner = getattr(channel, 'whatsapp_partner_id', False)
        real_name = (wa_partner.name or '').strip() if wa_partner else ''
        if not real_name or self._looks_like_bare_number(real_name):
            return
        if (channel.name or '').strip() != real_name:
            channel.write({'name': real_name})
            _logger.info("🏷️  Canal WhatsApp %s renombrado a '%s'", channel.id, real_name)

    def _find_or_create_partner(self, phone_raw):
        """
        Lógica de búsqueda de partner por phone_sanitized.
        Reusa el approach del módulo viejo chatbot_whatsapp.
        """
        sanitized = _sanitize_phone(phone_raw)
        Partner = self.env['res.partner'].sudo()

        # Domain: phone_sanitized = sanitized
        domain = [('phone_sanitized', '=', sanitized)]

        # Caso especial Argentina: '+549...' también lo buscamos sin '9'
        if sanitized.startswith('+549'):
            without_9 = '+54' + sanitized[4:]
            domain = ['|', ('phone_sanitized', '=', sanitized), ('phone_sanitized', '=', without_9)]

        partner = Partner.search(domain, limit=1)

        if not partner:
            local = _get_local_number(phone_raw)
            partner = Partner.create({
                'name': f"WhatsApp: {local}",
                'phone': sanitized,
                'mobile': sanitized,
            })
            _logger.info("👤 Nuevo partner creado para %s (id=%s)", local, partner.id)
        else:
            _logger.info("✅ Partner identificado: %s (id=%s)", partner.name, partner.id)

        return partner
