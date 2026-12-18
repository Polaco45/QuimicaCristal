# -*- coding: utf-8 -*-
import datetime
import logging

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..services import plan_dia as pd

_logger = logging.getLogger(__name__)

TZ = pytz.timezone('America/Argentina/Cordoba')

TIPO_FABRICACION = 9
TIPO_ENVASADO = 63
TIPO_LAVADO = 64
TIPO_PICK = 3
UBIC_MEZCLADOR = 67  # SM/Depósito/Tanques/Tanque mezclador 1.000 L (viscosos)

TIPOS = [
    ('reparto', 'Reparto'),
    ('control_carga', 'Controlar la carga del reparto'),
    ('pedidos', 'Preparar pedidos'),
    ('preparar_mp', 'Preparar la materia prima'),
    ('control_mp', 'Controlar la materia prima'),
    ('cargar', 'Cargar el tanque y dejar mezclando'),
    ('viscosidad', 'Ajustar la viscosidad'),
    ('etiquetar', 'Etiquetar envases'),
    ('envasar', 'Envasar'),
    ('contar', 'Contar y cerrar la orden'),
    ('acomodar', 'Acomodar la mercadería envasada'),
    ('lavar_tanque', 'Lavar el tanque'),
    ('lavar_bidones', 'Lavar bidones'),
    ('recepcion', 'Recibir y controlar mercadería'),
    ('rendicion', 'Rendición del reparto'),
    ('conteo', 'Conteo de inventario'),
    ('otra', 'Otra tarea'),
]

MOTIVOS = [
    ('materia_prima', 'Faltó materia prima'),
    ('envases', 'Faltaron envases o etiquetas'),
    ('reparto', 'Mucho reparto'),
    ('rotura', 'Se rompió algo'),
    ('mostrador', 'Mucho mostrador'),
    ('otro', 'Otro (escribirlo)'),
]


