# -*- coding: utf-8 -*-
import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.tools import float_compare

_logger = logging.getLogger(__name__)

TIPOS = [
    ('efectivo', 'Efectivo'),
    ('transferencia', 'Transferencia'),
    ('mixto', 'Parte en efectivo y parte por transferencia'),
    ('otro', 'Tarjeta, cheque u otro'),
]


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    cristal_forma_pago = fields.Selection(
        TIPOS, string='Tipo de pago', tracking=True, copy=False,
        help='Solo para ventas de contado a precio de lista: efectivo y transferencia '
             'tienen descuento. Si se deja vacío, el pedido que se entrega por reparto se '
             'factura cuando se carga el cobro.')
    cristal_pct_mixto = fields.Float(
        string='Descuento del pago mezclado (%)', copy=False,
        help='Porcentaje parejo que equivale a descontar cada parte por separado.')
    cristal_desc_pago = fields.Float(
        string='Descuento por tipo de pago (%)', compute='_compute_cristal_desc_pago')

    # ───────────────────────── reglas ─────────────────────────
    def cristal_es_contado(self):
        """Contado = se paga al entregar: sin plazo de pago o con plazo de 0 días."""
        self.ensure_one()
        plazo = self.payment_term_id
        return not plazo or all((l.nb_days or 0) == 0 for l in plazo.line_ids)

    def cristal_lleva_desc_pago(self):
        """Solo el precio de lista, de contado."""
        self.ensure_one()
        return bool(self.env['cristal.listas'].activo()
                    and self.pricelist_id and not self.pricelist_id.cristal_sin_desc_pago
                    and self.cristal_es_contado())

    def cristal_espera_cobro(self):
        """True si la factura tiene que esperar al cobro: toda venta de contado que todavía
        no tiene tipo de pago, tenga la lista que tenga (Sergio, 29/12/2026: de contado se
        factura cuando el pago se hizo efectivo; en cuenta corriente, al entregar)."""
        self.ensure_one()
        return bool(self.env['cristal.listas'].activo() and self.cristal_es_contado()
                    and not self.cristal_forma_pago)

    @api.depends('cristal_forma_pago', 'cristal_pct_mixto', 'pricelist_id', 'payment_term_id')
    def _compute_cristal_desc_pago(self):
        Listas = self.env['cristal.listas']
        for order in self:
            if not order.cristal_forma_pago or not order.cristal_lleva_desc_pago():
                order.cristal_desc_pago = 0.0
                continue
            order.cristal_desc_pago = Listas.descuento_pago(
                order.pricelist_id, order.cristal_forma_pago, order.cristal_pct_mixto)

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

    # ───────────────────────── descuento ─────────────────────────
    def cristal_aplicar_desc_pago(self):
        """Pone en cada renglón el descuento que corresponde al tipo de pago.

        No pisa un descuento puesto a mano: solo toca los renglones sin descuento o con
        el descuento por tipo de pago que este mismo método había puesto antes.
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
            orders.filtered('cristal_forma_pago').with_context(
                cristal_desc_pago=True).cristal_aplicar_desc_pago()
        return orders

    def write(self, vals):
        res = super().write(vals)
        claves = {'cristal_forma_pago', 'cristal_pct_mixto', 'pricelist_id',
                  'payment_term_id', 'order_line'}
        if not self.env.context.get('cristal_desc_pago') and claves & set(vals):
            # también los que dejaron de tener tipo de pago: hay que sacarles el descuento
            self.filtered(lambda o: o.cristal_forma_pago or any(
                l.cristal_desc_pago for l in o.order_line)).with_context(
                cristal_desc_pago=True).cristal_aplicar_desc_pago()
        return res

    @api.onchange('cristal_forma_pago', 'cristal_pct_mixto', 'pricelist_id', 'payment_term_id')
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

    # ───────────────────────── cobro en la entrega ─────────────────────────
    def cristal_importes_cobro(self):
        """Lo que hay que cobrar por lo entregado y todavía no facturado, según cómo pague:
        {'lista', 'transferencia', 'efectivo'} con IVA."""
        self.ensure_one()
        Listas = self.env['cristal.listas']
        con_desc = self._cristal_lineas_con_desc_pago()
        lleva = self.cristal_lleva_desc_pago()
        base = resto = 0.0
        for line in self.order_line.filtered(lambda l: not l.display_type):
            cantidad = line.qty_to_invoice
            if not cantidad or not line.product_uom_qty:
                continue
            importe = line.price_total / line.product_uom_qty * cantidad
            quitar = line.cristal_desc_pago if line in con_desc else 0.0
            if quitar and quitar < 100:
                importe = importe / (1.0 - quitar / 100.0)   # de vuelta a precio de lista
            if lleva and line in con_desc and (not line.discount or quitar):
                base += importe
            else:
                resto += importe
        de = Listas._p_num('desc_efectivo') / 100.0
        dt = Listas._p_num('desc_transferencia') / 100.0
        redondear = self.currency_id.round
        return {
            'lista': redondear(base + resto),
            'transferencia': redondear(base * (1.0 - dt) + resto),
            'efectivo': redondear(base * (1.0 - de) + resto),
        }

    def _cristal_facturar(self):
        """Factura y publica lo entregado, con el usuario vendedor (igual que la factura
        automática de la entrega)."""
        facturas = self.env['account.move']
        for order in self:
            if not any(l.qty_to_invoice > 0 for l in order.order_line):
                continue
            usuario = order.user_id or order.create_uid
            pedido = order.with_company(order.company_id)
            if usuario and usuario.active:
                pedido = pedido.with_user(usuario)
            nuevas = pedido._create_invoices(final=True)
            if nuevas:
                nuevas.action_post()
                facturas |= nuevas.sudo()
        return facturas

    def cristal_facturar_con_cobro(self, efectivo=0.0, transferencia=0.0, otro=0.0):
        """Se cobró la entrega: pone el tipo de pago, aplica el descuento de cada parte y
        factura lo entregado. Devuelve las facturas."""
        Listas = self.env['cristal.listas']
        for order in self:
            if not order.cristal_espera_cobro():
                continue
            partes = [bool(efectivo > 0), bool(transferencia > 0), bool(otro > 0)]
            vals = {'cristal_pct_mixto': 0.0}
            if sum(partes) > 1:
                vals.update(cristal_forma_pago='mixto', cristal_pct_mixto=Listas.descuento_mixto(
                    efectivo, transferencia, otro))
            elif efectivo > 0:
                vals['cristal_forma_pago'] = 'efectivo'
            elif transferencia > 0:
                vals['cristal_forma_pago'] = 'transferencia'
            else:
                vals['cristal_forma_pago'] = 'otro'
            order.write(vals)
        return self._cristal_facturar()

    @api.model
    def _cristal_repartir_cobro(self, partner, efectivo=0.0, transferencia=0.0, otro=0.0):
        """Reparte un cobro entre las entregas de contado del cliente que esperan el cobro,
        por orden de pedido, descontando cada parte según el tipo de pago (con L1 o L2 no
        hay descuento). Devuelve [(pedido, {'e','t','o'} usado, falta a precio de lista,
        lleva descuento)]. No escribe nada."""
        Listas = self.env['cristal.listas']
        reparto = []
        if not Listas.activo() or not partner:
            return reparto
        de = Listas._p_num('desc_efectivo') / 100.0
        dt = Listas._p_num('desc_transferencia') / 100.0
        comercial = partner.commercial_partner_id or partner
        pedidos = self.sudo().search([
            ('partner_id', 'child_of', comercial.id), ('state', '=', 'sale'),
            ('invoice_status', '=', 'to invoice'), ('cristal_forma_pago', '=', False)],
            order='date_order, id')
        quedan = {'e': max(efectivo, 0.0), 't': max(transferencia, 0.0), 'o': max(otro, 0.0)}
        for order in pedidos:
            if not order.cristal_espera_cobro():
                continue
            if not order.picking_ids.filtered(
                    lambda p: p.picking_type_code == 'outgoing' and p.state == 'done'):
                continue
            lista = order.cristal_importes_cobro()['lista']
            if lista <= 0:
                continue
            falta = lista            # lo que falta cubrir, a precio de lista
            usar = {'e': 0.0, 't': 0.0, 'o': 0.0}
            lleva = order.cristal_lleva_desc_pago()   # con L1 o L2 no hay descuento
            for clave, desc in (('e', de if lleva else 0.0), ('t', dt if lleva else 0.0), ('o', 0.0)):
                if falta <= 0.005 or quedan[clave] <= 0:
                    continue
                paga = min(quedan[clave], falta * (1.0 - desc))
                usar[clave] = paga
                quedan[clave] -= paga
                falta -= paga / (1.0 - desc)
            reparto.append((order, usar, max(falta, 0.0) if falta > 1.0 else 0.0, lleva))
        return reparto

    def cristal_cobro_recibido(self, partner, efectivo=0.0, transferencia=0.0, otro=0.0):
        """Se validó un cobro de un cliente (recibo de Cobranza): factura sus entregas de
        contado que esperaban el cobro, con el descuento de cada parte.

        El cobro se reparte entre los pedidos por orden. Lo que quede sin cubrir de un
        pedido se factura a precio de lista (queda en cuenta, sin descuento). Un pedido al
        que el cobro no le llegó sigue esperando. Devuelve las facturas hechas.
        """
        facturas = self.env['account.move']
        for order, usar, sin_cubrir, _lleva in self._cristal_repartir_cobro(
                partner, efectivo, transferencia, otro):
            if not any(usar.values()):
                continue
            facturas |= order.cristal_facturar_con_cobro(
                efectivo=usar['e'], transferencia=usar['t'], otro=usar['o'] + sin_cubrir)
        return facturas

    def cristal_cuenta_cobro(self, partner, efectivo=0.0, transferencia=0.0, otro=0.0):
        """Texto para el recibo del repartidor: cuánto es lo entregado de contado y cuánto
        falta con lo ya cargado, según cómo pague el resto."""
        Listas = self.env['cristal.listas']
        if not Listas.activo() or not partner:
            return False
        reparto = self._cristal_repartir_cobro(partner, efectivo, transferencia, otro)
        if not reparto:
            return False
        de = Listas._p_num('desc_efectivo') / 100.0
        dt = Listas._p_num('desc_transferencia') / 100.0
        moneda = reparto[0][0].currency_id

        def plata(valor):
            return ('$ {:,.0f}'.format(moneda.round(valor))).replace(',', '.')

        lista = ef = tr = falta_ef = falta_tr = falta = 0.0
        for order, _usar, sin_cubrir, lleva in reparto:
            imp = order.cristal_importes_cobro()['lista']
            lista += imp
            ef += imp * (1.0 - (de if lleva else 0.0))
            tr += imp * (1.0 - (dt if lleva else 0.0))
            falta += sin_cubrir
            falta_ef += sin_cubrir * (1.0 - (de if lleva else 0.0))
            falta_tr += sin_cubrir * (1.0 - (dt if lleva else 0.0))
        pedidos = ', '.join(o.name for o, _u, _f, _l in reparto)
        texto = ["Entregado de contado (%s): %s a precio de lista." % (pedidos, plata(lista))]
        if abs(ef - lista) > 0.5:
            texto.append("Todo en efectivo: %s. Todo por transferencia: %s." % (plata(ef), plata(tr)))
        else:
            texto.append("Este cliente no lleva descuento por tipo de pago.")
        if efectivo or transferencia or otro:
            if falta <= 1.0:
                texto.append("Con lo cargado queda pago.")
            elif abs(falta_ef - falta) > 0.5:
                texto.append("Con lo cargado falta: %s en efectivo o %s por transferencia."
                             % (plata(falta_ef), plata(falta_tr)))
            else:
                texto.append("Con lo cargado falta: %s." % plata(falta))
        return ' '.join(texto)

    def _cristal_recibo_pendiente(self, desde):
        """True si el cliente tiene un recibo provisorio de Cobranza cargado desde la
        entrega y todavía sin validar."""
        self.ensure_one()
        if 'x_cobro_provisorio' not in self.env:
            return False
        Recibo = self.env['x_cobro_provisorio'].sudo()
        if not {'x_partner_id', 'x_estado', 'x_fecha'} <= set(Recibo._fields):
            return False
        comercial = self.partner_id.commercial_partner_id or self.partner_id
        return bool(Recibo.search_count([
            ('x_partner_id', 'child_of', comercial.id),
            ('x_estado', 'in', ('borrador', 'enviado')),
            ('x_fecha', '>=', desde - timedelta(hours=12))]))

    @api.model
    def _cron_cristal_facturar_sin_cobro(self):
        """Red de seguridad: lo entregado de contado que quedó sin cobro cargado se factura
        a precio de lista, para que ninguna entrega quede sin factura."""
        Listas = self.env['cristal.listas']
        if not Listas.activo():
            return
        horas = Listas._p_num('horas_espera_cobro', 10.0)
        limite = fields.Datetime.now() - timedelta(hours=horas)
        pedidos = self.sudo().search([
            ('state', '=', 'sale'), ('invoice_status', '=', 'to invoice'),
            ('cristal_forma_pago', '=', False)])
        for order in pedidos:
            try:
                if not order.cristal_espera_cobro():
                    continue
                entregas = order.picking_ids.filtered(
                    lambda p: p.picking_type_code == 'outgoing' and p.state == 'done')
                if not entregas or max(entregas.mapped('date_done')) > limite:
                    continue
                if order._cristal_recibo_pendiente(min(entregas.mapped('date_done'))):
                    continue   # hay un recibo esperando que lo validen: la factura espera
                with self.env.cr.savepoint():
                    facturas = order._cristal_facturar()
                    if facturas:
                        order.message_post(body=_(
                            "Se entregó de contado y no se cargó el cobro: se facturó a precio "
                            "de lista, sin descuento por tipo de pago."))
            except Exception:  # noqa: BLE001 — un pedido con problema no frena al resto
                _logger.exception("cristal_listas: no se pudo facturar %s", order.name)


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    cristal_desc_pago = fields.Float(
        string='Descuento por tipo de pago aplicado (%)', copy=False,
        help='Parte del descuento del renglón que puso el descuento por tipo de pago.')
