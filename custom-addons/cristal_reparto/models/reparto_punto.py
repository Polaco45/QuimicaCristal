# -*- coding: utf-8 -*-
from odoo import _, fields, models


class RepartoCelular(models.Model):
    _name = 'cristal.reparto.celular'
    _description = 'Celular de reparto'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char(string="Celular", required=True)
    identificador = fields.Char(string="Identificador en la app", required=True, copy=False,
                                help="El «Device identifier» de Traccar Client.")
    user_id = fields.Many2one('res.users', string="Lo lleva", tracking=True,
                              help="Vacío = celular nuevo que mandó señal con la clave correcta y"
                                   " todavía no se asignó: no se guardan sus posiciones.")
    active = fields.Boolean(default=True)
    ultima_senal = fields.Datetime(string="Última señal", readonly=True)

    _sql_constraints = [
        ('identificador_uniq', 'unique(identificador)', "Ya hay un celular con ese identificador."),
    ]

    def _registrar_nuevo(self, identificador):
        """Alta automática de un celular que mandó señal con la clave correcta:
        queda sin repartidor asignado (no guarda posiciones) y quien controla
        el reparto recibe una actividad para asignarlo."""
        cel = self.sudo().create({'name': _("Celular nuevo (%s)") % identificador,
                                  'identificador': identificador})
        uid = self.env['ir.config_parameter'].sudo().get_param('cristal_reparto.control_user_id')
        user = self.env['res.users'].sudo().browse(int(uid)).exists() if uid and uid.isdigit() else False
        if user:
            cel.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=_("Asignar el celular nuevo del reparto"),
                note=_("Un celular empezó a mandar el GPS con la clave del reparto (identificador %s). "
                       "Elegí quién lo lleva en «Lo lleva»; hasta entonces no se guardan sus posiciones. "
                       "Si no es de la empresa, archivalo.") % identificador)
        return cel


class RepartoPunto(models.Model):
    _name = 'cristal.reparto.punto'
    _description = 'Posición del celular de reparto'
    _order = 'fecha desc, id desc'

    celular_id = fields.Many2one('cristal.reparto.celular', string="Celular", required=True,
                                 ondelete='cascade', index=True)
    user_id = fields.Many2one('res.users', string="Lo llevaba", index=True)
    recorrido_id = fields.Many2one('cristal.reparto.recorrido', string="Recorrido", ondelete='set null', index=True)
    fecha = fields.Datetime(string="Hora", required=True, index=True)
    lat = fields.Float(string="Latitud", digits=(10, 7), required=True)
    lon = fields.Float(string="Longitud", digits=(10, 7), required=True)
    velocidad = fields.Float(string="Velocidad (km/h)", digits=(6, 1))
    precision = fields.Float(string="Precisión (m)", digits=(8, 1))
