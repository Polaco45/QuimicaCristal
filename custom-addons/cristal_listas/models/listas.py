# -*- coding: utf-8 -*-
"""Estructura de precios definida por Sergio el 28 y 29/12/2026.

Un solo «Precio de lista» para todos los clientes. Sobre ese precio:
  · descuento de cliente, puesto en la ficha: L1 (10 % menos) o L2 (20 % menos);
  · descuento por forma de pago: efectivo 10 %, transferencia 5 %, el resto nada.
    Con L2 no hay descuento por forma de pago.
Los productos por 20 litros ya traen el descuento en el precio: en L1 y L2 valen lo
mismo que en la lista (renglón propio al 0 % en esas listas) y sí llevan el descuento
por forma de pago.

Parámetros (ir.config_parameter):
  cristal_listas.activo               «si» / «no». Con «no» nada cambia.
  cristal_listas.lista_id             Precio de lista
  cristal_listas.l1_id / .l2_id       listas de descuento de cliente
  cristal_listas.desc_efectivo        % por pago en efectivo
  cristal_listas.desc_transferencia   % por pago por transferencia
"""
from odoo import api, fields, models

P = 'cristal_listas.'


class CristalListas(models.AbstractModel):
    _name = 'cristal.listas'
    _description = 'Precio de lista y descuentos'

    @api.model
    def _p(self, clave, defecto=''):
        return (self.env['ir.config_parameter'].sudo().get_param(P + clave) or defecto).strip()

    @api.model
    def _p_num(self, clave, defecto=0.0):
        try:
            return float(self._p(clave).replace(',', '.'))
        except (TypeError, ValueError):
            return defecto

    @api.model
    def activo(self):
        return self._p('activo').lower() in ('si', 'sí', '1', 'true')

    @api.model
    def _lista_por(self, clave):
        try:
            lista_id = int(self._p(clave) or 0)
        except ValueError:
            lista_id = 0
        return self.env['product.pricelist'].sudo().browse(lista_id).exists()

    @api.model
    def lista(self):
        return self._lista_por('lista_id')

    @api.model
    def vigentes(self):
        return self._lista_por('lista_id') | self._lista_por('l1_id') | self._lista_por('l2_id')

    @api.model
    def lista_cliente(self, partner=None):
        """Lista con la que se le cotiza a un cliente, sea del tipo que sea.

        La de su ficha si es una de las tres vigentes; si no, el precio de lista.
        Devuelve una lista vacía si la estructura nueva todavía no está activa: quien
        llama sigue con su criterio anterior.
        """
        Pricelist = self.env['product.pricelist']
        if not self.activo():
            return Pricelist
        lista = self.lista()
        if not partner:
            return lista
        comercial = partner.commercial_partner_id or partner
        propia = comercial.sudo().property_product_pricelist
        return propia if propia and propia in self.vigentes() else lista

    @api.model
    def descuento_pago(self, pricelist, forma):
        """% de descuento por forma de pago para una venta con esa lista."""
        if not self.activo() or not forma:
            return 0.0
        if pricelist and pricelist.cristal_sin_desc_pago:
            return 0.0
        if forma == 'efectivo':
            return self._p_num('desc_efectivo')
        if forma == 'transferencia':
            return self._p_num('desc_transferencia')
        return 0.0


class ProductPricelist(models.Model):
    _inherit = 'product.pricelist'

    cristal_sin_desc_pago = fields.Boolean(
        string='Sin descuento por forma de pago',
        help='Los clientes con esta lista pagan lo mismo con cualquier forma de pago (L2).')

    @api.model
    def _load_pos_data_fields(self, config_id):
        campos = super()._load_pos_data_fields(config_id)
        if campos and 'cristal_sin_desc_pago' not in campos:
            campos = list(campos) + ['cristal_sin_desc_pago']
        return campos
