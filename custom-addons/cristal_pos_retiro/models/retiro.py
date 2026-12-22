# -*- coding: utf-8 -*-
import base64
import json
import logging
import re
import secrets
from datetime import timedelta
from urllib.parse import quote

from odoo import _, api, fields, models
from odoo.tools import format_amount

_logger = logging.getLogger(__name__)

LINK_DAYS = 7          # el link de firma vence a los 7 días
REMIND_HOURS = 24      # pendiente más de 24 h → tarea al responsable
MAX_SIGNATURE_BYTES = 2 * 1024 * 1024


def _wa_digits(phone):
    """Celular argentino → 549 + característica + número (sin 0 ni 15), para wa.me."""
    d = re.sub(r'\D', '', phone or '')
    if not d:
        return ''
    if d.startswith('54'):
        d = d[2:]
    if d.startswith('9'):
        d = d[1:]
    if d.startswith('0'):
        d = d[1:]
    # "358 15 4123456" → "358 4123456" (característica de 2 a 4 dígitos + 15)
    if len(d) == 12:
        for pos in (2, 3, 4):
            if d[pos:pos + 2] == '15':
                d = d[:pos] + d[pos + 2:]
                break
    if len(d) != 10:
        return ''
    return '549' + d


class CristalPosRetiro(models.Model):
    _name = 'cristal.pos.retiro'
    _description = 'Retiro a cuenta corriente (firma del cliente)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'
    _rec_name = 'name'

    name = fields.Char('Retiro', compute='_compute_name', store=True)
    token = fields.Char('Token', required=True, copy=False, index=True,
                        default=lambda self: secrets.token_urlsafe(24), groups='point_of_sale.group_pos_user')
    state = fields.Selection([
        ('pending', 'Pendiente de firma'),
        ('signed', 'Firmado'),
        ('cancel', 'Anulado'),
    ], string='Estado', default='pending', required=True, tracking=True, index=True)

    pos_order_uuid = fields.Char('UUID del ticket', index=True, copy=False)
    pos_order_id = fields.Many2one('pos.order', 'Ticket', index=True, ondelete='set null')
    invoice_id = fields.Many2one('account.move', 'Factura', related='pos_order_id.account_move', store=True)
    config_id = fields.Many2one('pos.config', 'Caja')
    user_id = fields.Many2one('res.users', 'Cajero', default=lambda self: self.env.user)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    partner_id = fields.Many2one('res.partner', 'Cliente (cuenta corriente)', required=True, index=True)
    commercial_partner_id = fields.Many2one('res.partner', 'Empresa', related='partner_id.commercial_partner_id',
                                            store=True, index=True)

    person_name = fields.Char('Retira', required=True, tracking=True)
    person_dni = fields.Char('DNI', tracking=True)
    person_phone = fields.Char('Celular', tracking=True)

    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    amount = fields.Monetary('Total del retiro', currency_field='currency_id')
    lines_json = fields.Text('Detalle (JSON)')

    signature = fields.Binary('Firma', attachment=True, copy=False)
    signed_at = fields.Datetime('Firmado el', copy=False, tracking=True)
    signed_ip = fields.Char('IP de la firma', copy=False)
    signed_user_agent = fields.Char('Dispositivo de la firma', copy=False)
    sign_channel = fields.Selection([
        ('qr', 'QR en la pantalla del cliente'),
        ('whatsapp', 'Link por WhatsApp'),
        ('caja', 'En la caja'),
    ], string='Cómo firmó', copy=False)
    expires_at = fields.Datetime('Link vence', default=lambda self: fields.Datetime.now() + timedelta(days=LINK_DAYS))
    attached = fields.Boolean('Comprobante adjunto a la factura', copy=False)
    no_wait = fields.Boolean('Se cerró sin esperar la firma', copy=False)
    email_sent = fields.Boolean('Comprobante enviado por email', copy=False)

    @api.depends('pos_order_id.name', 'person_name')
    def _compute_name(self):
        for rec in self:
            ref = rec.pos_order_id.name or _('Retiro')
            rec.name = '%s — %s' % (ref, rec.person_name or '')

    # ------------------------------------------------------------------ helpers
    def _lines(self):
        self.ensure_one()
        try:
            return json.loads(self.lines_json or '[]')
        except ValueError:
            return []

    def _sign_url(self, channel=None):
        self.ensure_one()
        url = '%s/retiro/%s' % (self.sudo().get_base_url(), self.sudo().token)
        if channel:
            url += '?c=%s' % channel
        return url

    def _qr_data_uri(self):
        self.ensure_one()
        png = self.env['ir.actions.report'].barcode(
            'QR', self._sign_url('qr'), width=360, height=360, humanreadable=0)
        return 'data:image/png;base64,' + base64.b64encode(png).decode()

    def _amount_str(self):
        self.ensure_one()
        return format_amount(self.env, self.amount or 0.0, self.currency_id)

    def _wa_link(self):
        self.ensure_one()
        digits = _wa_digits(self.person_phone)
        if not digits:
            return ''
        empresa = self.commercial_partner_id.name or self.partner_id.name
        text = _(
            "Hola %(name)s, para registrar el retiro de mercadería de Química Cristal a cuenta "
            "corriente de %(empresa)s (%(amount)s), firmá desde acá: %(url)s",
            name=(self.person_name or '').split(' ')[0], empresa=empresa,
            amount=self._amount_str(), url=self._sign_url('whatsapp'))
        return 'https://wa.me/%s?text=%s' % (digits, quote(text))

    def _pos_payload(self):
        self.ensure_one()
        return {
            'id': self.id,
            'state': self.state,
            'url': self._sign_url('qr'),
            'url_caja': self._sign_url('caja'),
            'qr': self._qr_data_uri() if self.state == 'pending' else False,
            'wa_link': self._wa_link(),
            'person_name': self.person_name,
            'empresa': self.commercial_partner_id.name or self.partner_id.name,
            'amount': self._amount_str(),
        }

    # ------------------------------------------------------------------ API de la caja
    @api.model
    def cristal_retiro_suggestions(self, partner_id):
        """Personas que ya retiraron para esta empresa (las más recientes primero)."""
        partner = self.env['res.partner'].browse(int(partner_id or 0)).exists()
        if not partner:
            return []
        recs = self.search([('commercial_partner_id', '=', partner.commercial_partner_id.id),
                            ('state', '!=', 'cancel')], limit=60)
        seen, out = set(), []
        for r in recs:
            key = (r.person_dni or r.person_name or '').strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            out.append({'name': r.person_name, 'dni': r.person_dni or '', 'phone': r.person_phone or ''})
            if len(out) >= 8:
                break
        return out

    @api.model
    def cristal_retiro_create(self, vals):
        """Crea (o actualiza, si ya existe para ese ticket) el retiro pendiente de firma."""
        name = (vals.get('name') or '').strip()
        partner_id = int(vals.get('partner_id') or 0)
        if not name or not partner_id:
            return {'error': _('Faltan el nombre de quien retira o el cliente.')}
        data = {
            'person_name': name,
            'person_dni': (vals.get('dni') or '').strip() or False,
            'person_phone': (vals.get('phone') or '').strip() or False,
            'partner_id': partner_id,
            'amount': float(vals.get('amount') or 0.0),
            'lines_json': json.dumps(vals.get('lines') or [], ensure_ascii=False),
            'config_id': int(vals.get('config_id') or 0) or False,
        }
        uuid = vals.get('order_uuid') or False
        rec = self.browse()
        if uuid:
            rec = self.search([('pos_order_uuid', '=', uuid), ('state', '!=', 'cancel')], limit=1)
        if rec and rec.state == 'signed':
            return rec._pos_payload()
        if rec:
            rec.write(data)
        else:
            data['pos_order_uuid'] = uuid
            rec = self.create(data)
            if uuid:
                order = self.env['pos.order'].search([('uuid', '=', uuid)], limit=1)
                if order:
                    rec.pos_order_id = order
        return rec._pos_payload()

    @api.model
    def cristal_retiro_state(self, retiro_id):
        rec = self.browse(int(retiro_id or 0)).exists()
        if not rec:
            return {'state': 'missing'}
        return {'state': rec.state, 'person_name': rec.person_name,
                'signed_at': fields.Datetime.to_string(rec.signed_at) if rec.signed_at else False}

    @api.model
    def cristal_retiro_no_wait(self, retiro_id):
        rec = self.browse(int(retiro_id or 0)).exists()
        if rec and rec.state == 'pending':
            rec.no_wait = True
            rec.message_post(body=_('La caja cerró la venta sin esperar la firma.'))
        return True

    # ------------------------------------------------------------------ firma (página pública)
    def _is_signable(self):
        self.ensure_one()
        return self.state == 'pending' and (not self.expires_at or self.expires_at > fields.Datetime.now())

    def _do_sign(self, signature_b64, ip=None, user_agent=None, channel=None):
        self.ensure_one()
        raw = base64.b64decode(signature_b64)
        if len(raw) > MAX_SIGNATURE_BYTES or not raw.startswith(b'\x89PNG'):
            raise ValueError('firma inválida')
        self.write({
            'signature': base64.b64encode(raw),
            'signed_at': fields.Datetime.now(),
            'signed_ip': (ip or '')[:64],
            'signed_user_agent': (user_agent or '')[:255],
            'sign_channel': channel if channel in ('qr', 'whatsapp', 'caja') else 'qr',
            'state': 'signed',
        })
        self.activity_ids.unlink()
        self.message_post(body=_('Firmado por %(name)s%(dni)s.', name=self.person_name,
                                 dni=(' (DNI %s)' % self.person_dni) if self.person_dni else ''))
        self._schedule_attach()

    def _render_pdf(self):
        self.ensure_one()
        tz = self.user_id.tz or 'America/Argentina/Cordoba'
        pdf, _fmt = self.env['ir.actions.report'].sudo().with_context(tz=tz, lang='es_AR')._render_qweb_pdf(
            'cristal_pos_retiro.action_report_retiro', self.ids)
        return pdf

    @api.model
    def _schedule_attach(self):
        """El PDF tarda unos segundos: se arma en segundo plano para que firmar y cobrar sea instantáneo."""
        cron = self.env.ref('cristal_pos_retiro.cron_retiros_pendientes', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    def _attach_to_invoice(self):
        """Adjunta el comprobante firmado a la factura del ticket (una sola vez)."""
        for rec in self.sudo():
            if rec.state != 'signed' or rec.attached or not rec.pos_order_id:
                continue
            move = rec.pos_order_id.account_move
            # Sin factura (ticket sin facturar): el comprobante queda en el retiro mismo.
            if not move and rec.pos_order_id.state not in ('paid', 'done'):
                continue
            try:
                pdf = rec._render_pdf()
            except Exception:
                _logger.exception('cristal_pos_retiro: no se pudo generar el PDF del retiro %s', rec.id)
                continue
            target = move or rec
            fname = 'Retiro %s - %s.pdf' % (rec.pos_order_id.name or rec.id, rec.person_name or '')
            att = self.env['ir.attachment'].sudo().create({
                'name': fname.replace('/', '-'),
                'type': 'binary',
                'datas': base64.b64encode(pdf),
                'res_model': target._name,
                'res_id': target.id,
                'mimetype': 'application/pdf',
            })
            target.message_post(
                body=_('Retiro a cuenta corriente firmado por %(name)s%(dni)s.', name=rec.person_name,
                       dni=(' (DNI %s)' % rec.person_dni) if rec.person_dni else ''),
                attachment_ids=att.ids,
            )
            rec.attached = True
            rec._send_comprobante_email(att)

    def _send_comprobante_email(self, attachment):
        """Manda el comprobante firmado por email a la empresa (y al contacto, si tiene otro email)."""
        self.ensure_one()
        if self.email_sent:
            return
        partners = (self.commercial_partner_id | self.partner_id).filtered(lambda p: p.email)
        if not partners:
            self.message_post(body=_('No se mandó el comprobante por email: la empresa no tiene email cargado.'))
            self.email_sent = True
            return
        template = self.env.ref('cristal_pos_retiro.mail_template_retiro', raise_if_not_found=False)
        if not template:
            return
        template.sudo().send_mail(self.id, force_send=False, email_values={
            'attachment_ids': [attachment.id],
            'recipient_ids': [(6, 0, partners.ids)],
        })
        self.email_sent = True
        self.message_post(body=_('Comprobante enviado por email a %s.', ', '.join(partners.mapped('email'))))

    # ------------------------------------------------------------------ vínculo con el ticket
    @api.model
    def _link_orders(self, orders):
        for order in orders:
            if not order.uuid:
                continue
            recs = self.sudo().search([('pos_order_uuid', '=', order.uuid), ('pos_order_id', '=', False)])
            if recs:
                recs.pos_order_id = order
            if self.sudo().search_count([('pos_order_id', '=', order.id), ('state', '=', 'signed'),
                                         ('attached', '=', False)]):
                self._schedule_attach()

    # ------------------------------------------------------------------ cron
    @api.model
    def _cron_pendientes(self):
        now = fields.Datetime.now()
        pending = self.search([('state', '=', 'pending')])
        # 1) tickets que llegaron después (caja sin conexión): vincular
        for rec in pending.filtered(lambda r: not r.pos_order_id and r.pos_order_uuid):
            order = self.env['pos.order'].search([('uuid', '=', rec.pos_order_uuid)], limit=1)
            if order:
                rec.pos_order_id = order
        # 2) firmados sin adjuntar (la factura se hizo después)
        self.search([('state', '=', 'signed'), ('attached', '=', False),
                     ('pos_order_id', '!=', False)])._attach_to_invoice()
        # 3) links vencidos sin ticket: la venta no se hizo → anular
        pending.filtered(lambda r: r.expires_at and r.expires_at < now and not r.pos_order_id).write(
            {'state': 'cancel'})
        # 4) pendiente más de 24 h con ticket → tarea al responsable
        user_id = int(self.env['ir.config_parameter'].sudo().get_param(
            'cristal_pos_retiro.responsable_user_id', '2') or 2)
        user = self.env['res.users'].browse(user_id).exists()
        if not user:
            return
        limit = now - timedelta(hours=REMIND_HOURS)
        for rec in pending.filtered(lambda r: r.state == 'pending' and r.pos_order_id
                                    and r.create_date < limit and not r.activity_ids):
            rec.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=_('Retiro sin firmar: %s', rec.person_name),
                note=_('%(name)s retiró %(amount)s a cuenta corriente de %(empresa)s y todavía no firmó. '
                       'Link para reenviarle: %(url)s',
                       name=rec.person_name, amount=rec._amount_str(),
                       empresa=rec.commercial_partner_id.name, url=rec._sign_url('whatsapp')),
            )

    # ------------------------------------------------------------------ botones del backend
    def action_open_sign_page(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self._sign_url('caja'), 'target': 'new'}

    def action_open_whatsapp(self):
        self.ensure_one()
        link = self._wa_link()
        if not link:
            return False
        return {'type': 'ir.actions.act_url', 'url': link, 'target': 'new'}

    def action_print(self):
        return self.env.ref('cristal_pos_retiro.action_report_retiro').report_action(self)

    def action_cancel(self):
        self.filtered(lambda r: r.state == 'pending').write({'state': 'cancel'})
