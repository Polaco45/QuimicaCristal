# -*- coding: utf-8 -*-
"""Ingreso sin contraseña.

- Link personal (/w/<token>) que manda Claudio o se genera desde la ficha del cliente:
  firmado, vale 30 días. Entra "verificado": ve sus pedidos, su dirección y puede repetir.
- Celular escrito en la web: si coincide con un cliente se le arma el pedido a su nombre,
  pero sin mostrarle datos guardados (no está verificado que sea él). La confirmación le
  llega a SU WhatsApp, así que un pedido ajeno se nota enseguida.

La sesión se guarda en una cookie firmada que dura un año."""
import hashlib
import hmac
import re
import time

from odoo import api, fields, models

LINK_DAYS = 30
SESSION_DAYS = 365


def phone_digits(text):
    """Los 10 dígitos de un celular argentino (358 4123456), o '' si no alcanza."""
    digits = re.sub(r'\D', '', text or '')
    if digits.startswith('549'):
        digits = digits[3:]
    elif digits.startswith('54'):
        digits = digits[2:]
    if digits.startswith('0'):
        digits = digits[1:]
    # 358 15 4123456 → 358 4123456
    if len(digits) == 12 and digits[3:5] == '15':
        digits = digits[:3] + digits[5:]
    return digits[-10:] if len(digits) >= 10 else ''


class CristalWebAuth(models.AbstractModel):
    _name = 'cristal.web.auth'
    _description = 'Ingreso a la web Cristal Mayorista'

    def _sign(self, payload):
        secret = self.env['ir.config_parameter'].sudo().get_param('database.secret') or ''
        return hmac.new(secret.encode(), ('cwm:' + payload).encode(),
                        hashlib.sha256).hexdigest()[:32]

    def _pack(self, *parts):
        payload = '.'.join(str(p) for p in parts)
        return f"{payload}.{self._sign(payload)}"

    def _unpack(self, token, n):
        parts = (token or '').split('.')
        if len(parts) != n + 1:
            return None
        payload, sig = '.'.join(parts[:-1]), parts[-1]
        if not hmac.compare_digest(sig, self._sign(payload)):
            return None
        return parts[:-1]

    # ── Link personal ──
    @api.model
    def link_token(self, partner, days=LINK_DAYS):
        exp = int(time.time()) + days * 86400
        return self._pack('L', partner.id, exp)

    @api.model
    def partner_from_link(self, token):
        parts = self._unpack(token, 3)
        if not parts or parts[0] != 'L':
            return self.env['res.partner']
        try:
            pid, exp = int(parts[1]), int(parts[2])
        except ValueError:
            return self.env['res.partner']
        if exp < time.time():
            return self.env['res.partner']
        return self.env['res.partner'].sudo().browse(pid).exists()

    # ── Cookie de sesión ──
    @api.model
    def session_value(self, partner, level):
        exp = int(time.time()) + SESSION_DAYS * 86400
        return self._pack('S', partner.id, level, exp)

    @api.model
    def read_session(self, value):
        """(partner, level) con level 'link' (verificado) o 'phone'; vacío si no hay."""
        parts = self._unpack(value, 4)
        empty = (self.env['res.partner'], None)
        if not parts or parts[0] != 'S' or parts[2] not in ('link', 'phone'):
            return empty
        try:
            pid, exp = int(parts[1]), int(parts[3])
        except ValueError:
            return empty
        if exp < time.time():
            return empty
        partner = self.env['res.partner'].sudo().browse(pid).exists()
        if not partner or not partner.active:
            return empty
        return partner, parts[2]

    # ── Búsqueda por celular ──
    @api.model
    def partner_from_phone(self, phone):
        digits = phone_digits(phone)
        if not digits:
            return self.env['res.partner']
        Partner = self.env['res.partner'].sudo()
        domain = ['|', ('phone_sanitized', '=', '+549' + digits),
                  ('phone_sanitized', '=', '+54' + digits)]
        partners = Partner.search(domain + [('active', '=', True)], order='id desc', limit=5)
        if not partners:
            partners = Partner.search(['|', ('mobile', 'like', digits[-7:]),
                                       ('phone', 'like', digits[-7:]),
                                       ('active', '=', True)], order='id desc', limit=20)
            partners = partners.filtered(
                lambda p: phone_digits(p.mobile) == digits or phone_digits(p.phone) == digits)
        if not partners:
            return Partner
        # Preferir el que ya compró y el que tiene la lista mayorista.
        def score(p):
            bought = self.env['sale.order'].sudo().search_count(
                [('partner_id', '=', p.id), ('state', 'in', ('sale', 'done'))])
            return (bool(bought), p.property_product_pricelist.name == 'Lista Mayorista', p.id)
        return max(partners, key=score)

    @api.model
    def public_link(self, partner, website=None):
        website = website or self.env['cristal.web.shop']._website()
        base = (website.domain or '').rstrip('/') or website.get_base_url()
        if base and not base.startswith('http'):
            base = 'https://' + base
        return f"{base}/w/{self.link_token(partner)}"


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def action_cristal_web_link(self):
        """Botón de la ficha: arma el link personal a la web (para copiar y mandar)."""
        self.ensure_one()
        link = self.env['cristal.web.auth'].public_link(self)
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': 'Link a la web Cristal Mayorista (30 días)', 'message': link,
                       'sticky': True, 'type': 'info'},
        }
