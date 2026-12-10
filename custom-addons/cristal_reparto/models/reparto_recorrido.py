# -*- coding: utf-8 -*-
import datetime
import logging

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import ruta

_logger = logging.getLogger(__name__)

TZ = pytz.timezone('America/Argentina/Cordoba')
METROS_CIERRE = 200  # «Cerrar recorrido» solo estando en el negocio (Sergio, 10/12/2026)


class RepartoRecorrido(models.Model):
    _name = 'cristal.reparto.recorrido'
    _description = 'Recorrido de reparto'
    _inherit = ['mail.thread']
    _order = 'fecha desc, id desc'

    name = fields.Char(string="Número", default='Nuevo', copy=False, readonly=True)
    fecha = fields.Date(string="Día", required=True, default=fields.Date.context_today, tracking=True)
    vuelta = fields.Selection([
        ('manana', 'Mañana (8 a 13)'),
        ('tarde', 'Tarde (17 a 20)'),
        ('camion', 'Camión (jueves, 8 a 20)'),
    ], string="Vuelta", required=True, default='manana', tracking=True)
    state = fields.Selection([
        ('borrador', 'Armando'),
        ('confirmado', 'Confirmado'),
        ('en_curso', 'En la calle'),
        ('cerrado', 'Cerrado, falta rendir'),
        ('rendido', 'Rendido'),
    ], string="Estado", default='borrador', required=True, tracking=True, copy=False)
    chofer_id = fields.Many2one('res.users', string="Repartidor", tracking=True)
    vehiculo = fields.Char(string="Vehículo", help="Kangoo o camión. Pasa a Flota cuando se habilite.")
    parada_ids = fields.One2many('cristal.reparto.parada', 'recorrido_id', string="Paradas")
    cant_paradas = fields.Integer(string="Paradas", compute='_compute_totales')
    cant_pendientes = fields.Integer(string="Pendientes", compute='_compute_totales')
    a_cobrar = fields.Monetary(string="A cobrar", compute='_compute_totales')
    currency_id = fields.Many2one('res.currency', default=lambda s: s.env.company.currency_id)
    km_previsto = fields.Float(string="Km previstos", digits=(8, 1), readonly=True, copy=False,
                               help="En línea recta, con ida y vuelta al negocio.")
    # Salida y vuelta
    inicio = fields.Datetime(string="Salió", readonly=True, copy=False)
    inicio_lat = fields.Float(digits=(10, 7), readonly=True, copy=False)
    inicio_lon = fields.Float(digits=(10, 7), readonly=True, copy=False)
    fin = fields.Datetime(string="Volvió", readonly=True, copy=False)
    fin_lat = fields.Float(digits=(10, 7), readonly=True, copy=False)
    fin_lon = fields.Float(digits=(10, 7), readonly=True, copy=False)
    cerrado_sin_gps = fields.Boolean(string="Cerrado sin GPS", readonly=True, copy=False,
                                     help="Lo cerró el depósito porque el GPS no dejaba cerrar en el negocio.")
    odometro = fields.Float(string="Odómetro al cerrar (km)", digits=(10, 0), copy=False)
    odometro_foto = fields.Image(string="Foto del odómetro", max_width=1600, max_height=1600, copy=False)
    km_gps = fields.Float(string="Km por GPS", digits=(8, 1), readonly=True, copy=False)
    punto_ids = fields.One2many('cristal.reparto.punto', 'recorrido_id', string="Recorrido GPS")

    @api.depends('parada_ids.state', 'parada_ids.importe_a_cobrar')
    def _compute_totales(self):
        for rec in self:
            rec.cant_paradas = len(rec.parada_ids)
            pend = rec.parada_ids.filtered(lambda p: p.state == 'pendiente')
            rec.cant_pendientes = len(pend)
            rec.a_cobrar = sum(rec.parada_ids.mapped('importe_a_cobrar'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'Nuevo') == 'Nuevo':
                vals['name'] = self.env['ir.sequence'].next_by_code('cristal.reparto.recorrido') or 'Nuevo'
            if not vals.get('chofer_id'):
                vals['chofer_id'] = self._chofer_por_defecto().id or False
        return super().create(vals_list)

    # ─────────── Configuración ───────────
    @api.model
    def _modo(self):
        """'prueba' (por defecto) o 'activo'."""
        return self.env['ir.config_parameter'].sudo().get_param('cristal_reparto.modo') or 'prueba'

    @api.model
    def _chofer_por_defecto(self):
        uid = self.env['ir.config_parameter'].sudo().get_param('cristal_reparto.chofer_user_id')
        return self.env['res.users'].browse(int(uid)).exists() if uid and uid.isdigit() else self.env['res.users']

    @api.model
    def _origen(self):
        """El negocio: de ahí sale y ahí vuelve todo recorrido."""
        p = self.env.company.partner_id
        return (p.partner_latitude, p.partner_longitude)

    # ─────────── Propuesta del día ───────────
    def _dominio_entregas(self):
        self.ensure_one()
        fin_dia = TZ.localize(datetime.datetime.combine(
            self.fecha + datetime.timedelta(days=1), datetime.time(0, 0))).astimezone(pytz.utc).replace(tzinfo=None)
        return [
            ('picking_type_code', '=', 'outgoing'),
            ('state', '=', 'assigned'),
            ('scheduled_date', '<', fin_dia),
            ('company_id', '=', self.env.company.id),
        ]

    def _entrega_corresponde(self, picking):
        """¿Esta entrega va en este recorrido? Retiro en planta nunca; el camión
        lleva solo los pedidos de la salida de ese día; el reparto local, los
        que no son de una salida del camión."""
        self.ensure_one()
        so = picking.sale_id
        if so and so.cristal_delivery_mode == 'retiro':
            return False
        dep = so.route_departure_id if so else False
        if self.vuelta == 'camion':
            return bool(dep) and dep.date == self.fecha
        return not dep

    def action_proponer(self):
        """Odoo propone: entregas listas hasta ese día que no estén en otro
        recorrido abierto, más los cobros cargados para ese día o antes."""
        Parada = self.env['cristal.reparto.parada']
        for rec in self:
            if rec.state not in ('borrador', 'confirmado'):
                raise UserError(_("El recorrido ya salió: no se le pueden proponer paradas."))
            ocupadas = Parada.search([
                ('picking_id', '!=', False), ('state', '=', 'pendiente'),
                ('recorrido_id.state', 'not in', ('cerrado', 'rendido')),
            ]).mapped('picking_id')
            nuevas = []
            for pk in self.env['stock.picking'].search(rec._dominio_entregas(), order='scheduled_date, id'):
                if pk in ocupadas or not rec._entrega_corresponde(pk):
                    continue
                nuevas.append({
                    'recorrido_id': rec.id,
                    'tipo': 'entrega',
                    'partner_id': pk.partner_id.id,
                    'picking_id': pk.id,
                    'importe_a_cobrar': Parada._importe_a_cobrar_de(pk),
                })
            if nuevas:
                Parada.with_context(reparto_sin_reordenar=True).create(nuevas)
            sueltos = Parada.search([
                ('recorrido_id', '=', False), ('tipo', '=', 'cobro'),
                ('state', '=', 'pendiente'), ('fecha_pedida', '<=', rec.fecha),
            ])
            if sueltos and rec.vuelta != 'camion':
                sueltos.with_context(reparto_sin_reordenar=True).write({'recorrido_id': rec.id})
            rec._reordenar()
        return True

    # ─────────── Hoja de ruta ───────────
    def _reordenar(self):
        """Arma (o rearma) el orden de las paradas pendientes. Las ya hechas
        quedan donde están, adelante. Sale del negocio o de la última hecha."""
        for rec in self:
            hechas = rec.parada_ids.filtered(lambda p: p.state != 'pendiente').sorted('sequence')
            pend = rec.parada_ids.filtered(lambda p: p.state == 'pendiente')
            origen = rec._origen()
            desde = origen
            if hechas and rec.state == 'en_curso':
                ult = hechas[-1].partner_id
                if ult.partner_latitude and ult.partner_longitude:
                    desde = (ult.partner_latitude, ult.partner_longitude)
            datos = [{
                'id': p.id,
                'lat': p.partner_id.partner_latitude,
                'lon': p.partner_id.partner_longitude,
                'desde': p.hora_desde or None,
                'hasta': p.hora_hasta or None,
            } for p in pend]
            orden, km = ruta.ordenar_paradas(desde, datos)
            n = 0
            for p in hechas:
                n += 1
                if p.sequence != n:
                    p.with_context(reparto_sin_reordenar=True).sequence = n
            for pid in orden:
                n += 1
                p = pend.browse(pid)
                if p.sequence != n:
                    p.with_context(reparto_sin_reordenar=True).sequence = n
            if rec.state != 'en_curso':
                rec.km_previsto = km

    def action_reordenar(self):
        self._reordenar()
        return True

    def action_confirmar(self):
        for rec in self:
            if not rec.parada_ids:
                raise UserError(_("No hay paradas: agregá entregas o cobros antes de confirmar."))
            rec._reordenar()
            rec.state = 'confirmado'
        return True

    def action_volver_a_armar(self):
        self.filtered(lambda r: r.state == 'confirmado').write({'state': 'borrador'})
        return True

    # ─────────── Salida y cierre ───────────
    def _ultima_posicion(self, minutos=10):
        """Última posición del celular del repartidor en los últimos minutos."""
        self.ensure_one()
        desde = fields.Datetime.now() - datetime.timedelta(minutes=minutos)
        return self.env['cristal.reparto.punto'].sudo().search([
            ('user_id', '=', self.chofer_id.id), ('fecha', '>=', desde),
        ], order='fecha desc', limit=1)

    def action_empezar(self):
        for rec in self:
            if rec.state != 'confirmado':
                raise UserError(_("El depósito todavía no confirmó este reparto."))
            pos = rec._ultima_posicion()
            rec.write({
                'state': 'en_curso',
                'inicio': fields.Datetime.now(),
                'inicio_lat': pos.lat, 'inicio_lon': pos.lon,
            })
        return True

    def action_cerrar(self):
        """Cierra el recorrido. El repartidor solo puede cerrarlo estando en el
        negocio y con la foto del odómetro. El depósito puede cerrarlo sin GPS
        y queda anotado."""
        es_deposito = self.env.user.has_group('cristal_reparto.group_reparto_deposito')
        for rec in self:
            if rec.state != 'en_curso':
                raise UserError(_("Este recorrido no está en la calle."))
            if rec.parada_ids.filtered(lambda p: p.state == 'pendiente'):
                raise UserError(_("Quedan paradas sin resolver: marcá cada una como hecha o no hecha, con el motivo."))
            if not rec.odometro_foto or not rec.odometro:
                raise UserError(_("Para cerrar hace falta la foto del odómetro y los kilómetros."))
            pos = rec._ultima_posicion()
            origen = rec._origen()
            en_negocio = bool(pos) and bool(origen[0]) and \
                ruta.distancia_km((pos.lat, pos.lon), origen) * 1000 <= METROS_CIERRE
            if not en_negocio and not es_deposito:
                raise UserError(_(
                    "El recorrido se cierra en el negocio. El celular no figura en el negocio: "
                    "si ya llegaste y el GPS no responde, pedile al depósito que lo cierre."))
            puntos = rec.punto_ids.sorted('fecha')
            rec.write({
                'state': 'cerrado',
                'fin': fields.Datetime.now(),
                'fin_lat': pos.lat, 'fin_lon': pos.lon,
                'cerrado_sin_gps': not en_negocio,
                'km_gps': ruta.km_del_recorrido([(p.lat, p.lon) for p in puntos]),
            })
            if not en_negocio:
                rec.message_post(body=_("Cerrado por el depósito sin confirmación del GPS."))
        return True
