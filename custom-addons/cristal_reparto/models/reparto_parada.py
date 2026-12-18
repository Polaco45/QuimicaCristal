# -*- coding: utf-8 -*-
import datetime
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..services import geo

_logger = logging.getLogger(__name__)

KM_ZONA = 120             # más lejos que esto del negocio es un error de ubicación (ruta: máx. 120 km)
GPS_PRECISION_M = 50      # señal de GPS aceptable para aprender la ubicación
GPS_DIFIERE_M = 150       # el GPS lo marca más lejos que esto: «Revisar»
MARCA_GPS = "Ubicado con el GPS del reparto"

MOTIVOS = [
    ('ausente', 'No había nadie'),
    ('cerrado', 'Estaba cerrado'),
    ('rechazo', 'No quiso recibir'),
    ('sin_plata', 'No tenía el pago'),
    ('paga_despues', 'Dijo que paga después'),
    ('direccion', 'Dirección equivocada'),
    ('sin_tiempo', 'No se llegó'),
    ('otro', 'Otro (anotar)'),
]


class RepartoParada(models.Model):
    _name = 'cristal.reparto.parada'
    _description = 'Parada de reparto (entrega o cobro)'
    _order = 'recorrido_id, sequence, id'
    _rec_name = 'partner_id'

    recorrido_id = fields.Many2one('cristal.reparto.recorrido', string="Recorrido", ondelete='set null', index=True)
    sequence = fields.Integer(string="Orden", default=999)
    tipo = fields.Selection([('entrega', 'Entrega'), ('cobro', 'Solo cobrar'),
                             ('combustible', 'Cargar combustible'),
                             ('tramite', 'Trámite o compra')],
                            string="Tipo", required=True, default='cobro')
    tipo_texto = fields.Char(string="Qué hay que hacer", compute='_compute_tipo_texto')
    # Cambios que hace el repartidor en la calle (Sergio, 18/12/2026)
    vuelve_hora = fields.Float(string="Vuelvo a las", copy=False,
                               help="Si no había nadie: a qué hora vuelve a pasar (17,5 = 17:30).")
    postergada = fields.Integer(string="Veces que volvió más tarde", readonly=True, copy=False)
    adelantada = fields.Datetime(string="La adelantó el repartidor", readonly=True, copy=False)
    cambios = fields.Text(string="Cambios en la calle", readonly=True, copy=False)
    factura_id = fields.Many2one('account.move', string="Factura del combustible", readonly=True, copy=False)
    flota_servicio_id = fields.Integer(string="Carga en Flota (id)", readonly=True, copy=False)
    partner_id = fields.Many2one('res.partner', string="Cliente", required=True, index=True)
    direccion = fields.Char(string="Dirección", compute='_compute_direccion')
    ubicada = fields.Boolean(string="En el mapa", compute='_compute_direccion')
    ubicacion_estado = fields.Selection([
        ('ok', 'Ubicado'),
        ('aproximado', 'Revisar ubicación'),
        ('sin_ubicar', 'Sin ubicar'),
    ], string="Ubicación", compute='_compute_direccion',
        help="Ubicado: la dirección apareció exacta. Revisar: se ubicó la calle pero "
             "no la altura, o quedó fuera de la zona. Sin ubicar: no apareció.")
    picking_id = fields.Many2one('stock.picking', string="Entrega", index=True)
    sale_id = fields.Many2one('sale.order', related='picking_id.sale_id', string="Pedido")
    fecha_pedida = fields.Date(string="Para el día", default=fields.Date.context_today,
                               help="Día en que hay que pasar. Si no se cobra, sigue saliendo hasta resolverse.")
    hora_desde = fields.Float(string="Desde", help="Hora desde la que se puede pasar (12,5 = 12:30).")
    hora_hasta = fields.Float(string="Hasta")
    currency_id = fields.Many2one('res.currency', default=lambda s: s.env.company.currency_id)
    importe_a_cobrar = fields.Monetary(string="A cobrar")
    forma_pago = fields.Selection([
        ('efectivo', 'Efectivo o cheque al entregar'),
        ('transferencia', 'Transferencia al entregar'),
        ('pagado', 'Ya pagó'),
        ('cuenta', 'Cuenta corriente: no cobrar'),
    ], string="Cómo paga")
    validacion = fields.Selection([
        ('propuesto', 'A validar'),
        ('va', 'Va'),
        ('no_va', 'No va'),
    ], string="Validación", default='va', required=True, copy=False,
        help="Un cobro solo entra en el recorrido cuando una persona le pone «Va» (Sergio, 10/12/2026).")
    origen = fields.Selection([
        ('manual', 'Cargado a mano'),
        ('deposito', 'Entró al validar el PACK'),
        ('pedido', 'Decidido al confirmar el pedido'),
        ('programado', 'Cobro programado del cliente'),
        ('cobranza', 'Gestión de cobranza'),
        ('cliente', 'Lo pidió el cliente por WhatsApp'),
        ('reintento', 'No se cobró en un reparto anterior'),
    ], string="De dónde salió", default='manual', copy=False)
    intentos = fields.Integer(string="Veces que se pasó sin cobrar", default=0, copy=False)
    reprogramada = fields.Boolean(string="Ya volvió a «Cobros a validar»", copy=False)
    validado_por = fields.Many2one('res.users', string="Validó", readonly=True, copy=False)
    deuda_cliente = fields.Monetary(string="Debe en total", compute='_compute_deuda_cliente')
    cobro_decidido = fields.Boolean(string="Cobro decidido por el vendedor", copy=False,
                                    help="El vendedor fijó qué se cobra en esta parada; Odoo no lo recalcula.")
    nota = fields.Char(string="Nota para el repartidor")
    cargado_por = fields.Many2one('res.users', string="Lo cargó", default=lambda s: s.env.user, readonly=True)
    state = fields.Selection([
        ('pendiente', 'Pendiente'),
        ('hecha', 'Hecha'),
        ('no_hecha', 'No se pudo'),
    ], string="Estado", default='pendiente', required=True, copy=False)
    motivo = fields.Selection(MOTIVOS, string="Motivo", copy=False)
    motivo_nota = fields.Char(string="Detalle del motivo", copy=False)
    resuelta_el = fields.Datetime(string="Hora", readonly=True, copy=False)
    lat = fields.Float(string="Latitud", digits=(10, 7), readonly=True, copy=False)
    lon = fields.Float(string="Longitud", digits=(10, 7), readonly=True, copy=False)
    cobrado = fields.Monetary(string="Cobrado", copy=False)
    cobro_res_id = fields.Integer(string="Recibo provisorio (id)", copy=False, readonly=True)
    cobro_estado = fields.Selection([
        ('no_aplica', 'No hay que cobrar'),
        ('falta', 'Falta cargar el cobro'),
        ('cobrado', 'Cobrado'),
        ('parcial', 'Cobró una parte'),
        ('no_cobro', 'No cobró'),
        ('transferencia', 'Transferencia a verificar'),
    ], string="Cobro", compute='_compute_cobro_estado', store=True)
    motivo_no_cobro = fields.Selection(MOTIVOS, string="Por qué no cobró", copy=False)
    es_la_proxima = fields.Boolean(string="Próxima parada", compute='_compute_es_la_proxima')
    aviso_llegada = fields.Datetime(string="Aviso «está llegando»", readonly=True, copy=False)
    # Combustible: el repartidor solo saca las fotos; los datos los lee Odoo (Sergio, 10/12/2026)
    ticket_foto = fields.Image(string="Foto del ticket", max_width=1600, max_height=1600, copy=False)
    odometro_foto = fields.Image(string="Foto del odómetro", max_width=1600, max_height=1600, copy=False)
    litros = fields.Float(string="Litros", digits=(8, 2), readonly=True, copy=False)
    importe_combustible = fields.Monetary(string="Importe del ticket", readonly=True, copy=False)
    odometro = fields.Float(string="Odómetro (km)", digits=(10, 0), readonly=True, copy=False)
    lectura_a_revisar = fields.Boolean(string="Lectura a revisar", readonly=True, copy=False)
    # Transferencia: el repartidor no la cobra, pero tiene que sacarle foto al
    # comprobante (Joaco, 11/12/2026). Odoo lee el comprobante y lo controla; el
    # cobro se da por hecho recién cuando la factura figura pagada.
    comprobante_foto = fields.Image(string="Foto del comprobante", max_width=1600, max_height=1600,
                                    copy=False)
    transferencia_estado = fields.Selection([
        ('a_verificar', 'A verificar'),
        ('confirmada', 'Confirmada'),
        ('no_aparecio', 'No apareció'),
    ], string="Transferencia", readonly=True, copy=False)
    transferencia_importe = fields.Monetary(string="Importe del comprobante", readonly=True, copy=False)
    transferencia_operacion = fields.Char(string="N° de operación", readonly=True, copy=False, index=True)
    transferencia_fecha = fields.Date(string="Fecha del comprobante", readonly=True, copy=False)
    transferencia_control = fields.Text(string="Control del comprobante", readonly=True, copy=False)

    @api.depends('state', 'importe_a_cobrar', 'cobrado', 'motivo_no_cobro', 'tipo',
                 'transferencia_estado', 'transferencia_importe')
    def _compute_cobro_estado(self):
        for p in self:
            pagado = p.cobrado + (p.transferencia_importe if p.transferencia_estado == 'confirmada' else 0.0)
            if p.tipo == 'combustible' or p.importe_a_cobrar <= 0:
                p.cobro_estado = 'no_aplica'
            elif p.transferencia_estado == 'a_verificar':
                p.cobro_estado = 'transferencia'
            elif pagado >= p.importe_a_cobrar - 0.01:
                p.cobro_estado = 'cobrado'
            elif pagado > 0:
                p.cobro_estado = 'parcial'
            elif p.motivo_no_cobro or p.state == 'no_hecha' or p.transferencia_estado == 'no_aparecio':
                p.cobro_estado = 'no_cobro'
            else:
                p.cobro_estado = 'falta'


    @api.depends('tipo', 'importe_a_cobrar')
    def _compute_tipo_texto(self):
        nombres = dict(self._fields['tipo'].selection)
        for p in self:
            if p.tipo == 'entrega':
                p.tipo_texto = _("Entrega y cobro") if p.importe_a_cobrar > 0 else _("Entrega sola (no se cobra)")
            else:
                p.tipo_texto = nombres.get(p.tipo, '')

    @api.depends('state', 'sequence', 'recorrido_id.parada_ids.state', 'recorrido_id.state')
    def _compute_es_la_proxima(self):
        for p in self:
            rec = p.recorrido_id
            prox = rec._proxima_parada() if rec and rec.state == 'en_curso' else p.browse()
            p.es_la_proxima = bool(prox) and prox == p

    @api.depends('partner_id', 'partner_id.street', 'partner_id.city', 'partner_id.partner_latitude',
                 'partner_id.partner_longitude', 'partner_id.ruteo_geo_status')
    def _compute_direccion(self):
        for p in self:
            d = p.partner_id
            p.direccion = ', '.join([x for x in (d.street, d.city) if x]) or False
            p.ubicada = bool(d.partner_latitude and d.partner_longitude)
            if not p.ubicada:
                p.ubicacion_estado = 'sin_ubicar'
            elif d.ruteo_geo_status == 'review':
                p.ubicacion_estado = 'aproximado'
            else:
                p.ubicacion_estado = 'ok'

    @api.constrains('tipo', 'picking_id', 'importe_a_cobrar', 'nota')  # combustible no pide nada
    def _check_coherencia(self):
        for p in self:
            if p.tipo == 'entrega' and not p.picking_id:
                raise ValidationError(_("Una parada de entrega necesita su entrega."))
            if p.tipo == 'cobro' and p.importe_a_cobrar <= 0:
                raise ValidationError(_("Para pasar a cobrar hay que poner el importe."))
            if p.tipo == 'tramite' and not p.nota:
                raise ValidationError(_("Anotá qué tiene que hacer o comprar en ese lugar."))

    @api.model
    def _importe_a_cobrar_de(self, picking):
        """Lo que hay que cobrar al entregar, según la forma de cobro del cliente
        (Sergio, 10/12/2026): de contado (sin plazo o plazo inmediato) se cobra
        lo que el pedido todavía no tenga pago; con plazo no se cobra nada.
        Los casos con duda (deuda vencida anterior) los decide el vendedor."""
        so = picking.sale_id
        if not so:
            return 0.0
        term = so.payment_term_id
        contado = not term or all(not l.nb_days for l in term.line_ids)
        if not contado:
            return 0.0
        facturas = so.invoice_ids.filtered(lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
        if facturas:
            return sum(facturas.mapped('amount_residual'))
        return so.amount_total

    def _actualizar_importe(self):
        """Vuelve a mirar si el pedido ya está pago (por ejemplo, transfirió
        antes de que llegue el reparto). Solo entregas pendientes sin decisión
        manual del vendedor."""
        for p in self.filtered(lambda x: x.tipo == 'entrega' and x.state == 'pendiente'
                               and not x.cobro_decidido and x.picking_id):
            nuevo = self._importe_a_cobrar_de(p.picking_id)
            if abs(nuevo - p.importe_a_cobrar) > 0.01:
                p.importe_a_cobrar = nuevo

    def _compute_deuda_cliente(self):
        for p in self:
            p.deuda_cliente = p.partner_id.commercial_partner_id.sudo().credit

    def _tomar_del_pedido(self):
        """Horario y decisión de cobro que vienen del pedido o de la ficha."""
        for p in self.filtered(lambda x: x.tipo == 'entrega'):
            vals = {}
            so = p.picking_id.sale_id
            if so and so.reparto_franja == 'hora' and so.reparto_hora:
                vals.update(hora_desde=so.reparto_hora, hora_hasta=so.reparto_hora + 0.5)
            elif so and so.reparto_franja == 'mediodia':
                vals.update(hora_desde=12.0, hora_hasta=13.0)
            elif not (so and so.reparto_franja):
                _v, desde, hasta = p.partner_id._reparto_ventana()
                if desde or hasta:
                    vals.update(hora_desde=desde, hora_hasta=hasta)
            decidido = so._reparto_cobro_decidido() if so else None
            if decidido is not None:
                vals.update(importe_a_cobrar=decidido[0], cobro_decidido=True, origen='pedido')
                if decidido[1]:
                    vals['forma_pago'] = decidido[1]
            if vals:
                p.with_context(reparto_sin_reordenar=True).write(vals)

    def _entrar_al_recorrido(self):
        """Un cobro validado para hoy (o antes) entra al recorrido local del
        día. Si Adrián ya salió (recorrido en curso), entra a ese mismo
        recorrido y el orden de lo que falta se rearma desde la última parada
        hecha (Sergio, 18/12/2026: «se lo cargamos al reparto y se le
        estructura, depende de dónde esté»). Si no hay ninguno en curso, entra
        al que se está armando; si tampoco hay, entra cuando se arme el próximo."""
        hoy = fields.Date.context_today(self)
        sueltos = self.filtered(lambda p: p.tipo in ('cobro', 'tramite') and p.validacion == 'va' and not p.recorrido_id
                                and p.state == 'pendiente' and (p.fecha_pedida or hoy) <= hoy)
        if not sueltos:
            return
        Recorrido = self.env['cristal.reparto.recorrido'].sudo()
        base = [('fecha', '=', hoy), ('vuelta', '!=', 'camion')]
        rec = Recorrido.search(base + [('state', '=', 'en_curso')], order='id', limit=1) \
            or Recorrido.search(base + [('state', 'in', ('borrador', 'confirmado'))], order='id', limit=1)
        if rec:
            sueltos.sudo().write({'recorrido_id': rec.id})
            if rec.state == 'en_curso':
                rec._avisar_parada_en_viaje(sueltos)

    def _solo_carga_cobros(self):
        """Va / No va los decide ventas o administración (grupo Carga cobros), no el depósito."""
        if not self.env.su and not self.env.user.has_group('cristal_reparto.group_reparto_cobros'):
            raise UserError(_("Validar cobros (Va / No va) es de ventas y administración."))

    def action_va(self):
        self._solo_carga_cobros()
        self.write({'validacion': 'va', 'validado_por': self.env.uid})
        self._entrar_al_recorrido()
        return True

    def action_no_va(self):
        self._solo_carga_cobros()
        for p in self:
            if p.state != 'pendiente':
                raise UserError(_("Esta parada ya está resuelta."))
        self.write({'validacion': 'no_va', 'validado_por': self.env.uid, 'recorrido_id': False})
        return True

    def _saldo_sin_cobrar(self):
        """Lo que quedó sin cobrar de la parada (una transferencia a verificar
        cuenta como cobrada hasta que se confirme o se marque «No apareció»)."""
        self.ensure_one()
        pagado = self.cobrado
        if self.transferencia_estado in ('a_verificar', 'confirmada'):
            pagado += self.transferencia_importe
        return max(self.importe_a_cobrar - pagado, 0.0)

    def _reprogramar_no_cobrado(self):
        """Un cobro que no se pudo hacer, o que se cobró en parte, o cuya
        transferencia no apareció, vuelve a «Cobros a validar» por lo que falta.
        Una sola vez por parada. A la tercera vez no se propone más: queda para
        el parte."""
        for p in self.filtered(lambda x: x.tipo == 'cobro' and not x.reprogramada
                               and x.state in ('hecha', 'no_hecha')):
            saldo = p.importe_a_cobrar if p.state == 'no_hecha' else p._saldo_sin_cobrar()
            if saldo < max(1.0, p.importe_a_cobrar * 0.01):
                continue
            p.reprogramada = True
            if p.intentos + 1 >= 3:
                if p.recorrido_id:
                    p.recorrido_id.message_post(body=_(
                        "Se pasó 3 veces a cobrarle a %s sin cobrar todo: no se vuelve a proponer.")
                        % p.partner_id.display_name)
                continue
            p.sudo().copy({
                'recorrido_id': False, 'validacion': 'propuesto', 'origen': 'reintento',
                'intentos': p.intentos + 1, 'fecha_pedida': fields.Date.context_today(p),
                'importe_a_cobrar': saldo,
                'nota': _("Falta cobrar $ %s de la visita del %s.") % (
                    '{:,.2f}'.format(saldo),
                    p.recorrido_id.fecha.strftime('%d/%m/%Y') if p.recorrido_id else '-'),
            })

    # ─────────── El recorrido se rearma solo ───────────
    def _rearmar(self, recorridos):
        if self.env.context.get('reparto_sin_reordenar'):
            return
        recorridos.filtered(lambda r: r.state in ('borrador', 'confirmado', 'en_curso'))._reordenar()

    # ─────────── Ubicar en el mapa ───────────
    @api.model
    def _guardar_ubicacion(self, partner, res):
        """Escribe en la ficha el resultado de services.geo.buscar()."""
        vals = {'ruteo_geo_status': res['estado'], 'ruteo_geo_message': (res.get('mensaje') or '')[:250],
                'ruteo_geo_pending': False, 'ruteo_geo_last_try': fields.Datetime.now()}
        if res.get('lat') and res.get('lon'):
            vals.update({'partner_latitude': res['lat'], 'partner_longitude': res['lon'],
                         'date_localization': fields.Date.context_today(self)})
            origen = self.env['cristal.reparto.recorrido']._origen()
            if origen[0] and origen[1] and geo.distancia_m(origen, (res['lat'], res['lon'])) > KM_ZONA * 1000:
                vals.update({'ruteo_geo_status': 'review',
                             'ruteo_geo_message': "Revisar: quedó a más de %s km del negocio. %s"
                                                  % (KM_ZONA, vals['ruteo_geo_message'])})
        partner.sudo().write(vals)

    def _ubicar_clientes(self, forzar=False):
        """Ubica en el mapa a los clientes de estas paradas (services/geo.py:
        dirección limpia, georef + OpenStreetMap con control cruzado).
          · Sin `forzar`: solo a los que no tienen coordenadas, y no reintenta a
            los que fallaron en los últimos 7 días (no demora el PACK).
          · Con `forzar` (botón «Ubicar»): también a los que están «Revisar»,
            salvo que la ubicación la haya dado el GPS del reparto.
        Dirección de entrega sin calle: se usa la de la empresa.
        Nunca corta lo que se está haciendo: si el servicio falla, sigue."""
        hace_7 = fields.Datetime.now() - datetime.timedelta(days=7)

        def falta(x):
            if not (x.partner_latitude and x.partner_longitude):
                return True
            return forzar and x.ruteo_geo_status in ('review', 'failed') \
                and not (x.ruteo_geo_message or '').startswith(MARCA_GPS)

        for d in self.mapped('partner_id').filtered(falta):
            d = d.sudo()
            if not forzar and d.ruteo_geo_status in ('failed', 'no_address') \
                    and d.ruteo_geo_last_try and d.ruteo_geo_last_try > hace_7:
                continue
            try:
                with self.env.cr.savepoint():
                    if (d.street or '').strip():
                        self._guardar_ubicacion(d, geo.buscar(d))
                        continue
                    emp = d.commercial_partner_id.sudo()
                    if emp == d or not (emp.street or '').strip():
                        self._guardar_ubicacion(d, {'estado': 'no_address',
                                                    'mensaje': "Sin dirección cargada."})
                        continue
                    if not (emp.partner_latitude and emp.partner_longitude):
                        self._guardar_ubicacion(emp, geo.buscar(emp))
                    self._guardar_ubicacion(d, {
                        'lat': emp.partner_latitude, 'lon': emp.partner_longitude,
                        'estado': emp.ruteo_geo_status or 'failed',
                        'mensaje': "Dirección de la empresa. %s" % (emp.ruteo_geo_message or '')})
            except Exception:  # noqa: BLE001 — ubicar nunca frena el reparto
                _logger.exception("Reparto: no se pudo ubicar a %s", d.display_name)

    def action_ubicar(self):
        """Botón de la parada: volver a buscar la dirección en el mapa."""
        self._ubicar_clientes(forzar=True)
        self._rearmar(self.mapped('recorrido_id'))
        mal = self.filtered(lambda p: p.ubicacion_estado != 'ok')
        if mal:
            raise UserError(_("%s: %s\nCorregí calle y altura en la ficha del cliente y volvé a probar. "
                              "Si igual no aparece, queda así hasta la primera entrega: el GPS del "
                              "reparto lo ubica solo.") % (
                mal[0].partner_id.display_name, mal[0].partner_id.ruteo_geo_message or ''))
        return True

    def _aprender_ubicacion(self):
        """La ubicación real del cliente es donde estaba el celular al resolver
        la parada (con el vehículo parado y buena señal).
          · Si el cliente no estaba ubicado, o estaba «Revisar»: se toma la del
            GPS y queda «Ubicado».
          · Si estaba ubicado y el GPS lo marca a más de GPS_DIFIERE_M: no se
            mueve solo (una sola señal puede estar mal), queda «Revisar» con
            el detalle, para que alguien lo mire."""
        for p in self.filtered(lambda x: x.tipo in ('entrega', 'cobro') and x.recorrido_id):
            pos = p.recorrido_id._ultima_posicion(minutos=3)
            if not pos or (pos.precision and pos.precision > GPS_PRECISION_M) or (pos.velocidad or 0) > 8:
                continue
            d = p.partner_id.sudo()
            cuando = fields.Datetime.context_timestamp(self, pos.fecha).strftime('%d/%m/%Y %H:%M')
            if not (d.partner_latitude and d.partner_longitude) or d.ruteo_geo_status in ('review', 'failed', 'no_address'):
                d.write({'partner_latitude': pos.lat, 'partner_longitude': pos.lon,
                         'ruteo_geo_status': 'ok', 'ruteo_geo_pending': False,
                         'date_localization': fields.Date.context_today(self),
                         'ruteo_geo_message': "%s %s (%s)." % (MARCA_GPS, cuando, p.recorrido_id.name)})
                continue
            m = geo.distancia_m((d.partner_latitude, d.partner_longitude), (pos.lat, pos.lon))
            if m > GPS_DIFIERE_M:
                d.write({'ruteo_geo_status': 'review',
                         'ruteo_geo_message': "Revisar: el GPS del reparto lo marcó a %d m del mapa "
                                              "(%s, %s: %.6f, %.6f)." % (m, cuando, p.recorrido_id.name,
                                                                          pos.lat, pos.lon)})

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs._ubicar_clientes()
        recs._tomar_del_pedido()
        recs._entrar_al_recorrido()
        recs._rearmar(recs.mapped('recorrido_id'))
        return recs

    def write(self, vals):
        antes = self.mapped('recorrido_id')
        if 'partner_id' in vals and not self.env.su \
                and not self.env.user.has_group('cristal_reparto.group_reparto_deposito') \
                and not self.env.user.has_group('cristal_reparto.group_reparto_cobros'):
            # El repartidor solo puede cambiar la estación de una carga de
            # combustible pendiente (cargó en otro lado), nunca el cliente.
            if self.filtered(lambda p: p.tipo != 'combustible' or p.state != 'pendiente'):
                raise UserError(_("Solo se puede cambiar la estación de una carga de combustible pendiente."))
        res = super().write(vals)
        if 'partner_id' in vals:
            self.filtered(lambda p: p.state == 'pendiente')._ubicar_clientes()
        if {'recorrido_id', 'partner_id', 'hora_desde', 'hora_hasta', 'state'} & set(vals):
            self._rearmar(antes | self.mapped('recorrido_id'))
        return res

    def unlink(self):
        for p in self:
            if p.state != 'pendiente':
                raise UserError(_("Una parada ya resuelta no se borra: queda en el registro del recorrido."))
        recorridos = self.mapped('recorrido_id')
        res = super().unlink()
        self.browse()._rearmar(recorridos)
        return res

    def action_sacar_del_recorrido(self):
        """El depósito saca una parada del reparto (cambio de último momento).
        La entrega vuelve a quedar libre; el cobro queda cargado para otro día."""
        for p in self:
            if p.state != 'pendiente':
                raise UserError(_("Esta parada ya está resuelta."))
        entregas = self.filtered(lambda p: p.tipo == 'entrega')
        (self - entregas).write({'recorrido_id': False})
        entregas.unlink()
        return True

    # ─────────── Resolver la parada ───────────
    def _sello(self):
        """Hora y coordenadas del celular al resolver la parada."""
        self.ensure_one()
        vals = {'resuelta_el': fields.Datetime.now()}
        if self.recorrido_id:
            pos = self.recorrido_id._ultima_posicion(minutos=5)
            if pos:
                vals.update({'lat': pos.lat, 'lon': pos.lon})
        return vals

    def action_no_hecha(self):
        for p in self:
            if not p.motivo:
                raise UserError(_("Elegí el motivo por el que no se pudo."))
            if p.motivo == 'otro' and not p.motivo_nota:
                raise UserError(_("Anotá qué pasó."))
            p.write(dict(p._sello(), state='no_hecha'))
        return True

    # ─────────── Cambios del repartidor en la calle (Sergio, 18/12/2026) ───────────
    def _hora_local(self):
        from .reparto_recorrido import TZ
        ahora = datetime.datetime.now(TZ)
        return ahora.hour + ahora.minute / 60.0

    @staticmethod
    def _hhmm(h):
        return '%02d:%02d' % (int(h), int(round((h - int(h)) * 60)) % 60)

    def _anotar_cambio(self, texto):
        for p in self:
            linea = '%s · %s' % (self._hhmm(self._hora_local()), texto)
            p.sudo().with_context(reparto_sin_reordenar=True).cambios = ((p.cambios + '\n') if p.cambios else '') + linea
            if p.recorrido_id:
                p.recorrido_id.sudo().message_post(body='%s → %s' % (p.partner_id.display_name, linea))

    def action_vuelvo_mas_tarde(self):
        """«No hay nadie, vuelvo más tarde»: el repartidor elige el motivo y la
        hora a la que vuelve. La parada sigue pendiente, pasa a esa hora y la
        aplicación lo manda a la que sigue. Queda anotado para el informe."""
        motivos = dict(self._fields['motivo'].selection)
        for p in self:
            if p.state != 'pendiente':
                raise UserError(_("Esta parada ya está resuelta."))
            if not p.recorrido_id or p.recorrido_id.state != 'en_curso':
                raise UserError(_("Esto se usa con el recorrido en la calle."))
            if not p.motivo:
                raise UserError(_("Elegí qué pasó (por ejemplo «No había nadie»)."))
            if p.motivo == 'otro' and not p.motivo_nota:
                raise UserError(_("Anotá qué pasó."))
            ahora = p._hora_local()
            if not p.vuelve_hora or p.vuelve_hora <= ahora or p.vuelve_hora > 21:
                raise UserError(_("Poné en «Vuelvo a las» a qué hora volvés a pasar (más tarde que ahora, hasta las 21)."))
            texto = _("%s. Vuelve a las %s") % (motivos.get(p.motivo), p._hhmm(p.vuelve_hora))
            if p.motivo_nota:
                texto += ' (%s)' % p.motivo_nota
            p._anotar_cambio(texto)
            p.sudo().write({'hora_desde': p.vuelve_hora, 'hora_hasta': False, 'postergada': p.postergada + 1,
                            'adelantada': False, 'motivo': False, 'motivo_nota': False, 'aviso_llegada': False})
        return {'type': 'ir.actions.act_window', 'name': _("Mi recorrido"),
                'res_model': 'cristal.reparto.parada', 'view_mode': 'kanban,form',
                'domain': [('recorrido_id', 'in', self.mapped('recorrido_id').ids)], 'target': 'main'}

    def action_voy_ahora(self):
        """«Voy a esta ahora»: el repartidor cambia el orden. Esta parada pasa
        a ser la próxima y el resto se rearma desde ahí. Queda anotado."""
        self.ensure_one()
        if self.state != 'pendiente':
            raise UserError(_("Esta parada ya está resuelta."))
        if not self.recorrido_id or self.recorrido_id.state != 'en_curso':
            raise UserError(_("Esto se usa con el recorrido en la calle."))
        self._no_saltear_cobro()
        if self.recorrido_id._proxima_parada() == self:
            return True
        self._anotar_cambio(_("El repartidor cambió el orden: fue primero acá"))
        otras = self.recorrido_id.parada_ids.filtered(lambda x: x.adelantada and x.state == 'pendiente')
        otras.sudo().with_context(reparto_sin_reordenar=True).write({'adelantada': False})
        self.sudo().with_context(reparto_sin_reordenar=True).write({'adelantada': fields.Datetime.now()})
        self.recorrido_id.sudo()._reordenar()
        self.recorrido_id.sudo()._avisar_proxima()
        return True

    def action_tramite_listo(self):
        for p in self:
            if p.tipo == 'tramite':
                p._marcar_hecha()
        return True

    # ─────────── Combustible: Flota y factura ───────────
    def _registrar_combustible(self):
        """La carga queda en la aplicación de vehículos (odómetro y gasto, de
        ahí salen el consumo y el próximo service) y el ticket entra como
        factura de proveedor en borrador al circuito de facturas que ya
        funciona (Sergio, 18/12/2026). Nunca frena al repartidor."""
        for p in self.filtered(lambda x: x.tipo == 'combustible' and x.state == 'hecha'):
            try:
                with self.env.cr.savepoint():
                    p.sudo()._combustible_a_flota()
            except Exception:  # noqa: BLE001
                _logger.exception("Reparto: no se pudo anotar la carga %s en Flota", p.id)
            try:
                with self.env.cr.savepoint():
                    p.sudo()._combustible_a_factura()
            except Exception:  # noqa: BLE001
                _logger.exception("Reparto: no se pudo armar la factura de la carga %s", p.id)

    def _vehiculo_flota(self):
        self.ensure_one()
        if 'fleet.vehicle' not in self.env:
            return None
        rec = self.recorrido_id
        camion = bool(rec) and rec.vuelta == 'camion'
        ICP = self.env['ir.config_parameter'].sudo()
        vid = ICP.get_param('cristal_reparto.vehiculo_camion_id' if camion else 'cristal_reparto.vehiculo_id') or ''
        Veh = self.env['fleet.vehicle'].sudo()
        veh = Veh.browse(int(vid)).exists() if vid.isdigit() else Veh
        if not veh:
            veh = Veh.search([('name', 'ilike', 'Dyna' if camion else 'Kangoo')], limit=1)
        return veh or None

    def _combustible_a_flota(self):
        self.ensure_one()
        veh = self._vehiculo_flota()
        if not veh or self.flota_servicio_id:
            return
        Tipo = self.env['fleet.service.type'].sudo()
        tipo = Tipo.search([('name', 'ilike', 'combustible')], limit=1) \
            or Tipo.create({'name': 'Combustible', 'category': 'service'})
        vals = {
            'vehicle_id': veh.id, 'service_type_id': tipo.id, 'state': 'done',
            'date': self.recorrido_id.fecha or fields.Date.context_today(self),
            'amount': self.importe_combustible,
            'description': _("%s L en %s%s") % (
                ('%.2f' % self.litros).replace('.', ','), self.partner_id.display_name,
                _(" · LECTURA A REVISAR") if self.lectura_a_revisar else ''),
            'vendor_id': self.partner_id.commercial_partner_id.id,
            'notes': _("Carga del reparto %s. Litros: %s") % (self.recorrido_id.name or '', self.litros),
        }
        # El odómetro solo se anota si la lectura es creíble (no baja el del vehículo).
        if self.odometro and not self.lectura_a_revisar and self.odometro >= (veh.odometer or 0):
            vals['odometer'] = self.odometro
        serv = self.env['fleet.vehicle.log.services'].sudo().create(vals)
        self.flota_servicio_id = serv.id

    def _combustible_a_factura(self):
        self.ensure_one()
        if self.factura_id or not self.ticket_foto:
            return
        from odoo import SUPERUSER_ID
        from odoo.addons.cristal_agent.models import agent_facturas_mail as fm
        Move = self.env['account.move'].with_user(SUPERUSER_ID).with_company(fm.COMPANY_ID)
        move = Move.create({'move_type': 'in_invoice', 'journal_id': fm.JOURNAL_ID})
        adj = self.env['ir.attachment'].sudo().create({
            'name': 'ticket-combustible-%s.jpg' % self.id, 'type': 'binary',
            'datas': self.ticket_foto, 'res_model': 'account.move', 'res_id': move.id,
            'mimetype': 'image/jpeg',
        })
        move.message_main_attachment_id = adj.id
        move.message_post(body=_("Ticket de combustible del reparto %s (%s, %s L, $ %s leídos de la foto). "
                                 "Pagado con el débito de Mercado Pago.") % (
            self.recorrido_id.name or '', self.partner_id.display_name, self.litros, self.importe_combustible))
        self.factura_id = move.id

    # ─────────── Pantalla del repartidor ───────────
    def _no_saltear_cobro(self):
        """No se pasa a otra parada con un cobro sin resolver en la anterior."""
        self.ensure_one()
        trabada = self.recorrido_id._parada_trabada() if self.recorrido_id else self.browse()
        if trabada and trabada != self:
            raise UserError(_("Antes de seguir, cargá el cobro de %s o marcá por qué no cobró.")
                            % trabada.partner_id.display_name)

    def action_ir(self):
        """Abre Google Maps navegando a la parada."""
        self.ensure_one()
        self._no_saltear_cobro()
        d = self.partner_id
        if d.partner_latitude and d.partner_longitude:
            destino = '%s,%s' % (d.partner_latitude, d.partner_longitude)
        else:
            destino = ', '.join([x for x in (d.street, d.city or 'Río Cuarto', 'Córdoba') if x])
        from werkzeug.urls import url_encode
        return {
            'type': 'ir.actions.act_url', 'target': 'new',
            'url': 'https://www.google.com/maps/dir/?' + url_encode({
                'api': 1, 'destination': destino, 'travelmode': 'driving'}),
        }

    def action_abrir_entrega(self):
        """Abre la entrega para validarla como hoy (firma y «Recibido por»).
        Al validarse, la parada se marca hecha sola (ver stock_picking.py)."""
        self.ensure_one()
        if not self.picking_id:
            raise UserError(_("Esta parada no tiene entrega."))
        self._no_saltear_cobro()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'stock.picking',
            'res_id': self.picking_id.id, 'view_mode': 'form', 'target': 'current',
        }

    def _marcar_hecha(self):
        for p in self.filtered(lambda x: x.state == 'pendiente'):
            p.write(dict(p._sello(), state='hecha'))
            try:
                with self.env.cr.savepoint():
                    p._aprender_ubicacion()
            except Exception:  # noqa: BLE001 — aprender la ubicación nunca frena la entrega
                _logger.exception("Reparto: no se pudo aprender la ubicación de %s", p.partner_id.display_name)
            if p.recorrido_id:
                p.recorrido_id._avisar_proxima()

    def _cobro_pendiente(self):
        self.ensure_one()
        return self.cobro_estado == 'falta'

    def action_cobrar(self):
        """Abre la pantalla de cobro (recibo provisorio de Cobranza) con el
        cliente cargado. Si el pedido paga por transferencia, abre con ese medio."""
        self.ensure_one()
        if 'x_cobro_provisorio' not in self.env:
            raise UserError(_("La aplicación Cobranza no está en esta base."))
        ctx = {
            'default_x_partner_id': self.partner_id.commercial_partner_id.id,
            'reparto_parada_id': self.id,
        }
        Linea = self.env.get('x_cobro_provisorio_linea')
        if Linea is not None and 'x_tipo' in Linea._fields:
            busca = 'transfer' if self.forma_pago == 'transferencia' else 'efectivo'
            for valor, etiqueta in (Linea._fields['x_tipo'].selection or []):
                if busca in (etiqueta or '').lower() or busca in (valor or '').lower():
                    ctx['default_x_linea_ids'] = [(0, 0, {'x_tipo': valor, 'x_importe': self.importe_a_cobrar})]
                    break
        return {
            'type': 'ir.actions.act_window', 'res_model': 'x_cobro_provisorio',
            'view_mode': 'form', 'target': 'current', 'context': ctx,
        }

    def action_cobro_cargado(self):
        """Busca el recibo provisorio que el repartidor cargó para este cliente
        desde que salió y anota lo cobrado."""
        for p in self:
            if 'x_cobro_provisorio' not in self.env:
                raise UserError(_("La aplicación Cobranza no está en esta base."))
            desde = p.recorrido_id.inicio or fields.Datetime.now().replace(hour=0, minute=0, second=0)
            usados = self.sudo().search([('cobro_res_id', '!=', 0), ('id', '!=', p.id)]).mapped('cobro_res_id')
            recibo = self.env['x_cobro_provisorio'].sudo().search([
                ('x_partner_id', 'child_of', p.partner_id.commercial_partner_id.id),
                ('x_fecha', '>=', desde), ('id', 'not in', usados),
            ], order='id desc', limit=1)
            if not recibo:
                raise UserError(_("No encuentro un recibo de %s cargado en este recorrido. "
                                  "Cargá el cobro o marcá por qué no cobró.") % p.partner_id.display_name)
            p.write({'cobro_res_id': recibo.id, 'cobrado': recibo.x_total})
            if p.tipo == 'cobro':
                p._marcar_hecha()
        return True

    def action_no_cobro(self):
        for p in self:
            if not p.motivo_no_cobro:
                raise UserError(_("Elegí por qué no cobró."))
            if p.tipo == 'cobro':
                p.motivo = p.motivo_no_cobro
                p.action_no_hecha()
        return True

    # ─────────── Transferencia con foto del comprobante ───────────
    def action_transferencia(self):
        """«Pagó por transferencia»: pide la foto del comprobante, la lee y la
        controla. No traba la parada siguiente: queda «Transferencia a
        verificar» hasta que la factura figure pagada (ver
        _verificar_transferencias). Lo que no cierra queda anotado en
        «Control del comprobante» para quien valida los cobros."""
        from ..services import lector_fotos
        for p in self:
            if p.tipo == 'combustible' or p.cobro_estado not in ('falta', 'parcial'):
                raise UserError(_("Esta parada no tiene un cobro pendiente."))
            if not p.comprobante_foto:
                raise UserError(_("Sacale una foto al comprobante de la transferencia (la pantalla del "
                                  "celular del cliente sirve) y después tocá «Pagó por transferencia»."))
            leido = lector_fotos.leer_comprobante(p)
            if leido is not None and not leido.get('legible'):
                raise UserError(_("El comprobante no se lee. Sacale otra foto, derecha y sin reflejo, "
                                  "donde se vean el importe y el número de operación."))
            avisos = []
            vals = {'transferencia_estado': 'a_verificar'}
            if leido is None:
                avisos.append(_("No se pudo leer el comprobante: revisarlo a mano."))
            else:
                vals.update({'transferencia_importe': leido['importe'],
                             'transferencia_operacion': leido['operacion'] or False})
                try:
                    vals['transferencia_fecha'] = fields.Date.to_date(leido['fecha']) if leido['fecha'] else False
                except ValueError:
                    vals['transferencia_fecha'] = False
                avisos += p._controlar_comprobante(leido, vals.get('transferencia_fecha'))
            vals['transferencia_control'] = '\n'.join(avisos) or _("Sin observaciones.")
            p.write(vals)
            if p.recorrido_id and avisos:
                p.recorrido_id.message_post(body=_("Transferencia de %s a revisar: %s")
                                            % (p.partner_id.display_name, ' '.join(avisos)))
            if p.tipo == 'cobro':
                p._marcar_hecha()
        return True

    def _controlar_comprobante(self, leido, fecha):
        """Lo que no cierra del comprobante (lista de textos; vacía = todo bien)."""
        self.ensure_one()
        avisos = []
        falta = self.importe_a_cobrar - self.cobrado
        if leido['importe'] <= 0:
            avisos.append(_("No se lee el importe."))
        elif abs(leido['importe'] - falta) > max(1.0, falta * 0.01):
            avisos.append(_("El comprobante dice $ %s y había que cobrar $ %s.")
                          % ('{:,.2f}'.format(leido['importe']), '{:,.2f}'.format(falta)))
        if not leido['operacion']:
            avisos.append(_("No se lee el número de operación."))
        else:
            otra = self.sudo().search([('transferencia_operacion', '=', leido['operacion']),
                                       ('id', '!=', self.id)], limit=1)
            if otra:
                avisos.append(_("Comprobante REPETIDO: la operación %s ya se usó en %s (%s).")
                              % (leido['operacion'], otra.partner_id.display_name,
                                 otra.recorrido_id.name or _("sin recorrido")))
        hoy = fields.Date.context_today(self)
        if not fecha:
            avisos.append(_("No se lee la fecha."))
        elif fecha > hoy or (hoy - fecha).days > 3:
            avisos.append(_("La fecha del comprobante (%s) no es de estos días.") % fecha.strftime('%d/%m/%Y'))
        destinos = [x.strip().lower() for x in (self.env['ir.config_parameter'].sudo().get_param(
            'cristal_reparto.transferencia_destino') or '').split(',') if x.strip()]
        if destinos and not any(d in (leido['destino'] or '').lower() for d in destinos):
            avisos.append(_("No figura que la plata vaya a la cuenta de la empresa (destino: %s).")
                          % (leido['destino'] or _("no se lee")))
        return avisos

    def _verificar_transferencias(self):
        """Confirma las transferencias de entregas cuyas facturas ya figuran
        pagadas. Las de visitas de cobro (sin factura propia) las confirma a
        mano quien valida los cobros."""
        for p in self.filtered(lambda x: x.transferencia_estado == 'a_verificar' and x.picking_id.sale_id):
            facturas = p.picking_id.sale_id.invoice_ids.filtered(
                lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
            if facturas and all(m.payment_state in ('paid', 'in_payment') for m in facturas):
                p.transferencia_estado = 'confirmada'

    @api.model
    def _cron_verificar_transferencias(self):
        self.search([('transferencia_estado', '=', 'a_verificar')])._verificar_transferencias()

    def action_confirmar_transferencia(self):
        self.filtered(lambda x: x.transferencia_estado == 'a_verificar').write(
            {'transferencia_estado': 'confirmada'})
        return True

    def action_transferencia_no_aparecio(self):
        """La plata no entró: queda como no cobrado (y, si es una visita de
        cobro, vuelve a «Cobros a validar» como cualquier cobro no hecho)."""
        for p in self.filtered(lambda x: x.transferencia_estado == 'a_verificar'):
            p.transferencia_estado = 'no_aparecio'
            if p.recorrido_id:
                p.recorrido_id.message_post(body=_("La transferencia de %s no apareció en el banco.")
                                            % p.partner_id.display_name)
            # Si el recorrido ya se cerró, el cobro vuelve ahora; si no, vuelve al cerrarlo.
            if not p.recorrido_id or p.recorrido_id.state in ('cerrado', 'rendido'):
                p._reprogramar_no_cobrado()
        return True

    def action_combustible_listo(self):
        """Valida la carga de combustible: pide las dos fotos y nada más. Si una
        foto no se puede leer, pide otra antes de seguir viaje."""
        from ..services import lector_fotos
        for p in self:
            if p.tipo != 'combustible':
                continue
            if not p.ticket_foto or not p.odometro_foto:
                raise UserError(_("Sacá la foto del ticket y la foto del odómetro para seguir."))
            ok_t, litros, importe, dudoso_t = lector_fotos.leer_ticket(p)
            if not ok_t:
                raise UserError(_("La foto del ticket no se lee. Sacale otra, bien de frente y con luz."))
            anterior = p.recorrido_id._odometro_anterior() if p.recorrido_id else 0.0
            ok_o, km, dudoso_o = lector_fotos.leer_odometro(p, 'odometro_foto', anterior)
            if not ok_o:
                raise UserError(_("La foto del odómetro no se lee. Sacale otra donde se vean bien los kilómetros."))
            p.write({'litros': litros, 'importe_combustible': importe, 'odometro': km,
                     'lectura_a_revisar': bool(dudoso_t or dudoso_o)})
            p._marcar_hecha()
            p._registrar_combustible()
        return True

    @api.model
    def _proponer_cobro_cliente(self, partner, fecha, importe=0.0, mensaje=''):
        """Punto de entrada para el agente y la gestión de cobranza: el cliente
        pidió que pasen a cobrar. Queda en «Cobros a validar»; nunca entra solo."""
        partner = partner.commercial_partner_id
        return self.sudo().create({
            'tipo': 'cobro', 'partner_id': partner.id,
            'importe_a_cobrar': importe or partner.credit,
            'fecha_pedida': fecha or fields.Date.context_today(self),
            'validacion': 'propuesto', 'origen': 'cliente',
            'nota': (mensaje or '')[:200] or False,
        })
