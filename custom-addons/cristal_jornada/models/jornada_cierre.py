# -*- coding: utf-8 -*-
from odoo import _, api, fields, models

from ..services import plan_dia as pd


class JornadaCierre(models.Model):
    _name = 'cristal.jornada.cierre'
    _description = 'Cierre del día'
    _order = 'fecha desc, id desc'
    _rec_name = 'fecha'

    fecha = fields.Date(string="Día", required=True, index=True)
    user_id = fields.Many2one('res.users', string="Quién")
    cerrado_el = fields.Datetime(string="Cerró a las")
    texto = fields.Text(string="Resumen")
    hechas = fields.Integer(string="Finalizadas")
    no_hechas = fields.Integer(string="No se hicieron")
    sin_cerrar = fields.Integer(string="Sin cerrar")
    pasadas = fields.Integer(string="Pasadas a otro día")

    @api.model
    def _resumen(self, user, fecha):
        Tarea = self.env['cristal.jornada.tarea'].sudo()
        ts = Tarea.search([('user_id', '=', user.id), ('fecha', '=', fecha), ('relleno', '=', False)])
        ts |= Tarea.search([('user_id', '=', user.id), ('fecha', '=', fecha), ('relleno', '=', True), ('state', '=', 'hecha')])
        motivos = dict(Tarea._fields['motivo'].selection)
        hechas = ts.filtered(lambda t: t.state == 'hecha')
        no = ts.filtered(lambda t: t.state == 'no_hecha')
        abiertas = ts.filtered(lambda t: t.state in ('pendiente', 'en_curso'))
        pasadas = ts.filtered(lambda t: t.state == 'pasada')
        lineas = [_("%s · %s: %d finalizadas de %d.") % (
            user.name, fecha.strftime('%d/%m'), len(hechas), len(ts) - len(pasadas))]
        for t in no:
            lineas.append(_("· No se hizo: %s. Motivo: %s%s") % (
                t.name, motivos.get(t.motivo) or _("sin motivo"),
                (' (' + t.motivo_texto + ')') if t.motivo_texto else ''))
        for t in abiertas:
            lineas.append(_("· Quedó sin cerrar y sin motivo: %s") % t.name)
        for t in pasadas:
            lineas.append(_("· Pasada a otro día porque no entraba: %s") % t.name)
        lentas = hechas.filtered(lambda t: t.minutos_previstos and t.minutos_reales > t.minutos_previstos * 1.5
                                 and t.minutos_reales - t.minutos_previstos >= 15)
        for t in lentas:
            lineas.append(_("· Tardó %d min y estaban previstos %d: %s") % (
                t.minutos_reales, t.minutos_previstos, t.name))
        return {
            'texto': '\n'.join(lineas), 'hechas': len(hechas), 'no_hechas': len(no),
            'sin_cerrar': len(abiertas), 'pasadas': len(pasadas),
        }

    @api.model
    def _cerrar(self, user, fecha):
        vals = self._resumen(user, fecha)
        vals.update(fecha=fecha, user_id=user.id, cerrado_el=fields.Datetime.now())
        rec = self.search([('fecha', '=', fecha), ('user_id', '=', user.id)], limit=1)
        if rec:
            rec.write(vals)
        else:
            rec = self.create(vals)
        return rec

    @api.model
    def _aviso_de_la_noche(self, fecha):
        """Un solo aviso con lo de todos. Lo que quedó sin hacer vuelve mañana
        primero. En prueba queda guardado y no se le manda a nadie."""
        Tarea = self.env['cristal.jornada.tarea'].sudo()
        textos = []
        for user in Tarea.search([('fecha', '=', fecha)]).mapped('user_id'):
            rec = self.search([('fecha', '=', fecha), ('user_id', '=', user.id)], limit=1)
            vals = self._resumen(user, fecha)
            if rec:
                rec.write(vals)
            else:
                rec = self.create(dict(vals, fecha=fecha, user_id=user.id))
            if rec.no_hechas or rec.sin_cerrar or rec.pasadas:
                textos.append(rec.texto)
        # Lo no hecho de una orden: la orden pasa al próximo día de planta.
        colgadas = Tarea.search([('fecha', '=', fecha), ('state', 'in', ('pendiente', 'no_hecha')),
                                 ('production_id', '!=', False)])
        if Tarea._modo() == 'activo':
            pend = colgadas.filtered(lambda t: t.state == 'pendiente')
            colgadas.filtered(lambda t: t.state == 'no_hecha')._mover_ordenes()
            pend._pasar_al_dia_siguiente()
        if not textos:
            return False
        cuerpo = _("Mi día · lo que quedó sin finalizar el %s") % fecha.strftime('%d/%m') + '\n\n' + '\n\n'.join(textos)
        destino = Tarea._usuario('cristal_jornada.aviso_user_id')
        if Tarea._modo() == 'activo' and destino:
            self.env.company.partner_id.sudo().activity_schedule(
                'mail.mail_activity_data_todo', user_id=destino.id,
                summary=_("Mi día: tareas sin finalizar del %s") % fecha.strftime('%d/%m'),
                note=cuerpo.replace('\n', '<br/>'))
        return cuerpo
