"""Pieza de contenido: una publicación orgánica o un anuncio, desde la idea hasta el resultado.

Regla central: un agente (MCP) puede crear, producir y corregir piezas, pero NO aprobarlas.
"Aprobada" se alcanza con los botones del tablero, que usa una persona, o sola si una persona prendió
"Salir sin mi aprobación" en la conexión: ahí pasa lo que tiene archivos y 8 o más del control, y no suma gasto.
"""
import re
import uuid
from datetime import datetime

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

TZ = pytz.timezone('America/Argentina/Buenos_Aires')
PUBLICOS = [('cf', 'Consumidor final'), ('mayorista', 'Mayorista Río Cuarto'), ('ruta', 'Ruta'),
            ('institucional', 'Institucional'), ('marca', 'Marca')]
FORMATOS = [('reel', 'Reel'), ('carrusel', 'Carrusel'), ('placa', 'Placa'), ('historia', 'Historia')]
ESTADOS = [('idea', 'Planificada'), ('produccion', 'En producción'), ('aprobar', 'Para aprobar'),
           ('cambios', 'Con cambios pedidos'), ('aprobada', 'Aprobada'), ('programada', 'Programada'),
           ('publicada', 'Publicada'), ('error', 'No se pudo publicar'), ('descartada', 'Descartada')]
PUNTAJE_MINIMO = 8
EDITABLES = ('idea', 'produccion', 'aprobar', 'cambios')
CONTENIDO = {'texto', 'titulo', 'dia', 'hora', 'formato', 'canal', 'presupuesto_dia', 'en_facebook',
             'en_instagram'}


