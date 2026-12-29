# -*- coding: utf-8 -*-
"""El recibo provisorio del repartidor (Cobranza) y la factura de contado.

Regla de Sergio (29/12/2026): la entrega de contado no se factura al validarla; la
factura sale cuando el cobro se valida en el local, con el descuento de cada parte
(efectivo, transferencia). El recibo provisorio es un modelo armado con Studio
(x_cobro_provisorio): acá solo se lo lee.
"""
import logging

from odoo import models

_logger = logging.getLogger(__name__)

RECIBO = 'x_cobro_provisorio'
RENGLON = 'x_cobro_provisorio_linea'
CAMPO_CUENTA = 'x_cristal_cuenta'


class CristalListasCobro(models.AbstractModel):
    _name = 'cristal.listas.cobro'
    _description = 'Recibo provisorio y factura de contado'

    def disponible(self):
        return RECIBO in self.env and RENGLON in self.env

    def importes(self, recibo):
        """Lo cargado en el recibo, separado por tipo de pago."""
        res = {'efectivo': 0.0, 'transferencia': 0.0, 'otro': 0.0}
        Linea = self.env[RENGLON]
        etiquetas = dict(Linea._fields['x_tipo'].selection or []) if 'x_tipo' in Linea._fields else {}
        for l in recibo.x_linea_ids:
            nombre = ('%s %s' % (l.x_tipo or '', etiquetas.get(l.x_tipo) or '')).lower()
            if 'transf' in nombre:
                res['transferencia'] += l.x_importe or 0.0
            elif 'efectivo' in nombre:
                res['efectivo'] += l.x_importe or 0.0
            else:
                res['otro'] += l.x_importe or 0.0
        return res

    def cuenta(self, recibo):
        """Texto que se muestra en el recibo mientras se carga."""
        if not recibo or not recibo.x_partner_id or recibo.x_estado not in (False, 'borrador'):
            return False
        imp = self.importes(recibo)
        return self.env['sale.order'].sudo().cristal_cuenta_cobro(
            recibo.x_partner_id, imp['efectivo'], imp['transferencia'], imp['otro'])

    def preparar_recibo(self):
        """Deja el recibo provisorio listo para la regla nueva: tipo «Transferencia» en los
        renglones y la cuenta de lo que falta a la vista. Se puede correr más de una vez."""
        hechos = []
        if not self.disponible():
            return hechos
        Campo = self.env['ir.model.fields'].sudo()
        tipo = Campo.search([('model', '=', RENGLON), ('name', '=', 'x_tipo')], limit=1)
        if tipo and not any('transf' in ('%s %s' % (s.value, s.name)).lower() for s in tipo.selection_ids):
            self.env['ir.model.fields.selection'].sudo().create({
                'field_id': tipo.id, 'value': 'transferencia', 'name': 'Transferencia',
                'sequence': (max(tipo.selection_ids.mapped('sequence') or [0]) + 1)})
            hechos.append("tipo Transferencia agregado al recibo provisorio")
        if not Campo.search([('model', '=', RECIBO), ('name', '=', CAMPO_CUENTA)], limit=1):
            modelo = self.env['ir.model'].sudo().search([('model', '=', RECIBO)], limit=1)
            Campo.create({
                'model_id': modelo.id, 'name': CAMPO_CUENTA, 'ttype': 'text', 'state': 'manual',
                'field_description': 'Cuenta del cobro', 'store': False, 'readonly': True,
                'depends': 'x_partner_id,x_estado,x_linea_ids.x_importe,x_linea_ids.x_tipo',
                'compute': "for r in self:\n    r['%s'] = self.env['cristal.listas.cobro'].cuenta(r)" % CAMPO_CUENTA,
            })
            hechos.append("cuenta del cobro agregada al recibo provisorio")
        Vista = self.env['ir.ui.view'].sudo()
        if not Vista.search([('model', '=', RECIBO), ('name', '=', 'cristal_listas.recibo.cuenta')], limit=1):
            base = Vista.search([('model', '=', RECIBO), ('type', '=', 'form'),
                                 ('inherit_id', '=', False)], order='priority, id', limit=1)
            if base and "x_linea_ids" in (base.arch_db or ''):
                Vista.create({
                    'name': 'cristal_listas.recibo.cuenta', 'model': RECIBO, 'type': 'form',
                    'inherit_id': base.id, 'priority': 99,
                    'arch': '<data><xpath expr="//field[@name=\'x_linea_ids\']" position="before">'
                            '<div class="alert alert-info" role="status" invisible="not %s">'
                            '<field name="%s" nolabel="1"/></div></xpath></data>' % (CAMPO_CUENTA, CAMPO_CUENTA),
                })
                hechos.append("cuenta a la vista en el recibo provisorio")
        return hechos


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    def action_post(self):
        """Cuando en el local se valida el cobro que cargó el repartidor, se facturan las
        entregas de contado de ese cliente con el descuento de cada parte y se aplica el
        cobro a esas facturas."""
        res = super().action_post()
        Cobro = self.env['cristal.listas.cobro']
        if not self.env['cristal.listas'].activo() or not Cobro.disponible():
            return res
        for pago in self:
            if pago.payment_type != 'inbound' or pago.partner_type != 'customer':
                continue
            try:
                with self.env.cr.savepoint():
                    recibo = self.env[RECIBO].sudo().search([('x_payment_id', '=', pago.id)], limit=1)
                    if not recibo:
                        continue
                    imp = Cobro.importes(recibo)
                    facturas = self.env['sale.order'].cristal_cobro_recibido(
                        recibo.x_partner_id or pago.partner_id,
                        imp['efectivo'], imp['transferencia'], imp['otro'])
                    if not facturas:
                        continue
                    cuentas = ('asset_receivable',)
                    renglones = (pago.sudo().move_id.line_ids | facturas.sudo().line_ids).filtered(
                        lambda l: l.account_id.account_type in cuentas and not l.reconciled)
                    for cuenta in renglones.mapped('account_id'):
                        de_cuenta = renglones.filtered(lambda l: l.account_id == cuenta)
                        if len(de_cuenta) > 1:
                            de_cuenta.reconcile()
                    recibo.message_post(body="Facturado al validar el cobro: %s."
                                        % ', '.join(facturas.mapped('name')))
            except Exception:  # noqa: BLE001 — la factura nunca frena el cobro
                _logger.exception("cristal_listas: no se pudo facturar al validar el cobro %s", pago.id)
                try:
                    pago.sudo().message_post(
                        body="No se pudo hacer sola la factura de contado de este cobro. "
                             "Hay que hacerla a mano desde el pedido.")
                except Exception:  # noqa: BLE001
                    pass
        return res
