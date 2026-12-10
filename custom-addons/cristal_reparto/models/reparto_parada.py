# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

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
    tipo = fields.Selection([('entrega', 'Entrega'), ('cobro', 'Solo cobrar')],
                            string="Tipo", required=True, default='cobro')
    partner_id = fields.Many2one('res.partner', string="Cliente", required=True, index=True)
    direccion = fields.Char(string="Dirección", compute='_compute_direccion')
    ubicada = fields.Boolean(string="En el mapa", compute='_compute_direccion')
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

    @api.depends('partner_id', 'partner_id.street', 'partner_id.city', 'partner_id.partner_latitude')
    def _compute_direccion(self):
        for p in self:
            d = p.partner_id
            p.direccion = ', '.join([x for x in (d.street, d.city) if x]) or False
            p.ubicada = bool(d.partner_latitude and d.partner_longitude)

    @api.constrains('tipo', 'picking_id', 'importe_a_cobrar')
    def _check_coherencia(self):
        for p in self:
            if p.tipo == 'entrega' and not p.picking_id:
                raise ValidationError(_("Una parada de entrega necesita su entrega."))
            if p.tipo == 'cobro' and p.importe_a_cobrar <= 0:
                raise ValidationError(_("Para pasar a cobrar hay que poner el importe."))

    @api.model
    def _importe_a_cobrar_de(self, picking):
        """Lo que hay que cobrar al entregar: el total del pedido si es de
        contado (sin plazo de pago o plazo inmediato). Con plazo, nada.
        TODO paso (b): restar lo ya pagado y leer «cómo paga» del pedido."""
        so = picking.sale_id
        if not so:
            return 0.0
        term = so.payment_term_id
        contado = not term or all(not l.nb_days for l in term.line_ids)
        return so.amount_total if contado else 0.0

    # ─────────── El recorrido se rearma solo ───────────
    def _rearmar(self, recorridos):
        if self.env.context.get('reparto_sin_reordenar'):
            return
        recorridos.filtered(lambda r: r.state in ('confirmado', 'en_curso'))._reordenar()

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs._rearmar(recs.mapped('recorrido_id'))
        return recs

    def write(self, vals):
        antes = self.mapped('recorrido_id')
        res = super().write(vals)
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
