# -*- coding: utf-8 -*-
"""v1.83 — Borradores de respuesta a clientes del WhatsApp de empresas (modo borrador).

Cada registro es una consulta: lo que escribió el cliente, el borrador, la cotización que
se armó (si era un pedido) y qué decidió Joaco. Ver services/client_consult.py.
"""
import logging
import re
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

from .agent_supplier_draft import STATES, _SelftestRollback
from ..services import client_auto as ca
from ..services import client_consult as cc
from ..services import purchase_consult as pc
from ..services.helpers import wa_template_policy

_logger = logging.getLogger(__name__)

OPEN_STATES = ('collecting', 'pending', 'correcting')
# Próximo paso que deja el primer seguimiento sin respuesta (lo retoma el bot en su fecha).
SECOND_STEP = 'segundo mensaje de reposición'


def free_shipping_always(partner):
    """La cuenta tiene envío gratis siempre (acuerdo marcado en la empresa)."""
    company = partner.commercial_partner_id if partner else partner
    return bool(company and getattr(company.sudo(), 'agent_free_shipping_always', False))


class _NoQuote(Exception):
    """El seguimiento va sin cotización: abre la charla y se cotiza cuando contesta."""


class CristalAgentClientDraft(models.Model):
    _name = 'cristal.agent.client.draft'
    _description = "Cristal Agent — borrador de respuesta a cliente de empresas"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char("Código", compute='_compute_name', store=True)
    state = fields.Selection(STATES, "Estado", default='collecting', required=True,
                             index=True, tracking=True)
    kind = fields.Selection(cc.KINDS, "Tipo", index=True)
    channel_id = fields.Many2one('discuss.channel', "Chat", ondelete='set null', index=True)
    wa_account_id = fields.Many2one('whatsapp.account', "Cuenta de WhatsApp")
    partner_id = fields.Many2one('res.partner', "Contacto", ondelete='set null')
    client_id = fields.Many2one('res.partner', "Cliente", ondelete='set null',
                                compute='_compute_client', store=True)
    client_name = fields.Char("Quién escribió", compute='_compute_client', store=True)
    mobile_number = fields.Char("Celular")
    greeting = fields.Char(
        "Nombre para el saludo",
        help="A quién se saluda en el seguimiento cuando el contacto es la empresa.")
    incoming_text = fields.Text("Qué escribió")
    last_inbound_at = fields.Datetime("Último mensaje")
    draft_text = fields.Text("Borrador")
    note = fields.Char("Nota para Joaco")
    unmatched_text = fields.Text("Renglones sin identificar")
    suggested_text = fields.Text("Sumado como sugerencia")
    order_id = fields.Many2one('sale.order', "Cotización armada", ondelete='set null')
    extra_order_ids = fields.Many2many(
        'sale.order', 'cristal_client_draft_extra_order_rel', 'draft_id', 'order_id',
        string="Cotizaciones de las otras sedes",
        help="Cuando un mismo mensaje trae pedidos para más de una sede, va una cotización "
             "por sede: la primera queda en «Cotización armada» y las demás acá.")
    # v1.101 — Con varias cotizaciones (una por sede) el total es el de todas.
    order_amount = fields.Monetary("Total de las cotizaciones", compute='_compute_order_amount',
                                   currency_field='currency_id')
    all_order_ids = fields.Many2many('sale.order', string="Cotizaciones armadas",
                                     compute='_compute_order_amount')
    currency_id = fields.Many2one('res.currency', related='order_id.currency_id')
    correction_text = fields.Text("Corrección pedida")
    asked_at = fields.Datetime("Listo para aprobar")
    notify_via = fields.Selection([('whatsapp', 'WhatsApp'), ('screen', 'Solo en pantalla')],
                                  "Aviso por")
    audio_attachment_ids = fields.Many2many(
        'ir.attachment', 'cristal_client_draft_audio_rel', 'draft_id', 'attachment_id',
        string="Notas de voz por transcribir")
    image_attachment_ids = fields.Many2many(
        'ir.attachment', 'cristal_client_draft_image_rel', 'draft_id', 'attachment_id',
        string="Fotos y PDF del cliente",
        help="Fotos de planillas, listas o comprobantes: el modelo las lee al armar el borrador.")
    invoice_ids = fields.Many2many(
        'account.move', 'cristal_client_draft_invoice_rel', 'draft_id', 'move_id',
        string="Facturas a adjuntar",
        help="Comprobantes publicados de la cuenta que salen en PDF junto con la respuesta.")
    send_delivery_proof = fields.Boolean(
        "Con remito firmado", default=False,
        help="v1.109.9 — El remito firmado sale solo si el cliente lo pidió.")
    receipt_logged = fields.Boolean("Comprobante de pago registrado", default=False)
    notify_mail_message_id = fields.Many2one('mail.message', "Mensaje de consulta",
                                             ondelete='set null', index=True)
    resolved_at = fields.Datetime("Resuelto")
    sent_text = fields.Text("Lo que salió")
    resolution = fields.Char("Resultado")
    auto_sent = fields.Boolean("Salió solo", default=False, index=True)
    auto_block = fields.Char("Por qué no salió solo")
    confirm_block = fields.Char("Por qué no se confirmó solo")
    cost_usd = fields.Float("Costo (US$)", digits=(10, 4))
    attempts = fields.Integer("Intentos fallidos", default=0)
    direction = fields.Selection([('in', 'Respuesta a un cliente'),
                                  ('out', 'Seguimiento nuestro')], "Sentido", default='in',
                                 required=True, index=True)

    @api.depends('create_date')
    def _compute_name(self):
        for rec in self:
            rec.name = f"B{rec.id}" if rec.id else "B"

    @api.depends('partner_id', 'mobile_number')
    def _compute_client(self):
        for rec in self:
            rec.client_id = rec.partner_id.commercial_partner_id
            name = rec.partner_id.name or ''
            company = rec.client_id.name or ''
            if company and name and company != name:
                name = f"{name.split(', ')[-1]} ({company})"
            rec.client_name = name or rec.mobile_number or 'Número sin identificar'

    def _state_label(self):
        self.ensure_one()
        return dict(STATES).get(self.state, self.state).lower()

    # ───────────────────────── entrada ─────────────────────────
    @api.model
    def enqueue_inbound(self, config, wa_message, text, audio=None, images=None):
        """Suma un mensaje del cliente a la consulta en curso de ese chat (o abre una)."""
        mm = wa_message.mail_message_id
        channel = self.env['discuss.channel'].sudo().browse(
            mm.res_id if (mm and mm.model == 'discuss.channel') else 0).exists()
        domain = [('state', '=', 'collecting')]
        domain += [('channel_id', '=', channel.id)] if channel else \
            [('mobile_number', '=', wa_message.mobile_number)]
        draft = self.sudo().search(domain, limit=1)
        now = fields.Datetime.now()
        if draft:
            draft.write({'incoming_text': ((draft.incoming_text or '') + '\n' + text).strip(),
                         'last_inbound_at': now})
        else:
            partner = cc.resolve_partner(
                self.env, channel.whatsapp_partner_id if channel else False,
                wa_message.mobile_number)
            draft = self.sudo().create({
                'channel_id': channel.id or False,
                'wa_account_id': wa_message.wa_account_id.id,
                'partner_id': partner.id or False,
                'mobile_number': wa_message.mobile_number,
                'incoming_text': text, 'last_inbound_at': now,
            })
        if audio:
            draft.audio_attachment_ids = [(4, audio.id)]
        if images:
            draft.image_attachment_ids = [(4, a.id) for a in images]
        draft._trigger_cron(seconds=(config.client_draft_wait_seconds or 0) + 1)
        return draft

    @api.model
    def mark_handled_by_phone(self, channel):
        """Joaco contestó desde el celular en ese chat: lo que esperaba ya no hace falta."""
        drafts = self.sudo().search([('channel_id', '=', channel.id),
                                     ('state', 'in', OPEN_STATES)])
        for draft in drafts:
            draft._close('handled', "Se contestó desde el celular.", keep_order=True)
        return drafts

    def _close(self, state, resolution, keep_order=False):
        """Cierra el borrador sin enviar. La cotización que se había armado se cancela,
        salvo cuando una persona tomó el chat (ahí le sirve tenerla cargada)."""
        self.ensure_one()
        for order in (self.order_id | self.extra_order_ids):
            if keep_order or order.state != 'draft':
                continue
            try:
                order.sudo().with_context(disable_cancel_warning=True).action_cancel()
            except Exception:  # noqa: BLE001
                _logger.exception("Borradores de empresas: no pude cancelar %s", order.name)
        self.write({'state': state, 'resolved_at': fields.Datetime.now(),
                    'resolution': (resolution or '')[:250]})
        self.activity_ids.action_done()

    def _discard(self, resolution):
        self._close('discarded', resolution)

    def _transcribe_audios(self, config):
        """Suma al texto las notas de voz del cliente (OpenAI, fuera del webhook)."""
        self.ensure_one()
        audios, lines = self.audio_attachment_ids, []
        if not audios:
            return
        key = self.env['cristal.agent.config'].sudo().get_openai_key()
        for att in audios:
            text = None
            if config.enable_audio_transcription and key:
                try:
                    from ..services.transcription import transcribe_audio_attachment
                    text = transcribe_audio_attachment(
                        att, key, model=config.transcription_model or 'gpt-4o-transcribe',
                        language=config.transcription_language or 'es')
                except Exception:  # noqa: BLE001
                    _logger.exception("Borradores de empresas: no pude transcribir %s", att.id)
            lines.append("[nota de voz] " + text if text else
                         "[mandó una nota de voz que no se pudo transcribir: escuchala]")
        self.write({'incoming_text': '\n'.join(t for t in [self.incoming_text] + lines if t),
                    'audio_attachment_ids': [(5, 0, 0)]})

    def _trigger_cron(self, seconds=1):
        cron = self.env.ref('cristal_agent.cron_client_draft', raise_if_not_found=False)
        if cron:
            try:
                cron.sudo()._trigger(at=fields.Datetime.now() + timedelta(seconds=seconds))
            except Exception as e:  # noqa: BLE001
                _logger.warning("Borradores de empresas: no pude programar el cron: %s", e)

    @api.model
    def cron_maintenance(self):
        """Cada 30 min: corre el autotest que pidió una actualización y deja el resultado."""
        config = self.env['cristal.agent.config'].sudo().get_active()
        if not (config.client_draft_selftest_log or '').startswith('pendiente'):
            return
        try:
            results = self.sudo().run_selftest()
            ok = sum(1 for r in results if r[1])
            lines = [f"{fields.Datetime.now():%Y-%m-%d %H:%M} UTC — {ok}/{len(results)} bien"]
            lines += [f"FALLA: {name} — {detail}" for name, good, detail in results if not good]
            log = '\n'.join(lines)
        except Exception as e:  # noqa: BLE001
            log = f"{fields.Datetime.now():%Y-%m-%d %H:%M} UTC — el autotest no corrió: {e}"
        config.write({'client_draft_selftest_log': log})

    # ───────────────────────── cron ─────────────────────────
    @api.model
    def cron_process(self):
        """Arma los borradores de las ráfagas que ya se callaron y aplica las correcciones."""
        config = self.env['cristal.agent.config'].sudo().get_active()
        if not cc.is_enabled(config):
            return
        test = pc._test(self.env)
        self._process_owner_queue(config)
        if test is None:
            try:
                self._check_outbound_delivery(config)
            except Exception:  # noqa: BLE001
                self.env.cr.rollback()
                _logger.exception("Seguimientos: no pude revisar si Meta los entregó")
            try:
                if self._close_served_elsewhere():
                    self.env.cr.commit()
            except Exception:  # noqa: BLE001
                self.env.cr.rollback()
                _logger.exception("Borradores de empresas: no pude cerrar los ya atendidos")
        limit = fields.Datetime.now() - timedelta(seconds=config.client_draft_wait_seconds or 0)
        domain = ['|', ('state', '=', 'correcting'),
                  '&', ('state', '=', 'collecting'), ('last_inbound_at', '<=', limit)]
        if test is not None:
            # El autotest solo procesa SUS borradores: nunca los reales que estén en cola.
            domain = [('channel_id', 'in', test.get('channels') or [0])] + domain
        todo = self.sudo().search(domain, order='id')
        for draft in todo:
            # v1.91 — Dos corridas a la vez armaban la misma cotización dos veces: el borrador
            # se toma con candado y, si otra corrida lo tiene o ya lo resolvió, se saltea.
            if test is None:
                self.env.cr.execute(
                    f"SELECT state FROM {self._table} WHERE id = %s FOR UPDATE SKIP LOCKED",
                    (draft.id,))
                row = self.env.cr.fetchone()
                if not row or row[0] not in ('collecting', 'correcting'):
                    continue
                draft.invalidate_recordset(['state'])
            try:
                if draft.state == 'correcting':
                    draft._apply_correction(config)
                else:
                    draft._prepare(config)
                if test is None:
                    self.env.cr.commit()
            except Exception as e:  # noqa: BLE001
                if test is not None:
                    raise
                self.env.cr.rollback()
                _logger.exception("Borradores de empresas: falló %s", draft.name)
                # Un mensaje nuevo del cliente justo durante la llamada, o la API caída un
                # momento: se reintenta. Recién al tercer fallo se da por perdido y se avisa.
                try:
                    draft.invalidate_recordset()
                    if draft.state not in ('collecting', 'correcting'):
                        continue    # otra corrida ya lo resolvió: no se pisa
                    tries = (draft.attempts or 0) + 1
                    if tries < 3:
                        draft.write({'attempts': tries,
                                     'state': 'collecting' if draft.state != 'correcting'
                                     else 'correcting'})
                        self.env.cr.commit()
                        draft._trigger_cron(seconds=60)
                        continue
                    draft.write({'state': 'error', 'attempts': tries,
                                 'resolution': str(e)[:200],
                                 'resolved_at': fields.Datetime.now()})
                    self.env.cr.commit()
                    cc.tell_owner(self.env, config,
                                  f"{draft.client_name} escribió al WhatsApp de empresas y no "
                                  f"pude armar el borrador ({draft.name}). Miralo en el chat.",
                                  urgent=True)
                    self.env.cr.commit()
                except Exception:  # noqa: BLE001
                    self.env.cr.rollback()
        if test is None:
            try:
                # Si Joaco tiene la ventana abierta, se le mandan (gratis) los pedidos y
                # reclamos que esperaban solo en la pantalla.
                if cc.flush_unnotified(self.env, config):
                    self.env.cr.commit()
            except Exception:  # noqa: BLE001
                self.env.cr.rollback()
                _logger.exception("Borradores de empresas: no pude mandar los pendientes")

    @api.model
    def _close_served_elsewhere(self):
        """v1.105 — Una consulta que ya se resolvió por otra cuenta de WhatsApp no queda
        esperando: se le contestó desde otra cuenta Y tiene un pedido confirmado después de
        haber escrito (B622, 14/12/2026). Los pedidos y reclamos nunca se cierran así."""
        closed = 0
        for draft in self.sudo().search([
                ('state', '=', 'pending'), ('direction', '=', 'in'),
                ('kind', 'in', ('consulta', 'derivar', 'otro')), ('client_id', '!=', False),
                ('last_inbound_at', '>=', fields.Datetime.now() - timedelta(days=7))]):
            tail = pc.digits(draft.mobile_number)[-10:]
            if len(tail) < 10:
                continue
            answered = self.env['whatsapp.message'].sudo().search_count([
                ('mobile_number', 'like', tail), ('message_type', '=', 'outbound'),
                ('wa_account_id', '!=', draft.wa_account_id.id),
                ('state', 'in', ('sent', 'delivered', 'read')),
                ('create_date', '>', draft.last_inbound_at)], limit=1)
            order = answered and self.env['sale.order'].sudo().search([
                ('partner_id', 'child_of', draft.client_id.id),
                ('state', 'in', ('sale', 'done')),
                ('date_order', '>', draft.last_inbound_at)], limit=1)
            if order:
                draft._close('handled', f"Ya se lo atendió por otra cuenta de WhatsApp: pedido "
                                        f"{order.name}.", keep_order=True)
                closed += 1
        return closed

    @api.model
    def _process_owner_queue(self, config):
        """Atiende lo que Joaco contestó por WhatsApp sobre los borradores (fuera del webhook)."""
        if pc._test(self.env) is not None:
            return      # el autotest no toca la cola real ni hace commit
        WA = self.env['whatsapp.message'].sudo()
        for msg in WA.search([('cristal_client_owner_pending', '=', True)], order='id', limit=20):
            # Se desmarca y se confirma ANTES de atenderlo: si algo falla después, el mismo
            # mensaje no se vuelve a procesar (un «dale» repetido mandaría dos veces).
            msg.write({'cristal_client_owner_pending': False})
            self.env.cr.commit()
            mm = msg.mail_message_id
            text = pc.plain(mm.body) if mm else ''
            hint = self.sudo().search([('notify_mail_message_id', '=', mm.parent_id.id)], limit=1) \
                if (mm and mm.parent_id) else None
            try:
                cc.owner_turn(self.env(su=True), config, text, hint=hint or None)
                self.env.cr.commit()
            except Exception:  # noqa: BLE001
                self.env.cr.rollback()
                _logger.exception("Borradores de empresas: no pude atender a Joaco (%s)", msg.id)
                try:
                    cc.tell_owner(self.env, config,
                                  "No pude procesar lo que me escribiste recién. Probá de "
                                  "nuevo o resolvelo desde la pantalla de borradores.")
                    self.env.cr.commit()
                except Exception:  # noqa: BLE001
                    self.env.cr.rollback()

    def _human_took_over(self, config):
        """True si una persona escribió en este chat (desde Odoo o desde el celular) hace poco."""
        self.ensure_one()
        if not self.channel_id:
            return False
        hours = config.client_draft_quiet_hours
        if not hours:
            return False
        bot = config.bot_partner_id.id or 2
        msgs = self.env['mail.message'].sudo().search([
            ('model', '=', 'discuss.channel'), ('res_id', '=', self.channel_id.id),
            ('message_type', '=', 'whatsapp_message'),
            ('author_id', 'not in', [bot, self.channel_id.whatsapp_partner_id.id or 0]),
            ('date', '>=', fields.Datetime.now() - timedelta(hours=hours))])
        return bool(msgs.filtered(lambda m: m.author_id.user_ids
                                  and not cc.is_auto_reply(self.env, pc.plain(m.body))))

    def _prepare(self, config):
        self.ensure_one()
        older = self.sudo().search([('id', '!=', self.id), ('state', 'in', ('pending', 'correcting')),
                                    ('channel_id', '=', self.channel_id.id)]) \
            if self.channel_id else self.browse()
        # Un seguimiento nuestro que esperaba el OK ya no hace falta: el cliente escribió solo.
        stale = older.filtered(lambda d: d.direction == 'out')
        for rec in stale:
            rec._close('superseded', f"El cliente escribió antes de que saliera ({self.name}).")
        older -= stale
        taken = self._human_took_over(config)
        if taken and ca.is_auto(config):
            # v1.108 — Si la persona no le contestó, el cliente no queda colgado.
            wait = self._human_is_on_it(config)
            if wait == 'esperar':
                self._trigger_cron(seconds=300)
                return
            taken = wait == 'cerrar'
        if taken:
            for rec in (self | older):
                rec._close('handled', "Una persona escribió en el chat: no se armó borrador.",
                           keep_order=True)
            return
        if older:
            # Lo nuevo reemplaza al borrador que esperaba: se responde todo junto.
            self.incoming_text = '\n'.join(
                t for t in (older.sorted('id').mapped('incoming_text') + [self.incoming_text]) if t)
            pics = older.mapped('image_attachment_ids')
            if pics:
                self.image_attachment_ids = [(4, a.id) for a in pics]
            for rec in older:
                rec._close('superseded', f"Reemplazado por {self.name}.")
        self._transcribe_audios(config)
        verdict, products = cc.build_draft(self.env, config, self)
        named = any(isinstance(i, dict) and i.get('sede') for i in (verdict.get('items') or []))
        verdict, products = self._retarget(config, verdict, products)
        text = cc.drop_greeting(self.env, self.channel_id, (verdict.get('borrador') or '').strip())
        kind = verdict.get('tipo') if verdict.get('tipo') in dict(cc.KINDS) else 'otro'
        self.write({'kind': kind, 'note': (verdict.get('nota') or '')[:250] or False})
        self._attach_invoices(verdict)
        self._apply_auto_fields(config, verdict)
        if kind == 'pago':
            try:
                with self.env.cr.savepoint():
                    self._log_receipt(config, verdict)
            except Exception:  # noqa: BLE001
                if pc._test(self.env) is not None:
                    raise
                _logger.exception("Borradores de empresas: no pude registrar el comprobante")
        if not verdict.get('responder') or not text:
            self._register_inst_reply(verdict)
            self.write({'state': 'no_reply', 'draft_text': text or False,
                        'resolved_at': fields.Datetime.now(),
                        'resolution': "El mensaje no pide respuesta."})
            if self.client_ok:
                self._link_confirmed(verdict)
                if self.order_id:
                    self.kind = 'pedido'
                    self._auto_confirm(config)
            return
        self.draft_text = text
        # v1.94 — Pide para más de una cuenta y no dice para cuál: se le pregunta al cliente
        # y la cotización se arma cuando conteste (no se asume por un pedido anterior).
        # v1.108.1 — Si cambia un pedido en curso, ya se sabe para qué cuenta es.
        ask = self._which_account() if (kind == 'pedido' and not named
                                         and not verdict.get('suma_al_anterior')) else ''
        if ask:
            accounts = cc.linked_accounts(self.env, self)
            if not all(cc._plain_norm(a.name) in cc._plain_norm(text) for a in accounts[:2]):
                self.draft_text = (text.rstrip() + ' ' + ask).strip()
            self.note = ("Pide para más de una cuenta y no dice para cuál: se lo pregunto y "
                         "armo la cotización cuando conteste. " + (self.note or ''))[:250]
        if kind == 'pedido' and not ask:
            try:
                with self.env.cr.savepoint():
                    self._build_order(config, verdict, products)
            except Exception:  # noqa: BLE001
                if pc._test(self.env) is not None:
                    raise
                _logger.exception("Borradores de empresas: no pude armar la cotización de %s",
                                  self.name)
                self.note = ("No pude armar la cotización: cargala a mano. "
                             + (self.note or ''))[:250]
                if ca.is_auto(config):
                    self.person_todo = "no pude armar la cotización de este pedido: cargarla"
        if ca.is_auto(config):
            if ask:
                self.needs_answer = True
            self._link_confirmed(verdict)
            if self.client_ok and self.order_id:
                self.kind = 'pedido'
            if verdict.get('_hard'):
                # Ni con la revisión quedó una respuesta que se pueda mandar: el cliente
                # recibe un acuse y el caso pasa a una persona.
                self.person_todo = (f"contestarle a {self.client_name}: "
                                    f"{'; '.join(verdict['_hard'])}")[:250]
                self.note = (f"Le iba a decir: {text}")[:250]
                self.draft_text = ca.HOLD_TEXT
                self.needs_answer = True
        self._register_inst_reply(verdict)
        # v1.97 — etapa 2: lo que pasa todos los controles sale solo y se avisa después.
        block = self._auto_block(config, verdict, ask)
        self.auto_block = block[:250] or False
        if not block and self._auto_send(config):
            return
        if self.state in ('collecting', 'pending'):
            self._ask_owner(config)

    def _known_amounts(self):
        """Los importes que el borrador puede nombrar: los del estado de cuenta y los de los
        comprobantes de la cuenta. Es plata: un número que no sale de acá no se manda solo."""
        self.ensure_one()
        company = self.client_id
        if not company:
            return set()
        st = cc.account_statement(self.env, company)
        known = {abs(st['balance']), st['overdue']} | {abs(i[2]) for i in st['items']}
        for inv in cc.recent_invoices(self.env, company):
            known |= {inv.amount_total, inv.amount_residual}
        return {round(a, 2) for a in known}

    def _auto_block(self, config, verdict, ask=''):
        """v1.97 — Por qué este borrador NO puede salir solo ('' = puede). Lo decide el
        sistema con reglas fijas; que el modelo lo dé por seguro es necesario, no alcanza."""
        self.ensure_one()
        if not getattr(config, 'client_draft_auto_enabled', False):
            return "modo borrador"
        kind = self.kind
        flag = {'pedido': 'client_draft_auto_pedido', 'pago': 'client_draft_auto_pago',
                'derivar': 'client_draft_auto_derivar',
                'consulta': 'client_draft_auto_consulta'}.get(kind)
        if not flag or not config[flag]:
            return f"los mensajes de tipo «{kind}» esperan el OK"
        text = self.draft_text or ''
        if self.direction != 'in' or not text:
            return "no es una respuesta a un cliente"
        if len(text) > 700:
            return "la respuesta es larga"
        if verdict.get('seguro') is not True:
            doubt = str(verdict.get('duda') or '').strip()
            return ("el modelo no lo dio por seguro" + (f": {doubt}" if doubt else ''))
        company = self.client_id
        SO = self.env['sale.order'].sudo()
        if kind == 'derivar':
            if company and SO.search_count([('partner_id', 'child_of', company.id),
                                            ('state', 'in', ('sale', 'done'))], limit=1):
                return "es una cuenta con pedidos: no se deriva sola"
        elif not self.partner_id:
            return "el número no está identificado"
        if re.search(r'descuento|bonific|promo|\d\s?%|plazo|cuenta corriente|financ',
                     text, re.IGNORECASE):
            return "habla de descuentos o plazos"
        amounts = re.findall(r'\$\s?(\d[\d\.]*(?:,\d+)?)', text)
        if kind == 'pago':
            known = self._known_amounts()
            for raw in amounts:
                try:
                    value = float(raw.replace('.', '').replace(',', '.'))
                except ValueError:
                    return f"no pude leer el monto $ {raw}"
                if not any(abs(value - k) <= 1 for k in known):
                    return f"nombra un monto que no figura en la cuenta ($ {raw})"
            if self.image_attachment_ids and not self.receipt_logged and not self.invoice_ids:
                return "mandó un archivo que no quedó registrado como comprobante"
        elif amounts:
            return "nombra un precio"
        if kind == 'pedido':
            # v1.109.7 — Joaco (21/12/2026): si algo no alcanza, lo decide él antes de
            # mandar, aunque la respuesta sea una pregunta.
            short = self._short_stock()
            if short:
                return "falta stock: " + short
        if kind == 'pedido' and not ask:
            if not self.order_id:
                return "no se armó la cotización"
            if self.unmatched_text:
                return "hay renglones sin identificar"
            note = (self.note or '').lower()
            for mark in ('nuevo para la cuenta', 'no reconocí', 'ojo:', 'primera vez',
                         'no pude', 'a mano', 'ya está confirmada',
                         'sin reemplazo directo', 'falta stock'):
                if mark in note:
                    return f"la cotización tiene un aviso («{mark}»)"
        return ''

    def _short_stock(self):
        """v1.109.7 — Lo que la cotización pide y el stock no alcanza («Guantes Nitrilo
        Negro: pide 40, hay 2»), o '' si alcanza todo."""
        self.ensure_one()
        orders = (self.order_id | self.extra_order_ids).filtered(
            lambda o: o.state in ('draft', 'sent'))
        lines = orders.order_line.filtered(
            lambda l: l.product_id and not l.display_type
            and getattr(l.product_id, 'is_storable', False) and l.product_uom_qty > 0)
        if not lines:
            return ''
        need = {}
        for line in lines:
            need[line.product_id] = need.get(line.product_id, 0.0) + line.product_uom_qty
        stock = cc.stock_by_product(self.env, lines.product_id)
        out = []
        for p, q in need.items():
            have = stock.get(p.id, 0.0)
            if have >= q:
                continue
            why = self._stock_problem(p, q)
            if why:
                out.append(f"{p.display_name[:40]}: pide {q:g}, hay {have:g} ({why})")
        return '; '.join(out[:3])

    def _stock_problem(self, product, qty):
        """v1.109.8 — Joaco (28/12): que falte algo que entra seguido no lo frena, se carga y
        se repone. Solo se le consulta si hace mucho que no entra (o nunca entró), si hace
        mucho que no se vende (el precio puede estar viejo) o si hay otro en stock que lo
        reemplaza. Devuelve el motivo o ''."""
        days = self.env.context.get('cristal_stock_stale_days', 45)
        now = fields.Datetime.now()
        Move = self.env['stock.move'].sudo()
        loc = int(self.env['ir.config_parameter'].sudo().get_param(
            'cristal_agent.client_draft_stock_location_id') or 8)
        last_in = Move.search([('product_id', '=', product.id), ('state', '=', 'done'),
                               ('location_dest_id', '=', loc), ('location_id', '!=', loc)],
                              order='date desc', limit=1)
        kit = 'mrp.bom' in self.env and self.env['mrp.bom'].sudo().search_count([
            ('type', '=', 'phantom'), ('product_tmpl_id', '=', product.product_tmpl_id.id)])
        if kit:
            pass  # un kit no "entra": se arma con sus componentes
        elif not last_in or last_in.date < now - timedelta(days=days):
            return "hace mucho que no entra" if last_in else "nunca entró"
        last_sale = self.env['sale.order.line'].sudo().search([
            ('product_id', '=', product.id), ('order_id.state', 'in', ('sale', 'done'))],
            order='id desc', limit=1)
        if last_sale and last_sale.order_id.date_order < now - timedelta(days=180):
            return "hace más de 6 meses que no se vende: revisá el precio"
        # Lo de fabricación propia se hace: no se ofrece otro aunque haya.
        own = (product.categ_id.complete_name or '').lower().startswith('fabricaci')
        alt = [] if own else ca.stock_alternatives(self.env, product, qty=qty, limit=1)
        if alt:
            return f"hay {alt[0][0].display_name[:35]} en stock"
        return ''

    def _confirm_block(self, config, order):
        """v1.98 — Por qué esta cotización NO se confirma sola ('' = se confirma). Reglas
        fijas sobre datos de Odoo; el modelo no interviene."""
        self.ensure_one()
        if not getattr(config, 'client_draft_confirm_enabled', False):
            return "la confirmación automática está apagada"
        if order.state not in ('draft', 'sent'):
            return f"la cotización está en estado {order.state}"
        note = (self.note or '').lower()
        if 'falta stock' in note:
            return "falta stock de algo sin reemplazo directo: lo decidís vos"
        short = self._short_stock()
        if short:
            return "falta stock: " + short + " (lo decidís vos)"
        if self.unmatched_text:
            return "hay renglones sin identificar"
        if self.suggested_text:
            return "se le ofreció un opcional: se confirma cuando conteste"
        company = order.partner_id.commercial_partner_id
        SO = self.env['sale.order'].sudo()
        scope = [('partner_shipping_id', '=', order.partner_shipping_id.id)]
        done = [('state', 'in', ('sale', 'done')), ('id', '!=', order.id)]
        past = SO.search(scope + done, order='date_order desc', limit=6)
        if len(past) < 2:
            # La sede pide poco: se compara con toda la empresa.
            past = SO.search([('partner_id', 'child_of', company.id)] + done,
                             order='date_order desc', limit=6)
        need = max(1, config.client_draft_confirm_min_orders or 0)
        if len(past) < need:
            return f"la cuenta tiene menos de {need} pedidos confirmados"
        usual = sum(past.mapped('amount_total')) / len(past)
        factor = config.client_draft_confirm_factor or 1.5
        if usual and order.amount_total > usual * factor:
            return (f"el total ({cc._money(order.amount_total)}) supera {factor:g} veces su "
                    f"pedido habitual ({cc._money(usual)})")
        # Cantidades: ningún renglón puede duplicar lo máximo que llevó de ese producto.
        since = fields.Datetime.now() - timedelta(days=365)
        for line in order.order_line.filtered(
                lambda l: not l.display_type and l.product_id.type != 'service'):
            old = self.env['sale.order.line'].sudo().search([
                ('order_id.partner_id', 'child_of', company.id),
                ('order_id.state', 'in', ('sale', 'done')),
                ('order_id.date_order', '>=', since), ('order_id', '!=', order.id),
                ('product_id', '=', line.product_id.id)], limit=40)
            name = (line.product_id.display_name or '')[:40]
            if not old:
                return f"producto que la cuenta no llevó en el último año: {name}"
            top = max(old.mapped('product_uom_qty'))
            if line.product_uom_qty > top * 2:
                return (f"cantidad inusual de {name}: pide {line.product_uom_qty:g} y lo "
                        f"máximo que llevó fue {top:g}")
        if config.client_draft_confirm_block_overdue:
            st = cc.account_statement(self.env, company)
            if st['overdue'] > 1:
                return f"la cuenta tiene {cc._money(st['overdue'])} vencido"
        return ''

    def _auto_confirm(self, config):
        """Confirma las cotizaciones de este borrador que pasan la lista de control. Deja
        en `confirm_block` el motivo de las que no."""
        self.ensure_one()
        if self.kind != 'pedido':
            return False
        orders = (self.order_id | self.extra_order_ids).sudo()
        reasons, done = [], self.env['sale.order']
        for order in orders:
            why = self._confirm_block(config, order)
            if why:
                reasons.append(f"{order.name}: {why}" if len(orders) > 1 else why)
                continue
            order.with_context(from_cristal_agent=True).action_confirm()
            try:
                order.message_post(
                    body=_("Confirmado solo por el agente de empresas (%s): pasó la lista de "
                           "control.") % self.name, subtype_xmlid='mail.mt_note')
            except Exception:  # noqa: BLE001
                _logger.exception("Borradores de empresas: no pude dejar la nota en %s", order.name)
            done |= order
        self.confirm_block = '; '.join(reasons)[:250] or False
        return bool(done)

    def _auto_send(self, config):
        """Manda el borrador sin esperar el OK. Si no sale, queda esperando como siempre."""
        self.ensure_one()
        self.write({'state': 'pending', 'asked_at': fields.Datetime.now(),
                    'notify_via': 'screen', 'correction_text': False})
        try:
            # Sin savepoint: send_to_client confirma la transacción apenas sale el mensaje.
            sent = self.send_to_client(auto=True)
        except Exception as e:  # noqa: BLE001
            if pc._test(self.env) is not None:
                raise
            _logger.exception("Borradores de empresas: %s no salió solo", self.name)
            self.auto_block = ("falló el envío automático: " + str(e))[:250]
            return False
        if sent:
            self.auto_sent = True
            return True
        if self.state == 'error':
            # No salió (WhatsApp, 24 h, PDF): que lo vea Joaco en vez de perderse.
            self.auto_block = ("no salió solo: " + (self.resolution or ''))[:250]
            self.write({'state': 'pending', 'resolved_at': False})
        return self.state != 'pending'

    def _attach_invoices(self, verdict):
        """v1.95 — Las facturas que el borrador dice que adjunta: solo comprobantes publicados
        de ESTA cuenta (un id inventado o de otro cliente se descarta)."""
        self.ensure_one()
        ids, all_owed = [], False
        raw_list = verdict.get('facturas') or []
        if isinstance(raw_list, (str, int)):
            raw_list = [raw_list]
        # v1.109.9 — Sin tope de 4: Sergio (Sur Cordobés, 29/12/2026) pidió lo adeudado y
        # salieron 4 de 25. «adeudadas» = todas las que tienen saldo.
        for raw in raw_list[:80]:
            if isinstance(raw, str) and raw.strip().lower() in ('adeudadas', 'todas', 'impagas'):
                all_owed = True
                continue
            try:
                ids.append(int(raw))
            except (TypeError, ValueError):
                continue
        wants = verdict.get('remito')
        text = (self.incoming_text or '').lower()
        self.send_delivery_proof = bool(wants is True or 'remito' in text)
        company = self.client_id
        # v1.109.5 — También las de las otras cuentas para las que pide este chat.
        allowed = company
        try:
            allowed |= cc.linked_accounts(self.env, self)
        except Exception:  # noqa: BLE001
            _logger.exception("Borradores de empresas: no pude ver las otras cuentas del chat")
        moves = self.env['account.move'].sudo().browse(ids).exists().filtered(
            lambda m: company and m.state == 'posted'
            and m.move_type in ('out_invoice', 'out_refund')
            and m.commercial_partner_id in allowed)
        if all_owed and company:
            moves |= cc.open_invoices(self.env, allowed)
        self.invoice_ids = [(6, 0, moves.ids)]
        return moves

    def _log_receipt(self, config, verdict):
        """v1.95 — El cliente mandó un comprobante de pago: queda en la ficha de la cuenta
        con la foto y una tarea para quien verifica los cobros. No registra el pago."""
        self.ensure_one()
        data = verdict.get('comprobante')
        company = self.client_id
        if not isinstance(data, dict) or not company or self.receipt_logged:
            return False
        try:
            amount = float(data.get('monto') or 0)
        except (TypeError, ValueError):
            amount = 0.0
        copies = self.env['ir.attachment'].sudo()
        for att in self.image_attachment_ids.sudo()[-3:]:
            copies |= self.env['ir.attachment'].sudo().create({
                'name': f"Comprobante de pago - {att.name or 'archivo'}", 'type': 'binary',
                'datas': att.datas, 'mimetype': att.mimetype,
                'res_model': 'res.partner', 'res_id': company.id})
        money = cc._money(amount) if amount else "monto sin leer"
        company.with_context(from_cristal_agent=True).message_post(
            body=(f"Comprobante de pago por {money} recibido por el WhatsApp de empresas "
                  f"({self.name}). Falta verificarlo en el banco."),
            attachment_ids=copies.ids, subtype_xmlid='mail.mt_note')
        user = config.payment_receipt_user_id
        if user:
            company.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=f"Verificar pago {money}: {company.name}",
                note="El cliente mandó el comprobante por el WhatsApp de empresas (adjunto en "
                     "el historial de la ficha). Verificalo en el banco y registrá el cobro.")
        self.receipt_logged = True
        return True

    def _find_site(self, site, scope=None):
        """Para quién es el pedido que nombra el mensaje, contando las otras cuentas para las
        que este contacto ya pidió."""
        self.ensure_one()
        return cc.find_site(self.env, self.client_id, scope or self._order_scope(), site,
                            linked=cc.linked_accounts(self.env, self))

    def _which_account(self):
        """v1.94 — Si quien escribe pide para más de una cuenta y el pedido no dice para
        cuál es, la pregunta cerrada que hay que hacerle. Vacío si no hay duda."""
        self.ensure_one()
        accounts = cc.linked_accounts(self.env, self)
        if len(accounts) < 2:
            return ''
        # v1.108.1 — Ya hay una cotización abierta de este chat (de los últimos 3 días): lo
        # que pide ahora se suma a esa, no se vuelve a preguntar para qué cuenta es.
        if self.channel_id and self.sudo().search_count([
                ('channel_id', '=', self.channel_id.id), ('id', '!=', self.id or 0),
                ('order_id.state', 'in', ('draft', 'sent', 'sale')),
                ('create_date', '>=', fields.Datetime.now() - timedelta(days=3))], limit=1):
            return ''
        names = [a.name for a in accounts[:3]]
        return "¿Este pedido es para " + ' o para '.join(names) + "?"

    def _retarget(self, config, verdict, products):
        """v1.93 — El mensaje dice que el pedido es para OTRA cuenta u otra sede con pedidos
        propios (Magda escribe por Arena Club: «tengo un pedido para A2 Padel Indoor»). El
        borrador pasa a ser de esa cuenta y se arma de nuevo con SU historial.

        v1.102 — También con VARIOS pedidos, cuando quien escribe es un contacto suelto (un
        número que no estaba cargado) y todas las sedes que nombra son de una misma cuenta:
        Daniel escribió desde un celular nuevo «para Economía recibe Rita… para Economía recibe
        Paola…» (B375, 03/12/2026) y salió una sola cotización, a nombre de Fabricio, sin el
        historial de la cooperativa. Ahora el borrador pasa a ser de Daniel de la cooperativa
        y cada sede se arma con su último pedido."""
        self.ensure_one()
        if verdict.get('tipo') != 'pedido' or pc._test(self.env) is not None:
            return verdict, products
        groups = cc.split_by_site(verdict)
        named = [site for site, _sub in groups if site]
        loose = cc.is_loose(self.env, self.partner_id) if self.partner_id else False
        if not named and loose:
            # v1.108.3 — Patricia (16/12/2026), número nuevo: primero escribió «te hago el
            # pedido para mantenimiento riocuartense cooperativa - polideportivo municipal» y
            # en el mensaje siguiente mandó la lista sin nombrar a nadie. La cuenta la dice
            # la conversación: se toma de lo que escribió en las últimas horas.
            said = self._said_for_whom()
            if said:
                named = [said]
                for item in (verdict.get('items') or []):
                    if isinstance(item, dict) and not item.get('sede'):
                        item['sede'] = said
                groups = cc.split_by_site(verdict)
        if not named or not self.partner_id:
            return verdict, products
        if len(groups) != 1 and not loose:
            return verdict, products
        try:
            hits = [self._find_site(site) for site in named]
        except Exception:  # noqa: BLE001
            _logger.exception("Borradores de empresas: no pude buscar la cuenta nombrada")
            return verdict, products
        hits = [h for h in hits if h[2] in ('other', 'company') and h[0] and h[1]]
        if not hits and loose:
            try:
                said = self._said_for_whom()
                tries = list(named) + ([said] if said and said not in named else [])
                hits = [h for h in (self._find_site_parts(site) for site in tries) if h]
            except Exception:  # noqa: BLE001
                _logger.exception("Borradores de empresas: no pude buscar la cuenta por partes")
        if not hits:
            return verdict, products
        companies = {h[1].commercial_partner_id for h in hits}
        if len(companies) != 1:
            return verdict, products
        company = list(companies)[0]
        if cc.same_vat(company, self.partner_id.commercial_partner_id):
            # v1.108.1 — Mismo CUIT: es la misma empresa con otro nombre (CIMA = Centro
            # Privado de RMI). El pedido sigue en la cuenta de quien escribe.
            return verdict, products
        order, partner, _where = hits[0]
        # Quién pide: la persona de esa cuenta que es quien escribe (mismo nombre de pila) o,
        # si no está, el que figura en el último pedido de esa sede. Nunca el último pedido
        # de cualquier sede de la cuenta (Fabricio).
        person = cc.writer_in(self.env, self.partner_id, company) if loose else \
            self.env['res.partner']
        if not person and loose and order.partner_id.commercial_partner_id == company:
            person = order.partner_id
        keep_sites = bool(person) or len(groups) > 1
        new = person or partner
        if new == self.partner_id:
            return verdict, products
        writer, original = self.partner_id.name or '', self.partner_id
        try:
            with self.env.cr.savepoint():
                self.partner_id = new.id
                v2, p2 = cc.build_draft(self.env, config, self)
        except Exception:  # noqa: BLE001
            _logger.exception("Borradores de empresas: no pude rearmar para %s", new.name)
            self.partner_id = original.id
            return verdict, products
        if v2.get('tipo') != 'pedido':
            self.partner_id = original.id
            return verdict, products
        if not keep_sites:
            for item in (v2.get('items') or []):
                if isinstance(item, dict):
                    item.pop('sede', None)      # ya es el pedido de ESA cuenta
        elif not any(isinstance(i, dict) and i.get('sede') for i in (v2.get('items') or [])):
            # Al rearmar se olvidó la sede: va la que nombró el mensaje (una sola).
            if len(named) == 1:
                for item in (v2.get('items') or []):
                    if isinstance(item, dict):
                        item['sede'] = named[0]
        if person and loose:
            v2['nota'] = (f"Escribió {writer} desde un número que no está cargado: lo tomé "
                          f"como {person.display_name} (mismo nombre). Si es así, cargale ese "
                          f"celular ({self.mobile_number or ''}). " + str(v2.get('nota') or ''))
        else:
            v2['nota'] = (f"Escribió {writer}: pedido para {new.display_name} (lo nombra el "
                          f"mensaje). " + str(v2.get('nota') or ''))
        return v2, p2

    def _find_site_parts(self, site):
        """v1.108.3 — «Mantenimiento Riocuartense cooperativa – polideportivo municipal»:
        empresa y sede juntas. Ningún contacto tiene todas esas palabras, así que se parte
        el nombre: una parte da la empresa (con pedidos) y otra, si la hay, su sede.
        Devuelve (último pedido, contacto, 'other') o None."""
        self.ensure_one()
        parts = [p.strip() for p in re.split(r'\s+[-–_/|]\s+|\s*[,;]\s*|\s+y\s+', site or '')
                 if len(p.strip()) >= 4]
        if len(parts) < 2:
            return None
        SO = self.env['sale.order'].sudo()
        done = [('state', 'in', ('sale', 'done'))]
        for part in parts:
            order, partner, where = self._find_site(part)
            if where not in ('other', 'company') or not partner:
                continue
            company = partner.commercial_partner_id
            if not SO.search_count([('partner_id', 'child_of', company.id)] + done, limit=1):
                continue
            for other in parts:
                if other == part:
                    continue
                o2, p2 = SO, self.env['res.partner']
                for o in SO.search([('partner_id', 'child_of', company.id)] + done,
                                   order='date_order desc', limit=120):
                    if cc.site_matches(other, o.partner_shipping_id.name):
                        o2, p2 = o, o.partner_shipping_id
                        break
                if o2:
                    return o2, p2, 'other'
            last = order or SO.search([('partner_id', 'child_of', company.id)] + done,
                                      order='date_order desc', limit=1)
            if last:
                return last, partner, 'other'
        return None

    def _said_for_whom(self):
        """Para quién dijo que era el pedido, en lo que escribió este chat en las últimas
        6 horas («te hago el pedido para X», «pedido de X»). '' si no lo dijo."""
        self.ensure_one()
        msgs = self.env['mail.message'] if not self.channel_id else \
            self.env['mail.message'].sudo().search([
            ('model', '=', 'discuss.channel'), ('res_id', '=', self.channel_id.id),
            ('author_id', '=', self.partner_id.id),
            ('date', '>=', fields.Datetime.now() - timedelta(hours=6))],
                order='id desc', limit=12)
        texts = [self.incoming_text or ''] + [
            re.sub(r'<[^>]+>', ' ', m.body or '') for m in msgs]
        for text in texts:
            hit = re.search(r'pedido\s+(?:es\s+)?(?:para|de|del)\s+(?:la\s+|el\s+)?(.{4,90})',
                            text or '', re.I)
            if hit:
                said = re.split(r'\s+(?:gracias|por favor|porfa)\b|[.\n]', hit.group(1),
                                flags=re.I)[0].strip(' ,-_')
                if len(said) >= 4:
                    return said[:90]
        return ''

    def _site_order(self, scope, site):
        """El último pedido confirmado cuya dirección de entrega coincide con el nombre de
        sede que escribió el cliente, o vacío si ese nombre no es una dirección de la cuenta
        (el nombre de una persona, un sector)."""
        SO = self.env['sale.order'].sudo()
        words = [w for w in re.findall(r'[a-zñ]{4,}', cc._norm(site or ''))
                 if w not in ('para', 'sede', 'local', 'pedido', 'sucursal')]
        if not words:
            return SO
        recent = SO.search(scope + [('state', 'in', ('sale', 'done'))],
                           order='date_order desc', limit=60)
        hit = recent.filtered(lambda o: any(
            w in cc._norm(o.partner_shipping_id.name or '') for w in words))[:1]
        if hit:
            return hit
        # v1.109.4 — Por la dirección de la sede («para SobreMonte 999» = Río 2 de Conbra).
        return recent.filtered(lambda o: o.partner_shipping_id.street and cc.site_matches(
            site, o.partner_shipping_id.street))[:1]

    def _order_scope(self):
        company = self.client_id
        if self.direction != 'out' and self.partner_id:
            return cc.order_scope(self.env, self.partner_id)
        return [('partner_id', 'child_of', company.id)]

    def _build_order(self, config, verdict, products):
        self._build_order_inner(config, verdict, products)
        self._apply_delivery(verdict)

    def _apply_delivery(self, verdict):
        """v1.108.1 — Igual que Claudio (create_sale_order): si el cliente dice que lo
        retira («pueden buscar eso?», «paso a buscarlo»), el pedido queda «Retira en planta»,
        sin renglón de envío y con el método «Retirar en el Local» (caso Rochester S08138)."""
        self.ensure_one()
        if str((verdict or {}).get('entrega') or '').strip().lower() != 'retiro':
            return
        orders = (self.order_id | self.extra_order_ids).filtered(
            lambda o: o.state in ('draft', 'sent', 'sale'))
        carrier = self.env['delivery.carrier'].sudo().search(
            [('name', 'ilike', 'retirar')], limit=1) if 'delivery.carrier' in self.env else False
        for order in orders:
            ship = order.order_line.filtered(
                lambda l: l.product_id.default_code == 'Delivery_007'
                or getattr(l, 'is_delivery', False))
            if order.state == 'sale':
                ship.write({'price_unit': 0.0, 'product_uom_qty': 0.0})
            else:
                ship.unlink()
            vals = {'cristal_delivery_mode': 'retiro'}
            if carrier and 'carrier_id' in order._fields:
                vals['carrier_id'] = carrier.id
            order.with_context(from_cristal_agent=True).write(vals)
        if orders:
            self.note = ('retira en planta, sin envío. ' + (self.note or ''))[:250]

    def _build_order_inner(self, config, verdict, products):
        """Deja una cotización en borrador con los renglones reconocidos. Copia cliente,
        direcciones, lista de precios y posición fiscal del último pedido de la cuenta."""
        self.ensure_one()
        groups = cc.split_by_site(verdict)
        scope = self._order_scope()
        if len(groups) <= 1:
            matched, unknown = cc.split_items(verdict, products)
            self.unmatched_text = '\n'.join(unknown) or False
            site = groups[0][0] if groups else ''
            hit = self._find_site(site, scope) if site else None
            if site and not (hit and hit[2]):
                hit = None      # no es una sede ni una cuenta: pedido común, con aviso
            # v1.93 — «me agregás 5 rejillas»: se suma a la cotización que ya se le armó.
            if ca.is_auto(config):
                if verdict.get('suma_al_anterior') and self._change_open_order(verdict, products):
                    return
            elif (verdict.get('suma_al_anterior') and matched
                    and self._add_to_previous(matched)):
                return
            # v1.93 — lo que el borrador le ofrece va como opcional en la cotización.
            options = []
            push = verdict.get('_push')
            raw = [s for s in (verdict.get('sugeridos') or []) if isinstance(s, dict)]
            if ca.is_auto(config) and raw:
                # También vale lo que encontró buscando en el catálogo.
                push = list(push or []) + [p for p in products if p not in (push or [])]
            if push and raw:
                picked, _u = cc.split_items({'items': raw}, list(push))
                why = {}
                for s in raw:
                    try:
                        why[int(s.get('product_id'))] = str(s.get('motivo') or '')[:120]
                    except (TypeError, ValueError):
                        pass
                asked = {p.id for p, _q in matched}
                options = [(p, q, 0.0, why.get(p.id, '')) for p, q in picked
                           if p.id not in asked][:2]
            self._make_order(config, matched, unknown, suggested=options,
                             site=site or None, hit=hit)
            return
        # v1.90 — Un mensaje con pedidos para varias sedes: una cotización por sede.
        # v1.91 — Pero solo si el nombre ES una dirección de entrega de la cuenta. «Fede» o
        # «para Lety» son personas (B58 armó una 2ª cotización con envío pago): eso va en el
        # mismo pedido, con un título. Los bloques sin sede reconocida se juntan en uno solo.
        # v1.93 — La sede también puede ser otro local de la misma empresa (la encargada de
        # una cooperativa pasa los pedidos de todos los dispensarios) u otra cuenta.
        real, loose, hits = [], [], {}
        for site, sub in groups:
            hit = self._find_site(site, scope) if site else None
            if hit and hit[2]:
                hits[site] = hit
                real.append((site, sub))
            else:
                loose.append((site, sub))
        orders, missing = self.env['sale.order'], []
        if loose:
            main, sections, unknown_all = [], [], []
            for site, sub in loose:
                matched, unknown = cc.split_items(sub, products)
                missing += [f"{site}: {u}" if site else u for u in unknown]
                unknown_all += [f"{site}: {u}" if site else u for u in unknown]
                if site:
                    sections.append((site, matched))
                else:
                    main += matched
            self.order_id = False
            self._make_order(config, main, unknown_all, sections=sections)
            orders |= self.order_id
        for site, sub in real:
            matched, unknown = cc.split_items(sub, products)
            missing += [f"{site}: {u}" if site else u for u in unknown]
            self.order_id = False
            self._make_order(config, matched, unknown, site=site, hit=hits.get(site))
            orders |= self.order_id
        self.unmatched_text = '\n'.join(missing) or False
        self.order_id = orders[:1].id or False
        self.extra_order_ids = [(6, 0, orders[1:].ids)]

    def _add_to_previous(self, matched):
        """Suma renglones a la cotización que este chat ya tenía armada (últimas 48 h) y
        todavía no se confirmó. Devuelve True si lo hizo."""
        self.ensure_one()
        if not self.channel_id:
            return False
        prior = self.sudo().search([
            ('channel_id', '=', self.channel_id.id), ('id', '!=', self.id),
            ('order_id', '!=', False),
            ('create_date', '>=', fields.Datetime.now() - timedelta(hours=48))],
            order='id desc', limit=5)
        orders = (prior.mapped('order_id') | prior.mapped('extra_order_ids')).sorted('id', reverse=True)
        if len(prior[:1].extra_order_ids):
            return False        # varias sedes: no se adivina a cuál sumar
        order = orders[:1]
        if not order:
            return False
        if order.state not in ('draft', 'sent'):
            self.note = (f"pide sumar a {order.name}, que ya está confirmada: va en una "
                         f"cotización aparte. " + (self.note or ''))[:250]
            return False
        have = {l.product_id.id: l for l in order.order_line if not l.display_type}
        cmds = []
        for product, qty in matched:
            line = have.get(product.id)
            if line:
                cmds.append((1, line.id, {'product_uom_qty': line.product_uom_qty + qty}))
            else:
                cmds.append((0, 0, {'product_id': product.id, 'product_uom_qty': qty}))
        order.sudo().with_context(from_cristal_agent=True).write({'order_line': cmds})
        self._refresh_shipping(order)
        self.order_id = order.id
        self.note = (f"sumado a {order.name} (ya armada), total "
                     f"{cc._money(order.amount_total)}. " + (self.note or ''))[:250]
        return True

    def _refresh_shipping(self, order):
        """Si con lo sumado el pedido pasa el mínimo, el envío queda sin cargo."""
        ICP = self.env['ir.config_parameter'].sudo()
        free_from = float(ICP.get_param('cristal_agent.client_draft_free_shipping_from') or 65000)
        ship = order.order_line.filtered(
            lambda l: l.product_id.default_code == 'Delivery_007' and l.price_unit > 0)
        if ship and free_shipping_always(order.partner_id):
            ship.write({'price_unit': 0.0})
        elif ship and (order.amount_total - sum(ship.mapped('price_total'))) >= free_from:
            ship.write({'price_unit': 0.0})

    def _swap_out_of_stock(self, rows, swaps):
        """v1.103 — [(producto, cantidad)] con lo que no alcanza el stock cambiado por su
        reemplazo directo (cc.direct_alternative). Anota en `swaps` [(original, reemplazo)].
        Lo que no tiene reemplazo queda igual (y el aviso de stock va para Joaco)."""
        if not rows:
            return rows
        try:
            stock = cc.stock_by_product(self.env, self.env['product.product'].sudo().browse(
                [p.id for p, _q in rows]))
            out = []
            for product, qty in rows:
                if product.id in stock and stock[product.id] < qty:
                    alt = cc.direct_alternative(self.env, product, qty)
                    if alt:
                        swaps.append((product, alt))
                        out.append((alt, qty))
                        continue
                out.append((product, qty))
            return out
        except Exception:  # noqa: BLE001
            if pc._test(self.env) is not None:
                raise
            _logger.exception("Borradores de empresas: no pude revisar reemplazos de stock")
            return rows

    def _reposition_options(self, order, scope, matched, offered, max_items=4):
        """v1.108.1 — Joaco (15/12/2026): el pedido va TAL CUAL lo pide y, como opcionales
        de la cotización, lo que la cuenta llevó otras veces y esta vez no pidió (le puede
        hacer falta reponer). Sale del historial, no del modelo: a un bar no se le sugiere
        jabón para la ropa si nunca lo llevó. Devuelve [(producto, cantidad, 0, motivo)]."""
        self.ensure_one()
        if not order or 'sale.order.option' not in self.env:
            return []
        SOL = self.env['sale.order.line'].sudo()
        since = fields.Datetime.now() - timedelta(days=150)
        skip = {p.id for p, _q in matched} | {p.id for p, _q, _d, _w in offered} | \
            set(order.order_line.mapped('product_id').ids)
        stats = {}
        for line in SOL.search([
                ('order_id', 'in', self.env['sale.order'].sudo().search(
                    scope + [('state', 'in', ('sale', 'done')), ('date_order', '>=', since)],
                    limit=60).ids),
                ('display_type', '=', False), ('product_id', '!=', False),
                ('product_uom_qty', '>', 0)]):
            product = line.product_id
            if product.id in skip or not product.sale_ok or product.type == 'service' \
                    or getattr(line, 'is_delivery', False) \
                    or (product.default_code or '').startswith('Delivery') \
                    or re.search(r'dispenser|porta ?rollo|cabo|balde|escobill|secador|carro|'
                                 r'mopa|pulverizador|gatillo', cc._norm(product.name or '')):
                continue   # equipamiento: no se repone
            seen = stats.setdefault(product, {'orders': set(), 'last': line.order_id.date_order,
                                              'qty': line.product_uom_qty})
            seen['orders'].add(line.order_id.id)
            if line.order_id.date_order >= seen['last']:
                seen['last'], seen['qty'] = line.order_id.date_order, line.product_uom_qty
        if not stats:
            return []
        stock = cc.stock_by_product(self.env, self.env['product.product'].sudo().browse(
            [p.id for p in stats]))
        ranked = sorted(stats.items(), key=lambda kv: (-len(kv[1]['orders']), kv[1]['last']))
        Option = self.env['sale.order.option'].sudo().with_company(order.company_id)
        out = []
        for product, seen in ranked:
            if len(out) >= max_items:
                break
            if getattr(product, 'is_storable', True) and stock.get(product.id, 0) <= 0:
                continue
            qty = seen['qty'] or 1
            price = product.lst_price
            try:
                if order.pricelist_id:
                    price = order.pricelist_id._get_product_price(product, qty)
            except Exception:  # noqa: BLE001
                pass
            Option.create({'order_id': order.id, 'product_id': product.id,
                           'name': product.display_name, 'quantity': qty,
                           'uom_id': product.uom_id.id, 'price_unit': price})
            times = len(seen['orders'])
            out.append((product, qty, 0.0,
                        f"reposición: lo llevó {times} {'vez' if times == 1 else 'veces'}, "
                        f"último {seen['last']:%d/%m}"))
        return out

    def _make_order(self, config, matched, unknown=None, suggested=None, site=None,
                    sections=None, hit=None):
        """Crea la cotización en borrador. `matched` es [(producto, cantidad)]: van como renglones.
        `suggested` es [(producto, cantidad, descuento %, motivo)]: van como OPCIONALES
        (sale.order.option), nunca como renglón, para que el cliente los sume si quiere;
        quedan anotados para Joaco. `sections` es [(título, [(producto, cantidad)])]: bloques
        del mismo pedido que van debajo de un título (para quién es)."""
        self.ensure_one()
        unknown, suggested = unknown or [], suggested or []
        sections = [(t, rows) for t, rows in (sections or []) if rows]
        company = self.client_id
        if not (matched or sections) or not company:
            return
        SO = self.env['sale.order'].sudo()
        # v1.89 — En un grupo con varios locales (Dill), el pedido es del local que escribe:
        # se copia SU último pedido, no el último de toda la empresa (B27 del 30/11 salió a
        # nombre de Fishy siendo de Parla). Los seguimientos nuestros van a la empresa.
        scope = self._order_scope()
        last = SO.search(scope + [('state', 'in', ('sale', 'done'))],
                         order='date_order desc', limit=1)
        site_flag, ship_to = '', False
        if site and hit and hit[2]:
            # v1.93 — el mensaje dice para quién es: otra sede de la empresa u otra cuenta.
            h_order, h_partner, where = hit
            if where == 'other':
                company = h_partner.commercial_partner_id
                scope = [('partner_id', 'child_of', company.id)]
                last = h_order
                site_flag = (f"OJO: el pedido es para {company.name} (lo nombra el mensaje), "
                             f"no para la cuenta de quien escribe")
                if not last and ca.is_auto(config) and self._first_order(
                        config, matched, sections, unknown, partner=h_partner):
                    return
                if not last:
                    self.note = (f"Pide para {company.name}, que no tiene pedidos anteriores: "
                                 f"cargalo a mano. " + (self.note or ''))[:250]
                    return
                if (h_partner.type in ('delivery', 'other') and h_partner.parent_id
                        and last.partner_shipping_id != h_partner):
                    ship_to = h_partner     # v1.102 — se entrega en la sede que nombra
            elif h_order:
                last = h_order
            else:
                # Sede de la empresa sin pedidos propios: se copia el último de la empresa y
                # se entrega en esa sede.
                last = SO.search([('partner_id', 'child_of', company.id),
                                  ('state', 'in', ('sale', 'done'))],
                                 order='date_order desc', limit=1)
                ship_to = h_partner
                site_flag = f"primera vez que se arma un pedido para «{h_partner.name}»"
        if not last:
            if ca.is_auto(config) and self._first_order(config, matched, sections, unknown):
                return
            # v1.102 — antes se perdía en silencio (el pedido de Rita en B375).
            self.note = (f"Un pedido{' para ' + site if site else ''} no se pudo armar: la cuenta "
                         f"no tiene pedidos anteriores para copiar. Cargalo a mano. "
                         + (self.note or ''))[:250]
            return
        if site and not (hit and hit[2]):
            # La sede se reconoce por el nombre de la dirección de entrega de sus pedidos.
            hit = self._site_order(scope, site)
            if hit:
                last = hit
            else:
                site_flag = f"no reconocí la sede «{site}»: revisá la dirección de entrega"
        # v1.103 — Lo que no tiene stock va con su reemplazo directo, sin preguntar.
        swaps = []
        matched = self._swap_out_of_stock(matched, swaps)
        sections = [(t, self._swap_out_of_stock(rows, swaps)) for t, rows in sections]
        lines = [(0, 0, {'product_id': p.id, 'product_uom_qty': q}) for p, q in matched]
        for title, rows in sections:
            lines.append((0, 0, {'display_type': 'line_section', 'name': title[:60]}))
            lines += [(0, 0, {'product_id': p.id, 'product_uom_qty': q}) for p, q in rows]
            matched = matched + rows
        owner = cc.owner_user(config)
        SO = SO.with_company(last.company_id)
        # Lista que la cuenta tiene HOY (Sergio 22/12/2026): con la del último pedido, una
        # empresa que pasó de L.E 2 a L.E 1 seguía saliendo con el descuento de L.E 2.
        own_list = (last.partner_id.with_company(last.company_id).property_product_pricelist
                    or last.pricelist_id)
        vals = {
            'company_id': last.company_id.id,
            'partner_id': last.partner_id.id,
            'partner_invoice_id': last.partner_invoice_id.id,
            'partner_shipping_id': (ship_to or last.partner_shipping_id).id,
            'pricelist_id': own_list.id,
            'fiscal_position_id': last.fiscal_position_id.id or False,
            'payment_term_id': last.payment_term_id.id or False,
            'team_id': last.team_id.id or False,
            'user_id': owner.id or last.user_id.id,
            'origin': f"WhatsApp empresas {self.name}" + (f" ({site})" if site else ''),
            'order_line': lines,
        }
        order = SO.with_context(from_cristal_agent=True, mail_create_nosubscribe=True).create(vals)
        offered = []
        if suggested and 'sale.order.option' in self.env:
            Option = self.env['sale.order.option'].sudo().with_company(last.company_id)
            for product, qty, discount, why in suggested:
                try:
                    with self.env.cr.savepoint():
                        price = product.lst_price
                        try:
                            if order.pricelist_id:
                                price = order.pricelist_id._get_product_price(product, qty)
                        except Exception:  # noqa: BLE001
                            pass
                        Option.create({
                            'order_id': order.id, 'product_id': product.id,
                            'name': product.display_name, 'quantity': qty,
                            'uom_id': product.uom_id.id, 'price_unit': price,
                            'discount': discount or 0.0})
                    offered.append((product, qty, discount, why))
                except Exception:  # noqa: BLE001
                    if pc._test(self.env) is not None:
                        raise
                    _logger.exception("Borradores de empresas: no pude cargar el opcional %s",
                                      product.display_name)
        try:
            with self.env.cr.savepoint():
                offered += self._reposition_options(order, scope, matched, offered)
        except Exception:  # noqa: BLE001
            if pc._test(self.env) is not None:
                raise
            _logger.exception("Borradores de empresas: no pude sumar la reposición a %s", order.name)
        suggested = offered
        flags = [site_flag] if site_flag else []
        flags += [f"cambié {a.display_name[:40]} por {b.display_name[:40]} (sin stock; "
                  f"reemplazo directo)" for a, b in swaps]
        try:
            with self.env.cr.savepoint():
                flags += self._add_shipping(order, last, company)
        except Exception:  # noqa: BLE001 — sin renglón de envío la cotización sirve igual
            _logger.exception("Borradores de empresas: no pude sumar el envío a %s", order.name)
        # Avisos que no dependen del modelo: producto nuevo para la cuenta y falta de stock.
        try:
            bought = cc.purchase_counts(self.env, company, months=24, scope=scope)
            stock = cc.stock_by_product(self.env, self.env['product.product'].sudo().browse(
                [p.id for p, _q in matched]))
            for product, qty in matched:
                name = (product.display_name or '')[:50]
                if product.id not in bought and product not in [b for _a, b in swaps]:
                    flags.append(f"nuevo para la cuenta: {name}")
                if product.id in stock and stock[product.id] < qty and getattr(
                        product, 'is_storable', True):
                    # Va primero: la nota se corta a los 250 caracteres.
                    flags.insert(0, f"falta stock de {name} (pide {qty:g}, hay "
                                    f"{stock[product.id]:g}) sin reemplazo directo: decidí vos")
        except Exception:  # noqa: BLE001
            _logger.exception("Borradores de empresas: no pude revisar los avisos de %s", order.name)
        if flags:
            self.note = ('; '.join(flags) + '. ' + (self.note or ''))[:250]
        if self.direction == 'out':
            body = _("Cotización armada para un seguimiento nuestro (%s). Motivo:") % self.name
        else:
            body = _("Cotización armada desde el WhatsApp de empresas (%s). El cliente escribió:") % self.name
        body += "<br/>" + pc._escape(self.incoming_text or '').replace('\n', '<br/>')
        if suggested:
            rows = [f"{q:g} x {p.display_name}"
                    + (f" · CHICHE {d:g}% off" if d else '') + (f" · {w}" if w else '')
                    for p, q, d, w in suggested]
            body += "<br/><b>" + _("Ofrecido como opcional (no lo pidió):") + "</b><br/>" + \
                    "<br/>".join(pc._escape(r) for r in rows)
            self.suggested_text = '\n'.join(rows)
        if flags:
            body += "<br/><b>" + _("A revisar:") + "</b> " + pc._escape('; '.join(flags))
        if unknown:
            body += "<br/><b>" + _("Sin identificar (no se cargó):") + "</b><br/>" + \
                    "<br/>".join(pc._escape(u) for u in unknown)
        try:
            from markupsafe import Markup
            order.message_post(body=Markup(body), subtype_xmlid='mail.mt_note')
        except Exception:  # noqa: BLE001
            _logger.exception("Borradores de empresas: no pude dejar la nota en %s", order.name)
        self.order_id = order.id

    def _add_shipping(self, order, last, company):
        """Renglón de envío con el criterio de Joaco: solo si la cuenta recibe a domicilio
        (su último pedido lo tenía); gratis desde el mínimo, y si no, lo último que pagó de
        envío. Devuelve los avisos para la nota."""
        ICP = self.env['ir.config_parameter'].sudo()
        Product = self.env['product.product'].sudo()
        ship = Product.search([('default_code', '=', 'Delivery_007')], limit=1) \
            or Product.browse(int(ICP.get_param('cristal_agent.client_draft_shipping_product_id') or 5)).exists()
        if not ship:
            return []
        if ship not in last.order_line.mapped('product_id'):
            # v1.108.1 — Parla 2 (S08286): los dos últimos pedidos salieron sin renglón de
            # envío (iban con otro) y el nuevo quedó sin envío. Vale si ALGUNO de sus últimos
            # 5 pedidos a esa dirección lo llevó.
            recent = self.env['sale.order'].sudo().search([
                ('partner_id', 'child_of', company.id), ('state', 'in', ('sale', 'done')),
                ('partner_shipping_id', '=', order.partner_shipping_id.id)],
                order='date_order desc', limit=5)
            if ship not in recent.order_line.mapped('product_id'):
                return []
        free_from = float(ICP.get_param('cristal_agent.client_draft_free_shipping_from') or 65000)
        always = free_shipping_always(company)
        if always or order.amount_total >= free_from:
            price = 0.0
        else:
            paid = self.env['sale.order.line'].sudo().search([
                ('order_id.partner_id', 'child_of', company.id),
                ('order_id.state', 'in', ('sale', 'done')),
                ('product_id', '=', ship.id), ('price_unit', '>', 0)], order='id desc', limit=1)
            price = paid.price_unit or 5000.0
        order.write({'order_line': [(0, 0, {
            'product_id': ship.id, 'product_uom_qty': 1, 'price_unit': price,
            'sequence': 999})]})
        added = order.order_line.filtered(lambda l: l.product_id == ship)[-1:]
        if added and added.price_unit != price:
            added.price_unit = price
        money = f"$ {price:,.0f}".replace(',', '.')
        if always:
            return ["envío sin cargo (acuerdo de la cuenta)"]
        return ["envío sin cargo" if not price else f"envío {money} (no llega al mínimo)"]

    def _ask_owner(self, config, corrected=False, extra=''):
        self.ensure_one()
        via, mail_id = 'screen', False
        # Lo que Joaco ya está conversando por WhatsApp se le sigue contestando por ahí.
        talking = corrected and self.notify_via == 'whatsapp'
        if talking or (self.kind in cc.NOTIFY_KINDS and config.client_draft_notify_whatsapp):
            # Un reclamo le llega siempre, aunque haya que usar una plantilla.
            ok, mail_id = cc.tell_owner(self.env, config,
                                        cc.owner_text(self, corrected) + (extra or ''),
                                        urgent=(self.kind in cc.URGENT_KINDS and not corrected))
            if ok:
                via = 'whatsapp'
        self.write({'state': 'pending', 'asked_at': fields.Datetime.now(),
                    'notify_via': via, 'notify_mail_message_id': mail_id or False,
                    'correction_text': False})

    def _apply_correction(self, config, send=False, extra=''):
        """Reescribe el borrador con lo que pidió Joaco. send=True: además lo manda sin
        volver a preguntar («decile tal cosa y mandalo»)."""
        self.ensure_one()
        verdict, _products = cc.build_draft(self.env, config, self,
                                            correction=self.correction_text)
        text = (verdict.get('borrador') or '').strip()
        if not text:
            self.write({'state': 'pending', 'correction_text': False})
            cc.tell_owner(self.env, config, f"No pude aplicar la corrección a {self.name}. "
                                            f"Mandámela de nuevo o contestale vos.")
            return
        vals = {'draft_text': text}
        if (verdict.get('nota') or '').strip():
            vals['note'] = verdict['nota'].strip()[:250]
        self.write(vals)
        if send:
            self.write({'state': 'pending', 'correction_text': False})
            self.send_to_client()
            if extra:
                cc.tell_owner(self.env, config, extra.strip())
        else:
            self._ask_owner(config, corrected=True, extra=extra)

    # ───────────────────────── salida ─────────────────────────
    def send_to_client(self, auto=False):
        """Manda el borrador al cliente. Solo se llama con el OK de Joaco."""
        self.ensure_one()
        config = self.env['cristal.agent.config'].sudo().get_active()
        if not auto:
            self._check_admin(also=cc.owner_user(config))
        self = self.sudo()
        test = pc._test(self.env)
        if test is None:
            # Nadie más puede estar mandando este mismo borrador (botón y «dale» a la vez).
            try:
                with self.env.cr.savepoint():
                    self.env.cr.execute(
                        "SELECT id FROM cristal_agent_client_draft "
                        "WHERE id = %s FOR UPDATE NOWAIT", (self.id,))
            except Exception:  # noqa: BLE001
                raise UserError(_("%s se está procesando en este momento. Probá de nuevo "
                                  "en unos segundos.") % self.name)
            self.invalidate_recordset(['state', 'draft_text'])
        if self.state != 'pending':
            raise UserError(_("%s ya no está esperando el OK.") % self.name)
        text = (self.draft_text or '').strip()
        if not text:
            raise UserError(_("El borrador está vacío."))
        account = self.wa_account_id or config.client_draft_wa_account_id
        by_whatsapp = self.notify_via == 'whatsapp'
        if self.direction == 'out':
            return self._send_outbound(config, account, text, by_whatsapp)
        if self._answered_after_inbound(config):
            # Alguien ya le contestó a mano después de su mensaje: este borrador quedó viejo.
            self._close('handled', "Ya se le había contestado a mano: no se mandó.",
                        keep_order=True)
            if by_whatsapp:
                cc.tell_owner(self.env, config,
                              f"{self.name} no salió: a {self.client_name} ya se le contestó "
                              f"a mano después de su mensaje.")
            return False
        if pc._test(self.env) is None and not pc._window_open(
                self.env, account, self.mobile_number):
            self.write({'state': 'error', 'resolved_at': fields.Datetime.now(),
                        'resolution': "Pasaron más de 24 h desde el último mensaje del cliente."})
            if by_whatsapp:
                cc.tell_owner(self.env, config,
                              f"{self.name} NO salió: pasaron más de 24 h desde el último "
                              f"mensaje de {self.client_name}. Contestale desde el celular.")
            return False
        # v1.108.1 — Joaco (15/12/2026): la cotización va como PDF adjunto, no como link.
        # Si el PDF no se puede armar, queda el link como antes.
        files = self._quote_pdf_files()
        if not files:
            text = text + self._quote_link_text()
        invs = self.invoice_ids.sudo().sorted(lambda m: (m.invoice_date or fields.Date.today(), m.id))
        inv_files = self.env['ir.attachment']
        if len(invs) > 1:
            # v1.109.9 — Joaco (29/12/2026): varias facturas van en UN solo PDF.
            try:
                inv_files = cc.invoices_pdf(self.env, invs, invs[:1].commercial_partner_id.name or '')
            except Exception:  # noqa: BLE001
                _logger.exception("Borradores de empresas: no pude juntar las facturas en un PDF")
        if not inv_files:
            for inv in invs:
                try:
                    inv_files |= cc.invoice_pdf(self.env, inv)
                except Exception:  # noqa: BLE001
                    _logger.exception("Borradores de empresas: no pude generar el PDF de %s",
                                      inv.name)
            if len(inv_files) < len(invs):
                inv_files = self.env['ir.attachment']
        files |= inv_files
        if invs and inv_files and self.send_delivery_proof:
            # v1.109.5 — el remito firmado; desde 1.109.9 solo si el cliente lo pidió.
            for inv in invs:
                try:
                    files |= cc.delivery_proofs(self.env, inv)
                except Exception:  # noqa: BLE001
                    _logger.exception("Borradores de empresas: no pude sumar el remito de %s",
                                      inv.name)
        if invs and not inv_files:
            self.write({'state': 'error', 'resolved_at': fields.Datetime.now(),
                        'resolution': "No pude generar el PDF de una factura: no se mandó."})
            if by_whatsapp:
                cc.tell_owner(self.env, config,
                              f"{self.name} NO salió a {self.client_name}: no pude generar el "
                              f"PDF de la factura. Mandásela vos.")
            return False
        res = pc.wa_send(self.env, self.channel_id, account, self.mobile_number, text,
                         attachments=files)
        now = fields.Datetime.now()
        if not res.get('ok'):
            self.write({'state': 'error', 'resolved_at': now,
                        'resolution': ("No salió: " + (res.get('error') or ''))[:250]})
            if by_whatsapp:
                cc.tell_owner(self.env, config,
                              f"{self.name} NO salió a {self.client_name}: "
                              f"{res.get('error') or 'error de WhatsApp'}. Contestale vos.")
            return False
        self.write({'state': 'sent', 'resolved_at': now, 'sent_text': text,
                    'resolution': ("Enviado solo (modo autónomo)." if auto
                                   else "Enviado con el OK de Joaco.")})
        self.activity_ids.action_done()
        if test is None:
            # El WhatsApp ya salió: que quede asentado pase lo que pase después.
            self.env.cr.commit()
        if auto:
            # v1.98 — etapa 3: el pedido que pasa la lista de control se confirma solo.
            try:
                with self.env.cr.savepoint():
                    self._auto_confirm(config)
                if test is None:
                    self.env.cr.commit()
            except Exception:  # noqa: BLE001
                if test is not None:
                    raise
                _logger.exception("Borradores de empresas: no pude confirmar solo %s", self.name)
                self.confirm_block = "falló la confirmación automática: confirmalo a mano"
            # Con una cotización para confirmar el aviso sale siempre; lo demás, si Joaco
            # tiene el chat abierto (si no, lo ve en la pantalla).
            # v1.108 — En modo autónomo solo se avisa lo que tiene que hacer una persona; el
            # resto va en un único resumen al cierre del día.
            if not ca.is_auto(config):
                cc.tell_owner(self.env, config, cc.auto_text(self, text),
                              urgent=bool(self.kind == 'pedido' and self.order_id))
            elif self.person_todo:
                cc.tell_owner(self.env, config,
                              f"Empresas, para resolver de {self.client_name}: "
                              f"{self.person_todo}\nEscribió: «{(self.incoming_text or '')[:250]}»\n"
                              f"Ya le contesté: «{text[:250]}»", urgent=True)
        if by_whatsapp:
            cc.tell_owner(self.env, config,
                          f"Enviado a {self.client_name} ({self.name}):\n«{text}»")
        return True

    # ───────────────────────── seguimientos nuestros (salientes) ─────────────────────────
    def _send_outbound(self, config, account, text, by_whatsapp):
        """Manda un seguimiento que arrancamos nosotros. Si el cliente escribió en las últimas
        24 h sale como texto común; si no, por la plantilla aprobada de la cuenta."""
        self.ensure_one()
        test = pc._test(self.env)
        # v1.105 — Entre que se armó y el «dale» alguien pudo haber hablado con el cliente.
        since = self.asked_at or self.create_date
        talked = since and self._outbound_chat_since(
            self.client_id, self.mobile_number, since, since)
        if talked:
            self._close('handled', f"No salió: {talked}.", keep_order=True)
            if by_whatsapp:
                cc.tell_owner(self.env, config,
                              f"{self.name} no salió: {self.client_name} {talked}.")
            return False
        text = text + self._quote_link_text()
        one_line = ' '.join((text or '').split())
        res, via = {}, ''
        channel = self.channel_id or pc._channel_for(self.env, account, self.mobile_number)
        if test is not None:
            test.setdefault('sent', []).append({'to': self.mobile_number, 'text': text})
            res, via = {'ok': True}, 'prueba'
        elif channel and pc._window_open(self.env, account, self.mobile_number):
            # Como texto común el saludo no lo pone ninguna plantilla: va adelante.
            res = pc.wa_send(self.env, channel, account, self.mobile_number,
                             f"Hola {cc.greeting_name(self)}, ¿cómo estás? {text}")
            via = 'texto'
        else:
            template = self.env['whatsapp.template'].sudo().search([
                ('template_name', '=', cc.OUT_TEMPLATE), ('wa_account_id', '=', account.id),
                ('status', '=', 'approved')], limit=1)
            if not template:
                # No es un error del borrador: queda esperando y se le dice por qué.
                msg = (f"{self.name} todavía no puede salir solo: la plantilla del WhatsApp de "
                       f"empresas sigue en revisión en Meta. Mandáselo vos a {self.client_name} "
                       f"({self.mobile_number}):\n«{text}»")
                if by_whatsapp:
                    cc.tell_owner(self.env, config, msg)
                self.resolution = "Esperando la plantilla de Meta: mandarlo a mano."
                return False
            try:
                from ..services.tool_registry import ToolRegistry
                from ..services import tools  # noqa: F401
                tool = ToolRegistry.get('send_whatsapp_template')
                res = tool.execute(
                    env=self.env(context=dict(self.env.context, from_cristal_agent=True)),
                    run=None, partner_id=self.partner_id.id, template_name=cc.OUT_TEMPLATE,
                    variables=[cc.greeting_name(self), one_line[:900]],
                    wa_account_id=account.id) or {}
            except Exception as e:  # noqa: BLE001
                _logger.exception("Seguimiento %s: falló la plantilla", self.name)
                res = {'ok': False, 'error': str(e)[:200]}
            via = 'plantilla'
        now = fields.Datetime.now()
        if not res.get('ok') or res.get('error'):
            if res.get('error') == 'TEMPLATE_POLICY':
                # La política de plantillas lo frenó: no es un error, hoy no corresponde.
                why = (res.get('message') or '').split(': ', 1)[-1].split(' No escales')[0]
                self._close('no_reply', f"No salió por la política de envíos: {why}")
                if by_whatsapp:
                    cc.tell_owner(self.env, config,
                                  f"{self.name} no salió a {self.client_name}: {why}")
                return False
            err = res.get('message') or res.get('error') or 'error de WhatsApp'
            self.write({'state': 'error', 'resolved_at': now,
                        'resolution': ("No salió: " + str(err))[:250]})
            if by_whatsapp:
                cc.tell_owner(self.env, config, f"{self.name} NO salió a {self.client_name}: "
                                                f"{str(err)[:200]}. Escribile vos.")
            return False
        self.write({'state': 'sent', 'resolved_at': now, 'sent_text': text,
                    'resolution': f"Seguimiento enviado con el OK de Joaco ({via})."})
        self.activity_ids.action_done()
        if test is None:
            self.env.cr.commit()
            self._register_inst_contact(text)
        return True

    @api.model
    def _promo_allowed(self, company):
        """Un solo mensaje con promoción (chiche) por cliente por mes."""
        if not company:
            return False
        since = fields.Datetime.now() - timedelta(days=30)
        return not self.sudo().search_count([
            ('client_id', '=', company.id), ('direction', '=', 'out'), ('state', '=', 'sent'),
            ('suggested_text', 'ilike', 'CHICHE'), ('resolved_at', '>=', since)], limit=1)

    def _quote_pdf_files(self):
        """El PDF de cada cotización abierta del borrador, para mandar adjunto (en la
        ventana de 24 h WhatsApp acepta archivos). Vacío si no corresponde mandarla (mismas
        reglas que el link) o si no se pudo generar."""
        self.ensure_one()
        Att = self.env['ir.attachment'].sudo()
        if pc._test(self.env) is not None or not self._quote_link_text():
            return Att
        import base64
        out = Att
        for order in (self.order_id | self.extra_order_ids).sudo().filtered(
                lambda o: o.state in ('draft', 'sent') and o.order_line):
            try:
                pdf, _ext = self.env['ir.actions.report'].sudo()._render_qweb_pdf(
                    'sale.action_report_saleorder', [order.id])
                out |= Att.create({
                    'name': f"Cotización {order.name}.pdf", 'type': 'binary',
                    'datas': base64.b64encode(pdf), 'res_model': 'sale.order',
                    'res_id': order.id, 'mimetype': 'application/pdf'})
            except Exception:  # noqa: BLE001
                _logger.exception("Borradores de empresas: no pude armar el PDF de %s",
                                  order.name)
                return Att
        return out

    def _quote_link_text(self):
        """El enlace al PDF de la cotización, para agregar al final del mensaje. Va como
        enlace porque sirve igual si el mensaje sale por plantilla (que no lleva adjuntos)."""
        self.ensure_one()
        order = self.order_id
        if not order or order.state not in ('draft', 'sent') or not order.order_line:
            return ''
        from ..services.owner_confirm import _order_pdf_link
        link = _order_pdf_link(order.sudo())
        return f" Te dejo la cotización acá: {link}" if link else ''

    def _register_inst_contact(self, text):
        """Deja asentado en el embudo institucional que se le escribió (si el módulo está):
        así la cuenta sale de la lista de llamadas y vuelve sola si no contesta."""
        self.ensure_one()
        if 'cristal.inst.call.wizard' not in self.env:
            return
        company = self.client_id
        if not company or not getattr(company, 'inst_is', False):
            return
        try:
            with self.env.cr.savepoint():
                # v1.106 — Joaco (14/12/2026): «todas estas gestiones deben tener un próximo
                # paso» y «otro mensaje, no llamada de una»: se sigue la cadena de avisos del
                # institucional (mensaje, segundo mensaje, recién ahí la llamada).
                person = self.partner_id
                sent = self._outbound_series(company)[0] + 1
                messages, gaps = self._outbound_cadence(company)
                wait = gaps[min(sent, len(gaps)) - 1]
                who = '' if person.is_company else f" a {person.name}"
                if self.greeting:
                    who = f" a {self.greeting}"
                wizard = self.env['cristal.inst.call.wizard'].sudo().create({
                    'partner_id': company.id, 'channel': 'whatsapp', 'result': 'whatsapp',
                    'next_step_text': (
                        f"{SECOND_STEP} (lo manda el 1199){who}" if sent < messages
                        else f"llamar{who} al {self.mobile_number} por la reposición"),
                    'next_date': self._next_step_date(wait, spread=sent >= messages),
                    'notes': f"Seguimiento por el WhatsApp de empresas ({self.name}): {text}"[:900]})
                wizard.action_confirm()
            if pc._test(self.env) is None:
                self.env.cr.commit()
        except Exception:  # noqa: BLE001
            if pc._test(self.env) is not None:
                raise
            _logger.exception("Seguimiento %s: no pude asentarlo en el embudo", self.name)

    @api.model
    def _outbound_cadence(self, company):
        """(cuántos mensajes van antes de la llamada, [días de espera después de cada uno]),
        de la cadena de avisos que Joaco puede cambiar en CRM → Institucional. Para quien se
        atrasa: mensaje, a los 5 días otro, a los 6 la llamada."""
        days, call_day = [], 0
        if 'cristal.inst.chain.step' in self.env:
            chain = company.inst_chain if company.inst_chain in ('atraso', 'reposicion') else (
                'reposicion' if company.inst_stage == 'pedido_formal' else 'atraso')
            for step in self.env['cristal.inst.chain.step'].sudo().search(
                    [('chain', '=', chain)], order='sequence, id'):
                if step.channel != 'whatsapp':
                    call_day = step.day
                    break
                days.append(step.day)
        days = days or [3, 8]
        call_day = call_day or days[-1] + 6
        gaps = [max(1, b - a) for a, b in zip(days, days[1:] + [call_day])]
        return len(days), gaps

    @api.model
    def _outbound_series(self, company):
        """Los mensajes que le mandamos a esta cuenta sin que contestara, desde su última
        compra: (cuántos, cuándo fue el último, qué decía). Cuenta los del bot y los que se
        asentaron a mano; una conversación la corta."""
        if 'cristal.inst.call' not in self.env or not company:
            return 0, False, ''
        limit = fields.Datetime.now() - timedelta(days=45)
        days, last, text = set(), False, ''
        for call in self.env['cristal.inst.call'].sudo().search(
                [('partner_id', '=', company.id), ('date', '>=', limit)],
                order='date desc, id desc', limit=20):
            if call.result in ('omitido', 'no_atendio'):
                continue
            day = fields.Datetime.context_timestamp(call, call.date).date()
            if call.result != 'whatsapp' or (
                    company.inst_last_order and day <= company.inst_last_order):
                break
            days.add(day)
            if not last:
                last, text = call.date, call.notes or ''
        return len(days), last, text

    @api.model
    def _next_step_date(self, days, spread=True):
        """Día hábil para un próximo paso. Con spread no se amontonan: hasta 5 por día (lo que
        hace una persona; lo que manda el bot no lo necesita)."""
        day = fields.Date.context_today(self) + timedelta(days=max(1, min(int(days or 1), 90)))
        Partner = self.env['res.partner'].sudo()
        for _i in range(20):
            if not spread:
                break
            if day.weekday() < 5 and Partner.search_count([
                    ('inst_is', '=', True), ('inst_custom_step', '!=', False),
                    ('inst_postponed_until', '=', day)]) < 5:
                break
            day += timedelta(days=1)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        return day

    def _register_inst_reply(self, verdict):
        """v1.105 — El cliente contestó: la cuenta queda con su próximo paso y su fecha, según
        lo que dijo. Un pedido deja el de seguir su cotización (se borra solo al confirmarla)."""
        self.ensure_one()
        company = self.client_id
        if ('cristal.inst.call.wizard' not in self.env or not company
                or not getattr(company, 'inst_is', False) or self.kind == 'derivar'):
            return
        data = verdict.get('proximo_paso')
        data = data if isinstance(data, dict) else {}
        step = ' '.join(str(data.get('paso') or '').split())[:200]
        try:
            days = int(float(data.get('dias') or 0))
        except (TypeError, ValueError):
            days = 0
        if self.order_id and self.order_id.state in ('draft', 'sent'):
            step, days = f"cerrar con el cliente la cotización {self.order_id.name}", 1
        if not step:
            return
        try:
            with self.env.cr.savepoint():
                today = fields.Date.context_today(self)
                when = self._next_step_date(days or 3)
                done = self.env['cristal.inst.call'].sudo().search_count([
                    ('partner_id', '=', company.id), ('channel', '=', 'whatsapp'),
                    ('result', '=', 'decisor'),
                    ('date', '>=', fields.Datetime.now() - timedelta(hours=12))], limit=1)
                if done:
                    # Ya se asentó esta charla: solo cambia el próximo paso.
                    company.sudo().with_context(inst_engine=True).write({
                        'inst_custom_step': step, 'inst_custom_set': today,
                        'inst_postponed_until': when})
                    self.env['cristal.inst.engine'].sudo().recompute(company.sudo())
                else:
                    self.env['cristal.inst.call.wizard'].sudo().create({
                        'partner_id': company.id, 'channel': 'whatsapp', 'result': 'decisor',
                        'next_step_text': step, 'next_date': when,
                        'notes': f"Escribió por el WhatsApp de empresas ({self.name}): "
                                 f"{self.incoming_text or ''}"[:900]}).action_confirm()
        except Exception:  # noqa: BLE001
            if pc._test(self.env) is not None:
                raise
            _logger.exception("Borradores de empresas: no pude dejar el próximo paso de %s",
                              self.name)

    @api.model
    def _outbound_skip_reason(self, company):
        """Por qué NO se le arma un seguimiento a esta cuenta, o '' si se puede. No depende
        del modelo: un reclamo reciente o un pedido de estos días lo frenan siempre."""
        now = fields.Datetime.now()
        if self.sudo().search_count([
                ('client_id', '=', company.id), ('kind', '=', 'reclamo'),
                ('create_date', '>=', now - timedelta(days=30))], limit=1):
            return "tiene un reclamo de este mes: se atiende a mano"
        recent = self.env['sale.order'].sudo().search_count([
            ('partner_id', 'child_of', company.id), ('state', 'in', ('sale', 'done')),
            ('date_order', '>=', now - timedelta(days=7))], limit=1)
        if not recent and 'pos.order' in self.env:
            recent = self.env['pos.order'].sudo().search_count([
                ('partner_id', 'child_of', company.id),
                ('state', 'in', ('paid', 'done', 'invoiced')),
                ('date_order', '>=', now - timedelta(days=7))], limit=1)
        if recent:
            return "hizo un pedido en los últimos 7 días"
        # v1.105 — Lo que Joaco mira a mano antes de escribirle a una cuenta.
        today = fields.Date.context_today(self)
        if company.agent_opt_out:
            return "está en «No contactar»"
        if getattr(company, 'inst_discarded', False):
            return "está descartada: no se la contacta"
        until = getattr(company, 'inst_postponed_until', False)
        if until and until > today:
            return f"está pospuesta hasta el {until:%d/%m/%Y}"
        removed = getattr(company, 'inst_skip_date', False)
        if removed and removed >= today - timedelta(days=7):
            return f"Joaco la sacó de la lista del día el {removed:%d/%m}"
        overdue = cc.account_statement(self.env, company)['overdue']
        if overdue > 1000:
            return f"tiene {cc._money(overdue)} vencidos: primero la cobranza"
        return ''

    @api.model
    def _outbound_chat_since(self, company, number, since_in, since_out):
        """Si se habló con esta empresa (CUALQUIERA de sus contactos) desde esas fechas: por
        qué no hay que escribirle, o ''. Mira los mensajes de WhatsApp de todas las cuentas y
        lo que se escribió en sus chats (incluye lo que sale desde el celular)."""
        tails = {pc.digits(number)[-10:]}
        people = self.env['res.partner'].sudo()
        if company:
            people = people.search([('id', 'child_of', company.id)], limit=200)
            # v1.105.1 — El mismo lugar cargado aparte como contacto suelto del chat
            # («Sinergym» es una dirección de Indesal y también un contacto sin empresa).
            names = {(p.name or '').strip() for p in people
                     if p == company or p.is_company or p.type in ('delivery', 'invoice', 'other')}
            for name in [re.sub(r'\(.*?\)', '', n) for n in names][:30]:
                for token in [t for t in cc._site_tokens(name) if len(t) >= 7][:3]:
                    people |= people.search([
                        ('name', 'ilike', token), ('parent_id', '=', False),
                        ('is_company', '=', False), ('mobile', '!=', False)],
                        limit=20).filtered(lambda p, n=name: cc.site_matches(p.name, n))
        for person in people:
            for raw in (person.mobile, person.phone):
                tails.add(pc.digits(raw)[-10:])
        tails = sorted(t for t in tails if len(t) == 10)
        if not tails:
            return ''

        def any_of(field):
            return ['|'] * (len(tails) - 1) + [(field, 'like', t) for t in tails]
        WA = self.env['whatsapp.message'].sudo()
        if WA.search_count(any_of('mobile_number') + [
                ('message_type', '=', 'inbound'), ('create_date', '>', since_in)], limit=1):
            return "escribió en estos días: hay una charla abierta"
        if WA.search_count(any_of('mobile_number') + [
                ('message_type', '=', 'outbound'), ('create_date', '>', since_out),
                ('state', 'not in', ('error', 'bounced', 'cancel'))], limit=1):
            return "ya recibió un mensaje nuestro en estos días"
        channels = self.env['discuss.channel'].sudo().search(
            any_of('whatsapp_number') + [('channel_type', '=', 'whatsapp')])
        if channels and self.env['mail.message'].sudo().search_count([
                ('model', '=', 'discuss.channel'), ('res_id', 'in', channels.ids),
                ('message_type', '=', 'whatsapp_message'),
                ('wa_message_ids', '=', False),
                ('date', '>', since_out)], limit=1):
            return "tiene una charla de estos días"
        return ''

    @api.model
    def _outbound_number_skip(self, config, company, contact):
        """Por qué no se le escribe hoy a ese contacto, o '' si se puede."""
        number = contact.mobile or contact.phone or ''
        tail = pc.digits(number)[-10:]
        if len(tail) < 10:
            return "no hay un celular cargado"
        if contact.agent_opt_out:
            return "el contacto está en «No contactar»"
        now = fields.Datetime.now()
        sent, last, _text = self._outbound_series(company)
        if sent:
            # Ya se le escribió y no contestó: manda la cadena de avisos.
            messages, gaps = self._outbound_cadence(company)
            if sent >= messages:
                return f"ya tiene {sent} mensajes sin respuesta: ahora toca la llamada"
            since = (fields.Date.context_today(self)
                     - fields.Datetime.context_timestamp(self, last).date()).days
            if since < gaps[sent - 1]:
                return (f"se le escribió el {last:%d/%m}: el segundo mensaje va a los "
                        f"{gaps[sent - 1]} días")
            talked = self._outbound_chat_since(
                company, number, last, last + timedelta(hours=1))
        else:
            talked = self._outbound_chat_since(
                company, number, now - timedelta(days=3), now - timedelta(days=7))
        if talked:
            return talked
        template = self.env['whatsapp.template'].sudo().search([
            ('template_name', '=', cc.OUT_TEMPLATE),
            ('wa_account_id', '=', config.client_draft_wa_account_id.id)], limit=1)
        policy = wa_template_policy(self.env, '+549' + tail, template=template or None)
        return (policy or {}).get('message', '')

    @api.model
    def _outbound_contact(self, company):
        """A quién se le escribe: una PERSONA con nombre y celular antes que la empresa.
        Primero quien decide las compras; después quien hizo el último pedido."""
        def ok(p):
            return bool(p) and len(pc.digits(p.mobile or p.phone or '')) >= 10
        decisor = getattr(company, 'inst_decisor_id', self.env['res.partner'])
        if ok(decisor):
            return decisor
        people = self.env['res.partner'].sudo().search([
            ('id', 'child_of', company.id), ('id', '!=', company.id),
            ('is_company', '=', False), ('type', '=', 'contact')], limit=60).filtered(ok)
        if people:
            last = self.env['sale.order'].sudo().search([
                ('partner_id', 'in', people.ids), ('state', 'in', ('sale', 'done'))],
                order='date_order desc', limit=1)
            if last:
                return last.partner_id
            # Sin pedidos a su nombre: solo si no hay dudas de quién es.
            if len(people) == 1 and not ok(company):
                return people
        return company

    @api.model
    def _check_outbound_delivery(self, config):
        """Meta puede rechazar una plantilla minutos después de aceptarla (SinerGym,
        14/12/2026): el seguimiento figuraba enviado y al cliente no le llegó nada."""
        for draft in self.sudo().search([
                ('direction', '=', 'out'), ('state', '=', 'sent'),
                ('resolved_at', '>=', fields.Datetime.now() - timedelta(hours=24))]):
            tail = pc.digits(draft.mobile_number)[-10:]
            if len(tail) < 10:
                continue
            msg = self.env['whatsapp.message'].sudo().search([
                ('wa_account_id', '=', draft.wa_account_id.id),
                ('message_type', '=', 'outbound'), ('mobile_number', 'like', tail),
                ('create_date', '>=', draft.resolved_at - timedelta(minutes=5)),
                ('create_date', '<=', draft.resolved_at + timedelta(minutes=5))],
                order='id desc', limit=1)
            if not msg or msg.state not in ('error', 'bounced'):
                continue
            draft.write({'state': 'error', 'resolution': (
                "Meta no lo entregó: " + (msg.failure_reason or 'sin detalle'))[:250]})
            cc.tell_owner(self.env, config, (
                f"A {draft.client_name} NO le llegó el seguimiento {draft.name}: Meta lo "
                f"rechazó. Mandáselo vos al {draft.mobile_number}:\n"
                f"«Hola {cc.greeting_name(draft)}, ¿cómo estás? {draft.sent_text or ''}»"))
            if pc._test(self.env) is None:
                self.env.cr.commit()

    @api.model
    def _outbound_candidates(self, config, limit):
        """Cuentas de «Mi día» que son de recompra o atraso, con un celular al que escribir y
        sin un seguimiento reciente. Devuelve [(empresa, contacto, motivo)]."""
        Partner = self.env['res.partner'].sudo()
        if 'inst_today' not in Partner._fields:
            return []
        # v1.106 — Primero los segundos mensajes que ya llegaron a su fecha.
        companies = Partner.search([
            ('inst_is', '=', True), ('inst_custom_step', '=ilike', SECOND_STEP + '%'),
            ('inst_stage', 'in', ('pedido_formal', 'recurrente'))], order='inst_priority desc')
        companies |= Partner.search([
            ('inst_is', '=', True), ('inst_today', '=', True),
            ('inst_stage', 'in', ('pedido_formal', 'recurrente')),
            ('inst_custom_step', '=', False)], order='inst_priority desc')
        # v1.105 — Lo que no entró en el cupo de «Mi día» también: las cuentas que ya pasaron
        # su fecha habitual de recompra, de la más importante a la menos.
        companies |= Partner.search([
            ('inst_is', '=', True), ('inst_today', '=', False), ('inst_days_late', '>', 0),
            ('inst_stage', 'in', ('pedido_formal', 'recurrente')),
            ('inst_custom_step', '=', False)], order='inst_priority desc', limit=150)
        since = fields.Datetime.now() - timedelta(days=2)
        out = []
        for company in companies:
            if self._outbound_skip_reason(company):
                continue
            if self.sudo().search_count([
                    ('client_id', '=', company.id),
                    '|', ('state', 'in', OPEN_STATES),
                    '&', ('direction', '=', 'out'), ('create_date', '>=', since)], limit=1):
                continue
            contact = self._outbound_contact(company)
            if self._outbound_number_skip(config, company, contact):
                continue
            reason = (company.inst_next_step or '').strip()
            if company.inst_last_order:
                reason += f" Último pedido: {company.inst_last_order:%d/%m/%Y}."
            out.append((company, contact, reason))
            if len(out) >= limit:
                break
        return out

    @api.model
    def _create_outbound(self, config, company, contact, reason):
        """Arma UN seguimiento saliente (sin enviarlo). Devuelve el borrador o vacío."""
        number = contact.mobile or contact.phone or ''
        tail = pc.digits(number)[-10:]
        account = config.client_draft_wa_account_id
        draft = self.sudo().create({
            'direction': 'out', 'kind': 'seguimiento', 'wa_account_id': account.id,
            'partner_id': contact.id, 'mobile_number': '+549' + tail,
            'channel_id': pc._channel_for(self.env, account, number).id or False,
            'incoming_text': reason or 'Seguimiento de recompra',
            'last_inbound_at': False})
        verdict, products, push, chiche = cc.build_outbound(self.env, config, draft)
        text = ' '.join(str(verdict.get('mensaje') or '').split())
        if not verdict.get('escribir', True) or not text:
            draft.write({'state': 'no_reply', 'resolved_at': fields.Datetime.now(),
                         'note': str(verdict.get('nota') or '')[:250] or False,
                         'resolution': "No convenía escribirle hoy."})
            return self.browse()
        # v1.105 — El primer mensaje abre la charla; la cotización va solo si el cliente
        # había pedido precios. Si no, se arma cuando contesta.
        try:
            with self.env.cr.savepoint():
                if not verdict.get('cotizar'):
                    raise _NoQuote()
                matched, _unknown = cc.split_items(verdict, products)
                # Una reposición vencida es un opcional, no un renglón: si el modelo la puso
                # en los dos lados, queda como opcional.
                raw = [s for s in (verdict.get('sugeridos') or []) if isinstance(s, dict)]
                picked, _u = cc.split_items({'items': raw}, push)
                why = {}
                for s in raw:
                    try:
                        why[int(s.get('product_id'))] = str(s.get('motivo') or '')[:120]
                    except (TypeError, ValueError):
                        pass
                limit = max(0, config.client_draft_push_max or 0)
                options = [(p, q, 0.0, why.get(p.id, '')) for p, q in picked[:limit]]
                # El chiche: uno solo, con descuento validado contra el piso de margen.
                ch = verdict.get('chiche') if isinstance(verdict.get('chiche'), dict) else None
                if ch and chiche and self._promo_allowed(draft.client_id):
                    try:
                        pid = int(ch.get('product_id'))
                    except (TypeError, ValueError):
                        pid = 0
                    info = chiche.get(pid)
                    product = push.filtered(lambda p: p.id == pid)[:1]
                    if info and product and pid not in [o[0].id for o in options]:
                        try:
                            disc = float(ch.get('descuento') or 0)
                        except (TypeError, ValueError):
                            disc = 0.0
                        disc = max(0.0, min(disc, float(info['max'])))
                        if disc >= 5:
                            options.append((product, float(info['qty']), disc,
                                            str(ch.get('motivo') or '')[:120]))
                offered_ids = {o[0].id for o in options}
                matched = [(p, q) for p, q in matched if p.id not in offered_ids]
                draft._make_order(config, matched, suggested=options)
        except _NoQuote:
            pass
        except Exception:  # noqa: BLE001
            if pc._test(self.env) is not None:
                raise
            _logger.exception("Seguimiento %s: no pude armar la cotización", draft.name)
        draft.write({'draft_text': text, 'note': str(verdict.get('nota') or '')[:250] or False,
                     'state': 'pending', 'asked_at': fields.Datetime.now(),
                     'notify_via': 'screen'})
        return draft

    @api.model
    def cron_outbound(self, force=False):
        """Una vez por día hábil: arma los seguimientos de recompra de «Mi día» y se los
        muestra a Joaco todos juntos. No manda nada a ningún cliente."""
        config = self.env['cristal.agent.config'].sudo().get_active()
        if not cc.is_enabled(config) or not config.client_draft_outbound_enabled:
            return 0
        today = fields.Date.context_today(self)
        if not force and (today.weekday() >= 5 or config.client_draft_outbound_last == today):
            return 0
        config.write({'client_draft_outbound_last': today})
        if pc._test(self.env) is None:
            self.env.cr.commit()
        made = self.browse()
        for company, contact, reason in self._outbound_candidates(
                config, max(1, config.client_draft_outbound_max or 8)):
            try:
                made |= self._create_outbound(config, company, contact, reason)
                if pc._test(self.env) is None:
                    self.env.cr.commit()
            except Exception:  # noqa: BLE001
                if pc._test(self.env) is not None:
                    raise
                self.env.cr.rollback()
                _logger.exception("Seguimientos: no pude armar el de %s", company.name)
        if made and config.client_draft_notify_whatsapp:
            cc.tell_outbound(self.env, config, made)
            if pc._test(self.env) is None:
                self.env.cr.commit()
        return len(made)

    @api.model
    def preview_outbound(self, partner_id):
        """Arma el seguimiento que saldría para esa empresa (mensaje, cotización y
        opcionales) con una llamada real a Claude. No guarda nada y no manda nada."""
        self._check_admin()
        env = self.env(su=True)
        config = env['cristal.agent.config'].get_active()
        out = {}
        try:
            with env.cr.savepoint():
                company = env['res.partner'].browse(int(partner_id)).commercial_partner_id
                Draft = env['cristal.agent.client.draft']
                contact = Draft._outbound_contact(company)
                reason = (getattr(company, 'inst_next_step', '') or 'Seguimiento de recompra')
                skip = (Draft._outbound_skip_reason(company)
                        or Draft._outbound_number_skip(config, company, contact))
                if skip:
                    out = {'cuenta': company.name, 'escribir': False, 'saltea': skip}
                    raise _SelftestRollback()
                try:
                    draft = env['cristal.agent.client.draft']._create_outbound(
                        config, company, contact, reason)
                except Exception as e:  # noqa: BLE001
                    out = {'error': str(e)[:400]}
                    raise _SelftestRollback()
                order = draft.order_id
                if not draft:
                    # No convenía escribirle: que se vea por qué.
                    last = Draft.search([('client_id', '=', company.id),
                                         ('direction', '=', 'out')], order='id desc', limit=1)
                    out = {'cuenta': company.name, 'escribir': False,
                           'saltea': last.note or last.resolution or ''}
                    raise _SelftestRollback()
                out = {
                    'cuenta': company.name, 'a_quien': contact.name,
                    'numero': contact.mobile or contact.phone,
                    'escribir': bool(draft), 'mensaje': draft.draft_text or '',
                    'saludo': cc.greeting_name(draft) if draft else '',
                    'nota': draft.note or '',
                    'cotizacion': [f"{l.product_uom_qty:g} x {l.product_id.display_name} "
                                   f"${l.price_total:,.0f}" for l in order.order_line
                                   if not l.display_type],
                    'total': order.amount_total,
                    'opcionales': [f"{o.quantity:g} x {o.product_id.display_name} "
                                   f"${o.price_unit:,.0f}"
                                   + (f" -{o.discount:g}%" if o.discount else '')
                                   for o in (order.sale_order_option_ids if order else [])],
                    'por_que': draft.suggested_text or '', 'costo_usd': draft.cost_usd,
                }
                raise _SelftestRollback()
        except _SelftestRollback:
            pass
        return out

    @api.model
    def preview_outbound_list(self, limit=10):
        """A quiénes les escribiría hoy, en orden: [(id, empresa, contacto, motivo)]. Solo
        lectura y sin llamar a Claude."""
        self._check_admin()
        config = self.env['cristal.agent.config'].sudo().get_active()
        return [(company.id, company.name, contact.name, reason) for company, contact, reason
                in self.sudo()._outbound_candidates(config, int(limit))]

    @api.model
    def action_outbound_now(self):
        self._check_admin()
        count = self.sudo().cron_outbound(force=True)
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': "Seguimientos de hoy",
            'message': (f"Armé {count} seguimiento(s). Están en la lista esperando tu OK."
                        if count else "No hay cuentas de recompra para escribir hoy, o el "
                                      "armado de seguimientos está apagado."),
            'type': 'success' if count else 'warning', 'sticky': False}}

    def _answered_after_inbound(self, config):
        """True si una persona escribió en el chat después del último mensaje del cliente."""
        self.ensure_one()
        if not self.channel_id or not self.last_inbound_at:
            return False
        bot = config.bot_partner_id.id or 2
        msgs = self.env['mail.message'].sudo().search([
            ('model', '=', 'discuss.channel'), ('res_id', '=', self.channel_id.id),
            ('message_type', '=', 'whatsapp_message'),
            ('author_id', 'not in', [bot, self.channel_id.whatsapp_partner_id.id or 0]),
            ('date', '>', self.last_inbound_at)])
        return bool(msgs.filtered(lambda m: m.author_id.user_ids
                                  and not cc.is_auto_reply(self.env, pc.plain(m.body))))

    def action_send(self):
        """Botón en Odoo: mismo efecto que el «dale» por WhatsApp."""
        for rec in self:
            rec.send_to_client()
        return True

    def action_discard(self):
        for rec in self.filtered(lambda r: r.state in OPEN_STATES):
            rec._discard(f"Descartado en Odoo por {self.env.user.name}.")
        return True

    def action_open_order(self):
        self.ensure_one()
        orders = self.order_id | self.extra_order_ids
        if len(orders) > 1:
            return {'type': 'ir.actions.act_window', 'res_model': 'sale.order',
                    'name': _("Cotizaciones de %s") % self.name,
                    'domain': [('id', 'in', orders.ids)], 'view_mode': 'list,form',
                    'target': 'current'}
        return {'type': 'ir.actions.act_window', 'res_model': 'sale.order',
                'res_id': self.order_id.id, 'view_mode': 'form', 'target': 'current'}

    @api.depends('order_id', 'extra_order_ids', 'order_id.amount_total',
                 'extra_order_ids.amount_total')
    def _compute_order_amount(self):
        for rec in self:
            orders = rec.order_id | rec.extra_order_ids
            rec.all_order_ids = orders
            rec.order_amount = sum(orders.mapped('amount_total'))

    def action_open_chat(self):
        self.ensure_one()
        return {'type': 'ir.actions.client', 'tag': 'mail.action_discuss',
                'params': {'active_id': f"discuss.channel_{self.channel_id.id}"}}

    def _check_admin(self, also=None):
        user = self.env.user
        if not (self.env.su or user.has_group('base.group_system') or (also and user == also)):
            raise AccessError(_("Solo Joaco o un administrador puede hacer esto."))

    # ───────────────────────── prueba sin enviar ─────────────────────────
    @api.model
    def preview_draft(self, mobile_number, text, attachment_ids=None, simulate=False):
        """Arma el borrador que saldría para ese celular y ese texto, con el contexto real y
        una llamada real a Claude. No guarda nada y no manda nada."""
        self._check_admin()
        env = self.env(su=True)
        config = env['cristal.agent.config'].get_active()
        account = config.client_draft_wa_account_id
        out = {}
        try:
            with env.cr.savepoint():
                channel = pc._channel_for(env, account, mobile_number) if account else \
                    env['discuss.channel']
                partner = cc.resolve_partner(
                    env, channel.whatsapp_partner_id if channel else False, mobile_number)
                draft = env['cristal.agent.client.draft'].create({
                    'channel_id': channel.id or False, 'wa_account_id': account.id or False,
                    'partner_id': partner.id or False,
                    'mobile_number': mobile_number, 'incoming_text': text,
                    'last_inbound_at': fields.Datetime.now()})
                if attachment_ids:
                    draft.image_attachment_ids = [(6, 0, [int(a) for a in attachment_ids])]
                verdict, products = cc.build_draft(env, config, draft)
                verdict, products = draft._retarget(config, verdict, products)
                scope = draft._order_scope()
                where = {}
                for site, _sub in cc.split_by_site(verdict):
                    if site:
                        o, p, w = draft._find_site(site, scope)
                        where[site] = [w or 'no reconocida', p.display_name or '', o.name or '']
                kind_p = verdict.get('tipo') if verdict.get('tipo') in dict(cc.KINDS) else 'otro'
                draft.write({'kind': kind_p, 'draft_text': verdict.get('borrador') or False})
                draft._attach_invoices(verdict)
                block = draft._auto_block(config, verdict)
                matched, unknown = cc.split_items(verdict, products)
                sim = {}
                if simulate and ca.is_auto(config):
                    # Arma (y deshace) la cotización para ver cómo quedaría de verdad.
                    draft._apply_auto_fields(config, verdict)
                    if kind_p == 'pedido':
                        draft._build_order(config, verdict, products)
                    draft._link_confirmed(verdict)
                    sim = {'ordenes': [{
                        'n': o.name, 'total': o.amount_total, 'cliente': o.partner_id.display_name,
                        'renglones': [f"{l.product_uom_qty:g} x {l.product_id.display_name}"
                                      for l in o.order_line if not l.display_type],
                        'opcionales': [f"{p.quantity:g} x {p.product_id.display_name}"
                                       for p in o.sale_order_option_ids],
                        'no_se_confirma_por': draft._confirm_block(config, o)}
                        for o in (draft.order_id | draft.extra_order_ids)],
                        'falta_respuesta': draft.needs_answer, 'visto_bueno': draft.client_ok,
                        'persona': draft.person_todo or ''}
                out = {'quien': draft.client_name, 'tipo': verdict.get('tipo'),
                       'simulado': sim, 'modelos': draft.models_used or '',
                       'control': draft.review_log or '', 'quedo': verdict.get('_issues') or [],
                       'responder': bool(verdict.get('responder')),
                       'borrador': cc.drop_greeting(env, channel, verdict.get('borrador') or ''),
                       'nota': verdict.get('nota') or '',
                       'pedido': [f"{q:g} x {p.display_name}" for p, q in matched],
                       'sedes': {site or '(una sola)': [
                           f"{q:g} x {p.display_name}"
                           for p, q in cc.split_items(sub, products)[0]]
                           for site, sub in cc.split_by_site(verdict)},
                       'facturas': draft._attach_invoices(verdict).mapped('name'),
                       'comprobante': verdict.get('comprobante'),
                       'seguro': verdict.get('seguro'), 'duda': verdict.get('duda') or '',
                       'no_sale_solo_por': block,
                       'destino': where,
                       'sugeridos': verdict.get('sugeridos') or [],
                       'proximo_paso': verdict.get('proximo_paso'),
                       'suma_al_anterior': bool(verdict.get('suma_al_anterior')),
                       'sin_identificar': unknown,
                       'contexto': cc.client_context(env, draft)[0],
                       'costo_usd': draft.cost_usd}
                raise _SelftestRollback()
        except _SelftestRollback:
            pass
        return out

    # ───────────────────────── autotest ─────────────────────────
    @api.model
    def action_selftest(self):
        results = self.sudo().run_selftest()
        bad = [f"✗ {name}: {detail}" for name, ok, detail in results if not ok]
        good = sum(1 for r in results if r[1])
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': f"Autotest de borradores de empresas: {good}/{len(results)} bien",
            'message': '\n'.join(bad) or "Todo bien. No se mandó ni se guardó nada.",
            'type': 'danger' if bad else 'success', 'sticky': bool(bad)}}

    @api.model
    def run_selftest(self):
        """Prueba el circuito completo sin red y sin dejar nada guardado.
        Devuelve [(caso, ok, detalle)]."""
        self._check_admin()
        results = []

        def check(name, ok, detail=''):
            results.append((name, bool(ok), '' if ok else str(detail)[:300]))

        box = {'draft': 'Perfecto, ya lo paso. Gracias!', 'sent': [], 'owner': []}
        env = self.env(su=True, context=dict(self.env.context, **{pc.TEST_CTX: box}))
        try:
            with env.cr.savepoint():
                Draft = env['cristal.agent.client.draft']
                WA = env['whatsapp.message']
                config = env['cristal.agent.config'].get_active()
                # Staging trae las cuentas archivadas (no puede mandar nada): sirven igual.
                account = env['whatsapp.account'].with_context(active_test=False).search(
                    [], order='active desc, id desc', limit=1)
                owner = config.owner_user_id or env.ref('base.user_admin')
                config.write({'client_draft_enabled': True,
                              'client_draft_wa_account_id': account.id,
                              'client_draft_owner_user_id': owner.id,
                              'client_draft_wait_seconds': 0,
                              'client_draft_quiet_hours': 2,
                              'client_draft_auto_all': False,
                              'client_draft_notify_whatsapp': True,
                              'owner_whatsapp_number': '3580000009'})
                # Lo real que esté esperando no participa de la prueba (se revierte al final):
                # así los casos de «un solo borrador avisado» se prueban siempre.
                env.cr.execute("UPDATE cristal_agent_client_draft SET notify_via = 'screen' "
                               "WHERE state = 'pending'")
                env.cr.execute("UPDATE sale_order SET cristal_owner_confirm_at = NULL "
                               "WHERE cristal_owner_confirm_at >= now() - interval '3 days'")
                env.invalidate_all()
                company = env['res.partner'].create({'name': 'Empresa Autotest', 'is_company': True, 'email': 'autotest@autotest.invalid'})
                contact = env['res.partner'].create({
                    'name': 'Compras Autotest', 'parent_id': company.id,
                    'mobile': '+5493580000002'})
                prod = env['product.product'].create({
                    'name': 'Detergente autotest 5 L', 'list_price': 1000.0, 'sale_ok': True})
                if prod.is_storable:  # v1.108.3: el control de stock no lo confunde
                    env['stock.quant'].sudo()._update_available_quantity(
                        prod, env['stock.location'].sudo().browse(int(
                            env['ir.config_parameter'].sudo().get_param(
                                'cristal_agent.client_draft_stock_location_id') or 8)), 1000)
                old = env['sale.order'].create({
                    'partner_id': contact.id,
                    'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 2})]})
                old.write({'state': 'sale', 'date_order': fields.Datetime.now() - timedelta(days=20)})
                channel = env['discuss.channel'].create({
                    'name': 'Autotest empresas', 'channel_type': 'whatsapp',
                    'wa_account_id': account.id, 'whatsapp_number': '5493580000002',
                    'whatsapp_partner_id': contact.id})
                box['channels'] = [channel.id]

                def inbound(text, number='+5493580000002', chan=None, parent=None):
                    chan = chan or channel
                    vals = {'author_id': contact.id, 'body': f"<p>{text}</p>",
                            'message_type': 'whatsapp_message', 'model': 'discuss.channel',
                            'res_id': chan.id}
                    if parent:
                        vals['parent_id'] = parent
                    mm = env['mail.message'].with_context(from_cristal_agent=True).create(vals)
                    return WA.with_context(from_cristal_agent=True).new({
                        'mail_message_id': mm.id, 'wa_account_id': chan.wa_account_id.id,
                        'mobile_number': number, 'message_type': 'inbound', 'state': 'received'})

                def client_says(text):
                    msg = inbound(text)
                    WA._client_consult_inbound(config, msg, text, msg.mobile_number)
                    Draft.cron_process()
                    return Draft.search([('channel_id', '=', channel.id)], order='id desc', limit=1)

                # 1) Consulta: borrador pendiente; desde 1.93 también se le avisa a Joaco.
                box.update(tipo='consulta', items=[])
                d1 = client_says("Hola, tienen cera para pisos de goma?")
                check("consulta: queda esperando el OK", d1.state == 'pending', d1.state)
                check("consulta: también se le avisa a Joaco",
                      d1.notify_via == 'whatsapp' and bool(box['owner']), d1.notify_via)
                box['owner'] = []
                check("nada sale al cliente sin OK", not box['sent'], box['sent'])
                d1.action_send()
                check("botón Enviar: sale el borrador", d1.state == 'sent'
                      and box['sent'] and box['sent'][-1]['text'] == box['draft'], d1.state)

                # 2) Pedido: cotización en borrador con lo reconocido y aviso a Joaco.
                box['sent'].clear()
                box.update(tipo='pedido', items=[
                    {'texto': '3 detergentes', 'cantidad': 3, 'product_id': prod.id},
                    {'texto': '2 cosas raras', 'cantidad': 2, 'product_id': None},
                    {'texto': 'producto ajeno', 'cantidad': 1, 'product_id': 999999999}])
                d2 = client_says("Te paso pedido: 3 detergentes, 2 cosas raras")
                order = d2.order_id
                check("pedido: arma la cotización en borrador",
                      order and order.state == 'draft' and len(order.order_line) == 1
                      and order.order_line.product_uom_qty == 3, order and order.state)
                check("pedido: copia el cliente del último pedido",
                      order and order.partner_id == contact, order and order.partner_id.name)
                check("pedido: lo que no reconoce queda marcado y no se carga",
                      'cosas raras' in (d2.unmatched_text or '')
                      and 'producto ajeno' in (d2.unmatched_text or ''), d2.unmatched_text)
                check("pedido: le avisa a Joaco por WhatsApp",
                      d2.notify_via == 'whatsapp' and box['owner']
                      and d2.name in box['owner'][-1], (d2.notify_via, box['owner'][-1:]))

                # 2b) v1.86 — Criterio de la habilidad de Joaco: historial con fecha y veces,
                # catálogo para lo que la cuenta nunca compró, y el envío como lo viene pagando.
                ctx_text, allowed = cc.client_context(env, d2)
                check("criterio: el historial dice cuándo y cuántas veces compró cada cosa",
                      'pedido(s)' in ctx_text and prod in allowed, ctx_text[-200:])
                nuevo = env['product.product'].create({
                    'name': 'Zzautotest secador goma', 'list_price': 500.0, 'sale_ok': True})
                cands = cc.catalog_candidates(
                    env, "hola te dejo un pedido\n2- zzautotest secadores de goma",
                    exclude_ids=[prod.id])
                check("criterio: lo que nunca compró se busca en el catálogo",
                      nuevo in cands, cands.mapped('name')[:5])
                m2, _u2 = cc.split_items(
                    {'items': [{'texto': 'secador', 'cantidad': 1, 'product_id': nuevo.id}]},
                    list(allowed) + [nuevo])
                check("criterio: un candidato del catálogo se puede cargar",
                      bool(m2) and m2[0][0] == nuevo, m2)
                ship = env['product.product'].search(
                    [('default_code', '=', 'Delivery_007')], limit=1)
                if ship:
                    other = env['res.partner'].create({'name': 'Empresa Envío Autotest',
                                                       'is_company': True, 'email': 'autotest@autotest.invalid'})
                    prev = env['sale.order'].create({
                        'partner_id': other.id,
                        'order_line': [
                            (0, 0, {'product_id': prod.id, 'product_uom_qty': 1}),
                            (0, 0, {'product_id': ship.id, 'product_uom_qty': 1,
                                    'price_unit': 4321.0})]})
                    prev.write({'state': 'sale'})
                    fresh = env['sale.order'].create({
                        'partner_id': other.id,
                        'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 1})]})
                    notes = Draft._add_shipping(fresh, prev, other)
                    sline = fresh.order_line.filtered(lambda l: l.product_id == ship)
                    check("criterio: suma el envío que la cuenta viene pagando",
                          len(sline) == 1 and sline.price_unit == 4321.0 and bool(notes),
                          (sline.mapped('price_unit'), notes))
                    other.agent_free_shipping_always = True
                    fresh2 = env['sale.order'].create({
                        'partner_id': other.id,
                        'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 1})]})
                    notes2 = Draft._add_shipping(fresh2, prev, other)
                    sline2 = fresh2.order_line.filtered(lambda l: l.product_id == ship)
                    check("criterio: con acuerdo de envío gratis siempre, el envío va en $ 0",
                          len(sline2) == 1 and sline2.price_unit == 0.0 and 'acuerdo' in notes2[0],
                          (sline2.mapped('price_unit'), notes2))
                    no_ship = Draft._add_shipping(d2.order_id, old, company)
                    check("criterio: si la cuenta no recibe a domicilio, no agrega envío",
                          not no_ship and len(d2.order_id.order_line) == 1, no_ship)

                # 2c) v1.89 — Grupo con varios locales: cada contacto pide para SU local.
                group = env['res.partner'].create({'name': 'Grupo Autotest', 'is_company': True, 'email': 'autotest@autotest.invalid'})
                loc_a = env['res.partner'].create({'name': 'Local A Autotest',
                                                   'parent_id': group.id, 'type': 'invoice'})
                loc_b = env['res.partner'].create({'name': 'Local B Autotest',
                                                   'parent_id': group.id, 'type': 'invoice'})
                idle = env['res.partner'].create({'name': 'Sin pedidos Autotest',
                                                  'parent_id': group.id})
                so_a = env['sale.order'].create({
                    'partner_id': loc_a.id,
                    'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 1})]})
                so_b = env['sale.order'].create({
                    'partner_id': loc_b.id,
                    'order_line': [(0, 0, {'product_id': nuevo.id, 'product_uom_qty': 1})]})
                (so_a | so_b).write({'state': 'sale'})
                so_b.write({'date_order': fields.Datetime.now() + timedelta(minutes=5)})
                scope_a = cc.order_scope(env, loc_a)
                last_a = env['sale.order'].search(
                    scope_a + [('state', 'in', ('sale', 'done'))],
                    order='date_order desc', limit=1)
                bought_a = [p[0] for p in cc.bought_products(env, group, scope=scope_a)]
                check("local: el pedido y el historial son del local que escribe, no del grupo",
                      last_a == so_a and prod in bought_a and nuevo not in bought_a,
                      (last_a.name, [p.name for p in bought_a]))
                check("local: un contacto sin pedidos propios usa los de toda la empresa",
                      cc.order_scope(env, idle) == [('partner_id', 'child_of', group.id)],
                      cc.order_scope(env, idle))

                # 2d) v1.90 — Un mensaje con pedidos para dos sedes: una cotización por sede,
                # cada una con la dirección de entrega de esa sede.
                coop = env['res.partner'].create({'name': 'Cooperativa Autotest',
                                                  'is_company': True, 'email': 'autotest@autotest.invalid'})
                north = env['res.partner'].create({
                    'name': 'Sede Zzguardias Autotest', 'parent_id': coop.id, 'type': 'delivery'})
                south = env['res.partner'].create({
                    'name': 'Sede Zzpedernera Autotest', 'parent_id': coop.id, 'type': 'delivery'})
                for sede in (north, south):
                    env['sale.order'].create({
                        'partner_id': coop.id, 'partner_shipping_id': sede.id,
                        'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 1})],
                    }).write({'state': 'sale'})
                d_sites = Draft.create({
                    'wa_account_id': account.id, 'partner_id': coop.id,
                    'mobile_number': '+5493580000055', 'incoming_text': 'pedido de dos sedes',
                    'last_inbound_at': fields.Datetime.now()})
                d_sites._build_order(config, {'items': [
                    {'texto': '2 detergente', 'cantidad': 2, 'product_id': prod.id,
                     'sede': 'zzguardias 1380'},
                    {'texto': '5 detergente', 'cantidad': 5, 'product_id': prod.id,
                     'sede': 'Para zzpedernera 459'},
                    {'texto': '1 cosa rara', 'cantidad': 1, 'product_id': None,
                     'sede': 'Para zzpedernera 459'}]}, [prod])
                both = d_sites.order_id | d_sites.extra_order_ids
                check("sedes: arma una cotización por sede con su dirección de entrega",
                      len(both) == 2
                      and d_sites.order_id.partner_shipping_id == north
                      and d_sites.extra_order_ids.partner_shipping_id == south
                      and d_sites.order_id.order_line[:1].product_uom_qty == 2
                      and d_sites.extra_order_ids.order_line[:1].product_uom_qty == 5,
                      [(o.partner_shipping_id.name, o.order_line.mapped('product_uom_qty'))
                       for o in both])
                check("sedes: lo no reconocido queda marcado con su sede",
                      'zzpedernera' in (d_sites.unmatched_text or '').lower()
                      and 'cosa rara' in (d_sites.unmatched_text or ''), d_sites.unmatched_text)
                check("sedes: un pedido común sigue siendo una sola cotización",
                      cc.split_by_site({'items': [{'texto': 'a', 'cantidad': 1}]})[0][0] == '',
                      'partió un pedido de una sola sede')
                d_sites._discard("autotest")
                check("sedes: al descartar se cancelan todas las cotizaciones",
                      all(o.state == 'cancel' for o in both), both.mapped('state'))
                # 2d bis) v1.95 — Facturas a adjuntar: un id inventado o ajeno no pasa.
                check("facturas: no se adjunta un comprobante que no es de la cuenta",
                      not d_sites._attach_invoices({'facturas': [999999999, 'x', None]})
                      and not d_sites.invoice_ids, d_sites.invoice_ids.ids)
                # v1.109.9 — «adeudadas» = todas las que tienen saldo; remito solo si lo piden.
                owed_ids = set(cc.open_invoices(env, d_sites.client_id).ids)
                got = d_sites._attach_invoices({'facturas': ['adeudadas'], 'remito': False})
                check("facturas: «adeudadas» trae todas las que tienen saldo, sin tope",
                      owed_ids <= set(got.ids), (sorted(owed_ids), got.ids))
                check("facturas: el remito no sale si el cliente no lo pidió",
                      not d_sites.send_delivery_proof
                      or 'remito' in (d_sites.incoming_text or '').lower(),
                      d_sites.incoming_text)
                d_sites._attach_invoices({'facturas': [], 'remito': True})
                check("facturas: el remito sale si el cliente lo pide",
                      d_sites.send_delivery_proof, d_sites.send_delivery_proof)
                check("pagos: los datos para transferir salen del parámetro o del alias",
                      'crilimp' in cc.transfer_data(env) or bool(cc.transfer_data(env)))
                # 2d ter) v1.96 — El monto que debe sale de la cuenta corriente, no de la factura.
                st = cc.account_statement(env, coop)
                check("estado de cuenta: una cuenta sin movimientos no debe nada",
                      st['balance'] == 0 and st['overdue'] == 0 and not st['items']
                      and 'NO DEBE NADA' in cc.statement_lines(env, coop)[0], st)
                # 2f) v1.97 — Etapa 2: qué puede salir solo lo decide el sistema.
                was_auto = config.client_draft_auto_enabled
                config.client_draft_auto_enabled = False
                d_auto = Draft.create({
                    'wa_account_id': account.id, 'partner_id': coop.id, 'kind': 'pago',
                    'mobile_number': '+5493580000057', 'incoming_text': 'cuanto debo',
                    'draft_text': 'Buenas!! No tenés saldo pendiente.',
                    'last_inbound_at': fields.Datetime.now()})
                check("solo: en modo borrador nada sale solo",
                      d_auto._auto_block(config, {'seguro': True}) == 'modo borrador')
                config.client_draft_auto_enabled = True
                check("solo: sin el visto del modelo no sale",
                      'seguro' in d_auto._auto_block(config, {'seguro': False}))
                check("solo: un saldo sin deuda puede salir",
                      d_auto._auto_block(config, {'seguro': True}) == '',
                      d_auto._auto_block(config, {'seguro': True}))
                d_auto.draft_text = 'Buenas!! El saldo es $ 987.654.'
                check("solo: un monto que no figura en la cuenta no sale",
                      'monto' in d_auto._auto_block(config, {'seguro': True}),
                      d_auto._auto_block(config, {'seguro': True}))
                d_auto.write({'kind': 'derivar', 'draft_text': 'Buenas!! Te comparto el contacto.'})
                check("solo: una cuenta con pedidos no se deriva sola",
                      'pedidos' in d_auto._auto_block(config, {'seguro': True}),
                      d_auto._auto_block(config, {'seguro': True}))
                d_auto.write({'kind': 'reclamo', 'draft_text': 'Disculpas, lo reviso.'})
                check("solo: un reclamo nunca sale solo",
                      'esperan' in d_auto._auto_block(config, {'seguro': True}))
                d_auto.write({'kind': 'pedido', 'draft_text': 'Buenas!! Recibido, ya lo paso.'})
                check("solo: un pedido sin cotización no sale",
                      'cotización' in d_auto._auto_block(config, {'seguro': True}),
                      d_auto._auto_block(config, {'seguro': True}))
                keep = {k: box.get(k) for k in ('tipo', 'items', 'draft', 'nota', 'responder')}
                box.update(tipo='pago', items=[], seguro=True,
                           draft='Buenas!! No tenés saldo pendiente.')
                n_sent = len(box['sent'])
                d_go = Draft.create({
                    'wa_account_id': account.id, 'partner_id': coop.id,
                    'mobile_number': '+5493580000058', 'incoming_text': 'Hola, cuánto debo?',
                    'last_inbound_at': fields.Datetime.now()})
                d_go._prepare(config)
                check("solo: una respuesta segura sale sin esperar el OK y se avisa después",
                      d_go.state == 'sent' and d_go.auto_sent
                      and len(box['sent']) == n_sent + 1
                      and any('Contesté solo' in o for o in box['owner']),
                      (d_go.state, d_go.auto_block, d_go.resolution))
                box.update(seguro=False)
                for k, v in keep.items():
                    if v is None:
                        box.pop(k, None)
                    else:
                        box[k] = v
                del box['sent'][n_sent:]
                box['owner'] = []
                config.client_draft_auto_enabled = was_auto
                # 2k) v1.108 — Trabaja solo: cambia el pedido en curso, controla y confirma.
                Draft._selftest_auto(env, config, check, box, prod, account, nuevo)
                # 2h) v1.100 — Herramientas de búsqueda (solo lectura).
                tctx = {'company': coop, 'scope': None, 'pricelist': False,
                        'found': env['product.product'].sudo().browse(), 'calls': 0}
                out_s = cc._run_tool(env, tctx, 'buscar_productos', {'texto': prod.name})
                check("herramientas: buscar_productos encuentra y deja el id disponible",
                      f"[{prod.id}]" in out_s and prod in tctx['found'], out_s[:200])
                out_h = cc._run_tool(env, tctx, 'historial_cuenta', {'texto': prod.name})
                check("herramientas: historial_cuenta trae lo que la cuenta compró",
                      f"[{prod.id}]" in out_h, out_h[:200])
                check("herramientas: una herramienta que no existe no rompe",
                      'No existe' in cc._run_tool(env, tctx, 'borrar_todo', {}))
                # 2e) v1.94 — Un mismo contacto pide para dos CUENTAS (Magda: A2 y Arena Club).
                club = env['res.partner'].create({'name': 'Complejo Zzarena Autotest',
                                                  'is_company': True, 'email': 'autotest@autotest.invalid'})
                padel = env['res.partner'].create({'name': 'Complejo Zzp2 Autotest',
                                                   'is_company': True, 'email': 'autotest@autotest.invalid'})
                magda = env['res.partner'].create({'name': 'Magda Autotest', 'parent_id': club.id,
                                                   'email': 'magda@autotest.invalid'})
                for acc in (club, padel):
                    env['sale.order'].create({
                        'partner_id': acc.id,
                        'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 1})],
                    }).write({'state': 'sale'})

                def magda_draft():
                    return Draft.create({
                        'wa_account_id': account.id, 'partner_id': magda.id,
                        'mobile_number': '+5493580000056', 'incoming_text': 'pedido',
                        'last_inbound_at': fields.Datetime.now()})

                def one(sede):
                    return {'texto': '2 detergente', 'cantidad': 2, 'product_id': prod.id,
                            'sede': sede}
                d_a = magda_draft()
                check("dos cuentas: sin pedidos previos no hay nada que preguntar",
                      d_a._which_account() == '', d_a._which_account())
                d_a._build_order(config, {'items': [one('Zzp2 Padel Autotest')]}, [prod])
                check("dos cuentas: el pedido va a la cuenta que nombra el mensaje",
                      d_a.order_id.partner_id == padel, d_a.order_id.partner_id.name)
                d_b = magda_draft()
                d_b._build_order(config, {'items': [one('Zzarena')]}, [prod])
                check("dos cuentas: si nombra la suya, va a la suya",
                      d_b.order_id.partner_id == club, d_b.order_id.partner_id.name)
                d_c = magda_draft()
                d_c._build_order(config, {'items': [one('Zzp2'), one('Zzarena')]}, [prod])
                two = d_c.order_id | d_c.extra_order_ids
                check("dos cuentas: si nombra las dos, un pedido por cuenta",
                      len(two) == 2 and set(two.mapped('partner_id').ids) == {club.id, padel.id},
                      two.mapped('partner_id.name'))
                # 2g) v1.98 — Etapa 3: la lista de control para confirmar solo.
                was_conf = config.client_draft_confirm_enabled
                config.write({'client_draft_confirm_enabled': False,
                              'client_draft_confirm_min_orders': 1,
                              'client_draft_confirm_factor': 3,
                              'client_draft_confirm_block_overdue': True})
                d_conf = magda_draft()
                d_conf.kind = 'pedido'
                d_conf._build_order(config, {'items': [one('Zzarena')]}, [prod])
                q_ok = d_conf.order_id
                d_conf.note = False      # el producto de prueba no tiene stock cargado
                check("confirmar: apagado no confirma nada",
                      'apagada' in d_conf._confirm_block(config, q_ok))
                config.client_draft_confirm_enabled = True
                check("confirmar: un pedido habitual de una cuenta conocida pasa",
                      d_conf._confirm_block(config, q_ok) == '',
                      d_conf._confirm_block(config, q_ok))
                q_ok.order_line.filtered(lambda l: l.product_id == prod)[:1].product_uom_qty = 50
                check("confirmar: una cantidad o un total fuera de lo habitual no pasa",
                      d_conf._confirm_block(config, q_ok) != '',
                      d_conf._confirm_block(config, q_ok))
                q_ok.order_line.filtered(lambda l: l.product_id == prod)[:1].product_uom_qty = 2
                d_conf.note = 'falta stock de Detergente (pide 2, hay 0)'
                check("confirmar: con falta de stock espera al cliente",
                      'stock' in d_conf._confirm_block(config, q_ok))
                d_conf.note = False
                d_conf._auto_confirm(config)
                check("confirmar: el pedido que pasa queda confirmado",
                      q_ok.state == 'sale' and not d_conf.confirm_block,
                      (q_ok.state, d_conf.confirm_block))
                config.client_draft_confirm_enabled = was_conf
                ask = magda_draft()._which_account()
                check("dos cuentas: si no dice para cuál, se le pregunta al cliente",
                      'Zzarena' in ask and 'Zzp2' in ask and ask.endswith('?'), ask)
                # 2i) v1.102 — B375: Daniel escribe desde un número no cargado, dos pedidos
                # para el mismo lugar con distinta persona que recibe; hay un contacto suelto
                # viejo con el mismo nombre de sede y sin pedidos.
                eco = env['res.partner'].create({'name': 'Coop Zzeco Autotest',
                                                 'is_company': True, 'email': 'autotest@autotest.invalid'})
                dan = env['res.partner'].create({'name': 'Danielzz', 'parent_id': eco.id,
                                                 'type': 'contact'})
                fab = env['res.partner'].create({'name': 'Fabzz', 'parent_id': eco.id,
                                                 'type': 'contact'})
                rita = env['res.partner'].create({'name': 'Zzeco (Ritazz Pereyrazz)',
                                                  'parent_id': eco.id, 'type': 'delivery'})
                paola = env['res.partner'].create({'name': 'Zzeco (Paolazz Arabelzz)',
                                                   'parent_id': eco.id, 'type': 'delivery'})
                env['res.partner'].create({'name': 'Secretaria de Zzeco (Ritazz Pereyrazz)', 'email': 'autotest@autotest.invalid'})
                for who, ship in ((dan, rita), (dan, paola), (fab, eco)):
                    env['sale.order'].create({
                        'partner_id': who.id, 'partner_shipping_id': ship.id,
                        'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 1})],
                    }).write({'state': 'sale'})
                stray = env['res.partner'].create({'name': 'Danielzz Xen Farias', 'email': 'autotest@autotest.invalid'})
                check("número nuevo: el contacto suelto del chat se reconoce como suelto",
                      cc.is_loose(env, stray) and not cc.is_loose(env, dan))
                check("número nuevo: dentro de la cuenta es la persona con su nombre",
                      cc.writer_in(env, stray, eco) == dan, cc.writer_in(env, stray, eco).name)
                hit_r = cc.find_site(env, stray, cc.order_scope(env, stray),
                                     'Secretaría de Zzeco recibe Ritazz Pereyrazz', linked=stray)
                check("número nuevo: la sede no se va al contacto suelto sin pedidos",
                      hit_r[2] == 'other' and hit_r[0].partner_shipping_id == rita
                      and hit_r[0].partner_id == dan,
                      (hit_r[2], hit_r[0].partner_shipping_id.name, hit_r[0].partner_id.name))

                def eco_draft(who):
                    return Draft.create({
                        'wa_account_id': account.id, 'partner_id': who.id,
                        'mobile_number': '+5493580000057', 'incoming_text': 'pedido',
                        'last_inbound_at': fields.Datetime.now()})
                for who, label in ((stray, 'escribe suelto'), (dan, 'ya reconocido')):
                    d_eco = eco_draft(who)
                    d_eco._build_order(config, {'items': [
                        one('Secretaría de Zzeco recibe Ritazz Pereyrazz'),
                        one('Secretaría de Zzeco recibe Paolazz Arabelzz')]}, [prod])
                    both = d_eco.order_id | d_eco.extra_order_ids
                    check(f"número nuevo ({label}): dos personas que reciben son dos "
                          f"cotizaciones, cada una a su sede y a nombre de quien pide",
                          len(both) == 2
                          and set(both.mapped('partner_shipping_id').ids) == {rita.id, paola.id}
                          and set(both.mapped('partner_id').ids) == {dan.id},
                          (both.mapped('partner_shipping_id.name'), both.mapped('partner_id.name')))
                # 2j) v1.103 — B378: sin stock va el reemplazo directo, sin preguntar.
                loc_id = int(env['ir.config_parameter'].sudo().get_param(
                    'cristal_agent.client_draft_stock_location_id') or 8)
                location = env['stock.location'].sudo().browse(loc_id)
                cat = env['product.category'].create({'name': 'Zzcat Autotest'})

                def storable(name, qty=0):
                    p = env['product.product'].create({
                        'name': name, 'sale_ok': True, 'type': 'consu', 'is_storable': True,
                        'categ_id': cat.id, 'list_price': 100.0})
                    if qty:
                        env['stock.quant'].sudo()._update_available_quantity(p, location, qty)
                    return p
                dyn = storable('Rejilla Zzdoble Zzcocina Zzdyn')
                ecoo = storable('Rejilla Zzcocina Zzecoo', 10)
                storable('Rejilla Zzcocina Zzecoo 2m', 50)          # otra medida: no
                storable('Rejilla Zzauto Zztexas', 80)              # otro tipo: no
                blem = storable('Lustra Zzblem 400cc')
                seiq = storable('Zzseiq protector', 5)
                blem.product_tmpl_id.cristal_alternative_ids = [(6, 0, [seiq.id])]
                check("stock: sin stock, el reemplazo directo es el del mismo tipo y medida",
                      cc.direct_alternative(env, dyn, 6) == ecoo,
                      cc.direct_alternative(env, dyn, 6).display_name)
                check("stock: si el reemplazo no alcanza, no hay reemplazo (decide Joaco)",
                      not cc.direct_alternative(env, dyn, 20))
                check("stock: manda la alternativa que Joaco cargó en el producto",
                      cc.direct_alternative(env, blem, 3) == seiq,
                      cc.direct_alternative(env, blem, 3).display_name)
                d_st = eco_draft(dan)
                d_st._build_order(config, {'items': [
                    {'texto': '6 rejillas', 'cantidad': 6, 'product_id': dyn.id},
                    {'texto': '20 lustra', 'cantidad': 20, 'product_id': blem.id}]}, [dyn, blem])
                got = d_st.order_id.order_line.mapped('product_id')
                check("stock: la cotización lleva el reemplazo y lo anota para Joaco",
                      ecoo in got and dyn not in got and 'cambié' in (d_st.note or ''),
                      (got.mapped('name'), d_st.note))
                check("stock: lo que no tiene reemplazo queda y te lo pregunta a vos",
                      blem in got and 'decidí vos' in (d_st.note or ''), d_st.note)
                # v1.109.7 — Lo que no alcanza no sale solo y al cliente no se le habla del stock.
                check("stock: si algo no alcanza, el borrador espera a Joaco",
                      'blem' in d_st.with_context(cristal_stock_stale_days=0)._short_stock().lower(),
                      d_st.with_context(cristal_stock_stale_days=0)._short_stock())
                # v1.109.8 — También en modo autónomo: con faltante raro no se confirma sola.
                st_block = d_st.with_context(cristal_stock_stale_days=0)._confirm_block(
                    config, d_st.order_id)
                check("stock: con faltante la cotización no se confirma sola",
                      'falta stock' in (st_block or ''), st_block)
                # v1.109.8 — Un kit (envase + gatillo) cuenta lo que alcanzan sus componentes.
                kit_bom = env['mrp.bom'].sudo().search(
                    [('type', '=', 'phantom'), ('product_id', '!=', False)], limit=1) \
                    if 'mrp.bom' in env else False
                if kit_bom:
                    kp = kit_bom.product_id
                    got_kit = cc.stock_by_product(env, kp).get(kp.id, 0.0)
                    check("stock: un kit muestra lo que alcanzan sus componentes",
                          got_kit == max(kp.with_context(location=int(
                              env['ir.config_parameter'].sudo().get_param(
                                  'cristal_agent.client_draft_stock_location_id') or 8)).free_qty,
                              0.0), (kp.display_name, got_kit))
                check("stock: «hoy tengo 2 cajas, el resto lo estoy reponiendo» no sale",
                      bool(ca.STOCK_TALK.search("Hoy tengo 2 cajas, el resto lo estoy reponiendo."))
                      and not ca.STOCK_TALK.search("Perfecto Paula, te armo la cotización de 40 "
                                                   "cajas a $ 15.150. No hay problema."))

                # 2e) v1.91 — Un bloque con el nombre de una persona no es una sede: va en el
                # mismo pedido, debajo de un título (B58: «Fede», «para Lety»).
                d_people = Draft.create({
                    'wa_account_id': account.id, 'partner_id': coop.id,
                    'mobile_number': '+5493580000056', 'incoming_text': 'pedido con nombres',
                    'last_inbound_at': fields.Datetime.now()})
                d_people._build_order(config, {'items': [
                    {'texto': '2 detergente', 'cantidad': 2, 'product_id': prod.id},
                    {'texto': '3 detergente', 'cantidad': 3, 'product_id': prod.id,
                     'sede': 'Fede'},
                    {'texto': '1 cosa rara', 'cantidad': 1, 'product_id': None,
                     'sede': 'Fede'}]}, [prod])
                o_people = d_people.order_id
                sect = o_people.order_line.filtered(lambda l: l.display_type == 'line_section')
                check("personas: un nombre que no es dirección queda como título del mismo pedido",
                      len(o_people) == 1 and not d_people.extra_order_ids
                      and sect.mapped('name') == ['Fede']
                      and sorted(o_people.order_line.filtered(
                          lambda l: l.product_id == prod).mapped('product_uom_qty')) == [2, 3]
                      and 'Fede: 1 cosa rara' in (d_people.unmatched_text or ''),
                      (o_people.order_line.mapped('name'), d_people.unmatched_text))
                d_people._discard("autotest")
                off = env['product.product'].create({
                    'name': 'Zzq Off Aerosol Autotest', 'list_price': 10, 'is_storable': False})
                check("catálogo: encuentra un producto por una marca de 3 letras",
                      off in cc.catalog_candidates(env, "1 aerosol zzq (mosquitos)\n2 zzq off"),
                      'no trajo el producto')
                check("pedido largo: en bloques o de muchos renglones va al modelo avanzado",
                      cc.is_long_order("1 blem\n3 bolsas\n-----------\nFede\n5 esponjas")
                      and cc.is_long_order('\n'.join(f"{i} producto{i}" for i in range(1, 17)))
                      and not cc.is_long_order("Hola, 2 lavandinas y 1 detergente"), 'criterio')

                # 3) Joaco contesta "no" con el código: se descarta y se cancela la cotización.
                owner_msg = inbound("no", number='+5493580000009')
                handled = cc.handle_owner_message(env, config, owner_msg, f"{d2.name} no")
                check("«no» de Joaco: descarta y cancela la cotización",
                      handled and d2.state == 'discarded' and order.state == 'cancel'
                      and not box['sent'], (handled, d2.state, order.state))

                # 4) Corrección y después "dale".
                d3 = client_says("Sumame 3 detergentes")
                owner_msg = inbound("x", number='+5493580000009')
                box['draft'] = 'Perfecto, mañana a la mañana te llega.'
                box['owner'].clear()
                cc.handle_owner_message(env, config, owner_msg,
                                        f"{d3.name} decile que mañana a la mañana")
                check("corrección: vuelve a esperar el OK con el texto nuevo",
                      d3.state == 'pending' and d3.draft_text == box['draft'], d3.state)
                check("corrección: le muestra a Joaco cómo quedó",
                      box['owner'] and box['draft'] in box['owner'][-1], box['owner'][-1:])
                cc.handle_owner_message(env, config, owner_msg, f"{d3.name} dale")
                check("«dale»: sale el corregido y la cotización sigue en borrador",
                      d3.state == 'sent' and box['sent'][-1]['text'].startswith(box['draft'])
                      and 'http' in box['sent'][-1]['text']
                      and d3.order_id.state == 'draft', (d3.state, d3.order_id.state))

                # 4b) Texto libre sin código ni cita, con UN solo borrador avisado: es la corrección.
                from ..services.owner_confirm import pending_requests
                if not cc._pending(env) and not pending_requests(env):
                    d3b = client_says("Y 3 detergentes más")
                    box['draft'] = 'Dale, el lunes te los llevamos.'
                    box['aprendizaje'] = 'Regla de autotest: las intercaladas vienen en caja'
                    taken = cc.handle_owner_message(
                        env, config, owner_msg,
                        "decile que se los llevamos el lunes, y ojo que las intercaladas "
                        "vienen en caja")
                    check("texto libre con un solo borrador esperando: lo corrige",
                          taken and d3b.state == 'pending' and d3b.draft_text == box['draft'],
                          (taken, d3b.state))
                    check("lo que Joaco enseña queda anotado y se lo dice",
                          'Regla de autotest' in (config.client_draft_knowledge or '')
                          and 'Anotado' in box['owner'][-1], box['owner'][-1:])
                    box['aprendizaje'] = ''
                    box['owner_verdict'] = {'borrador': None, 'accion': 'enviar',
                                            'instruccion': 'agregá que va con remito'}
                    box['draft'] = 'Dale, el lunes te los llevamos, con remito.'
                    cc.handle_owner_message(env, config, owner_msg, "agregale el remito y mandalo")
                    check("«cambiale esto y mandalo»: corrige y sale sin segundo OK",
                          d3b.state == 'sent' and box['sent'][-1]['text'].startswith(box['draft']),
                          d3b.state)
                    box['owner_verdict'] = None

                # 5) Un "ok" suelto de Joaco sin borradores esperando no se toma.
                if not cc._pending(env):
                    check("«ok» sin borradores esperando: sigue su camino",
                          cc.handle_owner_message(env, config, owner_msg, "ok") is False)

                # 6) "Gracias" no pide respuesta.
                box.update(tipo='otro', items=[], responder=False)
                d4 = client_says("Gracias!!")
                check("«gracias»: no arma consulta", d4.state == 'no_reply', d4.state)
                box['responder'] = True

                # 7) Mensaje nuevo reemplaza al borrador que esperaba.
                box.update(tipo='consulta')
                d5 = client_says("Tienen lavandina?")
                d6 = client_says("Y detergente?")
                check("mensaje nuevo: reemplaza al que esperaba",
                      d5.state == 'superseded' and d6.state == 'pending'
                      and 'lavandina' in d6.incoming_text, (d5.state, d6.state))

                # 8) Joaco contesta desde el celular: el borrador se da por atendido.
                Draft.mark_handled_by_phone(channel)
                check("contestó desde el celular: borrador atendido", d6.state == 'handled', d6.state)
                # v1.93 — respuestas automáticas de la app y cuentas nombradas en el mensaje.
                check("mensaje de ausencia: no es una persona",
                      cc.is_auto_reply(env, "Te comunicaste con Química Cristal. Te "
                                            "responderemos lo antes posible. Nuestros Horarios son")
                      and not cc.is_auto_reply(env, "Buenas!! Recibido, ya lo paso."))
                check("sede nombrada: los números coinciden enteros",
                      cc.site_matches("dispensario 12", "Dispensario 12 (Mariela)")
                      and not cc.site_matches("Dispensario 2", "Dispensario 12")
                      and not cc.site_matches("Dispensario 1", "Dispensario 11")
                      and cc.site_matches("Dispensario 1", "Dispensario 1")
                      and cc.site_matches("A2 Padel Indoor: Sarmiento 1989",
                                          "Administración A2PadelIndoor")
                      and cc.site_matches("A2 Padel Indoor: Sarmiento 1989", "Complejo A2")
                      and not cc.site_matches("A2 Padel Indoor", "Complejo Arena Club")
                      and not cc.site_matches("Fede", "Centro De Dia Proyectar S.A.S"))

                # 9) Una persona escribió en el chat: por un rato no se arman borradores.
                env['mail.message'].with_context(from_cristal_agent=True).create({
                    'author_id': owner.partner_id.id, 'body': '<p>Ahí te lo mando</p>',
                    'message_type': 'whatsapp_message', 'model': 'discuss.channel',
                    'res_id': channel.id})
                d7 = client_says("Dale, gracias. Otra consulta, tienen trapos?")
                check("una persona escribió: no se arma borrador", d7.state == 'handled', d7.state)

                # 9b) Seguimiento que arrancamos nosotros: espera el OK y sale con «dale todos».
                box['draft'] = 'Ya pasó un tiempo del último pedido. ¿Les preparo lo de siempre?'
                box['sent'].clear()
                push1 = env['product.product'].create({
                    'name': 'Desengrasante autotest 5 L', 'list_price': 900.0, 'sale_ok': True,
                    'is_storable': False})
                push2 = env['product.product'].create({
                    'name': 'Limpiador autotest 5 L', 'list_price': 800.0, 'sale_ok': True,
                    'is_storable': False})
                push2.standard_price = 100.0
                config.write({'client_draft_push_product_ids': [(6, 0, [push1.id, push2.id, prod.id])],
                              'client_draft_push_max': 1, 'client_draft_chiche_enabled': True,
                              'client_draft_chiche_max_discount': 15})
                box['out_items'] = [{'texto': 'detergente', 'cantidad': 2, 'product_id': prod.id}]
                box['out_sugeridos'] = [
                    {'texto': 'desengrasante', 'cantidad': 1, 'product_id': push1.id,
                     'motivo': 'lo usa en la cocina'},
                    {'texto': 'ya lo compra', 'cantidad': 1, 'product_id': prod.id}]
                box['out_chiche'] = {'product_id': push2.id, 'cantidad': 9, 'descuento': 50,
                                     'motivo': 'rubro que no compra'}
                out = Draft._create_outbound(config, company, contact, 'Se está atrasando')
                check("seguimiento nuestro: queda esperando el OK y no sale solo",
                      out and out.state == 'pending' and out.direction == 'out'
                      and not box['sent'], out and out.state)
                # v1.92 — Una cuenta que pidió esta semana no entra en los seguimientos.
                env['sale.order'].create({
                    'partner_id': coop.id,
                    'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 1})],
                }).write({'state': 'sale'})
                check("seguimiento: no se le escribe a quien pidió en estos días",
                      'pedido' in Draft._outbound_skip_reason(coop), 'no la salteó')
                oline =out.order_id.order_line.filtered(
                    lambda l: not l.display_type and l.product_id.type != 'service') \
                    if out else env['sale.order.line']
                opts = out.order_id.sale_order_option_ids if out else env['sale.order.option']
                check("seguimiento: lo de siempre va como renglón y lo ofrecido como opcional",
                      out and out.order_id.state == 'draft'
                      and oline.mapped('product_id') == prod
                      and opts.mapped('product_id') == (push1 | push2),
                      (oline.mapped('product_id.name'), opts.mapped('product_id.name')))
                ch = opts.filtered(lambda o: o.product_id == push2)
                check("chiche: uno solo, con el descuento topeado por el piso de margen",
                      len(ch) == 1 and ch.discount == 15
                      and not opts.filtered(lambda o: o.product_id == push1).discount
                      and 'CHICHE' in (out.suggested_text or ''), ch.mapped('discount'))
                if out:
                    # v1.106.1 — Muchos seguimientos: en varios mensajes, sin perder ninguno.
                    many = out | env['cristal.agent.client.draft'].create([{
                        'direction': 'out', 'kind': 'seguimiento', 'state': 'pending',
                        'wa_account_id': out.wa_account_id.id, 'partner_id': out.partner_id.id,
                        'mobile_number': out.mobile_number, 'notify_via': 'screen',
                        'draft_text': 'Texto de prueba. ' * 24} for _i in range(11)])
                    box['owner'].clear()
                    told = cc.tell_outbound(env, config, many)
                    check("aviso de la mañana: entra en WhatsApp y están todos",
                          told == 12 and len(box['owner']) > 1
                          and all(len(o) < 4000 for o in box['owner'])
                          and all(any(d.name in o for o in box['owner']) for d in many)
                          and sum('dale todos' in o for o in box['owner']) == 1
                          and all(d.notify_via == 'whatsapp' for d in many),
                          (told, [len(o) for o in box['owner']]))
                    (many - out).write({'state': 'no_reply'})
                    out.notify_via = 'whatsapp'
                    cc.handle_owner_message(env, config, owner_msg, "dale todos")
                    check("«dale todos»: sale el seguimiento con el enlace a la cotización",
                          out.state == 'sent' and box['sent']
                          and box['sent'][-1]['text'].startswith(box['draft'])
                          and 'http' in box['sent'][-1]['text'], out.state)

                # 9a bis) v1.105 — No se saluda dos veces el mismo día (d7: ya le escribimos).
                check("saludo: si hoy ya le escribimos, no vuelve a saludar",
                      cc.drop_greeting(env, channel, "Buenas!! Perfecto, ya lo paso.")
                      == "Perfecto, ya lo paso."
                      and cc.drop_greeting(env, channel, "Hola Caro, ¿cómo estás? te confirmo")
                      == "Te confirmo"
                      and cc.drop_greeting(env, channel, "Buenas noticias: llegó la mopa")
                      == "Buenas noticias: llegó la mopa"
                      and cc.drop_greeting(env, env['discuss.channel'], "Buenas!! Dale")
                      == "Buenas!! Dale",
                      cc.drop_greeting(env, channel, "Buenas!! Perfecto, ya lo paso."))
                # 9b bis) v1.105 — B624: un contacto suelto de nombre parecido y sin pedidos
                # no le saca el pedido a la cuenta que escribe.
                trad = env['res.partner'].create({
                    'name': 'Zztradicion Alimentos', 'is_company': True,
                    'email': 'autotest@autotest.invalid'})
                env['res.partner'].create({
                    'name': 'Zztradicion Cafeteria', 'email': 'autotest@autotest.invalid'})
                env['sale.order'].create({
                    'partner_id': trad.id,
                    'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 1})],
                }).write({'state': 'sale'})
                f_order, f_partner, f_where = cc.find_site(
                    env, trad, [('partner_id', 'child_of', trad.id)], 'Zztradicion Cafeteria')
                check("sede: un contacto suelto parecido y sin pedidos no se lleva el pedido",
                      f_where == '' and not f_order, (f_where, f_partner.name))
                check("saludo automático del teléfono del cliente: se reconoce",
                      bool(cc._RE_CLIENT_GREETING.search(cc._plain_norm(
                          "¡Gracias por comunicarte con Tradición Café!")))
                      and not cc._RE_CLIENT_GREETING.search("gracias, te encargo 4 rejillas"))

                # 9c) v1.105 — Seguimientos con el tono de Joaco (14/12/2026).
                check("tono: lo que suena a reto se detecta",
                      all(cc.tone_issue(t) for t in (
                          "El último pedido fue el 4/11 y ya te toca reponer detergente.",
                          "Hace rato que no nos hacen un pedido.",
                          "Hola, soy Joaco, de Cristal.")))
                check("tono: lo que aprobó Joaco pasa",
                      not any(cc.tone_issue(t) for t in (
                          "Soy Joaco, de Cristal. ¿Cómo vienen con detergente, lavandina y "
                          "desodorante de pino? ¿Te armo la reposición?",
                          "Te escribo por la cotización que les pasé el 3/12, que vence "
                          "mañana. ¿La dejamos confirmada así la preparamos?")))
                inst = env['res.partner'].create({'name': 'Escuela Autotest', 'is_company': True,
                                                  'mobile': '+5493580000071'})
                caro = env['res.partner'].create({'name': 'Carozz Autotest', 'type': 'contact',
                                                  'parent_id': inst.id,
                                                  'mobile': '+5493580000072'})
                env['sale.order'].create({
                    'partner_id': caro.id,
                    'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 1})],
                }).write({'state': 'sale',
                          'date_order': fields.Datetime.now() - timedelta(days=40)})
                check("seguimiento: se le escribe a la persona que pide, no a la empresa",
                      Draft._outbound_contact(inst) == caro, Draft._outbound_contact(inst).name)
                box['draft'] = 'Soy Joaco, de Cristal. ¿Cómo vienen? ¿Te armo la reposición?'
                box['out_cotizar'] = False
                d_seg = Draft._create_outbound(config, inst, caro, 'Recompra')
                check("seguimiento: el primer mensaje va sin cotización y con el nombre",
                      d_seg.state == 'pending' and not d_seg.order_id
                      and cc.greeting_name(d_seg) == 'Carozz',
                      (d_seg.state, d_seg.order_id.name, cc.greeting_name(d_seg)))
                box['out_cotizar'] = True
                # Sin la política de plantillas: un feriado no puede voltear el autotest.
                DraftP = Draft.with_context(wa_policy_bypass=True)
                check("seguimiento: sin charla reciente se le puede escribir",
                      DraftP._outbound_number_skip(config, inst, caro) == '',
                      DraftP._outbound_number_skip(config, inst, caro))
                wa_msg = env['whatsapp.message'].create({
                    'mobile_number': '+5493580000071', 'message_type': 'outbound',
                    'state': 'sent', 'wa_account_id': account.id})
                check("seguimiento: si ya se le escribió a otro contacto de la empresa, no",
                      bool(DraftP._outbound_number_skip(config, inst, caro)))
                env['res.partner'].create({'name': 'Gimnasio Zzsinergym (Agus)', 'type': 'delivery',
                                           'parent_id': inst.id})
                env['res.partner'].create({'name': 'Zzsinergym',
                                           'mobile': '+5493580000073'})
                wa_msg.mobile_number = '+5493580000073'
                check("seguimiento: cuenta el chat del mismo lugar cargado como contacto suelto",
                      bool(DraftP._outbound_number_skip(config, inst, caro)))
                wa_msg.write({'mobile_number': '+5493580000072', 'state': 'error',
                              'failure_reason': 'rechazo de prueba'})
                d_seg.write({'state': 'sent', 'resolved_at': fields.Datetime.now(),
                             'sent_text': box['draft']})
                Draft._check_outbound_delivery(config)
                check("seguimiento: si Meta lo rechaza después, deja de figurar enviado",
                      d_seg.state == 'error' and 'rechazo' in (d_seg.resolution or ''),
                      (d_seg.state, d_seg.resolution))
                if 'cristal.inst.call.wizard' in env:
                    inst.inst_is = True
                    d_seg._register_inst_contact(box['draft'])
                    check("cadencia: después del primer mensaje va otro mensaje, no una llamada",
                          (inst.inst_custom_step or '').startswith(SECOND_STEP)
                          and inst.inst_postponed_until >= fields.Date.today() + timedelta(days=4)
                          and 'segundo mensaje va' in DraftP._outbound_number_skip(
                              config, inst, caro),
                          (inst.inst_custom_step, inst.inst_postponed_until))
                    env['cristal.inst.call'].search([('partner_id', '=', inst.id)]).write(
                        {'date': fields.Datetime.now() - timedelta(days=7)})
                    check("cadencia: en su fecha, el segundo mensaje puede salir",
                          DraftP._outbound_number_skip(config, inst, caro) == ''
                          and 'SEGUNDO MENSAJE' in cc.outbound_facts(env, d_seg),
                          DraftP._outbound_number_skip(config, inst, caro))
                    d_seg._register_inst_contact(box['draft'])
                    check("cadencia: después del segundo recién va la llamada, con nombre y número",
                          'llamar a Carozz' in (inst.inst_custom_step or '')
                          and '3580000072' in inst.inst_custom_step
                          and 'toca la llamada' in DraftP._outbound_number_skip(
                              config, inst, caro), inst.inst_custom_step)
                    d_rep = Draft.create({
                        'wa_account_id': account.id, 'partner_id': caro.id, 'kind': 'otro',
                        'mobile_number': '+5493580000072',
                        'incoming_text': 'Todavía tengo stock, gracias'})
                    d_rep._register_inst_reply({'proximo_paso': {
                        'paso': 'ver si necesita reponer', 'dias': 15}})
                    check("próximo paso: lo que contesta el cliente lo cambia, con fecha hábil",
                          inst.inst_custom_step == 'ver si necesita reponer'
                          and inst.inst_postponed_until >= fields.Date.today() + timedelta(days=14)
                          and inst.inst_postponed_until.weekday() < 5,
                          (inst.inst_custom_step, inst.inst_postponed_until))
                caro.agent_opt_out = True
                check("seguimiento: nunca a quien está en «No contactar»",
                      'No contactar' in DraftP._outbound_number_skip(config, inst, caro))

                # 10) Apagado: no registra nada.
                config.client_draft_enabled = False
                before = Draft.search_count([])
                msg = inbound("Hola")
                check("apagado: la cuenta no se toma",
                      not cc.is_client_message(config, msg) and Draft.search_count([]) == before)
                raise _SelftestRollback()
        except _SelftestRollback:
            pass
        except Exception as e:  # noqa: BLE001
            _logger.exception("Autotest borradores de empresas")
            results.append(("el autotest corrió entero", False, str(e)[:300]))
        return results
