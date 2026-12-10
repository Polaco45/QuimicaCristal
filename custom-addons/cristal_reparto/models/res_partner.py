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

    def action_reparto_pasar_a_cobrar(self):
        """Botón de la gestión de cobranza: el vendedor acordó que hay que pasar.
        Crea el cobro ya validado (lo decide una persona) y abre la lista para
        ajustar el día y el importe."""
        self.ensure_one()
        cli = self.commercial_partner_id
        if cli.credit <= 0:
            from odoo.exceptions import UserError
            raise UserError("Este cliente no tiene saldo para cobrar.")
        parada = self.env['cristal.reparto.parada'].create({
            'tipo': 'cobro', 'partner_id': self.id, 'importe_a_cobrar': cli.credit,
            'validacion': 'va', 'validado_por': self.env.uid, 'origen': 'cobranza',
        })
        return {
            'type': 'ir.actions.act_window', 'name': 'Pasar a cobrar',
            'res_model': 'cristal.reparto.parada', 'view_mode': 'list',
            'view_id': self.env.ref('cristal_reparto.view_reparto_cobro_list').id,
            'domain': [('id', '=', parada.id)], 'target': 'current',
        }
