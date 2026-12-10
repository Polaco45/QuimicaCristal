# -*- coding: utf-8 -*-
from odoo import fields, models


class RepartoCelular(models.Model):
    _name = 'cristal.reparto.celular'
    _description = 'Celular de reparto'

    name = fields.Char(string="Celular", required=True)
    identificador = fields.Char(string="Identificador en la app", required=True, copy=False,
                                help="El «Device identifier» de Traccar Client.")
    user_id = fields.Many2one('res.users', string="Lo lleva", required=True)
    active = fields.Boolean(default=True)
    ultima_senal = fields.Datetime(string="Última señal", readonly=True)

    _sql_constraints = [
        ('identificador_uniq', 'unique(identificador)', "Ya hay un celular con ese identificador."),
    ]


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
