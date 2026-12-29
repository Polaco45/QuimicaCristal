# -*- coding: utf-8 -*-
"""El recibo provisorio del repartidor (Cobranza) y la factura de contado.

Regla de Sergio (29/12/2026): la entrega de contado no se factura al validarla; la
factura sale cuando el cobro se valida en el local, con el descuento de cada parte
(efectivo, transferencia). El recibo provisorio es un modelo armado con Studio
(x_cobro_provisorio): acá solo se lo lee.
"""
import logging

from odoo import fields, models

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
        for base in Vista.search([('model', '=', RECIBO), ('type', '=', 'form'), ('inherit_id', '=', False)]):
            if "x_linea_ids" not in (base.arch_db or ''):
                continue
            if Vista.search_count([('inherit_id', '=', base.id), ('name', '=', 'cristal_listas.recibo.cuenta')]):
                continue
            Vista.create({
                'name': 'cristal_listas.recibo.cuenta', 'model': RECIBO, 'type': 'form',
                'inherit_id': base.id, 'priority': 99,
                'arch': '<data><xpath expr="//field[@name=\'x_linea_ids\']" position="before">'
                        '<div class="alert alert-info" role="status" invisible="not %s">'
                        '<field name="%s" nolabel="1"/></div></xpath></data>' % (CAMPO_CUENTA, CAMPO_CUENTA),
            })
            hechos.append("cuenta a la vista en la pantalla «%s»" % base.name)
        hechos += self._parchar_acciones()
        return hechos

    # ── acciones de Cobranza (código guardado en la base, no en el repositorio) ──
    MARCA = '# cristal_listas: transferencia en el recibo (29/12/2026)'

    def _parchar(self, accion, cambios):
        """Aplica reemplazos exactos al código de una acción de servidor. Cada texto
        buscado tiene que aparecer una sola vez; si no, no toca nada y lo avisa."""
        codigo = accion.code or ''
        if self.MARCA in codigo:
            return None
        for viejo, _nuevo in cambios:
            if codigo.count(viejo) != 1:
                return "NO se pudo adaptar la acción «%s»: cambió su código (%r)" % (accion.name, viejo[:40])
        self.env['ir.attachment'].sudo().create({
            'name': 'respaldo_accion_%s_antes_listas_nuevas.py' % accion.id, 'type': 'binary',
            'raw': codigo.encode(), 'res_model': 'ir.actions.server', 'res_id': accion.id})
        for viejo, nuevo in cambios:
            codigo = codigo.replace(viejo, nuevo)
        accion.write({'code': self.MARCA + '\n' + codigo})
        return "acción «%s» adaptada" % accion.name

    def _parchar_acciones(self):
        """El recibo acepta transferencia: no arma pago en borrador por esa parte (la
        transferencia la registra la conciliación del banco, como hoy) y, si el recibo es
        solo transferencia, al validarlo se factura."""
        hechos = []
        Accion = self.env['ir.actions.server'].sudo()
        Listas = self.env['cristal.listas']
        enviar = Accion.browse(int(Listas._p_num('accion_enviar_recibo') or 0)).exists()
        validar = Accion.browse(int(Listas._p_num('accion_validar_recibo') or 0)).exists()
        if enviar and enviar.model_name == RECIBO:
            ef = "ef = sum([l.x_importe for l in rec.x_linea_ids if l.x_tipo == 'efectivo'])"
            hechos.append(self._parchar(enviar, [
                (ef, ef + "\ntr = sum([l.x_importe for l in rec.x_linea_ids if l.x_tipo == 'transferencia'])"),
                ("for l in cheques:\n    partes.append(",
                 "if tr:\n    partes.append('$ %s por transferencia' % (partner.cobranza_format_amount(tr) or '')"
                 ".replace('$', '').strip())\nfor l in cheques:\n    partes.append("),
                ("try:\n    base = {'payment_type': 'inbound'",
                 "try:\n  if ef or cheques:\n    base = {'payment_type': 'inbound'"),
                ("Cargá al menos un renglón: efectivo o cheque.",
                 "Cargá al menos un renglón: efectivo, transferencia o cheque."),
            ]))
        if validar and validar.model_name == RECIBO:
            accion = "action = {'type': 'ir.actions.act_window', 'res_model': 'account.payment', 'res_id': pago.id, " \
                     "'view_mode': 'form', 'views': [(False, 'form')], 'target': 'current'}"
            hechos.append(self._parchar(validar, [
                ("elif not pago:",
                 "elif not pago and rec.x_estado == 'enviado' and rec.x_linea_ids and not "
                 "[l for l in rec.x_linea_ids if l.x_tipo != 'transferencia']:\n"
                 "    rec.write({'x_estado': 'confirmado'})\n"
                 "    env['cristal.listas.cobro'].cobro_validado(rec)\n"
                 "    rec.message_post(body='Validado por %s: cobro por transferencia.' % env.user.name)\n"
                 "elif not pago:"),
                (accion, accion + " if pago else False"),
            ]))
        return [h for h in hechos if h]

    def cobro_validado(self, recibo, pago=None):
        """Se validó en el local el cobro de un recibo provisorio: factura las entregas de
        contado del cliente con el descuento de cada parte y aplica el cobro a esas
        facturas. Se puede llamar más de una vez (un recibo con varios medios publica un
        pago por cada medio): factura una sola vez y aplica lo que se vaya publicando."""
        facturas = self.env['account.move']
        if not self.env['cristal.listas'].activo() or not recibo:
            return facturas
        imp = self.importes(recibo)
        facturas = self.env['sale.order'].cristal_cobro_recibido(
            recibo.x_partner_id or (pago and pago.partner_id),
            imp['efectivo'], imp['transferencia'], imp['otro'])
        if facturas:
            facturas.sudo().write({'cristal_recibo_ref': recibo.id})
            recibo.sudo().message_post(body="Facturado al validar el cobro: %s."
                                       % ', '.join(facturas.mapped('name')))
        self._aplicar_cobro(recibo, pago)
        return facturas

    def _aplicar_cobro(self, recibo, pago=None):
        """Aplica los pagos publicados del recibo a las facturas que salieron de él."""
        Move = self.env['account.move'].sudo()
        facturas = Move.search([('cristal_recibo_ref', '=', recibo.id), ('state', '=', 'posted'),
                                ('payment_state', 'in', ('not_paid', 'partial'))])
        pagos = (pago or self.env['account.payment']).sudo()
        if 'x_payment_id' in recibo._fields and recibo.x_payment_id:
            pagos |= recibo.sudo().x_payment_id
        if 'link_payment_ids' in pagos._fields:      # recibo con varios medios (pago múltiple)
            pagos |= pagos.mapped('link_payment_ids')
        if not facturas or not pagos:
            return
        renglones = (pagos.mapped('move_id.line_ids') | facturas.mapped('line_ids')).filtered(
            lambda l: l.parent_state == 'posted' and not l.reconciled
            and l.account_id.account_type == 'asset_receivable')
        for cuenta in renglones.mapped('account_id'):
            de_cuenta = renglones.filtered(lambda l: l.account_id == cuenta)
            if de_cuenta.filtered('debit') and de_cuenta.filtered('credit'):
                de_cuenta.reconcile()


class AccountMove(models.Model):
    _inherit = 'account.move'

    cristal_recibo_ref = fields.Integer(
        string='Recibo provisorio que la originó', copy=False, index=True,
        help='Factura de contado hecha al validar el cobro de ese recibo provisorio.')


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
                    buscados = pago.ids
                    if 'main_payment_id' in pago._fields and pago.main_payment_id:
                        buscados = buscados + pago.main_payment_id.ids
                    recibo = self.env[RECIBO].sudo().search([('x_payment_id', 'in', buscados)], limit=1)
                    if not recibo:
                        continue
                    Cobro.cobro_validado(recibo, pago)
            except Exception:  # noqa: BLE001 — la factura nunca frena el cobro
                _logger.exception("cristal_listas: no se pudo facturar al validar el cobro %s", pago.id)
                try:
                    pago.sudo().message_post(
                        body="No se pudo hacer sola la factura de contado de este cobro. "
                             "Hay que hacerla a mano desde el pedido.")
                except Exception:  # noqa: BLE001
                    pass
        return res
