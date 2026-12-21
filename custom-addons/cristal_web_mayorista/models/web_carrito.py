# -*- coding: utf-8 -*-
"""Carrito de la web (propio, no es una cotización de Odoo).

Vive del lado del servidor, atado a una cookie: así el pedido se arma recién al tocar
"Hacer el pedido" y no quedan cotizaciones a medio hacer mezcladas con las de Claudio.
Sirve además para ver carritos abandonados."""
import json
import uuid

from odoo import api, fields, models


class CristalWebCarrito(models.Model):
    _name = 'cristal.web.carrito'
    _description = 'Carrito de la web Cristal Mayorista'
    _order = 'write_date desc'

    token = fields.Char(required=True, index=True, copy=False,
                        default=lambda self: uuid.uuid4().hex)
    partner_id = fields.Many2one('res.partner', string="Cliente", index=True)
    line_ids = fields.One2many('cristal.web.carrito.line', 'carrito_id', string="Productos")
    state = fields.Selection([('open', 'Abierto'), ('done', 'Pedido hecho')],
                             default='open', required=True)
    order_id = fields.Many2one('sale.order', string="Pedido")
    delivery_mode = fields.Selection([('envio', 'Envío'), ('retiro', 'Retiro')], default='envio')
    bidones_nuevos = fields.Integer(default=-1, help="-1 = todavía no respondió.")
    amount = fields.Float("Total aproximado", compute='_compute_amount', store=True)
    item_count = fields.Integer("Unidades", compute='_compute_amount', store=True)

    @api.depends('line_ids.qty', 'line_ids.price_unit')
    def _compute_amount(self):
        for cart in self:
            cart.amount = sum(l.qty * l.price_unit for l in cart.line_ids)
            cart.item_count = int(sum(cart.line_ids.mapped('qty')))


class CristalWebCarritoLine(models.Model):
    _name = 'cristal.web.carrito.line'
    _description = 'Renglón del carrito web'
    _order = 'id'

    carrito_id = fields.Many2one('cristal.web.carrito', required=True, ondelete='cascade',
                                 index=True)
    product_id = fields.Many2one('product.product', string="Producto")
    offer_id = fields.Many2one('cristal.agent.offer', string="Oferta")
    choices = fields.Text(help="Oferta: JSON {línea de la oferta: product_id elegido}.")
    qty = fields.Float(default=1.0)
    price_unit = fields.Float("Precio aprox. (para el total de la barra)")

    def offer_choices(self):
        self.ensure_one()
        try:
            return {int(k): int(v) for k, v in json.loads(self.choices or '{}').items()}
        except (ValueError, TypeError):
            return {}