class JornadaTarea(models.Model):
    _name = 'cristal.jornada.tarea'
    _description = 'Tarea del día'
    _order = 'fecha desc, ahora desc, hora_prevista, secuencia, id'

    name = fields.Char(string="Tarea", required=True)
    fecha = fields.Date(string="Día", required=True, default=fields.Date.context_today, index=True)
    user_id = fields.Many2one('res.users', string="Quién", required=True, index=True,
                              default=lambda s: s.env.user)
    tipo = fields.Selection(TIPOS, string="Tipo", required=True, default='otra')
    secuencia = fields.Integer(default=10)
    state = fields.Selection([
        ('pendiente', 'Por hacer'),
        ('en_curso', 'En curso'),
        ('hecha', 'Finalizada'),
        ('no_hecha', 'No se hizo'),
        ('pasada', 'Pasada a otro día'),
    ], string="Estado", default='pendiente', required=True, index=True)
    minutos_previstos = fields.Integer(string="Minutos previstos")
    hora_prevista = fields.Float(string="Empieza", aggregator=None)
    hora_fin_prevista = fields.Float(string="Termina", aggregator=None)
    excede = fields.Integer(string="Minutos que no entran en el día")
    inicio = fields.Datetime(string="Inició", readonly=True, copy=False)
    fin = fields.Datetime(string="Finalizó", readonly=True, copy=False)
    minutos_reales = fields.Integer(string="Minutos reales", compute='_compute_reales', store=True)
    production_id = fields.Many2one('mrp.production', string="Orden de fabricación", index=True)
    recorrido_id = fields.Many2one('cristal.reparto.recorrido', string="Recorrido")
    picking_id = fields.Many2one('stock.picking', string="Recepción")
    depende_de_id = fields.Many2one('cristal.jornada.tarea', string="Va después de")
    urgencia = fields.Float(string="Días de stock", help="Cuántos días dura el producto. Menos días, más urgente.")
    motivo = fields.Selection(MOTIVOS, string="Por qué no se hizo")
    motivo_texto = fields.Char(string="Detalle")
    dia_original = fields.Date(string="Estaba para el", readonly=True)
    veces_pasada = fields.Integer(string="Veces pasada", readonly=True)
    nota = fields.Char(string="Nota")
    automatica = fields.Boolean(string="La armó Odoo", default=False, readonly=True)
    puede_iniciar = fields.Boolean(compute='_compute_puede_iniciar')
    sin_horario = fields.Boolean(string="Sin horario", readonly=True,
                                 help="Tarea del depósito: se hace en los ratos libres del mostrador, en el orden de la lista.")
    relleno = fields.Boolean(string="Para un rato libre", readonly=True,
                             help="Se hace si queda tiempo. Si no se hace, no pide motivo.")
    ahora = fields.Boolean(string="Te están esperando", readonly=True,
                           help="El paso anterior ya está finalizado y el otro espera este para seguir.")

    @api.depends('inicio', 'fin')
    def _compute_reales(self):
        for t in self:
            t.minutos_reales = int(round((t.fin - t.inicio).total_seconds() / 60.0)) if t.inicio and t.fin else 0

    @api.depends('state', 'depende_de_id.state')
    def _compute_puede_iniciar(self):
        for t in self:
            t.puede_iniciar = t.state == 'pendiente' and (
                not t.depende_de_id or t.depende_de_id.state == 'hecha')

    # ─────────── Configuración ───────────
    @api.model
    def _param(self, clave, defecto=''):
        return self.env['ir.config_parameter'].sudo().get_param(clave) or defecto

    @api.model
    def _modo(self):
        return self._param('cristal_jornada.modo', 'prueba')

    @api.model
    def _usuario(self, clave):
        uid = self._param(clave)
        return self.env['res.users'].browse(int(uid)).exists() if uid.isdigit() else self.env['res.users']

    @api.model
    def _operario(self):
        """Adrián: reparte, prepara, envasa y lava."""
        return self._usuario('cristal_jornada.operario_user_id') or self._usuario('cristal_reparto.chofer_user_id')

    @api.model
    def _deposito(self):
        """Guillermo: controla todo lo que entra y sale."""
        return self._usuario('cristal_jornada.deposito_user_id')

    @api.model
    def _no_se_trabaja(self):
        txt = self._param('qc.fabricacion.no_se_trabaja')
        return [x.strip() for x in txt.replace(';', ',').split(',') if x.strip()]

    @api.model
    def _ahora_min(self):
        ahora = fields.Datetime.now().replace(tzinfo=pytz.utc).astimezone(TZ)
        return ahora.hour * 60 + ahora.minute

    @api.model
    def _hoy(self):
        return fields.Datetime.now().replace(tzinfo=pytz.utc).astimezone(TZ).date()

    @api.model
    def _rango_utc(self, fecha):
        ini = TZ.localize(datetime.datetime.combine(fecha, datetime.time(0, 0)))
        fin = ini + datetime.timedelta(days=1)
        return (ini.astimezone(pytz.utc).replace(tzinfo=None), fin.astimezone(pytz.utc).replace(tzinfo=None))

    # ─────────── Tiempos ───────────
    @api.model
    def _factor(self, tipo):
        """Corrige el tiempo previsto con lo que de verdad tardaron las
        últimas 20 tareas de ese tipo."""
        hechas = self.sudo().search([('tipo', '=', tipo), ('state', '=', 'hecha'),
                                     ('minutos_previstos', '>', 0), ('minutos_reales', '>', 0)],
                                    order='fin desc', limit=20)
        return pd.factor_aprendido([(t.minutos_previstos, t.minutos_reales) for t in hechas])

    def _min(self, tipo, base):
        return max(5, int(round(base * self._factor(tipo) / 5.0)) * 5)

    @api.model
    def _litros(self, mo):
        """Litros de granel que mueve la orden: lo que consume de granel o
        intermedio; si no hay, la cantidad de la orden."""
        granel = mo.move_raw_ids.filtered(
            lambda m: 'x_qc_tipo' in m.product_id._fields and m.product_id.x_qc_tipo in ('granel', 'intermedio'))
        if granel:
            return sum(granel.mapped('product_uom_qty'))
        return mo.product_qty

    @api.model
    def _dias_dura(self, product):
        if 'x_qc_dias_dura' in product._fields:
            libre = product.x_qc_libre if 'x_qc_libre' in product._fields else 0
            if libre < 0:
                return -1.0  # vendido sin stock: primero
            return product.x_qc_dias_dura or 0.0
        return 999.0

    # ─────────── Armado del día ───────────
    @api.model
    def _ordenes_del_dia(self, fecha):
        ini, fin = self._rango_utc(fecha)
        return self.env['mrp.production'].sudo().search([
            ('date_start', '>=', ini), ('date_start', '<', fin),
            ('state', 'in', ('confirmed', 'progress', 'to_close')),
            ('company_id', '=', self.env.company.id),
        ], order='date_start, id')

    @api.model
    def _pedidos_a_repartir(self, fecha):
        """(recorridos del día, cantidad de paradas). Si todavía no hay
        recorrido armado, cuenta las entregas listas para ese día."""
        recs = self.env['cristal.reparto.recorrido'].sudo().search([
            ('fecha', '=', fecha), ('state', 'in', ('borrador', 'confirmado', 'en_curso'))])
        if recs:
            return recs, {r.id: len(r.parada_ids) for r in recs}
        _ini, fin = self._rango_utc(fecha)
        n = self.env['stock.picking'].sudo().search_count([
            ('picking_type_code', '=', 'outgoing'), ('state', '=', 'assigned'),
            ('scheduled_date', '<', fin), ('company_id', '=', self.env.company.id)])
        return recs, {0: n}

    @api.model
    def _borrar_lo_armado(self, fecha):
        """Saca lo armado que nadie tocó. Si una orden ya tiene un paso
        iniciado o finalizado, sus otros pasos se dejan como están."""
        tocadas = self.sudo().search([('fecha', '=', fecha), ('production_id', '!=', False),
                                      ('state', 'in', ('en_curso', 'hecha', 'no_hecha'))]).mapped('production_id')
        self.sudo().search([('fecha', '=', fecha), ('automatica', '=', True),
                            ('state', 'in', ('pendiente', 'pasada')),
                            ('production_id', 'not in', tocadas.ids)]).unlink()

    @api.model
    def _ya_tiene(self, fecha, tipo, **kw):
        dom = [('fecha', '=', fecha), ('tipo', '=', tipo), ('automatica', '=', True)]
        dom += [(k, '=', v) for k, v in kw.items()]
        return bool(self.sudo().search_count(dom))

    @api.model
    def armar_dia(self, fecha=None):
        """Arma (o rearma) el día de cada persona. No toca lo que ya está
        en curso o finalizado."""
        fecha = fecha or self._hoy()
        tramos = pd.bloques(fecha, self._no_se_trabaja())
        self._borrar_lo_armado(fecha)
        if not tramos:
            return self.browse()
        operario, deposito = self._operario(), self._deposito()
        if not operario:
            _logger.warning("Mi día: falta cristal_jornada.operario_user_id (o el repartidor de Reparto).")
            return self.browse()
        deposito = deposito or operario
        nuevas = self.browse()
        es_jueves = fecha.weekday() == 3

        def crear(user, tipo, nombre, minutos, sec, **kw):
            vals = dict(name=nombre, fecha=fecha, user_id=user.id, tipo=tipo, secuencia=sec,
                        minutos_previstos=self._min(tipo, minutos), automatica=True, dia_original=fecha)
            vals.update(kw)
            return self.sudo().create(vals)

        def cadena(mo, pasos, sec, comun):
            """Los pasos de una orden, uno detrás del otro. Si la orden viene
            de otro día con pasos ya finalizados, sigue desde el que falta:
            no se vuelve a preparar ni a controlar lo que ya se hizo."""
            hechos = set(self.sudo().search([
                ('production_id', '=', mo.id), ('state', '=', 'hecha'), ('fecha', '<', fecha),
            ]).mapped('tipo'))
            creadas, anterior = self.browse(), self.browse()
            for i, (user, tipo, nombre, minutos) in enumerate(pasos):
                if tipo in hechos:
                    continue
                kw = dict(comun)
                if anterior:
                    kw['depende_de_id'] = anterior.id
                anterior = crear(user, tipo, nombre, minutos, sec + i, **kw)
                creadas |= anterior
            return creadas

        # 1. Reparto: va siempre primero (Sergio, 11/12/2026).
        recs, cuenta = self._pedidos_a_repartir(fecha)
        sec = 10
        if recs:
            for r in recs.sorted(lambda r: (r.vuelta != 'manana', r.id)):
                if self._ya_tiene(fecha, 'reparto', recorrido_id=r.id) or not cuenta[r.id]:
                    continue
                nuevas |= crear(r.chofer_id or operario, 'reparto',
                                _("Reparto %s · %d paradas") % (r.name, cuenta[r.id]),
                                pd.minutos_reparto(cuenta[r.id]), sec, recorrido_id=r.id,
                                nota='tarde' if r.vuelta == 'tarde' else False)
                nuevas |= crear(deposito, 'control_carga', _("Controlar la carga de %s") % r.name,
                                pd.MIN_CONTROL_CARGA, sec, recorrido_id=r.id)
                nuevas |= crear(deposito, 'rendicion', _("Rendición de %s") % r.name,
                                pd.MIN_RENDICION, 900 + sec, recorrido_id=r.id)
                sec += 1
        elif cuenta.get(0) and not self._ya_tiene(fecha, 'reparto'):
            nuevas |= crear(operario, 'reparto', _("Reparto · %d entregas listas") % cuenta[0],
                            pd.minutos_reparto(cuenta[0]), sec)

        # 2. Fabricación, envasado y lavado: por urgencia. El jueves no se envasa.
        ordenes = self._ordenes_del_dia(fecha).sorted(lambda m: (self._dias_dura(m.product_id), m.id))
        sec = 100
        for mo in ordenes:
            if self.sudo().search_count([('production_id', '=', mo.id), ('fecha', '=', fecha),
                                         ('state', 'in', ('en_curso', 'hecha', 'no_hecha'))]):
                continue
            if self.sudo().search_count([('production_id', '=', mo.id), ('tipo', '=', 'cargar'),
                                         ('state', 'in', ('en_curso', 'hecha'))]):
                continue  # ya se cargó otro día (adelantada)
            dias = self._dias_dura(mo.product_id)
            nombre = mo.product_id.display_name
            litros = self._litros(mo)
            tipo_mo = mo.picking_type_id.id
            comun = dict(production_id=mo.id, urgencia=dias)
            if tipo_mo == TIPO_LAVADO:
                nuevas |= crear(operario, 'lavar_bidones',
                                _("Lavar %d bidones · %s") % (mo.product_qty, mo.name),
                                max(10, int(mo.product_qty * pd.MIN_LAVAR_BIDON)), 800 + sec, **comun)
            elif tipo_mo == TIPO_ENVASADO:
                if es_jueves:
                    continue
                # El tanque queda escurriendo mientras Guillermo cuenta y Adrián
                # acomoda; se lava recién antes de la próxima carga (Sergio, 11/12/2026).
                nuevas |= cadena(mo, [
                    (operario, 'envasar', _("Envasar %s · %s") % (nombre, mo.name), pd.minutos_envasado(litros)),
                    (deposito, 'contar', _("Contar y cerrar %s · %s") % (nombre, mo.name), pd.MIN_CONTAR_CERRAR),
                    (operario, 'acomodar', _("Acomodar lo envasado · %s · %s") % (nombre, mo.name), pd.MIN_ACOMODAR),
                ], sec, comun)
            else:
                if es_jueves:
                    continue
                # Viscoso (mezclador): 20 + 10 minutos. Líquido: 10 + 10, se
                # mezcla rápido y se puede hacer en un rato libre, en otro tanque.
                viscoso = mo.location_dest_id.id == UBIC_MEZCLADOR
                nuevas |= cadena(mo, [
                    (operario, 'preparar_mp', _("Preparar materia prima · %s · %s") % (nombre, mo.name),
                     pd.MIN_PREPARAR_MP if viscoso else pd.MIN_PREPARAR_MP_LIQUIDO),
                    (deposito, 'control_mp', _("Controlar materia prima · %s · %s") % (nombre, mo.name), pd.MIN_CONTROL_MP),
                    (operario, 'lavar_tanque', _("Lavar el tanque antes de cargar · %s") % mo.name, pd.MIN_LAVAR_TANQUE),
                    (operario, 'cargar', _("Cargar el tanque y dejar mezclando · %s · %s") % (nombre, mo.name), pd.MIN_CARGAR_TANQUE),
                ], sec, comun)
            sec += 5

        # 3. Guillermo: lo que se envasa el próximo día de planta se etiqueta hoy.
        sig = pd.proximo_dia_de_trabajo(fecha, self._no_se_trabaja(), sin_jueves=True)
        for mo in self._ordenes_del_dia(sig).filtered(lambda m: m.picking_type_id.id == TIPO_ENVASADO):
            if self._ya_tiene(fecha, 'etiquetar', production_id=mo.id):
                continue
            nuevas |= crear(deposito, 'etiquetar',
                            _("Etiquetar para %s · %s") % (mo.product_id.display_name, mo.name),
                            pd.minutos_etiquetar(self._litros(mo)), 700, production_id=mo.id)

        # 4. Guillermo: viscosidad de lo que se cargó el día de planta anterior.
        ayer = self.sudo().search([('tipo', '=', 'cargar'), ('state', '=', 'hecha'),
                                   ('fecha', '<', fecha), ('fecha', '>=', fecha - datetime.timedelta(days=4)),
                                   ('production_id.state', 'not in', ('done', 'cancel'))])
        for c in ayer:
            if self.sudo().search_count([('tipo', '=', 'viscosidad'), ('production_id', '=', c.production_id.id)]):
                continue
            nuevas |= crear(deposito, 'viscosidad',
                            _("Ajustar la viscosidad · %s") % c.production_id.product_id.display_name,
                            pd.MIN_VISCOSIDAD, 50, production_id=c.production_id.id)

        # 5. Guillermo: pedidos a preparar y mercadería que llega.
        ini, fin = self._rango_utc(fecha)
        picks = self.env['stock.picking'].sudo().search_count([
            ('picking_type_id', '=', TIPO_PICK), ('state', '=', 'assigned'), ('scheduled_date', '<', fin)])
        if picks and not self._ya_tiene(fecha, 'pedidos'):
            nuevas |= crear(deposito, 'pedidos', _("Preparar %d pedidos") % picks,
                            picks * pd.MIN_PREPARAR_PEDIDO, 20)
        for pk in self.env['stock.picking'].sudo().search([
                ('picking_type_code', '=', 'incoming'), ('state', '=', 'assigned'),
                ('scheduled_date', '>=', ini), ('scheduled_date', '<', fin)]):
            if not self._ya_tiene(fecha, 'recepcion', picking_id=pk.id):
                nuevas |= crear(deposito, 'recepcion', _("Recibir %s · %s") % (pk.partner_id.display_name or '', pk.name),
                                pd.MIN_RECEPCION, 600, picking_id=pk.id)
        if fecha.weekday() == 0 and not self._ya_tiene(fecha, 'conteo'):
            nuevas |= crear(deposito, 'conteo', _("Conteo de inventario de la semana"), pd.MIN_CONTEO, 650)

        for user in nuevas.mapped('user_id'):
            self._poner_horas(user, fecha)
        nuevas |= self._llenar_huecos(operario, fecha)
        return nuevas

    @api.model
    def _llenar_huecos(self, user, fecha, desde=0):
        """Si a la persona le queda un rato sin tarea, se le programa lavar
        los bidones de 5 y 10 L devueltos (se reutilizan con tapa nueva;
        Sergio, 11/12/2026). Es tarea de rato libre: no pide motivo."""
        tramos = pd.bloques(fecha, self._no_se_trabaja())
        if not tramos or self.sudo().search_count([('user_id', '=', user.id), ('fecha', '=', fecha),
                                                   ('relleno', '=', True), ('state', '=', 'pendiente')]):
            return self.browse()
        puestas = [{'inicio': int(round(t.hora_prevista * 60)), 'fin': int(round(t.hora_fin_prevista * 60))}
                   for t in self.sudo().search([('user_id', '=', user.id), ('fecha', '=', fecha),
                                                ('state', 'in', ('pendiente', 'en_curso')),
                                                ('sin_horario', '=', False)])]
        libres = pd.minutos_libres(tramos, puestas, desde=desde)
        if libres < pd.MIN_HUECO:
            return self.browse()
        # Primero: adelantar un líquido del próximo día de planta, si su
        # tanque está vacío (Sergio, 11/12/2026). Después, lavar bidones.
        adelantadas = self._adelantar_liquidos(user, fecha, libres)
        if adelantadas:
            self._poner_horas(user, fecha, desde=desde)
            libres -= sum(adelantadas.filtered(lambda x: x.user_id == user).mapped('minutos_previstos'))
            if libres < pd.MIN_HUECO:
                return adelantadas
        t = self.sudo().create({
            'name': _("Lavar bidones de 5 y 10 L devueltos (rato libre)"), 'fecha': fecha, 'user_id': user.id,
            'tipo': 'lavar_bidones', 'secuencia': 950, 'minutos_previstos': min(libres, pd.MIN_RELLENO_MAX),
            'automatica': True, 'relleno': True, 'dia_original': fecha})
        self._poner_horas(user, fecha, desde=desde)
        return t | adelantadas

    @api.model
    def _adelantar_liquidos(self, user, fecha, libres, maximo=2):
        """Trae a hoy la fabricación de líquidos del próximo día de planta
        cuando sobra tiempo y el tanque de destino está vacío. En activo
        mueve la fecha de la orden; en prueba solo lo muestra."""
        if fecha.weekday() == 3:
            return self.browse()
        deposito = self._deposito() or user
        sig = pd.proximo_dia_de_trabajo(fecha, self._no_se_trabaja(), sin_jueves=True)
        costo = self._min('preparar_mp', pd.MIN_PREPARAR_MP_LIQUIDO) + pd.MIN_LAVAR_TANQUE + pd.MIN_CARGAR_TANQUE
        nuevas, hechas = self.browse(), 0
        for mo in self._ordenes_del_dia(sig).sorted(lambda m: (self._dias_dura(m.product_id), m.id)):
            if hechas >= maximo or libres < costo:
                break
            if mo.picking_type_id.id in (TIPO_ENVASADO, TIPO_LAVADO) or mo.location_dest_id.id == UBIC_MEZCLADOR:
                continue
            if self.sudo().search_count([('production_id', '=', mo.id), ('state', '!=', 'pasada')]):
                continue
            if mo.location_dest_id.usage == 'internal' and 'Tanques' in (mo.location_dest_id.complete_name or '') \
                    and self.env['stock.quant'].sudo().search_count([
                        ('location_id', '=', mo.location_dest_id.id), ('quantity', '>', 0)]):
                continue  # el tanque todavía tiene producto
            base = dict(fecha=fecha, automatica=True, dia_original=sig, production_id=mo.id,
                        urgencia=self._dias_dura(mo.product_id), nota=_("Adelantada del %s") % sig.strftime('%d/%m'))
            nombre = mo.product_id.display_name
            prep = self.sudo().create(dict(base, user_id=user.id, tipo='preparar_mp', secuencia=900,
                name=_("Preparar materia prima · %s · %s") % (nombre, mo.name),
                minutos_previstos=self._min('preparar_mp', pd.MIN_PREPARAR_MP_LIQUIDO)))
            ctrl = self.sudo().create(dict(base, user_id=deposito.id, tipo='control_mp', secuencia=901,
                name=_("Controlar materia prima · %s · %s") % (nombre, mo.name),
                minutos_previstos=pd.MIN_CONTROL_MP, depende_de_id=prep.id, sin_horario=deposito != user))
            lavar = self.sudo().create(dict(base, user_id=user.id, tipo='lavar_tanque', secuencia=902,
                name=_("Lavar el tanque antes de cargar · %s") % mo.name,
                minutos_previstos=pd.MIN_LAVAR_TANQUE, depende_de_id=ctrl.id))
            carga = self.sudo().create(dict(base, user_id=user.id, tipo='cargar', secuencia=903,
                name=_("Cargar el tanque y dejar mezclando · %s · %s") % (nombre, mo.name),
                minutos_previstos=pd.MIN_CARGAR_TANQUE, depende_de_id=lavar.id))
            nuevas |= prep | ctrl | lavar | carga
            if self._modo() == 'activo' and mo.state in ('confirmed', 'progress') and mo.date_start:
                local = mo.date_start.replace(tzinfo=pytz.utc).astimezone(TZ)
                nueva = TZ.localize(datetime.datetime.combine(fecha, local.time().replace(tzinfo=None)))
                mo.sudo().write({'date_start': nueva.astimezone(pytz.utc).replace(tzinfo=None)})
                mo.sudo().message_post(body=_("Mi día: adelantada al %s porque sobraba tiempo y el tanque estaba vacío.")
                                       % fecha.strftime('%d/%m'))
            libres -= costo
            hechas += 1
        return nuevas

    # ─────────── Horas ───────────
    @api.model
    def _poner_horas(self, user, fecha, desde=0):
        """Pone la hora de cada tarea pendiente de esa persona. Lo que no
        entra se pasa al próximo día de trabajo."""
        tramos = pd.bloques(fecha, self._no_se_trabaja())
        if user == self._deposito() and user != self._operario():
            # Guillermo atiende el mostrador: sus tareas no llevan hora, las
            # hace en los ratos libres y nunca se pasan solas de día
            # (Sergio, 11/12/2026). Lo único que lo llama es el control de la
            # materia prima, cuando Adrián la tiene lista.
            self.sudo().search([('user_id', '=', user.id), ('fecha', '=', fecha),
                                ('state', '=', 'pendiente')]).write(
                {'sin_horario': True, 'hora_prevista': 0, 'hora_fin_prevista': 0, 'excede': 0})
            return self.browse()
        ocupadas = self.sudo().search([('user_id', '=', user.id), ('fecha', '=', fecha),
                                       ('state', '=', 'en_curso')])
        if ocupadas and fecha == self._hoy():
            desde = max(desde, self._ahora_min())
        pend = self.sudo().search([('user_id', '=', user.id), ('fecha', '=', fecha),
                                   ('state', '=', 'pendiente')])
        # El reparto primero; después por urgencia (menos días de stock) y por secuencia.
        pend = pend.sorted(lambda t: (t.tipo != 'reparto', t.secuencia >= 700, t.urgencia if t.production_id else 0,
                                      t.secuencia, t.id))
        tareas = []
        for t in pend:
            tareas.append({
                'clave': t.id, 'minutos': t.minutos_previstos,
                'fija': t.tipo in ('reparto', 'control_carga', 'rendicion', 'viscosidad', 'recepcion'),
                'entera': t.tipo not in ('reparto', 'envasar', 'pedidos', 'etiquetar', 'lavar_bidones', 'conteo'),
                'no_antes': 17 * 60 if (t.tipo == 'reparto' and t.nota == 'tarde') else 0,
            })
        puestas, pasan = pd.armar(tramos, tareas, desde=desde)
        for p in puestas:
            self.sudo().browse(p['clave']).write({
                'hora_prevista': p['inicio'] / 60.0, 'hora_fin_prevista': p['fin'] / 60.0,
                'excede': p['excede']})
        # Si se pasa un paso de una orden, se pasan todos los de esa orden.
        pasan_t = self.sudo().browse(pasan)
        ordenes = pasan_t.mapped('production_id')
        if ordenes:
            pasan_t |= self.sudo().search([('fecha', '=', fecha), ('state', '=', 'pendiente'),
                                           ('production_id', 'in', ordenes.ids),
                                           ('tipo', 'not in', ('etiquetar', 'viscosidad'))])
        pasan_t.filtered('relleno').unlink()
        pasan_t = pasan_t.exists()
        pasan_t._pasar_al_dia_siguiente()
        return pasan_t

    def _mover_ordenes(self):
        """En activo mueve la orden de fabricación al próximo día de planta;
        el armado de ese día la toma. En prueba no toca nada."""
        if not self or self._modo() != 'activo':
            return
        nst = self._no_se_trabaja()
        for mo in self.mapped('production_id'):
            ts = self.filtered(lambda t: t.production_id == mo)
            sig = pd.proximo_dia_de_trabajo(ts[0].fecha, nst, sin_jueves=True)
            if mo.state in ('confirmed', 'progress') and mo.date_start:
                local = mo.date_start.replace(tzinfo=pytz.utc).astimezone(TZ)
                nueva = TZ.localize(datetime.datetime.combine(sig, local.time().replace(tzinfo=None)))
                mo.sudo().write({'date_start': nueva.astimezone(pytz.utc).replace(tzinfo=None)})
                mo.sudo().message_post(body=_("Mi día: no se hizo el %s; pasa al %s.") % (
                    ts[0].fecha.strftime('%d/%m'), sig.strftime('%d/%m')))

    def _pasar_al_dia_siguiente(self):
        """Marca la tarea como pasada y, en activo, mueve su orden."""
        self._mover_ordenes()
        for t in self:
            t.write({'state': 'pasada', 'veces_pasada': t.veces_pasada + 1,
                     'nota': _("No entraba en el día")})

    # ─────────── Iniciar y finalizar ───────────
    def _controlar_dueno(self):
        jefe = self.env.user.has_group('cristal_jornada.group_jornada_control')
        for t in self:
            if t.user_id != self.env.user and not jefe:
                raise UserError(_("Esta tarea es de %s.") % t.user_id.name)

    def action_iniciar(self):
        self._controlar_dueno()
        for t in self:
            if t.state != 'pendiente':
                raise UserError(_("Esta tarea ya se inició o se cerró."))
            if t.depende_de_id and t.depende_de_id.state != 'hecha':
                raise UserError(_("Antes tiene que estar finalizada: %s (%s).") % (
                    t.depende_de_id.name, t.depende_de_id.user_id.name))
            abierta = self.sudo().search([('user_id', '=', t.user_id.id), ('state', '=', 'en_curso'),
                                          ('id', '!=', t.id)], limit=1)
            if abierta and not t.sin_horario:
                raise UserError(_("Primero finalizá lo que tenés en curso: %s.") % abierta.name)
            t.write({'state': 'en_curso', 'inicio': fields.Datetime.now()})
            if t.tipo == 'reparto' and t.recorrido_id:
                return t.recorrido_id.action_mi_recorrido()
        return True

    def action_finalizar(self):
        self._controlar_dueno()
        for t in self:
            if t.state != 'en_curso':
                raise UserError(_("Para finalizar, primero hay que iniciar la tarea."))
            if t.tipo == 'reparto' and t.recorrido_id and t.recorrido_id.state in ('borrador', 'confirmado', 'en_curso'):
                raise UserError(_("El reparto se finaliza cerrando el recorrido en el negocio."))
            t.write({'state': 'hecha', 'fin': fields.Datetime.now(), 'ahora': False})
            t._llamar_al_que_sigue()
            t._ingresar_bidones_lavados()
            t._reacomodar_si_hace_falta()
        return True

    def _ingresar_bidones_lavados(self):
        """Los bidones comunes de 5 y 10 L devueltos no llevan stock de
        sucios (Sergio, 11/12/2026): entran al stock recién lavados, con una
        orden de fabricación que les suma la tapa nueva. Al terminar un
        lavado, al depósito le queda contar cuántos salieron e ingresarlos."""
        deposito = self._deposito()
        for t in self.filtered(lambda t: t.relleno and t.tipo == 'lavar_bidones'):
            if not deposito or self.sudo().search_count([
                    ('fecha', '=', t.fecha), ('tipo', '=', 'contar'), ('production_id', '=', False),
                    ('state', '=', 'pendiente')]):
                continue
            self.sudo().create({
                'name': _("Contar los bidones de 5 y 10 L lavados e ingresarlos con tapa nueva"),
                'fecha': t.fecha, 'user_id': deposito.id, 'tipo': 'contar', 'secuencia': 960,
                'minutos_previstos': 5, 'automatica': True, 'sin_horario': True, 'dia_original': t.fecha})

    def _llamar_al_que_sigue(self):
        """Si otra persona espera este paso para seguir (el control de la
        materia prima, el conteo del envasado), su tarea sube primera en su
        lista y le salta el aviso en pantalla."""
        for t in self:
            sigue = self.sudo().search([('depende_de_id', '=', t.id), ('state', '=', 'pendiente'),
                                        ('user_id', '!=', t.user_id.id)])
            if not sigue:
                continue
            sigue.write({'ahora': True})
            for s in sigue:
                try:
                    s.user_id.partner_id._bus_send('simple_notification', {
                        'title': _("%s te espera") % t.user_id.name, 'message': s.name,
                        'sticky': True, 'type': 'warning'})
                except Exception:  # el aviso en pantalla no frena el trabajo
                    _logger.info("Mi día: no salió el aviso en pantalla de %s", s.name)

    def _reacomodar_si_hace_falta(self):
        """Si terminó más de 10 minutos antes o después de lo previsto, lo
        que queda del día de esa persona se vuelve a poner en hora."""
        for t in self:
            if t.fecha != self._hoy():
                continue
            ahora = self._ahora_min()
            if abs(ahora - int(t.hora_fin_prevista * 60)) > 10:
                self._poner_horas(t.user_id, t.fecha, desde=ahora)

    def action_no_se_hizo(self):
        """Abre la tarea para elegir el motivo."""
        self.ensure_one()
        self._controlar_dueno()
        return {
            'type': 'ir.actions.act_window', 'name': _("¿Por qué no se hizo?"),
            'res_model': 'cristal.jornada.tarea', 'res_id': self.id,
            'view_mode': 'form', 'target': 'new',
            'view_id': self.env.ref('cristal_jornada.view_jornada_tarea_motivo').id,
        }

    def action_confirmar_no_hecha(self):
        for t in self:
            if not t.motivo:
                raise UserError(_("Elegí por qué no se hizo."))
            if t.motivo == 'otro' and not (t.motivo_texto or '').strip():
                raise UserError(_("Escribí qué pasó."))
            t.write({'state': 'no_hecha', 'fin': t.fin or fields.Datetime.now()})
        return {'type': 'ir.actions.act_window_close'}

    @api.model
    def action_mi_dia(self):
        hoy = self._hoy()
        return {
            'type': 'ir.actions.act_window', 'name': _("Mi día · %s") % hoy.strftime('%d/%m'),
            'res_model': 'cristal.jornada.tarea', 'view_mode': 'kanban,list,form',
            'domain': [('user_id', '=', self.env.uid), ('fecha', '=', hoy), ('state', '!=', 'pasada')],
            'context': {'default_fecha': hoy},
        }

    @api.model
    def action_cerrar_mi_dia(self):
        """El día no se cierra con tareas sin finalizar y sin motivo."""
        hoy = self._hoy()
        abiertas = self.search([('user_id', '=', self.env.uid), ('fecha', '=', hoy),
                                ('state', 'in', ('pendiente', 'en_curso'))])
        sobra = abiertas.filtered(lambda t: t.relleno and t.state == 'pendiente')
        sobra.sudo().write({'state': 'pasada', 'nota': _("No hubo rato libre")})
        abiertas -= sobra
        if abiertas:
            raise UserError(_("Quedan %d tareas sin cerrar. Finalizá cada una o marcá «No se hizo» con el motivo:\n%s") % (
                len(abiertas), '\n'.join('· ' + n for n in abiertas.mapped('name'))))
        self.env['cristal.jornada.cierre'].sudo()._cerrar(self.env.user, hoy)
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': _("Día cerrado"), 'message': _("Listo, hasta mañana."), 'type': 'success'}}

    # ─────────── Crons ───────────
    @api.model
    def _cron_armar(self):
        """19:30: arma el próximo día de trabajo con los pedidos ya conocidos.
        6:45: lo rearma con lo que entró de noche."""
        hoy = self._hoy()
        if self._ahora_min() >= 13 * 60:
            self.armar_dia(pd.proximo_dia_de_trabajo(hoy, self._no_se_trabaja()))
        else:
            self.armar_dia(hoy)
        return True

    @api.model
    def _cron_aviso(self):
        """20:30: lo que quedó sin finalizar, de quién y por qué."""
        self.env['cristal.jornada.cierre'].sudo()._aviso_de_la_noche(self._hoy())
        return True
