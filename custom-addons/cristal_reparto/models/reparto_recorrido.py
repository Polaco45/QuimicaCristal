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
    odometro = fields.Float(string="Odómetro al cerrar (km)", digits=(10, 0), copy=False, readonly=True,
                            help="Lo lee Odoo de la foto; el repartidor no lo escribe (Sergio, 10/12/2026).")
    odometro_a_revisar = fields.Boolean(string="Odómetro a revisar", copy=False, readonly=True)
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
                ('validacion', '=', 'va'), ('state', '=', 'pendiente'), ('fecha_pedida', '<=', rec.fecha),
            ])
            if sueltos and rec.vuelta != 'camion':
                sueltos.with_context(reparto_sin_reordenar=True).write({'recorrido_id': rec.id})
            rec._reordenar()
        return True

    @api.model
    def _vuelta_de_ahora(self, picking):
        """A qué vuelta va una entrega que se acaba de cargar: la del camión si
        su pedido es de la salida de hoy; si no, mañana hasta las 13 y tarde después."""
        ahora = datetime.datetime.now(TZ)
        dep = picking.sale_id.route_departure_id if picking.sale_id else False
        if dep and dep.date == ahora.date():
            return 'camion'
        return 'manana' if ahora.hour < 13 else 'tarde'

    @api.model
    def _sumar_entregas(self, entregas):
        """Suma entregas recién cargadas al recorrido que se está armando (lo
        crea si no hay). Si el repartidor ya salió, van al recorrido siguiente."""
        Parada = self.env['cristal.reparto.parada']
        hoy = datetime.datetime.now(TZ).date()
        tocados = self.browse()
        for pk in entregas:
            so = pk.sale_id
            if so and so.cristal_delivery_mode == 'retiro':
                continue
            if Parada.search_count([('picking_id', '=', pk.id), ('state', '=', 'pendiente')]):
                continue
            vuelta = self._vuelta_de_ahora(pk)
            rec = self.search([('fecha', '=', hoy), ('vuelta', '=', vuelta),
                               ('state', 'in', ('borrador', 'confirmado'))], order='id desc', limit=1)
            if not rec:
                rec = self.create({'fecha': hoy, 'vuelta': vuelta})
                sueltos = Parada.search([('recorrido_id', '=', False), ('tipo', '=', 'cobro'),
                                         ('validacion', '=', 'va'), ('state', '=', 'pendiente'), ('fecha_pedida', '<=', hoy)])
                if sueltos and vuelta != 'camion':
                    sueltos.with_context(reparto_sin_reordenar=True).write({'recorrido_id': rec.id})
            Parada.with_context(reparto_sin_reordenar=True).create({
                'recorrido_id': rec.id, 'tipo': 'entrega', 'partner_id': pk.partner_id.id,
                'picking_id': pk.id, 'importe_a_cobrar': Parada._importe_a_cobrar_de(pk),
            })
            tocados |= rec
        tocados._reordenar()
        return tocados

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

    # ─────────── Próxima parada y aviso al cliente ───────────
    def _proxima_parada(self):
        self.ensure_one()
        pend = self.parada_ids.filtered(lambda p: p.state == 'pendiente').sorted('sequence')
        return pend[:1]

    def _parada_trabada(self):
        """Parada ya entregada a la que le falta el cobro: no se sigue sin
        cargarlo o decir por qué no cobró (Sergio, 10/12/2026)."""
        self.ensure_one()
        return self.parada_ids.filtered(lambda p: p.state == 'hecha' and p.cobro_estado == 'falta')[:1]

    def _avisar_proxima(self):
        """«Tu pedido está próximo a tu domicilio» al cliente de la próxima
        entrega, desde el número de administración. En prueba no manda nada:
        deja anotado a quién le habría avisado."""
        for rec in self:
            p = rec._proxima_parada()
            if not p or p.tipo != 'entrega' or p.aviso_llegada:
                continue
            if rec.parada_ids.filtered(lambda x: x.partner_id.commercial_partner_id ==
                                       p.partner_id.commercial_partner_id and x.aviso_llegada):
                continue
            p.aviso_llegada = fields.Datetime.now()
            if rec._modo() != 'activo':
                rec.message_post(body=_("[PRUEBA] Aviso «está próximo a tu domicilio» que se habría mandado a %s.")
                                 % p.partner_id.display_name)
                continue
            # TODO activo: enviar la plantilla de utilidad aprobada por Meta
            # (parámetro cristal_reparto.wa_template_llegada) por la cuenta de administración.
            rec.message_post(body=_("Aviso de llegada pendiente de plantilla para %s.") % p.partner_id.display_name)

    def action_mi_recorrido(self):
        """Pantalla del repartidor: sus paradas del recorrido en curso o por salir."""
        rec = self.search([('chofer_id', '=', self.env.uid),
                           ('state', 'in', ('en_curso', 'confirmado', 'borrador'))],
                          order='state desc, fecha, id', limit=1)
        if not rec:
            raise UserError(_("No tenés ningún reparto armado."))
        return {
            'type': 'ir.actions.act_window', 'name': rec.name,
            'res_model': 'cristal.reparto.recorrido', 'res_id': rec.id,
            'view_mode': 'form', 'target': 'current',
        }

    def action_agregar_combustible(self):
        """Suma una parada «Cargar combustible». La estación se elige de los
        contactos; el orden se rearma y la parada no cuenta como desvío."""
        self.ensure_one()
        uid = self.env['ir.config_parameter'].sudo().get_param('cristal_reparto.estacion_partner_id')
        estacion = self.env['res.partner'].browse(int(uid)).exists() if uid and uid.isdigit() else False
        if not estacion:
            raise UserError(_("Falta cargar la estación de servicio habitual (parámetro cristal_reparto.estacion_partner_id)."))
        self.env['cristal.reparto.parada'].sudo().create({
            'recorrido_id': self.id, 'tipo': 'combustible', 'partner_id': estacion.id,
        })
        return True

    # ─────────── Rendición ───────────
    rendicion_cobrado = fields.Monetary(string="Cobrado en la calle", compute='_compute_rendicion')
    rendicion_no_cobrado = fields.Monetary(string="Quedó sin cobrar", compute='_compute_rendicion')
    rendicion_recibido = fields.Monetary(string="Recibido por el depósito", copy=False)
    rendicion_diferencia = fields.Monetary(string="Diferencia", compute='_compute_rendicion')
    rendicion_nota = fields.Text(string="Nota de la rendición", copy=False)
    rendido_por = fields.Many2one('res.users', string="Recibió", readonly=True, copy=False)
    rendido_el = fields.Datetime(string="Rendido el", readonly=True, copy=False)

    @api.depends('parada_ids.cobrado', 'parada_ids.importe_a_cobrar', 'rendicion_recibido')
    def _compute_rendicion(self):
        for rec in self:
            cobrado = sum(rec.parada_ids.mapped('cobrado'))
            rec.rendicion_cobrado = cobrado
            rec.rendicion_no_cobrado = max(0.0, sum(rec.parada_ids.mapped('importe_a_cobrar')) - cobrado)
            rec.rendicion_diferencia = rec.rendicion_recibido - cobrado

    def action_rendir(self):
        """El depósito recibe la rendición. TODO: abrir lo cobrado por medio
        (efectivo, cheques, transferencias), bidones de 20 L y devoluciones."""
        for rec in self:
            if rec.state != 'cerrado':
                raise UserError(_("Primero hay que cerrar el recorrido."))
            if abs(rec.rendicion_diferencia) > 0.01 and not rec.rendicion_nota:
                raise UserError(_("Hay una diferencia: anotá qué pasó antes de confirmar."))
            rec.write({'state': 'rendido', 'rendido_por': self.env.uid, 'rendido_el': fields.Datetime.now()})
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
            if rec.state not in ('borrador', 'confirmado'):
                raise UserError(_("Este recorrido ya salió."))
            if not rec.parada_ids:
                raise UserError(_("Todavía no hay nada cargado para repartir."))
            rec.parada_ids._actualizar_importe()
            rec._reordenar()
            pos = rec._ultima_posicion()
            rec.write({
                'state': 'en_curso',
                'inicio': fields.Datetime.now(),
                'inicio_lat': pos.lat, 'inicio_lon': pos.lon,
            })
            rec._avisar_proxima()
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
            if rec._parada_trabada():
                raise UserError(_("Falta cargar el cobro de %s o marcar por qué no cobró.")
                                % rec._parada_trabada().partner_id.display_name)
            if not rec.odometro_foto:
                raise UserError(_("Para cerrar hace falta la foto del odómetro."))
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
            # Lo que no se pudo: la entrega vuelve al próximo reparto; el cobro, a validar de nuevo.
            no_hechas = rec.parada_ids.filtered(lambda p: p.state == 'no_hecha')
            no_hechas._reprogramar_no_cobrado()
            entregas = no_hechas.filtered(lambda p: p.tipo == 'entrega').mapped('picking_id') \
                .filtered(lambda k: k.state == 'assigned')
            if entregas:
                self.sudo()._sumar_entregas(entregas)
        return True
