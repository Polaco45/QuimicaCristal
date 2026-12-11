# -*- coding: utf-8 -*-
import datetime

import pytz

from odoo import _, api, fields, models

from . import ruta

TZ = pytz.timezone('America/Argentina/Cordoba')
KM_DESVIO = 1.0        # se aparta más de 1 km del camino previsto
MIN_PARADA = 10        # parado más de 10 minutos donde no hay un cliente de la hoja
METROS_CLIENTE = 150   # una detención a menos de esto de una parada es esa parada


class RepartoAlerta(models.Model):
    _name = 'cristal.reparto.alerta'
    _description = 'Aviso de desvío del reparto'
    _order = 'fecha desc, id desc'

    recorrido_id = fields.Many2one('cristal.reparto.recorrido', string="Recorrido", ondelete='cascade')
    user_id = fields.Many2one('res.users', string="Repartidor")
    fecha = fields.Datetime(string="Hora", required=True, default=fields.Datetime.now)
    tipo = fields.Selection([
        ('desvio', 'Se apartó de la ruta'),
        ('parada', 'Parada fuera de la hoja'),
        ('fuera_horario', 'Movimiento fuera de horario'),
        ('sin_senal', 'Sin señal del celular'),
    ], string="Aviso", required=True)
    detalle = fields.Char(string="Detalle")
    lat = fields.Float(digits=(10, 7))
    lon = fields.Float(digits=(10, 7))
    mapa = fields.Char(string="Ver en el mapa", compute='_compute_mapa')

    def _compute_mapa(self):
        for a in self:
            a.mapa = ('https://www.google.com/maps?q=%s,%s' % (a.lat, a.lon)) if a.lat and a.lon else False

    @api.model
    def _avisar(self, vals):
        """Crea el aviso y lo manda como notificación interna de Odoo a quien
        controla el reparto (parámetro cristal_reparto.control_user_id). Nunca
        manda WhatsApp ni mail a nadie de afuera."""
        alerta = self.sudo().create(vals)
        uid = self.env['ir.config_parameter'].sudo().get_param('cristal_reparto.control_user_id')
        user = self.env['res.users'].sudo().browse(int(uid)).exists() if uid and uid.isdigit() else False
        if user and alerta.recorrido_id:
            alerta.recorrido_id.sudo().message_post(
                body=_("%(tipo)s: %(detalle)s") % {
                    'tipo': dict(self._fields['tipo'].selection).get(alerta.tipo), 'detalle': alerta.detalle or ''},
                partner_ids=user.partner_id.ids, message_type='notification',
                subtype_xmlid='mail.mt_note')
        return alerta

    @api.model
    def _cron_controlar(self):
        """Cada 10 minutos: mira los últimos 30 minutos de cada recorrido en la
        calle (desvíos y paradas fuera de la hoja) y los movimientos de celulares
        fuera del horario de reparto."""
        ahora = fields.Datetime.now()
        desde = ahora - datetime.timedelta(minutes=30)
        Punto = self.env['cristal.reparto.punto'].sudo()
        for rec in self.env['cristal.reparto.recorrido'].sudo().search([('state', '=', 'en_curso')]):
            puntos = Punto.search([('recorrido_id', '=', rec.id), ('fecha', '>=', desde)], order='fecha')
            if not puntos:
                continue
            origen = rec._origen()
            camino = [origen] + [
                (p.partner_id.partner_latitude, p.partner_id.partner_longitude)
                for p in rec.parada_ids.sorted('sequence') if p.partner_id.partner_latitude] + [origen]
            hace_poco = ahora - datetime.timedelta(minutes=30)
            ult = puntos[-1]
            lejos = ruta.distancia_a_ruta_km((ult.lat, ult.lon), camino)
            if lejos > KM_DESVIO and not self.search_count([
                    ('recorrido_id', '=', rec.id), ('tipo', '=', 'desvio'), ('fecha', '>=', hace_poco)]):
                self._avisar({'recorrido_id': rec.id, 'user_id': rec.chofer_id.id, 'tipo': 'desvio',
                              'fecha': ult.fecha, 'lat': ult.lat, 'lon': ult.lon,
                              'detalle': _("a %.1f km del camino previsto") % lejos})
            serie = [(p.fecha.timestamp(), p.lat, p.lon) for p in puntos]
            for ini, fin, lat, lon in ruta.paradas_detectadas(serie, MIN_PARADA):
                cerca = any(ruta.distancia_km((lat, lon), c) * 1000 <= METROS_CLIENTE for c in camino)
                if cerca:
                    continue
                cuando = datetime.datetime.utcfromtimestamp(ini)
                if self.search_count([('recorrido_id', '=', rec.id), ('tipo', '=', 'parada'),
                                      ('fecha', '>=', cuando - datetime.timedelta(minutes=20))]):
                    continue
                self._avisar({'recorrido_id': rec.id, 'user_id': rec.chofer_id.id, 'tipo': 'parada',
                              'fecha': cuando, 'lat': lat, 'lon': lon,
                              'detalle': _("%d minutos detenido donde no hay un cliente de la hoja")
                              % int((fin - ini) / 60)})
        # Movimiento fuera de horario: celulares que se movieron sin recorrido en curso
        local = pytz.utc.localize(ahora).astimezone(TZ)
        hora = local.hour + local.minute / 60.0
        hay_camion = bool(self.env['cristal.reparto.recorrido'].sudo().search_count([
            ('fecha', '=', local.date()), ('vuelta', '=', 'camion')]))
        if not ruta.en_horario(local.weekday(), hora, camion=hay_camion):
            for cel in self.env['cristal.reparto.celular'].sudo().search([]):
                pts = Punto.search([('celular_id', '=', cel.id), ('fecha', '>=', desde)], order='fecha')
                if len(pts) < 2:
                    continue
                km = ruta.km_del_recorrido([(p.lat, p.lon) for p in pts])
                origen = self.env['cristal.reparto.recorrido']._origen()
                if km >= 0.3 and ruta.distancia_km((pts[-1].lat, pts[-1].lon), origen) > 0.2 \
                        and not self.search_count([('user_id', '=', cel.user_id.id), ('tipo', '=', 'fuera_horario'),
                                                   ('fecha', '>=', ahora - datetime.timedelta(hours=2))]):
                    ult_rec = self.env['cristal.reparto.recorrido'].sudo().search(
                        [('chofer_id', '=', cel.user_id.id)], order='id desc', limit=1)
                    self._avisar({'recorrido_id': ult_rec.id or False, 'user_id': cel.user_id.id,
                                  'tipo': 'fuera_horario', 'fecha': pts[-1].fecha,
                                  'lat': pts[-1].lat, 'lon': pts[-1].lon,
                                  'detalle': _("%.1f km fuera del horario de reparto") % km})
