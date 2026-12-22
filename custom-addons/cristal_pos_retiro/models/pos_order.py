# -*- coding: utf-8 -*-
import json
import logging

from odoo import _, fields, models

_logger = logging.getLogger(__name__)


class PosOrder(models.Model):
    _inherit = 'pos.order'

    # Viajan con el ticket desde la caja: si la caja estaba sin conexión cuando se pidió
    # la firma, con estos datos se crea el retiro pendiente al sincronizar.
    cristal_retiro_name = fields.Char('Retira (nombre)', copy=False)
    cristal_retiro_dni = fields.Char('Retira (DNI)', copy=False)
    cristal_retiro_phone = fields.Char('Retira (celular)', copy=False)

    def _process_saved_order(self, draft):
        res = super()._process_saved_order(draft)
        if not draft:
            try:
                with self.env.cr.savepoint():
                    self._cristal_retiro_after_sync()
            except Exception:
                _logger.exception('cristal_pos_retiro: falló el vínculo del retiro con %s', self.name)
        return res

    def _cristal_retiro_after_sync(self):
        Retiro = self.env['cristal.pos.retiro'].sudo()
        for order in self:
            Retiro._link_orders(order)
            if not order.cristal_retiro_name or not order.partner_id:
                continue
            if Retiro.search_count([('pos_order_id', '=', order.id)]):
                continue
            # La caja no llegó a crear el retiro (sin conexión): queda pendiente para firmar.
            lines = [{'qty': l.qty, 'name': l.full_product_name or l.product_id.display_name,
                      'total': l.price_subtotal_incl} for l in order.lines]
            rec = Retiro.create({
                'pos_order_uuid': order.uuid,
                'pos_order_id': order.id,
                'partner_id': order.partner_id.id,
                'person_name': order.cristal_retiro_name,
                'person_dni': order.cristal_retiro_dni or False,
                'person_phone': order.cristal_retiro_phone or False,
                'amount': order.amount_total,
                'lines_json': json.dumps(lines, ensure_ascii=False),
                'config_id': order.config_id.id,
                'user_id': order.user_id.id or self.env.uid,
                'no_wait': True,
            })
            rec.message_post(body=_('Creado al sincronizar el ticket: la caja estaba sin conexión al pedir la firma.'))

    def action_cristal_retiros(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('cristal_pos_retiro.action_retiros')
        action['domain'] = [('pos_order_id', '=', self.id)]
        action['context'] = {}
        return action
