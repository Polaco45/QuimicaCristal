# -*- coding: utf-8 -*-
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class CristalRetiroController(http.Controller):

    def _get(self, token):
        if not token or len(token) < 20:
            return request.env['cristal.pos.retiro'].sudo().browse()
        return request.env['cristal.pos.retiro'].sudo().search([('token', '=', token)], limit=1)

    @http.route('/retiro/<string:token>', type='http', auth='public', methods=['GET'], sitemap=False)
    def retiro_page(self, token, c=None, **kw):
        rec = self._get(token)
        if not rec:
            status = 'invalid'
        elif rec.state == 'signed':
            status = 'signed'
        elif rec.state == 'cancel':
            status = 'invalid'
        elif not rec._is_signable():
            status = 'expired'
        else:
            status = 'pending'
        values = {
            'rec': rec,
            'status': status,
            'token': token,
            'channel': c if c in ('qr', 'whatsapp', 'caja') else 'qr',
            'lines': rec._lines() if rec else [],
            'amount': rec._amount_str() if rec else '',
            'empresa': (rec.commercial_partner_id.name or rec.partner_id.name) if rec else '',
            'company': rec.company_id if rec else request.env.company.sudo(),
        }
        response = request.render('cristal_pos_retiro.retiro_sign_page', values)
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        response.headers['Cache-Control'] = 'no-store'
        return response

    @http.route('/retiro/<string:token>/firmar', type='json', auth='public', methods=['POST'], csrf=False)
    def retiro_sign(self, token, signature=None, channel=None, **kw):
        rec = self._get(token)
        if not rec:
            return {'ok': False, 'error': 'El link no es válido.'}
        if rec.state == 'signed':
            return {'ok': True, 'already': True}
        if not rec._is_signable():
            return {'ok': False, 'error': 'El link venció. Pedile uno nuevo a la caja.'}
        if not signature or not isinstance(signature, str) or ',' not in signature:
            return {'ok': False, 'error': 'Falta la firma.'}
        try:
            rec._do_sign(
                signature.split(',', 1)[1],
                ip=request.httprequest.remote_addr,
                user_agent=request.httprequest.headers.get('User-Agent'),
                channel=channel,
            )
        except ValueError:
            return {'ok': False, 'error': 'No se pudo leer la firma. Probá de nuevo.'}
        return {'ok': True}

    @http.route('/retiro/<string:token>/comprobante', type='http', auth='public', methods=['GET'], sitemap=False)
    def retiro_pdf(self, token, **kw):
        rec = self._get(token)
        if not rec or rec.state != 'signed':
            return request.not_found()
        pdf = rec._render_pdf()
        return request.make_response(pdf, headers=[
            ('Content-Type', 'application/pdf'),
            ('Content-Disposition', 'inline; filename="comprobante-retiro.pdf"'),
            ('Cache-Control', 'no-store'),
        ])
