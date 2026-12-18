# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .res_partner import FRANJAS


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # Horario especial de este pedido: manda sobre el de la ficha (Sergio, 10/12/2026)
    reparto_franja = fields.Selection(FRANJAS, string="Horario especial de entrega", copy=False)
    reparto_hora = fields.Float(string="Hora exacta", copy=False)
    # Qué cobra el repartidor en esta entrega: lo decide el vendedor cuando hay duda
    reparto_deuda_vencida = fields.Monetary(string="Deuda vencida del cliente", compute='_compute_reparto_deuda')
    reparto_cobrar = fields.Selection([
        ('pedido', 'Solo este pedido'),
        ('pedido_deuda', 'Este pedido y la deuda anterior'),
        ('deuda', 'Solo la deuda anterior'),
        ('nada', 'Nada (no cobrar en la entrega)'),
    ], string="El reparto cobra", copy=False, tracking=True)
    reparto_forma_pago = fields.Selection([
        ('efectivo', 'Efectivo o cheque al entregar'),
        ('transferencia', 'Transferencia al entregar'),
    ], string="Cómo paga", copy=False)

    @api.depends('partner_id')
    def _compute_reparto_deuda(self):
        hoy = fields.Date.context_today(self)
        Move = self.env['account.move'].sudo()
        for so in self:
            cli = so.partner_id.commercial_partner_id
            if not cli:
                so.reparto_deuda_vencida = 0.0
                continue
            vencidas = Move.search([
                ('partner_id', 'child_of', cli.id), ('move_type', '=', 'out_invoice'),
                ('state', '=', 'posted'), ('payment_state', 'in', ('not_paid', 'partial')),
                ('invoice_date_due', '<', hoy), ('company_id', '=', so.company_id.id),
            ])
            so.reparto_deuda_vencida = sum(vencidas.mapped('amount_residual'))

    def _reparto_param(self, clave):
        return self.env['ir.config_parameter'].sudo().get_param('cristal_reparto.%s' % clave) == 'activo'

    def action_confirm(self):
        """Dos controles al confirmar un pedido con envío, cada uno con su llave
        (apagados hasta que Sergio los active):
          · horario_obligatorio: el cliente tiene que tener horario de entrega
            en la ficha, o el pedido su horario especial.
          · cobro_obligatorio: si el cliente tiene deuda vencida, el vendedor
            tiene que decir qué cobra el reparto.
        Son para la persona que confirma desde la pantalla. No corren cuando
        confirma el sistema: Claudio (from_cristal_agent, o en sudo como en
        consumidor final), Joaco por WhatsApp (cristal_owner_whatsapp), crons
        y acciones automáticas (sudo), o con reparto_sin_controles."""
        ctx = self.env.context
        automatico = (self.env.su or ctx.get('reparto_sin_controles') or ctx.get('from_cristal_agent')
                      or ctx.get('cristal_owner_whatsapp'))
        if not automatico:
            for so in self:
                if so.cristal_delivery_mode == 'retiro':
                    continue
                if so._reparto_param('horario_obligatorio') and not so.reparto_franja \
                        and not so.partner_shipping_id._reparto_horario_cargado():
                    raise UserError(_(
                        "%s no tiene horario de entrega. Cargalo en la ficha del cliente "
                        "o poné el horario especial en este pedido.") % so.partner_shipping_id.display_name)
                if so._reparto_param('cobro_obligatorio') and so.reparto_deuda_vencida > 0 \
                        and not so.reparto_cobrar:
                    raise UserError(_(
                        "%s tiene $ %s de deuda vencida. Elegí qué cobra el reparto en esta entrega "
                        "(campo «El reparto cobra»).") % (so.partner_id.display_name,
                                                          '{:,.2f}'.format(so.reparto_deuda_vencida)))
        return super().action_confirm()

    def _reparto_cobro_decidido(self):
        """(importe, forma_pago) si el vendedor decidió el cobro; None si no."""
        self.ensure_one()
        if not self.reparto_cobrar:
            return None
        pedido = self.amount_total
        facturas = self.invoice_ids.filtered(lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
        if facturas:
            pedido = sum(facturas.mapped('amount_residual'))
        importe = {
            'pedido': pedido,
            'pedido_deuda': pedido + self.reparto_deuda_vencida,
            'deuda': self.reparto_deuda_vencida,
            'nada': 0.0,
        }[self.reparto_cobrar]
        return (importe, self.reparto_forma_pago or False)
