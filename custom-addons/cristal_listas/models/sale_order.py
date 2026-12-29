# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.tools import float_compare

FORMAS = [
    ('efectivo', 'Efectivo'),
    ('transferencia', 'Transferencia'),
    ('otro', 'Tarjeta, cuenta corriente u otro'),
]


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    cristal_forma_pago = fields.Selection(
        FORMAS, string='Forma de pago', tracking=True, copy=False,
        help='Define el descuento por forma de pago sobre el precio de lista: '
             'efectivo y transferencia tienen descuento; el resto, no.')
    cristal_desc_pago = fields.Float(
        string='Descuento por forma de pago (%)', compute='_compute_cristal_desc_pago')

    @api.depends('cristal_forma_pago', 'pricelist_id')
    def _compute_cristal_desc_pago(self):
        Listas = self.env['cristal.listas']
        for order in self:
            order.cristal_desc_pago = Listas.descuento_pago(
                order.pricelist_id, order.cristal_forma_pago)

    def _cristal_lineas_con_desc_pago(self):
        """Renglones de producto: sin envío, sin premios ni servicios, sin notas."""
        self.ensure_one()
        return self.order_line.filtered(lambda l: (
            not l.display_type
            and not getattr(l, 'is_delivery', False)
            and not getattr(l, 'is_reward_line', False)
            and not l.is_downpayment
            and l.product_id and l.product_id.type != 'service'
            and l.price_unit > 0))

    def cristal_aplicar_desc_pago(self):
        """Pone en cada renglón el descuento que corresponde a la forma de pago.

        No pisa un descuento puesto a mano: solo toca los renglones sin descuento o con
        el descuento por forma de pago que este mismo método había puesto antes.
        """
        if not self.env['cristal.listas'].activo():
            return
        for order in self:
            if order.state == 'cancel' or order.locked:
                continue
            if any(inv.state == 'posted' for inv in order.invoice_ids):
                continue
            pct = order.cristal_desc_pago
            for line in order._cristal_lineas_con_desc_pago():
                propio = (float_compare(line.discount, 0.0, precision_digits=2) == 0
                          or float_compare(line.discount, line.cristal_desc_pago,
                                           precision_digits=2) == 0)
                if not propio:
                    continue
                if (float_compare(line.discount, pct, precision_digits=2) != 0
                        or float_compare(line.cristal_desc_pago, pct, precision_digits=2) != 0):
                    line.with_context(cristal_desc_pago=True).write(
                        {'discount': pct, 'cristal_desc_pago': pct})

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        if not self.env.context.get('cristal_desc_pago'):
            orders.filtered('cristal_forma_pago').cristal_aplicar_desc_pago()
        return orders

    def write(self, vals):
        res = super().write(vals)
        if (not self.env.context.get('cristal_desc_pago')
                and {'cristal_forma_pago', 'pricelist_id', 'order_line'} & set(vals)):
            self.filtered('cristal_forma_pago').with_context(
                cristal_desc_pago=True).cristal_aplicar_desc_pago()
        return res

    @api.onchange('cristal_forma_pago', 'pricelist_id')
    def _onchange_cristal_forma_pago(self):
        if not self.env['cristal.listas'].activo():
            return
        for order in self:
            if not order.cristal_forma_pago:
                continue
            pct = order.cristal_desc_pago
            for line in order._cristal_lineas_con_desc_pago():
                if line.discount in (0.0, line.cristal_desc_pago):
                    line.discount = pct
                    line.cristal_desc_pago = pct


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    cristal_desc_pago = fields.Float(
        string='Descuento por forma de pago aplicado (%)', copy=False,
        help='Parte del descuento del renglón que puso el descuento por forma de pago.')
