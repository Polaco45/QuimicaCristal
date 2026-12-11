# -*- coding: utf-8 -*-
import datetime

import pytz

from odoo import api, fields, models

from . import ruta

TZ = pytz.timezone('America/Argentina/Cordoba')
FRANJAS = [
    ('manana', 'Mañana (8 a 13)'),
    ('mediodia', 'Mediodía (12 a 13)'),
    ('tarde', 'Tarde (17 a 20)'),
    ('cualquiera', 'Cualquier horario'),
    ('hora', 'A una hora exacta'),
    ('consultar', 'Consultar al cliente'),
]
HORAS_FRANJA = {  # (desde, hasta) en horas decimales, para ordenar el recorrido
    'manana': (0.0, 0.0), 'tarde': (0.0, 0.0), 'cualquiera': (0.0, 0.0),
    'mediodia': (12.0, 13.0),
}
DIAS = [('0', 'Lunes'), ('1', 'Martes'), ('2', 'Miércoles'), ('3', 'Jueves'),
        ('4', 'Viernes'), ('5', 'Sábado')]


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # ─── Horario de entrega (Sergio, 10/12/2026) ───
    reparto_franja = fields.Selection(FRANJAS, string="Horario de entrega", tracking=True,
                                      help="Horario habitual en que este cliente recibe. Lo toma cada pedido.")
    reparto_hora = fields.Float(string="Hora exacta de entrega")
    reparto_franja_estimada = fields.Boolean(
        string="Horario estimado", help="Lo cargó Odoo mirando las entregas anteriores; falta confirmarlo.")
    # ─── Cobro programado (ej.: cada 15 días, los jueves) ───
    reparto_cobro_cada_dias = fields.Integer(string="Pasar a cobrar cada (días)")
    reparto_cobro_dia = fields.Selection(DIAS, string="Día de cobro")
    reparto_cobro_proximo = fields.Date(string="Próximo cobro programado")

    def _reparto_horario_cargado(self):
        self.ensure_one()
        p = self if self.reparto_franja else self.commercial_partner_id
        return bool(p.reparto_franja) and p.reparto_franja != 'consultar'

    def _reparto_ventana(self):
        """(vuelta, desde, hasta) para ordenar la parada de este cliente."""
        self.ensure_one()
        p = self if self.reparto_franja else self.commercial_partner_id
        f = p.reparto_franja
        if f == 'hora' and p.reparto_hora:
            return ('tarde' if p.reparto_hora >= 15 else 'manana', p.reparto_hora, p.reparto_hora + 0.5)
        if f == 'mediodia':
            return ('manana', 12.0, 13.0)
        if f == 'tarde':
            return ('tarde', 0.0, 0.0)
        return ('manana' if f == 'manana' else False, 0.0, 0.0)

    @api.model
    def _reparto_proponer_horarios(self, meses=3):
        """Carga inicial: para cada dirección con entregas en los últimos meses,
        el horario en que más se le entregó. NO escribe: devuelve la lista
        [(partner, franja, cantidad de entregas)] para mostrársela a Sergio."""
        desde = fields.Datetime.now() - datetime.timedelta(days=30 * meses)
        picks = self.env['stock.picking'].sudo().search([
            ('picking_type_code', '=', 'outgoing'), ('state', '=', 'done'), ('date_done', '>=', desde)])
        horas = {}
        for pk in picks:
            if not pk.partner_id:
                continue
            local = pytz.utc.localize(pk.date_done).astimezone(TZ)
            horas.setdefault(pk.partner_id.id, []).append(local.hour + local.minute / 60.0)
        res = []
        for pid, hs in horas.items():
            franja, n = ruta.horario_habitual(hs)
            res.append((self.browse(pid), franja, n))
        return res

    @api.model
    def _reparto_aplicar_horarios(self, meses=3):
        """Escribe la propuesta en las fichas que todavía no tienen horario.
        Solo se corre con el OK de Sergio sobre la lista."""
        n = 0
        for partner, franja, cant in self._reparto_proponer_horarios(meses):
            if partner.reparto_franja:
                continue
            partner.write({'reparto_franja': franja, 'reparto_franja_estimada': True})
            n += 1
        return n

    @api.model
    def _cron_reparto_cobros_programados(self):
        """Propone el cobro a los clientes con cobro programado para hoy si
        tienen saldo. No entra en ningún recorrido: queda en «Cobros a validar»."""
        hoy = datetime.datetime.now(TZ).date()
        Parada = self.env['cristal.reparto.parada'].sudo()
        for p in self.sudo().search([('reparto_cobro_cada_dias', '>', 0),
                                     ('reparto_cobro_proximo', '<=', hoy)]):
            saldo = p.commercial_partner_id.credit
            ya = Parada.search_count([('partner_id', '=', p.id), ('tipo', '=', 'cobro'),
                                      ('state', '=', 'pendiente')])
            if saldo > 0 and not ya:
                Parada.create({
                    'tipo': 'cobro', 'partner_id': p.id, 'importe_a_cobrar': saldo,
                    'fecha_pedida': hoy, 'validacion': 'propuesto', 'origen': 'programado',
                    'nota': 'Cobro programado cada %s días' % p.reparto_cobro_cada_dias,
                })
            prox = p.reparto_cobro_proximo or hoy
            while prox <= hoy:
                prox += datetime.timedelta(days=p.reparto_cobro_cada_dias)
            p.reparto_cobro_proximo = prox

    def _reparto_deuda_vencida(self, company=None):
        """Lo vencido e impago de la empresa (facturas publicadas con vencimiento
        anterior a hoy), menos las notas de crédito sin aplicar. Es el mismo
        criterio que el campo «deuda vencida» del pedido."""
        self.ensure_one()
        cli = self.commercial_partner_id
        hoy = fields.Date.context_today(self)
        dom = [('partner_id', 'child_of', cli.id), ('state', '=', 'posted'),
               ('payment_state', 'in', ('not_paid', 'partial'))]
        if company:
            dom.append(('company_id', '=', company.id))
        Move = self.env['account.move'].sudo()
        vencidas = Move.search(dom + [('move_type', '=', 'out_invoice'), ('invoice_date_due', '<', hoy)])
        notas = Move.search(dom + [('move_type', '=', 'out_refund')])
        return max(0.0, sum(vencidas.mapped('amount_residual')) - sum(notas.mapped('amount_residual')))

    def _reparto_cobro_pendiente(self):
        """La visita de cobro que la empresa ya tiene pendiente (cualquiera de
        sus contactos), si hay una."""
        self.ensure_one()
        return self.env['cristal.reparto.parada'].sudo().search([
            ('tipo', '=', 'cobro'), ('state', '=', 'pendiente'), ('validacion', '!=', 'no_va'),
            ('partner_id', 'child_of', self.commercial_partner_id.id),
        ], order='id desc', limit=1)

    def action_reparto_pasar_a_cobrar(self):
        """Botón de la gestión de cobranza: el vendedor acordó que hay que pasar.
        Crea el cobro ya validado (lo decide una persona) y abre la lista para
        ajustar el día y el importe.
          · Si la empresa ya tiene una visita de cobro pendiente, abre esa y no
            crea otra (dos clics no son dos visitas).
          · Propone lo VENCIDO; si no hay nada vencido pero sí saldo, propone el
            saldo (el vendedor lo pidió igual). El importe se puede corregir."""
        self.ensure_one()
        from odoo.exceptions import UserError
        self.env['cristal.reparto.parada']._solo_carga_cobros()
        cli = self.commercial_partner_id
        parada = self._reparto_cobro_pendiente()
        if not parada:
            if cli.credit <= 0:
                raise UserError("Este cliente no tiene saldo para cobrar.")
            vencido = self._reparto_deuda_vencida(company=self.env.company)
            importe = vencido if vencido > 0 else cli.credit
            parada = self.env['cristal.reparto.parada'].create({
                'tipo': 'cobro', 'partner_id': self.id, 'importe_a_cobrar': importe,
                'validacion': 'va', 'validado_por': self.env.uid, 'origen': 'cobranza',
                'nota': ("Vencido: $ {:,.0f} · saldo total: $ {:,.0f}".format(vencido, cli.credit)
                         if vencido > 0 else
                         "Sin deuda vencida: se propone el saldo total ($ {:,.0f})".format(cli.credit)),
            })
        elif parada.validacion == 'propuesto':
            parada.action_va()
        return {
            'type': 'ir.actions.act_window', 'name': 'Pasar a cobrar',
            'res_model': 'cristal.reparto.parada', 'view_mode': 'list',
            'view_id': self.env.ref('cristal_reparto.view_reparto_cobro_list').id,
            'domain': [('id', '=', parada.id)], 'target': 'current',
        }

    # ─────────── Cobranza por WhatsApp: pausa mientras pasa el reparto ───────────
    def _cobranza_guardas_detalle(self, tipo='cadencia', **kwargs):
        """Suma una guarda a la cobranza automática (cristal_cobranza): si la
        empresa tiene una visita de cobro del reparto con «Va», no se le manda el
        reclamo por WhatsApp; el cobro lo hace Adrián en persona. No toca el
        resumen de cuenta del día 1 (es informativo).
        Con el reparto en modo prueba la guarda solo se informa (nadie pasa
        todavía a cobrar de verdad): el aviso sale igual.
        Solo existe si está instalada la app Cobranza; si no, nadie la llama."""
        detalle = super()._cobranza_guardas_detalle(tipo=tipo, **kwargs)
        if detalle.get('frena') or tipo not in ('cadencia', 'vencimiento'):
            return detalle
        visita = self._reparto_cobro_pendiente()
        if not visita or visita.validacion != 'va':
            return detalle
        texto = "tiene una visita de cobro del reparto (%s)" % (
            visita.recorrido_id.name or "a asignar a un recorrido")
        if self.env['cristal.reparto.recorrido']._modo() == 'activo':
            detalle['frena'] = ('reparto', texto)
        else:
            detalle.setdefault('prueba', []).append(
                ('reparto', texto + " (reparto en modo prueba: el aviso sale igual)"))
        return detalle

    # ─────────── Ubicar para el reparto (masivo) ───────────
    def action_reparto_ubicar(self):
        """Acción de la lista de contactos: ubica para el reparto a los elegidos
        (mismo control cruzado que al armar el recorrido; ver services/geo.py).
        Vuelve a buscar también a los que estaban «Revisar» o «No se pudo»,
        salvo los que ubicó el GPS del reparto. Pensado para la ubicación
        inicial de todos los clientes con envío, una sola vez."""
        from . import reparto_parada
        from ..services import geo
        Parada = self.env['cristal.reparto.parada']
        for d in self.sudo():
            if (d.ruteo_geo_message or '').startswith(reparto_parada.MARCA_GPS):
                continue
            if d.partner_latitude and d.partner_longitude and d.ruteo_geo_status == 'ok' \
                    and (d.ruteo_geo_message or '').startswith('Ubicado'):
                continue
            Parada._guardar_ubicacion(d, geo.buscar(d))
        return True
