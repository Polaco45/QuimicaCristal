from odoo import api, fields, models

from .pieza import FORMATOS, PUBLICOS


class Idea(models.Model):
    _name = 'cristal.contenido.idea'
    _description = 'Contenidos — Idea'
    _order = 'puntaje desc, id desc'

    name = fields.Char(string="Idea", required=True)
    publico = fields.Selection(PUBLICOS, string="Público", default='cf')
    formato = fields.Selection(FORMATOS, string="Formato sugerido")
    problema = fields.Char(string="Problema, como lo dice el cliente")
    prueba = fields.Char(string="Prueba real que se puede mostrar")
    fuente = fields.Char(string="Fuente, con número y período")
    puntaje = fields.Float(string="Puntaje (0 a 10)", digits=(4, 1))
    origen = fields.Selection([('agente', 'Agente'), ('persona', 'Joaco')], default='agente')
    estado = fields.Selection([('libre', 'Libre'), ('usada', 'Usada'), ('descartada', 'Descartada')],
                              default='libre', index=True)
    pieza_ids = fields.One2many('cristal.contenido.pieza', 'idea_id')

    @api.model
    def agregar(self, texto, publico='cf'):
        """Idea escrita por una persona en el tablero: entra primera en la próxima tanda."""
        return self.create({'name': texto, 'publico': publico, 'origen': 'persona', 'puntaje': 10,
                            'fuente': 'Pedido de %s' % self.env.user.name}).id


class Aprendizaje(models.Model):
    _name = 'cristal.contenido.aprendizaje'
    _description = 'Contenidos — Aprendizaje o prueba'
    _order = 'fecha desc, id desc'

    name = fields.Char(string="Qué hacemos / qué se prueba", required=True)
    tipo = fields.Selection([('aprendizaje', 'Aprendizaje'), ('prueba', 'Prueba'),
                             ('regla', 'Corrección de Joaco')], default='aprendizaje')
    fecha = fields.Date(default=fields.Date.context_today)
    medido = fields.Char(string="Qué se midió")
    confirma = fields.Char(string="Con qué se confirma")
    estado = fields.Selection([('espera', 'Esperando'), ('curso', 'En curso'), ('gano', 'Funcionó'),
                               ('perdio', 'No funcionó'), ('sin', 'Sin datos suficientes')], default='curso')


class Material(models.Model):
    _name = 'cristal.contenido.material'
    _description = 'Contenidos — Material real'
    _order = 'id desc'

    name = fields.Char(required=True)
    nota = fields.Text(string="Qué querés que haga con esto")
    estado = fields.Selection([('nuevo', 'Sin usar'), ('usado', 'Usado')], default='nuevo')
    adjunto_id = fields.Many2one('ir.attachment', ondelete='cascade', readonly=True)
    pieza_id = fields.Many2one('cristal.contenido.pieza', ondelete='set null')
    descarga_url = fields.Char(compute='_compute_descarga_url')

    def _compute_descarga_url(self):
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url') or ''
        for rec in self:
            att = rec.adjunto_id.sudo()
            rec.descarga_url = '%s/contenidos/material/%s/%s' % (base, att.id, att.access_token) if att else False


class Corrida(models.Model):
    _name = 'cristal.contenido.corrida'
    _description = 'Contenidos — Trabajo de un agente'
    _order = 'inicio desc, id desc'

    AGENTES = [('jefe', 'Jefe de contenidos'), ('analista', 'Analista'), ('ideas', 'Buscador de ideas'),
               ('plan', 'Planificador'), ('texto', 'Redactor'), ('diseno', 'Diseñador'), ('video', 'Video y voz'),
               ('control', 'Control de calidad'), ('publica', 'Publicador'), ('pauta', 'Pauta')]
    agente = fields.Selection(AGENTES, required=True)
    name = fields.Char(string="Qué está haciendo", required=True)
    inicio = fields.Datetime(default=fields.Datetime.now, required=True)
    fin = fields.Datetime()
    estado = fields.Selection([('curso', 'Trabajando'), ('ok', 'Listo'), ('traba', 'Trabado')], default='curso')
    resultado = fields.Text()


class Anuncio(models.Model):
    _name = 'cristal.contenido.anuncio'
    _description = 'Contenidos — Anuncio de Meta'
    _order = 'activo desc, name'

    ref = fields.Char(string="Id en Meta", required=True, index=True)
    name = fields.Char(required=True)
    campana = fields.Char(string="Campaña")
    estado_meta = fields.Char()
    activo = fields.Boolean(index=True)
    miniatura = fields.Char()
    dia_ids = fields.One2many('cristal.contenido.anuncio.dia', 'anuncio_id')
    _sql_constraints = [('ref_unica', 'unique(ref)', 'Ese anuncio ya existe.')]


class AnuncioDia(models.Model):
    _name = 'cristal.contenido.anuncio.dia'
    _description = 'Contenidos — Resultado diario de un anuncio'
    _order = 'dia desc'

    anuncio_id = fields.Many2one('cristal.contenido.anuncio', required=True, ondelete='cascade', index=True)
    dia = fields.Date(required=True, index=True)
    gasto = fields.Float(digits=(12, 2))
    conversaciones = fields.Integer()
    impresiones = fields.Integer()
    clics = fields.Integer()
    alcance = fields.Integer()