class Pieza(models.Model):
    _name = 'cristal.contenido.pieza'
    _description = 'Contenidos — Pieza'
    _inherit = ['mail.thread']
    _order = 'dia, hora, id'

    name = fields.Char(string="Idea", required=True, tracking=True)
    canal = fields.Selection([('organico', 'Orgánico'), ('pauta', 'Pauta')], required=True, default='organico')
    publico = fields.Selection(PUBLICOS, string="Público", required=True, default='cf')
    formato = fields.Selection(FORMATOS, required=True, default='placa')
    dia = fields.Date(string="Día", required=True, index=True, tracking=True)
    hora = fields.Char(string="Hora (Argentina)", default='11:00', required=True, help="HH:MM, hora argentina")
    publicar_el = fields.Datetime(compute='_compute_publicar_el', store=True, index=True)
    titulo = fields.Char(string="Título del anuncio")
    texto = fields.Text(string="Texto de la publicación")
    brief = fields.Text(string="Brief y guion")
    fuente = fields.Char(string="De dónde salió", help="Con número y período: 'WhatsApp, 9 personas en 14 días'")
    datos_verificados = fields.Text(string="Datos verificados", help="Precio, stock, fecha: valor, fuente y hora")
    prueba = fields.Char(string="Qué prueba")
    idea_id = fields.Many2one('cristal.contenido.idea', string="Idea de origen", ondelete='set null')
    estado = fields.Selection(ESTADOS, default='idea', required=True, index=True, tracking=True)
    puntaje = fields.Float(string="Control de calidad (0 a 10)", digits=(4, 1))
    control = fields.Text(string="Qué vio el control")
    cambio_pedido = fields.Text(string="Cambio pedido", tracking=True)
    aprobado_por = fields.Many2one('res.users', readonly=True, copy=False)
    aprobado_el = fields.Datetime(readonly=True, copy=False)
    salio_sola = fields.Boolean(string="Salió sin revisión de una persona", readonly=True, copy=False)
    opinion = fields.Selection([('bien', 'Me gustó'), ('mal', 'No me gustó')], string="Qué opinó Joaco",
                               readonly=True, copy=False)
    en_instagram = fields.Boolean(string="Instagram", default=True)
    en_facebook = fields.Boolean(string="Facebook", default=True)
    presupuesto_dia = fields.Float(string="Gasto por día ($)", digits=(12, 0))
    portada_id = fields.Many2one('ir.attachment', ondelete='set null', copy=False)
    # Subida de archivos desde la PC: enlace secreto por pieza, sirve solo antes de aprobar.
    clave_subida = fields.Char(copy=False, readonly=True, default=lambda self: uuid.uuid4().hex)
    subir_url = fields.Char(string="Enlace para subir archivos", compute='_compute_subir_url')
    # Publicación
    ig_contenedor = fields.Char(copy=False)
    ig_id = fields.Char(string="Id de Instagram", copy=False, index=True)
    fb_id = fields.Char(string="Id de Facebook", copy=False)
    anuncio_ref = fields.Char(string="Id del anuncio", copy=False, index=True)
    enlace = fields.Char(copy=False)
    miniatura_url = fields.Char(copy=False)
    error = fields.Text(copy=False)
    # Resultados
    alcance = fields.Integer(copy=False)
    vistas = fields.Integer(copy=False)
    me_gusta = fields.Integer(copy=False)
    comentarios = fields.Integer(copy=False)
    guardados = fields.Integer(copy=False)
    compartidos = fields.Integer(copy=False)
    medido_el = fields.Datetime(copy=False)

    @api.depends('dia', 'hora')
    def _compute_publicar_el(self):
        for rec in self:
            rec.publicar_el = False
            if rec.dia and re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', rec.hora or ''):
                h, m = rec.hora.split(':')
                local = TZ.localize(datetime(rec.dia.year, rec.dia.month, rec.dia.day, int(h), int(m)))
                rec.publicar_el = local.astimezone(pytz.utc).replace(tzinfo=None)

    @api.constrains('hora')
    def _check_hora(self):
        for rec in self:
            if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', rec.hora or ''):
                raise ValidationError(_("La hora va como HH:MM, por ejemplo 20:30."))

    def _compute_subir_url(self):
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url') or ''
        for rec in self:
            rec.subir_url = '%s/contenidos/subir/%s/%s' % (base, rec.id, rec.clave_subida) if rec.id else False

    # ------------------------------------------------------------------ aprobación
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('estado') == 'aprobada':
                raise UserError(_("Una pieza no nace aprobada: la aprueba una persona en el tablero."))
            vals.pop('aprobado_por', None)
            vals.pop('aprobado_el', None)
            vals.pop('salio_sola', None)
            vals.pop('opinion', None)
        piezas = super().create(vals_list)
        piezas._aprobar_solas()
        return piezas

    def write(self, vals):
        if self.env.context.get('decision_humana'):
            return super().write(vals)
        if {'aprobado_por', 'aprobado_el', 'salio_sola', 'opinion'} & set(vals) or vals.get('estado') == 'aprobada':
            raise UserError(_("Solo se aprueba con el botón del tablero."))
        # Si cambia lo que se aprobó, hay que volver a aprobarlo.
        if CONTENIDO & set(vals):
            tocadas = self.filtered(lambda p: p.estado == 'aprobada')
            if tocadas:
                super(Pieza, tocadas.with_context(decision_humana=True)).write(
                    {'estado': 'aprobar', 'aprobado_por': False, 'aprobado_el': False, 'salio_sola': False})
            # El puntaje era de la versión anterior: el control tiene que volver a mirarla.
            if 'puntaje' not in vals:
                vals = dict(vals, puntaje=0)
        if vals.get('estado') == 'programada' and self.filtered(
                lambda p: p.estado != 'programada' and not p.aprobado_por):
            raise UserError(_("Primero tiene que estar aprobada."))
        res = super().write(vals)
        if {'estado', 'puntaje', 'presupuesto_dia', 'canal'} & set(vals):
            self._aprobar_solas()
        return res

    def _aprobar_solas(self):
        con = self.env['cristal.contenido.conexion']._get()
        if not con.salida_sola or not con.salida_sola_por:
            return
        for rec in self.sudo():
            if (rec.estado == 'aprobar' and rec.puntaje >= PUNTAJE_MINIMO and rec._archivos()
                    and not (rec.canal == 'pauta' and rec.presupuesto_dia)):
                rec.with_context(decision_humana=True).write({
                    'estado': 'aprobada', 'aprobado_por': con.salida_sola_por.id, 'salio_sola': True,
                    'aprobado_el': fields.Datetime.now(), 'cambio_pedido': False, 'error': False})

    def _anotar_regla(self, texto):
        """Lo que dice una persona queda como regla: los agentes la leen antes de planificar y de controlar."""
        for rec in self:
            self.env['cristal.contenido.aprendizaje'].sudo().create({
                'tipo': 'regla', 'name': texto, 'estado': 'curso',
                'medido': _("%(q)s, sobre «%(p)s» (%(f)s, %(d)s)", q=self.env.user.name, p=rec.name,
                            f=dict(FORMATOS)[rec.formato], d=rec.dia.strftime('%d/%m'))})

    def _persona(self):
        if not self.env.user.has_group('cristal_contenidos.group_contenidos'):
            raise UserError(_("No tenés permiso para decidir sobre los contenidos."))
        return self.with_context(decision_humana=True)

    def accion_aprobar(self):
        for rec in self._persona():
            if rec.estado not in ('aprobar', 'cambios', 'error'):
                continue
            if not rec._archivos() and not rec.anuncio_ref:
                raise UserError(_("«%s» todavía no tiene imagen ni video.", rec.name))
            rec.write({'estado': 'aprobada', 'aprobado_por': self.env.uid, 'salio_sola': False,
                       'aprobado_el': fields.Datetime.now(), 'cambio_pedido': False, 'error': False})
        return True

    def accion_pedir_cambio(self, texto):
        if not (texto or '').strip():
            raise UserError(_("Escribí qué querés cambiar."))
        texto = texto.strip()
        for rec in self._persona():
            if rec.estado == 'publicada':
                raise UserError(_("Ya salió: decí si te gustó o no."))
            # Si ya está programada en Meta, el equipo la saca o la corrige allá antes de que salga.
            vals = {'cambio_pedido': texto}
            if rec.estado != 'programada':
                vals.update(estado='cambios', aprobado_por=False, aprobado_el=False, salio_sola=False, puntaje=0)
            rec.write(vals)
        self._anotar_regla(texto)
        return True

    def accion_opinar(self, opinion, texto=''):
        if opinion not in ('bien', 'mal'):
            raise UserError(_("Decí si te gustó o no."))
        texto = (texto or '').strip()
        if opinion == 'mal' and not texto:
            raise UserError(_("Escribí qué no te gustó, así no se repite."))
        self._persona().write({'opinion': opinion})
        self._anotar_regla(texto or _("Le gustó: hacer más así"))
        return True

    def accion_descartar(self):
        if self.filtered(lambda p: p.estado in ('programada', 'publicada')):
            raise UserError(_("Ya está programada o publicada en Meta: hay que sacarla desde ahí."))
        self._persona().write({'estado': 'descartada'})
        return True

    def accion_editar(self, vals):
        """Joaco corrige texto, día u hora: si ya estaba aprobada, sigue aprobada."""
        self.ensure_one()
        if self.estado in ('programada', 'publicada'):
            raise UserError(_("Ya está programada o publicada en Meta: cambiarla acá no la cambia allá."))
        permitido = {k: v for k, v in vals.items() if k in ('texto', 'titulo', 'dia', 'hora')}
        self._persona().write(permitido)
        return True

    # ------------------------------------------------------------------ archivos
    def _archivos(self):
        self.ensure_one()
        return self.env['ir.attachment'].sudo().search(
            [('res_model', '=', self._name), ('res_id', '=', self.id), ('res_field', '=', False),
             ('description', '=', 'pieza')], order='name, id')

    def _agregar_archivo(self, nombre, contenido, mimetype, portada=False):
        self.ensure_one()
        # Lo que ya estaba programado en Meta antes del tablero (nunca se aprobó acá) sí recibe su imagen:
        # Odoo no lo publica, solo lo muestra.
        previa = self.estado == 'programada' and not self.aprobado_por
        if self.estado not in EDITABLES and not previa:
            raise UserError(_("La pieza ya fue aprobada: no se le cambian los archivos."))
        if self.puntaje and not previa:
            self.sudo().puntaje = 0  # archivo nuevo: el control lo mira de nuevo
        Att = self.env['ir.attachment'].sudo()
        Att.search([('res_model', '=', self._name), ('res_id', '=', self.id), ('name', '=', nombre)]).unlink()
        att = Att.create({'name': nombre, 'raw': contenido, 'mimetype': mimetype, 'res_model': self._name,
                          'res_id': self.id, 'description': 'portada' if portada else 'pieza',
                          'access_token': uuid.uuid4().hex})
        if portada:
            self.sudo().portada_id = att
        return att

    def _url_media(self, att, publica=False):
        ruta = '/contenidos/media/%s/%s/%s' % (att.id, att.access_token,
                                              'v.mp4' if att.mimetype == 'video/mp4' else 'i.jpg')
        if not publica:
            return ruta
        return (self.env['ir.config_parameter'].sudo().get_param('web.base.url') or '') + ruta
