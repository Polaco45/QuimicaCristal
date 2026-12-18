# -*- coding: utf-8 -*-
from odoo import fields, models


class RepartoRecorrido(models.Model):
    _inherit = 'cristal.reparto.recorrido'

    def _tarea_del_dia(self):
        return self.env['cristal.jornada.tarea'].sudo().search([
            ('recorrido_id', 'in', self.ids), ('tipo', '=', 'reparto')])

    def action_empezar(self):
        """«Empezar recorrido» inicia la tarea de reparto de Mi día."""
        res = super().action_empezar()
        self._tarea_del_dia().filtered(lambda t: t.state == 'pendiente').write(
            {'state': 'en_curso', 'inicio': fields.Datetime.now()})
        return res

    def action_cerrar(self):
        """Al cerrar el recorrido en el negocio se finaliza la tarea y lo que
        queda del día se reacomoda según la hora de vuelta."""
        res = super().action_cerrar()
        Tarea = self.env['cristal.jornada.tarea'].sudo()
        for t in self._tarea_del_dia().filtered(lambda t: t.state in ('pendiente', 'en_curso')):
            t.write({'state': 'hecha', 'inicio': t.inicio or t.recorrido_id.inicio, 'fin': fields.Datetime.now()})
            if t.fecha == Tarea._hoy():
                Tarea._poner_horas(t.user_id, t.fecha, desde=Tarea._ahora_min())
        return res
